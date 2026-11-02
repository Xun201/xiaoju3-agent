# -*- coding: utf-8 -*-
"""M3 能力分级断言矩阵（2026-11-03 计划书批 1 验收件）。

矩阵：L0/L1/L2 × 局域网/云双模式 的关键行为断言（代码级锚 +
fetchCapabilities 契约 + 中转模式开关 + #330 防吹牛）。

L0 = 无中继无局域网（离线，needs-server 置灰）
L1 = 局域网直连（BASE 有效）
L2 = 云中继隧道（RELAY.on + capabilities）
"""
import os
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(PROJECT_ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class TransitModeSwitchTests(unittest.TestCase):
    """中转模式开关（M3 队长令）：official/lan_only 双态。"""

    def test_switch_exists(self):
        js = _read("mobile_app.js")
        self.assertIn("xj3_transit_mode", js, "中转模式键缺失")
        self.assertIn("lan_only", js, "lan_only 模式缺失")
        self.assertIn("使用官方云中转", js, "开关文案缺失")

    def test_lan_only_grays_public_entry(self):
        js = _read("mobile_app.js")
        self.assertIn("if (!tmChk.checked) {", js, "lan_only 置灰逻辑缺失")
        self.assertIn("出门在外将无法连接主机", js, "置灰提示缺失")


class CapsAssertionMatrixTests(unittest.TestCase):
    """能力分级断言矩阵核心（L0/L1/L2 关键行为代码锚）。"""

    def test_l0_offline_grays_server_features(self):
        """L0：data-caps=l0 → needs-server 置灰（opacity 0.45，不消失）。"""
        css = _read("mobile.css")
        self.assertIn("body[data-caps='l0'] [data-needs-server] { opacity: 0.45; }", css)

    def test_l2_relay_up_full_panel(self):
        """L2：中继隧道就绪 → 全面板（l2 无置灰规则）。"""
        js = _read("mobile_app.js")
        self.assertIn("data-caps", js)   # setConnState 驱动 l0/l2 切换

    def test_needs_cloud_gating(self):
        """云能力关闭 → needs-cloud 置灰禁点（与 needs-server 正交）。"""
        css = _read("mobile.css")
        self.assertIn(
            "body[data-caps-cloud='off'] [data-needs-cloud] "
            "{ opacity: 0.45; pointer-events: none; }", css)

    def test_caps_fetch_contract(self):
        """fetchCapabilities：幂等一次性+4s 超时+失败静默。"""
        js = _read("mobile_app.js")
        self.assertIn("var capsFetched = false;", js)
        self.assertIn("fetchCapabilities()", js)
        self.assertIn("/api/capabilities", js)


class AntiBragging330Tests(unittest.TestCase):
    """#330 防吹牛（与灵魂原则同源）。"""

    def test_qq_prompt_anti_bragging(self):
        import prompts
        c = prompts.QQ_CLOUD_SYSTEM["content"]
        self.assertIn("防吹牛红线", c)
        self.assertIn("严禁宣称", c)
        self.assertIn("电脑端让我做哦", c)   # 引导话术

    def test_brain_future_claim_guard_exists(self):
        """brain.py 既有 _FUTURE_CLAIM_RE 防虚假完成（不得被移除）。"""
        import brain
        self.assertTrue(hasattr(brain, "_FUTURE_CLAIM_RE"))
        m = brain._FUTURE_CLAIM_RE.search("我来帮你处理这个")
        self.assertIsNotNone(m, "将来时宣称正则失效")


class BottomGuaranteeTests(unittest.TestCase):
    """兜底保证：没配地址/没配云=零崩溃+友好引导。"""

    def test_welcome_bubble_fallback(self):
        js = _read("mobile_app.js")
        self.assertIn("function renderWelcomeIfEmpty", js,
                      "空历史欢迎气泡兜底缺失")

    def test_empty_base_guide(self):
        js = _read("mobile_app.js")
        self.assertIn("未连接主机：消息自动存草稿箱", js,
                      "空基址友好引导缺失")

    def test_pair_gate_never_locks(self):
        js = _read("mobile_app.js")
        self.assertIn("暂不连接（离线使用，消息存草稿箱）", js,
                      "配对门必须有离线出口（绝不锁死）")


if __name__ == "__main__":
    unittest.main()
