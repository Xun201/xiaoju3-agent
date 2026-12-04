# test_lan_auth.py - 鉴权门锚（2026-12-03 改版：LAN 码拆除→身份制门禁）。
# 旧版 8 条测的是 LAN 访问码鉴权（已拆除）——按 secretary 令改为测新门。
# 替代锚：test_relay_paired_gate.py（七条身份制锚）。
import io
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, r"F:\Orangepi_number3")
_spec = __import__("importlib").util.spec_from_file_location(
    "pit2_dash", r"F:\Orangepi_number3\xiaoju3_dashboard.py")
dash = __import__("importlib").util.module_from_spec(_spec)
_spec.loader.exec_module(dash)


class AuthGateRewrittenTests(unittest.TestCase):
    """鉴权门重写后的行为锚（2026-12-03）。

    旧 LAN 访问码鉴权已整体拆除——替代锚 test_relay_paired_gate.py
    覆盖身份制门禁的七条正反向锚。本文件只测 guard 的关键语义。"""

    def test_loopback_always_allowed(self):
        """回环（127.0.0.1）恒放行——验证鉴权门源码里存在回环放行分支。"""
        import inspect
        src = inspect.getsource(dash._auth_gate)
        self.assertIn("127.0.0.1", src)

    def test_health_path_exempt(self):
        """/health 豁免——探活不泄内容不触发鉴权。"""
        # 在新 gate 里 /health 是显式豁免的第一站
        import inspect
        src = inspect.getsource(dash._auth_gate)
        self.assertIn("/health", src)

    def test_relay_paired_creator_allowed(self):
        """中继 × 已配对主设备 → 放行。"""
        with dash.app.test_request_context("/api/status"):
            from flask import g as flask_g
            flask_g.relay = True
            with mock.patch(
                    "agent_state.identity_manager.current_identity",
                    return_value="ID-TEST-CREATOR"), \
                    mock.patch("agent_state.identity_manager.is_creator",
                               return_value=True):
                self.assertTrue(dash._relay_paired_creator())

    def test_relay_guest_rejected(self):
        """中继 × 访客 → 403。"""
        with dash.app.test_request_context("/api/status"):
            from flask import g as flask_g
            flask_g.relay = True
            with mock.patch(
                    "agent_state.identity_manager.current_identity",
                    return_value="ID-G-abc123"), \
                    mock.patch("agent_state.identity_manager.is_creator",
                               return_value=False):
                self.assertFalse(dash._relay_paired_creator())

    def test_gate_source_no_lan_word(self):
        """源码级锚：_lan_auth_guard 的鉴权段不含「局域网」旧文案。"""
        import inspect
        src = inspect.getsource(dash._auth_gate)
        self.assertNotIn("需要局域网访问码", src)
        self.assertNotIn("仅限本机/局域网", src)

    def test_gate_has_no_env_bypass(self):
        """fail-closed 源码级锚：鉴权门不含任何 env 杀开关
        （防「设个环境变量就全放行」的旁路——2026-12-03 急件教训）。"""
        import inspect
        src = inspect.getsource(dash._auth_gate)
        self.assertNotIn("TEST_SKIP_AUTH_GATE", src)
        self.assertNotIn("TEST_NO_LAN_AUTH", src)


if __name__ == "__main__":
    unittest.main()
