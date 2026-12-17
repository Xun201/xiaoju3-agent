#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""后台支撑件总灯 v2（2026-12-12 老板定范围，升级自 11-30 单服务版）。

范围（老板原话，不许扩大）：只盯后台支撑件——
  记忆服务 Hindsight 9077（含它的 postgres）/ 知识库 WeKnora 8090 /
  嵌入 Ollama 11434 / 6 个定时任务的上次运行时间与结果 / 托盘自己。
不管：小橘3号主程序、旧控制台 5003、手机配对 8765、DS Bot、Tailscale。

灯色规则（老板原话）：
  全部健康 = 绿；记忆库本身出问题 = 红；记忆没在跑 = 灰；
  记忆正常但其他任一项异常 = 黄。单次探测失败不变色，连续 2 次才变。

与 v1 的关系：记忆服务的启停逻辑（CTRL_BREAK 优雅停、boot 自启、停止旗标）
一字未动照抄 v1（.bak-20261212-trayv1 可回滚）；新增多服务探测层、状态落盘
（_ops\logs\tray_state.json，供面板与外部复核）、灯色变化日志（tray_light.log）。

面板分工：面板进程（venv PySide6，本机 C:\Python314 没装 Qt）只读状态文件，
点「启动」按钮时回调本脚本的一次性动作模式——依赖各归各，零新增安装。

接线规则（老板 12-12「两块橡皮泥」）：attached_to_xiaoju 恒为 False＝托盘独立
跑，面板/菜单里根本不画小橘3号那一行；以后真插进小橘3号才把开关变 True。

用法：
    pythonw hindsight_tray.py            # 正常跑（无窗口托盘）
    python hindsight_tray.py --probe     # 打印一次全部采集参数（JSON，供复核）
    python hindsight_tray.py --status    # 打印一次人话状态
    python hindsight_tray.py --start-kb / --stop-kb / --start-ollama / --start-mem
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import window_pin
except Exception:
    window_pin = None   # 置顶取消是锦上添花，缺模块也不拦托盘退出

# ───────────────────────── 常量 ─────────────────────────
HEALTH_URL = os.environ.get("XIAOJU3_HINDSIGHT_HEALTH", "http://127.0.0.1:9077/health")
BAT_PATH = os.environ.get("XIAOJU3_HINDSIGHT_BAT", r"F:\Hindsight\start.bat")
EXE_NAME = "hindsight-api"
POLL_SECONDS = 3.0
TASK_EVERY_POLLS = 20          # 3 秒 × 20 ≈ 60 秒刷一次定时任务
STOP_GRACE_SECONDS = 8.0
# 防抖默认 2（老板定：连续 2 次失败才变色）。--probe 一次性运行可用
# XJ3_TRAY_DEBOUNCE=1 让单次探测直接呈现最终态——仅测试钩，托盘常驻不受影响。
DEBOUNCE = max(1, int(os.environ.get("XJ3_TRAY_DEBOUNCE", "2")))

KB_DIR = os.environ.get("XJ3_TRAY_KB_DIR", r"F:\Orangepi_number3\_tools\weknora")
KB_EXE = os.path.join(KB_DIR, "WeKnora-lite.exe")
KB_EXE_NAME = "weknora-lite"
KB_URL = os.environ.get("XJ3_TRAY_KB_URL", "http://127.0.0.1:8090/health")
OLLAMA_URL = os.environ.get("XJ3_TRAY_OLLAMA_URL", "http://127.0.0.1:11434/")
OLLAMA_EXE = os.environ.get("XJ3_TRAY_OLLAMA_EXE", r"D:\Programs\Ollama\ollama.exe")

REPO = os.path.dirname(os.path.abspath(__file__))
OPS_LOGS = r"F:\Orangepi_number3\_ops\logs"
STATE_PATH = os.path.join(OPS_LOGS, "tray_state.json")
LIGHT_LOG = os.path.join(OPS_LOGS, "tray_light.log")
CLICK_LOG = os.path.join(OPS_LOGS, "tray_click.log")
VENV_PYW = r"F:\Orangepi_number3\_dev\qt_p0\venv\Scripts\pythonw.exe"
PANEL_SCRIPT = os.path.join(REPO, "tray_panel.py")

ATTACHED_TO_XIAOJU = False     # 老板 12-12：没插进小橘3号＝那一行根本不画

SERVICES = [
    {"key": "mem", "name": "记忆服务", "port": 9077, "url": HEALTH_URL,
     "proc": EXE_NAME, "health_word": "healthy"},
    {"key": "kb", "name": "知识库", "port": 8090, "url": KB_URL,
     "proc": KB_EXE_NAME, "health_word": None},
    {"key": "ollama", "name": "嵌入 Ollama", "port": 11434, "url": OLLAMA_URL,
     "proc": "ollama", "health_word": "Ollama is running"},
]

