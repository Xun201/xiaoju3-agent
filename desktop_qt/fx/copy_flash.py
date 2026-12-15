# -*- coding: utf-8 -*-
"""CopyFlashButton：复制完成回执按钮。

点击后图标竖滚成对勾（成功）或红叉（失败），1.2 秒自动滚回。
text() 恒可读：空闲「复制」、成功暂留「已复制」、失败「复制失败」——供断言贴原文。
"""
from PySide6.QtCore import (QAbstractAnimation, Property, Qt, QTimer)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QAbstractButton

from fx.motion import ROLL_MS, spring

FG = QColor("#9aa7bd")
GREEN = QColor("#34d399")
RED = QColor("#ef5f5b")
MASK = QColor(22, 24, 29)


class CopyFlashButton(QAbstractButton):

    def __init__(self, copy_text="", parent=None):
        super().__init__(parent)
        self._copy_text = str(copy_text or "")
        self._phase = 0.0        # 0 空闲图标 → 1 结果图标
        self._ok = True
        self._rolling = False
        self._state_text = "复制"
        self.setFixedSize(22, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("复制这段内容")
        self.clicked.connect(self._do_copy)

    def text(self):
        return self._state_text

    def set_copy_text(self, t):
        self._copy_text = str(t or "")

    def get_phase(self):
        return self._phase

    def set_phase(self, v):
        self._phase = float(v)
        self.update()

    phase = Property(float, get_phase, set_phase)

    def _do_copy(self):
        if self._rolling:
            return
        ok = bool(self._copy_text)
        if ok:
            QApplication.clipboard().setText(self._copy_text)
        self.flash(ok)

    def flash(self, ok=True):
        """滚动成对勾/红叉并 1.2s 后滚回（外部可直接触发：日志复制/路径复制）。"""
        if self._rolling:
            return
        self._rolling = True
        self._ok = bool(ok)
        self._state_text = "已复制" if self._ok else "复制失败"
        up = spring(self, "phase", 1.0, ROLL_MS)
        up.finished.connect(lambda: QTimer.singleShot(1200, self._roll_back))
        up.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)
        self.update()

    def _roll_back(self):
        self._state_text = "复制"
        down = spring(self, "phase", 0.0, ROLL_MS)
        down.finished.connect(self._done)
        down.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)

    def _done(self):
        self._rolling = False
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = self.height()
        p.save()
        p.setClipRect(self.rect())
        off = self._phase * h
        self._paint_copy(p, -off)        # 空闲图标上移滚出
        self._paint_result(p, h - off)   # 结果图标自下滚入
        p.restore()

    def _paint_copy(self, p, dy):
        p.save()
        p.translate(0.0, dy)
        p.setPen(QPen(FG, 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(4.0, 2.5, 10.0, 12.0, 2.5, 2.5)      # 后页
        p.fillRect(6.5, 6.5, 10.5, 12.0, MASK)
        p.drawRoundedRect(6.5, 6.5, 10.5, 12.0, 2.5, 2.5)      # 前页
        p.restore()

    def _paint_result(self, p, dy):
        p.save()
        p.translate(0.0, dy)
        p.setPen(QPen(GREEN if self._ok else RED, 2.0))
        if self._ok:
            p.drawLine(6, 12, 10, 16)
            p.drawLine(10, 16, 16, 7)
        else:
            p.drawLine(7, 7, 15, 15)
            p.drawLine(15, 7, 7, 15)
        p.restore()
