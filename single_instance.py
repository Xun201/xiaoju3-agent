# -*- coding: utf-8 -*-
"""#222 双版本互斥锁（2026-11-05 老板批复，正式版/测试版同锁互斥）。

需求：两版本可同机共存，但**同一时刻只能活一个**——绝不出现抢 5003
端口/抢写 agent_state/搞坏 Hindsight 的场景。

三层保险（任一命中即拦截，启动最早期执行——先于任何库加载/数据触碰）：
1. 命名互斥体（Windows 系统级，最硬）：Global\\xiaoju3_single_instance
   ——正式版与测试版抢**同一把锁**（"只能运行其中一个"的语义本体）；
2. 文件锁兜底：instance.lock（进程 PID+版本），互斥体异常态的保险；
3. 5003 端口预探测：前两层过了仍被占=非小橘程序/残留实例，提示换口。

测试态豁免：XIAOJU3_TEST_NO_MUTEX=1（conftest 注入——单测进程互不拦）。
"""

import os

MUTEX_NAME = "Global\\xiaoju3_single_instance"
LOCK_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                        "xiaoju3")
LOCK_FILE = os.path.join(LOCK_DIR, "instance.lock")


def _mutex_acquire():
    """尝试抢命名互斥体。返回 (handle|None, already_owned)。"""
    try:
        import ctypes
        ERROR_ALREADY_EXISTS = 183
        handle = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
        if not handle:
            return None, False
        already = (ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS)
        return handle, already
    except Exception:
        return None, False   # 非 Windows/异常：互斥体层静默放行（文件锁兜底）


def _pid_alive(pid):
    try:
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        h = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
            return code.value == STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    except Exception:
        return False


def _file_lock_check():
    """文件锁层：返回 None（无冲突）或 占用者描述串。"""
    try:
        if not os.path.isfile(LOCK_FILE):
            return None
        import json
        with open(LOCK_FILE, encoding="utf-8") as f:
            info = json.load(f)
        pid = info.get("pid")
        if pid and _pid_alive(pid):
            ver = info.get("version") or "未知版本"
            channel = "测试版" if info.get("test_build") else "正式版"
            return f"{channel} v{ver}（PID {pid}）"
        return None   # 持有者已死=陈锁，不拦
    except Exception:
        return None


def _port_busy(port=5003):
    try:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.5)
        try:
            s.connect(("127.0.0.1", port))
            return True
        finally:
            s.close()
    except Exception:
        return False


def _looks_like_xiaoju3(port=5003):
    """探端口上是不是老版小橘（/api/status 200 且 JSON 带 status 键）。"""
    try:
        import urllib.request
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/status")
        with urllib.request.urlopen(req, timeout=2) as r:
            if r.status != 200:
                return False
            import json
            d = json.loads(r.read().decode(errors="replace") or "{}")
            return isinstance(d, dict) and ("status" in d or "version" in d
                                            or "code" in d)
    except Exception:
        return False


def acquire(test_build=False, version="?", port=5003):
    """启动入口调用。返回 (ok, message)：
    - ok=True：锁已拿到（调用方持有 handle 引用防 GC——本进程生命周期内
      不会释放；模块级 _held 缓存兜底）；
    - ok=False：另一实例在跑（message=人话提示）或端口被占。
    层序语义：层1/层2 是"另一小橘版本"判定（提示关闭）；层3 只在
    **锁全空**时报"端口被其他程序占"——锁有主而端口也占=持有者就是
    5003 上的进程（老版本未接锁的实机场景），此时该报"另一版本"
    而非"端口冲突"（2026-11-05 首测实锤修正）。
    """
    if str(os.environ.get("XIAOJU3_TEST_NO_MUTEX", "0")).strip().lower() \
            in ("1", "true", "on"):
        return True, "测试豁免"
    # 层1：命名互斥体
    handle, already = _mutex_acquire()
    if already:
        holder = _file_lock_check() or "另一版本（可能是未接锁的老版本进程）"
        return False, (f"检测到另一版本正在运行（{holder}），请先关闭后重试。")
    # 层2：文件锁（互斥体异常态兜底——handle 为 None 时才可能拦）
    if handle is None:
        holder = _file_lock_check()
        if holder:
            return False, (f"检测到另一版本正在运行（{holder}），请先关闭后重试。")
    # 层3：端口预探测——只在锁全空（无任何小橘持有）时报端口冲突
    if _port_busy(port):
        holder = _file_lock_check()
        if holder:
            # 锁有主（本进程刚拿的锁不在文件——文件是旧持有者的）：
            # 端口上的就是另一小橘实例
            return False, (f"检测到另一版本正在运行（{holder} 占用端口 "
                           f"{port}），请先关闭后重试。")
        # 探 5003 是否老版小橘（未接锁的存量进程——/api/status 是小橘
        # 特征端点，普通软件不会有）
        if _looks_like_xiaoju3(port):
            return False, ("检测到小橘3号老版本正在运行（端口 "
                           f"{port}，尚未升级互斥锁机制）——请先从托盘"
                           "退出老版本，再启动本程序。")
        _write_lock(test_build, version)   # 真外部程序占口：占锁再报
        return False, (f"端口 {port} 已被其他程序占用——可能是残留实例或"
                       f"其他软件。请排查后重试（或设置 XIAOJU3_DASHBOARD_PORT"
                       f" 换口启动）。")
    _write_lock(test_build, version)
    _held.append(handle)   # 防 GC（handle 关闭=让锁，进程退出自然释放）
    return True, "OK"


_held = []   # 模块级持有（互斥体 handle 生命周期锚）


def _write_lock(test_build, version):
    try:
        os.makedirs(LOCK_DIR, exist_ok=True)
        import json
        with open(LOCK_FILE, "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "version": str(version),
                       "test_build": bool(test_build),
                       "started_at": __import__("time").strftime("%Y-%m-%d %H:%M:%S")},
                      f, ensure_ascii=False)
    except Exception:
        pass   # 锁文件写失败不阻断（互斥体层是主防线）


def release():
    """显式释放（进程正常退出时可调；进程死亡时 OS 自动回收互斥体）。"""
    import ctypes
    for h in _held:
        try:
            if h:
                ctypes.windll.kernel32.ReleaseMutex(h)
                ctypes.windll.kernel32.CloseHandle(h)
        except Exception:
            pass
    _held.clear()
    try:
        if os.path.isfile(LOCK_FILE):
            os.remove(LOCK_FILE)
    except OSError:
        pass
