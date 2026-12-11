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
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

import main_window as mw

LOCK_NAME = "XJ3-Qt-SingleInstance"


def _notify_existing():
    """已有实例在跑 → 发 show 命令并返回 True；没有则 False。"""
    sock = QLocalSocket()
    sock.connectToServer(LOCK_NAME)
    if not sock.waitForConnected(300):
        return False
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
    w.show()
    shown_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    def _on_new_connection():
        s = server.nextPendingConnection()
        if s is None:
            return

        def _read():
            data = bytes(s.readAll()).decode("utf-8", "ignore")
            if "show" in data:
                w.show()
                w.raise_()
                w.activateWindow()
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
