# -*- coding: utf-8 -*-
r"""小橘3号 · Qt 原生版 正式入口（阶段5 打包用，含单实例锁）。

与 run_p1.py（取证跑法）分离：本入口只做「单实例判定 + 起窗 + 事件循环」。
单实例（老板 12-11：双击叠 7 个进程的 bug 修复）：
  启动时连 QLocalServer「XJ3-Qt-SingleInstance」；连得上=已有实例 →
  发 "show"（已有实例把主窗 show/raise/activate）→ 本进程立即退出码 0，
  不建窗、不弹气泡、不留托盘；连不上=我是第一个 → 我来当 server。
退出码 0 的第二实例不写任何状态；锁随进程退出自动释放（Windows 命名管道）。

测试钩子（默认关闭，仅设环境变量才生效，产品行为零变化）：
  XJ3_QT_OFFSCREEN=1   窗口不上屏 + 3 秒自退 + 托盘不启用 + 退出前落盘布局
  XJ3_QT_TIMING_OUT    启动计时 JSON 落盘路径
"""
import ctypes
import json
import os
import sys
import time

# 2026-12-13 老板令（0.0.19）：进程最早期声明 DPI 感知——不声明则 Windows 按 150%
# 虚拟化拉伸（逻辑 810 被画成物理 1215，布局全挤爆、字发虚）。必须在 QApplication
# 之前调用，失败回退 legacy SetProcessDPIAware。
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)   # Per-Monitor v2
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

import main_window as mw

LOCK_NAME = "XJ3-Qt-SingleInstance"


def _grant_foreground_to_existing():
    """0.0.70：第二实例把自己仅剩的前台授权转给已有实例（Windows 前台锁：
    没授权时已有实例的 activateWindow 会被系统拒绝，表现为「点了没反应、
    只闪任务栏」）。找到主窗 hwnd → 取 pid → AllowSetForegroundWindow。
    返回 hwnd（0=没找到）。"""
    from ctypes import wintypes
    u32 = ctypes.windll.user32
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND,
                                     wintypes.LPARAM)
    best = 0

    def cb(h, l):
        nonlocal best
        n = u32.GetWindowTextLengthW(h)
        if n:
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(h, buf, n + 1)
            if buf.value.startswith("小橘3号（原生）"):
                best = h
        return True

    u32.EnumWindows(WNDENUMPROC(cb), 0)
    if best:
        pid = wintypes.DWORD(0)
        u32.GetWindowThreadProcessId(best, ctypes.byref(pid))
        try:
            u32.AllowSetForegroundWindow(pid.value)
        except Exception:
            pass
    return best


def _apply_show_command(w):
    """收到 show：最小化先还原、隐藏则显示、置顶唤起；前台锁仍可能拒绝
    activateWindow → QApplication.alert 任务栏闪烁兜底（0.0.70）。"""
    if w.isMinimized():
        w.setWindowState(w.windowState() & ~Qt.WindowState.WindowMinimized)
    w.show()
    w.raise_()
    w.activateWindow()
    try:
        QApplication.alert(w)
    except Exception:
        pass


def _boot_guard(w, clamp_into_view):
    """0.0.72 语义收紧（老板实拍「缩小之后又放大回去了」——旧守门 3 秒时
    见 minimized 就 showNormal＋raise，把用户刚做的最小化反手弹回）：
    - 用户 3 秒内主动最小化＝尊重：不还原、不弹回、不抢焦点；
    - 只有「根本没显示」才救：showNormal＋夹持＋重绘＋唤起；
    - 已显示：只夹持＋重绘，不再 raise/activate（8ff4 不抢焦点令）。
    返回动作标签（leave_minimized/rescue_hidden/clamp_only）供探针断言。"""
    if w.isMinimized():
        print("[boot-guard] action=leave_minimized（用户主动最小化，不弹回）",
              flush=True)
        return "leave_minimized"
    if not w.isVisible():
        w.setWindowState(w.windowState() & ~Qt.WindowState.WindowMinimized)
        w.showNormal()
        clamp_into_view()
        w.repaint()
        w.raise_()
        w.activateWindow()
        action = "rescue_hidden"
    else:
        clamp_into_view()
        w.repaint()
        action = "clamp_only"
    # 0.0.49：启动自检里再刷一次天气数据源行（定位线程回来后那行带
    # 「自动定位 · 城市」落进可见区）
    try:
        if hasattr(w, "_wx_apply"):
            w._wx_apply(w._cache.get("weather_city") or "长沙")
    except Exception:
        pass
    fg = w.frameGeometry()
    print("[boot-guard] action=%s visible=%s isMinimized=%s frame=%s"
          % (action, w.isVisible(), w.isMinimized(), fg.getRect()), flush=True)
    return action


