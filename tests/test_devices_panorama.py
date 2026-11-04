# -*- coding: utf-8 -*-
"""S1-2 设备状态全景图测试（2026-11-04 老板令）。

锚四组：
  A. /api/devices 三源合一结构（PC/隧道/手机/心跳设备）
  B. 心跳时效判定（stale<=90 在线，>90 离线，如实不猜）
  C. 异常降级（心跳文件损坏→空表不炸；tunnel 模块异常→offline 不炸）
  D. 契约形状（每设备必备 id/name/kind/online/net/stale/detail）
"""

import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class DevicesApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("XIAOJU3_ENV", "test")
        import xiaoju3_dashboard as d
        cls.dash = d
        cls.client = d.app.test_client()

    def _write_heartbeat(self, records):
        with open(self.dash.L0_HEARTBEAT_FILE, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False)

    def test_basic_structure_three_sources(self):
        """A. 响应含 PC/隧道/手机三类基础设备 + 契约形状齐。"""
        self._write_heartbeat({"orangepi-3b": {
            "last_seen": int(time.time()), "net_ok": True,
            "level": "L0", "caps": ["heartbeat"]}})
        r = self.client.get("/api/devices")
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertEqual(data["code"], 200)
        devs = data["data"]["devices"]
        kinds = {d["kind"] for d in devs}
        self.assertIn("pc", kinds)
        self.assertIn("tunnel", kinds)
        self.assertIn("phone", kinds)
        self.assertIn("orangepi", kinds)   # 心跳源
        for d in devs:   # D. 契约形状
            for k in ("id", "name", "kind", "online", "net", "stale", "detail"):
                self.assertIn(k, d)

    def test_fresh_heartbeat_online(self):
        """B1. 刚心跳（<90s）→ 在线 + wan-ok。"""
        self._write_heartbeat({"orangepi-3b": {
            "last_seen": int(time.time()) - 5, "net_ok": True,
            "level": "L0", "caps": []}})
        devs = self.client.get("/api/devices").get_json()["data"]["devices"]
        opi = next(d for d in devs if d["kind"] == "orangepi")
        self.assertTrue(opi["online"])
        self.assertEqual(opi["net"], "wan-ok")
        self.assertLessEqual(opi["stale"], 10)

    def test_stale_heartbeat_offline(self):
        """B2. 心跳 300s 前 → 如实离线。"""
        self._write_heartbeat({"orangepi-3b": {
            "last_seen": int(time.time()) - 300, "net_ok": True,
            "level": "L0", "caps": []}})
        devs = self.client.get("/api/devices").get_json()["data"]["devices"]
        opi = next(d for d in devs if d["kind"] == "orangepi")
        self.assertFalse(opi["online"])
        self.assertEqual(opi["net"], "offline")

    def test_corrupt_heartbeat_file_no_crash(self):
        """C1. 心跳文件损坏 → 基础三设备照常返回，不炸。"""
        with open(self.dash.L0_HEARTBEAT_FILE, "w", encoding="utf-8") as f:
            f.write("{broken json!!")
        r = self.client.get("/api/devices")
        self.assertEqual(r.status_code, 200)
        kinds = {d["kind"] for d in r.get_json()["data"]["devices"]}
        self.assertIn("pc", kinds)

    def test_selftest_device_naming(self):
        """心跳源非香橙派设备 → 通用 device 命名（不冒认）。"""
        self._write_heartbeat({"some-gateway": {
            "last_seen": int(time.time()), "net_ok": False,
            "level": "L1", "caps": []}})
        devs = self.client.get("/api/devices").get_json()["data"]["devices"]
        gw = next(d for d in devs if d["id"] == "some-gateway")
        self.assertEqual(gw["kind"], "device")
        self.assertEqual(gw["name"], "some-gateway")


if __name__ == "__main__":
    unittest.main()
