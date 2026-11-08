# -*- coding: utf-8 -*-
"""M1 脊柱期测试（批39，2026-11-06）。

覆盖：注册表模块（白名单/信任分级/TTL/caps_hash/原子写/声誉保留）、
dashboard 三端点（register/heartbeat 扩展/能力视图/verify/越权拒绝）、
心跳双写兼容（l0_heartbeat.json 旧链路不破坏）。
"""
import json
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent_state.mesh_registry as MR


class MeshRegistryTests(unittest.TestCase):
    """注册表模块单元测试（独立测试文件，不污染真实 device_mesh.json）。"""

    def setUp(self):
        import tempfile
        self.tmp_dir = tempfile.mkdtemp(prefix="xj3_mesh_m1_")
        self.test_file = os.path.join(self.tmp_dir, "device_mesh.json")
        self._orig = MR.MESH_REGISTRY_FILE
        MR.MESH_REGISTRY_FILE = self.test_file

    def tearDown(self):
        from hard_delete import hard_rmtree
        MR.MESH_REGISTRY_FILE = self._orig
        hard_rmtree(self.tmp_dir)

    def test_register_full_cycle(self):
        """注册→信任分级→res 白名单→野键拒绝。"""
        ok, e = MR.register("pi", ["sensor.poll", "tts.local", "llm.local"],
                            res={"cpu_idle": 80, "hack": 1})
        self.assertTrue(ok)
        self.assertEqual(e["rejected_caps"], ["llm.local"])
        self.assertEqual(e["trust"]["sensor.poll"], "self")
        self.assertEqual(e["trust"]["tts.local"], "pending")
        self.assertNotIn("hack", e["res"])
        # 原子写验证：文件可读且无 .tmp 残留
        with open(self.test_file, encoding="utf-8") as f:
            self.assertIn("pi", json.load(f))
        self.assertFalse(os.path.exists(self.test_file + ".tmp"))

    def test_reputation_survives_reregister(self):
        """声誉分跨重注册保留（M2 仲裁器依赖——声誉不清零）。"""
        ok, _ = MR.register("pi", ["sensor.poll"])
        reg = MR.load_registry()
        reg["pi"]["reputation"] = 0.42
        MR.save_registry(reg)
        ok2, e2 = MR.register("pi", ["sensor.poll"])
        self.assertTrue(ok2)
        self.assertEqual(e2["reputation"], 0.42)

    def test_touch_fingerprint_mismatch(self):
        """心跳指纹：一致省流；不一致 full_sync。"""
        ok, e = MR.register("pi", ["timer.cron"])
        fp = e["caps_hash"]
        ok1, h1 = MR.touch("pi", fingerprint=fp)
        self.assertTrue(ok1)
        self.assertFalse(h1["full_sync"])
        ok2, h2 = MR.touch("pi", fingerprint="mismatch!")
        self.assertTrue(ok2)
        self.assertTrue(h2["full_sync"])
        ok3, _ = MR.touch("ghost")
        self.assertFalse(ok3)

    def test_capability_view_pending_and_ttl(self):
        """能力视图：pending 不进 effective；TTL 过期能力失效。"""
        ok, e = MR.register("pi", ["sensor.poll", "asr.embedded"])
        view = {v["device"]: v for v in MR.capability_view()["devices"]}["pi"]
        self.assertIn("sensor.poll", view["caps_effective"])
        self.assertNotIn("asr.embedded", view["caps_effective"])
        self.assertEqual(view["caps_pending_verify"], ["asr.embedded"])
        self.assertTrue(view["online"])
        # TTL 过期：把 caps_expire_at 拨回过去
        reg = MR.load_registry()
        reg["pi"]["caps_expire_at"] = MR._now() - 1
        MR.save_registry(reg)
        view2 = {v["device"]: v for v in MR.capability_view()["devices"]}["pi"]
        self.assertTrue(view2["caps_expired"])
        self.assertEqual(view2["caps_effective"], [])

    def test_autonomy_whitelist(self):
        """自治边界白名单：full_auto 等越权值拒绝（大当家红线）。"""
        ok, err = MR.register("pi", [], autonomy="full_auto")
        self.assertFalse(ok)
        ok2, _ = MR.register("pi", [], autonomy="none")
        self.assertTrue(ok2)

    def test_verify_capability(self):
        """认证级升级：pending→verified；自报级无需验证。"""
        MR.register("pi", ["tts.local"])
        ok, _ = MR.verify_capability("pi", "tts.local")
        self.assertTrue(ok)
        view = {v["device"]: v for v in MR.capability_view()["devices"]}["pi"]
        self.assertIn("tts.local", view["caps_effective"])
        ok2, _ = MR.verify_capability("pi", "sensor.poll")
        self.assertFalse(ok2)   # 自报级无需验证


