# -*- coding: utf-8 -*-
"""StrikeLabel：勾选时删除线从左往右划过文字（弹簧 220ms），取消勾选回退。"""
from PySide6.QtCore import Property, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QLabel

from fx.motion import SPRING_MS, spring

STRIKE = QColor("#9aa7bd")


class StrikeLabel(QLabel):

    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self._strike = 0.0

    def get_strike(self):
        return self._strike

    def set_strike(self, v):
        self._strike = float(v)
        self.update()

    strike = Property(float, get_strike, set_strike)

    def strike_to(self, on):
        spring(self, "strike", 1.0 if on else 0.0, SPRING_MS).start()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._strike <= 0.01:
            return
        p = QPainter(self)
        fm = self.fontMetrics()
        y = self.rect().center().y() + 1
        w_text = fm.horizontalAdvance(self.text())
        w_line = int(w_text * min(1.0, self._strike))
        p.setPen(QPen(STRIKE, 1))
        p.drawLine(2, y, 2 + w_line, y)
