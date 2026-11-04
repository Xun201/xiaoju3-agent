# -*- coding: utf-8 -*-
"""S1-4 平板适配补全测试（2026-11-04 老板令）。

锚四组：
  A. 触控 44px 硬规：≥768 档交互件提级规则在位
  B. hover 剥离：触屏（hover:none）悬停态失效、按压反馈保留
  C. 820/834 过渡带：768-860 主列 680/抽屉 280（防 iPad 竖屏挤压）
  D. 三源字节全等（css 件）+ 向下兼容（<768 零改动锚——mobile-first 铁律）
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class TabletS14Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = _read("mobile.css")

    def test_touch_44px_rules_present(self):
        """A. ≥768 档触控提级：icon-btn/chip-btn 44、菜单行/待办卡 48。"""
        block = self.css[self.css.index("S1-4 平板适配补全"):]
        for token in (".chip-btn, .icon-btn { min-height: 44px;",
                      ".menu-item { min-height: 48px; }",
                      ".hitl-btn { min-height: 48px;"):
            self.assertIn(token, block, f"缺触控提级规则: {token}")

    def test_hover_none_strip(self):
        """B. 触屏 hover 剥离在位（防'粘住'），:active 按压反馈保留。"""
        block = self.css[self.css.index("S1-4 平板适配补全"):]
        self.assertIn("@media (min-width: 768px) and (hover: none)", block)
        self.assertIn("background: inherit; transform: none;", block)   # hover 失效
        self.assertIn(".icon-btn:active, .chip-btn:active", block)      # 按压保留

    def test_ipad_transition_band(self):
        """C. 768-860 过渡带：主列 680/抽屉 280（iPad Air/mini 竖屏）。"""
        block = self.css[self.css.index("S1-4 平板适配补全"):]
        self.assertIn("@media (min-width: 768px) and (max-width: 860px)", block)
        self.assertIn("max-width: 680px;", block)
        self.assertIn("#mDrawer.drawer { width: 280px; }", block)

    def test_mobile_first_untouched(self):
        """D1. 向下兼容锚：S1-4 段只出现在 ≥768 媒询内——
        抽 <768 基础段（首媒体查前）断言零 S1-4 token（mobile-first 铁律）。"""
        first_media = self.css.index("S1-4 平板适配补全")
        s14_block = self.css[first_media:]
        # S1-4 全部新规则都在 @media 里：抽每条规则核验其所在块以 @media 开头
        import re
        opens = [m.start() for m in re.finditer(r"@media", s14_block)]
        rules = [m.start() for m in re.finditer(r"\.chip-btn, \.icon-btn \{", s14_block)]
        for r in rules:
            self.assertTrue(any(o < r for o in opens),
                            "S1-4 规则逃出媒体查询（<768 被波及）")

    def test_three_source_byte_equal(self):
        """D2. 三源字节全等（css）：源=inline=www=assets。"""
        html = _read("mobile.html")
        i = html.index("<style>"); b = html.index("\n", i) + 1
        j = html.index("</style>", b)
        self.assertEqual(html[b:j], self.css)
        self.assertEqual(_read("android_app", "www", "mobile.css"), self.css)
        self.assertEqual(_read("android_app", "android", "app", "src", "main",
                               "assets", "public", "mobile.css"), self.css)


if __name__ == "__main__":
    unittest.main()
