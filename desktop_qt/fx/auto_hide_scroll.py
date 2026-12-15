# -*- coding: utf-8 -*-
"""AutoHideScroll：滚动条平时隐形，滚动/悬停时浮现，停止 800ms 后淡出。
挂在任意 QScrollArea 上即可，不影响滚动功能本身。"""
from PySide6.QtCore import QObject, QEvent, QTimer
from PySide6.QtWidgets import QScrollArea


class AutoHideScroll(QObject):

    def __init__(self, sa, parent=None):
        super().__init__(parent)
        self._sa = sa
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(800)
        self._timer.timeout.connect(self._hide)
        sa.installEventFilter(self)
        sa.viewport().installEventFilter(self)
        sb = sa.verticalScrollBar()
        sb.valueChanged.connect(self._on_scroll)
        self._apply(0)

    def _on_scroll(self, _val=0):
        self._apply(89)   # ≈0.35
        self._timer.start()

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Enter:
            self._apply(56)   # ≈0.22
            self._timer.stop()
        elif ev.type() == QEvent.Type.Leave:
            self._timer.start()
        return super().eventFilter(obj, ev)

    def _hide(self):
        self._apply(0)

    def _apply(self, a):
        self._alpha = a
        self._sa.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollArea::vertical { width: 8px; background: transparent; }"
            "QScrollArea::vertical::handle { background: rgba(255,255,255,%d);"
            " border-radius: 4px; min-height: 30px; }"
            "QScrollArea::vertical::add-line, QScrollArea::vertical::sub-line"
            " { height: 0px; }"
            "QScrollArea::vertical::track { background: transparent; }" % a)
