# -*- coding: utf-8 -*-
"""bge_service_client.py · bge 嵌入微服务客户端（A 案，2026-12-02）。

给 brainstorm / doc_ingest 共用的嵌入通道：
- ensure_service()：health 探测 → 没有就「发现 Hindsight venv python」并按需
  拉起 bge_embed_service.py（CREATE_NO_WINDOW，不弹黑框）；单次启动最长约 32s。
- embed_batch(texts)：批量向量；任何一步失败返回 None 并**显式打印原因**，
  调用方回退关键词筛——绝不静默、绝不编造。
- 路径发现顺序（卡点3）：环境变量 XIAOJU3_HINDSIGHT_HOME / HINDSIGHT_HOME
  → 注册表 Uninstall 扫 Hindsight → 常见安装位（多盘符）→ 放弃并回退。
- 生命周期（卡点2）：服务闲置 5 分钟自退；同端口二次拉起=单实例锁；
  本进程退出时 atexit 尽力 /shutdown（不留常驻内存）。
零新增第三方依赖（纯 stdlib）。
"""
import atexit
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

# env 一律调用期读取（2026-12-02 秘书复核打回修正）：导入期一次性求值会让
# 测试的 patch.dict 失效——只要先跑过一次 AUTOLAUNCH=1 的用例，后面的用例
# 就永远关不掉拉起（顺序依赖坑，实测复现）。PORT/AUTOLAUNCH/超时全部现读。
_CREATE_NO_WINDOW = 0x08000000


def _port():
    return int(os.environ.get("XIAOJU3_BGE_SERVICE_PORT", "29765"))


def _base():
    return "http://127.0.0.1:%d" % _port()


def _autolaunch():
    return os.environ.get("XIAOJU3_BGE_SERVICE_AUTOLAUNCH", "1") != "0"


def _startup_timeout():
    return float(os.environ.get("XIAOJU3_BGE_SERVICE_STARTUP_TIMEOUT", "32"))

_lock = threading.Lock()
_proc = None            # 本进程拉起的服务句柄
_venv_python_cache = None   # (path|None, reason)


def _script_path():
    """服务脚本落盘路径：dev=模块同目录；冻结=_MEIPASS（spec datas 保证在）。"""
    if getattr(sys, "frozen", False):
        return os.path.join(sys._MEIPASS, "bge_embed_service.py")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "bge_embed_service.py")


