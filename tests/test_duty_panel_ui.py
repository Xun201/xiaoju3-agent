# -*- coding: utf-8 -*-
"""批174 主线一 · 「今日履职」一屏感知面板前端锚（2026-11-19）。

老板口径：地基已经建完，缺的是「老板在哪里看到它在工作」。
本锚锁死三件事：
  ① 入口存在：小橘 DOCK 里有「今日履职」按钮，且图标是内联 SVG（禁 Emoji 凑数）；
  ② 数据来源唯一：只消费 /api/duty/today，前端自己不算任何口径；
  ③ 人话展示：复用现有 dp-row / dp-sub 样式，空态有话说，不堆参数。
"""
import os
import re
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(PROJECT_ROOT, name), encoding="utf-8") as f:
        return f.read()


class DutyPanelUIAnchors(unittest.TestCase):
    """今日履职面板：入口 / 数据源 / 人话渲染三重锚。"""

    def test_entry_button_exists_with_svg_icon(self):
        html = _read("index.html")
        self.assertIn('id="dock-duty"', html, "「今日履职」入口按钮缺失")
        self.assertIn("今日履职", html)
        # 图标纪律：内联矢量 SVG，禁 Emoji 凑数
        m = re.search(r'<button id="dock-duty".*?</button>', html, re.S)
        self.assertIsNotNone(m, "dock-duty 按钮片段取不到")
        frag = m.group(0)
        self.assertIn("<svg", frag, "图标必须是内联 SVG")
        for emoji in ("🕐", "⏰", "📋", "📊"):
            self.assertNotIn(emoji, frag, "图标禁用 Emoji：%s" % emoji)

    def test_consumes_only_duty_api(self):
        js = _read("console.js")
        self.assertIn("function fetchDutyToday()", js, "取数函数缺失")
        self.assertIn("fetch('/api/duty/today')", js, "未接后端 /api/duty/today")
        self.assertIn("getElementById('dock-duty')", js, "入口未绑事件")
        # 前端不许自己算统计口径——只许显示后端给的 summary/counts/items
        i = js.index("function fetchDutyToday()")
        body = js[i:i + 2600]
        self.assertIn("d.summary", body)
        self.assertIn("d.counts", body)
        self.assertIn("d.items", body)
        for forbidden in ("_duty_items_from_events", "_duty_summary"):
            self.assertNotIn(forbidden, body,
                             "前端复制了后端聚合口径（%s），会造成两套事实" % forbidden)

    def test_tool_panel_card_exists(self):
        """2026-11-19 老板真机反馈：入口藏在输入框三级菜单里找不到 → 必须在小工具
        面板「小橘监控」里有一张卡，且排在第一位（一进面板就看见）。"""
        js = _read("console.js")
        self.assertIn("renderDutyInto", js, "面板渲染函数缺失")
        self.assertIn("buildToolCard('今日履职'", js, "小工具面板缺「今日履职」卡片")
        i_duty = js.index("buildToolCard('今日履职'")
        i_pro = js.index("buildToolCard('主动性监控'")
        self.assertLess(i_duty, i_pro,
                        "今日履职必须排在主动性监控之前（一进面板第一眼就看到）")
        # 卡片图标/结构复用现有 buildToolCard，不另造一套
        self.assertIn("createElement('div')", js[i_duty - 400:i_duty])

    def test_human_readable_render(self):
        js = _read("console.js")
        i = js.index("function fetchDutyToday()")
        body = js[i:i + 2600]
        self.assertIn("dp-row", body, "未复用现有 popover 行样式")
        self.assertIn("dp-sub", body, "未复用现有次要文本样式")
        self.assertIn("showPopover(", body, "未走统一 popover 出口")
        # 空态必须人话，不能白屏
        self.assertIn("今天还没有需要你操心的记录", body, "空态无文案")
        # 察觉结论只显示结论，不显示窗口名（批135 隐私红线）
        self.assertNotIn("window_title", body, "察觉条目不许可带窗口名")
        self.assertIn("只记结论，不记画面", body)


class DutyBackendContractAnchors(unittest.TestCase):
    """后端契约锚：路由存在且形状固定（前端按此渲染）。"""

    def test_route_and_shape(self):
        src = _read("xiaoju3_dashboard.py")
        self.assertIn('@app.route("/api/duty/today")', src)
        i = src.index("def api_duty_today()")
        body = src[i:i + 2400]
        self.assertIn("_duty_items_from_events", body)
        self.assertIn("data = _duty_summary(items, pro)", body)
        # 响应形状：summary/counts 来自 _duty_summary，date/items/proactive 由路由补齐
        for key in ('"date": today', '"items": items', '"proactive": pro'):
            self.assertIn(key, body, "响应缺字段 %s" % key)
        j = src.index("def _duty_summary(")
        summ = src[j:j + 1200]
        for key in ('"counts"', '"summary"'):
            self.assertIn(key, summ, "_duty_summary 返回体缺 %s" % key)


if __name__ == "__main__":
    unittest.main()
