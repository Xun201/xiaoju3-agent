# -*- coding: utf-8 -*-
"""GooeyTabBar：粘滞标签栏（0.0.29，set-04 #25 行为自研）。
选中的是滑动胶囊：切换时胶囊「前缘先冲、后缘拖尾」产生拉伸粘滞感，随后收圆；
未选中=灰字，选中=浅底胶囊+亮字；无描边、无发光（0.0.24 定稿口径）。
可挂 QStackedWidget：切页签时内容跟随切换。高度 ≤36。"""
from PySide6.QtCore import (QAbstractAnimation, Property, QRect, QSize,
                            QVariantAnimation, Qt)
from PySide6.QtCore import QEasingCurve
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget


class GooeyTabBar(QWidget):
    """tabs: [文字]；stack: 可选 QStackedWidget（切换跟随）。
    pill_rect() 供取证：返回当前胶囊几何（本控件坐标）。"""

    def __init__(self, tabs, stack=None, parent=None):
        super().__init__(parent)
        self._tabs = list(tabs)
        self._stack = stack
        self._cur = 0
        self._t = 1.0          # 切换动画进度 0→1
        self._from = 0
        self._anim = None
        self._rects = []       # 每个页签的矩形（布局后计算）
        self.setMinimumHeight(36)
        self.setMaximumHeight(36)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for _t in self._tabs:
            pass

    def _layout_rects(self):
        """把宽度均分给各页签（窄窗也稳，不依赖字体测量）。"""
        w = max(1, self.width())
        n = max(1, len(self._tabs))
        cw = w / n
        self._rects = [QRect(int(i * cw) + 2, 4, int(cw) - 4, self.height() - 8)
                       for i in range(n)]

    def _current_rect(self):
        if not self._rects:
            self._layout_rects()
        return self._rects[self._cur]

    def pill_rect(self):
        """当前胶囊几何（动画中的中间值也可读，取证用）。"""
        if not self._rects:
            self._layout_rects()
        r = self._current_rect()
        if self._anim is not None and self._anim.state() == \
                QAbstractAnimation.State.Running:
            t = self._t
            fr = self._rects[self._from]
            # 前缘用快曲线、后缘用慢曲线 → 拉伸粘滞感
            import math
            te = 1 - (1 - t) ** 2          # ease-out
            ts = t * t                     # ease-in（拖尾）
            left = fr.left() + (r.left() - fr.left()) * min(1.0, te * 1.15)
            right = fr.right() + (r.right() - fr.right()) * ts
            if left > right:
                left, right = right, left
            stretch = 1.0 + 0.55 * math.sin(math.pi * min(1.0, t))
            cx = (left + right) / 2.0
            half = (right - left) / 2.0 * stretch
            return QRect(int(cx - half), r.top(), int(half * 2), r.height())
        return r

    def _set_t(self, v):
        self._t = float(v)
        self.update()

    t = Property(float, lambda s: s._t, lambda s, v: s._set_t(v))

    def setCurrent(self, i, animate=True):
        if i == self._cur or i < 0 or i >= len(self._tabs):
            return
        if not self._rects:
            self._layout_rects()
        self._from = self._cur
        self._cur = i
        if self._stack is not None:
            self._stack.setCurrentIndex(i)
        if not animate:
            self._t = 1.0
            self._anim = None
            self.update()
            return
        self._anim = QVariantAnimation(self)   # 父对象保活
        self._anim.setDuration(360)
        self._anim.setEasingCurve(QEasingCurve.Type.OutQuad)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.valueChanged.connect(lambda v: self._set_t(float(v)))
        self._anim.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)

    def mousePressEvent(self, e):
        if not self._rects:
            self._layout_rects()
        for i, r in enumerate(self._rects):
            if r.contains(e.position().toPoint()):
                self.setCurrent(i)
                e.accept()
                return
        e.accept()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._rects = []
        self.update()

    def sizeHint(self):
        return QSize(360, 36)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        pill = self.pill_rect().adjusted(2, 2, -2, -2)
        if pill.width() > 4:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#2a2f39"))
            p.drawRoundedRect(pill, (self.height() - 8) // 2, (self.height() - 8) // 2)
        f = QFont("Microsoft YaHei UI", 10)
        p.setFont(f)
        for i, r in enumerate(self._rects):
            if r.width() <= 8:
                continue
            p.setPen(QColor("#e5e7eb") if i == self._cur else QColor("#a9b1c1"))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._tabs[i])