# 定时任务：cadence_min=预期最大间隔（分钟）；colorable=False 的只展示不参与灯色
TASKS = [
    {"name": "XJ3-Hindsight-Watchdog-5min", "label": "看门狗(5分钟)",
     "cadence_min": 15, "colorable": True},
    {"name": "XJ3-Cleanup-DSH-Snapshots", "label": "清快照(每小时)",
     "cadence_min": 120, "colorable": True},
    {"name": "XJ3-Hindsight-Backup-Daily", "label": "记忆备份(每日)",
     "cadence_min": 1560, "colorable": True},
    {"name": "XJ3-DeliverBackup-Daily", "label": "交付备份(每日)",
     "cadence_min": 1560, "colorable": True},
    {"name": "XJ3-Ollama-Hindsight-Logon", "label": "开机栈(登录)",
     "cadence_min": 0, "colorable": False},
    {"name": "XJ3-TopicSeal-Logon", "label": "话题封存(登录)",
     "cadence_min": 0, "colorable": False},
]

CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
CTRL_BREAK_EVENT = 1

# 采集结果线程间共享（monitor 线程写，菜单线程读；GIL 下赋值原子够用）
SNAP = {"overall": "gray", "services": {}, "tasks": [], "ts": ""}


# ───────────────────────── 记忆服务启停（v1 原样保留） ─────────────────────────

def health_ok(timeout=2.0):
    """记忆服务健康检查是否通过。"""
    try:
        import requests
        r = requests.get(HEALTH_URL, timeout=timeout)
        return r.status_code == 200 and "healthy" in r.text
    except Exception:
        return False


def process_running():
    """hindsight-api 进程是否在（不管健康）。"""
    try:
        import psutil
        for p in psutil.process_iter(["name"]):
            if (p.info["name"] or "").lower().startswith(EXE_NAME):
                return True
    except Exception:
        pass
    return False


def detect_status():
    """返回 'green' / 'red' / 'gray'（v1 兼容，仅记忆服务）。"""
    ok = health_ok()
    if ok:
        return "green"
    if process_running():
        return "red"
    return "gray"


def find_api_pids():
    pids = []
    try:
        import psutil
        for p in psutil.process_iter(["name", "pid"]):
            if (p.info["name"] or "").lower().startswith(EXE_NAME):
                pids.append(p.info["pid"])
    except Exception:
        pass
    return pids


_state = {"proc": None}

STOP_FLAG = os.environ.get(
    "XIAOJU3_HINDSIGHT_STOP_FLAG",
    os.path.join(os.path.dirname(BAT_PATH), "tray_user_stopped.flag"))


def user_stopped():
    return os.path.exists(STOP_FLAG)


def _set_user_stopped(stopped):
    try:
        if stopped:
            with open(STOP_FLAG, "w", encoding="utf-8") as f:
                f.write(str(int(time.time())))
        elif os.path.exists(STOP_FLAG):
            os.remove(STOP_FLAG)
    except Exception:
        pass


def start_service(wait_seconds=40.0):
    """隐藏窗口拉起记忆栈，等健康。返回 (ok, 人话原因)。"""
    if health_ok():
        return True, "服务已经在跑"
    if process_running():
        return False, "进程在但健康检查不过（先点停止再启动）"
    if not os.path.exists(BAT_PATH):
        return False, "启动脚本不存在：%s" % BAT_PATH
    log_dir = os.path.join(os.path.dirname(BAT_PATH), "logs")
    try:
        os.makedirs(log_dir, exist_ok=True)
    except Exception:
        log_dir = os.path.dirname(BAT_PATH)
    log_path = os.path.join(log_dir, "tray_start.log")
    try:
        logf = open(log_path, "ab")
    except Exception:
        logf = subprocess.DEVNULL
    try:
        child_env = os.environ.copy()
        child_env["PYTHONIOENCODING"] = "utf-8"
        child_env["PYTHONUTF8"] = "1"
        proc = subprocess.Popen(
            ["cmd", "/c", BAT_PATH],
            creationflags=CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL, stdout=logf, stderr=logf,
            env=child_env, close_fds=True)
    except Exception as e:
        return False, "拉起失败：%s" % e
    finally:
        try:
            if logf is not subprocess.DEVNULL:
                logf.close()
        except Exception:
            pass
    _state["proc"] = proc
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if health_ok():
            return True, "已启动"
        if proc.poll() is not None and not process_running():
            return False, "启动脚本退出了（看 %s）" % log_path
        time.sleep(0.5)
    return False, "等了 %.0f 秒还没健康，先看看日志" % wait_seconds


