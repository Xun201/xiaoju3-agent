# -*- coding: utf-8 -*-
"""FxAccordionSection：组内容高度折叠/展开（弹簧 240ms）＋状态记忆（QSettings）。
折叠 = 标记为 _fx_body 的子控件隐藏、卡高收到表头；frac 1=展开 0=折叠，
箭头角度 = frac*180（展开朝上、折叠朝下），由宿主 paintEvent 自取。"""
from PySide6.QtCore import (QAbstractAnimation, QObject, Property, QSettings,
                            QVariantAnimation)
from fx.motion import SPRING_MS, spring_curve

ORG = "小橘3号"
APP = "小橘3号_Qt"


class FxAccordionSection(QObject):

    def __init__(self, widget, header_h, key, parent=None):
        super().__init__(parent)
        self._w = widget
        self._header_h = float(header_h)
        self.header_h = float(header_h)   # 宿主 mousePressEvent 判表头用
        self._key = key
        self._frac = 1.0        # 1=展开 0=折叠
        self._full_h = None     # 展开全高实测（折叠前记录，展开动画目标）
        self._anim = None

    def get_frac(self):
        return self._frac

    def set_frac(self, v):
        self._frac = max(0.0, min(1.0, float(v)))
        self._apply()

    frac = Property(float, get_frac, set_frac)

    def is_collapsed(self):
        return self._frac <= 0.02

    def _measure_full(self):
        """展开全高：优先用当前实测高度；首启未布局时用 sizeHint（body 尚可见）。"""
        hint = self._w.sizeHint().height()
        cur = self._w.height()
        full = max(hint, cur, self._header_h + 20)
        if full > self._header_h + 10:
            self._full_h = float(full)
        return self._full_h or self._header_h

    def _apply(self):
        w = self._w
        full = self._full_h or (self._header_h + 40)
        h = self._header_h + max(0.0, full - self._header_h) * self._frac
        w.setFixedHeight(int(round(h)))
        lay = w.layout()
        if lay is not None:
            for i in range(lay.count()):
                it = lay.itemAt(i)
                wid = it.widget() if it else None
                if wid is not None and getattr(wid, "_fx_body", False):
                    wid.setVisible(self._frac > 0.02)

    def restore(self):
        """启动时恢复记忆的折叠状态（无动画）。先记全高再收。"""
        s = QSettings(ORG, APP)
        v = int(s.value("fx_accordion/" + self._key, 1))
        self._full_h = float(max(self._w.sizeHint().height(),
                                 self._header_h + 20))
        if v == 0:
            self._frac = 0.0
            self._apply()

    def toggle(self):
        self.animate_to(0.0 if self._frac > 0.02 else 1.0)

    def animate_to(self, target, animate=True):
        s = QSettings(ORG, APP)
        s.setValue("fx_accordion/" + self._key, 1 if target > 0.5 else 0)
        if self._frac > 0.02:
            self._full_h = float(self._w.height())
        if not animate:
            self.set_frac(target)
            return
        self._anim = QVariantAnimation(self)   # 父对象保活（fx01 教训）
        self._anim.setDuration(240)
        self._anim.setEasingCurve(spring_curve())
        self._anim.setStartValue(self._frac)
        self._anim.setEndValue(float(target))
        self._anim.valueChanged.connect(lambda v: setattr(self, "frac", float(v)))
        self._anim.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)
