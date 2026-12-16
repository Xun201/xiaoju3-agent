# -*- coding: utf-8 -*-
r"""TrayIcon：托盘常驻（阶段3）——PySide6 自带 QSystemTrayIcon，零新依赖。

行为（老板 2026-12-10 拍板「托盘要做」）：
  右键菜单四项：显示 / 隐藏窗口 ｜ 恢复默认布局 ｜ 主题切换 ｜ 退出
  关主窗 × = 最小化到托盘，气泡提示只弹一次（记 ui_cache，装好后只提示一次）
  只有托盘【退出】才真退出
图标：仓库现成素材 assets\xiaoju3.ico，不自绘；缺素材如实报错，不画假的。
"""
import os
import sys

from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

try:
    import data_sources as _ds
except Exception:
    _ds = None


def _icon_candidates():
    """0.0.10 候选链：_MEIPASS（打包）→ 仓库根（源码态动态推导）→ 旧写死值兜底。"""
    cands = []
    base = getattr(sys, "_MEIPASS", None)
    if base:
        cands.append(os.path.join(base, "assets", "xiaoju3.ico"))
    if _ds is not None and hasattr(_ds, "_repo_root"):
        cands.append(os.path.join(_ds._repo_root(), "assets", "xiaoju3.ico"))
    cands.extend([
        r"F:\Orangepi_number3\assets\xiaoju3.ico",
        r"F:\AItool\安装包\电脑\icon.ico",
    ])
    return cands


ICON_CANDIDATES = _icon_candidates()
BALLOON_TEXT = "小橘3号还在后台，点托盘图标可以叫回来"


def find_icon_path():
    cands = _icon_candidates()
    for p in cands:
        if os.path.isfile(p):
            return p
    return None


class TrayIcon(QSystemTrayIcon):
    """托盘控制器：菜单四项 + 左键叫回窗口。窗口引用由 MainWindow 注入。"""

    def __init__(self, window, parent=None, silent=False):
        icon_path = find_icon_path()
        if icon_path is None:
            raise FileNotFoundError("托盘图标素材缺失：%s 都不存在" % ICON_CANDIDATES)
        super().__init__(QIcon(icon_path), parent)
        self._window = window
        self._icon_path = icon_path
        self._silent = silent        # True=测试路径：计数照记，绝不弹真气泡（老板屏幕红线）
        self.balloon_count = 0       # 取证计数：气泡逻辑实际触发的次数
        self.show_message_calls = 0  # 真气泡（showMessage）实际调用次数，silent 下恒 0
        self.setToolTip("小橘3号 · 原生工作台")

        m = QMenu()
        self._act_toggle = QAction("显示 / 隐藏窗口", m)
        self._act_toggle.triggered.connect(self._toggle_window)
        self._act_reset = QAction("恢复默认布局", m)
        self._act_reset.triggered.connect(window._reset_default_layout)
        self._act_theme = QAction("主题切换", m)
        self._act_theme.triggered.connect(self._switch_theme)
        # 0.0.65：轻桌宠开关（主窗存在桌宠时才显示这项）
        self._act_pet = None
        if hasattr(window, "_pet_toggle_view"):
            self._act_pet = QAction("轻桌宠：隐藏", m)
            self._act_pet.triggered.connect(window._pet_toggle_view)
            m.addAction(self._act_pet)
        self._act_quit = QAction("退出", m)
        self._act_quit.triggered.connect(self._quit)
        for a in (self._act_toggle, self._act_reset, self._act_theme, self._act_quit):
            m.addAction(a)
        self._menu = m            # 无 parent 的 QMenu 必须持引用，防 GC 收走菜单
        self.setContextMenu(m)
        self.activated.connect(self._on_activated)

    # ---- 菜单行为 ----
    def _toggle_window(self):
        w = self._window
        if w.isVisible():
            w.hide()
        else:
            w.show()
            w.raise_()
            w.activateWindow()

    def _switch_theme(self):
        w = self._window
        w._switch_theme("light" if w.theme_name == "dark" else "dark")

    def _quit(self):
        """托盘【退出】= 唯一真退出：放行 closeEvent → 存布局 → 停托盘 → 退事件循环。"""
        w = self._window
        w._tray_exiting = True
        w.close()                # 走正常关闭路径（saveState/主题落盘）
        self.hide()
        QApplication.instance().quit()

    def _on_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            if not self._window.isVisible():
                self._toggle_window()   # 左键点托盘 = 叫回窗口

    def note_minimized(self):
        """关窗到托盘的一次性气泡（调不调由窗口按 ui_cache 的「已提示过」决定）。
        silent=True（测试路径）：计数照加、绝不调 showMessage——离屏挡不住系统气泡，
        它会真弹到老板屏幕右下角（2026-12-10 连弹投诉实锤）。"""
        self.balloon_count += 1
        if not self._silent and self.supportsMessages():
            self.showMessage("小橘3号", BALLOON_TEXT, QSystemTrayIcon.Information, 4000)
            self.show_message_calls += 1
