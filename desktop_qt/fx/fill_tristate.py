# -*- coding: utf-8 -*-
"""FillCheck：三态勾选框。

父框按已选子项比例从底部填充（3/5 = 60% 高度），全选实心对勾，无选空框。
external=True 时点击不自改比例，由调用方同步后 set_counts（父框用）。
"""
from PySide6.QtCore import QAbstractAnimation, Property, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton

from fx.motion import SPRING_MS, spring

BOX_BG = QColor("#262b34")
BOX_BORDER = QColor("#4b5563")
FILL = QColor("#2f6fed")


class FillCheck(QAbstractButton):

    def __init__(self, size=20, external=False, parent=None):
        super().__init__(parent)
        self._ratio = 0.0
        self._sel = 0
        self._total = 0
        self._external = bool(external)
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def get_ratio(self):
        return self._ratio

    def set_ratio(self, v):
        self._ratio = float(v)
        self.update()

    ratio = Property(float, get_ratio, set_ratio)

    def counts(self):
        return (self._sel, self._total)

    def set_counts(self, sel, total, animate=True):
        total = max(0, int(total))
        sel = max(0, min(int(sel), total))
        self._sel, self._total = sel, total
        r = (sel / total) if total else 0.0
        if animate:
            spring(self, "ratio", r, SPRING_MS).start(
                QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
        else:
            self.set_ratio(r)
        self.update()

    def is_full(self):
        return self._total > 0 and self._sel >= self._total

    def text(self):
        if self._total <= 0:
            return "—"
        if self.is_full():
            return "全选"
        if self._sel > 0:
            return "%d/%d" % (self._sel, self._total)
        return "未选"

    def cycle(self):
        """自管翻转：未满→全选；已满→清空。mousePress 与外部驱动共用。"""
        if self.is_full():
            self.set_counts(0, self._total)
        else:
            self.set_counts(self._total, self._total)
        self.clicked.emit()

    def mousePressEvent(self, e):
        if self._external:
            e.accept()
            self.clicked.emit()
            return
        self.cycle()
        e.accept()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        outline = QRectF(0.75, 0.75, w - 1.5, h - 1.5)
        path = QPainterPath()
        path.addRoundedRect(outline, 5.0, 5.0)
        p.setPen(QPen(BOX_BORDER, 1.2))
        p.setBrush(BOX_BG)
        p.drawPath(path)
        if self._ratio > 0.001:
            p.save()
            p.setClipPath(path)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(FILL)
            fh = max(0.0, min(self._ratio, 1.0)) * h
            p.drawRect(QRectF(0.0, h - fh, w, fh))
            p.restore()
        if self.is_full():
            p.setPen(QPen(QColor("#ffffff"), 2.0))
            p.drawLine(int(w * 0.28), int(h * 0.52), int(w * 0.44), int(h * 0.68))
            p.drawLine(int(w * 0.44), int(h * 0.68), int(w * 0.72), int(h * 0.34))
