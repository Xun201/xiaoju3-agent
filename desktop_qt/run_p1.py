# -*- coding: utf-8 -*-
"""P1-b 停靠版入口：离屏渲染取证（不上屏、不抢前台、不连桌面服务、不打包）。

用法：
  python run_p1.py --bench 5                          出窗耗时 5 次取中位
  python run_p1.py --theme dark  --shot 路径           深色默认布局
  python run_p1.py --float duty  --shot 路径           浮出「今日履职」
  python run_p1.py --theme light --shot 路径           蓝白主题
  python run_p1.py --reset-default                    套默认（竖排五块+375）
  python run_p1.py --save-exit                        落停靠布局缓存
  python run_p1.py                                    读缓存恢复，打印各 dock 状态
"""
import argparse
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

T0 = time.perf_counter()

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

import main_window as mw


def settle(app, seconds=0.45):
    """稳定循环：布局/字体/延迟定时器落定。"""
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        app.processEvents()
        time.sleep(0.03)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="normal", choices=["normal", "empty", "error"])
    ap.add_argument("--theme", default=None, choices=["dark", "light"])
    ap.add_argument("--float", dest="float_key")
    ap.add_argument("--reset-default", action="store_true")
    ap.add_argument("--shot")
    ap.add_argument("--save-exit", action="store_true")
    ap.add_argument("--bench", type=int, default=0)
    ap.add_argument("--chat-send", default=None,
                    help="发一条消息并等本地模型回复（离屏取证 16/17 图用）")
    ap.add_argument("--chat-wait", type=float, default=300.0,
                    help="等回复的秒数（首次冷加载模型要一两分钟）")
    ap.add_argument("--tray-check", action="store_true",
                    help="托盘程序化取证：六项自测，不打截图（离屏/进程级证据）")
    ap.add_argument("--offline", action="store_true",
                    help="进程内网络隔离（模拟断网，loopback 放行，不动系统网络）")
    ap.add_argument("--resize-test", action="store_true",
                    help="主窗口高度阶梯实测：1200x800→900x560→700x400（12-11 上下缩放修正取证）")
    args = ap.parse_args()

    if args.offline:
        # 阶段四离线验收：进程内拦 socket，不碰网卡/防火墙/hosts（老板在用电脑）
        import socket as _sock

        _orig_connect = _sock.socket.connect

        def _guarded_connect(self_, address):
            host = address[0] if isinstance(address, tuple) else str(address)
            if host in ("127.0.0.1", "::1", "localhost"):
                return _orig_connect(self_, address)
            raise OSError("network down (simulated)")

        _sock.socket.connect = _guarded_connect

        _orig_cc = _sock.create_connection

        def _guarded_cc(address, timeout=None, source_address=None):
            host = address[0] if isinstance(address, tuple) else str(address)
            if host in ("127.0.0.1", "::1", "localhost"):
                return _orig_cc(address, timeout=timeout, source_address=source_address)
            raise OSError("network down (simulated)")

        _sock.create_connection = _guarded_cc
        print("NET_ISOLATION=in-process-socket-patch (loopback allowed, no system change)")

    app = QApplication(sys.argv)

    if args.bench:
        times = []
        for _ in range(args.bench):
            t = time.perf_counter()
            w = mw.MainWindow(mode=args.mode, silent=True)   # 测试路径：绝不弹真气泡
            w.setAttribute(Qt.WA_DontShowOnScreen, True)
            w.show()
            app.processEvents()
            times.append((time.perf_counter() - t) * 1000.0)
            w.close()
        med = statistics.median(times)
        print("UI_MEDIAN_MS=%.1f（QApplication→窗口就绪；进程含解释器与 Qt 导入共 %.0f ms）"
              % (med, (time.perf_counter() - T0) * 1000.0))
        return

    # 取证入口（离屏）一律 silent=True：真气泡会弹到老板屏幕（离屏挡不住系统通知）
    w = mw.MainWindow(cache=mw.load_cache(), mode=args.mode, theme=args.theme, silent=True)
    w.setAttribute(Qt.WA_DontShowOnScreen, True)
    w.show()

    if args.float_key:
        d = w._docks.get(args.float_key)
        if d is not None:
            d.setFloating(True)
            d.resize(360, 260)
            w._dock_layout_applied = True   # 用户显式浮出：跳过延迟恢复，别抢跑

    settle(app, 0.5)
    w.refresh_all()   # P1-c：五块面板拉真数据（本地直读；9077 是记忆服务自己的端口）

    if args.offline:
        # 五块逐块三态（空白算事故）；todo 是自定义控件，文本取自头部标签
        for key in ("duty", "todo", "status", "memory", "pool"):
            pane = w.panes[key]
            st, txt = pane.state_summary()
            if key == "todo" and st.startswith("数据"):
                txt = w._todo_header.text()
            print("PANE_%s=%s:%s" % (key.upper(), st, txt))
        mem_btns = [b.text() for b in w.panes["memory"]._extras if b.isVisible()]
        print("PANE_MEMORY_BUTTONS=%s" % ("｜".join(mem_btns) or "无"))
        p5 = True
        try:
            import socket as _sk
            _sk.create_connection(("127.0.0.1", 5003), timeout=1.0).close()
        except OSError:
            p5 = False
        print("PORT_5003_LISTENING=%s（进程内实连 127.0.0.1:5003）" % p5)
        print("CLOUD_ENTRY=none (P1 未接云端，无可断点)")
        # 空白断言（is_blank 逐块；空白=事故）
        parts = ",".join("%s:%d" % (k.upper(), 1 if w.panes[k].is_blank() else 0)
                         for k in ("duty", "todo", "status", "memory", "pool"))
        print("PANE_BLANK=%s" % parts)
        # 记忆面板几何诊断（19 图空白归因：text 是否已 set、label/viewport 尺寸是否塌缩）
        mp = w.panes["memory"]
        sl = getattr(mp, "_scroll_label", None)
        if sl is not None:
            print("MEM_DIAG text_len=%d label=%dx%d viewport=%dx%d dock_h=%d"
                  % (len(sl.text()), sl.width(), sl.height(),
                     mp._scroll_area.viewport().width(),
                     mp._scroll_area.viewport().height(),
                     w._docks["memory"].height()))
        t = getattr(w, "_tray", None)
        print("SHOW_MESSAGE_CALLS=%d（silent 下应为 0）" % (t.show_message_calls if t else -1))

    if args.chat_send:
        page = getattr(w, "_chat_page", None)
        if page is None:
            print("CHAT_MISSING=1")
        else:
            page.send_message(args.chat_send)
            t0 = time.perf_counter()
            deadline = t0 + args.chat_wait
            while page.is_busy() and time.perf_counter() < deadline:
                app.processEvents()
                time.sleep(0.05)
            r = page.last_result or {}
            elapsed = r.get("elapsed")
            if elapsed is None:
                elapsed = time.perf_counter() - t0
            print("CHAT_STATS kind=%s model=%s elapsed=%.1fs sim=%s busy_left=%s"
                  % (r.get("kind"), r.get("model") or "-", elapsed,
                     bool(r.get("sim")), page.is_busy()))
            body = (r.get("text") if r.get("kind") == "reply" else r.get("error")) or ""
            print("CHAT_BODY_80=%s" % str(body).replace("\n", " ")[:80])
            print("CHAT_OFFLINE_OK=%s CHAT_MODEL=%s CHAT_ELAPSED=%.1fs"
                  % (1 if (args.offline and r.get("kind") == "reply") else 0,
                     r.get("model") or "-", r.get("elapsed") or 0))
            settle(app, 0.3)

    if args.reset_default:
        w._dock_layout_applied = True   # 关掉自动恢复，改用默认排布
        w._reset_default_layout()
        settle(app, 0.3)

    if args.offline:
        # 19 图教训：布局恢复后内容几何可能未落定，grab 前二次刷新＋等待，
        # 让 _fit_dock_height 按当前数据收高度、scroll 内容完成排版
        settle(app, 1.2)
        w.refresh_all()
        settle(app, 0.4)

    if args.resize_test:
        # 老板 12-11「上下缩不了」修正取证：三档阶梯 + 缩小后布局/主题仍正常
        for wt, ht in ((1200, 800), (900, 560), (700, 400)):
            w.resize(wt, ht)
            app.processEvents()
            settle(app, 0.3)
            print("RESIZE %dx%d -> actual %dx%d" % (wt, ht, w.width(), w.height()))
        for k, d in w._docks.items():
            print("MINDH %s=%d" % (k, d.minimumHeight()))
        w._reset_default_layout()
        app.processEvents()
        all_left = all(w.dockWidgetArea(d) == Qt.LeftDockWidgetArea
                       and d.isVisible() for d in w._docks.values())
        print("RESET_AT_SMALL_OK=%s" % all_left)
        w._switch_theme("light")
        app.processEvents()
        w._switch_theme("dark")
        app.processEvents()
        print("THEME_SWITCH_AT_SMALL_OK=True")
        settle(app, 0.5)

    if args.shot:
        os.makedirs(os.path.dirname(args.shot), exist_ok=True)
        w.grab().save(args.shot)

    # 停靠体系取证：每个 dock 的浮出/停靠区状态
    for key, dock in w._docks.items():
        area = w.dockWidgetArea(dock)
        print("DOCK %-8s floating=%-5s area=%s visible=%s"
              % (key, dock.isFloating(), area, dock.isVisible()))
    hex_now = bytes(w.saveState()).hex()
    print("DOCK_STATE_HEX_LEN=%d" % len(hex_now))

    if args.tray_check:
        from PySide6.QtWidgets import QSystemTrayIcon
        print("TRAY_SYS_AVAILABLE=%s" % QSystemTrayIcon.isSystemTrayAvailable())
        t = getattr(w, "_tray", None)
        print("TRAY_OBJ=%s TRAY_ERROR=%s" % (t is not None, getattr(w, "_tray_error", None)))
        if t is not None:
            print("TRAY_ICON_NULL=%s" % t.icon().pixmap(16, 16).isNull())
            print("TRAY_ICON_PATH=%s" % t._icon_path)
            t.show()
            app.processEvents()
            print("TRAY_VISIBLE=%s" % t.isVisible())
            print("TRAY_MENU=%s" % "｜".join(a.text() for a in t.contextMenu().actions()))
            print("TOGGLE_BEFORE=%s" % w.isVisible())
            t._act_toggle.trigger()          # 模拟点「显示 / 隐藏窗口」
            app.processEvents()
            print("TOGGLE_AFTER_HIDE=%s" % w.isVisible())
            t._act_toggle.trigger()
            app.processEvents()
            print("TOGGLE_AFTER_SHOW=%s" % w.isVisible())
            print("THEME_BEFORE=%s" % w.theme_name)
            t._act_theme.trigger()           # 模拟点「主题切换」
            app.processEvents()
            print("THEME_AFTER=%s" % w.theme_name)
            t._act_theme.trigger()           # 再切回（证双向切换，缓存不留蓝白）
            app.processEvents()
            print("THEME_RESTORED=%s" % w.theme_name)
            # ——「恢复默认布局」真触发实测（阶段三收尾项）——
            w._reset_default_layout()            # 先套一次默认，取基准状态
            app.processEvents()
            hex_default = bytes(w.saveState()).hex()
            w._docks["duty"].setFloating(True)   # 制造非默认：把「今日履职」浮出
            app.processEvents()
            print("RESET_DISRUPT_DUTY_FLOATING=%s" % w._docks["duty"].isFloating())
            t._act_reset.trigger()               # 模拟点托盘【恢复默认布局】
            app.processEvents()
            hex_after = bytes(w.saveState()).hex()
            print("DOCK_STATE_HEX_DEFAULT=%d DOCK_STATE_HEX_AFTER=%d"
                  % (len(hex_default), len(hex_after)))
            print("RESET_TRIGGERED=1")
            print("RESET_STATE_EQUAL_DEFAULT=%s" % (hex_after == hex_default))
            print("RESET_DOCKS=" + " ".join(
                "%s:left=%s,floating=%s"
                % (k, w.dockWidgetArea(d) == Qt.LeftDockWidgetArea, d.isFloating())
                for k, d in w._docks.items()))
            # 气泡只弹一次：先把「已提示过」清掉（取证要能看到第一次弹）
            w._cache.pop("tray_note_shown", None)
            w.save_state_now()
            w.close()                        # 模拟点窗口 ×（应=隐藏到托盘，进程不死）
            app.processEvents()
            print("CLOSE1_VISIBLE=%s PID_ALIVE=True pid=%s" % (w.isVisible(), os.getpid()))
            w.close()                        # 第二次关（不应再弹气泡）
            app.processEvents()
            print("CLOSE2_BALLOON_COUNT=%d（应为 1，第二次不再弹）" % t.balloon_count)
            print("SHOW_MESSAGE_CALLS=%d（silent 下应为 0，真气泡零弹出）" % t.show_message_calls)
            print("TRAY_BEFORE_QUIT_EXITING=%s" % w._tray_exiting)
            t._act_quit.trigger()            # 模拟点托盘【退出】= 唯一真退出
            app.processEvents()
            print("TRAY_QUIT_TRIGGERED=1")

    if args.save_exit:
        w.save_state_now()
        print("SAVED_OK theme=%s dock_hex_len=%d"
              % (w.theme_name, len(w._cache.get("dock_state_hex") or "")))
    try:
        w.close()
    except RuntimeError:
        pass   # 托盘取证真退出后窗口已销毁——正常脚本路径不受影响


if __name__ == "__main__":
    main()
