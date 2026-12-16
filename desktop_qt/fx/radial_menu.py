# -*- coding: utf-8 -*-
"""径向菜单（0.0.28）：点「＋」→ 操作钮沿上弧弹开（极坐标+OutBack 弹簧），
再点「＋」按原路收回，「＋」随展开旋转 45°（变 ×），点空白也收回。自研实现。"""
import math

from PySide6.QtCore import (QAbstractAnimation, QPoint, Property, Qt, QVariantAnimation,
                            Signal)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QPushButton, QWidget

from fx.motion import SPRING_MS, spring_curve

RADIUS = 120
BTN_SIZE = 52
ARC_FROM = -165.0
ARC_TO = -15.0


class RadialPlusButton(QPushButton):
    """「＋」钮：展开进度 0→1 时自身旋转 45°（视觉变 ×）。"""

    action_picked = Signal(str)   # 子钮选中时由覆盖层转发

    def __init__(self, items, parent=None):
        super().__init__("＋", parent)
        self._items = list(items)
        self._frac = 0.0
        self._overlay = None
        self.setFixedSize(40, 40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("展开操作")
        self.clicked.connect(self._toggle)

    def get_frac(self):
        return self._frac

    def set_frac(self, v):
        self._frac = float(v)
        self.update()

    frac = Property(float, get_frac, set_frac)

    def _toggle(self):
        if self._overlay is None:
            self._overlay = RadialOverlay(self, self._items, self.window())
            self._overlay.action_picked.connect(self.action_picked)
            self._overlay.closed.connect(self._on_closed)
        else:
            self._overlay.retract()

    def _on_closed(self):
        self._overlay = None
        self.set_frac(0.0)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#2a2f39"))
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.drawEllipse(self.rect().adjusted(1, 1, -1, -1))
        p.translate(self.width() / 2.0, self.height() / 2.0)
        p.rotate(self._frac * 45.0)
        p.setPen(QPen(QColor("#e5e7eb"), 2))
        p.drawLine(-7, 0, 7, 0)
        p.drawLine(0, -7, 0, 7)


class RadialOverlay(QWidget):
    """全窗透明覆盖层：承载弧形操作钮；点空白收回；窗口缩放跟随。"""

    action_picked = Signal(str)
    closed = Signal()

    def __init__(self, anchor, items, window):
        super().__init__(window)
        self._anchor = anchor
        self._buttons = []
        self._anim = None
        self._frac = 0.0
        self.setStyleSheet("background:transparent;")
        window.installEventFilter(self)
        self.setGeometry(window.rect())
        c = self._center()
        n = len(items)
        # 0.0.73：按钮尺寸按最长文字实量（QFontMetrics）——3 字「传文件」
        # 曾被固定 52px 圆钮裁字（老板实拍）；全钮统一尺寸、文字居中
        fnt = QFont()
        fnt.setPixelSize(12)
        fm = QFontMetrics(fnt)
        size = max([BTN_SIZE] + [fm.horizontalAdvance(lbl) + 26
                                 for lbl, _k in items])
        self._btn_size = size
        self._buttons = []
        for i, (label, key) in enumerate(items):
            btn = QPushButton(label, self)
            btn.setFixedSize(size, size)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                "QPushButton { background:#2a2f39; border:1px solid #343a46;"
                " border-radius:%dpx; color:#e5e7eb; font-size:12px;"
                " padding:0px; }"
                "QPushButton:hover { background:#323845; }" % (size // 2))
            ang = math.radians(ARC_FROM + (ARC_TO - ARC_FROM) * i / max(1, n - 1))
            home = QPoint(int(c.x() + RADIUS * math.cos(ang) - size / 2.0),
                          int(c.y() + RADIUS * math.sin(ang) - size / 2.0))
            btn._home = home
            btn.move(c.x() - size // 2, c.y() - size // 2)
            btn.setVisible(False)
            btn.clicked.connect(lambda _c=False, k=key: self._pick(k))
            self._buttons.append(btn)
        self.raise_()
        self.show()
        self._animate(1.0)

    def _center(self):
        ap = self._anchor.mapTo(self.parentWidget(), QPoint(0, 0))
        return QPoint(ap.x() + self._anchor.width() // 2,
                      ap.y() + self._anchor.height() // 2)

    def eventFilter(self, obj, ev):
        from PySide6.QtCore import QEvent
        if obj is self.parentWidget() and ev.type() == QEvent.Type.Resize:
            self.setGeometry(self.parentWidget().rect())
        return super().eventFilter(obj, ev)

    def _animate(self, target):
        self._anim = QVariantAnimation(self)   # 父对象保活
        self._anim.setDuration(SPRING_MS + 40)
        self._anim.setEasingCurve(spring_curve())
        self._anim.setStartValue(self._frac)
        self._anim.setEndValue(float(target))
        self._anim.valueChanged.connect(lambda v: self._set_frac(float(v)))
        self._anim.finished.connect(lambda: self._finished(target))
        self._anim.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)

    def _finished(self, target):
        if target == 0.0:
            self.closed.emit()
            self.deleteLater()

    def _set_frac(self, v):
        self._frac = float(v)
        c = self._center()
        for btn in self._buttons:
            home = btn._home
            btn.move(int(c.x() + (home.x() - c.x()) * self._frac),
                     int(c.y() + (home.y() - c.y()) * self._frac))
            btn.setVisible(self._frac > 0.05)
        if hasattr(self._anchor, "set_frac"):
            self._anchor.set_frac(self._frac)

    def retract(self):
        if self._anim is not None and self._frac <= 0.0:
            return
        self._animate(0.0)

    def _pick(self, key):
        self.action_picked.emit(key)
        self.retract()

    def mousePressEvent(self, e):
        self.retract()   # 点空白收回
        e.accept()
