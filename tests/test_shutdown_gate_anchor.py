# -*- coding: utf-8 -*-
"""关机专线（2026-11-28 老板批复二 + 秘书打回两闸 + 2026-11-29 去码）契约锚。

两步门（去码：码由工具生成又塞回用户手里无验证价值，真防呆=三闸）：
  第 1 步「关机」→ 只签待确认标记，绝不真关（_shutdown_pc_now 零调用）；
  第 2 步「确认关机」→ 真执行一次，用后即焚。
三闸原样锚死：挂机保护（雷电在跑 → 确认词必须带「中断挂机」）+
防模型同轮自证（确认必须隔一条主人新消息）+ 60 秒时效。
登记一致性 + 负向实验（剥闸必红）。
全程 mock tools._shutdown_pc_now（绝不真关机）与 tools._ldn_emu_running
（不真跑 tasklist）；审计经 patch tools.AGENT_STATE_DIR 落 tmp 目录。
"""
import inspect
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

_TMP = tempfile.mkdtemp(prefix="xj3_shutdown_gate_")

import tool_registry
import tools

MARK = "确认关机"   # 2026-11-29 去码后的待确认标记/确认词


class TestShutdownGateAnchor(unittest.TestCase):
    def setUp(self):
        self._dir = mock.patch.object(tools, "AGENT_STATE_DIR", _TMP)
        self._dir.start()
        self.addCleanup(self._dir.stop)
        tools._shutdown_pending.update(token=None, expires=None,
                                       issued_turn=0, emu_running=False)
        tools._user_turn_seq = 0
        self.calls = []
        self._exe = mock.patch.object(
            tools, "_shutdown_pc_now",
            side_effect=lambda: (self.calls.append(1), True)[1])
        self._exe.start()
        self.addCleanup(self._exe.stop)
        self._emu_off = mock.patch.object(tools, "_ldn_emu_running",
                                          return_value=False)
        self._emu_off.start()
        self.addCleanup(self._emu_off.stop)

    # ---------- 登记一致性（红线：不进全局高危请示卡路径） ----------
    def test_a_registry_entry_shape(self):
        entry = tool_registry.find_entry("shutdown_pc")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["level"], 3)              # 生产主人 Lv.3 可发起
        self.assertNotEqual(entry.get("risk_class"), "high")   # 绝不升全局 Lv.4
        self.assertTrue(entry.get("dangerous"))
        self.assertTrue(entry.get("is_action"))          # 熔断总闸必须能拦
        self.assertEqual(entry["handler"], "tools:tool_shutdown_pc")
        self.assertEqual(entry["dispatch"], "domain")
        self.assertIn("shutdown_pc", tool_registry.whitelist_names())
        self.assertIn("shutdown_pc", tool_registry.level_set(3))
        self.assertIn("shutdown_pc", tool_registry.action_set())
        self.assertNotIn("shutdown_pc", tool_registry.risk_high_set())

    # ---------- 两步门（2026-11-29 去码：签发零执行 + 确认才真关） ----------
    def test_step1_initiates_and_never_shuts_down(self):
        out = tools.tool_shutdown_pc({})
        self.calls.clear()                    # 只看本步之后的新增调用
        self.assertIn("确认关机", out)         # 指引主人的确认词在场
        self.assertIn("60 秒内有效", out)
        self.assertNotIn("码", out)           # 去码：文案里不再有码概念
        self.assertEqual(tools._shutdown_pending["token"], MARK)
        self.assertEqual(tools._shutdown_pending["issued_turn"],
                         tools._user_turn_seq)   # 签发轮次入账
        self.assertEqual(self.calls, [])      # 第 1 步绝不真关机（零调用锚）

    def test_step2_without_pending_rejected(self):
        out = tools.tool_shutdown_pc({"confirm_token": MARK})
        self.assertIn("没有待确认", out)
        self.assertEqual(self.calls, [])      # 拒绝且不执行

    def test_expired_pending_rejected(self):
        tools._user_turn_seq = 3              # 已隔主人消息（本用例只测时效）
        tools._shutdown_pending.update(token=MARK, issued_turn=0,
                                       emu_running=False,
                                       expires=datetime.now() - timedelta(seconds=1))
        out = tools.tool_shutdown_pc({"confirm_token": MARK})
        self.assertIn("已过期", out)
        self.assertEqual(self.calls, [])
        self.assertIsNone(tools._shutdown_pending["token"])   # 过期弹舱

    def test_normal_two_step_executes_exactly_once(self):
        out1 = tools.tool_shutdown_pc({})
        self.assertIn(MARK, out1)
        tools.note_user_turn()                # 主人发了新一条消息
        out2 = tools.tool_shutdown_pc({"confirm_token": MARK})
        self.assertIn("🛬", out2)
        self.assertEqual(len(self.calls), 1)  # 关机函数恰好调一次
        self.assertIsNone(tools._shutdown_pending["token"])

    def test_second_confirm_rejected_after_burn(self):
        tools.tool_shutdown_pc({})
        tools.note_user_turn()
        tools.tool_shutdown_pc({"confirm_token": MARK})    # 第一次：放行
        self.assertEqual(len(self.calls), 1)
        out3 = tools.tool_shutdown_pc({"confirm_token": MARK})  # 第二次
        self.assertIn("没有待确认", out3)                   # 用后即焚
        self.assertEqual(len(self.calls), 1)  # 不再执行

    # ---------- 秘书打回①：挂机保护（雷电在跑 → 确认词必须带「中断挂机」） ----------
    def test_emu_running_step1_warns_and_step2_requires_phrase(self):
        with mock.patch.object(tools, "_ldn_emu_running", return_value=True):
            out1 = tools.tool_shutdown_pc({})
        self.assertIn("明日方舟", out1)
        self.assertIn("中断挂机", out1)       # 第 1 步就把话说明白
        self.assertTrue(tools._shutdown_pending["emu_running"])
        tools.note_user_turn()
        out2 = tools.tool_shutdown_pc({"confirm_token": MARK})   # 没带挂机词
        self.assertIn("中断挂机", out2)
        self.assertIn("❌", out2)
        self.assertEqual(self.calls, [])      # 拒绝且不执行
        out3 = tools.tool_shutdown_pc(
            {"confirm_token": f"{MARK} 中断挂机"})
        self.assertIn("🛬", out3)             # 带上确认词才放行
        self.assertEqual(len(self.calls), 1)

    def test_emu_absent_plain_phrase_suffices(self):
        out1 = tools.tool_shutdown_pc({})
        self.assertNotIn("明日方舟", out1)    # 没挂机不打扰
        tools.note_user_turn()
        out2 = tools.tool_shutdown_pc({"confirm_token": MARK})
        self.assertIn("🛬", out2)

    # ---------- 秘书打回②：防模型同轮自证 ----------
    def test_same_turn_self_confirm_rejected(self):
        tools.tool_shutdown_pc({})
        # 不调 note_user_turn：模型拿到待确认标记后同轮直接打第 2 步
        out2 = tools.tool_shutdown_pc({"confirm_token": MARK})
        self.assertIn("新一条消息", out2)
        self.assertIn("❌", out2)
        self.assertEqual(self.calls, [])      # 同轮自证一票拒
        self.assertIsNotNone(tools._shutdown_pending["token"])  # 槽不销，主人可正常确认

    # ---------- 负向实验：剥掉同轮自证闸 → 模型自证必须真执行（红点） ----------
    def test_negative_strip_turn_gate_executes(self):
        src = inspect.getsource(tools.tool_shutdown_pc)
        stripped = re.sub(
            r"if _user_turn_seq <= int\(_shutdown_pending\.get\(\"issued_turn\"\) or 0\):"
            r".*?模型不得代为确认。\"",
            "pass  # 同轮自证闸已被短路（负向实验）", src, flags=re.S)
        self.assertNotIn("模型不得代为确认", stripped)   # 确认闸剥干净
        self.assertIn("同轮自证闸已被短路", stripped)
        ns = {name: getattr(tools, name) for name in (
            "_shutdown_pending", "_shutdown_audit", "_shutdown_pc_now",
            "_ldn_emu_running", "_SHUTDOWN_TTL_S", "_user_turn_seq")}
        exec(compile(stripped, "<stripped_shutdown_pc>", "exec"), ns)
        out1 = ns["tool_shutdown_pc"]({})
        r = ns["tool_shutdown_pc"]({"confirm_token": MARK})  # 同轮自证
        self.assertIn("🛬", r)                 # 闸被剥=自证真执行 → 正锚的红点
        self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
