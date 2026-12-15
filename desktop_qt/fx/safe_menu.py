# -*- coding: utf-8 -*-
"""SafeTriangleWatcher：父菜单→子菜单斜向移动的「三角保护区」（0.0.28）。
指针轨迹落在「父项锚点 × 子菜单左缘两端」三角内时子菜单不关；
出三角且悬到父菜单其它项 → 200ms 后才真关。经典防手抖做法，自研实现。"""
import time

from PySide6.QtCore import QObject, QPoint, QTimer
from PySide6.QtWidgets import QApplication


def _pt_in_tri(p, a, b, c):
    """含点（允许压边）：三点叉积同号即在内。"""
    def cross(o, u, v):
        return ((u.x() - o.x()) * (v.y() - o.y())
                - (u.y() - o.y()) * (v.x() - o.x()))
    d1 = cross(a, b, p)
    d2 = cross(b, c, p)
    d3 = cross(c, a, p)
    has_neg = d1 < 0 or d2 < 0 or d3 < 0
    has_pos = d1 > 0 or d2 > 0 or d3 > 0
    return not (has_neg and has_pos)


class SafeTriangleWatcher(QObject):

    def __init__(self, parent_menu, submenu, parent_action, parent=None):
        super().__init__(parent)
        self._pm = parent_menu
        self._sm = submenu
        self._pa = parent_action
        self._close_pending = False
        self._pending_at = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)
        submenu.aboutToShow.connect(self._start)
        submenu.aboutToHide.connect(self._stop)

    def _cursor(self):
        from PySide6.QtGui import QCursor
        return QCursor.pos()

    def _start(self):
        self._close_pending = False
        self._timer.start()

    def _stop(self):
        self._timer.stop()
        self._close_pending = False

    def _cancel(self):
        self._close_pending = False

    def _mark(self):
        if not self._close_pending:
            self._close_pending = True
            self._pending_at = time.time()
            QTimer.singleShot(200, self._do_close)

    def _parent_action_anchor(self):
        """父动作矩形右缘中点（屏幕坐标）；找不到返回 None。"""
        r = self._pm.actionGeometry(self._pa)
        if r.isNull():
            return None
        tl = self._pm.mapToGlobal(r.topLeft())
        return QPoint(tl.x() + r.width(), tl.y() + r.height() // 2)

    def _inside_protected(self):
        cur = self._cursor()
        if self._sm.geometry().contains(cur):
            return True, "子菜单内"
        if self._pm.geometry().contains(cur):
            act = self._pm.activeAction()
            if act is not None and act is not self._pa:
                return False, "父菜单其它项"
            return True, "父动作区"
        a = self._parent_action_anchor()
        if a is None:
            return False, "无锚点"
        sr = self._sm.geometry()
        b = QPoint(sr.left() + 1, sr.top() + 1)
        c = QPoint(sr.left() + 1, sr.bottom() - 1)
        if _pt_in_tri(cur, a, b, c):
            return True, "三角区内"
        return False, "三角区外"

    def _tick(self):
        inside, why = self._inside_protected()
        if inside:
            self._cancel()
        elif not self._close_pending:
            self._mark()
        return why

    def _do_close(self):
        if not self._close_pending:
            return
        inside, why = self._inside_protected()
        if not inside:
            self._sm.close()
