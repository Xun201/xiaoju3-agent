"""风险分级拍板门（第一期 P1-2，2026-11-04 老板令）。

契约：manifest risk_class 字段缺省 low 走旁路；显式 high 的工具在无
二次确认凭据（confirmed）时挂起——发协作台请示卡（HITL）+ 返回
⏸️ 待拍板文案（非 ❌，不进防死循环熔断计数）。测试态零推卡副作用。
"""

import os
import shutil
import tempfile
import unittest
from unittest import mock

import tool_registry
import tools
from permission import PermissionManager


class RiskClassManifestTests(unittest.TestCase):
    """manifest 形状锚：高危集合冻结 + 其余工具缺省旁路。"""

    def test_high_risk_set_frozen(self):
        # 2026-11-27 批193-B（老板批）：write_file / control_ha_device 进高危门
        self.assertEqual(
            tool_registry.risk_high_set(),
            {"system_manage", "restart_service", "desktop_run_skill",
             "write_file", "control_ha_device"})

    def test_high_tools_gate_precedence(self):
        """等级门形态锚：restart_service/desktop_run_skill 走 manifest
        level=4 顶部门；system_manage 等级门在分支内（has_permission，
        manifest 无 level 字段是历史定稿）——两者都在风险门之前。"""
        lv4 = tool_registry.level_set(4)
        self.assertIn("restart_service", lv4)
        self.assertIn("desktop_run_skill", lv4)
        self.assertNotIn("system_manage", lv4)   # 分支内门（勿误改）

    def test_lv3_gets_permission_denial_not_card(self):
        """2026-11-28 老板令重锚：高危门与等级解耦——Lv.3 无凭据调
        system_manage 收 ⏸️ 拍板卡（不再吃 ❌）；confirmed 放行后分支内
        has_permission 等级门仍 fail-closed 拒绝（确认≠提权）。"""
        from permission import PermissionManager
        pm = PermissionManager()
        pm.current_level = "Lv.3"
        r = tools.execute_tool(
            "system_manage", {"action": "install", "component": "flask"}, pm)
        self.assertTrue(r.startswith("⏸️"), r)
        r2 = tools.execute_tool(
            "system_manage", {"action": "install", "component": "flask"},
            pm, {"confirmed": True})
        self.assertTrue(r2.startswith("❌ 安全拒绝：当前权限不足"), r2)

    def test_other_tools_default_low(self):
        """未显式标 high 的工具一律缺省旁路（新增工具零感知）。"""
        high = tool_registry.risk_high_set()
        for entry in tool_registry.TOOL_MANIFEST:
            if entry["name"] not in high:
                self.assertNotEqual(entry.get("risk_class"), "high",
                                    f"{entry['name']} 意外标了 high")

    def test_refresh_derived_rebinds_high_risk(self):
        """插件总线刷新（refresh_derived）必须同步重绑 _HIGH_RISK_TOOLS。"""
        old = tools._HIGH_RISK_TOOLS
        try:
            tools._HIGH_RISK_TOOLS = set()
            tools.refresh_derived()
            self.assertEqual(
                tools._HIGH_RISK_TOOLS,
                {"system_manage", "restart_service", "desktop_run_skill",
                 "write_file", "control_ha_device"})  # 批193-B 扩集
        finally:
            tools._HIGH_RISK_TOOLS = old


