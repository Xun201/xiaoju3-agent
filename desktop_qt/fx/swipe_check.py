# -*- coding: utf-8 -*-
"""SwipeCheckController：待办行「划选」——按住一行上下拖，划过的行统一取反
（相对按下时初态），回描自动还原；松开落定；拖动中 1px 淡描边跟随当前行。"""
from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import QApplication


class SwipeCheckController(QObject):

    finished = Signal()   # 一次划选结束（宿主刷新父框计数）

    def __init__(self, rows, container, parent=None):
        """rows: [(box, lb, rw, eff)] 顺序=列表顺序；container=描边浮层的父。"""
        super().__init__(parent)
        self._rows = list(rows)
        self._container = container
        self._active = False
        self._initial = []
        self._cur = -1
        self._touched = set()
        self._outline = None
        for _b, _l, rw, _e in self._rows:
            rw.installEventFilter(self)

    def _make_outline(self):
        if self._outline is None:
            from PySide6.QtWidgets import QWidget
            self._outline = QWidget(self._container)
            self._outline.setObjectName("swipeOutline")
            self._outline.setStyleSheet(
                "QWidget#swipeOutline { background:transparent;"
                " border:1px solid rgba(255,255,255,0.18); border-radius:6px; }")
            self._outline.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            self._outline.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,
                                       True)
            self._outline.hide()

    def _row_at(self, y):
        """按全局纵坐标找行索引（各行 row 的全局 y 区间）。"""
        for i, (_b, _l, rw, _e) in enumerate(self._rows):
            gp = rw.mapToGlobal(rw.rect().topLeft())
            gy = gp.y()
            if gy <= y <= gy + rw.height():
                return i
        return None

    def _move_outline(self, i):
        _b, _l, rw, _e = self._rows[i]
        gp = rw.mapToGlobal(rw.rect().topLeft())
        lp = self._container.mapFromGlobal(gp)
        self._outline.setGeometry(lp.x() - 2, lp.y() - 1, rw.width() + 4,
                                  rw.height() + 2)
        self._outline.raise_()
        self._outline.show()

    def eventFilter(self, obj, ev):
        idx = None
        for i, (_b, _l, rw, _e) in enumerate(self._rows):
            if rw is obj:
                idx = i
                break
        if idx is None:
            return super().eventFilter(obj, ev)
        et = ev.type()
        if et == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
            if ev.position().x() >= obj.width() - 26:
                return False   # 右缘删除区：放行给行自身的删除处理（0.0.31）
            self._active = True
            self._initial = [b.counts()[0] >= 1 for b, _l, _rw, _e in self._rows]
            self._touched = set()
            self._cur = idx
            self._apply(idx)
            self._make_outline()
            self._move_outline(idx)
            return True   # 划选模式吞掉按下（单击勾选走勾选框自己）
        if self._active and et == QEvent.Type.MouseMove:
            gp = ev.globalPosition().toPoint()
            i = self._row_at(gp.y())
            if i is not None and i != self._cur:
                self._cur = i
                if i not in self._touched:
                    self._touched.add(i)
                    self._apply(i)
                self._move_outline(i)
            return True
        if self._active and et == QEvent.Type.MouseButtonRelease:
            self._active = False
            if self._outline is not None:
                self._outline.hide()
            self.finished.emit()
            return True
        return super().eventFilter(obj, ev)

    def _apply(self, i):
        """划过的行取反「按下时初态」——回描自然还原。"""
        b, lb, _rw, eff = self._rows[i]
        init_on = self._initial[i]
        b.set_counts(0 if init_on else 1, 1)
        lb.strike_to(not init_on)
        from fx.motion import spring_curve
        from PySide6.QtCore import (QAbstractAnimation, QVariantAnimation)
        a = QVariantAnimation(self)   # 父对象保活
        a.setDuration(220)
        a.setEasingCurve(spring_curve())
        a.setStartValue(eff.opacity())
        a.setEndValue(0.55 if not init_on else 1.0)
        a.valueChanged.connect(eff.setOpacity)
        a.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)