def _send_ctrl_break(pid):
    k32 = ctypes.windll.kernel32
    try:
        HANDLER = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)
        k32.SetConsoleCtrlHandler(HANDLER(lambda _sig: True), True)
    except Exception:
        pass
    try:
        k32.FreeConsole()
    except Exception:
        pass
    try:
        if not k32.AttachConsole(ctypes.c_uint(pid)):
            return False
        ok = bool(k32.GenerateConsoleCtrlEvent(CTRL_BREAK_EVENT, pid))
        k32.FreeConsole()
        return ok
    except Exception:
        try:
            k32.FreeConsole()
        except Exception:
            pass
        return False


def stop_service(grace=STOP_GRACE_SECONDS):
    """优雅停止记忆栈：先发 CTRL_BREAK，超时才 terminate。返回 (ok, 人话原因)。"""
    if not process_running() and not health_ok():
        _state["proc"] = None
        return True, "本来就没在跑"
    signaled = False
    for pid in find_api_pids():
        if _send_ctrl_break(pid):
            signaled = True
    proc = _state.get("proc")
    if proc is not None:
        try:
            proc.terminate()
        except Exception:
            pass
    deadline = time.time() + grace
    while time.time() < deadline:
        if not process_running() and not health_ok():
            _state["proc"] = None
            return True, ("已优雅停止" if signaled else "已停止（信号未送达，走终止）")
        time.sleep(0.5)
    try:
        import psutil
        for pid in find_api_pids():
            try:
                p = psutil.Process(pid)
                for child in p.children(recursive=True):
                    try:
                        child.kill()
                    except Exception:
                        pass
                p.kill()
            except Exception:
                pass
    except Exception:
        pass
    time.sleep(1.0)
    if not process_running():
        _state["proc"] = None
        return True, "已强制停止（%ds 内没优雅退出）" % grace
    return False, "停止失败：进程还在"


# ───────────────────────── 多服务探测（v2 新增） ─────────────────────────

def _http_probe(url, timeout=2.0, health_word=None):
    """HTTP 健康探测。返回 (ok, elapsed_ms, 人话 detail)。"""
    t0 = time.perf_counter()
    try:
        import requests
        r = requests.get(url, timeout=timeout)
        ms = int((time.perf_counter() - t0) * 1000)
        ok = (r.status_code == 200
              and (health_word is None or health_word in r.text))
        detail = ("健康 %dms" % ms) if ok else ("HTTP %d %dms" % (r.status_code, ms))
        return ok, ms, detail
    except Exception as e:
        ms = int((time.perf_counter() - t0) * 1000)
        return False, ms, "无响应（%s，%dms）" % (type(e).__name__, ms)


def _proc_up(prefix):
    try:
        import psutil
        for p in psutil.process_iter(["name"]):
            if (p.info["name"] or "").lower().startswith(prefix):
                return True
    except Exception:
        pass
    return False


def _probe_tasks():
    """6 个定时任务的上次运行时间与结果码。powershell 无窗口一次取完。"""
    names = "','".join(t["name"] for t in TASKS)
    cmd = ("$ErrorActionPreference='SilentlyContinue';"
           "foreach($n in @('%s')){"
           "$i=Get-ScheduledTaskInfo -TaskName $n;"
           "if($i){'{0}|{1}|{2}' -f $n,$i.LastRunTime.ToString('yyyy-MM-dd HH:mm'),$i.LastTaskResult}"
           "else{$n+'|MISSING|'}}" % names)
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            creationflags=CREATE_NO_WINDOW, timeout=25,
            capture_output=True, text=True, encoding="utf-8",
            errors="replace").stdout
    except Exception as e:
        return None, "查询失败（%s）" % type(e).__name__
    now = time.time()
    rows = []
    by_name = {}
    for line in (out or "").splitlines():
        parts = line.strip().split("|")
        if len(parts) != 3:
            continue
        by_name[parts[0]] = parts[1], parts[2]
    for t in TASKS:
        info = by_name.get(t["name"])
        if info is None:
            rows.append({"name": t["name"], "label": t["label"], "last": "",
                         "result": "", "ok": False, "text": "任务不存在",
                         "colorable_bad": False})
            continue
        last, result = info
        ok = result in ("0", "267009", "267011")
        if result == "267009":
            rtext = "运行中"
        elif result == "267011":
            rtext = "尚未运行"
        elif result == "0":
            rtext = "正常"
        else:
            rtext = "退出码 %s" % result
        age_min = -1
        if last:
            try:
                lt = time.mktime(time.strptime(last, "%Y-%m-%d %H:%M"))
                age_min = max(0, int((now - lt) / 60.0))
            except Exception:
                pass
        stale = (t["cadence_min"] > 0 and age_min >= 0
                 and age_min > t["cadence_min"])
        if ok and stale:
            rtext += "（超过 %d 分钟没跑了）" % t["cadence_min"]
        colorable_bad = (t["colorable"]
                         and ((not ok) or stale))
        rows.append({"name": t["name"], "label": t["label"], "last": last,
                     "result": result, "ok": ok and not stale,
                     "text": ("上次 %s · %s" % (last or "无记录", rtext)),
                     "colorable_bad": colorable_bad})
    return rows, None


