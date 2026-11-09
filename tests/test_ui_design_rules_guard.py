# -*- coding: utf-8 -*-
"""UI 设计规则守卫（UI_Design_Rules.md 铁律自动化，批63）。

2026-11-09 老板令：任何前端改动必须遵循 UI_Design_Rules.md，严禁廉价感。
本测试把规则的可机检面固化成锚：
- 廉价大阴影（blur≥10px 无小偏移衬底的 drop 系）禁入 index.html/console.js；
- 浮层/弹卡底色用纸色（#fffdf9）或设计令牌，不上纯白；
- 队长验收过的语义渐变（进度条三档/思考指示线/骨架屏）是白名单，锁定防误扫；
- 蓝线贴线契约（resizer 纯白热区）不受 UI 清扫波及（回归守卫）。
"""
import os
import re
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

BANNED_SHADOW_RE = re.compile(
    r"box-shadow:\s*[^;]*\b0\s+(1[0-9]|[2-9]\d)px\s+(2[0-9]|[3-9]\d)px")


def _read(name):
    with open(os.path.join(PROJECT_ROOT, name), encoding="utf-8") as f:
        return f.read()


class UIIndexCheapFeelGuard(unittest.TestCase):
    """index.html：廉价感三禁（大阴影/浮层纯白/意外新渐变）。"""

    def setUp(self):
        self.html = _read("index.html")

    def test_no_cheap_big_shadows(self):
        """廉价大阴影禁入：blur≥10px 的深色大 drop 系 box-shadow 清零。"""
        hits = [m.group(0) for m in
                BANNED_SHADOW_RE.finditer(self.html)]
        self.assertEqual(
            hits, [],
            msg="发现廉价大阴影（UI_Design_Rules 铁律5）: %s" % hits)

    def test_floating_layers_use_paper_color(self):
        """弹卡/浮层底色：纸色 #fffdf9 或令牌，不再大面积纯白。"""
        for cls in (".xj3-modal-card {", ".v0-disk-menu {",
                    ".input-dock-menu, .dock-popover {"):
            i = self.html.index(cls)
            block = self.html[i:self.html.index("}", i)]
            bg = re.search(r"background:\s*([^;]+);", block)
            self.assertIsNotNone(bg, msg="%s 缺 background" % cls)
            self.assertNotIn("#ffffff", bg.group(1),
                             msg="%s 仍用纯白: %s" % (cls, bg.group(1)))

    def test_composer_shadow_not_stack_of_three(self):
        """composer 三层叠影收敛为两层（廉价阴影铁律）。"""
        for m in re.finditer(r"\.composer \{[^}]*\}", self.html):
            block = m.group(0)
            layers = len(re.findall(r"rgba\(", block.split("box-shadow")[-1])) \
                if "box-shadow" in block else 0
            self.assertLessEqual(layers, 2, msg="composer 阴影层数>2: %s" % block)

    def test_semantic_gradient_whitelist_locked(self):
        """语义渐变白名单锁定（队长验收过的答辩微调，不许误扫也不许漂移）。"""
        self.assertIn(
            "background-image: linear-gradient(90deg, #f6b26b, #e8833a)",
            self.html)
        for pair in ("#7bc98a, #2fa24c", "#f5d06f, #eab308", "#ef8b87, #e0433f"):
            self.assertIn("linear-gradient(90deg, %s)" % pair, self.html)

    def test_gradient_total_count_not_growing(self):
        """渐变总量不增长（语义白名单 6 处封顶，装饰渐变禁新增）。"""
        self.assertLessEqual(self.html.count("gradient("), 6,
                             msg="出现新的装饰渐变（白名单6处封顶）")

    def test_blueline_resizer_contract_untouched(self):
        """蓝线贴线契约不受 UI 清扫波及：resizer 热区保持纯白。"""
        self.assertIn("background: #ffffff", self.html)   # sidebar_resize 锚同源


class UIConsoleGuard(unittest.TestCase):
    """console.js：F5 模块零黑色、无新增渐变；规则文件在位。"""

    def test_f5_module_no_pure_black_no_gradient(self):
        src = _read("console.js")
        block = src[src.index("F5/Ctrl+R 刷新修复"):
                    src.index("Vendored QR 库")]
        self.assertNotIn("#000000", block)
        self.assertNotIn("#000;", block)
        self.assertNotIn("gradient(", block)

    def test_ui_rules_doc_exists_and_binds(self):
        path = os.path.join(PROJECT_ROOT, "UI_Design_Rules.md")
        self.assertTrue(os.path.isfile(path), "UI_Design_Rules.md 缺失")
        with open(path, encoding="utf-8") as f:
            rules = f.read()
        self.assertIn("严禁廉价感", rules)
        self.assertIn("禁用廉价感元素", rules)
        for banned in ("发光标题", "渐变按钮", "emoji 当图标"):
            self.assertIn(banned, rules)


if __name__ == "__main__":
    unittest.main()