def _log_path():
    """服务日志：env 优先；否则程序数据根（dev=仓库根/冻结=exe 同级），
    绝不写 C 盘。"""
    env = os.environ.get("XIAOJU3_BGE_SERVICE_LOG")
    if env:
        return env
    if getattr(sys, "frozen", False):
        base = os.path.dirname(os.path.abspath(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    d = os.path.join(base, "xiaoju3_data")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        d = base
    return os.path.join(d, "bge_service.log")


def _reg_candidates():
    """注册表 Uninstall 扫 Hindsight（键名/InstallLocation/DisplayIcon/
    UninstallString 任一含 'hindsight' 即收集其目录与上级）。"""
    out = []
    try:
        import winreg
    except Exception:
        return out
    roots = [(winreg.HKEY_LOCAL_MACHINE,
              r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_LOCAL_MACHINE,
              r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_CURRENT_USER,
              r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
    for hive, path in roots:
        try:
            k = winreg.OpenKey(hive, path)
        except OSError:
            continue
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(k, i)
                i += 1
            except OSError:
                break
            try:
                sk = winreg.OpenKey(k, sub)
            except OSError:
                continue
            vals = []
            for name in ("InstallLocation", "DisplayIcon", "UninstallString"):
                try:
                    v, _ = winreg.QueryValueEx(sk, name)   # 纯 winreg 返回 (值, 类型) 二元组
                    if v:
                        vals.append(str(v))
                except Exception:   # 注册表奇形怪状不许打断回退链（卡点3 纪律）
                    pass
            hit = any("hindsight" in (sub + " " + " ".join(vals)).lower()
                      for _ in [0])
            if hit:
                for v in vals:
                    d = v.split(".exe")[0] if ".exe" in v.lower() else v
                    d = os.path.dirname(d) if os.path.splitext(d)[1] else d
                    if d and os.path.isdir(d):
                        out.append(d)
                        up = os.path.dirname(d)
                        if os.path.isdir(up):
                            out.append(up)
            try:
                winreg.CloseKey(sk)
            except OSError:
                pass
        try:
            winreg.CloseKey(k)
        except OSError:
            pass
    return out


def discover_venv_python():
    """发现 Hindsight venv python。返回 (path|None, reason)。
    卡点3 口径：env → 注册表 → 常见位；找不到必须给出人话原因（回退方打印）。"""
    global _venv_python_cache
    if _venv_python_cache is not None:
        return _venv_python_cache
    tried = []

    def _check(home):
        p = os.path.join(home, "venv", "Scripts", "python.exe")
        tried.append(p)
        return p if os.path.isfile(p) else None

    found = None
    for var in ("XIAOJU3_HINDSIGHT_HOME", "HINDSIGHT_HOME"):
        home = os.environ.get(var)
        if home:
            found = _check(home)
            if found:
                break
    if not found:
        for d in _reg_candidates():
            found = _check(d)
            if found:
                break
    if not found:
        homes = ["%s:\\Hindsight" % drv for drv in ("F", "D", "E", "C")]
        for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(var)
            if base:
                homes.append(os.path.join(base, "Hindsight"))
        for home in homes:
            found = _check(home)
            if found:
                break
    reason = ("" if found else
              "未发现 Hindsight venv（试过 env XIAOJU3_HINDSIGHT_HOME/HINDSIGHT_HOME"
              "、注册表 Uninstall、常见安装位），语义筛回退关键词")
    _venv_python_cache = (found, reason)
    return _venv_python_cache


def _health(timeout=1.2):
    try:
        req = urllib.request.Request(_base() + "/health")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        if isinstance(data, dict) and data.get("ok"):
            return data
    except Exception:
        pass
    return None


def _log_tail(path, lines=2):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return " | ".join(f.read().strip().splitlines()[-lines:])
    except Exception:
        return ""


def ensure_service(timeout=None):
    """确保服务可用，返回 BASE url；失败返回 None（原因已打印）。"""
    with _lock:
        return _ensure_locked(timeout)


def _ensure_locked(timeout=None):
    timeout = timeout or _startup_timeout()
    h = _health()
    if h:
        return _base()
    if not _autolaunch():
        return None   # 测试/显式禁用：安静返回（原因由调用方打印）
    py, reason = discover_venv_python()
    if not py:
        print("[bge] %s" % reason, flush=True)
        return None
    script = _script_path()
    if not os.path.isfile(script):
        print("[bge] 服务脚本缺失：%s（打包 spec datas 漏收？），回退关键词筛"
              % script, flush=True)
        return None
    global _proc
    if _proc is not None and _proc.poll() is None:
        # 上一次拉起还在启动中：继续等同一个进程
        deadline = time.time() + timeout
        while time.time() < deadline:
            h = _health()
            if h:
                return _base()
            time.sleep(0.6)
        return None
    log = _log_path()
    try:
        fh = open(log, "a", encoding="utf-8")
        _proc = subprocess.Popen(
            [py, "-X", "utf8", script, "--port", str(_port())],
            stdout=fh, stderr=subprocess.STDOUT,
            creationflags=_CREATE_NO_WINDOW)
    except Exception as e:
        print("[bge] 服务拉起失败（%s），回退关键词筛（原因：%s: %s）"
              % (py, type(e).__name__, e), flush=True)
        return None
    deadline = time.time() + timeout
    while time.time() < deadline:
        h = _health()
        if h:
            print("[bge] 服务就绪 127.0.0.1:%d（pid=%s dim=%s 启动%.1fs）"
                  % (_port(), h.get("pid"), h.get("dim"),
                     time.time() - (deadline - timeout)), flush=True)
            return _base()
        if _proc.poll() is not None:
            break   # 服务进程已退出（如端口被占/模型缺失）：别傻等
        time.sleep(0.6)
    print("[bge] 服务启动未就绪（%.0fs 超时），回退关键词筛；日志末行：%s"
          % (timeout, _log_tail(log)), flush=True)
    return None


def embed_batch(texts):
    """批量嵌入。成功返回 [[float]*dim, ...]；失败返回 None（原因已打印）。"""
    items = [str(t)[:8000] for t in texts][:256]
    if not items:
        return None
    base = ensure_service()
    if not base:
        if _autolaunch():
            return None   # ensure 已打印原因
        print("[bge] 嵌入服务不可达（127.0.0.1:%d，autolaunch=off），"
              "回退关键词筛" % _port(), flush=True)
        return None
    timeout = 12.0 + 0.05 * len(items)
    try:
        req = urllib.request.Request(
            base + "/embed",
            data=json.dumps({"texts": items}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print("[bge] 嵌入请求失败（%s: %s），回退关键词筛"
              % (type(e).__name__, e), flush=True)
        return None
    embs = data.get("embeddings")
    if (not isinstance(embs, list) or len(embs) != len(items)
            or not all(isinstance(v, list) and v for v in embs)):
        print("[bge] 嵌入返回形态不符（期望 %d 条），回退关键词筛"
              % len(items), flush=True)
        return None
    return embs


def stop_service():
    """尽力关停服务（本进程退出钩子；测试也用它清理）。"""
    try:
        req = urllib.request.Request(_base() + "/shutdown", data=b"",
                                     method="POST")
        urllib.request.urlopen(req, timeout=1.5).read()
    except Exception:
        pass
    global _proc
    if _proc is not None and _proc.poll() is None:
        try:
            _proc.wait(timeout=5)
        except Exception:
            try:
                _proc.kill()
            except Exception:
                pass


atexit.register(stop_service)
