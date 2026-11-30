#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""四合一重负载闸（老板 2026-11-30 拍板，OR 逻辑：中其一即卸+禁拉）。

四条判定（任一命中即触发，不再分"强杀/温和"两套）：
  1. 系统内存占用 >= 80%（老板新增硬红线）
  2. 显卡可用显存 <= 2GB
  3. 前台全屏（A 系统通知状态 + B 前台窗口几何，双检测兜未知游戏）
  4. 命中游戏进程白名单（只填明确的大型游戏/模拟器）

命中动作：卸载本地模型（占资源的大头）+ 禁止拉起；内存那条额外连 ollama
进程一起收掉（释放资源优先）。

探针兜底（老板令）：显存/全屏/白名单读不出来一律视为「未触发」（fail-open），
只有内存这条底线必须生效——除非连内存都读不到。

阈值全部可用环境变量覆盖（便于自测，不用真把内存吃满）：
   XIAOJU3_HEAVY_RAM_PCT        默认 80
   XIAOJU3_HEAVY_VRAM_FREE_GB   默认 2.0
   XIAOJU3_HEAVY_FORCE_KILL=1   内存命中时连 ollama 进程一起杀（默认开）

对外入口：
   guard(state_dir=None) -> dict   # 判定结果，见下方返回字段
   unload_all_models(base_url)     # 把 /api/ps 里所有常驻模型卸掉
