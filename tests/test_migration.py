"""migration 单元测试：全离线。

覆盖：
- export/import roundtrip（tmp 目录）：灵魂文件全进包、字节一致、
  MANIFEST.txt 生成且含密钥键名清单与 .env 存在性记录；
- 密钥不进包断言（.env 中的假密钥值不得出现在包内任何成员）；
- overwrite 语义（默认跳过冲突，True 才覆盖）；
- zip 路径穿越防护（../ 成员被拒绝）；
- PeerWatch：env 对端解析、存活/失联快照、连续 N 次触发回调、恢复后
  重新计数、backup_on_down 触发 export_bundle、watch_loop 轮次；
- health_bp：Flask test client 校验 /api/health 返回结构。

requests 一律 mock.patch 自动还原，不做 sys.modules 永久注入。
"""
import gc
import json
import os
import socket
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import migration
import soul_manifest

FAKE_SECRET = "sk-test-secret-abc123"  # 仅用于断言"密钥不进包"的假值


def _write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "wb" if isinstance(content, bytes) else "w"
    with open(path, mode, encoding=None if isinstance(content, bytes) else "utf-8") as f:
        f.write(content)
    return path


def _make_soul_state(base_dir):
    """构造一个典型的 agent_state（状态外置层）样例。"""
    _write(os.path.join(base_dir, "identity.json"), '{"current_level": "Lv.3"}')
    _write(os.path.join(base_dir, "history_qq.json"), '[{"role": "user", "content": "hi"}]')
    _write(os.path.join(base_dir, "history_web.json"), '[{"role": "user", "content": "yo"}]')
    _write(os.path.join(base_dir, "conversations", "web_history.json"), '[{"role": "user", "content": "c"}]')
    _write(os.path.join(base_dir, "long_term.db"), b"sqlite-fake-bytes")
    _write(os.path.join(base_dir, "emoji_links.json"), '{"\u7b11\u54ed": "http://example/1.png"}')


