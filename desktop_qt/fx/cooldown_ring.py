# -*- coding: utf-8 -*-
"""CooldownButton：冷却重发按钮。

动作完成后 start_cooldown()：环形倒计时走完才可再点；太早点被轻拒
（晃动 + 显示剩余秒），连续拒绝使下次冷却递增（×1.5，封顶 40s）；
冷却完成时按钮扫过一道高光。
"""
import math

from PySide6.QtCore import (QAbstractAnimation, Property, QRectF, Qt, QTimer)
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QPushButton

from fx.motion import spring

TRACK = QColor(255, 255, 255, 38)
RING = QColor("#2f6fed")
INK = QColor("#e5e7eb")
VEIL = QColor(22, 24, 29, 205)
BASE_SECONDS = 6.0
ESCALATE = 1.5
CAP_SECONDS = 40.0


class CooldownButton(QPushButton):

    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self._label = str(text)
        self._remaining = 0.0
        self._total = 0.0
        self._rejects = 0
        self._gloss = 0.0
        self._shake = 0.0
        self._home_x = 0
        self._timer = QTimer(self)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._tick)

    def get_ring(self):
        return (self._remaining / self._total) if self._total > 0 else 0.0

    def set_ring(self, _v):
        self.update()

    ring = Property(float, get_ring, set_ring)

    def get_gloss(self):
        return self._gloss

    def set_gloss(self, v):
        self._gloss = float(v)
        self.update()

    gloss = Property(float, get_gloss, set_gloss)

    def get_shake(self):
        return self._shake

    def set_shake(self, v):
        self._shake = float(v)
        off = math.sin(self._shake * math.pi * 5) * 3.0 * (1.0 - self._shake)
        self.move(int(round(self._home_x + off)), self.y())

    shake = Property(float, get_shake, set_shake)

    def text(self):
        if self._remaining > 0:
            return "冷却 %ds" % int(math.ceil(self._remaining))
        return self._label

    def in_cooldown(self):
        return self._remaining > 0

    def next_cooldown(self):
        """连续被拒后的下次冷却秒数（递增，封顶）。"""
        return min(BASE_SECONDS * (ESCALATE ** self._rejects), CAP_SECONDS)

    def start_cooldown(self, seconds=None):
        if seconds is None:
            seconds = self.next_cooldown()
        self._total = float(seconds)
        self._remaining = float(seconds)
        self.update()
        self._timer.start()

    def _tick(self):
        self._remaining = max(0.0, self._remaining - 0.12)
        if self._remaining <= 0:
            self._timer.stop()
            self._total = 0.0
            self._rejects = 0
            self.update()
            spring(self, "gloss", 1.0, 300).start(
                QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
        else:
            self.update()

    def mousePressEvent(self, e):
        if self.in_cooldown():
            self._rejects += 1
            self._home_x = self.x()
            spring(self, "shake", 1.0, 260).start(
                QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
            self.setToolTip("冷却中，剩 %d 秒" % int(math.ceil(self._remaining)))
            e.accept()
            return
        super().mousePressEvent(e)

    def paintEvent(self, ev):
        super().paintEvent(ev)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._remaining > 0:
            w, h = self.width(), self.height()
            p.fillRect(self.rect(), VEIL)
            cx, cy = w / 2.0, h / 2.0
            r = h / 2.0 - 6.0
            rect = QRectF(cx - r, cy - r, r * 2.0, r * 2.0)
            p.setPen(QPen(TRACK, 3.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(rect, 0, 360 * 16)
            frac = self._remaining / self._total if self._total else 0.0
            p.setPen(QPen(RING, 3.0))
            p.drawArc(rect, 90 * 16, -int(360 * 16 * frac))
            p.setPen(INK)
            f = QFont()
            f.setPixelSize(max(10, int(h * 0.36)))
            p.setFont(f)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter,
                       "%d" % int(math.ceil(self._remaining)))
        elif self._gloss > 0.0:
            x = self._gloss * (self.width() + 26) - 26
            grad = QLinearGradient(x, 0, x + 26, 0)
            grad.setColorAt(0.0, QColor(255, 255, 255, 0))
            grad.setColorAt(0.5, QColor(255, 255, 255, 70))
            grad.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillRect(self.rect(), grad)
