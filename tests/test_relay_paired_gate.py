# test_relay_paired_gate.py - 锚（老板令 2026-12-03）：中继端点守门
# 改「按已配对设备身份放行」，废除来源歧视。
# - 桥签已验 + 身份=CREATOR_ID（已配对主设备）走中继 → 放行
# - 访客（ID-G-*）走中继 → 403 且文案不含「局域网」
# - 提权/裁决族（_relay_elevation_denied）维持中继禁止（物理熔断不松动）
import importlib.util
import inspect
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, r"F:\Orangepi_number3")
_spec = importlib.util.spec_from_file_location(
    "pit2_dash", r"F:\Orangepi_number3\xiaoju3_dashboard.py")
dash = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dash)


class RelayPairedGateTests(unittest.TestCase):
    def test_paired_creator_allowed(self):
        """锚①：桥签已验+CREATOR_ID 走中继 → 配对判据 True（放行）。"""
        with dash.app.test_request_context("/api/clipboard/set",
                                           method="POST"):
            from flask import g as flask_g
            flask_g.relay = True
            with mock.patch(
                    "agent_state.identity_manager.current_identity",
                    return_value="ID-TEST-CREATOR"), \
                    mock.patch("agent_state.identity_manager.is_creator",
                               return_value=True):
                self.assertTrue(dash._relay_paired_creator())

    def test_guest_rejected(self):
        """锚②：访客（ID-G-*）走中继 → 配对判据 False（fail-closed）。"""
        with dash.app.test_request_context("/api/clipboard/set",
                                           method="POST"):
            from flask import g as flask_g
            flask_g.relay = True
            with mock.patch(
                    "agent_state.identity_manager.current_identity",
                    return_value="ID-G-abc123"), \
                    mock.patch("agent_state.identity_manager.is_creator",
                               return_value=False):
                self.assertFalse(dash._relay_paired_creator())

    def test_non_relay_untouched(self):
        """锚③：非中继来源判据恒 False（本机/LAN 语义不变）。"""
        with dash.app.test_request_context("/api/clipboard/set",
                                           method="POST"):
            from flask import g as flask_g
            flask_g.relay = False
            self.assertFalse(dash._relay_paired_creator())

    def test_gate_decorator_allows_paired(self):
        """装饰器整链：配对设备走中继 → 被装饰函数真执行。"""
        called = {"n": 0}

        @dash._relay_forbidden
        def _dummy():
            called["n"] += 1
            return "ok"

        with dash.app.test_request_context("/api/clipboard/set",
                                           method="POST"):
            from flask import g as flask_g
            flask_g.relay = True
            with mock.patch(
                    "agent_state.identity_manager.current_identity",
                    return_value="ID-TEST-CREATOR"), \
                    mock.patch("agent_state.identity_manager.is_creator",
                               return_value=True):
                out = _dummy()
        self.assertEqual(out, "ok")
        self.assertEqual(called["n"], 1)

    def test_gate_decorator_guest_403_copy_clean(self):
        """装饰器整链：访客走中继 → 403 且文案不含「局域网」。"""
        @dash._relay_forbidden
        def _dummy():
            raise AssertionError("访客不该执行到函数体")

        with dash.app.test_request_context("/api/clipboard/set",
                                           method="POST"):
            from flask import g as flask_g
            flask_g.relay = True
            with mock.patch(
                    "agent_state.identity_manager.current_identity",
                    return_value="ID-G-abc123"), \
                    mock.patch("agent_state.identity_manager.is_creator",
                               return_value=False):
                out = _dummy()
        self.assertEqual(out[1], 403)   # HTTP 状态码在元组第二位
        raw = out[0].get_data(as_text=True)
        self.assertNotIn("局域网", raw)
        err_text = json.loads(raw).get("error", "")
        self.assertIn("需要已配对的设备身份", err_text)

    def test_elevation_family_still_blocked(self):
        """锚④：提权/裁决族维持中继禁止（物理熔断不随本门放开）。"""
        with dash.app.test_request_context("/api/whatever", method="POST"):
            from flask import g as flask_g
            flask_g.relay = True
            self.assertTrue(dash._relay_elevation_denied("/register x"))
            self.assertTrue(dash._relay_elevation_denied("/approve tok"))
            self.assertFalse(dash._relay_elevation_denied("/help"))

    def test_new_gate_403_copy_has_no_lan_word_anywhere(self):
        """源码级锚：_relay_forbidden 的 403 文案不含旧「仅限本机/局域网」
        字样（docstring 里的「来源歧视」描述不算文案，不在断言面）。"""
        src = inspect.getsource(dash._relay_forbidden)
        self.assertNotIn("仅限本机/局域网", src)
        self.assertNotIn("需要局域网访问码", src)


if __name__ == "__main__":
    unittest.main()
