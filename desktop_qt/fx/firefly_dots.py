# -*- coding: utf-8 -*-
"""萤火虫相位耦合设备点（0.0.29，set-06 #15 行为自研）：
在线设备的小圆点亮度按全局相位闪（4~6s 周期），各点相位偏移被弹簧拉向 0
→ 逐渐同步齐闪；离线/未知恒暗。XJ3_FX_QUIET=1 时全部静止（夜里不闪）。
只画 8px 小圆点，无大面积发光。"""
import math
import os
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

_PERIOD_S = 5.0        # 闪动周期
_TICK_MS = 60          # 全局驱动节拍（约 16fps，足够平滑）
_ONLINE_RGB = (52, 211, 153)     # #34d399
_OFFLINE_RGB = (75, 85, 99)      # #4b5563
_UNKNOWN_RGB = (107, 114, 128)   # #6b7280

_dots = []
_timer = None


def _quiet():
    return os.environ.get("XJ3_FX_QUIET") == "1"


def _ensure_timer():
    global _timer
    if _timer is None and not _quiet():
        _timer = QTimer()
        _timer.setInterval(_TICK_MS)
        _timer.timeout.connect(_tick_all)
        _timer.start()


def _tick_all():
    now = math.tau * (time.monotonic() % _PERIOD_S) / _PERIOD_S
    for d in _dots:
        if d._online:
            # 相位偏移被拉向 0（每拍收敛 6%）→ 在线点逐渐同步齐闪（约 2s 收敛）
            d._offset *= 0.94
            d._brightness = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(now - d._offset))
        d.update()


class FireflyDot(QWidget):
    """state: True=在线（闪+耦合） False=离线（恒暗） None=未知（恒暗灰）。"""

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.setFixedSize(16, 16)
        self._online = state is True
        self._state = state
        self._offset = 0.0
        self._brightness = 1.0 if state is True else 0.0
        if state is True and not _quiet():
            _dots.append(self)
            import time as _t
            self._offset = (_t.monotonic() * 7.3) % math.tau   # 初始相位随机
            _ensure_timer()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def brightness(self):
        """当前亮度 0~1（取证采样用）；离线/未知恒 0。"""
        if not self._online or _quiet():
            return 0.0
        now = math.tau * (time.monotonic() % _PERIOD_S) / _PERIOD_S
        return 0.35 + 0.65 * (0.5 + 0.5 * math.sin(now - self._offset))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rgb = _ONLINE_RGB if self._online else (
            _OFFLINE_RGB if self._state is False else _UNKNOWN_RGB)
        b = self.brightness() if self._online else 0.35
        p.setBrush(QColor(int(rgb[0]), int(rgb[1]), int(rgb[2]),
                          int(90 + 165 * b)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(4, 4, 8, 8))
