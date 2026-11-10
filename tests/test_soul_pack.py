"""soul_pack 锚（M6 灵魂包导出/恢复）。

硬要求（架构 6.8 + 老板三方案定稿）：
- 半包/截断/篡改/错口令必须显式失败，绝不静默半恢复；
- 恢复按快照时间合并：本地更新的文件保留并如实报告；
- 导出原子落盘（不留 .part 残包）。
"""

import json
import tempfile
import shutil
import struct
import os
import time
import unittest
from unittest import mock

import pytest

import soul_pack


def _seed(base):
    os.makedirs(os.path.join(base, "agent_state"), exist_ok=True)
    with open(os.path.join(base, "agent_state", "history_console.json"), "w",
              encoding="utf-8") as f:
        json.dump([{"role": "user", "content": "老板的隐私"}], f, ensure_ascii=False)
    with open(os.path.join(base, "agent_state", "preference.json"), "w",
              encoding="utf-8") as f:
        json.dump({"city": "长沙"}, f, ensure_ascii=False)
    with open(os.path.join(base, "agent_state", "todos.db"), "wb") as f:
        f.write(b"SQLite format 3\x00fake-todos-bytes")


def test_export_restore_roundtrip(tmp_path):
    src = tmp_path / "src"
    _seed(src)
    pack = str(tmp_path / "soul.xj3soul")
    man = soul_pack.export_pack(pack, str(src), "老板的口令-123")
    assert man["version"] == 1
    assert {f["path"] for f in man["files"]} == {
        "agent_state/history_console.json",
        "agent_state/preference.json",
        "agent_state/todos.db",
    }
    assert not os.path.exists(pack + ".part"), "原子写不许留 .part 残包"

    dst = tmp_path / "dst"
    os.makedirs(dst)
    rep = soul_pack.restore_pack(pack, str(dst), "老板的口令-123")
    assert set(rep["restored"]) == {f["path"] for f in man["files"]}
    with open(dst / "agent_state" / "preference.json", encoding="utf-8") as f:
        assert json.load(f) == {"city": "长沙"}


def test_wrong_passphrase_fails_loudly(tmp_path):
    src = tmp_path / "src"
    _seed(src)
    pack = str(tmp_path / "soul.xj3soul")
    soul_pack.export_pack(pack, str(src), "正确口令")
    with pytest.raises(soul_pack.SoulPackError, match="解密|验签"):
        soul_pack.read_pack(pack, "错误口令")
    with pytest.raises(soul_pack.SoulPackError):
        soul_pack.restore_pack(pack, str(tmp_path / "d"), "错误口令")


def test_tampered_pack_fails_loudly(tmp_path):
    src = tmp_path / "src"
    _seed(src)
    pack = str(tmp_path / "soul.xj3soul")
    soul_pack.export_pack(pack, str(src), "p")
    with open(pack, "rb") as f:
        blob = bytearray(f.read())
    blob[-1] ^= 0xFF          # 翻密文最后一位
    with open(pack, "wb") as f:
        f.write(blob)
    with pytest.raises(soul_pack.SoulPackError):
        soul_pack.read_pack(pack, "p")


