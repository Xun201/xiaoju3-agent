# -*- coding: utf-8 -*-
"""CommandPalette：全局命令面板（0.0.59，老板拍板「甲」之一，借 Obsidian 行为）。

- Ctrl+P（用户主动按键）弹出：覆盖主窗中央＋背景暗化；输入实时过滤（子串、
  不分大小写）；↑/↓ 选择、回车执行、Esc 关闭；无结果显示「没有匹配的命令」。
- 样式沿用深色控制台（#1b1e24/#22262e/#2f3540），无霓虹无 Emoji 图标。
- 命令列表由宿主每次打开时通过 provider() 重建（闭包拿最新状态）。
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem,
                               QVBoxLayout, QWidget)

_NO_MATCH = "没有匹配的命令"


class _PaletteEdit(QLineEdit):
    """面板输入框：↑/↓ 选、回车执行、Esc 关（其余键走正常输入）。"""

    def __init__(self, palette):
        super().__init__()
        self._pal = palette

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key.Key_Down:
            self._pal.move_current(1)
            e.accept()
            return
        if k == Qt.Key.Key_Up:
            self._pal.move_current(-1)
            e.accept()
            return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._pal.exec_current()
            e.accept()
            return
        if k == Qt.Key.Key_Escape:
            self._pal.close()
            e.accept()
            return
        super().keyPressEvent(e)


class CommandPalette(QWidget):
    """窗口内覆盖式命令面板。commands provider 返回 [(名称, 回调), …]。"""

    def __init__(self, window, provider):
        super().__init__(window)
        self._win = window
        self._provider = provider
        self._cmds = []
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("background: rgba(8,10,14,160);")
        self.setVisible(False)

        panel = QFrame(self)
        panel.setFixedWidth(560)
        panel.setStyleSheet(
            "QFrame { background:#1b1e24; border:1px solid #2f3540;"
            " border-radius:10px; }")
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(10, 10, 10, 10)
        pv.setSpacing(6)
        self._edit = _PaletteEdit(self)
        self._edit.setPlaceholderText("输入命令或卡片名…（↑/↓ 选择，回车执行，Esc 关闭）")
        self._edit.setStyleSheet(
            "QLineEdit { background:#22262e; border:1px solid #343a46;"
            " border-radius:8px; color:#e5e7eb; font-size:14px; padding:6px 8px; }")
        pv.addWidget(self._edit)
        self._list = QListWidget()
        self._list.setFixedHeight(300)
        self._list.setStyleSheet(
            "QListWidget { background:#16181d; border:none; color:#c9ced8;"
            " font-size:13px; }"
            "QListWidget::item { padding:5px 8px; border-radius:6px; }"
            "QListWidget::item:selected { background:#2f6fed; color:#ffffff; }")
        pv.addWidget(self._list, 1)
        hint = QLabel("↑/↓ 选择 ｜ 回车执行 ｜ Esc 关闭")
        hint.setStyleSheet("color:#98a2b3; font-size:11px;"
                           "background:transparent; border:none;")
        hint.setAlignment(Qt.AlignmentFlag.AlignRight)
        pv.addWidget(hint)

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setRowStretch(0, 5)
        grid.setRowStretch(2, 6)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(2, 1)
        grid.addWidget(panel, 1, 1)

        self._edit.textChanged.connect(lambda _t: self._fill())
        self._list.itemClicked.connect(self._exec_item)

    # ---- 对外 ----
    def open(self):
        self.setGeometry(0, 0, self._win.width(), self._win.height())
        self._edit.clear()
        self._fill()
        self.show()
        self.raise_()
        self._edit.setFocus()

    def close(self):
        self.hide()

    # ---- 内部 ----
    def _fill(self):
        text = self._edit.text().strip().lower()
        self._cmds = self._provider()
        matched = [(n, cb) for n, cb in self._cmds
                   if text in n.lower()] if text else list(self._cmds)
        self._list.clear()
        if not matched:
            it = QListWidgetItem(_NO_MATCH)
            it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsSelectable
                        & ~Qt.ItemFlag.ItemIsEnabled)
            self._list.addItem(it)
            return
        for n, cb in matched:
            it = QListWidgetItem(n)
            it.setData(Qt.ItemDataRole.UserRole, cb)
            self._list.addItem(it)
        self._list.setCurrentRow(0)

    def move_current(self, delta):
        row = self._list.currentRow() + delta
        row = max(0, min(row, self._list.count() - 1))
        if self._list.count() > 0:
            self._list.setCurrentRow(row)

    def exec_current(self):
        it = self._list.currentItem()
        if it is None:
            return
        cb = it.data(Qt.ItemDataRole.UserRole)
        self.close()
        if callable(cb):
            cb()

    def _exec_item(self, item):
        cb = item.data(Qt.ItemDataRole.UserRole)
        self.close()
        if callable(cb):
            cb()
