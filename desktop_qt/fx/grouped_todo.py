# -*- coding: utf-8 -*-
"""按优先级分组的待办视图（0.0.32）：P0→P1→P2→P3→其他 五组，组头可折叠，
默认全部收起，状态存 ui_cache（todo_groups_v2）。
行保留全部既有能力：三态勾选 / 划选 / 删除（回溯撤销）/ 列表↔卡片 / 省略号+tooltip。
平底观感：组头 32px 无描边无发光，箭头在组头左缘。"""
from PySide6.QtCore import (QAbstractAnimation, QRect, QRectF,
                            QVariantAnimation, Qt, Signal)
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QVBoxLayout, QWidget)

from fx.formation_switch import FormationToggle
from fx.fill_tristate import FillCheck
from fx.strike_label import StrikeLabel
from fx.motion import spring_curve

ORDER = ["P0", "P1", "P2", "P3", "其他"]
H_LIST = 28
H_CARD = 56


class GroupHeader(QWidget):
    """组头（32px）：左缘箭头＋优先级徽标＋「N 条」，点击整组收/展。"""

    toggled = Signal(str)

    def __init__(self, prio, count, expanded, parent=None):
        super().__init__(parent)
        self._prio = prio
        self._count = int(count)
        self._expanded = bool(expanded)
        self._angle = 90.0 if self._expanded else 0.0   # 0=▶收起 90=▼展开
        self._anim = None
        self.setFixedHeight(32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击展开/收起 %s 组" % prio)

    def set_expanded(self, exp):
        exp = bool(exp)
        if exp != self._expanded:
            self._expanded = exp
            self._anim = QVariantAnimation(self)   # 父保活（fx01 教训）
            self._anim.setDuration(180)   # 0.0.40：箭头 180° 规格改 90° 过渡
            self._anim.setStartValue(self._angle)
            self._anim.setEndValue(90.0 if self._expanded else 0.0)
            self._anim.valueChanged.connect(self._set_angle)
            self._anim.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)
        self.update()

    def _set_angle(self, v):
        self._angle = float(v)
        self.update()

    def is_expanded(self):
        return self._expanded

    def label_text(self):
        return "%s · %d 条" % (self._prio, self._count)

    def mousePressEvent(self, e):
        self.toggled.emit(self._prio)
        e.accept()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor("#e5e7eb"))
        f = QFont("Microsoft YaHei UI", 10, QFont.Weight.Bold)
        p.setFont(f)
        # 0.0.40 老板令：箭头移到组头最右缘（右留 12px 内边距）；
        # 收起朝右 ▶（0°）、展开朝下 ▼（90°），180ms 旋转过渡
        p.save()
        p.translate(self.width() - 22, self.height() / 2.0)
        p.rotate(self._angle)
        p.setPen(QPen(QColor("#8b93a1"), 1.8))
        p.drawLine(-2, -4, 3, 0)
        p.drawLine(3, 0, -2, 4)
        p.restore()
        # 优先级徽标 + 条数（左对齐）
        p.drawText(QRect(10, 0, 120, self.height()),
                   Qt.AlignmentFlag.AlignVCenter, self._prio)
        p.setPen(QColor("#8b93a1"))
        f2 = QFont("Microsoft YaHei UI", 9)
        p.setFont(f2)
        p.drawText(QRect(66, 0, 160, self.height()),
                   Qt.AlignmentFlag.AlignVCenter, "· %d 条" % self._count)


class TodoGroupRow(QWidget):
    """组内一行：勾选框(三态)＋标题(删除线)＋右缘删除区；卡片态多一行元信息。"""

    delete_requested = Signal(int)
    state_changed = Signal()

    def __init__(self, tid, pri, content, card=False, parent=None):
        super().__init__(parent)
        self._tid = int(tid)
        self._prio = pri if pri in ("P0", "P1", "P2", "P3") else "其他"
        self._card = card
        self._fade = None
        self._last_fade = None
        self._eff = None
        self._view_idx = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(2, 2, 2, 2)
        outer.setSpacing(2)
        line = QWidget()
        lh = QHBoxLayout(line)
        lh.setContentsMargins(0, 0, 0, 0)
        lh.setSpacing(6)
        self._box = FillCheck(16)
        self._box.set_counts(0, 1, animate=False)
        self._box.state_changed.connect(self._on_box)
        self._lb = StrikeLabel(content[:80] or "（空）")
        self._lb.setToolTip(content[:80] or "")
        self._lb.setStyleSheet(
            "color:#c9ced8; font-size:13px; background:transparent;")
        lh.addWidget(self._box)
        lh.addWidget(self._lb, 1)
        outer.addWidget(line)
        self._meta = QLabel("#%d · %s · 待办" % (self._tid, pri or "-"))
        self._meta.setStyleSheet(
            "color:#98a2b3; font-size:11px; background:transparent;")
        self._meta.hide()
        outer.addWidget(self._meta)
        self.setFixedHeight(H_LIST)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.attach_effect()

    def todo_id(self):
        return self._tid

    def is_checked(self):
        return self._box.counts()[0] >= 1

    def set_checked(self, on, animate=True):
        self._box.set_counts(1 if on else 0, 1, animate=animate)
        self._lb.strike_to(on)
        self._apply_fade(on, animate)
        self.state_changed.emit()

    def _apply_fade(self, on, animate=True):
        tgt = 0.55 if on else 1.0
        if getattr(self, "_last_fade", None) == tgt:
            return
        self._last_fade = tgt
        from PySide6.QtCore import QAbstractAnimation
        a = QVariantAnimation(self)   # 父对象保活
        a.setDuration(220 if animate else 0)
        a.setStartValue(self._eff.opacity() if self._eff else 1.0)
        a.setEndValue(tgt)
        a.valueChanged.connect(lambda v: self._eff and self._eff.setOpacity(float(v)))
        a.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)

    def _on_box(self):
        on = self.is_checked()
        self._lb.strike_to(on)
        self._apply_fade(on)
        self.state_changed.emit()

    def attach_effect(self):
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        self._eff = QGraphicsOpacityEffect(self)
        self._eff.setOpacity(1.0)
        self.setGraphicsEffect(self._eff)

    def set_card(self, card):
        self._card = card
        self._meta.setVisible(card)
        self.setFixedHeight(H_CARD if card else H_LIST)

    def mousePressEvent(self, e):
        if e.position().x() >= self.width() - 26:
            self.delete_requested.emit(self._tid)
            e.accept()
            return
        e.accept()   # 其余区域给划选事件过滤器


