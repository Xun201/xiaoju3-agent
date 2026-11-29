# -*- coding: utf-8 -*-
"""哇塞第一枪 · 闲聊自动沉淀锚（2026-11-28，brain._maybe_sink_memory）。

秘书契约五条 + 负向实验（过滤函数被短路成 return True 必须判红）。
全程 mock state_manager（不碰真实 long_term.db）；情绪窗口 days=30
有静态锚。"""
import inspect
import re
import unittest
from unittest import mock

import brain


def _mgr():
    """造一个 mock 状态管理器（save_memory 调用被记录）。"""
    m = mock.MagicMock()
    m.save_memory = mock.MagicMock()
    return m


class TestMemorySinkAnchor(unittest.TestCase):
    def setUp(self):
        brain._SINK_DAILY["date"], brain._SINK_DAILY["n"] = "", 0
        brain._SINK_SEEN.clear()
        self.mgr = _mgr()
        self.patcher = mock.patch.object(brain, "_get_state_manager",
                                         return_value=self.mgr)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    # ---------- 契约①：主人身体/事件句被沉淀 ----------
    def test_1_body_event_sunk(self):
        ok = brain._maybe_sink_memory("我最近脖子疼得难受")
        self.assertTrue(ok)
        self.mgr.save_memory.assert_called_once()
        args, kwargs = self.mgr.save_memory.call_args
        self.assertEqual(args[0], "event")           # 疼/难受 → event
        self.assertIn("脖子疼", args[1])
        self.assertIn("emotion_tag", kwargs)         # 情绪打标走既有口径

    # ---------- 契约②：指令句不沉淀 ----------
    def test_2_command_not_sunk(self):
        self.assertFalse(brain._maybe_sink_memory("帮我打开灯"))
        self.mgr.save_memory.assert_not_called()

    # ---------- 契约③：寒暄不沉淀 ----------
    def test_3_smalltalk_not_sunk(self):
        self.assertFalse(brain._maybe_sink_memory("在吗"))
        self.mgr.save_memory.assert_not_called()

    # ---------- 契约④：含密钥特征不沉淀 ----------
    def test_4_secret_not_sunk(self):
        self.assertFalse(brain._maybe_sink_memory(
            "我的银行卡密码是 123456 别忘了"))
        self.mgr.save_memory.assert_not_called()

    # ---------- 契约⑤：同正文 24h 内第二次不落库 ----------
    def test_5_same_text_within_24h_not_re_sunk(self):
        self.assertTrue(brain._maybe_sink_memory("我最近习惯十一点睡觉"))
        n1 = self.mgr.save_memory.call_count
        self.assertFalse(brain._maybe_sink_memory("我最近习惯十一点睡觉"))
        self.assertEqual(self.mgr.save_memory.call_count, n1)

    # ---------- 补充：每日 ≤30 ----------
    def test_6_daily_cap_30(self):
        from datetime import datetime
        today = datetime.now().strftime("%Y-%m-%d")
        brain._SINK_DAILY["date"] = today   # 同日才不会被按日重置逻辑清零
        brain._SINK_DAILY["n"] = 30
        self.assertFalse(brain._maybe_sink_memory("我喜欢在雨天听歌"))
        self.mgr.save_memory.assert_not_called()

    # ---------- 静态锚：情绪窗口 7→30 ----------
    def test_7_emotion_window_is_30_days(self):
        src = inspect.getsource(brain._inject_emotional_memory_block)
        self.assertIn("days=30", src)
        self.assertNotIn("days=7", src)

    # ---------- 静态锚：smart_ask 每轮挂钩 ----------
    def test_8_smart_ask_calls_sink_hook(self):
        src = inspect.getsource(brain._smart_ask_impl)
        self.assertIn("_maybe_sink_memory(message)", src)

    # ---------- 负向实验：过滤函数短路成 return True 必须判红 ----------
    def test_negative_shortcircuit_filter_goes_red(self):
        fn_src = inspect.getsource(brain._sink_filter_pass)
        stripped_src = re.sub(
            r"def _sink_filter_pass\(text\):.*",
            "def _sink_filter_pass(text):\n"
            "    return True   # 负向：守卫被短路\n",
            fn_src, flags=re.S)
        self.assertNotIn("_SINK_KEEP_WORDS", stripped_src)   # 确认守卫删干净
        ns = {"_SINK_MIN_LEN": brain._SINK_MIN_LEN,
              "_SINK_MAX_LEN": brain._SINK_MAX_LEN,
              "_SINK_DROP_STARTS": brain._SINK_DROP_STARTS,
              "_SINK_SMALLTALK": brain._SINK_SMALLTALK,
              "_SINK_SECRET_HINTS": brain._SINK_SECRET_HINTS,
              "_SINK_FIRST_PERSON": brain._SINK_FIRST_PERSON,
              "_SINK_KEEP_WORDS": brain._SINK_KEEP_WORDS}
        exec(compile(stripped_src, "<stripped_filter>", "exec"), ns)
        short = ns["_sink_filter_pass"]
        with mock.patch.object(brain, "_sink_filter_pass", short):
            brain._SINK_SEEN.clear()
            brain._SINK_DAILY["n"] = 0
            r = brain._maybe_sink_memory("帮我打开灯")
        self.assertTrue(r)          # 短路后指令句也被沉淀
        self.mgr.save_memory.assert_called()   # ← 锚红点：守卫没了必露馅


if __name__ == "__main__":
    unittest.main()