def test_truncated_pack_fails_loudly(tmp_path):
    """半包（上传中断）必须拒绝，绝不半恢复。"""
    src = tmp_path / "src"
    _seed(src)
    pack = str(tmp_path / "soul.xj3soul")
    soul_pack.export_pack(pack, str(src), "p")
    with open(pack, "rb") as f:
        blob = f.read()
    with open(pack, "wb") as f:
        f.write(blob[:len(blob) // 2])
    with pytest.raises(soul_pack.SoulPackError, match="截断|不完整"):
        soul_pack.read_pack(pack, "p")


def test_restore_keeps_newer_local(tmp_path):
    """本地文件比包快照新 → 保留本地并报告（不覆盖新数据）。"""
    src = tmp_path / "src"
    _seed(src)
    pack = str(tmp_path / "soul.xj3soul")
    soul_pack.export_pack(pack, str(src), "p")

    dst = tmp_path / "dst"
    os.makedirs(dst / "agent_state")
    newer = dst / "agent_state" / "preference.json"
    newer.write_text(json.dumps({"city": "株洲"}), encoding="utf-8")
    future = time.time() + 3600
    os.utime(newer, (future, future))

    rep = soul_pack.restore_pack(pack, str(dst), "p")
    assert any(k["path"] == "agent_state/preference.json" for k in rep["kept_local"])
    assert json.loads(newer.read_text(encoding="utf-8")) == {"city": "株洲"}
    assert "agent_state/preference.json" not in rep["restored"]


def test_restore_backs_up_overwritten_file(tmp_path):
    """覆盖前留 .bak-soulrestore 备份（回滚有锚）。"""
    src = tmp_path / "src"
    _seed(src)
    pack = str(tmp_path / "soul.xj3soul")
    soul_pack.export_pack(pack, str(src), "p")

    dst = tmp_path / "dst"
    os.makedirs(dst / "agent_state")
    old = dst / "agent_state" / "preference.json"
    old.write_text(json.dumps({"city": "旧城"}), encoding="utf-8")
    past = time.time() - 86400
    os.utime(old, (past, past))

    rep = soul_pack.restore_pack(pack, str(dst), "p")
    assert "agent_state/preference.json" in rep["restored"]
    baks = [p for p in os.listdir(dst / "agent_state")
            if "preference.json.bak-soulrestore-" in p]
    assert baks, "覆盖前必须有备份"


def test_dry_run_writes_nothing(tmp_path):
    src = tmp_path / "src"
    _seed(src)
    pack = str(tmp_path / "soul.xj3soul")
    soul_pack.export_pack(pack, str(src), "p")
    dst = tmp_path / "dst"
    rep = soul_pack.restore_pack(pack, str(dst), "p", dry_run=True)
    assert rep["restored"], "dry-run 仍要报告将恢复什么"
    assert not (dst / "agent_state" / "preference.json").exists()


def test_absent_files_reported_not_fatal(tmp_path):
    src = tmp_path / "src"
    _seed(src)   # 只有 3 个文件，其余白名单文件缺失
    pack = str(tmp_path / "soul.xj3soul")
    man = soul_pack.export_pack(pack, str(src), "p")
    assert "agent_state/relationship.db" in man["absent"]
    rep = soul_pack.restore_pack(pack, str(tmp_path / "d"), "p")
    assert "agent_state/relationship.db" in rep["absent"]


def test_empty_passphrase_refused(tmp_path):
    src = tmp_path / "src"
    _seed(src)
    with pytest.raises(soul_pack.SoulPackError, match="口令"):
        soul_pack.export_pack(str(tmp_path / "s.x"), str(src), "")


# ---------------------------------------------------------------- 机箱守卫（M6）

def test_repo_dependency_violations_detects_repo_paths():
    import paths
    env = {
        "XIAOJU3_TUNNEL_SECRET": r"F:\Orangepi_number3\_dev\relay\secret.key",
        "XIAOJU3_TUNNEL_IDENTITY": r"F:\Orangepi_number3\agent_state\tunnel_identity.json",
        "XIAOJU3_TUNNEL_CAFILE": r"F:\XUNandxiaoju3\xiaoju3_data\relay\relay_cert.pem",
    }
    viol = paths.repo_dependency_violations(env=env, data_root=r"F:\XUNandxiaoju3")
    assert "XIAOJU3_TUNNEL_SECRET" in viol
    assert "XIAOJU3_TUNNEL_IDENTITY" in viol
    assert "XIAOJU3_TUNNEL_CAFILE" not in viol, "安装目录内的路径不算违规"


def test_repo_dependency_violations_clean_env():
    import paths
    env = {"XIAOJU3_TUNNEL_SECRET": r"F:\XUNandxiaoju3\xiaoju3_data\relay\secret.key"}
    assert paths.repo_dependency_violations(env=env,
                                            data_root=r"F:\XUNandxiaoju3") == []


# ---------------------------------------------------------------- WebDAV 内置客户端（M6）

class _Resp:
    def __init__(self, code, content=b""):
        self.status_code = code
        self.content = content


class _FakeSession:
    def __init__(self, put_code=201, move_code=201, get_code=200, head_code=200,
                 body=b"pack"):
        self.calls = []
        self._codes = (put_code, move_code, get_code, head_code)
        self._body = body

    def put(self, url, data=None, auth=None, timeout=None):
        self.calls.append(("PUT", url))
        return _Resp(self._codes[0])

    def request(self, method, url, auth=None, timeout=None, headers=None):
        self.calls.append((method, url, (headers or {}).get("Destination")))
        return _Resp(self._codes[1])

    def get(self, url, auth=None, timeout=None):
        self.calls.append(("GET", url))
        return _Resp(self._codes[2], self._body)

    def head(self, url, auth=None, timeout=None):
        self.calls.append(("HEAD", url))
        return _Resp(self._codes[3])


def _dav_env(monkeypatch):
    monkeypatch.setenv("XIAOJU3_WEBDAV_URL", "https://dav.example.com/soul/")
    monkeypatch.setenv("XIAOJU3_WEBDAV_USER", "u")
    monkeypatch.setenv("XIAOJU3_WEBDAV_PASS", "p")


def test_webdav_disabled_without_config(monkeypatch):
    import webdav_client
    for k in ("XIAOJU3_WEBDAV_URL", "XIAOJU3_WEBDAV_USER", "XIAOJU3_WEBDAV_PASS"):
        monkeypatch.delenv(k, raising=False)
    assert webdav_client.enabled() is False
    with pytest.raises(webdav_client.WebDAVError):
        webdav_client.put_atomic("a.bin", b"x", session=_FakeSession())


def test_webdav_put_atomic_uses_part_then_move(monkeypatch):
    import webdav_client
    _dav_env(monkeypatch)
    s = _FakeSession()
    assert webdav_client.put_atomic("soul.xj3soul", b"data", session=s) == "soul.xj3soul"
    assert s.calls[0][0] == "PUT" and s.calls[0][1].endswith("soul.xj3soul.part")
    assert s.calls[1][0] == "MOVE"
    assert s.calls[1][2].endswith("soul.xj3soul"), "MOVE Destination 指向正式名"


def test_webdav_move_failure_raises(monkeypatch):
    """.part 传上去了但改名失败 → 必须抛（否则远端留半包当成功）。"""
    import webdav_client
    _dav_env(monkeypatch)
    s = _FakeSession(move_code=409)
    with pytest.raises(webdav_client.WebDAVError, match="MOVE"):
        webdav_client.put_atomic("soul.xj3soul", b"data", session=s)


def test_webdav_get_errors_raise(monkeypatch):
    import webdav_client
    _dav_env(monkeypatch)
    with pytest.raises(webdav_client.WebDAVError):
        webdav_client.get("soul.xj3soul", session=_FakeSession(get_code=404))


def test_webdav_get_ok(monkeypatch):
    import webdav_client
    _dav_env(monkeypatch)
    assert webdav_client.get("soul.xj3soul", session=_FakeSession()) == b"pack"


def test_backup_soul_pack_missing_file(monkeypatch, tmp_path):
    import webdav_client
    _dav_env(monkeypatch)
    with pytest.raises(webdav_client.WebDAVError, match="不存在"):
        webdav_client.backup_soul_pack(str(tmp_path / "nope.pack"))


class LegacyKdfCompatTests(unittest.TestCase):
    """批83：scrypt 旧包兼容（新旧包通吃实锚——秘书 P1-1）。"""

    def test_scrypt_legacy_pack_roundtrip(self):
        """手工构造 scrypt KDF 包 → restore_pack 按 header.name 分派成功。"""
        import hashlib
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        base = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(base, ignore_errors=True))
        rel = "agent_state/history_console.json"
        d = os.path.join(base, "agent_state")
        os.makedirs(d, exist_ok=True)
        payload = [{"role": "user", "content": "旧包数据"}]
        with open(os.path.join(d, "history_console.json"), "w",
                  encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)

        salt = os.urandom(16)
        nonce = os.urandom(12)
        key = hashlib.scrypt(b"old-pass-123", salt=salt, n=soul_pack.KDF_N,
                             r=soul_pack.KDF_R, p=soul_pack.KDF_P, dklen=32)
        raw = json.dumps(payload).encode()
        manifest = {"version": soul_pack.PACK_VERSION,
                    "files": [{"path": rel, "size": len(raw),
                               "sha256": hashlib.sha256(raw).hexdigest()}],
                    "kdf": {"name": "scrypt", "n": soul_pack.KDF_N,
                            "r": soul_pack.KDF_R, "p": soul_pack.KDF_P}}
        files = {rel: __import__("base64").b64encode(raw).decode()}
        plain = json.dumps({"manifest": manifest,
                            "files": files}).encode()
        ct = AESGCM(key).encrypt(nonce, plain,
                            soul_pack.MAGIC
                            + bytes([soul_pack.PACK_VERSION]))
        header = (soul_pack.MAGIC + bytes([soul_pack.PACK_VERSION]) + salt + nonce
                  + struct.pack(">I", len(ct)))
        pack_path = os.path.join(base, "legacy.pack")
        with open(pack_path, "wb") as f:
            f.write(header + ct)
        out = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(out, ignore_errors=True))
        res = soul_pack.restore_pack(pack_path, out, "old-pass-123", dry_run=True)
        self.assertIn("dry_run", res)


