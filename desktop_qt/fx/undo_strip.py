# -*- coding: utf-8 -*-
"""UndoStrip：删除待办的「拖回撤销」提示条（0.0.31，set-06 #32 行为自研）。
平底 #1b1e24 系＋1px 淡描边＋圆角 12，右侧拖把手：按住往右拖，进度按手速回放；
≥50% 松手=恢复，<50% 松手=确认删除；5 秒不操作自动确认（淡出，QUIET 下瞬隐）。
无发光、无亮圈。"""
from PySide6.QtCore import (QAbstractAnimation, QVariantAnimation, Qt, QTimer,
                            Signal)
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel

STRIP_W = 620
STRIP_H = 44
HANDLE_W = 96


class UndoStrip(QFrame):

    restore_requested = Signal(int)    # todo_id（≥50% 松手）
    confirm_requested = Signal(int)    # todo_id（<50% 松手 / 5 秒超时）
    hidden = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._todo_id = None
        self._frac = 0.0
        self._dragging = False
        self.setFixedSize(STRIP_W, STRIP_H)
        self.setStyleSheet(
            "QFrame { background:#1b1e24; border:1px solid rgba(255,255,255,0.10);"
            " border-radius:12px; }")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 6, 10, 6)
        self._label = QLabel("已删除")
        self._label.setStyleSheet(
            "color:#c9ced8; font-size:13px; background:transparent; border:none;")
        lay.addWidget(self._label, 1)
        self._hint = QLabel("拖到右侧恢复 ⟩⟩｜5 秒后确认删除")
        self._hint.setStyleSheet(
            "color:#98a2b3; font-size:11px; background:transparent; border:none;")
        lay.addWidget(self._hint)
        self._eff = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._eff)
        self._eff.setOpacity(0.0)
        self.hide()

    # ---- 对外 ----
    def popup(self, todo_id, title, note=None):
        """弹出提示条；0.0.37 起文案可换（回收站口径），不传保持原文案。"""
        self._todo_id = int(todo_id)
        if note:
            self._label.setText("%s  ·  往右拖回撤销" % note)
        else:
            self._label.setText("已删除 #%d %s  ·  往右拖回撤销"
                                % (self._todo_id, title))
        self._frac = 0.0
        self.show()
        self.raise_()
        self._eff.setOpacity(1.0)
        QTimer.singleShot(5000, self._auto_confirm)

    def hide_strip(self, instant=False):
        """淡出隐藏（QUIET=瞬隐）。"""
        self._todo_id = None
        if instant:
            self._eff.setOpacity(0.0)
            self.hide()
            self.hidden.emit()
            return
        f = QVariantAnimation(self)
        f.setDuration(240)
        f.setStartValue(self._eff.opacity())
        f.setEndValue(0.0)
        f.valueChanged.connect(self._eff.setOpacity)
        f.finished.connect(lambda: (self.hide(), self.hidden.emit()))
        f.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)

    def frac(self):
        return self._frac

    def handle_zone_rect(self):
        """右侧拖把手热区（本控件坐标）。"""
        from PySide6.QtCore import QRect
        return QRect(self.width() - HANDLE_W, 0, HANDLE_W, self.height())

    # ---- 内部 ----
    def mousePressEvent(self, e):
        if self.handle_zone_rect().contains(e.position().toPoint()):
            self._dragging = True
            self._hint.setText("松手：≥50% 恢复，否则确认删除")
            e.accept()
            return
        e.accept()

    def mouseMoveEvent(self, e):
        if not self._dragging:
            return
        x = max(0.0, min(1.0, (e.position().x() - 14)
                         / max(1.0, self.width() - 24 - HANDLE_W * 0.4)))
        self._frac = float(x)
        self.update()
        e.accept()

    def mouseReleaseEvent(self, e):
        if not self._dragging:
            return
        self._dragging = False
        if self._frac >= 0.5:
            self.restore_requested.emit(self._todo_id)
        else:
            self.confirm_requested.emit(self._todo_id)
        self._frac = 0.0
        e.accept()

    def _auto_confirm(self):
        if not self.isVisible() or self._todo_id is None or self._dragging:
            return
        tid = self._todo_id
        self.confirm_requested.emit(tid)
        self.hide_strip(instant=_quiet())

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.setBrush(QColor("#1b1e24"))
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 12, 12)
        # 进度填充（拖动回放，平底纯色不发光）
        if self._frac > 0.01:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(47, 111, 237, 60))
            p.drawRoundedRect(QRectF(0, 0, self.width() * self._frac,
                                     self.height()), 12, 12)
        # 把手竖排握纹
        hx = self.width() - HANDLE_W // 2
        p.setPen(QPen(QColor("#6b7280"), 1.4))
        for k in range(3):
            p.drawLine(hx - 5 + k * 5, self.height() // 2 - 6,
                       hx - 5 + k * 5, self.height() // 2 + 6)


def _quiet():
    import os
    return os.environ.get("XJ3_FX_QUIET") == "1"