class GroupedTodoView(QWidget):
    """五组折叠视图；对宿主暴露 rows()/remove_row()/insert_row()/toggle 等。"""

    group_toggled = Signal(str, bool)   # (prio, expanded)

    def __init__(self, rows, initial_expanded=None, on_delete=None, parent=None):
        super().__init__(parent)
        self._on_delete_cb = on_delete
        self._expanded = dict(initial_expanded or {})
        self._rows_all = []          # 全部 TodoGroupRow（平铺，建组顺序）
        self._groups = []            # [(prio, header, content, rows)]
        buckets = {k: [] for k in ORDER}
        for tid, pri, content in rows:
            prio = pri if pri in buckets else "其他"
            buckets[prio].append((tid, pri, content))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.setSpacing(10)
        for prio in ORDER:
            bucket = buckets.get(prio) or []
            if not bucket:
                continue
            expanded = bool(self._expanded.get(prio, False))
            header = GroupHeader(prio, len(bucket), expanded)
            header.toggled.connect(self._toggle_group)
            content = QWidget()
            cv = QVBoxLayout(content)
            cv.setContentsMargins(0, 2, 0, 2)
            cv.setSpacing(4)
            group_rows = []
            for tid, pri, content_text in bucket:
                row = TodoGroupRow(tid, pri, content_text, card=False, parent=content)
                if self._on_delete_cb is not None:
                    row.delete_requested.connect(
                        lambda tid_=tid: self._fire_delete(tid_))
                cv.addWidget(row)
                group_rows.append(row)
                self._rows_all.append(row)
            content.setVisible(expanded)
            outer.addWidget(header)
            outer.addWidget(content)
            self._groups.append({"prio": prio, "header": header,
                                 "content": content, "rows": group_rows,
                                 "expanded": expanded})
        self._toggle_btn = FormationToggle(self._set_card_all, self)
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.addStretch(1)
        bar.addWidget(self._toggle_btn)
        top = QWidget()
        top.setLayout(bar)
        outer.insertWidget(0, top)

    # ---- 宿主接线 ----
    def _fire_delete(self, tid):
        if self._on_delete_cb is not None:
            self._on_delete_cb(tid)

    def set_persist_fn(self, fn):
        self._persist_fn = fn

    def _persist(self):
        if getattr(self, "_persist_fn", None):
            data = {g["prio"]: 1 if g["expanded"] else 0 for g in self._groups}
            self._persist_fn(data)

    def _toggle_group(self, prio):
        for g in self._groups:
            if g["prio"] == prio:
                new = not g["expanded"]
                g["expanded"] = new
                g["header"].set_expanded(new)
                g["content"].setVisible(new)
                self._persist()
                self.group_toggled.emit(prio, new)
                return

    def set_card_all(self, card):
        for g in self._groups:
            for r in g["rows"]:
                r.set_card(card)

    def toggle_button(self):
        return self._toggle_btn

    def headers(self):
        return [(g["prio"], len(g["rows"]), g["header"], g["expanded"])
                for g in self._groups]

    def rows(self):
        return list(self._rows_all)

    def controller_rows(self):
        """划选控制器需要的 (box, lb, rw, eff) 元组列表。"""
        return [(r._box, r._lb, r, r._eff) for r in self._rows_all]

    def group_visible_rows(self, prio):
        for g in self._groups:
            if g["prio"] == prio and g["expanded"]:
                return [r for r in g["rows"] if r.isVisibleTo(self)]
        return []

    def remove_row(self, row):
        row.hide()
        if row in self._rows_all:
            self._rows_all.remove(row)
        for g in self._groups:
            if row in g["rows"]:
                g["rows"].remove(row)
        lay = row.parentWidget().layout()
        if lay is not None:
            lay.removeWidget(row)

    def insert_row(self, row, idx=None):
        """撤销恢复：按行自带 prio 回插到原组内容尾部（idx 可选精确位置）。"""
        row.setVisible(True)
        prio = getattr(row, "_prio", "其他")
        for g in self._groups:
            if g["prio"] == prio:
                if row not in g["rows"]:
                    if idx is None or idx > len(g["rows"]):
                        g["rows"].append(row)
                    else:
                        g["rows"].insert(min(idx, len(g["rows"])), row)
                lay = g["content"].layout()
                if row not in g["content"].findChildren(QWidget):
                    if idx is None or idx > lay.count():
                        lay.addWidget(row)
                    else:
                        lay.insertWidget(min(idx, lay.count()), row)
                row.show()
                break
        if row not in self._rows_all:
            self._rows_all.append(row)

    def is_group_expanded(self, prio):
        for g in self._groups:
            if g["prio"] == prio:
                return g["expanded"]
        return False

    def set_group_expanded(self, prio, expanded):
        for g in self._groups:
            if g["prio"] == prio:
                g["expanded"] = expanded
                g["header"].set_expanded(expanded)
                g["content"].setVisible(expanded)
                return True
        return False
