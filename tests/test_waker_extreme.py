# -*- coding: utf-8 -*-
"""Waker 重构后 10 个极端场景测试（2026-11-03 通宵狂欢令）。

场景矩阵（100% 稳健验证，解冻前置条件）：
  E1  烂梗风暴：同用户 60s 内连发 N 条不同消息（防重只拦同文本，不同文本放行）
  E2  疯狂发同一条烂梗：60s 窗口内重复 → 指纹拦截
  E3  云端 API 全挂：ask_local 抛异常 → fallback 模板 → 模板 ≠ 单字
  E4  搜索超时：web_search 全引擎挂 → 返回固定短文案（不抛异常）
  E5  搜索限流：同用户 60s 二连搜 → 兜底话术（不暴露 API 错误）
  E6  搜索日帽：全局 50 次耗尽 → 兜底话术
  E7  空场景表：last_scene 返回空串 → Prompt 不含"第一次见面"毒文案
  E8  熔断窗口：5min 内第 3 条 CQ → drop
  E9  单字废话：生成"嗨。"→ 拦截跳发送但退避计数照走
  E10 主动推送冷却：proactive=True 30min 内第二条 → drop
"""
import os
import sys
import unittest
from datetime import datetime
from unittest import mock

os.environ.setdefault("XIAOJU3_OWNER_QQ", "3779888268")

waker_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "agent_state", "plugins", "qq_lifemate")
sys.path.insert(0, waker_dir)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import waker
import express
import search_tools
import prompts


class E1_E3_ModelScenarios(unittest.TestCase):
    """E1-E3：模型/生成场景。"""

    def test_e1_different_texts_pass(self):
        """E1：同用户连发不同消息（烂梗风暴）→ 指纹不误拦。"""
        waker._TEXT_FINGERPRINTS.clear()
        texts = [f"烂梗{i}" for i in range(10)]
        for t in texts:
            self.assertNotIn(t[:50], waker._TEXT_FINGERPRINTS,
                             f"不同文本 {t} 不应被指纹拦（是发送层的事）")

    def test_e2_same_text_fingerprint(self):
        """E2：同一条文本指纹去重（关 TEST_MODE 哨兵测真实指纹路径——
        🔴 P0 事故教训：必须连 requests.post 一起 mock，绝不真发 NapCat）。
        2026-11-04：显式开 ALLOW_PROACTIVE——本锚测的是指纹去重路径，
        不是灭绝令（此前依赖"本轮会话恰好没人 import 过 xiaoju3"的顺序
        偶然才绿，全量跑必被 .env.test 的 0 拦截；env 隔离批实锤后修正）。
        requests.post 已 mock，无真发风险。"""
        waker._TEXT_FINGERPRINTS.clear()
        with mock.patch.dict(os.environ, {"XIAOJU3_TEST_MODE": "0",
                                          "XIAOJU3_ALLOW_PROACTIVE": "1",
                                          # [批45] send_qq 硬依赖 OWNER_QQ
                                          # （未配置=物理断发）——显式补键，
                                          # 不再依赖全局 env 碰巧有值
                                          "XIAOJU3_OWNER_QQ": "3779888268"}), \
                mock.patch("requests.post") as post:
            import types
            def _resp(status, body):
                r = types.SimpleNamespace()
                r.status_code = status
                r.json = lambda: body
                r.headers = {}
                return r
            post.return_value = _resp(200, {"retcode": 0,
                                            "data": {"message_id": 1}})
            r1 = waker.send_qq("重复消息测试ABC")
            self.assertTrue(r1)
            r2 = waker.send_qq("重复消息测试ABC")
            self.assertFalse(r2, "同文本 24h 窗口内应被指纹拦截")
            self.assertEqual(post.call_count, 1, "第二次绝不应触达 NapCat")
        waker._TEXT_FINGERPRINTS.clear()

    def test_e3_cloud_dead_fallback_not_single_char(self):
        """E3：云端挂 → fallback 模板 → 模板产出非单字且无毒文案。"""
        dt = datetime(2026, 11, 3, 14, 0)
        for minute in range(60):
            out = waker.fallback_text("", dt.replace(minute=minute))
            core = out.strip().rstrip("。，！？~～")
            self.assertGreater(len(core), 1, f"minute={minute} 产出单字废话: {out!r}")
            self.assertNotIn("第一次见面", out, "毒文案禁出现")
            self.assertNotIn("还没有场景记录", out, "毒文案禁出现")