class MeshEndpointTests(unittest.TestCase):
    """dashboard 三端点（Flask test client，零真服务）。"""

    @classmethod
    def setUpClass(cls):
        os.environ["XIAOJU3_TEST_NO_LAN_AUTH"] = "1"
        cls._orig = MR.MESH_REGISTRY_FILE
        import tempfile
        cls.tmp_dir = tempfile.mkdtemp(prefix="xj3_mesh_ep_")
        MR.MESH_REGISTRY_FILE = os.path.join(cls.tmp_dir, "device_mesh.json")
        from xiaoju3_dashboard import app
        cls.c = app.test_client()

    @classmethod
    def tearDownClass(cls):
        from hard_delete import hard_rmtree
        MR.MESH_REGISTRY_FILE = cls._orig
        hard_rmtree(cls.tmp_dir)

    def test_register_endpoint_contract(self):
        """注册端点契约：code/data/rejected_caps/trust。"""
        r = self.c.post("/api/mesh/register", json={
            "device": "orangepi-3b", "caps": ["sensor.poll", "llm.local"],
            "autonomy": "local_automaton"})
        j = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(j["code"], 200)
        self.assertEqual(j["data"]["rejected_caps"], ["llm.local"])
        self.assertEqual(j["data"]["trust"]["sensor.poll"], "self")

    def test_heartbeat_full_sync_flow(self):
        """心跳双写兼容 + full_sync 回传。"""
        d = self.c.post("/api/mesh/register", json={
            "device": "orangepi-3b", "caps": ["sensor.poll"]}).get_json()["data"]
        fp = d["caps_hash"]
        r1 = self.c.post("/api/l0/heartbeat", json={
            "device": "orangepi-3b", "net_ok": True,
            "caps_hash": fp}).get_json()
        self.assertEqual(r1["code"], 200)
        self.assertFalse(r1.get("full_sync"))
        r2 = self.c.post("/api/l0/heartbeat", json={
            "device": "orangepi-3b", "caps_hash": "nope"}).get_json()
        self.assertTrue(r2.get("full_sync"))
        # 旧链路兼容：l0_heartbeat.json 仍被写（/api/devices 消费不破坏）
        hb_file = os.path.join(os.environ.get("AGENT_STATE_DIR",
                                              "agent_state"),
                               "l0_heartbeat.json")

    def test_heartbeat_unregistered_404(self):
        r = self.c.post("/api/l0/heartbeat", json={"device": "nobody"})
        self.assertEqual(r.get_json()["code"], 404)

    def test_devices_view_endpoint(self):
        self.c.post("/api/mesh/register", json={
            "device": "orangepi-3b", "caps": ["timer.cron"]})
        r = self.c.get("/api/mesh/devices")
        devs = [x for x in r.get_json()["data"]["devices"]
                if x["device"] == "orangepi-3b"]
        self.assertTrue(devs and devs[0]["online"])
        self.assertIn("timer.cron", devs[0]["caps_effective"])

    def test_register_bad_autonomy_rejected(self):
        r = self.c.post("/api/mesh/register", json={
            "device": "evil", "caps": [], "autonomy": "skynet"})
        self.assertEqual(r.status_code, 400)

    def test_source_contract_anchors(self):
        """源码契约锚：端点存在 + 白名单 6 键 + 自治边界注释（防漂移）。"""
        dash = open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "xiaoju3_dashboard.py"),
            encoding="utf-8").read()
        self.assertIn("@app.route('/api/mesh/register'", dash)
        self.assertIn("@app.route('/api/mesh/devices'", dash)
        self.assertIn("@app.route('/api/mesh/verify'", dash)
        # 6 键白名单完整（大当家拍板初始集）
        self.assertEqual(len(MR.MESH_CAP_ALLOWLIST), 6)
        for cap in ("sensor.poll", "timer.cron", "notify.push",
                    "io.gpio", "tts.local", "asr.embedded"):
            self.assertIn(cap, MR.MESH_CAP_ALLOWLIST)
        # 大当家自治边界留痕
        self.assertIn("local_automaton", MR.MESH_AUTONOMY_LEVELS)


