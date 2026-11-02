# -*- coding: utf-8 -*-
"""Waker 复读机根治锚（2026-11-02 深夜极刑令）。

验证三层修复：①8 条模板+random.choice（旧版 2 条按分钟奇偶=同分必同文）
②Prompt 注入 rand_seed（打破同输入→同输出的确定性链）③指纹去重（24h 窗口
同内容重复=drop，已由 waker.py send_qq 前置检查兜底）。
"""
import os
import sys
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("XIAOJU3_OWNER_QQ", "3779888268")

waker_dir = os.path.join(os.path.dirname(__file__), "..",
                         "agent_state", "plugins", "qq_lifemate")
sys.path.insert(0, waker_dir)
import waker


class FallbackDiversityTests(unittest.TestCase):
    """锚①：8 条模板+random.choice=同分钟两次调用不再必同。"""

    def test_eight_templates(self):
        self.assertGreaterEqual(len(waker.FALLBACK_TEMPLATES), 8,
                                "模板至少 8 条（旧版 2 条=复读温床）")

    def test_not_minute_modulo(self):
        """旧版 minute % len()=确定性轮换，必须改为 random.choice。"""
        import inspect
        src = inspect.getsource(waker.fallback_text)
        self.assertNotIn("minute %", src,
                         "禁止按分钟取模（确定性复读根因）")
        self.assertIn("random.choice", src,
                      "必须用 random.choice 打破确定性")


class PromptRandomnessTests(unittest.TestCase):
    """锚②：Prompt 含 rand_seed 占位符（打破同输入→同输出）。"""

    def test_prompt_has_rand_seed(self):
        self.assertIn("{rand_seed}", waker._WAKE_PROMPT,
                      "Prompt 必须含 rand_seed 占位符")

    def test_generate_injects_randomness(self):
        import inspect
        src = inspect.getsource(waker.generate_wake_text)
        self.assertIn("rand_seed", src,
                      "generate_wake_text 必须注入随机数")


class SocialButterflyPromptTests(unittest.TestCase):
    """锚③：社牛人设注入。"""

    def test_wake_prompt_social(self):
        self.assertIn("社牛", waker._WAKE_PROMPT,
                      "唤醒 Prompt 必须含社牛人设")
        self.assertIn("求知", waker._WAKE_PROMPT,
                      "唤醒 Prompt 必须含求知欲指令")

    def test_qq_cloud_social(self):
        import prompts
        c = prompts.QQ_CLOUD_SYSTEM["content"]
        self.assertIn("社牛", c, "QQ_CLOUD_SYSTEM 必须含社牛人设")
        self.assertIn("不太确定", c)   # 应存在"绝不说不太确定"的指令

    def test_qq_cloud_anti_bragging(self):
        """锚⑤：#330 防吹牛红线（M3 批 1，2026-11-03）。"""
        import prompts
        c = prompts.QQ_CLOUD_SYSTEM["content"]
        self.assertIn("防吹牛红线", c, "#330 防吹牛缺失")
        self.assertIn("做不了的事直接说做不了", c)
        self.assertIn("电脑端让我做哦", c)   # 引导话术在位


class SearchRateLimitTests(unittest.TestCase):
    """锚④：搜索防 DDoS 熔断。"""

    def test_rate_limit_exists(self):
        import search_tools
        self.assertTrue(hasattr(search_tools, "_search_rate_limit"))

    def test_per_user_cooldown(self):
        import search_tools
        search_tools._SEARCH_PER_USER.clear()
        search_tools._SEARCH_DAILY_COUNT = 0
        self.assertTrue(search_tools._search_rate_limit("user_a") is True)
        result = search_tools._search_rate_limit("user_a")
        self.assertIsInstance(result, str, "同用户 60s 内二次搜索应返回限流文案")

    def test_global_daily_cap(self):
        import search_tools
        import time as _t
        search_tools._SEARCH_PER_USER.clear()
        search_tools._SEARCH_DAILY_DATE = _t.strftime("%Y-%m-%d")  # 锁住今天
        search_tools._SEARCH_DAILY_COUNT = search_tools._SEARCH_DAILY_CAP
        result = search_tools._search_rate_limit("new_user")
        self.assertIsInstance(result, str, "超日帽应返回限流文案")


if __name__ == "__main__":
    unittest.main()