class RotateBackupsTests(unittest.TestCase):
    """批83：soul_backups 轮换（keep=5，hard_delete 真删）。"""

    def test_rotate_keeps_latest_five(self):
        base = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(base, ignore_errors=True))
        for i in range(7):
            p = os.path.join(base, "soul-%d.pack" % i)
            with open(p, "wb") as f:
                f.write(b"x")
            os.utime(p, (1000000 + i * 100, 1000000 + i * 100))
        latest = os.path.join(base, "soul-6.pack")
        removed = soul_pack.rotate_backups(latest, keep=5)
        self.assertEqual(removed, 2)
        left = sorted(os.listdir(base))
        self.assertEqual(len(left), 5)
        self.assertNotIn("soul-0.pack", left)
        self.assertNotIn("soul-1.pack", left)
        self.assertIn("soul-6.pack", left)

    def test_rotate_under_keep_no_delete(self):
        base = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(base, ignore_errors=True))
        for i in range(3):
            with open(os.path.join(base, "soul-%d.pack" % i), "wb") as f:
                f.write(b"x")
        self.assertEqual(soul_pack.rotate_backups(
            os.path.join(base, "soul-2.pack"), keep=5), 0)
        self.assertEqual(len(os.listdir(base)), 3)


class WebdavMkcolSelfHealTests(unittest.TestCase):
    """批85 联调实锤回归：put_atomic 父目录缺失 409→MKCOL 逐级自愈。"""

    def test_ensure_parent_dir_creates_missing_levels(self):
        """多级缺失父目录：逐级 MKCOL 被调用。"""
        import webdav_client as wd
        calls = []
        resp = mock.MagicMock(status_code=201)
        with mock.patch.object(wd, "enabled", return_value=True), \
                mock.patch.object(wd, "_cfg", return_value=(
                    "http://dav.test/a/b/", "u", "p")), \
                mock.patch.object(wd.requests, "request",
                                  side_effect=lambda m, u, **kw:
                                      calls.append((m, u)) or resp):
            wd._ensure_parent_dir("a/b/c/file.pack")
        mk = [u for m, u in calls if m == "MKCOL"]
        self.assertEqual(len(mk), 3)   # a/ a/b/ a/b/c/ 逐级
        self.assertIn("http://dav.test/a/", mk[0])

    def test_ensure_parent_dir_root_file_no_mkcol(self):
        """根下直落：无父目录可建，零 MKCOL。"""
        import webdav_client as wd
        with mock.patch.object(wd, "enabled", return_value=True), \
                mock.patch.object(wd, "_cfg", return_value=(
                    "http://dav.test/", "u", "p")), \
                mock.patch.object(wd.requests, "request") as mr:
            wd._ensure_parent_dir("file.pack")
        mr.assert_not_called()


class WebdavTraversalGuardTests(unittest.TestCase):
    """批93 秘书 P2：_url_for 路径穿越禁入（绝对路径/../.. 编码段）。"""

    def setUp(self):
        import webdav_client as wd
        self.wd = wd
        p = mock.patch.object(wd, "_cfg", return_value=(
            "https://dav.example.com/soul/", "u", "p"))
        p.start()
        self.addCleanup(p.stop)

    def test_traversal_segments_blocked(self):
        for bad in ("../../etc/x", "../x", "/abs/path", "C:/Windows/x",
                    "a/../../b", "seg/%2e%2e/x"):
            with self.assertRaises(self.wd.WebDAVError, msg=bad):
                self.wd._url_for(bad)

    def test_normal_paths_pass(self):
        self.assertEqual(self.wd._url_for("soul-test.pack"),
                         "https://dav.example.com/soul/soul-test.pack")
        self.assertEqual(self.wd._url_for("a/b/c.pack"),
                         "https://dav.example.com/soul/a/b/c.pack")
