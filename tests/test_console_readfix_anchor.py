"""老板真机三问题 · B/C 前端修复锚（2026-11-29）。

B（console.js 新回复按钮）：真未读标志——只在「确已滚离底部且有新内容
挂载」时显示，滚到底/点击清零，纯翻历史绝不冒头（老板原话：我都已经
看过最新的了，为什么往上拉的时候还显示新消息）。
C（待办主行）：title 悬停全文 + ▸/▾ 展开切换 + 展开态 CSS 多行；
收起态单行省略与元信息（时间/P0/删除）不换行不压缩原样保留。
"""
import io
import os
import unittest


def _read(name):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return io.open(os.path.join(root, name), encoding="utf-8").read()


class NewReplyUnreadFlagAnchor(unittest.TestCase):
    """B：console.js 真未读标志（老板 2026-11-29 ①）。"""

    def setUp(self):
        self.js = _read("console.js")

    def test_unread_flag_declared_and_set_on_growth(self):
        # 标志声明 + 增长判未读必须同时要求「确已滚离底部」
        # （_scrollFollow 是隐式全局、初值 undefined——用 === false 精确判，
        #  页面刚加载未滚动时绝不计未读）
        self.assertIn("var _hasUnread = false;", self.js)
        self.assertIn("el.scrollHeight > _lastSeenScrollH", self.js)
        self.assertIn("_scrollFollow === false", self.js)
        # 首次只立基线，防加载误亮
        self.assertIn("_lastSeenScrollH === 0", self.js)

    def test_button_hidden_without_unread_or_at_bottom(self):
        # 显示条件：非底部 且 有未读；二者缺一即移除（纯翻历史不冒头）
        self.assertIn("if (_scrollFollow || !_hasUnread) {", self.js)

    def test_unread_cleared_on_bottom_and_click(self):
        self.assertIn("if (nearBottom) _hasUnread = false;", self.js)
        self.assertIn("_hasUnread = false;   // 点按=读毕清零", self.js)


class TodoTextExpandAnchor(unittest.TestCase):
    """C：待办主行 title + 展开箭头 + 展开态 CSS（老板 2026-11-29 ③）。"""

    def setUp(self):
        self.js = _read("console.js")
        self.html = _read("index.html")

    def test_title_and_toggle_in_render(self):
        # 主行 title 悬停显示全文（escapeHtml 已转义双引号，属性值安全）
        self.assertIn('title="${escapeHtml(t.content)}"', self.js)
        # ▸/▾ 展开箭头（与既有 todo-note-toggle 同形态）+ 点击处理
        self.assertIn('span.todo-text-toggle', self.js)
        self.assertIn("todo-text-expanded", self.js)
        self.assertIn("expandedTodos", self.js)

    def test_expanded_css_overrides_ellipsis(self):
        self.assertIn(".todo-text-expanded", self.html)
        block = self.html[self.html.index(".todo-text-expanded"):]
        block = block[:block.index("}")]
        # 展开态必须覆盖三件套：可换行、不裁剪、不省略
        self.assertIn("white-space: normal", block)
        self.assertIn("overflow: visible", block)
        self.assertIn("text-overflow: clip", block)
        # 收起态单行省略原样保留（老板原话：省略的东西收起来要能展开看）
        self.assertIn("text-overflow: ellipsis", self.html)

    def test_collapsed_meta_stays_nowrap(self):
        # 元信息（时间等）不换行不压缩——老板原话约束，展开态也不许挤
        self.assertIn("html body .todos-list .todo-time {", self.html)
        self.assertIn("white-space: nowrap", self.html)


if __name__ == "__main__":
    unittest.main()
