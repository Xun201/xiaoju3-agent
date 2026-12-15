# -*- coding: utf-8 -*-
"""FormationList：待办列表「卡片/列表」队形切换（0.0.30，set-06 #28 行为自研）。
切换时每行沿二次贝塞尔弧线移动到新槽位（控制点偏 ±40px），逐行错落延迟
（n×20ms，上限 120ms）；中途反向=从当前几何原路回原队形；QUIET=瞬切。
只动画视口内行，视口外直接跳终态（117 行不卡）。平底观感：无描边无发光。"""
import os
import time

from PySide6.QtCore import (QAbstractAnimation, QEasingCurve, QPoint, QRect,
                            QRectF, QVariantAnimation, Signal, Qt)
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

GAP = 6
H_LIST = 28
H_CARD = 56


def _quiet():
    return os.environ.get("XJ3_FX_QUIET") == "1"


class FormationRow(QWidget):
    """一行：标题一行（列表态）；卡片态多一行元信息（#id · 优先级）。
    右缘 26px 是删除区（0.0.31 回溯撤销入口）。"""

    delete_requested = Signal(int)   # todo_id

    def __init__(self, title, meta, todo_id=None, parent=None):
        super().__init__(parent)
        self._title = str(title)
        self._meta = str(meta)
        self._todo_id = int(todo_id) if todo_id is not None else None
        self._formation_idx = None
        self._card = False
        self.setMinimumHeight(H_LIST)
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, e):
        if (self._todo_id is not None
                and e.position().x() >= self.width() - 26):
            self.delete_requested.emit(self._todo_id)
            e.accept()
            return
        e.accept()   # 行本身不响应点击（划选走事件过滤器）

    def set_card(self, card):
        self._card = card
        self.setMinimumHeight(H_CARD if card else H_LIST)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        if self._card and h >= H_CARD - 2:
            # 卡片态：极淡底面（平底口径内的同色系浅面，无描边无光晕）
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 8))
            p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 8, 8)
        f = QFont("Microsoft YaHei UI", 10)
        p.setFont(f)
        p.setPen(QColor("#e5e7eb"))
        fm = p.fontMetrics()
        title = self._title
        while title and fm.horizontalAdvance(title) > w - 24:
            title = title[:-1]
        p.drawText(QRect(12, (18 if self._card and h >= H_CARD - 2 else h // 2) - 8,
                         w - 24, 18), Qt.AlignmentFlag.AlignVCenter, title)
        if self._card and h >= H_CARD - 2:
            p.setPen(QColor("#6b7280"))
            p.drawText(QRect(12, h - 24, w - 24, 16),
                       Qt.AlignmentFlag.AlignVCenter, self._meta)


class FormationToggle(QPushButton):
    """「卡片/列表」切换把手：两枚小图标（自绘），点按切换。"""

    def __init__(self, on_toggle, parent=None):
        super().__init__(parent)
        self._card = False
        self._on_toggle = on_toggle
        self.setFixedSize(64, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("切换 卡片/列表 视图")
        self.clicked.connect(lambda: self._on_toggle(not self._card))
        self.update()

    def set_card(self, card):
        self._card = card
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#2a2f39"))
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.drawRoundedRect(self.rect().adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        # 左：列表图标（三横线）；右：卡片图标（圆角方块）
        for i, x0 in enumerate((12, 40)):
            active = (i == 1) == self._card
            col = QColor("#e5e7eb") if active else QColor("#8b93a1")
            p.setPen(QPen(col, 1.6))
            if i == 0:
                for k in range(3):
                    p.drawLine(x0, 9 + k * 5, x0 + 12, 9 + k * 5)
            else:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(x0, 8, 12, 12, 3, 3)


class FormationList(QWidget):
    """行容器＋队形动画器。rows 自动生成；switch(to_card) 完成后
    last_elapsed_ms / animated_count 可取证。"""

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self._items = list(items)
        self._rows = []
        self._mode_card = False
        self._viewport_data = (0, 600)   # (滚动值, 视口高) 宿主注入
        self._viewport_fn = None
        self._anims = []
        self._t0 = 0.0
        self.last_elapsed_ms = 0.0
        self.animated_count = 0
        self._start_times = {}
        self._toggle = FormationToggle(self._do_toggle, self)
        self._start_times = {}
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(12, 4, 12, 4)
        self._lay.setSpacing(GAP)
        for title, meta, todo_id in self._items:
            row = FormationRow(title, meta, todo_id, self)
            self._lay.addWidget(row)
            self._rows.append(row)
        self._apply_geometry(animate=False)

    def toggle_button(self):
        return self._toggle

    def _do_toggle(self, to_card):
        self.switch(to_card, quiet=_quiet())

    def rows(self):
        return list(self._rows)

    def is_card(self):
        return self._mode_card

    def set_viewport_provider(self, fn):
        self._viewport_fn = fn

    def _viewport(self):
        if self._viewport_fn is not None:
            try:
                return self._viewport_fn()
            except Exception:
                pass
        return self._viewport_data

    def _slot_heights(self):
        return [H_CARD if self._mode_card else H_LIST for _ in self._rows]

    def _slot_y(self, i, heights):
        y = 4
        for k in range(i):
            y += heights[k] + GAP
        return y

    def _apply_geometry(self, animate, to_card=None):
        hs = self._slot_heights()
        self._t0 = time.perf_counter()   # 错落/耗时都以这一次切换的 t0 为准
        self._start_times = {}
        self._anims = []
        vy0, vh = self._viewport()
        self.animated_count = 0
        for i, row in enumerate(self._rows):
            th = hs[i]
            ty = self._slot_y(i, hs)
            cur = row.geometry()
            visible = (cur.y() + cur.height() > vy0 - 40
                       and cur.y() < vy0 + vh + 40)
            row.set_card(self._mode_card)
            if not animate or _quiet() or not visible:
                row.setGeometry(QRect(0, ty, self.width() - 0, th))
                continue
            self.animated_count += 1
            y0, h0 = cur.y(), cur.height()
            ctrl_y = (y0 + ty) / 2.0 + (40 if i % 2 else -40)
            delay = min(i * 20, 100)
            anim = QVariantAnimation(self)   # 父对象保活（fx01 教训）
            anim.setDuration(260)
            anim.setEasingCurve(QEasingCurve.Type.Linear)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)

            def _step(v, row=row, y0=y0, h0=h0, ty=ty, th=th, cy=ctrl_y):
                te = 1 - (1 - v) ** 2   # ease-out（弧线：前段快，弯道滑入）
                y = (1 - te) ** 2 * y0 + 2 * (1 - te) * te * cy + te * te * ty
                hh = h0 + (th - h0) * te
                row.setGeometry(QRect(0, int(round(y)), self.width(),
                                      int(round(hh))))

            anim.valueChanged.connect(_step)
            self._anims.append((anim, delay))
        # 错落启动（第 n 行延迟 n×20ms，上限 100ms）
        for i, (anim, delay) in enumerate(self._anims):
            def _go(a=anim, idx=i):
                self._start_times[idx] = (time.perf_counter() - self._t0) * 1000.0
                a.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)
            if delay > 0:
                from PySide6.QtCore import QTimer
                QTimer.singleShot(delay, _go)
            else:
                _go()
        elapsed = (time.perf_counter() - self._t0) * 1000.0

    def _all_settled(self):
        return all(a.state() == QAbstractAnimation.State.Running
                   for a, _d in self._anims) is False or not self._anims

    def switch(self, to_card, quiet=False):
        """to_card=True→卡片态；返回（是否动画，目标）。中途反向=原路回。"""
        self._mode_card = bool(to_card)
        animate = not quiet
        self._apply_geometry(animate=animate)
        # 耗时在最后一个动画 finished 时回填（取证读 last_elapsed_ms）
        if self._anims:
            anims = list(self._anims)

            def _on_done():
                anims.sort(key=lambda p: p[0].currentTime())
                self.last_elapsed_ms = (time.perf_counter() - self._t0) * 1000.0
            last_anim = anims[-1][0]
            last_anim.finished.connect(_on_done)
        else:
            self.last_elapsed_ms = 0.0
        return animate, self._mode_card

    def is_running(self):
        return any(a.state() == QAbstractAnimation.State.Running
                   for a, _d in self._anims)

    def remove_row(self, row):
        self._lay.removeWidget(row)
        row.hide()
        if row in self._rows:
            self._rows.remove(row)
        self._apply_geometry(animate=False)

    def insert_row(self, row, idx):
        row.setVisible(True)
        self._lay.insertWidget(idx, row)
        if row not in self._rows:
            self._rows.insert(idx, row)
        self._apply_geometry(animate=False)

    def start_times_ms(self):
        """各行动画实际起始时刻（相对本次切换 t0，毫秒）——错落取证。"""
        return dict(self._start_times)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#1b1e24"))
        p.setPen(QColor("#8b93a1"))
        p.setFont(QFont("Microsoft YaHei UI", 9))
        p.drawText(QRect(12, 4, self.width() - 24, 16),
                   Qt.AlignmentFlag.AlignVCenter,
                   "待办列表（全部未完成，只读视图）")


class FormationToggle(QPushButton):
    """「卡片/列表」切换把手：两枚自绘小图标（左列表/右卡片），点按切换。"""

    def __init__(self, on_toggle, parent=None):
        super().__init__(parent)
        self._card = False
        self._on_toggle = on_toggle
        self.setFixedSize(64, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("切换 卡片/列表 视图")
        self.clicked.connect(lambda: self._on_toggle(not self._card))
        self.update()

    def set_card(self, card):
        self._card = card
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#2a2f39"))
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.drawRoundedRect(self.rect().adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        for i, x0 in enumerate((12, 40)):
            active = (i == 1) == self._card
            col = QColor("#e5e7eb") if active else QColor("#8b93a1")
            p.setPen(QPen(col, 1.6))
            if i == 0:
                for k in range(3):
                    p.drawLine(x0, 9 + k * 5, x0 + 12, 9 + k * 5)
            else:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(x0, 8, 12, 12, 3, 3)
