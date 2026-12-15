# -*- coding: utf-8 -*-
"""fx：主界面动效组件包（0.0.20）。行为自研（QPainter + QPropertyAnimation），
类名/变量名自起，不搬任何外部代码；图标 QPainter 自绘，禁 emoji。
一个文件一个类，主界面只调用：
  motion        弹簧曲线统一参数
  copy_flash    CopyFlashButton   复制完成
  fill_tristate FillCheck         三态勾选
  split_action  SplitSendButton   拆分按钮
  cooldown_ring CooldownButton    冷却重发
"""
