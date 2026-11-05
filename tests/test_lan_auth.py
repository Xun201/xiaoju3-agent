# -*- coding: utf-8 -*-
"""P0-1 LAN 鉴权（2026-11-05 老板批复，产品化防御加固批）。

契约（盲区报告最小方案）：
- 本地回环（127.0.0.1/::1）免验——单机自用体验零变化；
- LAN/公网来源必须带码：X-Auth 头（程序调用）或 xj3_auth cookie
  （浏览器经 /auth?code= 一次登录，30 天有效）；
- 豁免：/auth 自身 + 隧道内层来源（X-XJ3-Via=relay，加密通道等同本机）；
- 码来源：env XIAOJU3_LAN_AUTH_CODE 固定 or 启动随机 8 位（打印控制台）；
- 测试态 XIAOJU3_TEST_NO_LAN_AUTH=1 整体关闭（conftest 注入——测试不锁）。
"""

import os
import unittest

import xiaoju3_dashboard as dash

LAN = {"REMOTE_ADDR": "198.18.31.0"}
WAN = {"REMOTE_ADDR": "198.18.6.73"}


class LanAuthGuardTests(unittest.TestCase):
    def setUp(self):
        self._orig = dash._LAN_AUTH
        dash._LAN_AUTH = "test1234"   # 测试态钉死码（模块级已生成，测试覆写）

    def tearDown(self):
        dash._LAN_AUTH = self._orig

    def test_loopback_exempt(self):
        c = dash.app.test_client()
        self.assertEqual(c.get("/api/fuse").status_code, 200)

    def test_lan_no_code_401(self):
        c = dash.app.test_client()
        r = c.get("/api/fuse", environ_base=LAN)
        self.assertEqual(r.status_code, 401)
        self.assertIn("X-Auth", r.get_json()["error"])   # 人话指引

    def test_lan_header_code_pass(self):
        c = dash.app.test_client()
        r = c.get("/api/fuse", environ_base=LAN,
                  headers={"X-Auth": "test1234"})
        self.assertEqual(r.status_code, 200)

    def test_lan_wrong_code_401(self):
        c = dash.app.test_client()
        r = c.get("/api/fuse", environ_base=LAN,
                  headers={"X-Auth": "wrong"})
        self.assertEqual(r.status_code, 401)

    def test_auth_route_sets_cookie(self):
        c = dash.app.test_client()
        r = c.get("/auth?code=test1234", environ_base=LAN)
        self.assertEqual(r.status_code, 302)
        self.assertIn("xj3_auth", r.headers.get("Set-Cookie", ""))

    def test_cookie_channel_pass(self):
        c = dash.app.test_client()
        c.set_cookie("xj3_auth", "test1234")
        r = c.get("/api/fuse", environ_base=LAN)
        self.assertEqual(r.status_code, 200)

    def test_relay_tunnel_exempt(self):
        """隧道内层（加密通道不可伪造）等同本机——手机端零感知。"""
        c = dash.app.test_client()
        r = c.get("/api/fuse", environ_base=WAN,
                  headers={"X-XJ3-Via": "relay"})
        self.assertEqual(r.status_code, 200)

    def test_test_switch_disables_guard(self):
        """测试态总开关形态锚：XIAOJU3_TEST_NO_LAN_AUTH=1 时模块级
        _lan_auth_code() 返回 None → 守卫整体关闭（conftest 隔离层注入
        此键，既有全仓测试零感知）。"""
        os.environ["XIAOJU3_TEST_NO_LAN_AUTH"] = "1"
        try:
            self.assertIsNone(dash._lan_auth_code())
            # 守卫函数级验证：None 时不拦任何请求
            dash._LAN_AUTH = None
            c = dash.app.test_client()
            r = c.get("/api/fuse", environ_base=LAN)
            self.assertEqual(r.status_code, 200)
        finally:
            os.environ.pop("XIAOJU3_TEST_NO_LAN_AUTH", None)


if __name__ == "__main__":
    unittest.main()
