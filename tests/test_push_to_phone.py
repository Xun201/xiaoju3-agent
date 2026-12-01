"""电脑→手机推送接口测试（离线：事件总线 publish 用 mock）。

覆盖：正常推送、空文本 400、超长 400、控制台入口与手机监听静态在位。
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import xiaoju3_dashboard as dashboard


class PushToPhoneTests(unittest.TestCase):
    def setUp(self):
        self.client = dashboard.app.test_client()

    def test_push_ok(self):
        with mock.patch("ui_events.publish", return_value=1) as m:
            r = self.client.post("/api/push_to_phone",
                                 json={"text": "https://example.com 看这个"})
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertEqual(j["code"], 200)
        self.assertEqual(j["data"]["delivered"], 1)
        m.assert_called_once_with("phone_push", text="https://example.com 看这个")

    def test_empty_text_rejected(self):
        r = self.client.post("/api/push_to_phone", json={"text": "  "})
        self.assertEqual(r.status_code, 400)

    def test_missing_text_rejected(self):
        r = self.client.post("/api/push_to_phone", json={})
        self.assertEqual(r.status_code, 400)

    def test_too_long_rejected(self):
        r = self.client.post("/api/push_to_phone", json={"text": "x" * 20001})
        self.assertEqual(r.status_code, 400)

    def test_console_and_mobile_wired(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        html = open(os.path.join(root, "index.html"), encoding="utf-8").read()
        js = open(os.path.join(root, "console.js"), encoding="utf-8").read()
        mob = open(os.path.join(root, "mobile_app.js"), encoding="utf-8").read()
        self.assertIn("push-phone-entry", html)
        self.assertIn("/api/push_to_phone", js)
        self.assertIn("phone_push", mob)


if __name__ == "__main__":
    unittest.main()
