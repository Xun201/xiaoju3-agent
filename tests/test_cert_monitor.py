# -*- coding: utf-8 -*-
"""P1 中继证书监控回归锚（2026-11-05 老板批复批）。

链路：心跳 6h 节流探测 TLS notAfter → <14 天落 agent_state/cert_alert.json
→ /api/status.cert_alert 下发 → console.js 微信式通告栏显示。
全离线（mock cert_days_left，绝不碰真实中继）；覆盖健康静默、warn/critical
双档落盘、节流与探测失败旁路、dashboard 轻读、前端 DOM 锚。
"""
import json
import os
import tempfile
import unittest
from unittest import mock

import cert_monitor as cm

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CertMonitorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.alert = os.path.join(self.tmp.name, "cert_alert.json")
        patcher = mock.patch.object(cm, "_ALERT_FILE", self.alert)
        patcher.start()
        self.addCleanup(patcher.stop)
        cm._state["next_probe"] = 0.0

    def test_healthy_silent_and_no_alert_file(self):
        with mock.patch.object(cm, "cert_days_left", return_value=(3645, None)):
            self.assertIsNone(cm.heartbeat_tick(now=1000.0))
        self.assertFalse(os.path.exists(self.alert))
        self.assertIsNone(cm.get_status())

    def test_warn_and_critical_persist(self):
        for days, level in ((10, "warn"), (3, "critical")):
            cm._state["next_probe"] = 0.0
            with mock.patch.object(cm, "cert_days_left", return_value=(days, None)):
                note = cm.heartbeat_tick(now=2000.0)
            self.assertIn("中继证书", note)
            data = cm.get_status()
            self.assertEqual(data["days_left"], days)
            self.assertEqual(data["level"], level)

    def test_healthy_clears_stale_alert(self):
        with open(self.alert, "w", encoding="utf-8") as f:
            json.dump({"days_left": 3, "level": "critical"}, f)
        with mock.patch.object(cm, "cert_days_left", return_value=(3645, None)):
            cm.heartbeat_tick(now=1000.0)
        self.assertFalse(os.path.exists(self.alert), "续签后应自动清除历史告警")

    def test_throttle_and_probe_failure_silent(self):
        cm._state["next_probe"] = 5000.0
        self.assertIsNone(cm.heartbeat_tick(now=1000.0))
        cm._state["next_probe"] = 0.0
        with mock.patch.object(cm, "cert_days_left", return_value=(None, "offline")):
            self.assertIsNone(cm.heartbeat_tick(now=1000.0))
        self.assertFalse(os.path.exists(self.alert))

    def test_dashboard_reads_alert(self):
        with open(self.alert, "w", encoding="utf-8") as f:
            json.dump({"days_left": 5, "level": "critical",
                       "host": "198.18.6.73"}, f)
        import xiaoju3_dashboard as dashboard
        self.assertEqual(dashboard._read_cert_alert()["days_left"], 5)

    def test_api_status_exposes_cert_alert_field(self):
        import xiaoju3_dashboard as dashboard
        with open(self.alert, "w", encoding="utf-8") as f:
            json.dump({"days_left": 9, "level": "warn",
                       "host": "198.18.6.73"}, f)
        data = dashboard.app.test_client().get("/api/status").get_json()["data"]
        self.assertIn("cert_alert", data)
        self.assertEqual(data["cert_alert"]["days_left"], 9)

    def test_frontend_banner_anchor(self):
        with open(os.path.join(PROJECT_ROOT, "index.html"), encoding="utf-8") as f:
            html = f.read()
        with open(os.path.join(PROJECT_ROOT, "console.js"), encoding="utf-8") as f:
            js = f.read()
        self.assertIn('id="cert-alert-bar"', html)
        self.assertIn("__renderCertAlert(d.cert_alert)", js)
        self.assertIn("hidden", html.split("cert-alert-bar")[1][:200])


if __name__ == "__main__":
    unittest.main()