def evaluate(probe_tasks_now=False, deb=None):
    """采一轮全部状态。deb=防抖计数 dict（连续失败次数），传 None 则用临时的。
    返回快照 dict（含 overall 灯色与 reasons）。"""
    if deb is None:
        deb = {}
    services = []
    reasons = []
    svc_class = {}
    for s in SERVICES:
        ok, ms, detail = _http_probe(s["url"], health_word=s["health_word"])
        up = _proc_up(s["proc"])
        if ok:
            deb[s["key"]] = 0
            cls = "ok"
        else:
            deb[s["key"]] = deb.get(s["key"], 0) + 1
            if deb[s["key"]] >= DEBOUNCE:
                cls = "down" if not up else "bad"
            else:
                cls = "pending"       # 防抖中，暂不改色
        if cls == "pending":
            cls = services_last_class.get(s["key"], "ok")
        services_last_class[s["key"]] = cls
        svc_class[s["key"]] = cls
        services.append({"key": s["key"], "name": s["name"], "port": s["port"],
                         "ok": ok, "elapsed_ms": ms, "detail": detail,
                         "process": up, "cls": cls})
    # 知识库行要能看出「能查不能灌」：知识库在、嵌入不在
    by_key = {x["key"]: x for x in services}
    if (svc_class.get("kb") == "ok" and svc_class.get("ollama") != "ok"):
        by_key["kb"]["detail"] = "服务在跑，但嵌入不可用"

    tasks = SNAP.get("tasks") or []
    task_err = None
    if probe_tasks_now:
        tasks, task_err = _probe_tasks()
        if task_err is not None:
            tasks = SNAP.get("tasks") or []
    tasks_bad = [t["label"] for t in tasks if t.get("colorable_bad")]
    if task_err is not None:
        tasks_bad = []            # 查不到时不参与灯色（三态：出错说清原因）

    mem = svc_class.get("mem", "ok")
    if mem == "down":
        overall = "gray"
        reasons = ["记忆服务没在跑"]
    elif mem == "bad":
        overall = "red"
        reasons = ["记忆服务异常（进程在但健康检查不过）"]
    elif tasks_bad:
        overall = "yellow"
        reasons = ["定时任务异常：" + "、".join(tasks_bad)]
    elif svc_class.get("kb") in ("bad", "down"):
        overall = "yellow"
        reasons = ["知识库异常"]
    elif svc_class.get("ollama") in ("bad", "down"):
        overall = "yellow"
        reasons = ["嵌入 Ollama 异常（知识库能查不能灌）"]
    else:
        overall = "green"
        reasons = []

    snap = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "overall": overall, "reasons": reasons,
            "services": services, "tasks": tasks,
            "task_error": task_err,
            "debounce": dict(deb),
            "attached_to_xiaoju": ATTACHED_TO_XIAOJU,
            "tray_py": sys.executable}
    return snap


services_last_class = {}      # 防抖期间沿用上一态（避免闪烁）


def _write_state(snap):
    try:
        os.makedirs(OPS_LOGS, exist_ok=True)
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False)
        os.replace(tmp, STATE_PATH)
    except Exception:
        pass


def _log_light(line):
    try:
        os.makedirs(OPS_LOGS, exist_ok=True)
        with open(LIGHT_LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), line))
    except Exception:
        pass


# ───────────────────────── 知识库 / Ollama 启停（v2 新增） ─────────────────────────

def _kb_pids():
    """知识库进程 PID（按名字找，逐个核对 exe 路径在 KB_DIR 里才算数）。"""
    pids = []
    try:
        import psutil
        for p in psutil.process_iter(["name", "pid", "exe"]):
            if (p.info["name"] or "").lower().startswith(KB_EXE_NAME):
                exe = (p.info["exe"] or "")
                if os.path.normcase(exe) == os.path.normcase(KB_EXE):
                    pids.append(p.info["pid"])
    except Exception:
        pass
    return pids


def kb_start(wait_seconds=40.0):
    """无窗口拉起知识库，等 /health。返回 (ok, 人话原因)。"""
    ok, ms, detail = _http_probe(KB_URL)
    if ok:
        return True, "知识库已经在跑"
    if _kb_pids():
        return False, "进程在但健康检查不过（先停止再启动）"
    if not os.path.exists(KB_EXE):
        return False, "知识库程序不存在：%s" % KB_EXE
    log_path = os.path.join(KB_DIR, "tray_kb_start.log")
    try:
        logf = open(log_path, "ab")
    except Exception:
        logf = subprocess.DEVNULL
    try:
        subprocess.Popen(
            [KB_EXE], cwd=KB_DIR,
            creationflags=CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL, stdout=logf, stderr=logf,
            close_fds=True)
    except Exception as e:
        return False, "拉起失败：%s" % e
    finally:
        try:
            if logf is not subprocess.DEVNULL:
                logf.close()
        except Exception:
            pass
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        ok, _ms, _d = _http_probe(KB_URL)
        if ok:
            return True, "已启动"
        time.sleep(0.5)
    return False, "等了 %.0f 秒还没健康（看 %s）" % (wait_seconds, log_path)


