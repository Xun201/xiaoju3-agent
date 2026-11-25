"""退出原因埋点：记录小橘是谁让它退的、退得干不干净。

三个文件（都落在 agent_state 下，不进包、不上传、不含隐私内容）：
  .exit_trace.<role>.json   本次会话开始信息 + 上一次退出记录
  .alive_heartbeat.<role>   心跳时间戳，5 秒一刷（用文件 mtime 判断"死在哪一刻"）
  agent_events.jsonl        结构化事件（category=system，action=exit_trace / unclean_exit）

用法（launcher 入口）：
    import exit_trace
    exit_trace.start_session("desktop")     # 启动即调用，内部会检测上次是否异常退出
    exit_trace.install_handlers()           # atexit + SIGINT/SIGTERM/SIGBREAK
    ... exit_trace.log_exit("quit_app:full_exit", "托盘退出")  # 每条退出路径各调一次

判活口径：
  - 有 exit 记录 = 干净退出，reason 说明是谁干的；
  - 只有 session 没有 exit = 上次没走完退出流程（被强杀/崩溃/断电），
    启动时会写一条 unclean_exit 事件，并用心跳文件的时间点作为死亡时刻。
"""
from __future__ import annotations

import atexit
import json
import os
import sys
import threading
import time

HEARTBEAT_SEC = 5.0
TRACE_TMPL = ".exit_trace.%s.json"
HEARTBEAT_TMPL = ".alive_heartbeat.%s"
EVENTS_NAME = "agent_events.jsonl"

_lock = threading.Lock()
_session = {}
_role = "desktop"
_hb_thread = None
_hb_stop = threading.Event()
_exit_logged = False


def _state_dir():
    """agent_state 目录：优先用 xiaoju3 的单一事实源（与落旗标同源）。"""
    try:
        from xiaoju3 import AGENT_STATE_DIR
        return AGENT_STATE_DIR
    except Exception:
        return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "agent_state")


def _trace_path():
    return os.path.join(_state_dir(), TRACE_TMPL % _role)


def _heartbeat_path():
    return os.path.join(_state_dir(), HEARTBEAT_TMPL % _role)


def _events_path():
    return os.path.join(_state_dir(), EVENTS_NAME)


def _read_trace():
    try:
        with open(_trace_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_trace(data):
    path = _trace_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except Exception:
        return False


def _append_event(action, details):
    """写一行结构化事件（与 agent_events.jsonl 既有格式一致）。"""
    rec = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "level": "info",
        "category": "system",
        "action": action,
        "target": "xiaoju3",
        "result": None,
        "details": details or {},
    }
    try:
        os.makedirs(os.path.dirname(_events_path()), exist_ok=True)
        with open(_events_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _heartbeat_age():
    """上一次心跳距今秒数；无心跳文件返回 None。"""
    try:
        return time.time() - os.path.getmtime(_heartbeat_path())
    except Exception:
        return None


def _beat_once():
    try:
        path = _heartbeat_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("%.3f" % time.time())
    except Exception:
        pass


def _beat_loop():
    while not _hb_stop.wait(HEARTBEAT_SEC):
        _beat_once()


def start_session(role="desktop", out=None):
    """标记本次启动，并检测上一次是否异常退出。返回上次退出信息 dict。"""
    global _session, _hb_thread, _role
    _role = str(role or "desktop")
    say = out or (lambda msg: None)
    prev = _read_trace()

    prev_session = prev.get("session") or {}
    prev_exit = prev.get("exit")
    if prev_session and not prev_exit:
        # 上次只有开始没有结束 = 未走完退出流程
        age = _heartbeat_age()
        beat_at = None
        if age is not None:
            beat_at = time.strftime("%Y-%m-%d %H:%M:%S",
                                    time.localtime(time.time() - age))
        details = {
            "started_at": prev_session.get("started_at"),
            "pid": prev_session.get("pid"),
            "last_heartbeat": beat_at,
            "silent_seconds": round(age, 1) if age is not None else None,
            "role": prev_session.get("role"),
        }
        _append_event("unclean_exit", details)
        say("警告：上次是异常退出（没有走完退出流程），最后心跳 %s"
            % (beat_at or "未知"))
        start_prev = dict(prev_session)
        start_prev["unclean"] = True
    else:
        start_prev = dict(prev_session) if prev_session else {}
        if prev_session and prev_exit:
            start_prev["unclean"] = False
            start_prev["last_reason"] = prev_exit.get("reason")

    now = time.time()
    with _lock:
        _session = {
            "role": role,
            "pid": os.getpid(),
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
            "started_ts": now,
        }
        _write_trace({"session": dict(_session), "exit": None})

    _beat_once()
    if _hb_thread is None or not _hb_thread.is_alive():
        _hb_stop.clear()
        _hb_thread = threading.Thread(target=_beat_loop, daemon=True,
                                      name="exit-trace-heartbeat")
        _hb_thread.start()
    return start_prev


def log_exit(reason, detail=""):
    """记一笔干净退出。多条路径重复调用只认第一次（先到先得）。"""
    global _exit_logged
    with _lock:
        if _exit_logged:
            return False
        _exit_logged = True
    try:
        now = time.time()
        started = float(_session.get("started_ts") or now)
        rec = {
            "reason": str(reason),
            "detail": str(detail),
            "at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
            "at_ts": now,
            "uptime_seconds": round(now - started, 1),
            "pid": os.getpid(),
            "role": _session.get("role"),
        }
        data = _read_trace()
        # 只认会话持有者本人的退出：同一个 exe 会短暂起辅助进程并调用
        # start_session，它们的 atexit 不能把还活着的窗口进程记成"干净退出"。
        owner = (data.get("session") or {}).get("pid")
        if owner and int(owner) != os.getpid():
            _append_event("exit_trace_stale", {"reason": str(reason),
                                               "pid": os.getpid(),
                                               "owner_pid": owner})
            return False
        data["exit"] = rec
        if not data.get("session") and _session:
            data["session"] = dict(_session)
        _write_trace(data)
        _append_event("exit_trace", rec)
    except Exception:
        pass
    return True


def _on_uncaught(exc_type, exc_value, exc_tb):
    try:
        import traceback
        tb = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))[-1500:]
        log_exit("uncaught_exception", "%s: %s" % (getattr(exc_type, "__name__", "?"),
                                                   str(exc_value)[:300]) + "\n" + tb)
    except Exception:
        pass


def install_handlers():
    """装退出兜底：atexit（正常结束）、SIGINT/SIGTERM/SIGBREAK（被要求退）。"""
    atexit.register(lambda: log_exit("atexit", "进程正常结束"))
    try:
        sys.excepthook = _on_uncaught
    except Exception:
        pass
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(__import__("signal"), name, None)
        if sig is None:
            continue
        try:
            def _h(signum, frame, _name=name):
                log_exit("signal:%s" % _name, "收到系统信号")
                raise SystemExit(0)
            __import__("signal").signal(sig, _h)
        except Exception:
            pass


def last_record(role=None, out=None):
    """给控制台/运维读的退出台账（只读）。"""
    global _role
    if role:
        _role = str(role)
    data = _read_trace()
    age = _heartbeat_age()
    return {
        "session": data.get("session") or {},
        "exit": data.get("exit") or {},
        "heartbeat_age_seconds": round(age, 1) if age is not None else None,
    }