"""
import ctypes
import json
import os
import time

RAM_PCT_CEIL = float(os.environ.get("XIAOJU3_HEAVY_RAM_PCT", "80"))
VRAM_FREE_FLOOR_GB = float(os.environ.get("XIAOJU3_HEAVY_VRAM_FREE_GB", "2.0"))
LOCAL_BASE = os.environ.get("LOCAL_BASE", "http://127.0.0.1:11434")

# QUERY_USER_NOTIFICATION_STATE（shellapi.h）
QUNS_NOT_PRESENT = 1
QUNS_BUSY = 2
QUNS_RUNNING_D3D_FULL_SCREEN = 3
QUNS_PRESENTATION_MODE = 4
QUNS_ACCEPTS_NOTIFICATIONS = 5
QUNS_QUIET_TIME = 6
QUNS_APP = 7

FULLSCREEN_STATES = (QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN,
                     QUNS_PRESENTATION_MODE)
STATE_REASON = {
    QUNS_BUSY: "全屏应用占屏",
    QUNS_RUNNING_D3D_FULL_SCREEN: "独占全屏（D3D）",
    QUNS_PRESENTATION_MODE: "放映模式占屏",
}
RECT_TOLERANCE_PX = 2


# ───────────────────────── 纯判定（无系统调用，单测锚） ─────────────────────────

def judge_ram(percent, ceil_pct=RAM_PCT_CEIL):
    """内存占用是否触及红线。读不到(None)按未触发。"""
    if percent is None:
        return False
    return percent >= ceil_pct


def judge_vram_free(free_gb, floor_gb=VRAM_FREE_FLOOR_GB):
    """可用显存是否低于等于阈值（老板口径：<= 2GB 触发）。未知不算。"""
    if free_gb is None:
        return False
    return free_gb <= floor_gb


def judge_fullscreen_rect(window_rect, monitor_rect, tol=RECT_TOLERANCE_PX):
    """窗口矩形是否铺满显示器矩形（四边都要盖到）。"""
    if not window_rect or not monitor_rect:
        return False
    wl, wt, wr, wb = window_rect
    ml, mt, mr, mb = monitor_rect
    return (wl <= ml + tol and wt <= mt + tol
            and wr >= mr - tol and wb >= mb - tol)


def judge_whitelist(process_names, whitelist):
    """进程名是否命中白名单（子串匹配，不区分大小写）。返回命中列表。"""
    if not process_names or not whitelist:
        return []
    low = [str(w).strip().lower() for w in whitelist if str(w).strip()]
    hits = []
    for name in process_names:
        n = str(name or "").lower()
        for w in low:
            if w in n:
                if name not in hits:      # 同名多实例只报一次，日志不刷屏
                    hits.append(name)
                break
    return hits


def judge(ram_pct=None, vram_free_gb=None, fullscreen=False,
          whitelist_hits=None, ram_ceil=RAM_PCT_CEIL,
          vram_floor=VRAM_FREE_FLOOR_GB):
    """四合一合并（OR）。返回 (是否触发, 原因列表, 是否内存硬触发)。

    原因列表按固定顺序拼，便于日志与测试对账。
    """
    reasons = []
    hard = judge_ram(ram_pct, ram_ceil)
    if hard:
        reasons.append("内存 %.0f%% >= %.0f%%" % (ram_pct, ram_ceil))
    if judge_vram_free(vram_free_gb, vram_floor):
        reasons.append("可用显存 %.1fGB <= %.1fGB" % (vram_free_gb, vram_floor))
    if fullscreen:
        reasons.append("前台全屏")
    if whitelist_hits:
        reasons.append("命中游戏白名单：" + "、".join(whitelist_hits[:3]))
    return bool(reasons), reasons, hard


# ───────────────────────── 系统探针（薄封装，失败即降级） ─────────────────────────

def ram_percent():
    """系统内存占用百分比。读不到返回 None（fail-open）。"""
    try:
        import psutil
        return float(psutil.virtual_memory().percent)
    except Exception:
        return None


def query_notification_state():
    """A：系统通知状态。失败返回 None。"""
    try:
        shell32 = ctypes.windll.shell32
        state = ctypes.c_int(0)
        hr = shell32.SHQueryUserNotificationState(ctypes.byref(state))
        if hr != 0:
            return None
        return int(state.value)
    except Exception:
        return None


def _is_maximized(hwnd):
    """窗口是否最大化。

    坑（2026-11-30 实抓）：pywin32 的 win32gui 里**没有** IsZoomed，
    调它抛 AttributeError 会被外层 except 吞掉 → 函数永远返回 False，
    静默失效。改用 ctypes 直调 user32.IsZoomed。
    """
    try:
        return bool(ctypes.windll.user32.IsZoomed(hwnd))
    except Exception:
        return False


def _is_minimized(hwnd):
    try:
        import win32gui
        return bool(win32gui.IsIconic(hwnd))
    except Exception:
        return False


def foreground_is_fullscreen():
    """B：前台窗口是否铺满所在显示器（排除最大化/最小化/本进程窗口）。"""
    try:
        import win32api
        import win32gui
        import win32process
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return False
        if _is_minimized(hwnd) or _is_maximized(hwnd):
            return False          # 最小化/最大化都不算游戏全屏（-7px 坑）
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid == os.getpid():
                return False      # 自己的窗口不算
        except Exception:
            pass
        window_rect = win32gui.GetWindowRect(hwnd)
        monitor = win32api.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        info = win32api.GetMonitorInfo(monitor)
        return judge_fullscreen_rect(window_rect, info.get("Monitor"))
    except Exception:
        return False


def is_fullscreen():
    """A+B 双检测：任一命中即算全屏。"""
    return (query_notification_state() in FULLSCREEN_STATES
            or foreground_is_fullscreen())


_nvml_handle = None
_nvml_failed = False


def vram_free_gb():
    """可用显存（GB）。拿不到返回 None（fail-open）。"""
    global _nvml_handle, _nvml_failed
    if not _nvml_failed:
        try:
            import pynvml
            if _nvml_handle is None:
                pynvml.nvmlInit()
                _nvml_handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            mem = pynvml.nvmlDeviceGetMemoryInfo(_nvml_handle)
            return mem.free / float(1024 ** 3)
        except Exception:
            _nvml_failed = True
    try:
        import subprocess
        import win_process
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.free",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2,
            creationflags=getattr(win_process, "CREATE_NO_WINDOW", 0x08000000),
            errors="replace")
        if out.returncode != 0 or not out.stdout.strip():
            return None
        return float(out.stdout.strip().splitlines()[0].strip()) / 1024.0
    except Exception:
        return None


_wl_cache = {"mtime": None, "list": []}


def load_whitelist(state_dir, filename="game_list.json", subdirs=("plugins", "qq_lifemate")):
    """读游戏白名单（按 mtime 缓存）。读不到返回空列表（fail-open）。"""
    if not state_dir:
        return []
    path = os.path.join(state_dir, *subdirs, filename)
    try:
        mtime = os.path.getmtime(path)
    except Exception:
        return []
    if _wl_cache["mtime"] == mtime:
        return _wl_cache["list"]
    try:
        # utf-8-sig：PowerShell 5.1 写出的带 BOM JSON 也能读，否则解析失败
        # 会被当成空清单静默 fail-open（2026-11-30 实测踩到）。
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
        wl = [str(p) for p in data.get("processes", []) if str(p).strip()]
    except Exception:
        wl = []
    _wl_cache["mtime"] = mtime
    _wl_cache["list"] = wl
    return wl


def running_process_names():
    """当前进程名列表。psutil 缺席返回空（fail-open）。"""
    try:
        import psutil
        names = []
        for p in psutil.process_iter(["name"]):
            try:
                names.append(p.info["name"] or "")
            except Exception:
                continue
        return names
    except Exception:
        return []


def guard(state_dir=None):
    """四合一总闸。返回 dict：

    {blocked, reasons, hard, ram_pct, vram_free_gb, fullscreen, whitelist}
    hard=True 表示内存红线触发（动作侧可连进程一起收掉）。
    """
    ram = ram_percent()
    vram = vram_free_gb()
    fs = is_fullscreen()
    wl_hits = judge_whitelist(running_process_names(),
                             load_whitelist(state_dir))
    blocked, reasons, hard = judge(ram_pct=ram, vram_free_gb=vram,
                                   fullscreen=fs, whitelist_hits=wl_hits)
    return {"blocked": blocked, "reasons": reasons, "hard": hard,
            "ram_pct": ram, "vram_free_gb": vram, "fullscreen": fs,
            "whitelist": wl_hits}


# ───────────────────────── 动作侧（卸模型） ─────────────────────────

def unload_all_models(base_url=None, timeout=5):
    """把 /api/ps 里所有常驻模型用 keep_alive=0 卸掉。返回卸掉的名字列表。

    keep_alive=0 让 ollama 立刻释放显存/内存；进程本身不杀。
    """
    base = base_url or LOCAL_BASE
    try:
        import requests
    except Exception:
        return []
    unloaded = []
    try:
        ps = requests.get(base + "/api/ps", timeout=timeout).json()
        models = [m.get("name") or m.get("model") for m in ps.get("models", [])]
    except Exception:
        return []
    for name in models:
        if not name:
            continue
        try:
            requests.post(base + "/api/generate", timeout=timeout,
                          json={"model": name, "keep_alive": 0, "prompt": ""})
            unloaded.append(name)
        except Exception:
            continue
    return unloaded


def kill_ollama_process(timeout=3):
    """收掉 ollama 进程树（内存红线触发时用）。返回被杀的 PID 列表。"""
    killed = []
    try:
        import psutil
    except Exception:
        return killed
    for proc in psutil.process_iter(["name", "pid"]):
        try:
            name = (proc.info.get("name") or "").lower()
            if not name.startswith("ollama"):
                continue
            for child in proc.children(recursive=True):
                try:
                    child.terminate()
                    killed.append(child.pid)
                except Exception:
                    continue
            proc.terminate()
            killed.append(proc.info["pid"])
        except Exception:
            continue
    if killed:
        time.sleep(0.3)
        try:
            import psutil as _ps
            _ps.wait_procs(
                [_ps.Process(pid) for pid in killed if _ps.pid_exists(pid)],
                timeout=timeout)
        except Exception:
            pass
    return killed


if __name__ == "__main__":   # 手动自检：只读，不动模型
    import sys
    sd = sys.argv[1] if len(sys.argv) > 1 else None
    g = guard(sd)
    print("内存占用   = %s" % ("%.1f%%" % g["ram_pct"] if g["ram_pct"] is not None else "未知"))
    print("可用显存   = %s" % ("%.2fGB" % g["vram_free_gb"] if g["vram_free_gb"] is not None else "未知"))
    print("前台全屏   = %s" % g["fullscreen"])
    print("白名单命中 = %s" % (g["whitelist"] or "无"))
    print("阈值       = 内存 >= %.0f%% / 显存 <= %.1fGB"
          % (RAM_PCT_CEIL, VRAM_FREE_FLOOR_GB))
    print("判定       = %s" % ("【触发】" + "；".join(g["reasons"]) if g["blocked"] else "未触发"))
    print("硬触发     = %s" % g["hard"])
