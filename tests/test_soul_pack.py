# -*- coding: utf-8 -*-
"""soul_pack 锚（M6 灵魂包导出/恢复）。

硬要求（架构 6.8 + 老板三方案定稿）：
- 半包/截断/篡改/错口令必须显式失败，绝不静默半恢复；
- 恢复按快照时间合并：本地更新的文件保留并如实报告；
- 导出原子落盘（不留 .part 残包）。
"""

import json
import os
import time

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
