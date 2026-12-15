# -*- coding: utf-8 -*-
"""批T23：配对地址收集——Tailscale（100.64/10）显式收集、排最前、开关外零行为变化。"""
import io
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import xiaoju3_dashboard as dash  # noqa: E402


class TailscaleIpClassifierTests(unittest.TestCase):
    def test_edge_cases(self):
        f = dash._is_tailscale_ip
        self.assertTrue(f("100.101.1.20"))
        self.assertTrue(f("100.64.0.1"))
        self.assertTrue(f("100.127.255.255"))     # /10 上界
        self.assertFalse(f("100.63.255.255"))     # 段前
        self.assertFalse(f("100.128.0.1"))        # 段后
        self.assertFalse(f("192.168.31.190"))
        self.assertFalse(f("8.8.8.8"))
        self.assertFalse(f("not-an-ip"))
        self.assertFalse(f(""))


class LocalLanIpsTests(unittest.TestCase):
    def test_tailnet_first_and_non_tailnet_kept(self):
        """假网卡（含 192.168.x 与 100.x）：100.x 收集且排最前；192.x 保留。"""
        with mock.patch.object(dash, "_psutil_tailscale_ips",
                               return_value=["100.101.1.20"]), \
             mock.patch("socket.getaddrinfo",
                        return_value=[("", "", "", "",
                                      ("192.168.31.190", 0))]), \
             mock.patch("socket.socket") as msock:
            inst = msock.return_value.__enter__.return_value
            inst.getsockname.return_value = ("192.168.31.190", 0)
            ips = dash._local_lan_ips()
        self.assertEqual(ips[0], "100.101.1.20")          # tailnet 排最前
        self.assertIn("192.168.31.190", ips)
        self.assertNotIn("127.0.0.1", ips)

    def test_psutil_absent_no_100x_no_exception(self):
        """无 Tailscale（枚举为空/抛异常）→ 结果与旧版一致、不抛。"""
        with mock.patch.object(dash, "_psutil_tailscale_ips",
                               return_value=[]), \
             mock.patch("socket.getaddrinfo", return_value=[]), \
             mock.patch("socket.socket") as msock:
            msock.return_value.getsockname.return_value = ("192.168.31.190", 0)
            ips = dash._local_lan_ips()
        self.assertEqual(ips, ["192.168.31.190"])

    def test_real_call_smoke(self):
        """真接口冒烟：可调用、返回 str 列表、不抛。"""
        ips = dash._local_lan_ips()
        self.assertIsInstance(ips, list)
        self.assertTrue(all(isinstance(x, str) for x in ips))

    def test_pairing_info_endpoint_carries_ips(self):
        """/api/pairing/info 原样带 ips 列表（接口零改动回归）。"""
        client = dash.app.test_client()
        r = client.get("/api/pairing/info")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()["data"]
        self.assertIn("ips", d)
        self.assertIsInstance(d["ips"], list)
        self.assertIn("port", d)


if __name__ == "__main__":
    unittest.main()
