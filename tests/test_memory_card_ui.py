# -*- coding: utf-8 -*-
"""「记忆查看」卡片锚（2026-11-21 A1 收口）。

三件事必须锁死：
① 深色主题下不许出现白底（老板圈过——.mem-list 曾写死 #fafafa）；
② 卡片必须显示条数与「怎么删」的提示（否则看着像摆设）；
③ 删除走二次确认 + 内联 SVG 图标，不许 Emoji。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


def _css_block(css, selector):
    at = css.index(selector + " {")
    return css[at:at + 400]


def test_mem_list_uses_theme_variables():
    css = _read("index.html")
    block = _css_block(css, ".mem-list")
    assert "var(--color-card" in block, \
        "记忆列表背景必须走主题变量，否则深色主题下是一条白底"
    assert not re.search(r"background:\s*#(fff|fafafa|ffffff)\b", block), \
        "记忆列表不许写死浅色背景"


def test_mem_row_border_uses_theme_variables():
    css = _read("index.html")
    block = _css_block(css, ".mem-row + .mem-row")
    assert "var(--color-border" in block


def test_card_shows_count_and_delete_hint():
    js = _read("console.js")
    assert "'共 ' + items.length + ' 条'" in js
    assert "右侧可删除" in js


def test_empty_state_mentions_new_categories():
    """空态文案要反映五类抽取，不再只提「记住…」。"""
    js = _read("console.js")
    at = js.index("长期记忆还是空的")
    block = js[at:at + 300]
    assert "我不吃香菜" in block or "两点睡" in block


def test_delete_has_confirm_and_svg_icon():
    js = _read("console.js")
    at = js.index("function loadMemoryInto")
    block = js[at:at + 6000]
    assert "showConfirm(" in block
    assert "ICON_SVGS.trash" in block
    assert "api/memory/delete" in block
    # 删除后必须重载列表，否则删了还显示
    assert "loadMemoryInto(body)" in block
