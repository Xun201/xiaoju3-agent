# -*- coding: utf-8 -*-
"""关机专线硬路由测试（2026-11-29 老板令，2.5.3.58 建路由 / 2.5.3.59 去码）。

生产实测：主人发「关机」模型当闲聊回玩笑话，shutdown_pc 没被调用。
总线硬路由两步：短命令句直进第一步（只签待确认绝不真关）；「确认关机」
且待确认标记新鲜才劫持第二步。全部离线 mock：execute_tool/
permission_manager/note_user_turn 与 tools._shutdown_pending 全程 patch，
绝不真关机、绝不清真实待确认槽。
"""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main  # noqa: E402
import tools  # noqa: E402

MARK = "确认关机"   # 2026-11-29 去码后的待确认标记/确认词


class ShutdownStep1MatcherTests(unittest.TestCase):
    """锚：命中「关机」→ 进第一步；疑问句 → 不劫持（秘书点名的两条对照）。"""

    def tearDown(self):
        tools._shutdown_pending.update(
            {"token": None, "expires": None, "issued_turn": 0,
             "emu_running": False})

    def _clear_pending(self):
        tools._shutdown_pending.update(
            {"token": None, "expires": None, "issued_turn": 0,
             "emu_running": False})

    def test_command_phrases_hit(self):
        self._clear_pending()
        for text in ("关机", "给我关机", "关闭电脑", "把电脑关掉",
                     "现在关机", "关　机"):
            self.assertTrue(main._shutdown_step1_matcher(text, {}),
                            f"应命中：{text!r}")

    def test_questions_do_not_hijack(self):
        self._clear_pending()
        for text in ("关机了怎么办", "为什么关机", "能关机吗", "关机？",
                     "定时关机怎么设置", "取消关机", "电脑几点自动关机"):
            self.assertFalse(main._shutdown_step1_matcher(text, {}),
                             f"疑问/设置类不许劫持：{text!r}")

    def test_coding_context_does_not_hijack(self):
        self._clear_pending()
        self.assertFalse(main._shutdown_step1_matcher("写个关机脚本", {}))

    def test_long_narrative_does_not_hijack(self):
        self._clear_pending()
        self.assertFalse(main._shutdown_step1_matcher(
            "我刚才跟你说关机这件事是想让你帮我看看电源设置里的问题", {}))


class ShutdownStep2MatcherTests(unittest.TestCase):
    """第 2 步：仅当待确认标记新鲜且消息含「确认关机」时劫持（去码版）。"""

    def _arm(self):
        from datetime import datetime, timedelta
        tools._shutdown_pending.update(
            {"token": MARK, "expires": datetime.now() + timedelta(seconds=60),
             "issued_turn": 5, "emu_running": False})

    def tearDown(self):
        tools._shutdown_pending.update(
            {"token": None, "expires": None, "issued_turn": 0,
             "emu_running": False})

    def test_confirm_phrase_hits(self):
        self._arm()
        for text in ("确认关机", "确认关机 中断挂机", "确认关机吧"):
            self.assertTrue(main._shutdown_step2_matcher(text, {}),
                            f"应劫持进确认：{text!r}")

    def test_other_phrases_do_not_hit(self):
        self._arm()
        self.assertFalse(main._shutdown_step2_matcher("关 654321", {}))
        self.assertFalse(main._shutdown_step2_matcher("关机", {}))

    def test_expired_pending_does_not_hit(self):
        from datetime import datetime, timedelta
        tools._shutdown_pending.update(
            {"token": MARK, "expires": datetime.now() - timedelta(seconds=1),
             "issued_turn": 5, "emu_running": False})
        self.assertFalse(main._shutdown_step2_matcher("确认关机", {}))

    def test_step1_defers_confirm_message_to_step2(self):
        self._arm()
        self.assertFalse(main._shutdown_step1_matcher("确认关机", {}))
        self.assertTrue(main._shutdown_step2_matcher("确认关机", {}))


class ShutdownResponderTests(unittest.TestCase):
    """两步 responder：签码（现签标记）零参进工具、确认透传原文；轮次各推一次。"""

    def tearDown(self):
        tools._shutdown_pending.update(
            {"token": None, "expires": None, "issued_turn": 0,
             "emu_running": False})

    def test_step1_responder_calls_tool_with_empty_args(self):
        sent = []
        sentinel = object()
        with patch.object(main, "execute_tool",
                          return_value="⚠️ 要关电脑。确认请回「确认关机」") as et, \
                patch.object(main, "permission_manager", sentinel), \
                patch.object(tools, "note_user_turn") as nut:
            main._shutdown_step1_responder("关机", sent.append, {})
        et.assert_called_once_with("shutdown_pc", {}, sentinel)
        nut.assert_called_once()
        self.assertEqual(len(sent), 1)

    def test_step2_responder_relays_raw_text(self):
        sent = []
        sentinel = object()
        self._arm()
        with patch.object(main, "execute_tool",
                          return_value="🛬 关机指令已下达") as et, \
                patch.object(main, "permission_manager", sentinel), \
                patch.object(tools, "note_user_turn") as nut:
            main._shutdown_step2_responder("确认关机 中断挂机",
                                           sent.append, {})
        et.assert_called_once_with(
            "shutdown_pc", {"confirm_token": "确认关机 中断挂机"}, sentinel)
        nut.assert_called_once()   # 与签发隔一轮，同轮自证闸生效

    def _arm(self):
        from datetime import datetime, timedelta
        tools._shutdown_pending.update(
            {"token": MARK, "expires": datetime.now() + timedelta(seconds=60),
             "issued_turn": 5, "emu_running": False})


class ShutdownRegistrationTests(unittest.TestCase):
    """总线注册契约：两步拦截器在册，且第二步先于第一步判定。"""

    def test_registered(self):
        src = open(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "main.py"), encoding="utf-8").read()
        self.assertIn("CommandBus.register(_shutdown_step2_matcher", src)
        self.assertIn("CommandBus.register(_shutdown_step1_matcher", src)
        # 第二步注册必须先于第一步（确认意图优先于重新发起）
        self.assertLess(src.index("CommandBus.register(_shutdown_step2_matcher"),
                        src.index("CommandBus.register(_shutdown_step1_matcher"))


if __name__ == "__main__":
    unittest.main()
