# -*- coding: utf-8 -*-
"""P0 事故修复：QQ 单元测试真发生产 NapCat（2026-11-03 00:34 队长真机实锤）。

修复铁律：
1. conftest 全局哨兵 XIAOJU3_TEST_MODE=1 → waker.send_qq/express.send_cq
   第一行检测即 return False（物理断发，比 mock 更可靠——mock 可能漏）。
2. 本文件回归锚锁死该哨兵不得被移除。

事故回放：test_waker_extreme E2 场景 mock.patch.object(express,
_send_circuit_breaker) 只 patch 了 express 熔断闸，waker.send_qq 是独立
发送函数（requests.post 直发 3000）——测试穿透生产，队长真机收到
「重复消息测试ABC」×2。教训：涉及外发的函数必须内置测试哨兵（代码级），
不能只依赖测试侧 mock。
"""
import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)
os.environ["XIAOJU3_TEST_MODE"] = "1"   # 全局哨兵（import waker 前必须置）

lm_dir = os.path.join(PROJECT_ROOT, "agent_state", "plugins", "qq_lifemate")
sys.path.insert(0, lm_dir)


class TestModeSentinelTests(unittest.TestCase):
    """哨兵锁：TEST_MODE=1 时 send_qq/send_cq 物理断发。"""

    def test_send_qq_blocked_in_test_mode(self):
        import waker
        self.assertFalse(waker.send_qq("哨兵测试——绝不该发出去"),
                         "TEST_MODE=1 下 send_qq 必须物理断发")

    def test_send_cq_blocked_in_test_mode(self):
        import express
        self.assertFalse(express.send_cq("[CQ:image,file=x]"),
                         "TEST_MODE=1 下 send_cq 必须物理断发")

    def test_test_mode_env_is_set(self):
        self.assertEqual(os.environ.get("XIAOJU3_TEST_MODE"), "1",
                         "conftest 必须置 XIAOJU3_TEST_MODE=1")


if __name__ == "__main__":
    unittest.main()
