# -*- coding: utf-8 -*-
"""批183 锚：relay 限流不再惩罚隧道/回环地址，且锁封顶 2 分钟。

事故背景（2026-11-23 实测）：PC 重启后经反向隧道重连，源 IP 恒为 docker 网关
172.17.0.1；5 次握手失败被升到第 5 级锁 960 秒，恢复花了 10 分半，用户体感就是
「连不回家」。此处锁住两条口径，防退化。
"""
import importlib.util
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# server.py 里 `from auth import ...` 按同目录相对导入，必须把 relay 目录加进 sys.path
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_dev", "relay"))

_RELAY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "_dev", "relay", "server.py")


def _load_relay():
    spec = importlib.util.spec_from_file_location("relay_server_probe", _RELAY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class RelayRateTrustedIpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.relay = _load_relay()
        try:
            cls.srv = cls.relay.RelayServer()
        except TypeError:
            cls.srv = None

    def test_cap_is_two_minutes(self):
        self.assertLessEqual(self.relay.RATE_LOCK_CAP_SEC, 120.0)

    def test_trusted_ips_listed(self):
        for ip in ("127.0.0.1", "::1", "172.17.0.1"):
            self.assertIn(ip, self.relay.TRUSTED_TUNNEL_IPS)

    def test_trusted_ip_never_locks(self):
        """隧道地址连记 20 次失败也不许锁定（PC/手机共用桶，不能连坐）。"""
        if self.srv is None:
            self.skipTest("RelayServer 构造需要参数，跳过实例级锚")
        srv = self.srv
        for _ in range(20):
            locked, retry = srv.rate_fail("172.17.0.1")
            self.assertFalse(locked)
            self.assertEqual(retry, 0.0)
        self.assertFalse(srv.rate_locked("172.17.0.1")[0])

    def test_public_ip_still_locks_but_capped(self):
        """普通公网 IP 仍然要被锁，但每次锁定不超过 120 秒。"""
        if self.srv is None:
            self.skipTest("RelayServer 构造需要参数，跳过实例级锚")
        srv = self.srv
        ip = "203.0.113.9"
        for _ in range(40):
            locked, retry = srv.rate_fail(ip)
            self.assertLessEqual(retry, 120.0 + 1e-6)
            if locked:
                break
        self.assertTrue(srv.rate_locked(ip)[0])


if __name__ == "__main__":
    unittest.main()
