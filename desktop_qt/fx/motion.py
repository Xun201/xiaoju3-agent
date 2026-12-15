# -*- coding: utf-8 -*-
"""fx 弹簧手感统一参数：overshoot 回弹 + 统一时长。

spring() 用 QVariantAnimation（父对象挂 target + 引用挂 target 属性防 GC），
valueChanged 直写目标属性 setter——起点自动取当前值，支持 1→0 回滚。
"""
from PySide6.QtCore import QEasingCurve, QVariantAnimation

SPRING_MS = 220   # 统一弹簧时长（180~260ms 取中）
ROLL_MS = 200     # 竖滚单程


def spring_curve():
    """overshoot 回弹曲线 ≈ cubic-bezier(.34,1.56,.64,1)。"""
    c = QEasingCurve(QEasingCurve.Type.OutBack)
    c.setOvershoot(1.56)
    return c


def spring(target, prop, end, ms=SPRING_MS):
    """一步建好弹簧动画（当前值→end，OutBack），返回未启动的 QVariantAnimation。"""
    a = QVariantAnimation(target)
    a.setDuration(ms)
    a.setEasingCurve(spring_curve())
    a.setStartValue(float(getattr(target, "get_" + prop)()))
    a.setEndValue(float(end))
    setattr(target, "_fx_" + prop + "_anim", a)   # 防 Python 侧 GC
    a.valueChanged.connect(lambda v, t=target, p=prop: setattr(t, p, float(v)))
    return a
