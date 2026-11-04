# -*- coding: utf-8 -*-
"""小橘3号 · 系统托盘（P0 修复 2026-11-04：队长实锤"托盘区没有图标"）。

背景：全仓此前没有任何托盘代码——桌面窗关掉后三进程后台裸奔，用户
只能任务管理器杀（无法右键退出/无法感知存活）。本模块=最小可用托盘：
  图标=assets/xiaoju3.ico（打包随包）；菜单=打开控制台/退出全部；
  左键双击=打开控制台。
宿主：launcher 进程（exe 三进程树的中间层，与守护循环同生命周期）。
  选 launcher 而非 desktop 窗口进程的原因：关窗（backend_only 模式）
  后 desktop 进程退出，而托盘必须继续活着代表"后台还跑着"。
线程模型：pystray Icon 自带消息循环线程（daemon）；主链失败兜底
  纯 Win32 Shell_NotifyIcon（防 pystray 被 excludes/环境坑）。
铁律：托盘任何异常只打日志，绝不影响主流程（机箱原则——托盘是
  皮肤，launcher 守护是脊柱）。
"""
import os
import threading

_icon = None            # pystray Icon 实例（模块级，供 stop 引用）
_win32_wnd = None       # Win32 兜底窗口句柄


def start_tray(on_open_console, on_quit, tooltip="小橘3号 正在运行"):
    """启动托盘（幂等）。on_open_console=无参回调（打开/聚焦控制台）；
    on_quit=无参回调（退出全部：置停 launcher 守护循环并清理子进程）。
    两个回调在托盘线程触发——实现方需自管线程安全（本仓两回调均
    只做置位/开窗，安全）。失败=静默降级（打日志），绝不抛。
    T-03 批（2026-11-04）：Linux 守卫——pystray GTK 后端在无桌面环境
    （headless 服务器）会崩，Linux 端直接跳过托盘（CLI/Web 形态无托盘
    需求；Linux 桌面用户可装 AppIndicator 扩展后再启用）。"""
    global _icon
    if _icon is not None:
        return
    import sys
    if sys.platform != "win32":
        print("🟢 [tray] Linux 环境：托盘跳过（CLI/Web 形态，T-03 批）")
        return
    try:
        import pystray
        from PIL import Image
        ico_path = _icon_path()
        img = Image.open(ico_path) if ico_path else _fallback_image()
        menu = pystray.Menu(
            pystray.MenuItem("打开控制台", lambda *_: on_open_console(),
                             default=True),   # default=True=双击触发
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出小橘3号", lambda *_: on_quit()),
        )
        _icon = pystray.Icon("xiaoju3", img, tooltip, menu)
        threading.Thread(target=_icon.run, daemon=True,
                         name="xiaoju3_tray").start()
        print("🟢 [tray] 系统托盘已启动（pystray）")
    except Exception as e:
        print(f"⚠️ [tray] pystray 托盘失败（转 Win32 兜底）: {e}")
        _win32_fallback(on_open_console, on_quit, tooltip)


def stop_tray():
    """停托盘（进程退出前调；失败静默）。"""
    global _icon, _win32_wnd
    try:
        if _icon is not None:
            _icon.stop()
            _icon = None
    except Exception:
        pass
    try:
        if _win32_wnd is not None:
            import ctypes
            ctypes.windll.user32.PostMessageW(_win32_wnd, 0x0010, 0, 0)  # WM_CLOSE
            _win32_wnd = None
    except Exception:
        pass


def _icon_path():
    """图标路径三探：frozen _MEIPASS → 仓库 assets → 生产目录。"""
    cand = []
    try:
        cand.append(os.path.join(sys_prefix_meipass(), "assets", "xiaoju3.ico"))
    except Exception:
        pass
    here = os.path.dirname(os.path.abspath(__file__))
    cand.append(os.path.join(here, "assets", "xiaoju3.ico"))
    cand.append(r"F:\XUNandxiaoju3\assets\xiaoju3.ico")
    for p in cand:
        if p and os.path.isfile(p):
            try:
                # 死命令批防呆：ico 必须含 32px 梯度（托盘主用尺寸）
                from PIL import Image
                with Image.open(p) as im:
                    sizes = getattr(im, 'info', {}).get('sizes') or []
                if sizes and (32, 32) not in sizes:
                    print(f"⚠️ [tray] ico 缺 32px 梯度（{sizes[:3]}…）——继续用但建议重生成")
                else:
                    print(f"🟢 [tray] 图标就绪: {p}")
            except Exception:
                pass
            return p
    return None