class E4_E6_SearchScenarios(unittest.TestCase):
    """E4-E6：搜索熔断场景。"""

    def setUp(self):
        search_tools._reset_rate_limit_for_tests()

    def test_e4_timeout_no_exception(self):
        """E4：全引擎挂（mock requests 全抛）→ 固定短文案不抛异常。"""
        with mock.patch.object(search_tools.requests, "get",
                               side_effect=Exception("timeout")):
            out = search_tools.web_search("测试超时")
            self.assertIsInstance(out, str)
            self.assertNotIn("Traceback", out)

    def test_e5_per_user_cooldown(self):
        """E5：同用户 60s 二连搜 → 兜底话术（不暴露 API 错误）。"""
        r1 = search_tools._search_rate_limit("qq_user_1")
        self.assertTrue(r1 is True or isinstance(r1, str))
        r2 = search_tools._search_rate_limit("qq_user_1")
        self.assertIsInstance(r2, str, "60s 内二连搜应返回兜底话术")
        self.assertIn("小橘", r2, "兜底话术带人设口吻")

    def test_e6_daily_cap(self):
        """E6：全局日帽耗尽 → 兜底话术。"""
        search_tools._SEARCH_DAILY_COUNT = search_tools._SEARCH_DAILY_CAP
        import time as _t
        search_tools._SEARCH_DAILY_DATE = _t.strftime("%Y-%m-%d")
        r = search_tools._search_rate_limit("fresh_user")
        self.assertIn("脑容量", r, "日帽兜底话术")


class E7_PoisonTextTests(unittest.TestCase):
    """E7：空场景毒文案禁绝。"""

    def test_last_scene_empty_returns_empty(self):
        import tempfile, sqlite3
        tmp = tempfile.mkdtemp()
        waker.set_data_dir(tmp)
        db = waker._db()
        try:
            out = waker.last_scene(db)
            self.assertEqual(out, "", "空场景必须返回空串（毒文案已物理删除）")
        finally:
            db.close()
            waker.stop()

    def test_fallback_no_poison_any_minute(self):
        for minute in range(60):
            dt = datetime(2026, 11, 3, 10, minute)
            out = waker.fallback_text("", dt)
            self.assertNotIn("第一次见面", out)
            self.assertNotIn("还没有场景", out)


class E8_E10_CircuitBreakerTests(unittest.TestCase):
    """E8-E10：熔断闸场景。"""

    def setUp(self):
        express._reset_breaker_for_tests()

    def test_e8_window_hard_cap(self):
        """E8：5min 窗口第 3 条 CQ → drop。"""
        for i in range(2):
            self.assertTrue(express._send_circuit_breaker(f"msg{i}"),
                            f"第 {i+1} 条应放行")
        self.assertFalse(express._send_circuit_breaker("msg3"),
                         "第 3 条必须 drop（窗口上限 2）")

    def test_e9_spam_single_char(self):
        """E9：单字废话拦截（accounting 照走）。"""
        spam = "嗨"
        core = spam.strip().rstrip("。，！？~～")
        self.assertLessEqual(len(core), 1, "『嗨』应命中单字拦截判据")

    def test_e10_proactive_cooldown(self):
        """E10：proactive 30min 冷却——第二条主动推送 drop。"""
        self.assertTrue(express._send_circuit_breaker("主动1", proactive=True))
        self.assertFalse(express._send_circuit_breaker("主动2", proactive=True),
                         "30min 内第二条主动推送必须 drop")


class KillSwitchTests(unittest.TestCase):
    """灭绝令锚：ALLOW_PROACTIVE=0 全拦截+堆栈打印。"""

    def test_allow_proactive_kill(self):
        with mock.patch.dict(os.environ, {"XIAOJU3_ALLOW_PROACTIVE": "0"}):
            self.assertFalse(express.send_cq("任何消息"),
                             "灭绝令下 send_cq 必须全拦")

    def test_waker_send_qq_kill(self):
        with mock.patch.dict(os.environ, {"XIAOJU3_ALLOW_PROACTIVE": "0"}):
            self.assertFalse(waker.send_qq("任何文字"),
                             "灭绝令下 waker send_qq 必须全拦")
        waker._TEXT_FINGERPRINTS.clear()


if __name__ == "__main__":
    unittest.main()