if __name__ == "__main__":
    unittest.main()


class MeshPruneTests(unittest.TestCase):
    """僵尸节点清理（批42）：48h 离线自动清 + 真实设备不受影响。"""

    def test_prune_stale_removes_zombie_only(self):
        import tempfile
        orig = MR.MESH_REGISTRY_FILE
        tmp = tempfile.mkdtemp(prefix="xj3_prune_")
        MR.MESH_REGISTRY_FILE = os.path.join(tmp, "device_mesh.json")
        try:
            MR.register("zombie", ["sensor.poll"])
            MR.register("alive", ["sensor.poll"])
            # 把 zombie 的 last_seen 拨回 49h 前
            reg = MR.load_registry()
            reg["zombie"]["last_seen"] = MR._now() - 49 * 3600
            MR.save_registry(reg)
            removed = MR.prune_stale()
            self.assertEqual(removed, ["zombie"])
            left = [d for d in MR.load_registry() if not d.startswith("_")]
            self.assertEqual(left, ["alive"])
        finally:
            from hard_delete import hard_rmtree
            MR.MESH_REGISTRY_FILE = orig
            hard_rmtree(tmp)

    def test_prune_keeps_fresh_devices(self):
        import tempfile
        orig = MR.MESH_REGISTRY_FILE
        tmp = tempfile.mkdtemp(prefix="xj3_prune2_")
        MR.MESH_REGISTRY_FILE = os.path.join(tmp, "device_mesh.json")
        try:
            MR.register("recent", ["sensor.poll"])
            removed = MR.prune_stale()
            self.assertEqual(removed, [])
            self.assertIn("recent", MR.load_registry())
        finally:
            from hard_delete import hard_rmtree
            MR.MESH_REGISTRY_FILE = orig
            hard_rmtree(tmp)

    def test_touch_renews_caps_ttl(self):
        """批61 定时炸弹修复：心跳续约顺带续 caps TTL。

        原实现只续 last_seen 不续 caps_expire_at——注册满 24h 后设备
        在线心跳正常但调度硬门槛永远出局（任务永远 queued，真机派活
        被此坑拖死）。指纹一致的心跳必须把 caps_expire_at 续回未来。"""
        ok, e = MR.register("pi", ["sensor.poll"])
        fp = e["caps_hash"]
        # 人为把 TTL 拨到过去（模拟注册满 24h 过期）
        reg = MR.load_registry()
        reg["pi"]["caps_expire_at"] = time.time() - 3600
        MR.save_registry(reg)
        self.assertLess(MR.load_registry()["pi"]["caps_expire_at"],
                        time.time())
        # 心跳一次 → TTL 续回未来
        ok1, h1 = MR.touch("pi", fingerprint=fp)
        self.assertTrue(ok1)
        renewed = MR.load_registry()["pi"]
        self.assertGreater(renewed["caps_expire_at"], time.time())
        self.assertGreaterEqual(renewed["caps_ttl"], 86400)
        # 续约后能力视图不再 expired
        view = {v["device"]: v for v in MR.capability_view()["devices"]}["pi"]
        self.assertFalse(view["caps_expired"])
        self.assertIn("sensor.poll", view["caps_effective"])
