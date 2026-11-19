# -*- coding: utf-8 -*-
"""批171 Grill 拷问模式第一阶段测试锚。

覆盖：①正常问答流（触发→状态段注入→回复计数→规格书落盘→共识收尾）
②打断退出按推荐值降级 ③12 题上限自动转出规格书指令。
纯函数+临时目录，不联网、不调模型（点菜纪律：只测改动的菜）。
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import plugins.grill_mode as gm  # noqa: E402


class GrillModeTests(unittest.TestCase):
    def setUp(self):
        gm.reset()

    def tearDown(self):
        gm.reset()

    # ---------- ① 正常问答流 ----------

    def test_trigger_starts_session(self):
        gm.start("给小橘加一个图片压缩功能")
        self.assertTrue(gm.active())
        self.assertEqual(gm.phase(), "TREE_BUILD")
        self.assertEqual(gm.snapshot()["requirement"], "给小橘加一个图片压缩功能")

    def test_session_context_contains_budget_and_requirement(self):
        gm.start("给小橘加一个图片压缩功能")
        ctx = gm.session_context()
        self.assertIn("拷问模式", ctx)
        self.assertIn("图片压缩", ctx)
        self.assertIn(str(gm.MAX_QUESTIONS), ctx)

    def test_note_reply_counts_questions_and_rounds(self):
        gm.start("测试需求")
        note = gm.note_reply(
            "❓ **Q1** - **范围**：压哪些格式？\n➡️ 推荐：jpg/png\n"
            "❓ **Q2** - **质量**：默认质量？\n➡️ 推荐：80")
        self.assertIsNone(note)
        snap = gm.snapshot()
        self.assertEqual(snap["phase"], "ASK_FRONTIER")
        self.assertEqual(snap["rounds"], 1)
        self.assertEqual(snap["questions"], 2)

    def test_user_answers_recorded(self):
        gm.start("测试需求")
        gm.note_reply("❓ **Q1** - **范围**\n➡️ 推荐：jpg/png")
        gm.note_user_answers("Q1: jpg/png 就好")
        self.assertEqual(gm.snapshot()["answered"][0], ("1", "jpg/png 就好"))

    def test_spec_saved_and_confirm_closes(self):
        gm.start("图片压缩")
        gm.note_reply("❓ **Q1** - **范围**\n➡️ 推荐：jpg/png")
        gm.note_user_answers("Q1: jpg/png")
        spec = "# 需求规格说明书\n\n需求：图片压缩。"
        note = gm.note_reply(spec)
        self.assertTrue(note and "_dev/specs/" in note.replace("\\", "/"),
                        f"落盘提示异常: {note}")
        self.assertEqual(gm.phase(), "CONFIRM_WAIT")
        closing = gm.check_confirm("共识，开工")
        self.assertTrue(closing and "共识达成" in closing)
        self.assertFalse(gm.active())

    # ---------- ② 打断退出 ----------

    def test_interrupt_exits_and_degrades(self):
        gm.start("图片压缩")
        gm.note_reply("❓ **Q1** - **范围**\n➡️ 推荐：jpg/png")
        gm.note_user_answers("Q1: 用推荐")
        reply = gm.check_interrupt("别问了，直接做")
        self.assertTrue(reply and "推荐" in reply and "退出" in reply)
        self.assertFalse(gm.active())

    def test_interrupt_words_cover_all_four(self):
        for w in gm.INTERRUPT_WORDS:
            gm.start("x")
            self.assertTrue(gm.check_interrupt(w) is not None)
            self.assertFalse(gm.active())

    def test_no_interrupt_when_idle(self):
        self.assertIsNone(gm.check_interrupt("直接做"))

    # ---------- ③ 预算上限 ----------

    def test_six_question_cap_forces_spec_directive(self):
        """秘书初审 2026-11-19：默认预算压到 2 轮 / 6 题。"""
        gm.start("大需求")
        note = None
        for _ in range(3):  # 每轮 3 题：2 轮 6 题即触发上限
            note = gm.note_reply(
                "❓ **Q1** 一\n❓ **Q2** 二\n❓ **Q3** 三")
            if note:
                break
        self.assertTrue(note and "规格书" in note and "预算已用完" in note)
        self.assertEqual(gm.phase(), "SPEC_DRAFT")
        # SPEC_DRAFT 状态下 session_context 变收尾指令
        self.assertIn("收尾指令", gm.session_context())

    def test_round_cap_also_forces_spec(self):
        gm.start("大需求")
        note = None
        for _ in range(2):
            note = gm.note_reply("❓ **Q1** 一")  # 每轮 1 题，2 轮触发轮上限
        self.assertTrue(note and "预算已用完" in note)

    def test_spec_draft_requires_spec_header_before_confirm(self):
        gm.start("x")
        for _ in range(4):
            gm.note_reply("❓ **Q1** 一")
        self.assertIsNone(gm.check_confirm("共识"))  # 还没出规格书不收口

    # ---------- 提示词常量（prompts.py 归属） ----------

    def test_prompts_grill_section_exists(self):
        import prompts
        section = prompts.GRILL_MODE_SECTION
        for needle in ("设计树", "➡️ 推荐", "直接做", "云端接口"):
            self.assertIn(needle, section)
        # 不得混入主提示词（按模式拼接，非常驻）
        self.assertNotIn("拷问模式", prompts.SYSTEM_PROMPT["content"])


    # ---------- 第二阶段：Hindsight 过滤（能查到的不问） ----------

    def test_memory_context_returns_block_when_recall_hits(self):
        gm.start("图片压缩功能")
        import types
        fake_brain = types.SimpleNamespace(
            _hindsight_recall=lambda q, limit=5:
                ["版本号纪律：第四位随便改", "TTS 已定 edge-tts"])
        with mock.patch.dict(sys.modules, {"brain": fake_brain}):
            ctx = gm.session_context()
        self.assertIn("已知事实", ctx)
        self.assertIn("edge-tts", ctx)
        self.assertIn("不要问老板", ctx)

    def test_memory_context_silent_when_no_brain_or_error(self):
        gm.start("图片压缩功能")
        import types
        def boom(q, limit=5):
            raise RuntimeError("hindsight down")
        fake_brain = types.SimpleNamespace(_hindsight_recall=boom)
        with mock.patch.dict(sys.modules, {"brain": fake_brain}):
            self.assertEqual(gm.memory_context(), "")
        # 无 brain 模块同样空串不炸
        self.assertEqual(gm.memory_context(), "")

    def test_memory_cache_invalidates_on_new_answers(self):
        gm.start("图片压缩功能")
        calls = []
        import types
        fake_brain = types.SimpleNamespace(
            _hindsight_recall=lambda q, limit=5:
                (calls.append(q) or ["事实A"]))
        with mock.patch.dict(sys.modules, {"brain": fake_brain}):
            gm.session_context()
            gm.session_context()          # 同状态 → 走缓存，不重查
            self.assertEqual(len(calls), 1)
            gm.note_user_answers("Q1: 用推荐")   # 已答数变化 → 失效重取
            gm.session_context()
            self.assertEqual(len(calls), 2)
            self.assertIn("用推荐", calls[-1])   # 查询串带上已答摘要

    def test_memory_context_empty_when_idle(self):
        self.assertEqual(gm.memory_context(), "")


class ConsoleHookTests(unittest.TestCase):
    """console_cloud_chat 接线锚：拦截/注入/收尾只验分支行为，不发真请求。"""

    def setUp(self):
        gm.reset()

    def tearDown(self):
        gm.reset()

    def _import_main(self):
        os.environ.setdefault("XIAOJU3_QQ_CLOUD_TAKEOVER", "1")
        import main
        return main

    def test_hook_trigger_then_interrupt_before_cloud(self):
        main = self._import_main()
        with tempfile.TemporaryDirectory() as td:
            # 触发进入（无 CLOUD_KEY → 云端返回 None，但会话已激活）
            with mock.patch.object(main, "CLOUD_KEY", ""):
                self.assertIsNone(main.console_cloud_chat("#拷问 图片压缩"))
                self.assertTrue(gm.active())
                # 打断：本地直答，不进云端（key 为空也照样返回文案）
                reply = main.console_cloud_chat("够了，直接做")
                self.assertTrue(reply and "退出" in reply)
                self.assertFalse(gm.active())
        self.assertTrue(td)  # 临时目录声明使用

    def test_hook_injects_section_into_sys_prompt_when_active(self):
        main = self._import_main()
        import prompts
        captured = {}

        class FakeResp:
            def raise_for_status(self):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def iter_lines(self, decode_unicode=True):
                return iter([])

        def fake_post(url, json=None, headers=None, timeout=None, stream=False):
            captured["msgs"] = json["messages"]
            raise RuntimeError("stop-before-network")

        gm.start("图片压缩")
        with mock.patch.object(main, "CLOUD_KEY", "test-key"), \
             mock.patch.dict(os.environ,
                             {"XIAOJU3_QQ_CLOUD_TAKEOVER": "1"}), \
             mock.patch.object(main.requests, "post", side_effect=fake_post):
            try:
                main.console_cloud_chat("继续")
            except RuntimeError:
                pass
        sys_content = captured["msgs"][0]["content"]
        self.assertIn("拷问模式 · Grill", sys_content)
        self.assertIn(prompts.GRILL_MODE_SECTION[:20], sys_content)
        self.assertIn("拷问模式 · 生效中", sys_content)


if __name__ == "__main__":
    unittest.main()