class RiskGateBehaviorTests(unittest.TestCase):
    """行为锚：2026-11-28 老板令起门在一切等级门之前（与等级解耦）；
    confirmed 放行后仍过等级门；低风险零感知。"""

    def setUp(self):
        self.ws = tempfile.mkdtemp(prefix="xiaoju3_rc_")
        self._old_ws = tools.WORKSPACE
        tools.WORKSPACE = self.ws
        self._old_high = tools._HIGH_RISK_TOOLS
        self._old_actions = tools.RECENT_ACTIONS_FILE
        tools.RECENT_ACTIONS_FILE = os.path.join(self.ws, "ra.json")

    def tearDown(self):
        tools.WORKSPACE = self._old_ws
        tools._HIGH_RISK_TOOLS = self._old_high
        tools.RECENT_ACTIONS_FILE = self._old_actions
        shutil.rmtree(self.ws, ignore_errors=True)

    def _pm(self, level):
        pm = PermissionManager()
        pm.current_level = level
        return pm

    def test_high_tool_without_confirmed_hangs(self):
        """高危工具无 confirmed → ⏸️ 挂起文案（非 ❌，不进熔断）。
        2026-11-28 老板令：挂起与等级无关（Lv.1 也照拦）。"""
        tools._HIGH_RISK_TOOLS = {"list_files"}   # 无害工具借门一用
        r = tools.execute_tool("list_files", {}, self._pm("Lv.4"))
        self.assertTrue(r.startswith("⏸️"), r)
        self.assertIn("老板拍板", r)

    def test_high_tool_with_confirmed_proceeds(self):
        """携带 confirmed 凭据 → 拍板门放行，走正常工具路径。"""
        tools._HIGH_RISK_TOOLS = {"list_files"}
        r = tools.execute_tool("list_files", {}, self._pm("Lv.4"),
                               {"confirmed": True})
        self.assertFalse(r.startswith("⏸️"), r)

    def test_low_level_user_gets_card_too(self):
        """2026-11-28 老板令重锚：挂起与等级无关——Lv.2 调高危工具同样
        收 ⏸️ 拍板卡（旧口径"低级用户不收卡"废止）。"""
        tools._HIGH_RISK_TOOLS = {"list_files"}
        r = tools.execute_tool("list_files", {}, self._pm("Lv.2"))
        self.assertTrue(r.startswith("⏸️"), r)

    def test_low_risk_tool_zero_awareness(self):
        """缺省 low（不在高危集）→ 门完全旁路，行为与从前一致。"""
        tools._HIGH_RISK_TOOLS = {"system_manage"}
        r = tools.execute_tool("list_files", {}, self._pm("Lv.2"))
        self.assertFalse(r.startswith("⏸️"), r)

    def test_level_gate_still_guards_after_confirmation(self):
        """2026-11-28 老板令重锚：Lv.1 无凭据调高危工具收 ⏸️ 卡（照拦）；
        confirmed 放行后等级门仍生效——升级引导 ❌ 保留在确认路径上。"""
        tools._HIGH_RISK_TOOLS = {"list_files"}
        r = tools.execute_tool("list_files", {}, self._pm("Lv.1"))
        self.assertTrue(r.startswith("⏸️"), r)
        r2 = tools.execute_tool("list_files", {}, self._pm("Lv.1"),
                                {"confirmed": True})
        self.assertTrue(r2.startswith("❌ 安全拒绝"), r2)

    def test_gate_does_not_count_into_fuse(self):
        """⏸️ 挂起不是 ❌ 拒绝——防死循环熔断计数口径不受影响
        （brain.py 仅对 ❌ 开头结果 record_rejection）。"""
        tools._HIGH_RISK_TOOLS = {"list_files"}
        r = tools.execute_tool("list_files", {}, self._pm("Lv.2"))
        self.assertFalse(r.startswith("❌"))

    def test_test_mode_emits_no_card(self):
        """测试态（XIAOJU3_TEST_MODE=1）零推卡副作用。"""
        tools._HIGH_RISK_TOOLS = {"list_files"}
        self.assertEqual(os.environ.get("XIAOJU3_TEST_MODE"), "1")
        with mock.patch("collab_hub.get_hub") as gh:
            tools.execute_tool("list_files", {}, self._pm("Lv.2"))
            gh.assert_not_called()


class CollabHubHitlCardTests(unittest.TestCase):
    """请示卡通道锚：emit_hitl_request 入流即推（@老板 → hitl 卡）。"""

    def test_emit_hitl_request_renders_hitl(self):
        import collab_hub

        hub = collab_hub.get_hub()
        with mock.patch.object(hub, "_emit", wraps=hub._emit) as em:
            hub.emit_hitl_request("@老板 ⚠️ 高危操作请示：test_tool")
            em.assert_called_once()
            self.assertTrue(any(
                m.get("hitl") for m in hub.snapshot(5) if "@老板" in m["text"]),
                "请示卡未在协作流渲染 hitl=True")


if __name__ == "__main__":
    unittest.main()
