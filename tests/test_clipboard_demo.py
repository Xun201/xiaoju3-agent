"""手机→电脑剪贴板接口测试（离线：不碰真实剪贴板，write 用 mock）。

覆盖：正常文本写入、空/缺字段 400、超长 400、写入失败 500、手机端按钮静态在位。
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import xiaoju3_dashboard as dashboard


class ClipboardSetTests(unittest.TestCase):
    def setUp(self):
        self.client = dashboard.app.test_client()

    def test_set_ok_calls_writer(self):
        with mock.patch.object(dashboard, "_set_system_clipboard",
                               return_value=True) as m:
            r = self.client.post("/api/clipboard/set", json={"text": "hello 电脑"})
        self.assertEqual(r.status_code, 200)
        j = r.get_json()
        self.assertEqual(j["code"], 200)
        self.assertEqual(j["data"]["chars"], len("hello 电脑"))
        m.assert_called_once_with("hello 电脑")

    def test_empty_text_rejected(self):
        r = self.client.post("/api/clipboard/set", json={"text": "   "})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["code"], 400)

    def test_missing_text_rejected(self):
        r = self.client.post("/api/clipboard/set", json={})
        self.assertEqual(r.status_code, 400)

    def test_writer_failure_returns_500(self):
        with mock.patch.object(dashboard, "_set_system_clipboard",
                               return_value=False):
            r = self.client.post("/api/clipboard/set", json={"text": "x"})
        self.assertEqual(r.status_code, 500)

    def test_too_long_rejected(self):
        r = self.client.post("/api/clipboard/set", json={"text": "x" * 100001})
        self.assertEqual(r.status_code, 400)

    def test_mobile_button_present(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        html = open(os.path.join(root, "mobile.html"), encoding="utf-8").read()
        js = open(os.path.join(root, "mobile_app.js"), encoding="utf-8").read()
        self.assertIn("mClipBtn", html)
        self.assertIn("/api/clipboard/set", js)


if __name__ == "__main__":
    unittest.main()
