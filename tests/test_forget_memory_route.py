# -*- coding: utf-8 -*-
"""遗忘权硬路由测试（2026-11-29 老板令甲方案，2.5.3.55）。

生产实锚：主人 Lv.4 下说「忘掉某条记忆」，模型只反问或自称没能力，
从不调 forget_memory——认知环节缺失。修法=提示词硬规则（test_prompts 锚）
+ 总线硬路由（本文件）。全部离线：matcher/extractor 纯函数直测，responder
mock execute_tool 与 permission_manager，绝不碰真记忆库。

锚口径（老板令）：命中走工具 / 不命中不走；「忘掉这件事」这类无「记忆」
宾语的口语绝不命中；编码语境（写脚本/代码里）放行原链路；权限由
execute_tool 等级门判，路由层绝不自判。
"""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main  # noqa: E402


class ForgetMatcherTests(unittest.TestCase):
    """命中/不命中双向锚。"""

    def test_boss_real_phrases_hit(self):
        for text in ("我想忘掉某条记忆",
                     "忘掉「脖子」相关的记忆",
                     "删除记忆",
                     "把这条记忆删掉",
                     "清除云端记忆",
                     "忘掉某条",
                     "忘掉关于脖子的记忆",
                     "忘掉了脖子疼这件事的记忆"):
            self.assertTrue(main._forget_memory_matcher(text, {}),
                            f"应命中却漏了：{text}")

    def test_daily_phrases_do_not_hit(self):
        for text in ("忘掉这件事",
                     "忘掉这件事吧，但我记忆犹新",
                     "我把这事忘了",
                     "记忆化函数优化",
                     "今天天气如何"):
            self.assertFalse(main._forget_memory_matcher(text, {}),
                             f"不该命中却命中（误伤）：{text}")

    def test_coding_context_does_not_hit(self):
        for text in ("帮我写个删除记忆的脚本",
                     "代码里删除记忆的逻辑怎么写",
                     "看看删除记忆那段源码",
                     "解释一下 forget_memory 怎么实现"):
            self.assertFalse(main._forget_memory_matcher(text, {}),
                             f"编码语境不许劫持：{text}")


class ForgetKeywordTests(unittest.TestCase):
    """关键词抠取：引号优先、动词后内容、指代词回退反问。"""

    def test_quoted_keyword(self):
        self.assertEqual(main._extract_forget_keyword(
            "忘掉「脖子」相关的记忆"), "脖子")
        self.assertEqual(main._extract_forget_keyword(
            "忘掉「脖子疼」相关的记忆"), "脖子疼")

    def test_bare_keyword(self):
        self.assertEqual(main._extract_forget_keyword(
            "删除香菜记忆"), "香菜")
        self.assertEqual(main._extract_forget_keyword(
            "忘掉关于脖子的记忆"), "脖子")

    def test_particle_wrapper_stripped(self):
        self.assertEqual(main._extract_forget_keyword(
            "忘掉了脖子疼这件事的记忆"), "脖子疼")

    def test_vague_or_missing_returns_empty(self):
        self.assertEqual(main._extract_forget_keyword("我想忘掉某条记忆"), "")
        self.assertEqual(main._extract_forget_keyword("忘掉记忆"), "")
        self.assertEqual(main._extract_forget_keyword("删除记忆"), "")
        self.assertEqual(
            main._extract_forget_keyword("忘掉了脖子疼这件事的记忆"), "脖子疼")


class ForgetResponderTests(unittest.TestCase):
    """responder：有关键词→execute_tool(search)；没关键词→反问不进工具；
    权限拒绝原样转告。全部 mock，绝不碰真库。"""

    def test_with_keyword_routes_to_search_tool(self):
        sent = []
        fake_out = "找到 2 条候选。一次只能删一条，回复「删 <编号>」选择："
        sentinel = object()
        with patch.object(main, "execute_tool", return_value=fake_out) as et, \
                patch.object(main, "permission_manager", sentinel):
            main._forget_memory_responder("忘掉「脖子」相关的记忆",
                                          sent.append, {})
        et.assert_called_once_with(
            "forget_memory", {"action": "search", "keyword": "脖子"},
            sentinel)
        self.assertEqual(sent, [fake_out])

    def test_without_keyword_asks_back_and_never_calls_tool(self):
        sent = []
        with patch.object(main, "execute_tool") as et:
            main._forget_memory_responder("我想忘掉某条记忆",
                                          sent.append, {})
        et.assert_not_called()
        self.assertEqual(len(sent), 1)
        self.assertIn("想忘掉关于什么", sent[0])

    def test_refusal_text_relayed_unchanged(self):
        sent = []
        refuse = "❌ 需要主人级（Lv.4）权限"
        with patch.object(main, "execute_tool", return_value=refuse), \
                patch.object(main, "permission_manager", object()):
            main._forget_memory_responder("忘掉「香菜」相关的记忆",
                                          sent.append, {})
        self.assertEqual(sent, [refuse])