def kb_stop(grace=8.0):
    """停知识库：按 PID（已核对路径在 KB_DIR）terminate，超时才 kill。"""
    pids = _kb_pids()
    if not pids:
        return True, "本来就没在跑"
    try:
        import psutil
        procs = [psutil.Process(pid) for pid in pids]
        for p in procs:
            try:
                p.terminate()
            except Exception:
                pass
        deadline = time.time() + grace
        while time.time() < deadline:
            if not _kb_pids():
                return True, "已停止"
            time.sleep(0.5)
        for p in procs:
            try:
                p.kill()
            except Exception:
                pass
        time.sleep(1.0)
        if not _kb_pids():
            return True, "已强制停止"
    except Exception as e:
        return False, "停止失败：%s" % e
    return False, "停止失败：进程还在"


def ollama_start(wait_seconds=30.0):
    ok, _ms, _d = _http_probe(OLLAMA_URL, health_word="Ollama is running")
    if ok:
        return True, "Ollama 已经在跑"
    if not os.path.exists(OLLAMA_EXE):
        return False, "ollama.exe 不存在：%s" % OLLAMA_EXE
    log_path = os.path.join(OPS_LOGS, "tray_ollama_start.log")
    try:
        logf = open(log_path, "ab")
    except Exception:
        logf = subprocess.DEVNULL
    try:
        subprocess.Popen(
            [OLLAMA_EXE, "serve"],
            creationflags=CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL, stdout=logf, stderr=logf,
            close_fds=True)
    except Exception as e:
        return False, "拉起失败：%s" % e
    finally:
        try:
            if logf is not subprocess.DEVNULL:
                logf.close()
        except Exception:
            pass
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        ok, _ms, _d = _http_probe(OLLAMA_URL, health_word="Ollama is running")
        if ok:
            return True, "已启动"
        time.sleep(0.5)
    return False, "等了 %.0f 秒还没响应（看 %s）" % (wait_seconds, log_path)


# ───────────────────────── 托盘（菜单＋灯＋监测线程） ─────────────────────────

_PANEL_EXE_BAD = ("powershell", "cmd", "pwsh", "conhost", "dwm")


def panel_process_matches(name, cmdline, script_norm=None):
    """面板进程判定（纯函数，2026-12-17 修「点不开」误判）：
    只认 ①可执行文件名是 python/pythonw（任意解释器，含 venv）；
    ②命令行里存在一段【规范化后恰等于 tray_panel.py 绝对路径】的脚本参数；
    排除 powershell/cmd/pwsh 与带 -c/-Command/-m 的调用。
    cmdline 兼容两种形态：列表（psutil）或整串（CIM 兜底）。
    （旧版用「命令行整串含 tray_panel.py」误把编辑器/测试命令当面板——实锤。）"""
    name = (name or "").lower()
    if not (name.startswith("python") or name.startswith("py")):
        return False
    if name.startswith(_PANEL_EXE_BAD):
        return False
    if isinstance(cmdline, str):
        toks = cmdline.replace('"', " ").lower().split()
    else:
        toks = [str(x).lower() for x in (cmdline or [])]
    if any(x.strip() in ("-c", "-command", "-m") for x in toks[:3]):
        return False
    if script_norm is None:
        script_norm = os.path.normcase(os.path.normpath(PANEL_SCRIPT))
    for x in toks:
        if x and os.path.normcase(os.path.normpath(x)) == script_norm:
            return True
    return False


def find_panel_window(pid):
    """按 PID 找面板的可见主窗（标题=后台支撑件状态）。返回 hwnd 或 None。"""
    import ctypes.wintypes as wt
    u = ctypes.windll.user32
    out = []

    EWCB = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(h, _l):
        p = wt.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if int(p.value) == int(pid) and u.IsWindowVisible(h):
            buf = ctypes.create_unicode_buffer(128)
            u.GetWindowTextW(h, buf, 128)
            if "后台支撑件状态" in buf.value:
                out.append(int(h))
        return True

    u.EnumWindows(EWCB(cb), 0)
    return out[0] if out else None