def _notify_existing():
    """已有实例在跑 → 转前台授权＋发 show 命令并返回 True；没有则 False。"""
    sock = QLocalSocket()
    sock.connectToServer(LOCK_NAME)
    if not sock.waitForConnected(300):
        return False
    _grant_foreground_to_existing()   # 0.0.70：发命令前先转授权
    sock.write(b"show\n")
    sock.waitForBytesWritten(300)
    sock.disconnectFromServer()
    return True


def main():
    t0 = time.perf_counter()
    app = QApplication(sys.argv)
    offscreen = os.environ.get("XJ3_QT_OFFSCREEN") == "1"

    if _notify_existing():
        sys.exit(0)   # 第二实例：把已有窗口叫醒后自己静默退出（0）

    QLocalServer.removeServer(LOCK_NAME)   # 防御：异常残留名清掉（Windows 管道随进程消亡）
    server = QLocalServer()
    server.listen(LOCK_NAME)

    w = mw.MainWindow(cache=mw.load_cache())
    if offscreen:
        w.setAttribute(Qt.WA_DontShowOnScreen, True)
    # 0.0.85 --minimized（开机自启形态）：主窗不 show、不 raise、不抢焦点，
    # 后台只留托盘/桌宠路径；桌面快捷方式（无参数）或第二实例仍可唤起主窗
    # （单实例 _apply_show_command 同款路径）。离屏取证仍走 show（不上屏）。
    minimized = "--minimized" in sys.argv
    if offscreen or not minimized:
        w.show()

    # 0.0.45：show 后标题栏会把客户区往下顶——夹持改用 frameGeometry
    # （move() 定位的是框架；按框架溢出量反向移动才真夹得住，0.0.43 的
    # geometry 版夹了客户区、框架底照样超 29px，实抓数字在案）。
    def _clamp_into_view():
        try:
            av = QGuiApplication.primaryScreen().availableGeometry()
            fg = w.frameGeometry()
            over_b = fg.bottom() - av.bottom()
            over_r = fg.right() - av.right()
            over_t = av.top() - fg.top()
            if over_b > 0 or over_r > 0 or over_t > 0:
                w.move(fg.x() - max(0, over_r), fg.y() - max(0, over_b))
        except Exception:
            pass

    if not minimized:
        _clamp_into_view()
        w.repaint()   # 0.0.43：同步整窗重绘（启动首曝偶发底栏区域未绘制＝白带，fx54 实抓）
        w.raise_()
        w.activateWindow()
    shown_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    if not offscreen and not minimized:
        # 0.0.42/0.0.45 启动自检（老板令：不许启动就看不见）：3 秒时主窗必须
        # 可见且非最小化、框架底不超可用区；并再补一轮重绘压白带竞态。
        QTimer.singleShot(3000, lambda: _boot_guard(w, _clamp_into_view))
        QTimer.singleShot(800, w.repaint)

    def _on_new_connection():
        s = server.nextPendingConnection()
        if s is None:
            return

        def _read():
            data = bytes(s.readAll()).decode("utf-8", "ignore")
            if "show" in data:
                _apply_show_command(w)   # 0.0.70：还原/唤起/闪烁兜底集中一处
            s.disconnectFromServer()

        s.readyRead.connect(_read)

    server.newConnection.connect(_on_new_connection)

    if offscreen:
        out = os.environ.get("XJ3_QT_TIMING_OUT")
        if out:
            with open(out, "w", encoding="utf-8") as f:
                json.dump({"shown_ms": shown_ms, "pid": os.getpid(),
                           "argv0": sys.argv[0]}, f)
        QTimer.singleShot(3000, app.quit)   # 3 秒后自退，进程干净结束
        w.save_state_now()   # 测试钩子：离屏退出前落盘布局（真机走 closeEvent 同款路径）
        app.exec()
        sys.exit(0)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
