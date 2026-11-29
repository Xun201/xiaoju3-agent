"""高危确认门与等级解耦锚（2026-11-28 老板令，安全补丁）。

老板原话口径：废除「必须 Lv.4 才触发确认」死条件；高危集 + 无确认
凭据 = 无条件挂起；与系统等级无关（Lv.1 也照拦）；低危工具维持原
等级逻辑不乱弹窗。

实现形态：tools.execute_tool 拍板门上移至紧急熔断之后、一切等级门
之前；触发条件只剩「tool_name in _HIGH_RISK_TOOLS 且无 confirmed」。
confirmed 放行后仍要过 Lv.2/Lv.3/Lv.4 等级门（确认≠提权）。

秘书点名五条（①-④ 行为 + ⑤ 源码形态防回退锚）：
① Lv.3 无凭据调 write_file → 挂起且文件不落盘（真临时路径）
② 同调用带 confirmed → 才允许落盘
③ Lv.1 调 write_file（无 confirmed）→ 也挂起（与等级无关）
④ 低危工具（list_files / web_search）Lv.3 → 不弹卡、正常执行
⑤ 源码形态锚：拍板门触发条件内不得再出现 Lv.4/system_manage 前置
  （回归补丁被改回旧写法时此锚必红；配合人工负向实验：
   把 tools.py 门条件改回旧写法 → ① 必红，改回后 ① 转绿）。
"""

import os
import shutil
import tempfile
import unittest
from unittest import mock

import tools
from permission import PermissionManager


def _pm(level):
    pm = PermissionManager()
    pm.current_level = level
    return pm


class HitlGateDecoupleTests(unittest.TestCase):
    """秘书点名的行为四条：挂起不落盘 / 凭据落盘 / Lv.1 照拦 / 低危零感知。"""

    def setUp(self):
        self.ws = tempfile.mkdtemp(prefix="xiaoju3_hitl_decouple_")
        self._old_ws = tools.WORKSPACE
        tools.WORKSPACE = self.ws

    def tearDown(self):
        tools.WORKSPACE = self._old_ws
        shutil.rmtree(self.ws, ignore_errors=True)

    # ---------------------------------------------------------------- ①
    def test_lv3_write_file_without_confirmed_suspends_no_write(self):
        """生产等级 Lv.3 调 write_file（无 confirmed）→ ⏸️ 挂起，不落盘。"""
        target = os.path.join(self.ws, "victim.txt")
        r = tools.execute_tool(
            "write_file", {"filename": "victim.txt", "content": "不该写入"},
            _pm("Lv.3"))
        self.assertTrue(r.startswith("⏸️"), r)
        self.assertFalse(os.path.exists(target), "挂起态文件绝不能落盘")

    # ---------------------------------------------------------------- ②
    def test_confirmed_credential_lets_write_through(self):
        """同一调用带 confirmed 凭据 → 放行落盘。"""
        target = os.path.join(self.ws, "victim.txt")
        r = tools.execute_tool(
            "write_file", {"filename": "victim.txt", "content": "已拍板"},
            _pm("Lv.3"), {"confirmed": True})
        self.assertTrue(r.startswith("✅"), r)
        with open(target, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "已拍板")

    # ---------------------------------------------------------------- ③
    def test_lv1_still_suspended_level_agnostic(self):
        """Lv.1 调 write_file（无 confirmed）→ 照样挂起（与等级无关）。"""
        r = tools.execute_tool(
            "write_file", {"filename": "lv1.txt", "content": "x"},
            _pm("Lv.1"))
        self.assertTrue(r.startswith("⏸️"), r)
        self.assertFalse(os.path.exists(os.path.join(self.ws, "lv1.txt")))

    # ---------------------------------------------------------------- ④
    def test_low_risk_tools_unaffected_at_lv3(self):
        """低危工具 Lv.3 不弹卡：list_files 正常执行、web_search 正常返回。"""
        r = tools.execute_tool("list_files", {}, _pm("Lv.3"))
        self.assertFalse(r.startswith("⏸️"), r)
        self.assertFalse(r.startswith("❌"), r)
        with mock.patch.object(tools, "web_search", return_value="🔍 ok"):
            r2 = tools.execute_tool(
                "web_search", {"query": "q"}, _pm("Lv.3"))
        self.assertEqual(r2, "🔍 ok")

    # ---------------------------------------------------------------- ⑤
    def test_source_gate_has_no_level_precondition(self):
        """源码形态锚：拍板门触发条件只许两段（高危集 + 无 confirmed），
        不得再绑 Lv.4 / system_manage 前置（2026-11-28 窟窿根因防回退）。
        配套人工负向实验：把 tools.py 门改回旧写法 → 本文件用例①必红。"""
        with open("tools.py", encoding="utf-8") as f:
            src = f.read()
        gate_pos = src.index("if tool_name in _HIGH_RISK_TOOLS and")
        gate_block = src[gate_pos:gate_pos + 400]
        self.assertIn('not credentials.get("confirmed")', gate_block)
        self.assertNotIn('_level_at_least(permission_manager, 4',
                         gate_block, "拍板门内不许再出现 Lv.4 数值前置")
        self.assertNotIn('has_permission("system_manage")',
                         gate_block, "拍板门内不许再出现 system_manage 能力前置")

    # ------------------------------------------------ ⑥【乙】普通实体免卡
    def test_normal_ha_entity_lv3_no_card_executes(self):
        """【乙】（老板 2026-11-29）普通实体 light.test Lv.3 无凭据 →
        不挂卡、正常执行（免确认不提权：等级门已过才轮得到执行）。"""
        r = tools.execute_tool(
            "control_ha_device",
            {"entity_id": "light.test", "action": "turn_on"}, _pm("Lv.3"))
        self.assertFalse(r.startswith("⏸️"), r)
        self.assertIn("已对 light.test 执行 turn_on", r)

    # ------------------------------------------------ ⑦【乙】危险实体仍卡
    def test_dangerous_ha_entity_lv3_still_card(self):
        """【乙】危险实体 lock.front_door Lv.3 无凭据 → 仍挂卡不执行。"""
        r = tools.execute_tool(
            "control_ha_device",
            {"entity_id": "lock.front_door", "action": "turn_on"},
            _pm("Lv.3"))
        self.assertTrue(r.startswith("⏸️"), r)
        self.assertNotIn("已对 lock.front_door 执行", r)

    # ------------------------------------------------ ⑧【乙】缺失 fail-closed
    def test_ha_missing_entity_fail_closed_card(self):
        """【乙】entity_id 缺失/空白 → 不豁免，挂卡（fail-closed）。"""
        r = tools.execute_tool("control_ha_device", {}, _pm("Lv.3"))
        self.assertTrue(r.startswith("⏸️"), r)

    # ------------------------------------------------ ⑨【乙】负向实验
    def test_ha_exempt_branch_controls_behavior(self):
        """【乙】负向实验：把豁免判定短路成「一律危险」→ 普通实体必挂卡
        （证明免卡行为确由该分支控制；分支失效时本形态必红）。"""
        with mock.patch.object(tools, "_ha_entity_is_dangerous",
                               return_value=True):
            r = tools.execute_tool(
                "control_ha_device",
                {"entity_id": "light.test", "action": "turn_on"},
                _pm("Lv.3"))
        self.assertTrue(r.startswith("⏸️"), r)


if __name__ == "__main__":
    unittest.main()
