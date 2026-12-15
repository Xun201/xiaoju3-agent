# -*- coding: utf-8 -*-
"""ToastStack：右上角卡片式通知堆叠（0.0.25）。
新卡从顶部弹落（弹簧）、旧卡被推着下移；2.5 秒后淡出下滑消失；
最多同时 3 条，超出挤掉最旧。覆盖层本体鼠标穿透，只有通知卡可点。"""
from PySide6.QtCore import (QAbstractAnimation, QEvent, QPoint, QPropertyAnimation,
                            Qt, QTimer)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QFrame, QGraphicsOpacityEffect, QLabel,
                               QVBoxLayout, QWidget)

from fx.motion import SPRING_MS, spring_curve

MAX_TOASTS = 3
STACK_W = 300
LIFE_MS = 2500


class _Toast(QFrame):
    """单条通知卡（自绘圆角底，通知本身是控件不是面板）。"""

    def __init__(self, text, parent=None):
        super().__init__(parent)
        self._pos_anim = None
        self._eff = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lb = QLabel(text)
        lb.setWordWrap(True)
        lb.setStyleSheet("color:#e5e7eb; font-size:13px; background:transparent;")
        lay.addWidget(lb)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(0.5, 0.5, self.width() - 1.0, self.height() - 1.0,
                            10, 10)
        p.fillPath(path, QColor("#22262e"))
        p.setPen(QPen(QColor(255, 255, 255, 15), 1))
        p.drawPath(path)


class ToastStack(QWidget):

    def __init__(self, window, width=STACK_W):
        super().__init__(window)
        self._win = window
        self._toasts = []   # 下标 0 = 最新（在最上）
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setStyleSheet("background:transparent;")
        window.installEventFilter(self)
        self._reposition()

    def eventFilter(self, obj, ev):
        if obj is self._win and ev.type() == QEvent.Type.Resize:
            self._reposition()
        return super().eventFilter(obj, ev)

    def _reposition(self):
        self.setGeometry(self._win.width() - STACK_W - 24, 64,
                         STACK_W, max(160, self._win.height() // 2))

    def push(self, text):
        t = _Toast(text, self)
        t.setFixedWidth(STACK_W - 12)
        t.adjustSize()
        while len(self._toasts) >= MAX_TOASTS:
            self._dismiss(self._toasts[-1], fast=True)
        self._toasts.insert(0, t)
        t.move(4, -t.height() - 8)   # 从顶部之外落入
        eff = QGraphicsOpacityEffect(t)
        t.setGraphicsEffect(eff)
        t._eff = eff
        self._relayout()
        f = QPropertyAnimation(eff, b"opacity", t)   # 父=t 保活
        f.setDuration(180)
        f.setStartValue(0.0)
        f.setEndValue(1.0)
        f.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)
        QTimer.singleShot(LIFE_MS, lambda: self._dismiss(t))
        return t

    def _dismiss(self, t, fast=False):
        if t not in self._toasts:
            return
        self._toasts.remove(t)
        eff = t._eff
        if eff is not None:
            f = QPropertyAnimation(eff, b"opacity", t)   # 父=t 保活
            f.setDuration(160 if fast else 220)
            f.setStartValue(eff.opacity())
            f.setEndValue(0.0)
            f.finished.connect(t.deleteLater)
            f.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)
        else:
            t.deleteLater()
        self._relayout()

    def _relayout(self):
        """自上而下排布；被挤动的旧卡用弹簧滑到新位置。"""
        y = 0
        for t in self._toasts:
            tx, ty = 4, y
            y += t.height() + 10
            if t._pos_anim is not None:
                try:
                    t._pos_anim.stop()
                except RuntimeError:
                    pass
                t._pos_anim = None
            a = QPropertyAnimation(t, b"pos", t)   # 父=t 保活（fx01 教训）
            a.setDuration(200)
            a.setEasingCurve(spring_curve())
            a.setEndValue(QPoint(tx, ty))
            a.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)
            t._pos_anim = a