def _panel_processes_fallback():
    """psutil 不可用时的兜底（venv 等场景）：PowerShell CIM 一次取回
    python 系进程的 (pid, name, cmdline)。绝不静默返回空。"""
    cmd = ("Get-CimInstance Win32_Process "
           "-Filter \"Name LIKE 'python%'\" | "
           "Select-Object ProcessId,Name,CommandLine | "
           "ConvertTo-Json -Compress")
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command", cmd],
        creationflags=CREATE_NO_WINDOW, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=15).stdout
    data = json.loads(out or "[]")
    if isinstance(data, dict):
        data = [data]
    return [(int(d["ProcessId"]), d.get("Name") or "",
             d.get("CommandLine") or "") for d in data]


def find_panel_process():
    """找真面板进程。返回 (匹配 pid 列表, 可见面板 hwnd 或 None)。
    venv 的 pythonw 是跳板：真面板窗口常在另一个解释器 pid 名下
    （实锤 32320 启动器 vs 4344 真身），所以要收全部匹配 pid 再按组找窗。"""
    script_norm = os.path.normcase(os.path.normpath(PANEL_SCRIPT))
    pids = []
    try:
        import psutil
        for p in psutil.process_iter(["pid", "name", "cmdline"]):
            if panel_process_matches(p.info.get("name"),
                                     p.info.get("cmdline"), script_norm):
                pids.append(int(p.info["pid"]))
    except ImportError:
        try:
            procs = _panel_processes_fallback()
        except Exception:
            procs = []
        for pid, name, cl in procs:
            if panel_process_matches(name, cl, script_norm):
                pids.append(pid)
    hwnd = None
    for pid in pids:
        hwnd = find_panel_window(pid)
        if hwnd:
            break
    return pids, hwnd

def _icon_image(color):
    """画彩色圆点状态灯（32×32）。绿/黄/红/灰。"""
    from PIL import Image, ImageDraw
    palette = {"green": (34, 197, 94, 255),
               "yellow": (234, 179, 8, 255),
               "red": (239, 68, 68, 255),
               "gray": (156, 163, 175, 255)}
    img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((3, 3, 29, 29), fill=palette.get(color, palette["gray"]))
    return img


_OVERALL_TEXT = {"green": "后台全部正常",
                 "yellow": "有支撑件异常（点开看哪一行）",
                 "red": "记忆服务异常",
                 "gray": "记忆服务没在跑"}


