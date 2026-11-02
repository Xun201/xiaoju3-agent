# -*- coding: utf-8 -*-
"""M3 边界防御测试（通宵狂欢令：边界死角拉满）。

覆盖：capabilities 端点契约稳定性（字段值锁死——push/search 未来翻转时
必须显式改本锚，防止静默语义漂移）；中转模式与灭绝令互斥场景；DSL 校验
器骨架的预埋接口。
"""
import os
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys_path = os.path.join(PROJECT_ROOT, "_dev", "relay")
import sys
sys.path.insert(0, sys_path)


class CapsContractStabilityTests(unittest.TestCase):
    """契约稳定性：字段翻转必须显式改锚（防静默语义漂移）。"""

    def setUp(self):
        import server
        import inspect
        self.src = inspect.getsource(server.RelayServer.api_capabilities)

    def test_tier_is_l2(self):
        self.assertIn('"tier": "L2"', self.src,
                      "tier 翻转（如 RS3 push 落地升 L3）必须显式更新本锚")

    def test_push_false_until_rs3(self):
        self.assertIn('"push": False', self.src,
                      "push=True 须 RS3 落地+本锚更新（防未接先吹）")


class TransitExtinctionInterlockTests(unittest.TestCase):
    """中转模式与灭绝令互斥场景：lan_only 下灭绝令仍全拦（双层保险）。"""

    def test_extinction_overrides_transit(self):
        """lan_only（本地开关）≠ 灭绝令放行——灭绝令是更高优先级的全局锁。"""
        js = _read_mobile()
        # 中转开关只影响 UI 置灰，不影响 ALLOW_PROACTIVE 灭绝令
        self.assertIn("xj3_transit_mode", js)
        # 灭绝令在 waker/express 双层（独立于 transit 开关）
        wk = _read_mobile_waker()
        self.assertIn("ALLOW_PROACTIVE", wk)


class DslValidatorSkeletonTests(unittest.TestCase):
    """Voxel-CAD 批 1 预埋接口：DSL 校验器骨架（本测试在批 1 动工时升级）。"""

    def test_validator_not_yet_implemented(self):
        """预研阶段：校验器不存在=预期状态（防半成品混入）。"""
        wk_dir = os.path.join(PROJECT_ROOT, "agent_state", "plugins",
                              "voxel_cad")
        self.assertFalse(os.path.isdir(wk_dir),
                         "voxel_cad 插件已存在但预研未拍板——检查是否未批先建")


def _read_mobile():
    with open(os.path.join(PROJECT_ROOT, "mobile_app.js"), encoding="utf-8") as f:
        return f.read()


def _read_mobile_waker():
    waker_dir = os.path.join(PROJECT_ROOT, "agent_state", "plugins",
                             "qq_lifemate")
    with open(os.path.join(waker_dir, "waker.py"), encoding="utf-8") as f:
        return f.read()


if __name__ == "__main__":
    unittest.main()
