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
        body = js[i:i + 8000]   # 三色证据门把渲染函数拉长了，窗口跟着放宽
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
        body = js[i:i + 8000]   # 三色证据门把渲染函数拉长了，窗口跟着放宽
        self.assertIn("dp-row", body, "未复用现有 popover 行样式")
        self.assertIn("dp-sub", body, "未复用现有次要文本样式")
        self.assertIn("showPopover(", body, "未走统一 popover 出口")
        # 空态必须人话，不能白屏
        self.assertIn("今天还没有留下证据的履职记录", body, "空态无文案")
        # 察觉结论只显示结论，不显示窗口名（批135 隐私红线）：前端只许读
        # note 字段（proactive.add_sense_note 源头已拒收进程名/窗口标题）
        self.assertNotIn("window_title", body, "察觉条目不许可带窗口名")
        self.assertIn("n.note", body, "察觉条目必须只渲染结论字段 note")


class DutyBackendContractAnchors(unittest.TestCase):
    """后端契约锚：路由存在且形状固定（前端按此渲染）。"""

    def test_route_and_shape(self):
        src = _read("xiaoju3_dashboard.py")
        self.assertIn('@app.route("/api/duty/today")', src)
        i = src.index("def api_duty_today()")
        body = src[i:i + 6000]   # 两路察觉合并后函数体变长，窗口同步放宽
        self.assertIn("_duty_items_from_events", body)
        self.assertIn("data = _duty_summary(items, pro)", body)
        # 响应形状：summary/counts 来自 _duty_summary，date/items/proactive 由路由补齐
        for key in ('"date": today', '"items": items', '"proactive": pro'):
            self.assertIn(key, body, "响应缺字段 %s" % key)
        j = src.index("def _duty_summary(")
        summ = src[j:j + 1200]
        for key in ('"counts"', '"summary"'):
            self.assertIn(key, summ, "_duty_summary 返回体缺 %s" % key)

    def test_cross_day_perception_filtered(self):
        """跨日过滤锚（2026-11-26 实抓 bug）。

        事故：接口 date=2026-11-26，但 items 里混着 2026-11-25T23:41 的察觉。
        根因：proactive.get_sense_notes() 取「最近 N 条」不按日期过滤，而
        sense_db 那一路是按 today 过滤的；两路合并后昨天深夜的事算进了今天。
        修法=合并前按 ts 前缀过滤，只算今天的；没有 ts 的旧数据无依据判断，保留。
        """
        src = _read("xiaoju3_dashboard.py")
        i = src.index("def api_duty_today()")
        body = src[i:i + 6000]
        self.assertIn('ts = str(note.get("ts") or "")', body,
                      "察觉合并没取 ts，无法做跨日过滤")
        self.assertIn("if ts and not ts.startswith(today):", body,
                      "察觉合并缺跨日过滤：昨天的事会被算进今天")
        self.assertIn("merged.append({\"ts\": ts,", body,
                      "合并后的条目必须回填过滤用的 ts，不能另取一份")


class ComposerColorAnchor(unittest.TestCase):
    """输入区配色锚（2026-11-19 老板选 A）。

    背景：输入框底色先后被纸色浮层（#fffdf9）与主题变量带偏过，老板两次问
    「怎么颜色又变了」。定案=纯白 #ffffff（对标 DeepSeek），本锚防再漂。
    """

    def _composer_blocks(self):
        """只取「行首就是 .composer」的规则块。

        不能裸匹配 `.composer {`——深色模式规则是
        `html[data-appearance="dark"] .composer { background:#22262e }`，
        裸匹配会把它当成主口径（假红）。
        """
        html = _read("index.html")
        return re.findall(r'(?m)^[ \t]*\.composer\s*\{[^}]*\}', html), html

    def test_composer_is_pure_white(self):
        blocks, _ = self._composer_blocks()
        self.assertTrue(blocks, "找不到 .composer 样式块")
        for blk in blocks:
            if "background:" not in blk:
                continue
            m = re.search(r'background:\s*([^;]+);', blk)
            val = m.group(1).strip()
            self.assertEqual(val, "#ffffff",
                             "输入区底色必须是纯白，实际=%s（老板定案 A）" % val)

    def test_no_theme_var_or_legacy_color_leaks_into_composer(self):
        blocks, _ = self._composer_blocks()
        joined = "\n".join(blocks)
        for bad in ("var(--v0-card", "var(--color-card", "#fffdf9",
                    "#203170", "#d96f2b"):
            self.assertNotIn(bad, joined,
                             "输入区颜色被带偏：出现 %s（老板定案=纯白）" % bad)


    def test_render_fn_is_top_level_scope(self):
        """2026-11-19 老板真机「点不开」根因：renderDutyInto 原本定义在 DOCK 初始化的
        内层作用域，工具面板点卡片调它 → ReferenceError，点了没反应。
        锚：它必须是顶层函数（4 空格缩进），与 renderProactiveInto 同层。"""
        js = _read("console.js")
        m = re.search(r'(?m)^([ \t]*)function renderDutyInto\(', js)
        self.assertIsNotNone(m, "renderDutyInto 未定义")
        self.assertEqual(m.group(1), "    ",
                         "renderDutyInto 必须在顶层作用域（4 空格缩进），"
                         "否则工具面板点不开")
        # 与主动性监控渲染函数必须同层
        m2 = re.search(r'(?m)^([ \t]*)function renderProactiveInto\(', js)
        self.assertIsNotNone(m2)
        self.assertEqual(m.group(1), m2.group(1), "两者必须同层，否则一个是死引用")


if __name__ == "__main__":
    unittest.main()