class ExportImportRoundtripTests(unittest.TestCase):
    """export → import roundtrip、密钥不进包、MANIFEST 要素。"""

    def test_export_creates_soul_zip_with_all_soul_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            _make_soul_state(state)
            env_file = _write(os.path.join(tmp, ".env"), f"DEEPSEEK_API_KEY={FAKE_SECRET}\n")

            # 默认落点为项目根 + xiaoju3_soul_<时间戳>.zip 命名（PROJECT_ROOT 指向 tmp 验证）
            with mock.patch.object(migration, "PROJECT_ROOT", tmp):
                path = migration.export_bundle(base_dir=state, env_file=env_file)

            self.assertTrue(os.path.isfile(path))
            name = os.path.basename(path)
            self.assertTrue(name.startswith("xiaoju3_soul_"), name)
            self.assertTrue(name.endswith(".zip"), name)

            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
            # 灵魂文件全进包
            for expected in ("identity.json", "history_qq.json", "history_web.json",
                             "conversations/web_history.json", "long_term.db",
                             "emoji_links.json", "MANIFEST.txt"):
                self.assertIn(expected, names, f"缺少 {expected}")
            # .env 本体绝不进包
            self.assertNotIn(".env", names)

    def test_secret_value_never_enters_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            _make_soul_state(state)
            env_file = _write(os.path.join(tmp, ".env"),
                              f"DEEPSEEK_API_KEY={FAKE_SECRET}\nHA_TOKEN=ha-secret-xyz\n")

            path = migration.export_bundle(base_dir=state, env_file=env_file,
                                           path=os.path.join(tmp, "soul.zip"))

            with zipfile.ZipFile(path) as zf:
                for info in zf.infolist():
                    content = zf.read(info).decode("utf-8", errors="ignore")
                    self.assertNotIn(FAKE_SECRET, content,
                                     f"密钥值泄漏进包内成员 {info.filename}")
                    self.assertNotIn("ha-secret-xyz", content,
                                     f"密钥值泄漏进包内成员 {info.filename}")

    def test_manifest_lists_secret_key_names_and_env_existence(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            _make_soul_state(state)
            env_file = _write(os.path.join(tmp, ".env"), f"X={FAKE_SECRET}\n")

            path = migration.export_bundle(base_dir=state, env_file=env_file,
                                           path=os.path.join(tmp, "soul.zip"))

            with zipfile.ZipFile(path) as zf:
                manifest = zf.read("MANIFEST.txt").decode("utf-8")
            for key in migration.SECRET_KEYS:
                self.assertIn(key, manifest, f"MANIFEST 应列键名 {key}")
            self.assertIn(".env 存在性记录：是", manifest)
            self.assertIn("identity.json", manifest)
            self.assertNotIn(FAKE_SECRET, manifest)  # 只列键名，不含值

    def test_manifest_records_missing_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            _make_soul_state(state)
            path = migration.export_bundle(
                base_dir=state, env_file=os.path.join(tmp, "no_such.env"),
                path=os.path.join(tmp, "soul.zip"))
            with zipfile.ZipFile(path) as zf:
                manifest = zf.read("MANIFEST.txt").decode("utf-8")
            self.assertIn(".env 存在性记录：否", manifest)

    def test_import_roundtrip_restores_files_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            _make_soul_state(state)
            env_file = _write(os.path.join(tmp, ".env"), f"X={FAKE_SECRET}\n")
            path = migration.export_bundle(base_dir=state, env_file=env_file,
                                           path=os.path.join(tmp, "soul.zip"))

            target = os.path.join(tmp, "restored_state")
            result = migration.import_bundle(path, base_dir=target)

            self.assertIn("identity.json", result["restored"])
            self.assertIn("conversations/web_history.json", result["restored"])
            self.assertEqual(result["skipped"], [])
            # 字节一致（灵魂完整搬家）
            for rel in ("identity.json", "history_qq.json",
                        "conversations/web_history.json", "long_term.db"):
                with open(os.path.join(state, *rel.split("/")), "rb") as f1, \
                        open(os.path.join(target, *rel.split("/")), "rb") as f2:
                    self.assertEqual(f1.read(), f2.read(), rel)
            # MANIFEST 不落盘（属说明文件）
            self.assertFalse(os.path.exists(os.path.join(target, "MANIFEST.txt")))
            # 恢复报告带密钥手工核对提示
            self.assertIn("DEEPSEEK_API_KEY", result["report"])
            self.assertIn("手工核对", result["report"])

    def test_import_skips_conflicts_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            _make_soul_state(state)
            path = migration.export_bundle(base_dir=state, path=os.path.join(tmp, "soul.zip"))

            target = os.path.join(tmp, "restored_state")
            migration.import_bundle(path, base_dir=target)
            _write(os.path.join(target, "identity.json"), '{"current_level": "Lv.9"}')

            result = migration.import_bundle(path, base_dir=target)
            self.assertIn("identity.json", result["skipped"])
            with open(os.path.join(target, "identity.json"), "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), '{"current_level": "Lv.9"}')  # 未被覆盖

    def test_import_overwrite_true_replaces_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            _make_soul_state(state)
            path = migration.export_bundle(base_dir=state, path=os.path.join(tmp, "soul.zip"))

            target = os.path.join(tmp, "restored_state")
            migration.import_bundle(path, base_dir=target)
            _write(os.path.join(target, "identity.json"), '{"current_level": "Lv.9"}')

            result = migration.import_bundle(path, base_dir=target, overwrite=True)
            self.assertIn("identity.json", result["restored"])
            with open(os.path.join(target, "identity.json"), "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), '{"current_level": "Lv.3"}')

    def test_import_rejects_path_traversal_members(self):
        with tempfile.TemporaryDirectory() as tmp:
            evil_zip = os.path.join(tmp, "evil.zip")
            with zipfile.ZipFile(evil_zip, "w") as zf:
                zf.writestr("../evil.txt", "pwned")
                zf.writestr("identity.json", '{"ok": true}')

            target = os.path.join(tmp, "restored_state")
            result = migration.import_bundle(evil_zip, base_dir=target)

            self.assertIn("identity.json", result["restored"])
            self.assertTrue(any("不安全路径" in s for s in result["skipped"]))
            self.assertFalse(os.path.exists(os.path.join(tmp, "evil.txt")))
            self.assertFalse(os.path.exists(os.path.join(tmp, "restored_state_evil.txt")))

    def test_export_empty_state_dir_still_makes_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "empty_state")
            os.makedirs(state)
            path = migration.export_bundle(base_dir=state, path=os.path.join(tmp, "soul.zip"))
            with zipfile.ZipFile(path) as zf:
                self.assertIn("MANIFEST.txt", zf.namelist())
                manifest = zf.read("MANIFEST.txt").decode("utf-8")
            self.assertIn("为空", manifest)


class PeerWatchTests(unittest.TestCase):
    """PeerWatch：env 解析、探测快照、连续 N 次触发回调、恢复重计、备份联动。"""

    def test_peers_parsed_from_env(self):
        with mock.patch.dict(os.environ, {"XIAOJU3_PEERS": "http://a:5002, http://b:5003 ,"},
                             clear=False):
            self.assertEqual(migration._peers_from_env(),
                             ["http://a:5002", "http://b:5003"])
            watch = migration.PeerWatch()
            self.assertEqual(watch.peers, ["http://a:5002", "http://b:5003"])

    def test_peers_param_overrides_env(self):
        with mock.patch.dict(os.environ, {"XIAOJU3_PEERS": "http://a:5002"}, clear=False):
            watch = migration.PeerWatch(peers=["http://b:5002"])
            self.assertEqual(watch.peers, ["http://b:5002"])

    def test_check_peers_alive_snapshot(self):
        watch = migration.PeerWatch(peers=["http://p1:5002"])
        resp = mock.MagicMock(status_code=200)
        with mock.patch.object(migration.requests, "get", return_value=resp) as mget:
            snaps = watch.check_peers()
        mget.assert_called_once_with("http://p1:5002/api/health", timeout=3)
        self.assertEqual(len(snaps), 1)
        self.assertTrue(snaps[0]["alive"])
        self.assertEqual(snaps[0]["fail_count"], 0)
        self.assertIn("ts", snaps[0])

    def test_check_peers_failure_increments_count(self):
        watch = migration.PeerWatch(peers=["http://p1:5002"])
        with mock.patch.object(migration.requests, "get",
                               side_effect=ConnectionError("refused")):
            snaps = watch.check_peers()
            self.assertFalse(snaps[0]["alive"])
            self.assertEqual(snaps[0]["fail_count"], 1)
            snaps = watch.check_peers()
            self.assertEqual(snaps[0]["fail_count"], 2)

    def test_non_200_counts_as_down(self):
        watch = migration.PeerWatch(peers=["http://p1:5002"])
        with mock.patch.object(migration.requests, "get",
                               return_value=mock.MagicMock(status_code=503)):
            snaps = watch.check_peers()
        self.assertFalse(snaps[0]["alive"])
        self.assertEqual(snaps[0]["fail_count"], 1)

    def test_callback_triggers_after_consecutive_threshold(self):
        cb = mock.MagicMock()
        watch = migration.PeerWatch(peers=["http://p1:5002"], fail_threshold=3,
                                    on_peer_down=cb)
        with mock.patch.object(migration.requests, "get",
                               side_effect=ConnectionError("down")):
            watch.check_peers()
            cb.assert_not_called()
            watch.check_peers()
            cb.assert_not_called()
            watch.check_peers()
            cb.assert_called_once_with("http://p1:5002")  # 第 3 次连续失联触发
            watch.check_peers()
            cb.assert_called_once()  # 不重复报警

    def test_recovery_resets_counter_then_can_retrigger(self):
        cb = mock.MagicMock()
        watch = migration.PeerWatch(peers=["http://p1:5002"], fail_threshold=2,
                                    on_peer_down=cb)
        with mock.patch.object(migration.requests, "get",
                               side_effect=ConnectionError("down")):
            watch.check_peers()
            watch.check_peers()
            cb.assert_called_once()
        with mock.patch.object(migration.requests, "get",
                               return_value=mock.MagicMock(status_code=200)):
            snaps = watch.check_peers()
            self.assertTrue(snaps[0]["alive"])
            self.assertEqual(snaps[0]["fail_count"], 0)
        with mock.patch.object(migration.requests, "get",
                               side_effect=ConnectionError("down")):
            watch.check_peers()
            cb.assert_called_once()      # 恢复后重新计数
            watch.check_peers()
            self.assertEqual(cb.call_count, 2)  # 再次连续失联可再次触发

    def test_multiple_peers_independent(self):
        cb = mock.MagicMock()
        watch = migration.PeerWatch(peers=["http://p1:5002", "http://p2:5002"],
                                    fail_threshold=2, on_peer_down=cb)
        responses = {"http://p1:5002/api/health": ConnectionError("down")}
        def fake_get(url, timeout=None):
            if url in responses and isinstance(responses[url], Exception):
                raise responses[url]
            return mock.MagicMock(status_code=200)
        with mock.patch.object(migration.requests, "get", side_effect=fake_get):
            watch.check_peers()
            snaps = watch.check_peers()  # 取第二轮快照（计数已累计到 2）
        by_peer = {s["peer"]: s for s in snaps}
        self.assertEqual(by_peer["http://p1:5002"]["fail_count"], 2)
        self.assertEqual(by_peer["http://p2:5002"]["fail_count"], 0)
        cb.assert_called_once_with("http://p1:5002")

    def test_default_callback_keeps_backup_on_down(self):
        with mock.patch.object(migration, "export_bundle",
                               return_value="/tmp/xiaoju3_soul_x.zip") as mexp:
            watch = migration.PeerWatch(peers=["http://p1:5002"], fail_threshold=1,
                                        backup_on_down=True)
            with mock.patch.object(migration.requests, "get",
                                   side_effect=ConnectionError("down")):
                watch.check_peers()
            mexp.assert_called_once()

    def test_default_callback_no_backup_by_default(self):
        with mock.patch.object(migration, "export_bundle") as mexp:
            watch = migration.PeerWatch(peers=["http://p1:5002"], fail_threshold=1)
            with mock.patch.object(migration.requests, "get",
                                   side_effect=ConnectionError("down")):
                watch.check_peers()
            mexp.assert_not_called()

    def test_callback_exception_does_not_break_check(self):
        cb = mock.MagicMock(side_effect=RuntimeError("回调炸了"))
        watch = migration.PeerWatch(peers=["http://p1:5002"], fail_threshold=1,
                                    on_peer_down=cb)
        with mock.patch.object(migration.requests, "get",
                               side_effect=ConnectionError("down")):
            snaps = watch.check_peers()
        self.assertFalse(snaps[0]["alive"])  # 异常被吞，巡检照常返回快照

    def test_watch_loop_rounds_and_sleep(self):
        watch = migration.PeerWatch(peers=["http://p1:5002"])
        with mock.patch.object(watch, "check_peers") as mcheck, \
                mock.patch.object(migration.time, "sleep") as msleep:
            watch.watch_loop(interval=7, max_rounds=2)
        self.assertEqual(mcheck.call_count, 2)
        msleep.assert_called_once_with(7)  # 末轮不再休眠


class HealthBlueprintTests(unittest.TestCase):
    """health_bp：/api/health 返回 {status, device, ts}。"""

    def test_health_endpoint_payload(self):
        from flask import Flask
        app = Flask(__name__)
        app.register_blueprint(migration.health_bp)
        client = app.test_client()
        resp = client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["device"], socket.gethostname())
        self.assertIn("ts", data)


class ImportSafetyTests(unittest.TestCase):
    """import 本模块零副作用 + 接线契约名。"""

    def test_module_importable_and_contract_names(self):
        self.assertTrue(callable(migration.export_bundle))
        self.assertTrue(callable(migration.import_bundle))
        self.assertTrue(callable(migration.PeerWatch))
        self.assertTrue(callable(migration.export_soul_bundle))
        self.assertTrue(callable(migration.import_soul_bundle))
        self.assertIsNotNone(migration.health_bp)

    def test_constants(self):
        self.assertEqual(migration.PEERS_ENV, "XIAOJU3_PEERS")
        self.assertTrue(migration.SOUL_PREFIX.startswith("xiaoju3_soul"))
        self.assertEqual(migration.PEER_TIMEOUT, 3)


class SoulBundleV2Tests(unittest.TestCase):
    """灵魂备份 v2（/soul_export //soul_import 底层）：
    导出清单 / MANIFEST.json 要素 / 导入恢复 / 校验拒绝 / 异常安全 / 防穿越。"""

    def _make_state_v2(self, base_dir):
        """v2 灵魂样例：旧样例全集 + 前情提要缓存。"""
        _make_soul_state(base_dir)
        _write(os.path.join(base_dir, "context_summary.json"),
               '{"summary": "前情提要：聊过天气"}')

    def test_export_v2_contains_manifest_and_core_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_state_v2(state)
            _write(os.path.join(tmp, "xiaoju3_data", ".env"),
                   f"DEEPSEEK_API_KEY={FAKE_SECRET}\n")

            result = migration.export_soul_bundle(
                path=os.path.join(tmp, "soul.zip"),
                base_dir=state, env_file=None, project_root=tmp)

            self.assertTrue(result["ok"])
            self.assertTrue(os.path.isfile(result["path"]))
            self.assertGreater(result["size"], 0)
            with zipfile.ZipFile(result["path"]) as zf:
                names = set(zf.namelist())
                manifest = json.loads(zf.read("MANIFEST.json").decode("utf-8"))
            # 规格必含项全进包（zip 内路径以项目根为基准）
            for expected in ("MANIFEST.json",
                             "agent_state/identity.json",
                             "agent_state/history_qq.json",
                             "agent_state/history_web.json",
                             "agent_state/long_term.db",
                             "agent_state/context_summary.json",
                             "xiaoju3_data/.env"):
                self.assertIn(expected, names, f"缺少 {expected}")
            # MANIFEST.json 要素：类型 / 版本号 / 打包时间 / 文件清单
            self.assertEqual(manifest["type"], migration.SOUL_BUNDLE_TYPE)
            self.assertTrue(manifest["version"])
            self.assertIn("created_at", manifest)
            self.assertIn("agent_state/identity.json", manifest["files"])
            # 不存在 config.py 就不打包
            self.assertNotIn("config.py", names)

    def test_export_v2_includes_root_config_when_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            os.makedirs(state)
            _write(os.path.join(tmp, "config.py"), "WORKSPACE = './workspace'\n")
            result = migration.export_soul_bundle(
                path=os.path.join(tmp, "soul.zip"),
                base_dir=state, env_file=None, project_root=tmp)
            self.assertIn("config.py", result["files"])

    def test_export_v2_default_lands_in_backups(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            os.makedirs(state)
            with mock.patch.object(migration, "PROJECT_ROOT", tmp):
                result = migration.export_soul_bundle(
                    base_dir=state, env_file=os.path.join(tmp, "no.env"))
            self.assertTrue(os.path.isfile(result["path"]))
            self.assertEqual(os.path.basename(os.path.dirname(result["path"])),
                             "backups")
            name = os.path.basename(result["path"])
            self.assertTrue(name.startswith("soul_") and name.endswith(".zip"), name)

    def test_export_v2_manifest_never_contains_secret_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_state_v2(state)
            _write(os.path.join(tmp, "xiaoju3_data", ".env"),
                   f"DEEPSEEK_API_KEY={FAKE_SECRET}\nHA_TOKEN=ha-secret-xyz\n")
            result = migration.export_soul_bundle(
                path=os.path.join(tmp, "soul.zip"),
                base_dir=state, env_file=None, project_root=tmp)
            with zipfile.ZipFile(result["path"]) as zf:
                manifest = zf.read("MANIFEST.json").decode("utf-8")
                for info in zf.infolist():
                    if info.filename.endswith(".env"):
                        continue  # .env 本体就是配置快照，不在禁运名单
                    content = zf.read(info).decode("utf-8", errors="ignore")
                    self.assertNotIn(FAKE_SECRET, content, info.filename)
                    self.assertNotIn("ha-secret-xyz", content, info.filename)
            self.assertNotIn(FAKE_SECRET, manifest)

    def test_import_v2_roundtrip_restores_and_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_state_v2(state)
            _write(os.path.join(tmp, "xiaoju3_data", ".env"), "NEW=1\n")
            _write(os.path.join(tmp, "config.py"), "WORKSPACE = './w'\n")
            result = migration.export_soul_bundle(
                path=os.path.join(tmp, "soul.zip"),
                base_dir=state, env_file=None, project_root=tmp)

            # 目标端已有"旧生活"：低等级身份 + 旧 .env——导入应覆盖
            troot = os.path.join(tmp, "restore")
            tstate = os.path.join(troot, "agent_state")
            _write(os.path.join(tstate, "identity.json"), '{"current_level": "Lv.1"}')
            _write(os.path.join(troot, "xiaoju3_data", ".env"), "OLD=1\n")

            imp = migration.import_soul_bundle(result["path"],
                                               base_dir=tstate, project_root=troot)
            self.assertTrue(imp["ok"])
            self.assertEqual(imp["skipped"], [])
            for rel in ("agent_state/identity.json",
                        "agent_state/history_qq.json",
                        "agent_state/long_term.db",
                        "agent_state/context_summary.json",
                        "xiaoju3_data/.env",
                        "config.py"):
                self.assertIn(rel, imp["restored"], rel)
            # 覆盖生效：字节与源一致
            with open(os.path.join(tstate, "identity.json"), "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), '{"current_level": "Lv.3"}')
            with open(os.path.join(troot, "xiaoju3_data", ".env"), "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), "NEW=1\n")
            # MANIFEST.json 是清单不是数据，不落盘
            self.assertFalse(os.path.isfile(os.path.join(troot, "MANIFEST.json")))
            self.assertIn("✅ 灵魂恢复完成", imp["report"])

    def test_import_v2_rejects_zip_without_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            evil = os.path.join(tmp, "fake_soul.zip")
            with zipfile.ZipFile(evil, "w") as zf:
                zf.writestr("agent_state/identity.json", '{"current_level": "Lv.9"}')
            tstate = os.path.join(tmp, "restore_state")
            imp = migration.import_soul_bundle(evil, base_dir=tstate)
            self.assertFalse(imp["ok"])
            self.assertIn("校验失败", imp["report"])
            self.assertEqual(imp["restored"], [])
            self.assertFalse(os.path.exists(os.path.join(tstate, "identity.json")))

    def test_import_v2_rejects_corrupt_or_foreign_manifest(self):
        cases = ["not-json{{", json.dumps({"type": "other", "version": "1.0", "files": []}),
                 json.dumps({"type": "xiaoju3_soul", "files": []})]  # 缺 version
        for i, manifest_text in enumerate(cases):
            with tempfile.TemporaryDirectory() as tmp:
                bad = os.path.join(tmp, f"bad{i}.zip")
                with zipfile.ZipFile(bad, "w") as zf:
                    zf.writestr("MANIFEST.json", manifest_text)
                    zf.writestr("agent_state/identity.json", "{}")
                imp = migration.import_soul_bundle(
                    bad, base_dir=os.path.join(tmp, "restore_state"))
                self.assertFalse(imp["ok"], manifest_text)
                self.assertIn("拒绝导入", imp["report"])

    def test_import_v2_missing_zip_is_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            imp = migration.import_soul_bundle(os.path.join(tmp, "nope.zip"))
            self.assertFalse(imp["ok"])
            self.assertIn("不存在", imp["report"])

    def test_import_v2_invalid_zip_is_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = _write(os.path.join(tmp, "broken.zip"), "这不是一个zip")
            imp = migration.import_soul_bundle(fake)
            self.assertFalse(imp["ok"])
            self.assertIn("不是有效的 zip", imp["report"])

    def test_import_v2_rejects_traversal_members(self):
        with tempfile.TemporaryDirectory() as tmp:
            evil = os.path.join(tmp, "evil.zip")
            manifest = json.dumps({"type": "xiaoju3_soul", "version": "1.0",
                                   "files": ["agent_state/identity.json"]})
            with zipfile.ZipFile(evil, "w") as zf:
                zf.writestr("MANIFEST.json", manifest)
                zf.writestr("agent_state/identity.json", '{"current_level": "Lv.3"}')
                zf.writestr("../evil.txt", "pwned")
            troot = os.path.join(tmp, "restore")
            imp = migration.import_soul_bundle(evil, base_dir=os.path.join(troot, "agent_state"),
                                               project_root=troot)
            self.assertTrue(imp["ok"])
            self.assertTrue(any("不安全路径" in s for s in imp["skipped"]))
            self.assertFalse(os.path.exists(os.path.join(tmp, "evil.txt")))
            self.assertFalse(os.path.exists(os.path.join(troot, "evil.txt")))


class SoulCommandTests(unittest.TestCase):
    """/soul_export //soul_import 指令层：权限门禁 / 回复文案 / 路由日志 / 真实往返。"""

    def setUp(self):
        import main as main_mod
        self.main = main_mod
        self._prev_level = main_mod.permission_manager.current_level

    def tearDown(self):
        self.main.permission_manager.current_level = self._prev_level

    def _level(self, lv):
        self.main.permission_manager.current_level = lv

    def test_export_denied_below_lv3(self):
        self._level("Lv.2")
        reply = self.main.handle_soul_command("/soul_export", "/soul_export")
        self.assertIn("安全拒绝", reply)
        self.assertIn("Lv.3", reply)
        self.assertIn("/coder_auth", reply)

    def test_export_reply_at_lv3(self):
        self._level("Lv.3")
        stub = {"ok": True, "path": "F:/tmp/soul_x.zip", "size": 2048,
                "files": [f"agent_state/f{i}.json" for i in range(10)]
                         + ["xiaoju3_data/.env"]}
        with mock.patch.object(self.main, "export_soul_bundle", return_value=stub) as mexp:
            reply = self.main.handle_soul_command("/soul_export", "/soul_export")
        mexp.assert_called_once_with(None)   # 无路径参数 → 默认落点
        self.assertIn("灵魂备份完成", reply)
        self.assertIn("F:/tmp/soul_x.zip", reply)
        self.assertIn("2.0 KB", reply)
        self.assertIn("等 11 项", reply)          # 超过 8 项折叠计数
        self.assertIn("配置项快照", reply)        # .env 定性说明，非"密钥导出"

    def test_export_user_path_passed_through(self):
        self._level("Lv.4")
        stub = {"ok": True, "path": "D:/somewhere/s.zip", "size": 1, "files": ["a"]}
        with mock.patch.object(self.main, "export_soul_bundle", return_value=stub) as mexp:
            self.main.handle_soul_command(
                "/soul_export", '/soul_export "D:/somewhere/s.zip"')
        mexp.assert_called_once_with("D:/somewhere/s.zip")

    def test_import_denied_below_lv4(self):
        self._level("Lv.3")
        reply = self.main.handle_soul_command(
            "/soul_import", "/soul_import F:/x.zip")
        self.assertIn("安全拒绝", reply)
        self.assertIn("Lv.4", reply)
        self.assertIn("/lv4_auth", reply)

    def test_import_requires_path(self):
        self._level("Lv.4")
        reply = self.main.handle_soul_command("/soul_import", "/soul_import")
        self.assertIn("请提供灵魂包路径", reply)

    def test_import_missing_zip_safe_reply(self):
        self._level("Lv.4")
        reply = self.main.handle_soul_command(
            "/soul_import", "/soul_import Z:/no_such_soul.zip")
        self.assertIn("灵魂包不存在", reply)

    def test_import_invalid_zip_safe_reply(self):
        self._level("Lv.4")
        with tempfile.TemporaryDirectory() as tmp:
            fake = _write(os.path.join(tmp, "broken.zip"), "not a zip")
            reply = self.main.handle_soul_command(
                "/soul_import", f"/soul_import {fake}")
        self.assertIn("不是有效的 zip", reply)

    def test_import_manifest_reject_reply(self):
        self._level("Lv.4")
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "fake.zip")
            with zipfile.ZipFile(bad, "w") as zf:
                zf.writestr("agent_state/identity.json", "{}")   # 无 MANIFEST.json
            reply = self.main.handle_soul_command(
                "/soul_import", f"/soul_import {bad}")
        self.assertIn("校验失败", reply)

    def test_import_success_reply_has_safety_warning(self):
        self._level("Lv.4")
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = _write(os.path.join(tmp, "soul_x.zip"), "stub")  # 过 isfile 守卫
            stub = {"ok": True, "restored": ["agent_state/identity.json"], "skipped": [],
                    "report": "✅ 灵魂恢复完成：共恢复 1 个文件"}
            with mock.patch.object(self.main, "import_soul_bundle", return_value=stub):
                reply = self.main.handle_soul_command(
                    "/soul_import", f"/soul_import {zip_path}")
        self.assertIn("[安全警告]", reply)
        self.assertIn("覆盖", reply)
        self.assertIn("恢复成功", reply)
        self.assertIn("重启", reply)

    def test_import_real_roundtrip_through_command(self):
        """真实往返：导出 tmp 灵魂包 → /soul_import 指令恢复到沙箱 → 字节一致。"""
        self._level("Lv.4")
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            _make_soul_state(state)
            _write(os.path.join(tmp, "xiaoju3_data", ".env"), "K=V\n")
            exported = migration.export_soul_bundle(
                path=os.path.join(tmp, "soul.zip"),
                base_dir=state, env_file=None, project_root=tmp)

            troot = os.path.join(tmp, "restore")
            tstate = os.path.join(troot, "agent_state")
            real = migration.import_soul_bundle
            with mock.patch.object(self.main, "import_soul_bundle",
                                   side_effect=lambda p: real(
                                       p, base_dir=tstate, project_root=troot)):
                reply = self.main.handle_soul_command(
                    "/soul_import", f"/soul_import {exported['path']}")
            self.assertIn("恢复成功", reply)
            with open(os.path.join(tstate, "identity.json"), "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), '{"current_level": "Lv.3"}')

    def test_command_routing_log_printed(self):
        """/soul_export 走 handle_message 必打 [指令路由] 日志（与既有指令一致）。"""
        import contextlib
        import io
        self._level("Lv.2")   # 低权限命中门禁即可，重点看路由日志
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            reply = self.main.handle_message("qq", "user_soul", None, "/soul_export")
        self.assertIn("安全拒绝", reply)
        self.assertIn("[指令路由] 收到指令: /soul_export", buf.getvalue())


class PeerWatchWiringTests(unittest.TestCase):
    """多设备守望接线（main 层，最小可用版）：_peer_urls 配置解析 +
    start_background_services 生命周期（启动/单机静默）+ 掉线日志口径。
    全部 mock 网络与线程，离线可跑。"""

    def setUp(self):
        import main as main_mod
        self.main = main_mod

    def test_peer_urls_empty_means_single_machine(self):
        with mock.patch.dict(os.environ, {"PEER_DEVICE_URL": "",
                                          "XIAOJU3_PEERS": "", "XIAOJU3_WATCH": ""},
                             clear=False):
            self.assertEqual(self.main._peer_urls(), [])

    def test_peer_url_alone_enables_watch(self):
        """PEER_DEVICE_URL 单独配置即启用（无需 XIAOJU3_WATCH）。"""
        with mock.patch.dict(os.environ,
                             {"PEER_DEVICE_URL": "http://192.0.2.10:5003",
                              "XIAOJU3_PEERS": "", "XIAOJU3_WATCH": ""},
                             clear=False):
            self.assertEqual(self.main._peer_urls(), ["http://192.0.2.10:5003"])

    def test_peer_urls_union_dedup(self):
        """双入口并集去重保序：PEER_DEVICE_URL + XIAOJU3_PEERS（WATCH=1）。"""
        env = {"PEER_DEVICE_URL": "http://a:5003",
               "XIAOJU3_PEERS": "http://a:5003, http://b:5003 ,",
               "XIAOJU3_WATCH": "1"}
        with mock.patch.dict(os.environ, env, clear=False):
            self.assertEqual(self.main._peer_urls(),
                             ["http://a:5003", "http://b:5003"])

    def test_legacy_multi_peers_require_watch_flag(self):
        """旧多对端口径不变：XIAOJU3_PEERS 无 XIAOJU3_WATCH=1 不纳入。"""
        env = {"PEER_DEVICE_URL": "", "XIAOJU3_PEERS": "http://b:5003",
               "XIAOJU3_WATCH": ""}
        with mock.patch.dict(os.environ, env, clear=False):
            self.assertEqual(self.main._peer_urls(), [])

    def test_services_silent_without_peers(self):
        """单机模式：不配对端 → PeerWatch 不构造、守望线程不启动、零守望日志。
        （2026-11-28 起后台服务里还有常驻的备份简报线程，与对端无关——
        本用例只管「对端守望」语义，故按 start_heartbeat 先例一并打桩。
        2026-11-30 起重负载巡检线程无条件启动（判定不再依赖进程白名单），
        同样与对端无关，故一并打桩。）"""
        import contextlib
        import io
        env = {"PEER_DEVICE_URL": "", "XIAOJU3_PEERS": "", "XIAOJU3_WATCH": ""}
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(self.main, "start_heartbeat"), \
                mock.patch.object(self.main, "_start_backup_report"), \
                mock.patch.object(self.main, "_start_game_monitor"), \
                mock.patch.object(self.main, "PeerWatch") as mwatch, \
                mock.patch.object(self.main, "threading") as mthreading, \
                contextlib.redirect_stdout(io.StringIO()) as buf:
            self.main.start_background_services()
        mwatch.assert_not_called()
        mthreading.Thread.assert_not_called()
        self.assertNotIn("[守望]", buf.getvalue())

    def test_services_start_watch_with_peer_url(self):
        """配置 PEER_DEVICE_URL → PeerWatch(对端+离线回调) 守护线程启动。"""
        import contextlib
        import io
        env = {"PEER_DEVICE_URL": "http://192.0.2.10:5003",
               "XIAOJU3_PEERS": "", "XIAOJU3_WATCH": ""}
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(self.main, "start_heartbeat"), \
                mock.patch.object(self.main, "_start_backup_report"), \
                mock.patch.object(self.main, "_start_game_monitor"), \
                mock.patch.object(self.main, "PeerWatch") as mwatch, \
                mock.patch.object(self.main, "threading") as mthreading, \
                contextlib.redirect_stdout(io.StringIO()) as buf:
            self.main.start_background_services()
        mwatch.assert_called_once_with(
            peers=["http://192.0.2.10:5003"],
            on_peer_down=self.main._on_peer_down,
            on_peer_recover=self.main._on_peer_recover)   # #319 批 2-c 恢复重排
        kwargs = mthreading.Thread.call_args.kwargs
        self.assertTrue(kwargs.get("daemon"))
        self.assertEqual(kwargs.get("name"), "xiaoju3-peer-watch")
        self.assertIs(kwargs["target"], mwatch.return_value.watch_loop)  # 绑定 watch_loop
        mthreading.Thread.return_value.start.assert_called_once()
        self.assertIn("[守望] 多设备互相守望已启动", buf.getvalue())
        self.assertIn("http://192.0.2.10:5003", buf.getvalue())

    def test_on_peer_down_log_format(self):
        """掉线日志口径：🚨 [守望] 对端 xxx 离线。"""
        import contextlib
        import io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.main._on_peer_down("http://192.0.2.10:5003")
        self.assertIn("🚨 [守望] 对端 http://192.0.2.10:5003 离线", buf.getvalue())

    def test_wired_callback_fires_on_unreachable_peer(self):
        """端到端（mock 网络）：可达不触发回调；连续失联达阈值 → 接线回调打离线日志。"""
        import contextlib
        import io
        watch = migration.PeerWatch(peers=["http://peer.example:5003"],
                                    on_peer_down=self.main._on_peer_down)
        with mock.patch.object(migration.requests, "get",
                               return_value=mock.MagicMock(status_code=200)):
            snaps = watch.check_peers()
        self.assertTrue(snaps[0]["alive"])
        # 记账直接置阈值-1，下一轮失联即达阈值（等价连续 3 次失败的最后一轮）
        watch._fail_counts["http://peer.example:5003"] = watch.fail_threshold - 1
        buf = io.StringIO()
        with mock.patch.object(migration.requests, "get",
                               side_effect=ConnectionError("down")), \
                contextlib.redirect_stdout(buf):
            watch.check_peers()
        self.assertIn("🚨 [守望] 对端 http://peer.example:5003 离线", buf.getvalue())


def _make_sqlite(path, sql):
    import sqlite3
    conn = sqlite3.connect(path)
    conn.execute(sql)
    conn.commit()
    conn.close()


class SoulV2BundleTests(unittest.TestCase):
    """#319 批 1：export_bundle(v2=True) 清单单一事实源 / soul_meta /
    integrity 前检 / import sha256 校验 / 导入前自动备份。"""

    def _make_full_state(self, base_dir):
        """典型灵魂态：核档（真 sqlite）+ 扩展档 + 不迁档 + 备份残迹。"""
        os.makedirs(os.path.join(base_dir, "conversations"), exist_ok=True)
        _make_sqlite(os.path.join(base_dir, "long_term.db"),
                     "CREATE TABLE memories (id INTEGER PRIMARY KEY)")
        _make_sqlite(os.path.join(base_dir, "relationship.db"),
                     "CREATE TABLE relationship (user_id TEXT PRIMARY KEY)")
        _make_sqlite(os.path.join(base_dir, "todos.db"),
                     "CREATE TABLE todos (id INTEGER PRIMARY KEY)")
        _write(os.path.join(base_dir, "identity.json"), '{"current_level": "Lv.3"}')
        _write(os.path.join(base_dir, "ui_pref.json"), '{"exit": "ask"}')
        _write(os.path.join(base_dir, "user_location.json"), '{"city": "杭州"}')
        _write(os.path.join(base_dir, "history_qq.json"), '[{"role": "user"}]')
        _write(os.path.join(base_dir, "conversations", "web_history.json"), '[]')
        # 不迁档（default deny 应全部挡在包外）
        _write(os.path.join(base_dir, "trace.db"), "junk")
        _write(os.path.join(base_dir, "recent_actions.json"), "[]")
        _write(os.path.join(base_dir, "napcat_fire_x.log"), "log")
        _write(os.path.join(base_dir, "identity.json.bak-20261009"), "{}")

    def test_export_v2_contains_core_ext_meta_and_excludes_not_soul(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_full_state(state)
            res = migration.export_bundle(path=os.path.join(tmp, "soul.zip"),
                                          base_dir=state, v2=True)
            self.assertTrue(res["ok"])
            with zipfile.ZipFile(res["path"]) as zf:
                names = set(zf.namelist())
            for expected in ("identity.json", "relationship.db", "long_term.db",
                             "user_location.json",                    # 核
                             "todos.db", "history_qq.json",
                             "conversations/web_history.json",        # 扩展
                             "MANIFEST.txt", "soul_meta.json"):
                self.assertIn(expected, names, f"缺少 {expected}")
            for banned in ("trace.db", "recent_actions.json",
                           "napcat_fire_x.log", "identity.json.bak-20261009",
                           ".env",
                           "ui_pref.json"):   # 2026-10-16 拍板：设备偏好不进核
                self.assertNotIn(banned, names, banned)

    def test_export_v2_soul_meta_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_full_state(state)
            res = migration.export_bundle(path=os.path.join(tmp, "soul.zip"),
                                          base_dir=state, v2=True,
                                          device_id="dev-x")
            self.assertEqual(res["meta"]["version"], 2)
            self.assertEqual(res["meta"]["device_id"], "dev-x")
            self.assertTrue(res["meta"]["exported_at"])
            self.assertTrue(res["meta"]["include_extensions"])
            for rel, entry in res["meta"]["files"].items():
                self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$", rel)
                self.assertGreater(entry["bytes"], 0, rel)
            # 包内 soul_meta.json 与返回值一致
            with zipfile.ZipFile(res["path"]) as zf:
                on_disk = json.loads(zf.read("soul_meta.json").decode("utf-8"))
            self.assertEqual(on_disk, res["meta"])

    def test_export_v2_include_extensions_false_only_core(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_full_state(state)
            res = migration.export_bundle(path=os.path.join(tmp, "soul.zip"),
                                          base_dir=state, v2=True,
                                          include_extensions=False)
            for expected in ("identity.json", "relationship.db", "long_term.db",
                             "user_location.json"):
                self.assertIn(expected, res["files"], expected)
            for banned in ("todos.db", "mood.db", "history_qq.json",
                           "conversations/web_history.json",
                           "ui_pref.json"):   # 设备偏好不进核（含 core-only 包）
                self.assertNotIn(banned, res["files"], banned)
            self.assertFalse(res["meta"]["include_extensions"])

    def test_export_v2_manifest_lists_secret_keys_and_env_existence(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_full_state(state)
            env_file = _write(os.path.join(tmp, ".env"), f"K={FAKE_SECRET}\n")
            res = migration.export_bundle(path=os.path.join(tmp, "soul.zip"),
                                          base_dir=state, env_file=env_file,
                                          v2=True)
            with zipfile.ZipFile(res["path"]) as zf:
                manifest = zf.read("MANIFEST.txt").decode("utf-8")
            for key in migration.SECRET_KEYS:
                self.assertIn(key, manifest, f"MANIFEST 应列键名 {key}")
            self.assertIn(".env 存在性记录：是", manifest)
            self.assertNotIn(FAKE_SECRET, manifest)

    def test_export_v2_secret_value_never_enters_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_full_state(state)
            env_file = _write(os.path.join(tmp, ".env"),
                              f"DEEPSEEK_API_KEY={FAKE_SECRET}\nHA_TOKEN=ha-xyz\n")
            res = migration.export_bundle(path=os.path.join(tmp, "soul.zip"),
                                          base_dir=state, env_file=env_file,
                                          v2=True)
            with zipfile.ZipFile(res["path"]) as zf:
                for info in zf.infolist():
                    content = zf.read(info).decode("utf-8", errors="ignore")
                    self.assertNotIn(FAKE_SECRET, content, info.filename)
                    self.assertNotIn("ha-xyz", content, info.filename)

    def test_export_v2_refuses_damaged_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_full_state(state)
            _write(os.path.join(state, "long_term.db"), b"not-a-sqlite-file")
            out = os.path.join(tmp, "soul.zip")
            res = migration.export_bundle(path=out, base_dir=state, v2=True)
            self.assertFalse(res["ok"])
            self.assertIn("损伤", res["report"])
            self.assertIn("long_term.db", res["report"])
            self.assertIsNone(res["path"])
            self.assertFalse(os.path.exists(out))  # 拒绝打包=包不落盘

    def test_export_v2_reads_single_source_manifest(self):
        """单一事实源实锚：v2 导出确实调 soul_manifest.soul_targets 取清单。"""
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            os.makedirs(state)
            _write(os.path.join(state, "identity.json"), "{}")
            with mock.patch.object(soul_manifest, "soul_targets",
                                   return_value=["identity.json"]) as mst:
                res = migration.export_bundle(path=os.path.join(tmp, "soul.zip"),
                                              base_dir=state, v2=True)
            mst.assert_called_once_with(state, include_extensions=True)
            self.assertEqual(res["files"], ["identity.json"])

    @staticmethod
    def _rebuild_zip(src_zip, out_zip, mutate=None):
        """重建 zip（篡改/加成员/删成员用）：mutate(dict name→bytes 或 None) 。"""
        with zipfile.ZipFile(src_zip) as zf:
            contents = {n: zf.read(n) for n in zf.namelist()}
        if mutate:
            contents = mutate(contents)
        with zipfile.ZipFile(out_zip, "w") as zf:
            for n, c in contents.items():
                zf.writestr(n, c)
        return out_zip

    def test_import_v2_rejects_tampered_member_zero_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_full_state(state)
            res = migration.export_bundle(path=os.path.join(tmp, "soul.zip"),
                                          base_dir=state, v2=True)
            evil = self._rebuild_zip(
                res["path"], os.path.join(tmp, "evil.zip"),
                lambda c: {**c, "identity.json": b'{"current_level": "Lv.9"}'})
            target = os.path.join(tmp, "restore", "agent_state")
            imp = migration.import_bundle(evil, base_dir=target)
            self.assertFalse(imp["ok"])
            self.assertEqual(imp["restored"], [])
            self.assertIn("sha256", imp["report"])
            self.assertIn("identity.json", imp["report"])
            # 零落盘：目标目录一个文件都没写
            self.assertFalse(os.path.exists(os.path.join(target, "identity.json")))

    def test_import_v2_rejects_unlisted_extra_member(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_full_state(state)
            res = migration.export_bundle(path=os.path.join(tmp, "soul.zip"),
                                          base_dir=state, v2=True)
            evil = self._rebuild_zip(
                res["path"], os.path.join(tmp, "evil.zip"),
                lambda c: {**c, "agent_state/evil.txt": b"pwned"})
            imp = migration.import_bundle(evil, base_dir=os.path.join(tmp, "dst"))
            self.assertFalse(imp["ok"])
            self.assertIn("不在 soul_meta 清单", imp["report"])

    def test_import_v2_rejects_missing_member(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_full_state(state)
            res = migration.export_bundle(path=os.path.join(tmp, "soul.zip"),
                                          base_dir=state, v2=True)
            evil = self._rebuild_zip(
                res["path"], os.path.join(tmp, "evil.zip"),
                lambda c: {n: v for n, v in c.items() if n != "identity.json"})
            imp = migration.import_bundle(evil, base_dir=os.path.join(tmp, "dst"))
            self.assertFalse(imp["ok"])
            self.assertIn("清单有但包内缺失", imp["report"])
            self.assertIn("identity.json", imp["report"])

    def test_import_v2_corrupt_meta_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_full_state(state)
            res = migration.export_bundle(path=os.path.join(tmp, "soul.zip"),
                                          base_dir=state, v2=True)
            evil = self._rebuild_zip(
                res["path"], os.path.join(tmp, "evil.zip"),
                lambda c: {**c, "soul_meta.json": b"not-json{{"})
            imp = migration.import_bundle(evil, base_dir=os.path.join(tmp, "dst"))
            self.assertFalse(imp["ok"])
            self.assertIn("校验失败", imp["report"])
            self.assertEqual(imp["restored"], [])

    def test_import_auto_backup_before_overwrite(self):
        """导入前自动备份：既有数据全目录 zip 留底，旧内容可从备份取回。"""
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_full_state(state)
            res = migration.export_bundle(path=os.path.join(tmp, "soul.zip"),
                                          base_dir=state, v2=True)

            troot = os.path.join(tmp, "restore")
            target = os.path.join(troot, "agent_state")
            old_identity = '{"current_level": "Lv.1"}'
            _write(os.path.join(target, "identity.json"), old_identity)

            imp = migration.import_bundle(res["path"], base_dir=target,
                                          overwrite=True)
            self.assertTrue(imp["ok"])
            self.assertIsNotNone(imp["backup"])
            self.assertTrue(os.path.isfile(imp["backup"]))
            with zipfile.ZipFile(imp["backup"]) as zf:
                self.assertIn("identity.json", zf.namelist())
                self.assertEqual(zf.read("identity.json").decode("utf-8"),
                                 old_identity)
            # 覆盖生效=新内容
            with open(os.path.join(target, "identity.json"), encoding="utf-8") as f:
                self.assertEqual(f.read(), '{"current_level": "Lv.3"}')

    def test_import_v2_backup_skipped_for_empty_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            self._make_full_state(state)
            res = migration.export_bundle(path=os.path.join(tmp, "soul.zip"),
                                          base_dir=state, v2=True)
            target = os.path.join(tmp, "fresh_machine", "agent_state")
            imp = migration.import_bundle(res["path"], base_dir=target)
            self.assertTrue(imp["ok"])
            self.assertIsNone(imp["backup"])

    def test_import_v1_bundle_still_works_and_gets_backup(self):
        """向后兼容：v1 旧包（无 soul_meta）照常导入；自动备份同样生效。"""
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "agent_state")
            _make_soul_state(state)
            path = migration.export_bundle(base_dir=state,
                                           path=os.path.join(tmp, "v1.zip"))
            troot = os.path.join(tmp, "restore")
            target = os.path.join(troot, "agent_state")
            imp = migration.import_bundle(path, base_dir=target,
                                          overwrite=True)
            self.assertTrue(imp["ok"])
            self.assertIn("identity.json", imp["restored"])
            self.assertNotIn("sha256", imp["report"])  # v1 无 meta：无 sha256 行
            self.assertIsNone(imp["backup"])  # 空目标不备份


class SoulMigrationAcceptanceTests(unittest.TestCase):
    """批 1 唯一验收门：单机跨目录迁移 → 行为等价
    （身份 / 记忆召回 / 关系值 / 称呼全活）。export → 模拟新机（空
    agent_state + 新 DATA_ROOT）→ import → 用真实属主模块逐项验活。"""

    def test_cross_directory_migration_behavior_equivalence(self):
        from agent_state.state_manager import StateManager
        import relationship
        with tempfile.TemporaryDirectory() as tmp:
            # ---- 源机：造一个"活"的灵魂 ----
            src = os.path.join(tmp, "machine_a", "agent_state")
            sm_src = StateManager(base_dir=src)
            sm_src.save_memory("fact", "主人喜欢喝冰拿铁")
            sm_src.save_user_location("杭州", "西湖区")
            _write(os.path.join(src, "identity.json"), json.dumps(
                {"current_level": "Lv.3", "owner": "10001",
                 "display_name": "小橘", "is_adults": True,
                 "updated_at": "2026-10-14 12:00:00"}, ensure_ascii=False))
            _write(os.path.join(src, "ui_pref.json"),
                   '{"exit": "ask", "dev_mode_on": true}')
            with mock.patch.dict(os.environ, {
                    "XIAOJU3_RELATIONSHIP_DB_PATH":
                        os.path.join(src, "relationship.db")}):
                relationship.set_call_name("10001", "小讯")
                relationship.observe_rel("10001", "谢谢你今天帮大忙了")
                src_ctx = relationship.get_context("10001")
            self.assertEqual(src_ctx["prefs"].get("称呼"), "小讯")
            self.assertGreater(src_ctx["affinity"], 0)  # 关系值是"活"的

            # ---- export（v2 全档）----
            res = migration.export_bundle(path=os.path.join(tmp, "soul.zip"),
                                          base_dir=src, v2=True,
                                          device_id="machine-a")
            self.assertTrue(res["ok"], res.get("report"))

            # ---- 新机：空 agent_state（新 DATA_ROOT 树下）----
            dst = os.path.join(tmp, "machine_b", "agent_state")
            self.assertFalse(os.path.exists(dst))
            imp = migration.import_bundle(res["path"], base_dir=dst)
            self.assertTrue(imp["ok"])
            self.assertEqual(imp["skipped"], [])

            # ---- 行为等价五连 ----
            # ① 身份：等级 + 显示名全活
            with open(os.path.join(dst, "identity.json"), encoding="utf-8") as f:
                ident = json.loads(f.read())
            self.assertEqual(ident["current_level"], "Lv.3")
            self.assertEqual(ident["display_name"], "小橘")
            self.assertEqual(ident["owner"], "10001")
            # ② 记忆召回：真召回链（种子/回退均可）能想起迁前记忆
            sm_dst = StateManager(base_dir=dst)
            recalled = sm_dst.recall_memories("拿铁")
            self.assertTrue(any("冰拿铁" in content for _cat, content in recalled),
                            recalled)
            # ③④ 关系值 + 称呼：affinity 等值、称呼 KV 活
            with mock.patch.dict(os.environ, {
                    "XIAOJU3_RELATIONSHIP_DB_PATH":
                        os.path.join(dst, "relationship.db")}):
                dst_ctx = relationship.get_context("10001")
            self.assertEqual(dst_ctx["prefs"].get("称呼"), "小讯")
            self.assertAlmostEqual(dst_ctx["affinity"], src_ctx["affinity"])
            # Windows：get_context 不关连接（relationship 既有模式），句柄
            # 需回收后才释放文件锁，否则 TemporaryDirectory 清理报 WinError 32
            gc.collect()
            # ⑤ 位置：字节等价可读（ui_pref 已移出核——2026-10-16 拍板，
            #    设备偏好跟设备走，迁移后新机 ui_pref 缺省=预期行为）
            self.assertFalse(os.path.exists(os.path.join(dst, "ui_pref.json")))
            for rel in ("user_location.json",):
                with open(os.path.join(src, *rel.split("/")), "rb") as f1, \
                        open(os.path.join(dst, *rel.split("/")), "rb") as f2:
                    self.assertEqual(f1.read(), f2.read(), rel)
            self.assertEqual(sm_dst.get_user_location(),
                             sm_src.get_user_location())


if __name__ == "__main__":
    unittest.main()
