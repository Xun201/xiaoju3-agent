# -*- coding: utf-8 -*-
"""M3 能力分级锚（2026-11-02 计划书批 1：capabilities 端点+手机端消费）。

- relay server GET /api/capabilities 返回 L2 层能力清单
- 手机端 body 标记 data-needs-cloud（与 needs-server 正交）
"""
import os
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

sys_dir = os.path.join(PROJECT_ROOT, "_dev", "relay")
import sys
sys.path.insert(0, sys_dir)


class RelayCapabilitiesEndpointTests(unittest.TestCase):
    """锚①：relay server 提供 GET /api/capabilities。"""

    def test_handler_exists(self):
        import server
        self.assertTrue(hasattr(server.RelayServer, "api_capabilities"),
                        "api_capabilities 处理器缺失")

    def test_route_registered(self):
        import server
        import inspect
        src = inspect.getsource(server)
        self.assertIn('"/api/capabilities"', src, "路由未注册")

    def test_caps_contract(self):
        """契约：caps 含 cloud_relay(True)/push(False)/search(False)，
        tier=L2（RS3 push 落地前）。"""
        import server
        import inspect
        src = inspect.getsource(server.RelayServer.api_capabilities)
        self.assertIn('"cloud_relay": True', src)
        self.assertIn('"push": False', src)
        self.assertIn('"search": False', src)
        self.assertIn('"tier": "L2"', src)


class MobileCapsConsumptionTests(unittest.TestCase):
    """锚②：手机端消费 capabilities——needs-cloud 显隐数据源。"""

    def test_mobile_mentions_capabilities(self):
        with open(os.path.join(PROJECT_ROOT, "mobile_app.js"),
                  encoding="utf-8") as f:
            js = f.read()
        self.assertIn("capabilities", js, "手机端未消费 capabilities")

    def test_needs_cloud_marker(self):
        with open(os.path.join(PROJECT_ROOT, "mobile.html"),
                  encoding="utf-8") as f:
            html = f.read()
        self.assertIn("data-needs-cloud", html,
                      "data-needs-cloud 标记缺失（M3 显隐数据源）")


if __name__ == "__main__":
    unittest.main()