class BusRegistrationTests(unittest.TestCase):
    """总线注册契约：拦截器已挂入 CommandBus（切片 a 同构）。"""

    def test_forget_interceptor_registered(self):
        import re as _re
        src = open(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "main.py"), encoding="utf-8").read()
        self.assertRegex(src,
                         r"CommandBus\.register\(_forget_memory_matcher")
        # 误伤防线锚：编码语境放行的正则必须在源码里真实存在
        self.assertRegex(src, r"_CODING_CONTEXT_RE")
        # 2.5.3.56：选号/确认两步路由注册
        self.assertRegex(src, r"CommandBus\.register\(_forget_select_matcher")
        self.assertRegex(src, r"CommandBus\.register\(_forget_confirm_matcher")


class ForgetSelectConfirmTests(unittest.TestCase):
    """2.5.3.56/2.5.3.57 选号/确认路由（老板令）：
    ①有 pending 时「删 14」→ 走 arm（带空格/无空格/全角空格/数字拆开都认）
    ②无 pending 时「删 14」→ 不劫持（老板可能真想删待办）
    ③「确认删除/确认忘掉」仅在待确认槽在时 → 走 confirm（2026-11-29 去码）
    ④劫持消息不过 brain，responder 必须 note_user_turn 推轮次。"""

    def _arm_pending(self):
        import time as _time
        main._FORGET_PENDING["ids"] = {14, 15}
        main._FORGET_PENDING["at"] = _time.time()

    def _clear_pending(self):
        main._FORGET_PENDING["ids"] = set()
        main._FORGET_PENDING["at"] = 0.0

    def test_select_hits_with_fresh_pending_any_spacing(self):
        self._arm_pending()
        for text in ("删 14", "删14", "删　1　4", "删除　14", "删掉14"):
            self.assertTrue(main._forget_select_matcher(text, {}),
                            f"应命中：{text!r}")

    def test_select_does_not_hijack_without_pending(self):
        self._clear_pending()
        self.assertFalse(main._forget_select_matcher("删 14", {}))
        self.assertFalse(main._forget_select_matcher("删14", {}))

    def test_select_does_not_hijack_stale_pending(self):
        import time as _time
        main._FORGET_PENDING["ids"] = {14}
        main._FORGET_PENDING["at"] = _time.time() - 601
        self.assertFalse(main._forget_select_matcher("删 14", {}))

    def test_confirm_matcher_requires_armed_slot(self):
        """「确认删除」仅在待确认槽在时接管；无槽放行（可能指别的确认）。"""
        with patch("agent_state.memory_forget.pending_mid", return_value=None):
            self.assertFalse(main._forget_confirm_matcher("确认删除", {}))
            self.assertFalse(main._forget_confirm_matcher(
                "确认忘掉 14 654321", {}))
        with patch("agent_state.memory_forget.pending_mid", return_value=14):
            self.assertTrue(main._forget_confirm_matcher("确认删除", {}))
            self.assertTrue(main._forget_confirm_matcher("确认删除吧", {}))
            # 旧格式（带编号码）兼容认作确认
            self.assertTrue(main._forget_confirm_matcher(
                "确认忘掉 14 654321", {}))

    def test_select_responder_calls_arm_and_noted_turn(self):
        import tools
        self._arm_pending()
        sent = []
        sentinel = object()
        with patch.object(main, "execute_tool",
                          return_value="⚠️ 确认要忘掉这一条（编号 14）") as et, \
                patch.object(main, "permission_manager", sentinel), \
                patch.object(tools, "note_user_turn") as nut:
            main._forget_select_responder("删　1　4", sent.append, {})
        et.assert_called_once_with(
            "forget_memory", {"action": "arm", "memory_id": 14},
            sentinel)
        nut.assert_called_once()   # 劫持消息不过 brain，轮次自己推

    def test_confirm_responder_relays_text_and_noted_turn(self):
        """去码后（2026-11-29 甲方案）：confirm 原样透传主人确认语、mid 省略
        由 memory_forget 待确认槽自取；轮次闸必须真推（模型自证闸）。"""
        import tools
        sent = []
        sentinel = object()
        with patch.object(main, "execute_tool",
                          return_value="✅ 已忘掉编号 14 这条记忆。") as et, \
                patch.object(main, "permission_manager", sentinel), \
                patch.object(tools, "note_user_turn") as nut, \
                patch("agent_state.memory_forget.pending_mid",
                      return_value=14):
            main._forget_confirm_responder("确认删除", sent.append, {})
        et.assert_called_once_with(
            "forget_memory",
            {"action": "confirm", "confirm_token": "确认删除"},
            sentinel)
        nut.assert_called_once()
        self.assertEqual(sent, ["✅ 已忘掉编号 14 这条记忆。"])

    def test_search_responder_registers_pending_ids(self):
        import time as _time
        self._clear_pending()
        sent = []
        fake = ("找到 1 条候选。一次只能删一条，回复「删 <编号>」选择：\n"
                "14. [preference] 2026-11-28 16:16:17（脖子疼）\n")
        with patch.object(main, "execute_tool", return_value=fake), \
                patch.object(main, "permission_manager", object()):
            main._forget_memory_responder("忘掉「脖子」相关的记忆",
                                          sent.append, {})
        self.assertEqual(main._FORGET_PENDING["ids"], {14})
        self.assertGreater(main._FORGET_PENDING["at"], 0)
        self.assertTrue(main._forget_pending_fresh())


if __name__ == "__main__":
    unittest.main()
