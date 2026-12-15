# -*- coding: utf-8 -*-
"""SplitSendButton：拆分按钮。

主钮执行当前动作；右侧箭头点开替代动作菜单，箭头与主钮之间「拉开一道缝」；
记住上次选择（QSettings("小橘3号","小橘3号_Qt") 组 split_send 键 action）。
actions: [(id, label, enabled)]，未接线的动作 enabled=False 如实标注。
"""
from PySide6.QtCore import (QAbstractAnimation, QEvent, QPoint, Property,
                            QSettings, Qt, Signal)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QHBoxLayout, QMenu,
                               QPushButton, QWidget)

from fx.motion import SPRING_MS, spring

SEAM_MAX = 8
ORG = "小橘3号"
APP = "小橘3号_Qt"


class _ChevronButton(QPushButton):
    """自绘线性下箭头（禁 emoji/字符凑数）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(18)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "QPushButton { background:#2a2f39; border:1px solid #343a46;"
            " border-left:none; border-radius:0px 10px 10px 0px; }"
            "QPushButton:hover { background:#323845; }")

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("#c9ced8"), 1.8))
        cx, cy = self.width() / 2.0, self.height() / 2.0
        p.drawLine(int(cx - 3.5), int(cy - 1.5), int(cx), int(cy + 2.0))
        p.drawLine(int(cx), int(cy + 2.0), int(cx + 3.5), int(cy - 1.5))


class SplitSendButton(QWidget):

    action_picked = Signal(str)

    def __init__(self, main_btn, actions, parent=None):
        super().__init__(parent)
        self._main = main_btn
        self._actions = list(actions)
        self._seam = 0.0
        self._menu = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        main_btn.setParent(self)
        lay.addWidget(main_btn)
        self._gap = QWidget(self)
        self._gap.setFixedWidth(0)
        self._gap.setStyleSheet("background:transparent;")
        lay.addWidget(self._gap)
        self._arrow = _ChevronButton(self)
        self._arrow.setFixedHeight(main_btn.sizeHint().height())
        lay.addWidget(self._arrow)
        self._arrow.clicked.connect(self.open_menu)
        self._main.installEventFilter(self)
        self._current = self._load()
        for aid, label, enabled in self._actions:
            if aid == self._current and enabled:
                main_btn.setText(label)
                break

    def get_seam(self):
        return self._seam

    def set_seam(self, v):
        self._seam = float(v)
        self._gap.setFixedWidth(max(0, int(round(self._seam))))

    seam = Property(float, get_seam, set_seam)

    def current_action(self):
        return self._current

    def main_widget(self):
        return self._main

    def arrow_widget(self):
        return self._arrow

    def gap_px(self):
        """菜单开着时主钮与箭头的净缝宽（断言用）。"""
        return self._arrow.geometry().left() - self._main.geometry().right() - 1

    def _load(self):
        s = QSettings(ORG, APP)
        s.beginGroup("split_send")
        v = str(s.value("action", "send"))
        s.endGroup()
        return v

    def remember(self, aid):
        self._current = str(aid)
        s = QSettings(ORG, APP)
        s.beginGroup("split_send")
        s.setValue("action", self._current)
        s.endGroup()

    def eventFilter(self, obj, ev):
        if obj is self._main and ev.type() == QEvent.Type.EnabledChange:
            self._arrow.setEnabled(self._main.isEnabled())
        return super().eventFilter(obj, ev)

    def open_menu(self):
        if self._menu is not None:
            return
        self._menu = QMenu(self)
        for aid, label, enabled in self._actions:
            act = self._menu.addAction(label)
            act.setEnabled(bool(enabled))
            if enabled:
                act.triggered.connect(
                    lambda _c=False, a=aid, lb=label: self._picked(a, lb))
        spring(self, "seam", SEAM_MAX, SPRING_MS).start(
            QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
        self._menu.aboutToHide.connect(self._menu_closed)
        self._menu.popup(self._arrow.mapToGlobal(
            QPoint(0, self._arrow.height())))

    def _picked(self, aid, label):
        self.remember(aid)
        self._main.setText(label)
        self.action_picked.emit(aid)

    def _menu_closed(self):
        m = self._menu
        self._menu = None
        if m is not None:
            m.deleteLater()
        spring(self, "seam", 0.0, SPRING_MS).start(
            QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
