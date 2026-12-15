# -*- coding: utf-8 -*-
"""archive_scheduler —— 归档/备份调度器（批T18，2026-12-07）。

用户可设每日执行时间（默认 03:00）、可总开关关闭；错过（机器关着）在进程
启动后 10 分钟内的首个滴答补跑一次（按「上次成功日期」判重，天然只补一次）。
状态落 agent_state/archive_schedule.json（配置）与 archive_state.json（运行
记录），均为进程同目录 agent_state 下，绝不写 C 盘。
任务=短命令（备份/同步，exit 0 即成功）；失败原因落状态文件可读，重试退避
30 分钟，绝不静默吞。重量级 LLM 整理不归本调度器（沿用其自身月度流程）。
"""
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime

# 冻结态：__file__ 指向 _internal 解包目录（错位）——根目录取 exe 所在处；
# 源码态：取仓库根。批T22 修正（首次打包前发现，未装机未交付）。
if getattr(sys, "frozen", False):
    ROOT = os.path.dirname(os.path.abspath(sys.executable))
else:
    ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "agent_state")
CONFIG_PATH = os.path.join(DATA_DIR, "archive_schedule.json")
STATE_PATH = os.path.join(DATA_DIR, "archive_state.json")
PROC_START = time.time()
RETRY_BACKOFF_SEC = 1800
TICK_SEC = 60

DEFAULT_CONFIG = {
    "enabled": True,
    "time": "03:00",
    "jobs": [
        {"name": "hindsight_backup",
         "command": ["powershell.exe", "-NoProfile", "-ExecutionPolicy",
                     "Bypass", "-File",
                     os.path.join(ROOT, "_ops", "backup_hindsight.ps1")]},
    ],
}
if os.path.isfile(os.path.join(ROOT, "_ops", "memory_sync_auto.py")):
    DEFAULT_CONFIG["jobs"].append(
        {"name": "memory_sync",
         "command": ["python.exe", "-X", "utf8",
                     os.path.join(ROOT, "_ops", "memory_sync_auto.py"),
                     "--source", "xiaoju3-project", "--target",
                     "xiaoju3-total", "--apply", "--allow-lossy"]})

_LOCK = threading.Lock()
_THREAD = None


def load_config(path=CONFIG_PATH):
    """读配置；缺文件/损坏 → 引导默认值（默认时间 03:00）并落盘。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        if not isinstance(cfg, dict) or "time" not in cfg:
            raise ValueError("bad config")
        cfg.setdefault("enabled", True)
        cfg.setdefault("jobs", DEFAULT_CONFIG["jobs"])
        return cfg
    except Exception:
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
        return cfg


def load_state(path=STATE_PATH):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"jobs": {}}


def save_state(state, path=STATE_PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)


def _is_tailscale_ip(ip):
    """100.64.0.0/10 判定（预留：地址收集用，与本调度无直接关系）。"""
    try:
        parts = [int(x) for x in ip.split(".")]
    except (ValueError, AttributeError):
        return False
    return len(parts) == 4 and parts[0] == 100 and 64 <= parts[1] <= 127


def compute_due(job, state_entry, now_dt, proc_start=PROC_START):
    """纯函数：该任务此刻是否应执行。返回 (due, reason)。

    规则：总开关关→否；今天已成功→否；未到设定时间→否；失败后退避
    30 分钟再试；其余（含「昨天没跑成、今天已过点」的开机补跑场景）→是。
    """
    if not job.get("enabled", True):
        return False, "disabled"
    if state_entry.get("last_success_date") == now_dt.strftime("%Y-%m-%d"):
        return False, "already-ran-today"
    try:
        hh, mm = str(job.get("time") or "03:00").split(":")
        want = now_dt.replace(hour=int(hh), minute=int(mm), second=0,
                              microsecond=0)
    except (ValueError, AttributeError):
        return False, "bad-time-config"
    if now_dt < want:
        return False, "before-scheduled-time"
    lat = state_entry.get("last_attempt_ts") or 0
    if time.time() - float(lat) < RETRY_BACKOFF_SEC and lat:
        return False, "retry-backoff"
    is_catchup = (now_dt - datetime.fromtimestamp(proc_start)).total_seconds() \
        <= 600 and now_dt.strftime("%Y-%m-%d") != state_entry.get(
            "last_attempt_date")
    return True, ("due-catchup" if is_catchup else "due")


def run_job(job):
    """执行单任务；返回 (ok, reason_tail)。永不抛。"""
    cmd = job.get("command")
    if not isinstance(cmd, list) or not cmd:
        return False, "bad-command-config"
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=1800)
        if p.returncode == 0:
            return True, "exit=0"
        tail = (p.stderr or p.stdout or b"").decode("utf-8", "replace")[-200:]
        return False, "exit=%d %s" % (p.returncode, tail.strip())
    except Exception as e:
        return False, repr(e)[:200]


def tick(now_dt=None, config_path=CONFIG_PATH, state_path=STATE_PATH,
         do_run=True):
    """一次滴答：逐任务判 due 并执行；返回状态摘要 dict（可读、可测）。"""
    now_dt = now_dt or datetime.now()
    with _LOCK:
        cfg = load_config(config_path)
        state = load_state(state_path)
        state.setdefault("jobs", {})
        summary = {"enabled": cfg.get("enabled", True),
                   "time": cfg.get("time"), "jobs": []}
        for job in cfg.get("jobs", []):
            name = job.get("name", "?")
            entry = state["jobs"].setdefault(name, {})
            if not cfg.get("enabled", True):
                summary["jobs"].append({"name": name, "due": False,
                                        "reason": "disabled"})
                continue
            due, reason = compute_due(job, entry, now_dt, PROC_START)
            row = {"name": name, "due": due, "reason": reason,
                   "last_success_ts": entry.get("last_success_ts"),
                   "last_success_date": entry.get("last_success_date"),
                   "last_result": entry.get("last_result"),
                   "last_attempt_ts": entry.get("last_attempt_ts")}
            if due and do_run:
                ok, why = run_job(job)
                ts = time.time()
                entry["last_attempt_ts"] = ts
                entry["last_attempt_date"] = now_dt.strftime("%Y-%m-%d")
                if ok:
                    entry["last_success_ts"] = ts
                    entry["last_success_date"] = now_dt.strftime("%Y-%m-%d")
                    entry["last_result"] = "success"
                else:
                    entry["last_result"] = "failed: " + why[:180]
                row["reason"] = ("ran-ok" if ok else "ran-failed")
                row["last_success_ts"] = entry.get("last_success_ts")
                row["last_success_date"] = entry.get("last_success_date")
                row["last_result"] = entry.get("last_result")
                row["last_attempt_ts"] = entry.get("last_attempt_ts")
            summary["jobs"].append(row)
        save_state(state, state_path)
        return summary


def status():
    """对外可见性：上次跑的时间/成败/原因/补跑与否。"""
    return tick(do_run=False)


def _thread_main():
    while True:
        try:
            tick()
        except Exception as e:
            try:
                print("[archive-scheduler] tick 异常(已兜住): %r" % e)
            except Exception:
                pass
        time.sleep(TICK_SEC)


def start_background():
    """启动调度线程（daemon）。重复调用安全。"""
    global _THREAD
    with _LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return False
        _THREAD = threading.Thread(target=_thread_main, daemon=True)
        _THREAD.start()
        return True
