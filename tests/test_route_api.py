"""端云路由状态灯接口测试（离线：snapshot 用 mock）。

覆盖：GET /api/route/status 返回结构、控制台灯与轮询静态在位。
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import xiaoju3_dashboard as dashboard
import route_state


class RouteStatusApiTests(unittest.TestCase):
    def setUp(self):
        self.client = dashboard.app.test_client()

    def _mock_snap(self, data):
        return mock.patch.object(route_state, "snapshot", return_value=data)

    def test_status_returns_snapshot(self):
        fake = {"mode": "local", "cloud_ok": False, "local_model_ok": True,
                "changed_at": "2026-12-01 19:00:00", "reason": "云端不通，本地模型在跑"}
        with self._mock_snap(fake):
            r = self.client.get("/api/route/status")
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertEqual(j["code"], 200)
        self.assertEqual(j["data"]["mode"], "local")

    def test_unknown_mode_passthrough(self):
        fake = {"mode": "unknown", "cloud_ok": None, "local_model_ok": None,
                "changed_at": None, "reason": "都未知"}
        with self._mock_snap(fake):
            j = self.client.get("/api/route/status").get_json()
        self.assertEqual(j["data"]["mode"], "unknown")
        self.assertIsNone(j["data"]["cloud_ok"])

    def test_console_lamp_wired(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        html = open(os.path.join(root, "index.html"), encoding="utf-8").read()
        js = open(os.path.join(root, "console.js"), encoding="utf-8").read()
        self.assertIn("route-lamp", html)
        self.assertIn("/api/route/status", js)


if __name__ == "__main__":
    unittest.main()
