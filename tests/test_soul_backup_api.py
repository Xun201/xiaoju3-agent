# -*- coding: utf-8 -*-
"""批82 soul backup 端点测试（WebDAV 备份 UI 后端）。

覆盖：缺口令 400 / 导出成功 200+uploaded=false(WebDAV 未配置 note) /
WebDAV 上传成功 / WebDAV 失败诚实降级 / SoulPackError 400 / 令牌门在位。
全部 tmp + mock，零真网络零真生产数据。
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import xiaoju3_dashboard as dashboard


class SoulBackupEndpointTests(unittest.TestCase):
    """POST /api/soul/backup：导出+WebDAV 上传一步到位。"""

    def setUp(self):
        self.client = dashboard.app.test_client()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        # DATA_ROOT 指向 tmp（export_pack 把包落 DATA_ROOT/soul_backups）
        p = mock.patch.object(dashboard.paths, "DATA_ROOT", self._tmp.name)
        p.start()
        self.addCleanup(p.stop)

    def test_missing_passphrase_400(self):
        """口令缺失：400 人话（口令是恢复唯一钥匙）。"""
        r = self.client.post("/api/soul/backup", json={})
        self.assertEqual(r.status_code, 400)
        self.assertIn("passphrase", r.get_json()["error"])

    def test_export_ok_no_webdav(self):
        """WebDAV 未配置：导出成功+uploaded=false+note（不谎报云端成功）。"""
        # 生产 DATA_ROOT 下要有白名单文件才导得出——种一个
        agent_state = os.path.join(self._tmp.name, "agent_state")
        os.makedirs(agent_state, exist_ok=True)
        with open(os.path.join(agent_state, "preference.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"owner": "test"}, f)
        r = self.client.post("/api/soul/backup",
                             json={"passphrase": "pass-12345678",
                                   "upload": True})
        self.assertEqual(r.status_code, 200)
        d = r.get_json()["data"]
        self.assertFalse(d["uploaded"])
        self.assertIn("WebDAV 未配置", d.get("note", ""))
        self.assertGreaterEqual(d["files"], 1)
        # 本地包真落地
        self.assertTrue(os.path.isfile(
            os.path.join(self._tmp.name, "soul_backups", d["pack"])))

    def test_upload_success_path(self):
        """WebDAV 已配置：uploaded=true+remote 路径（webdav_client mock）。"""
        agent_state = os.path.join(self._tmp.name, "agent_state")
        os.makedirs(agent_state, exist_ok=True)
        with open(os.path.join(agent_state, "preference.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"owner": "test"}, f)
        import webdav_client as _real_wd
        with mock.patch.object(_real_wd, "enabled", return_value=True), \
                mock.patch.object(_real_wd, "backup_soul_pack") as mwd_bp:
            mwd_bp.return_value = "soul-20261110.pack"
            r = self.client.post("/api/soul/backup",
                                 json={"passphrase": "pass-12345678"})
        self.assertEqual(r.status_code, 200)
        d = r.get_json()["data"]
        self.assertTrue(d["uploaded"])
        self.assertEqual(d["remote"], "soul-20261110.pack")
        mwd_bp.assert_called_once()

    def test_upload_failure_honest_degrade(self):
        """WebDAV 上传炸：200+uploaded=false+note（本地包已留底=诚实）。"""
        agent_state = os.path.join(self._tmp.name, "agent_state")
        os.makedirs(agent_state, exist_ok=True)
        with open(os.path.join(agent_state, "preference.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"owner": "test"}, f)
        import webdav_client as _real_wd
        with mock.patch.object(_real_wd, "enabled", return_value=True), \
                mock.patch.object(_real_wd, "backup_soul_pack") as mwd_bp:
            mwd_bp.side_effect = _real_wd.WebDAVError("502 bad gateway")
            r = self.client.post("/api/soul/backup",
                                 json={"passphrase": "pass-12345678"})
        self.assertEqual(r.status_code, 200)
        d = r.get_json()["data"]
        self.assertFalse(d["uploaded"])
        self.assertIn("上传失败", d.get("note", ""))

    def test_token_gate_covers_backup(self):
        """/api/soul/backup 进敏感端点集合（含全部私有状态=最高敏）。"""
        self.assertTrue(
            dashboard._local_token_required("/api/soul/backup"))


if __name__ == "__main__":
    unittest.main()


class SoulBackupCreatorGateTests(unittest.TestCase):
    """creator 门禁（批83 红队修复回归）：灵魂包=最高敏，非 LV4 一律 403。

    身份注入形态与 test_dashboard 访客系列同款：guard 读 contextvars，
    测试用 patch 驱动 current_identity 返回值。fail-closed：身份链异常=403。
    """

    def setUp(self):
        self.client = dashboard.app.test_client()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        p = mock.patch.object(dashboard.paths, "DATA_ROOT", self._tmp.name)
        p.start()
        self.addCleanup(p.stop)
        agent_state = os.path.join(self._tmp.name, "agent_state")
        os.makedirs(agent_state, exist_ok=True)
        with open(os.path.join(agent_state, "preference.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"owner": "test"}, f)

    @staticmethod
    def _ident_ctx(ident):
        """身份上下文 patch（guard 经 identity_manager.current_identity 读）。"""
        from agent_state import identity_manager
        return mock.patch.object(identity_manager, "current_identity",
                                 return_value=ident)

    def test_lan_guest_403(self):
        """LAN 访客（非回环 IP、非中继、非 creator）：403 fail-closed。"""
        with self._ident_ctx("ID-G-712472"):
            r = self.client.post("/api/soul/backup",
                                 json={"passphrase": "x" * 10})
        self.assertEqual(r.status_code, 403)
        self.assertIn("LV4", r.get_json()["error"])

    def test_relay_guest_403(self):
        """中继访客（令牌门豁免路径）：creator 门禁仍挡——403。"""
        import xiaoju3_dashboard as _dash
        with self._ident_ctx(None):
            r = self.client.post("/api/soul/backup",
                                 json={"passphrase": "x" * 10},
                                 headers={_dash.RELAY_VIA_HEADER: "relay"})
        self.assertEqual(r.status_code, 403)

    def test_loopback_creator_200(self):
        """回环造物主：200 正常导出。"""
        with self._ident_ctx("ID-000001"):
            r = self.client.post("/api/soul/backup",
                                 json={"passphrase": "pass-12345678"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.get_json()["data"]["uploaded"])   # 无 WebDAV=本地

    def test_identity_chain_broken_403(self):
        """身份链异常：fail-closed 403（宁可拒，绝不放行）。"""
        from agent_state import identity_manager
        with mock.patch.object(identity_manager, "current_identity",
                               side_effect=RuntimeError("ctx broken")):
            r = self.client.post("/api/soul/backup",
                                 json={"passphrase": "x" * 10})
        self.assertEqual(r.status_code, 403)


class SoulBackupDryRunTests(unittest.TestCase):
    """批86：dry_run 演练形态（内存校验，零落盘零上传）。"""

    def setUp(self):
        self.client = dashboard.app.test_client()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        p = mock.patch.object(dashboard.paths, "DATA_ROOT", self._tmp.name)
        p.start()
        self.addCleanup(p.stop)
        agent_state = os.path.join(self._tmp.name, "agent_state")
        os.makedirs(agent_state, exist_ok=True)
        with open(os.path.join(agent_state, "preference.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"owner": "test"}, f)

    @staticmethod
    def _ident_ctx(ident):
        from agent_state import identity_manager
        return mock.patch.object(identity_manager, "current_identity",
                                 return_value=ident)

    def test_dry_run_no_file_no_upload(self):
        """dry_run=true：200+manifest，soul_backups 目录不产生任何包。"""
        with self._ident_ctx("ID-000001"):
            r = self.client.post("/api/soul/backup",
                                 json={"passphrase": "pass-12345678",
                                       "dry_run": True})
        self.assertEqual(r.status_code, 200)
        d = r.get_json()["data"]
        self.assertTrue(d["dry_run"])
        self.assertFalse(d["uploaded"])
        self.assertGreaterEqual(d["files"], 1)
        self.assertFalse(os.path.isdir(
            os.path.join(self._tmp.name, "soul_backups")))

    def test_dry_run_still_requires_creator(self):
        """dry_run 也过 creator 门禁（演练=读全部私有状态清单）。"""
        with self._ident_ctx(None):
            r = self.client.post("/api/soul/backup",
                                 json={"passphrase": "x" * 10,
                                       "dry_run": True})
        self.assertEqual(r.status_code, 403)