def sys_prefix_meipass():
    import sys
    return getattr(sys, "_MEIPASS", "")


def _fallback_image():
    """图标缺席时的占位图（橘色 32x32 圆点——绝不因缺图标而炸托盘）。"""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, 28, 28), fill=(245, 158, 11, 255))
    return img


def _win32_fallback(on_open_console, on_quit, tooltip):
    """纯 Win32 兜底托盘（Shell_NotifyIcon + 隐藏窗口消息循环）。
    pystray 缺席/被 excludes 时的保底路径——零第三方依赖。"""
    try:
        import ctypes
        from ctypes import wintypes
        import threading

        WM_APP = 0x8000
        NIM_ADD, NIM_DELETE = 0, 2
        NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
        WM_LBUTTONDBLCLK = 0x0203
        WM_RBUTTONUP = 0x0205
        WM_TASKBARCREATED = ctypes.windll.user32.RegisterWindowMessageW("TaskbarCreated")

        wc = ctypes.create_string_buffer(b"xiaoju3_tray_wnd")
        hinst = ctypes.windll.kernel32.GetModuleHandleW(None)

        class WNDCLASS(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", ctypes.c_void_p),
                        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                        ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

        def wnd_proc(hwnd, msg, wparam, lparam):
            if msg == WM_APP:
                if lparam == WM_LBUTTONDBLCLK:
                    on_open_console()
                elif lparam == WM_RBUTTONUP:
                    on_quit()   # Win32 兜底无菜单：右键直退（有 pystray 时走菜单）
                return 0
            if msg == WM_TASKBARCREATED:
                _shell_notify(hwnd, NIM_ADD, tooltip)
            if msg == 0x0010:   # WM_CLOSE
                _shell_notify(hwnd, NIM_DELETE, tooltip)
                ctypes.windll.user32.PostQuitMessage(0)
            return ctypes.windll.user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        def _shell_notify(hwnd, cmd, tip):
            class NOTIFYICONDATA(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.UINT), ("hWnd", wintypes.HWND),
                            ("uID", wintypes.UINT), ("uFlags", wintypes.UINT),
                            ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                            ("szTip", wintypes.WCHAR * 128)]
            nid = NOTIFYICONDATA()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATA)
            nid.hWnd = hwnd
            nid.uID = 1
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = WM_APP
            ico_path = _icon_path()
            if ico_path:
                nid.hIcon = ctypes.windll.user32.LoadImageW(
                    0, ico_path, 1, 0, 0, 0x00000010 | 0x00000020)  # IMAGE_ICON|LR_LOADFROMFILE|LR_DEFAULTSIZE
            else:
                nid.hIcon = ctypes.windll.user32.LoadIconW(0, 32512)  # IDI_APPLICATION
            nid.szTip = tip[:127]
            ctypes.windll.shell32.Shell_NotifyIconW(cmd, ctypes.byref(nid))

        WNDPROC = ctypes.WINFUNCTYPE(
            ctypes.c_longlong, wintypes.HWND, wintypes.UINT,
            wintypes.WPARAM, wintypes.LPARAM)

        def _loop():
            global _win32_wnd
            proc = WNDPROC(wnd_proc)
            wcl = WNDCLASS()
            wcl.lpfnWndProc = ctypes.cast(proc, ctypes.c_void_p)
            wcl.hInstance = hinst
            wcl.lpszClassName = "xiaoju3_tray_wnd"
            ctypes.windll.user32.RegisterClassW(ctypes.byref(wcl))
            _win32_wnd = ctypes.windll.user32.CreateWindowExW(
                0, "xiaoju3_tray_wnd", "xiaoju3_tray", 0,
                0, 0, 0, 0, 0, 0, hinst, 0)
            _shell_notify(_win32_wnd, NIM_ADD, tooltip)
            msg = wintypes.MSG()
            while ctypes.windll.user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
                ctypes.windll.user32.TranslateMessage(ctypes.byref(msg))
                ctypes.windll.user32.DispatchMessageW(ctypes.byref(msg))
            print("🟢 [tray] Win32 兜底托盘已退出")

        threading.Thread(target=_loop, daemon=True, name="xiaoju3_tray_win32").start()
        print("🟢 [tray] 系统托盘已启动（Win32 兜底）")
    except Exception as e:
        print(f"⚠️ [tray] Win32 兜底也失败（托盘缺席，不影响主流程）: {e}")
