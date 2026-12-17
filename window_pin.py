# -*- coding: utf-8 -*-
"""窗口置顶（红绿灯托盘面板功能，2026-12-17 老板定「集成在红绿灯里，
最好能选哪个窗口在最上面」）：
- 枚举可见顶层窗口（有标题、非工具窗、排除自己与系统壳层）；
- 单选置顶：SetWindowPos(HWND_TOPMOST, SWP_NOMOVE|NOSIZE|NOACTIVATE)——
  不改大小/位置/焦点/不抢前台；换选自动放开旧的（同一时刻只一个置顶）；
- 登记落盘 _ops\\logs\\pinned_windows.json（hwnd/pid/title/ts）；
- unpin_all()：托盘退出时把我置顶的全部取消（不残留）。
线程安全说明：ctypes 原型按 64 位显式声明（12-09 坑库：句柄截断实锤）。
"""
import ctypes
import ctypes.wintypes as wt
import json
import os

REG_PATH = os.environ.get(
    "XJ3_PIN_REG",
    os.path.join(r"F:\Orangepi_number3\_ops", "logs", "pinned_windows.json"))

HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080

_u32 = ctypes.WinDLL("user32", use_last_error=True)
_k32 = ctypes.windll.kernel32
_u32.SetWindowPos.argtypes = (wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, wt.UINT)
_u32.SetWindowPos.restype = wt.BOOL
_u32.GetWindowLongW.argtypes = (wt.HWND, ctypes.c_int)
_u32.GetWindowLongW.restype = ctypes.c_long

# 系统壳层/幽灵窗口类名（枚举时排除）
EXCLUDE_CLASSES = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow", "Windows.Input.Core",
    "XamlExplorerHostIslandWindow", "ApplicationFrameWindow",
    "ApplicationFrameHost", "Windows.UI.Composition.DesktopWindowContentBridge",
    "Default IME", "MSCTFIME UI", "Sogou_TSF_UI", "HintWnd",
}


def _is_topmost(hwnd):
    ex = _u32.GetWindowLongW(wt.HWND(hwnd), GWL_EXSTYLE)
    return bool(ex & WS_EX_TOPMOST)


def set_topmost(hwnd, on):
    """置顶/取消置顶。不改大小/位置/焦点（SWP_NOACTIVATE）。返回是否成功。"""
    insert_after = HWND_TOPMOST if on else HWND_NOTOPMOST
    ok = _u32.SetWindowPos(wt.HWND(hwnd), wt.HWND(insert_after),
                           0, 0, 0, 0,
                           SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    return bool(ok)


def proc_name_of_pid(pid):
    """PID → 进程 exe 文件名（小写）；读不到返回空串。"""
    psapi = ctypes.windll.psapi
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x0400 | 0x0010, False, int(pid))
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        n = wt.DWORD(512)
        if psapi.GetModuleFileNameExW(h, None, buf, 512):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        k32.CloseHandle(h)


def enumerate_windows(own_pids=()):
    """枚举可见顶层窗口 → [{hwnd,title,pid,exe}]。
    过滤：不可见 / 无标题 / 工具窗 / 系统壳层类 / 自己进程。"""
    out = []
    own_pids = set(int(p) for p in own_pids)
    my_pid = os.getpid()
    EWCB = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(hwnd, _l):
        try:
            if not _u32.IsWindowVisible(hwnd):
                return True
            pid = wt.DWORD()
            _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pid = int(pid.value)
            if pid == my_pid or pid in own_pids:
                return True
            n = _u32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            _u32.GetWindowTextW(hwnd, buf, n + 1)
            title = buf.value.strip()
            if not title:
                return True
            cls = ctypes.create_unicode_buffer(128)
            _u32.GetClassNameW(hwnd, cls, 128)
            if cls.value in EXCLUDE_CLASSES:
                return True
            ex = _u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if ex & WS_EX_TOOLWINDOW:
                return True
            out.append({"hwnd": int(hwnd), "title": title, "pid": pid,
                        "exe": proc_name_of_pid(pid),
                        "topmost": _is_topmost(hwnd)})
        except Exception:
            pass
        return True

    _u32.EnumWindows(EWCB(cb), 0)
    return out


# ---- 登记表（单选：同一时刻最多一个置顶条目） ----

def load_reg():
    try:
        with open(REG_PATH, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and d.get("hwnd"):
            return d
    except Exception:
        pass
    return None


def save_reg(entry):
    os.makedirs(os.path.dirname(REG_PATH), exist_ok=True)
    tmp = REG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(entry, f, ensure_ascii=False, indent=1)
    os.replace(tmp, REG_PATH)


def clear_reg():
    try:
        if os.path.isfile(REG_PATH):
            os.remove(REG_PATH)
    except Exception:
        pass


def pin_window(hwnd, title, pid):
    """单选置顶：旧的先放开，新的置顶并登记。返回 (ok, 人话)。"""
    old = load_reg()
    if old and int(old.get("hwnd") or 0) != int(hwnd):
        unpin_window(int(old["hwnd"]))
    if not set_topmost(hwnd, True):
        return False, "置顶失败（SetWindowPos 被拒）"
    save_reg({"hwnd": int(hwnd), "pid": int(pid),
              "title": str(title or ""),
              "time": __import__("time").strftime("%Y-%m-%d %H:%M:%S")})
    return True, "已置顶（原置顶已自动放开）" if old else "已置顶"


def unpin_window(hwnd):
    old = load_reg()
    if not set_topmost(hwnd, False):
        # 窗口可能已关闭——登记里照样清掉（不残留）
        if old and int(old.get("hwnd") or 0) == int(hwnd):
            clear_reg()
        return False, "取消失败（SetWindowPos 被拒）"
    if old and int(old.get("hwnd") or 0) == int(hwnd):
        clear_reg()
    return True, "已取消置顶"


def unpin_all():
    """托盘退出时调用：登记里的全部取消置顶（窗口已关的清登记即可）。"""
    old = load_reg()
    if not old:
        return 0
    hwnd = int(old.get("hwnd") or 0)
    if hwnd and ctypes.windll.user32.IsWindow(ctypes.wintypes.HWND(hwnd)):
        set_topmost(hwnd, False)
    clear_reg()
    return 1


# ---- 纯逻辑：面板行筛选与单选切换决策（探针直测，不碰 Win32） ----

def filter_rows(rows, own_pid=None, exclude_titles_exact=()):
    """按枚举后的行做二次过滤（纯函数）：
    排除无标题/自己进程/精确命中的系统标题。"""
    out = []
    for r in rows or []:
        if not r.get("title"):
            continue
        if own_pid is not None and int(r.get("pid") or 0) == int(own_pid):
            continue
        if r.get("title") in exclude_titles_exact:
            continue
        out.append(r)
    return out


def select_single_pin(current, target):
    """单选切换决策（纯函数）：返回 (要放开的 hwnd 或 None, 要置顶的 hwnd 或 None)。
    current=登记里的 hwnd（可 None）；target=想置顶的 hwnd。
    同一个再点＝取消；不同＝放开旧的换新的。"""
    target = int(target)
    if current is not None and int(current) == target:
        return target, None
    return (int(current) if current is not None else None), target