def run_tray():
    import pystray

    # ── 点击链日志：类级包一层 pystray 的消息处理（左右键都留痕，逻辑零改动）。
    #    必须在 Icon 实例化之前打补丁（每实例的消息表在 __init__ 绑定方法）。
    try:
        import pystray._win32 as _pw
        _orig_notify = _pw.Icon._on_notify

        def _logged_notify(self_, wparam, lparam):
            try:
                if lparam == 0x0202:      # WM_LBUTTONUP
                    _click_log("mouse WM_LBUTTONUP -> default-item path")
                elif lparam == 0x0205:    # WM_RBUTTONUP
                    _click_log("mouse WM_RBUTTONUP -> native menu (unchanged)")
            except Exception:
                pass
            return _orig_notify(self_, wparam, lparam)

        _pw.Icon._on_notify = _logged_notify
        _click_log("startup: click logger installed, pid=%d" % os.getpid())
        _click_log("startup: menu default item = 状态面板… -> on_panel (default=True)")
    except Exception:
        _click_log("click logger install FAILED", exc=True)

    deb = {}
    state = {"overall": None}
    icon_holder = {}
    poll_no = {"n": 0}

    def apply_overall(snap):
        o = snap["overall"]
        if o != state["overall"]:
            prev = state["overall"]
            state["overall"] = o
            try:
                icon_holder["icon"].icon = _icon_image(o)
                icon_holder["icon"].title = "后台支撑件：%s" % _OVERALL_TEXT[o]
                icon_holder["icon"].update_menu()
            except Exception:
                pass
            _log_light("灯色 %s -> %s（%s）"
                       % (prev or "初装", o, "；".join(snap.get("reasons") or [])
                          or "全部正常"))

    def refresh():
        poll_no["n"] += 1
        do_tasks = (poll_no["n"] % TASK_EVERY_POLLS == 1)
        snap = evaluate(probe_tasks_now=do_tasks, deb=deb)
        SNAP.clear()
        SNAP.update(snap)
        _write_state(snap)   # 每轮都写：面板与外部复核读到的永远是 ≤3 秒的新数据
        apply_overall(snap)

    def monitor():
        while True:
            try:
                refresh()
            except Exception:
                pass
            time.sleep(POLL_SECONDS)

    def svc_line(key):
        for x in SNAP.get("services") or []:
            if x.get("key") == key:
                mark = {"ok": "正常", "bad": "异常", "down": "未启动",
                        "pending": "探测中"}.get(x.get("cls", "pending"), "探测中")
                return "%s：%s（%s）" % (x["name"], mark, x.get("detail", ""))
        return "探测中…"

    def menu_mem(item=None):
        return svc_line("mem")

    def menu_kb(item=None):
        return svc_line("kb")

    def menu_ollama(item=None):
        return svc_line("ollama")

    def menu_tasks(item=None):
        tasks = SNAP.get("tasks") or []
        if SNAP.get("task_error"):
            return "定时任务：查不到（%s）" % SNAP["task_error"]
        if not tasks:
            return "定时任务：还没查过（约 1 分钟后出数）"
        bad = [t for t in tasks if t.get("colorable_bad")]
        if bad:
            return "定时任务：%d/%d 异常（%s）" % (
                len(bad), len(tasks), "、".join(t["label"] for t in bad))
        return "定时任务：%d/%d 正常" % (len(tasks), len(tasks))

    def menu_overall(item=None):
        return "后台支撑件：%s" % _OVERALL_TEXT.get(SNAP.get("overall", "gray"), "…")

    def on_start_mem(icon, item):
        _set_user_stopped(False)
        ok, msg = start_service()
        _log_light("菜单·启动记忆服务：%s" % msg)
        refresh()

    def on_stop_mem(icon, item):
        _set_user_stopped(True)
        ok, msg = stop_service()
        _log_light("菜单·停止记忆服务：%s" % msg)
        refresh()

    def on_health(icon, item):
        import webbrowser
        try:
            webbrowser.open(HEALTH_URL)
        except Exception:
            pass

    def on_start_kb(icon, item):
        ok, msg = kb_start()
        _log_light("菜单·启动知识库：%s" % msg)
        refresh()

    def on_stop_kb(icon, item):
        ok, msg = kb_stop()
        _log_light("菜单·停止知识库：%s" % msg)
        refresh()

    _panel_lock = {"pids": []}

    def on_panel(icon, item):
        _click_log("on_panel entered")
        pids, hwnd = find_panel_process()
        if pids:
            _click_log("panel alive pids=%s hwnd=%s" % (pids, hwnd))
            if hwnd:
                try:
                    u = ctypes.windll.user32
                    if u.IsIconic(ctypes.c_void_p(hwnd)):
                        u.ShowWindow(ctypes.c_void_p(hwnd), 9)   # SW_RESTORE
                    if not u.SetForegroundWindow(ctypes.c_void_p(hwnd)):
                        # 前台锁被拒：ALT 脉冲解锁再试一次
                        u.keybd_event(0x12, 0, 0, 0)
                        u.keybd_event(0x12, 0, 2, 0)
                        u.SetForegroundWindow(ctypes.c_void_p(hwnd))
                    _click_log("panel window brought to front hwnd=%s" % hwnd)
                except Exception:
                    _click_log("bring-to-front failed", exc=True)
                return
            _click_log("panel alive but window gone (pids=%s) -> kill all and respawn"
                       % pids)
            for pid in pids:
                try:
                    import psutil
                    psutil.Process(pid).kill()
                except Exception:
                    pass
            time.sleep(0.5)
        pyw = VENV_PYW if os.path.exists(VENV_PYW) else sys.executable
        try:
            subprocess.Popen([pyw, PANEL_SCRIPT], cwd=REPO,
                             creationflags=CREATE_NO_WINDOW, close_fds=True)
            _click_log("panel spawned interpreter=%s script=%s" % (pyw, PANEL_SCRIPT))
        except Exception:
            _click_log("panel spawn FAILED", exc=True)

    def on_quit(icon, item):
        # 老板令：退出即停服（与 v1 一致）；自愈看门狗尊重本次退出（写旗标）
        try:
            with open(os.path.join(OPS_LOGS, "tray_user_quit.flag"), "w",
                      encoding="utf-8") as f:
                f.write(str(int(time.time())))
        except Exception:
            pass
        try:
            if window_pin is not None:
                n = window_pin.unpin_all()
                _click_log("退出：取消置顶 %d 个窗口" % n)
        except Exception:
            _click_log("退出：取消置顶失败", exc=True)
        stop_service()
        icon.stop()

    items = [
        pystray.MenuItem(menu_overall, None, enabled=False),
        pystray.MenuItem(menu_mem, None, enabled=False),
        pystray.MenuItem(menu_kb, None, enabled=False),
        pystray.MenuItem(menu_ollama, None, enabled=False),
        pystray.MenuItem(menu_tasks, None, enabled=False),
    ]
    if ATTACHED_TO_XIAOJU:
        # 接线开关（老板 12-12）：插进小橘3号才画这一行，现在恒不画
        items.append(pystray.MenuItem("小橘3号：（未接线）", None, enabled=False))
    items += [
        pystray.Menu.SEPARATOR,
        # 老板 12-13 手绘图：左键单击灯＝直接弹面板（default 项即左键动作）
        pystray.MenuItem("状态面板…", on_panel, default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("启动记忆服务", on_start_mem),
        pystray.MenuItem("停止记忆服务", on_stop_mem),
        pystray.MenuItem("打开健康页", on_health),
        pystray.MenuItem("启动知识库", on_start_kb),
        pystray.MenuItem("停止知识库", on_stop_kb),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出（并停服）", on_quit),
    ]
    menu = pystray.Menu(*items)

    first = evaluate(probe_tasks_now=True, deb=deb)
    SNAP.clear()
    SNAP.update(first)
    state["overall"] = first["overall"]
    _write_state(first)
    icon = pystray.Icon("xj3-services", _icon_image(first["overall"]),
                        "后台支撑件：%s" % _OVERALL_TEXT[first["overall"]], menu)
    icon_holder["icon"] = icon
    threading.Thread(target=monitor, daemon=True,
                     name="services-status").start()

    def boot():
        """开机自启记忆服务（v1 原样）：没跑且用户没主动停过 → 拉起。"""
        time.sleep(1.0)
        try:
            if user_stopped():
                return
            if not health_ok():
                ok, msg = start_service()
                _log_light("开机拉起记忆服务：%s" % msg)
                refresh()
        except Exception:
            pass

    threading.Thread(target=boot, daemon=True, name="hindsight-boot").start()
    icon.run()


def ollama_stop(grace=6.0):
    """停 Ollama（面板开关用）：按名字＋exe 路径前缀核对，terminate 超时才 kill。"""
    pids = []
    try:
        import psutil
        base = os.path.normcase(os.path.dirname(OLLAMA_EXE))
        for p in psutil.process_iter(["name", "pid", "exe"]):
            if (p.info["name"] or "").lower().startswith("ollama"):
                exe = os.path.normcase(p.info["exe"] or "")
                if exe.startswith(base):
                    pids.append(p.info["pid"])
    except Exception:
        pass
    if not pids:
        return True, "本来就没在跑"
    try:
        import psutil
        procs = [psutil.Process(pid) for pid in pids]
        for p in procs:
            try:
                p.terminate()
            except Exception:
                pass
        deadline = time.time() + grace
        while time.time() < deadline:
            alive = [x for x in pids if _proc_up("ollama")] and pids
            if not _proc_up("ollama"):
                return True, "已停止"
            time.sleep(0.5)
        for p in procs:
            try:
                p.kill()
            except Exception:
                pass
        time.sleep(1.0)
        if not _proc_up("ollama"):
            return True, "已强制停止"
    except Exception as e:
        return False, "停止失败：%s" % e
    return False, "停止失败：进程还在"


def _click_log(msg, exc=False):
    """点击链专用日志：每行落盘，异常带全 traceback，绝不静默吞。"""
    try:
        os.makedirs(OPS_LOGS, exist_ok=True)
        with open(CLICK_LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
            if exc:
                import traceback
                f.write(traceback.format_exc())
    except Exception:
        pass


def _snap_text(snap):
    lines = ["后台支撑件：%s" % _OVERALL_TEXT.get(snap["overall"], "…")]
    for x in snap["services"]:
        mark = {"ok": "正常", "bad": "异常", "down": "未启动",
                "pending": "探测中"}.get(x["cls"], x["cls"])
        lines.append("  %s(%d)：%s · %s" % (x["name"], x["port"], mark,
                                            x["detail"]))
    if snap.get("task_error"):
        lines.append("  定时任务：查不到（%s）" % snap["task_error"])
    elif snap["tasks"]:
        for t in snap["tasks"]:
            bad = "  [异常] " if t.get("colorable_bad") else "  "
            lines.append("%s%s：%s" % (bad, t["label"], t["text"]))
    if snap.get("reasons"):
        lines.append("原因：" + "；".join(snap["reasons"]))
    return "\n".join(lines)


def main():
    args = sys.argv[1:]
    if "--probe" in args:
        deb = {}
        snap = evaluate(probe_tasks_now=True, deb=deb)
        print(json.dumps(snap, ensure_ascii=False, indent=1))
        return 0
    if "--status" in args:
        print(_snap_text(evaluate(probe_tasks_now=True)))
        return 0
    actions = {
        "--start-kb": kb_start,
        "--stop-kb": kb_stop,
        "--start-ollama": ollama_start,
        "--stop-ollama": ollama_stop,
        "--start-mem": start_service,
        "--stop-mem": stop_service,
    }
    for a, fn in actions.items():
        if a in args:
            ok, msg = fn()
            print(json.dumps({"action": a, "ok": ok, "msg": msg},
                             ensure_ascii=False))
            return 0 if ok else 1
    try:
        run_tray()
    except Exception as e:
        _log_light("托盘启动失败：%s" % e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
