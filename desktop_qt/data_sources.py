# -*- coding: utf-8 -*-
r"""P1-c 五块面板的本地数据源（全部本地直读，不走桌面 HTTP 服务——红线）。

来源（2026-12-10 实抓核实）：
  待办   F:\\XUNandxiaoju3\agent_state\todos.db（生产库，mode=ro 只读）
  状态   本机 ctypes 采集（CPU/内存/磁盘/电池——零依赖零外调）
  今日履职 F:\XUNandxiaoju3\agent_state\agent_events.jsonl（当日事件聚合）
  算力池  compute_pool 模块直调（同进程 import，非 HTTP）
  记忆   127.0.0.1:9077 健康检查 + 记忆列表（独立服务；没开→可一键启动）

只读纪律：SQLite 一律 mode=ro；事件库只读不写。
"""
import json
import re
import sys
import ctypes
import os
import sqlite3
import shutil
import threading
import time
import uuid
import urllib.request
from datetime import datetime, timezone

PROD_STATE_DIR = r"F:\XUNandxiaoju3\agent_state"
REPO_STATE_DIR = r"F:\Orangepi_number3\agent_state"

# ---- 0.0.10 路径候选链（老板批「按建议」）：环境变量优先 → 自动探测 →
# 兜底常量（老板机器上兜底值=原写死值，行为等价）；解析结果可打印。
_PATH_RESOLUTIONS = {}


def _resolve_path(key, env_var, probes, fallback):
    """通用路径候选链：env 命中 → 探测存在 → 兜底。解析过程记入
    _PATH_RESOLUTIONS[key]（= "env:…" / "probe:…" / "fallback:原因"），可打印。"""
    env_val = os.environ.get(env_var)
    if env_val and os.path.exists(env_val):
        _PATH_RESOLUTIONS[key] = "env:%s=%s" % (env_var, env_val)
        return env_val
    for p in probes:
        if p and os.path.exists(p):
            _PATH_RESOLUTIONS[key] = "probe:%s" % p
            return p
    _PATH_RESOLUTIONS[key] = "fallback(未命中env与探测):%s" % fallback
    return fallback


def _repo_root():
    r"""仓库根：env XJ3_REPO_ROOT → 常见盘探测 → 兜底 F:\Orangepi_number3。"""
    return _resolve_path("repo_root", "XJ3_REPO_ROOT",
                         [r"F:\Orangepi_number3", r"C:\Orangepi_number3"],
                         r"F:\Orangepi_number3")


REPO_STATE_DIR = os.path.join(_repo_root(), "agent_state")
TODOS_DB = os.path.join(_resolve_path(
    "prod_state_dir", "XJ3_PROD_STATE_DIR",
    [r"F:\XUNandxiaoju3\agent_state", r"C:\XUNandxiaoju3\agent_state"],
    r"F:\XUNandxiaoju3\agent_state"), "todos.db")
EVENTS_JSONL = os.path.join(os.path.dirname(TODOS_DB), "agent_events.jsonl")
HINDSIGHT_HEALTH = "http://127.0.0.1:9077/health"
HINDSIGHT_LIST = ("http://127.0.0.1:9077/v1/default/banks/"
                  "xiaoju3-project/memories/list?limit=8")
HINDSIGHT_START_BAT = _resolve_path(
    "hindsight_start_bat", "XJ3_HINDSIGHT_DIR",
    [r"F:\Hindsight\start.bat", r"C:\Hindsight\start.bat"],
    r"F:\Hindsight\start.bat")


def _pg0_data_dir():
    r"""PG 实例数据目录（0.0.10）：env → %USERPROFILE%\.pg0（不写死用户名）
    → 兜底=按当前用户名推导（老板机器行为等价）。"""
    home = os.path.expanduser("~")
    derived = os.path.join(home, ".pg0", "instances", "hindsight", "data")
    return _resolve_path(
        "pg0_data_dir", "XJ3_PG0_DATA_DIR",
        [derived],
        derived)


MEM_DATA_DIR_PROD = _pg0_data_dir()


def get_path_resolutions():
    """0.0.10 验收口：返回本次进程的全部路径解析过程（含回落原因）。"""
    return dict(_PATH_RESOLUTIONS)

# 记忆面板用的 bank：默认生产 bank；测试用环境变量切到测试 bank（如
# XJ3_QT_BANK=xiaoju3-qt-delete-test），生产 bank 数据零触碰。
QT_BANK = os.environ.get("XJ3_QT_BANK") or "xiaoju3-project"
CREATE_NO_WINDOW = 0x08000000


# ---------------------------------------------------------------- 待办

def todos_source():
    """生产待办库只读：全部未完成条目（0.0.26 整列滚动展开）+ 计数。"""
    if not os.path.isfile(TODOS_DB):
        return {"ok": False, "error": "待办库不存在：%s" % TODOS_DB, "source": TODOS_DB}
    try:
        con = sqlite3.connect("file:{}?mode=ro".format(
            TODOS_DB.replace("\\", "/")), uri=True, timeout=2.0)
        total = con.execute("SELECT COUNT(*) FROM todos").fetchone()[0]
        pending = con.execute(
            "SELECT COUNT(*) FROM todos WHERE status='pending'").fetchone()[0]
        rows = con.execute(
            "SELECT id, priority, content FROM todos "
            "WHERE status='pending' ORDER BY pin DESC, id DESC LIMIT 500").fetchall()
        con.close()
        lines = ["未完成 %d / 总 %d" % (pending, total)]
        for tid, pri, content in rows:
            lines.append("·#%d [%s] %s" % (tid, pri or "-", str(content)[:42]))
        return {"ok": True, "source": TODOS_DB, "pending": pending,
                "total": total, "rows": rows, "text": "\n".join(lines)}
    except Exception as e:
        return {"ok": False, "error": "待办库读取失败：%s" % e, "source": TODOS_DB}


# ---------------------------------------------------------------- 系统状态

def status_source():
    """本机采集（纯 ctypes，零依赖）：CPU%、内存%、电池、C/D/F 盘%。"""
    try:
        import ctypes.wintypes as wt

        class _MEM(ctypes.Structure):
            _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD),
                        ("ullTotalPhys", ctypes.c_size_t),
                        ("ullAvailPhys", ctypes.c_size_t),
                        ("ullTotalPageFile", ctypes.c_size_t),
                        ("ullAvailPageFile", ctypes.c_size_t),
                        ("ullTotalVirtual", ctypes.c_size_t),
                        ("ullAvailVirtual", ctypes.c_size_t),
                        ("ullAvailExtendedVirtual", ctypes.c_size_t)]

        k32 = ctypes.windll.kernel32
        u32 = ctypes.windll.user32

        # CPU%：后台线程每秒采样（秘书复核第 4 条：不许在面板刷新里 sleep）
        _ensure_cpu_thread()
        cpu = _cpu_state.get("pct")
        cpu_text = ("%d%%" % cpu) if cpu is not None else "采样中…"

        m = _MEM()
        m.dwLength = ctypes.sizeof(m)
        k32.GlobalMemoryStatusEx(ctypes.byref(m))
        mem_pct = m.dwMemoryLoad

        class _PWR(ctypes.Structure):
            _fields_ = [("ACLineStatus", ctypes.c_ubyte),
                        ("BatteryFlag", ctypes.c_ubyte),
                        ("BatteryLifePercent", ctypes.c_ubyte),
                        ("Reserved0", ctypes.c_ubyte),
                        ("BatteryLifeTime", wt.DWORD),
                        ("BatteryFullLifeTime", wt.DWORD)]

        pwr = _PWR()
        k32.GetSystemPowerStatus(ctypes.byref(pwr))
        if pwr.ACLineStatus == 1:
            batt = "外接电源"
        elif pwr.BatteryFlag in (128, 255):
            batt = "无电池"
        else:
            batt = "%d%%" % pwr.BatteryLifePercent

        disks = []
        for drv in ("C:", "D:", "F:"):
            free = ctypes.c_longlong()
            totalv = ctypes.c_longlong()
            if k32.GetDiskFreeSpaceExW(ctypes.c_wchar_p(drv + "\\"),
                                       None, ctypes.byref(totalv), ctypes.byref(free)):
                totalb = totalv.value
                used_pct = int(round((totalb - free.value) / totalb * 100)) if totalb else 0
                disks.append("%s %d%%" % (drv, used_pct))

        text = "CPU %s ｜ 内存 %d%% ｜ 电池 %s\n%s" % (cpu_text, mem_pct, batt, "  ".join(disks))
        return {"ok": True, "source": "本机 ctypes 采集（CPU/内存/电池/磁盘）",
                "text": text, "cpu": cpu, "mem": mem_pct}
    except Exception as e:
        return {"ok": False, "error": "本机采集失败：%s" % e,
                "source": "本机 ctypes 采集"}


# CPU 后台采样线程（每 1 秒一次，缓存最新值；面板刷新零阻塞）
_cpu_state = {"pct": None}
_cpu_thread_started = False


def _ensure_cpu_thread():
    global _cpu_thread_started
    if _cpu_thread_started:
        return
    _cpu_thread_started = True

    # 同步快速首采样（0.12 秒近似值）：保证第一帧就有 CPU 数字，不等后台线程
    import ctypes as _ct0
    import ctypes.wintypes as _wt0

    class _FT0(_ct0.Structure):
        _fields_ = [("lo", _wt0.DWORD), ("hi", _wt0.DWORD)]

    k0 = _ct0.windll.kernel32

    def _raw0():
        idle, ker, usr = _FT0(), _FT0(), _FT0()
        k0.GetSystemTimes(_ct0.byref(idle), _ct0.byref(ker), _ct0.byref(usr))
        return ((idle.lo | (idle.hi << 32)),
                ((ker.lo | (ker.hi << 32)) + (usr.lo | (usr.hi << 32))))

    pi, pt = _raw0()
    time.sleep(0.12)
    ci, ct0 = _raw0()
    di = ci - pi
    dtot = ct0 - pt
    if dtot > 0:
        _cpu_state["pct"] = max(0, min(100, int(round((dtot - di) / float(dtot) * 100))))

    import threading

    def _loop():
        import ctypes as _ct
        import ctypes.wintypes as _wt

        class _FT(_ct.Structure):
            _fields_ = [("lo", _wt.DWORD), ("hi", _wt.DWORD)]

        k = _ct.windll.kernel32

        def _raw():
            idle, ker, usr = _FT(), _FT(), _FT()
            k.GetSystemTimes(_ct.byref(idle), _ct.byref(ker), _ct.byref(usr))
            return ((idle.lo | (idle.hi << 32)),
                    ((ker.lo | (ker.hi << 32)) + (usr.lo | (usr.hi << 32))))

        # 首采样：0.3 秒快速双采样先填首值（别让面板开天窗显示「采样中」）
        pi, pt = _raw()
        time.sleep(0.3)
        ci, ct_ = _raw()
        di = ci - pi
        dtot = ct_ - pt
        if dtot > 0:
            _cpu_state["pct"] = max(0, min(100, int(round((dtot - di) / float(dtot) * 100))))
        prev_i, prev_t = pi, pt
        while True:
            time.sleep(1.0)
            cur_i, cur_t = _raw()
            di = cur_i - prev_i
            dt = cur_t - prev_t - di          # 忙碌时间 = 总时间 - 空闲时间
            total = cur_t - prev_t
            if total > 0 and dt > 0:
                _cpu_state["pct"] = int(round(dt / float(total) * 100))
            elif total > 0:
                _cpu_state["pct"] = 0
            prev_i, prev_t = cur_i, cur_t

    threading.Thread(target=_loop, daemon=True).start()


# ---------------------------------------------------------------- 今日履职

def duty_source(path=None, today=None):
    """生产事件库（只读）：今天的 高危拦截/派活/主动关怀 聚合 + 最近明细。
    聚合逻辑抽成 _aggregate_events 纯函数（fixture 可测）。"""
    path = path or EVENTS_JSONL
    today = today or datetime.now().strftime("%Y-%m-%d")
    return _aggregate_events(path, today)


def _aggregate_events(path, today):
    if not os.path.isfile(path):
        return {"ok": False, "error": "事件库不存在：%s" % path, "source": path}
    cats = {"hitl": 0, "lease": 0, "care": 0}
    recent = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if today not in line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                cat = str(ev.get("category") or "")
                if cat in cats:
                    cats[cat] += 1
                action = str(ev.get("action") or "")
                if action in ("fire", "confirm", "execute", "dispatch_rejected",
                              "claim", "released", "suppressed"):
                    recent.append("[%s] %s" % (cat or "?", action))
    except Exception as e:
        return {"ok": False, "error": "事件库读取失败：%s" % e, "source": path}
    lines = ["高危拦截 %d ｜ 派活 %d ｜ 主动关怀 %d" % (
        cats["hitl"], cats["lease"], cats["care"])]
    lines.extend("·" + r for r in recent[-4:])
    text = "\n".join(lines) if len(lines) > 1 else "今天还没有需要你知晓的事件"
    return {"ok": True, "source": path, "text": text,
            "counts": dict(cats), "recent": recent[-4:]}


# ---------------------------------------------------------------- 算力池

def pool_source():
    """compute_pool 模块直调（同进程 import，非 HTTP）：节点 + 待派发。"""
    repo = r"F:\Orangepi_number3"
    if repo not in sys.path:
        sys.path.insert(0, repo)
    try:
        import compute_pool as cp
        nodes = cp.all_nodes()
        pending = cp.pending_list()
        lines = []
        for n in nodes:
            res = n.get("res") or {}
            cpu = res.get("cpu_idle")
            mem = res.get("mem_free_mb")
            if cpu is None and mem is None:
                # 三态「没数据说清为什么」：不留问号（老板 2026-12-10）
                lines.append("·%s（该节点未上报资源明细）" % n.get("node"))
            else:
                cpu_s = ("%s%%" % cpu) if cpu is not None else "?"
                mem_s = ("%sMB" % mem) if mem is not None else "?"
                lines.append("·%s（CPU %s｜内存余 %s）" % (n.get("node"), cpu_s, mem_s))
        for p in pending:
            lines.append("·待派发：%s → %s" % (p.get("cap"), p.get("node")))
        if not lines:
            return {"ok": True, "text": "没有算力节点登记（mesh 未配置或板子离线）",
                    "source": "compute_pool 模块"}
        return {"ok": True, "source": "compute_pool 模块",
                "text": "\n".join(lines), "nodes": len(nodes)}
    except Exception as e:
        return {"ok": False, "error": "算力池读取失败：%s" % e,
                "source": "compute_pool 模块"}


# ---------------------------------------------------------------- 记忆

def _local_ts(raw):
    """记忆时间戳是 UTC 原文（如 2026-11-28T16:16）→ 转本机时区显示（遗留修复）。
    解析不了就如实显示原文，不编。"""
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)   # 9077 存的是 UTC（无时区尾缀）
        return dt.astimezone().strftime("%m-%d %H:%M")
    except Exception:
        return str(raw or "")[:16].replace("T", " ")


def memory_source(force_down_sim=False):
    """Hindsight 9077（独立记忆服务，与桌面服务无关）：健康 + 记忆列表。
    没开 → service_down=True（面板显示「记忆服务没开」+ 一键启动）。
    force_down_sim=True → 模拟没开（取证 11_记忆未开 用，标明模拟）。"""
    if force_down_sim or os.environ.get("XJ3_QT_MEM_DOWN") == "1":
        return {"ok": False, "service_down": True,
                "error": "（模拟）记忆服务没开", "simulated": True,
                "source": "模拟：127.0.0.1:9077 不可达"}
    try:
        with urllib.request.urlopen(HINDSIGHT_HEALTH, timeout=1.5) as r:
            if r.status != 200:
                raise RuntimeError("health HTTP %d" % r.status)
        with urllib.request.urlopen(HINDSIGHT_LIST, timeout=4) as r:
            data = json.loads(r.read().decode("utf-8"))
        mems = data.get("items") or []   # 9077 真实结构：顶层 items/total（2026-12-10 探针实抓）
        total = data.get("total")
        lines = []
        for m in mems[:6]:
            content = str(m.get("text") or "")[:50]
            lines.append("·%s %s" % (_local_ts(m.get("mentioned_at")), content))
        text = "服务健康｜共 %s 条，最近 %d 条" % (total, len(mems)) + ("\n" + "\n".join(lines) if lines else "")
        return {"ok": True, "service_down": False, "source": "9077",
                "text": text, "count": len(mems), "total": total}
    except Exception as e:
        return {"ok": False, "service_down": True,
                "error": "记忆服务没开（127.0.0.1:9077 无响应：%s）" % type(e).__name__,
                "source": "127.0.0.1:9077"}


def memory_page_source(limit=50, force_down_sim=False):
    """9077 记忆分页拉取（第三根柱子翻页用，只读 GET）。
    9077 list 实测支持 limit 参数；offset/游标未证实——采用「增长式重拉」
    （要更多就把 limit 调大重取一次，本地截断），如实口径见回执。
    返回 {ok, down, items:[{text, ts_str, tags}], complete, error}。"""
    if force_down_sim or os.environ.get("XIAOJU3_MEM_DOWN") == "1" \
            or os.environ.get("XJ3_QT_MEM_DOWN") == "1":
        return {"ok": False, "down": True,
                "error": "记忆服务没开（9077 无响应）〔模拟〕",
                "items": [], "complete": False}
    url = ("http://127.0.0.1:9077/v1/default/banks/%s/memories/list"
           "?limit=%d" % (QT_BANK, int(limit)))
    try:
        with urllib.request.urlopen(url, timeout=8) as r:
            j = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        return {"ok": False, "down": True,
                "error": "记忆服务没开（9077 无响应：%s）" % type(e).__name__,
                "items": [], "complete": False}
    items = []
    for o in j.get("items") or []:
        text = str(o.get("text") or "").strip()
        if not text:
            continue
        tags = o.get("tags") or []
        items.append({"id": str(o.get("id") or ""),
                      "document_id": str(o.get("document_id") or ""),
                      "text": text,
                      "ts_str": str(o.get("mentioned_at") or "")[:16].replace("T", " "),
                      "tags": "·".join(str(t) for t in tags) if tags else ""})
    complete = len(items) < int(limit)
    return {"ok": True, "down": False, "items": items,
            "complete": complete, "limit": int(limit)}


def delete_memory(memory_id, document_id=None, bank=None):
    """删除单条记忆（0.0.5，按 9077 真实 API 语义，openapi.json 实抓）：
    ① PATCH state=invalidated 软退役——官方语义「从召回/整理中排除」，
       默认列表自动不再显示该条（用户视角＝已删除）。
    ② 该条所在文档若已无其余有效记忆 → DELETE /documents/{document_id}
       物理清除（实测响应确认会带走其下全部 unit）。
    ③ list?document_id 复核：确认该 memory_id 已不在列表。
    坑 #44 铁律：绝不碰 DELETE .../memories（那会清空整个 bank）。
    单 unit 的 DELETE 返回 405（实测）——单条删除只能走上面的软退役+文档收尾。
    测试钩子：XJ3_QT_DELETE_SIM=1 时只走模拟分支。"""
    bank = bank or QT_BANK
    if not memory_id:
        return {"ok": False, "error": "memory_id 为空——未执行任何删除"}
    if os.environ.get("XJ3_QT_DELETE_SIM") == "1":
        return {"ok": True, "sim": True, "mode": "sim",
                "bank": bank, "memory_id": memory_id}
    base = "http://127.0.0.1:9077/v1/default/banks/%s" % bank

    def call(method, path, body=None, timeout=15):
        req = urllib.request.Request(base + path,
            data=json.dumps(body).encode("utf-8") if body is not None else None,
            headers={"Content-Type": "application/json"}, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "ignore")

    # ① 软退役
    try:
        st, body = call("PATCH", "/memories/%s" % memory_id,
                        {"state": "invalidated",
                         "reason": "用户在记忆面板删除（0.0.5）"})
        if not (200 <= st < 300):
            return {"ok": False, "mode": "invalidate_failed",
                    "error": "软退役失败 HTTP %s：%s" % (st, body[:120]),
                    "bank": bank, "memory_id": memory_id}
    except Exception as e:
        return {"ok": False, "mode": "invalidate_failed",
                "error": "软退役请求失败（%s: %s）" % (type(e).__name__, e),
                "bank": bank, "memory_id": memory_id}

    # ② 文档收尾：该文档已无其余有效记忆 → 物理删除文档（连带本 unit）
    mode = "soft"
    if document_id:
        try:
            st, body = call("GET", "/memories/list?limit=50&document_id=%s"
                            % document_id)
            rest = json.loads(body).get("items") or []
            if not rest:
                st2, b2 = call("DELETE", "/documents/%s" % document_id)
                if 200 <= st2 < 300:
                    mode = "physical"
        except Exception:
            pass   # 收尾失败不阻塞：软退役已达用户效果，物理残留如实报

    # ③ 复核：默认列表不再出现该 id
    gone = None
    try:
        st, body = call("GET", "/memories/list?limit=200")
        ids = [u.get("id") for u in json.loads(body).get("items") or []]
        gone = memory_id not in ids
    except Exception:
        gone = None
    return {"ok": True, "mode": mode, "gone": gone,
            "bank": bank, "memory_id": memory_id}


def start_memory_service():
    r"""一键启动记忆服务（F:\Hindsight\start.bat 自带 5 个环境变量；
    无窗口启动，绝不弹黑窗）。返回是否已发起。"""
    if not os.path.isfile(HINDSIGHT_START_BAT):
        return False
    import subprocess
    subprocess.Popen(["cmd", "/c", HINDSIGHT_START_BAT],
                     creationflags=CREATE_NO_WINDOW,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     cwd=os.path.dirname(HINDSIGHT_START_BAT))
    return True


# ---------------------------------------------------------------- 清空记忆

# MEM_DATA_DIR_PROD 已上移至模块头部（0.0.10 候选链版，env→探测→兜底）


def _stop_9077_owners():
    """按 PID 核名停 9077：只杀 cmdline 含 hindsight-api 的端口属主。
    返回 (端口是否已关, 杀掉的 PID 列表)。"""
    killed = []
    import subprocess
    import socket
    ps = ("$own=(Get-NetTCPConnection -LocalPort 9077 -State Listen "
          "-ErrorAction SilentlyContinue).OwningProcess|Select-Object -Unique; "
          "foreach($p in $own){ "
          "$pr=Get-Process -Id $p -ErrorAction SilentlyContinue; "
          "$ci=Get-CimInstance Win32_Process -Filter ('ProcessId=' + $p) "
          "-ErrorAction SilentlyContinue; "
          "if($pr -and $ci -and ($ci.CommandLine -match 'hindsight-api')){ "
          "Stop-Process -Id $p -Force; Write-Output $p } }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                            "-Command", ps], capture_output=True, text=True,
                           timeout=30, creationflags=CREATE_NO_WINDOW)
        killed = [x.strip() for x in r.stdout.split() if x.strip()]
        time.sleep(2)
        try:
            socket.create_connection(("127.0.0.1", 9077), timeout=1).close()
            stopped = False
        except OSError:
            stopped = True
    except Exception as e:
        return False, ["error:" + repr(e)]
    return stopped, killed


def clear_memory_data(data_dir=None):
    """清空长期记忆的删除核（面板按钮「清空记忆」的两次确认之后才调用）：
    停 9077（按 PID 核名）→ 删 PG 实例数据目录 → 复检。
    data_dir 可注入：测试指向 .scratch\\fake_pg_data，绝不着生产路径。
    删除优先走 hard_delete（回收站 shim 拦不到）；冻结包无 shim 时退 shutil。"""
    data_dir = data_dir or os.environ.get("XJ3_MEM_DATA_DIR") or MEM_DATA_DIR_PROD
    # 生产守卫：只有真删生产路径才停 9077；测试注入的假目录零打扰（服务保持运行）
    if data_dir == MEM_DATA_DIR_PROD:
        stopped, killed = _stop_9077_owners()
    else:
        stopped, killed = None, []
    detail = {"dir": data_dir, "stop9077": stopped, "killed": killed}
    if os.path.isdir(data_dir):
        try:
            repo = _repo_root()
            if repo not in sys.path:
                sys.path.insert(0, repo)
            try:
                from hard_delete import hard_rmtree
                hard_rmtree(data_dir)
                detail["how"] = "hard_delete"
            except Exception:
                import shutil
                shutil.rmtree(data_dir)
                detail["how"] = "shutil"
            detail["deleted"] = not os.path.exists(data_dir)
        except Exception as e:
            detail["deleted"] = False
            detail["error"] = repr(e)
    else:
        detail["deleted"] = True     # 目录本来就不存在＝已清
        detail["how"] = "absent"
    detail["ok"] = bool(detail.get("deleted"))
    return detail


# ------------------------------------------------- 聊天接记忆（L1 自动浮现）

RECALL_URL = ("http://127.0.0.1:9077/v1/default/banks/"
              "xiaoju3-project/memories/recall")

# ---- 0.0.10 检索质量三件套参数 ----
RECALL_RAW_LIMIT = 15          # 先多抓候选（给硬闸/二判/重排留料），后截 max_n
RECALL_CUT_RATIO = 0.85        # 相对门槛：semantic ≥ max(头名×0.85, 地板0.5)
RECALL_CUT_FLOOR = 0.5         # （与生产 brain.py _relative_floor 同公式，非另起）
RECALL_JUDGE_MODEL = "qwen3:4b-instruct"   # 4B 二判模型（本机 Ollama 已在盘）
OLLAMA_GENERATE = "http://127.0.0.1:11434/api/generate"   # 二判用 generate 端点
RECALL_LOG_MAX_BYTES = 512 * 1024          # 滚动上限 512KB，超则保留尾 300 行
_recall_log_lock = threading.Lock()


def _recall_log_path():
    """重排日志落点：env XJ3_QT_RECALL_LOG 优先 → %LOCALAPPDATA%\小橘3号\。"""
    p = os.environ.get("XJ3_QT_RECALL_LOG")
    if p:
        return p
    la = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(la, "小橘3号", "recall_log.jsonl")


def _append_recall_log(entry):
    """JSONL 追加（带锁）；超 RECALL_LOG_MAX_BYTES 时保留尾部 300 行。
    只落本地文件，不写生产记忆库（9077 零触碰）。"""
    import threading as _th
    p = _recall_log_path()
    line = json.dumps(entry, ensure_ascii=False)
    with _recall_log_lock:
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if os.path.isfile(p) and os.path.getsize(p) > RECALL_LOG_MAX_BYTES:
                with open(p, encoding="utf-8") as f:
                    tail = f.readlines()[-300:]
                with open(p, "w", encoding="utf-8") as f:
                    f.writelines(tail)
            with open(p, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass   # 日志失败绝不拖垮对话（静默兜底；证据可从返回 entry 复原）


# 0.0.10 硬闸切词：按虚词与疑问词切分（的/了/是什么/哪几…），避免整句成一个词
_SO_SPLIT_RE = re.compile(
    r"有哪几条|是什么|怎么样|如何|哪些|多少|什么|哪几|哪一|哪天|哪些"
    r"|的|了|是|有|在|和|与|或|及|把|被|对|向|从|到|会|要|能|该|就|都|还|又|才|只|更|最|也|再|于|之|其|此"
    r"|[、，。：；！？\s()（）\[\]【】\"'“”…—]")


def _extract_terms(query):
    """问题里的核心实体词（0.0.10 硬闸用）：先按虚词/疑问词切分（整句不切
    会因子串过严把真命中拦死——0.0.10 自测场景1 实锤），段长 ≥2 字，去重，最多 8 个。"""
    q = str(query or "").replace(" ", "")
    frags = [x for x in _SO_SPLIT_RE.split(q) if len(x) >= 2]
    seen, out = set(), []
    for t in frags:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out[:8]


def _relative_floor(items):
    """相对门槛（照搬生产 brain.py 同名函数公式，非另起一套）：
    semantic ≥ max(头名×0.85, 0.5) 才收。返回 (cutoff, 头名)。"""
    scores = []
    for r in items or []:
        try:
            scores.append(float((r.get("scores") or {}).get("semantic")))
        except (TypeError, ValueError):
            continue
    if not scores:
        return RECALL_CUT_FLOOR, None
    top = max(scores)
    return max(top * RECALL_CUT_RATIO, RECALL_CUT_FLOOR), top


def _hard_gate(terms, top_contents):
    """实体硬闸（0.0.9 判据文档定的零成本闸）：核心实体词任一出现在
    top3 命中内容原文里 → 过闸。全不出现 → 拦下（判没找到）。
    返回 (过闸bool, 命中的词或None)。"""
    for t in terms:
        blob = "".join(top_contents)
        if t in blob:
            return True, t
    return False, None


def _judge_qwen(query, top_contents):
    """4B 二判（0.0.9 判据文档替代方向②）：把 top5 片段给 qwen3:4b-instruct，
    问「有没有能回答问题的内容」。答「没有」→ 判没找到；模型故障 →
    保守放行（拦真答案比放幻觉更伤——坑库 #151 方向）。返回 (有bool, 原话)。"""
    import json as _json
    import urllib.request as _ur
    chunks = "\n---\n".join((c or "")[:400] for c in top_contents[:5]) or "（无片段）"
    prompt = ("你是一个检索结果审查器。下面是用户的问题和知识库检索返回的片段。\n"
              "问题：%s\n检索片段：\n%s\n"
              "请判断：这些片段里有没有真正能回答该问题的内容？\n"
              "只回答两个字：有 或 没有。不要任何其他文字。" % (query, chunks))
    payload = {"model": RECALL_JUDGE_MODEL, "prompt": prompt, "stream": False,
               "think": False, "options": {"temperature": 0}}
    try:
        req = _ur.Request(OLLAMA_GENERATE,
                          data=_json.dumps(payload).encode("utf-8"),
                          headers={"Content-Type": "application/json"})
        with _ur.urlopen(req, timeout=90) as r:
            out = (_json.loads(r.read().decode("utf-8")).get("response")
                   or "").strip()
    except Exception as e:
        return True, "judge_error:%r" % (e,)
    if "没有" in out[:6]:
        return False, out[:20]
    if "有" in out[:6]:
        return True, out[:20]
    return True, "unparsed:" + out[:20]


def _sandwich_order(items):
    """注入顺序重排（0.0.10 件二）：items 已按分数降序——最重要的（头名）
    放开头、次重要的（第二名）放结尾，其余按序居中（模型对中间内容注意弱）。
    返回重排后的列表。"""
    if len(items) >= 2:
        return [items[0]] + items[2:] + [items[1]]
    return list(items)


def recall_memories(query, max_n=6):
    """说话前先捞＋定「没找到」（0.0.10 三件套版）。

    链路（依据 2026-12-12 判据实证文档，分数法不可用→改两级判定）：
      1. 9077 recall 多抓候选（API 不守 limit，本地截 RECALL_RAW_LIMIT）
      2. 相对门槛（brain.py 同公式）筛掉陪跑
      3. 实体硬闸：核心词必须出现在 top3 内容原文，否则判没找到
      4. 硬闸过了再交 qwen3:4b-instruct 二判（答「没有」→ 判没找到）
      5. 过闸的注入重排：头名开头、次名结尾（件二）
    三态：ok+hit（有条目）/ ok+miss（没找到）/ down（服务没响应）。
    每次检索写一条 JSONL 重排日志（件三，滚动 512KB，只落本地文件）。
    测试钩子保留：XJ3_QT_RECALL_EMPTY / XJ3_QT_RECALL_DOWN；
    新增：XJ3_QT_RECALL_URL（指假服务）、XJ3_QT_JUDGE_OFF=1（跳过 4B 二判）。"""
    ts_start = time.strftime("%Y-%m-%d %H:%M:%S")
    q摘要 = str(query or "")[:50]
    if os.environ.get("XJ3_QT_RECALL_DOWN") == "1":
        result = {"ok": False, "down": True, "hit": None,
                  "miss_reason": "down",
                  "error": "记忆服务没开（9077 无响应）〔模拟〕", "items": []}
        _append_recall_log({"ts": ts_start, "q": q摘要, "state": "down",
                            "candidates": 0, "cutoff": None, "gate": None,
                            "judge": None, "kept": 0, "ranks": []})
        return result
    if os.environ.get("XJ3_QT_RECALL_EMPTY") == "1":
        result = {"ok": True, "down": False, "hit": False,
                  "miss_reason": "recall_empty_sim", "items": [],
                  "candidates": 0, "cutoff": None, "gate": None, "judge": None}
        _append_recall_log({"ts": ts_start, "q": q摘要, "state": "miss(sim)",
                            "candidates": 0, "cutoff": None, "gate": None,
                            "judge": None, "kept": 0, "ranks": []})
        return result
    raw_url = os.environ.get("XJ3_QT_RECALL_URL") or RECALL_URL
    kept, candidates_n, cutoff, top_scores = [], 0, None, []
    gate_ok, gate_word = None, None
    judge_verdict, judge_note = None, None
    down_err = None
    try:
        body = json.dumps({"query": str(query or ""),
                           "limit": int(RECALL_RAW_LIMIT)}).encode("utf-8")
        req = urllib.request.Request(raw_url, data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=4) as r:
            j = json.loads(r.read().decode("utf-8"))
        raws = (j.get("results") or [])[:max(1, RECALL_RAW_LIMIT)]
        candidates_n = len(raws)
        items = []
        for o in raws:
            text = str(o.get("text") or "").strip()
            if not text:
                continue
            sem = None
            try:
                sem = float((o.get("scores") or {}).get("semantic"))
            except (TypeError, ValueError):
                pass
            items.append({"text": text, "score": sem,
                          "ts_str": str(o.get("mentioned_at") or "")[:16]
                          .replace("T", " ")})
        cutoff, _top = _relative_floor(items)
        kept = [it for it in items
                if it["score"] is not None and it["score"] >= cutoff]
        kept.sort(key=lambda it: -(it["score"] or 0))
        top_scores = [it["score"] for it in kept[:5]]
        top3_contents = [it["text"] for it in kept[:3]]
        terms = _extract_terms(query)
        if kept:
            gate_ok, gate_word = _hard_gate(terms, top3_contents)
        else:
            gate_ok, gate_word = None, None
        if not kept:
            pass                      # 门槛下无幸存 → 没找到，不进二判
        elif gate_ok is False:
            kept = []                 # 硬闸拦下 → 清空（不清=闸形同虚设，0.0.10 实测踩过）
        else:
            if os.environ.get("XJ3_QT_JUDGE_OFF") != "1":
                judge_verdict, judge_note = _judge_qwen(query, top3_contents)
                if judge_verdict is False:
                    kept = []         # 4B 判「没有」→ 没找到
        hit = bool(kept)
        if hit:
            miss_reason = None
        elif gate_ok is False:
            miss_reason = "hard_gate_blocked"
        elif judge_verdict is False:
            miss_reason = "judge_rejected"
        elif candidates_n == 0 or not top_scores:
            miss_reason = "no_candidates"
        elif cutoff is not None:
            miss_reason = "below_threshold"
        else:
            miss_reason = "empty_after_cutoff"
    except Exception as e:
        down_err = "记忆服务没开（9077 无响应：%s）" % type(e).__name__
        result = {"ok": False, "down": True, "hit": False, "miss_reason": "down",
                  "error": down_err, "items": [], "candidates": 0,
                  "cutoff": None, "gate": None, "judge": None,
                  "judge_note": None, "kept_n": 0, "ranks": [],
                  "top_scores": []}
        _append_recall_log({"ts": ts_start, "q": q摘要, "state": "down",
                            "candidates": 0, "cutoff": None, "gate": None,
                            "judge": None, "judge_note": None, "kept": 0,
                            "ranks": [], "top_scores": []})
        return result
    kept = _sandwich_order(kept)
    ranks = list(range(1, len(kept) + 1))
    result = {"ok": True, "down": False, "hit": hit,
              "miss_reason": None if hit else miss_reason,
              "items": kept[:max(1, int(max_n))],
              "candidates": candidates_n, "cutoff": cutoff,
              "gate": gate_word, "judge": judge_verdict,
              "judge_note": judge_note, "kept_n": len(kept), "ranks": ranks,
              "top_scores": top_scores}
    _append_recall_log({"ts": ts_start, "q": q摘要, "state": "hit" if hit else "miss",
                        "candidates": candidates_n, "cutoff": cutoff,
                        "gate": gate_word, "judge": judge_verdict,
                        "judge_note": judge_note, "kept": len(kept),
                        "ranks": ranks, "top_scores": top_scores})
    return result


# ------------------------------------------------------ 待办撤销缓冲（0.0.31）
# 删除=两段式：request（只读整行快照入缓冲，不动库）→ confirm（真删）/
# restore（整行原样回插，含 id）。缓冲在内存（最近 5 条），重启丢失→
# 未确认的行自然还在库里（不丢数据侧）。schema 一个字不改。
_todo_undo_buffer = []   # [{"row": dict(整行), "pending": bool, "ts": float}]


def _todos_rw():
    conn = sqlite3.connect(TODOS_DB, timeout=2.0)
    conn.row_factory = sqlite3.Row
    return conn


def todo_request_delete(todo_id):
    """软删请求：整行快照入撤销缓冲（只读，不动库）；把更早 pending 的行真删
    （链式确认：③再删第二条把第一条确认掉）。同条重复请求忽略。"""
    if any(e["row"]["id"] == todo_id for e in _todo_undo_buffer):
        return {"ok": False, "error": "该条已在撤销缓冲中"}
    try:
        conn = _todos_rw()
        row = conn.execute("SELECT * FROM todos WHERE id=?", (todo_id,)).fetchone()
        if row is None:
            conn.close()
            return {"ok": False, "error": "找不到 #%s" % todo_id}
        snap = dict(row)
        conn.close()
        deleted_prev = []
        try:
            conn = _todos_rw()
            for e in _todo_undo_buffer:
                if e.get("pending"):
                    conn.execute("DELETE FROM todos WHERE id=?", (e["row"]["id"],))
                    e["pending"] = False
                    deleted_prev.append(e["row"]["id"])
            conn.commit()
            conn.close()
        except Exception:
            pass
        _todo_undo_buffer.append({"row": snap, "pending": True,
                                  "ts": time.time()})
        while len(_todo_undo_buffer) > 5:
            _todo_undo_buffer.pop(0)   # 挤出=放弃撤销权（该行仍安全在库）
        return {"ok": True, "title": str(snap.get("content", ""))[:40],
                "prev_confirmed": deleted_prev}
    except Exception as e:
        return {"ok": False, "error": repr(e)}


def todo_confirm_delete(todo_id):
    """确认删除（真删该行；缓冲保留快照供 Ctrl+Z 回插）。"""
    for e in _todo_undo_buffer:
        if e["row"]["id"] == todo_id and e.get("pending"):
            e["pending"] = False
            try:
                conn = _todos_rw()
                conn.execute("DELETE FROM todos WHERE id=?", (todo_id,))
                conn.commit()
                conn.close()
                return {"ok": True, "deleted": todo_id}
            except Exception as e:
                return {"ok": False, "error": repr(e)}
    return {"ok": False, "error": "缓冲中无 pending 的该条"}


def todo_undo_restore(todo_id):
    """撤销：整行快照原样回插（含 id），移出缓冲。"""
    for e in list(_todo_undo_buffer):
        if e["row"]["id"] == todo_id:
            snap = e["row"]
            try:
                conn = _todos_rw()
                cols = ", ".join(snap.keys())
                qs = ", ".join("?" for _ in snap)
                conn.execute("INSERT OR REPLACE INTO todos (%s) VALUES (%s)"
                             % (cols, qs), tuple(snap.values()))
                conn.commit()
                conn.close()
                _todo_undo_buffer.remove(e)
                return {"ok": True, "restored": snap}
            except Exception as e:
                return {"ok": False, "error": repr(e)}
    return {"ok": False, "error": "缓冲中无该条"}


def todo_undo_latest():
    """Ctrl+Z：最近一条（含已确认）原样回插。"""
    if not _todo_undo_buffer:
        return {"ok": False, "error": "没有可撤销的删除"}
    return todo_undo_restore(_todo_undo_buffer[-1]["row"]["id"])


# ------------------------------------------------------ 待办回收站（0.0.37）
# 软删＝数据访问层映射表（老板二选一口径）：todos.db schema 一字不改，
# 回收站存自有旁车 todo_recycle.json（整行快照＋双时间戳），每条 30 天
# 独立倒计时，到期由 todo_recycle_cleanup 真丢（唯一物理删除点）。
# 恢复＝整行原样回插（复用 0.0.31 回插机制，含 id 原位回归）。
RECYCLE_DAYS = 30


def _recycle_path():
    return os.path.join(os.path.dirname(TODOS_DB), "todo_recycle.json")


def _recycle_load():
    try:
        with open(_recycle_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d.get("items", {}) if isinstance(d, dict) else {}
    except Exception:
        return {}


def _recycle_save(items):
    tmp = _recycle_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"items": items}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _recycle_path())


def todo_recycle_preview(todo_id):
    """删除确认弹窗用：只读标题，不动库。"""
    try:
        conn = _todos_rw()
        row = conn.execute("SELECT content FROM todos WHERE id=?",
                           (int(todo_id),)).fetchone()
        conn.close()
        if row is None:
            return {"ok": False, "error": "找不到 #%s" % todo_id}
        return {"ok": True, "title": str(row[0])[:40]}
    except Exception as e:
        return {"ok": False, "error": repr(e)}


# ---- 截止日旁车（0.0.65 甲案，照 todo_recycle 先例）：todos.db schema
# 一字不改；旁车 todo_due.json 记 todo_id → 截止日（YYYY-MM-DD）。
# 损坏＝隔离坏件（.corrupt-时间戳）＋记录错误（不静默）；写前 .bak 旧旁车。
_due_last_error = None


def todo_due_last_error():
    return _due_last_error


def _due_path():
    return os.path.join(os.path.dirname(TODOS_DB), "todo_due.json")


def todo_due_all():
    """全量截止日映射 {id(str): 'YYYY-MM-DD'}；文件缺失＝空（首用正常）。"""
    global _due_last_error
    _due_last_error = None
    p = _due_path()
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        due = d.get("due", {}) if isinstance(d, dict) else {}
        if not isinstance(due, dict):
            raise ValueError("due 字段不是映射")
        return {str(k): str(v) for k, v in due.items()}
    except Exception as e:
        _due_last_error = "截止日旁车损坏，已隔离旧文件：%s" % repr(e)[:80]
        try:
            os.replace(p, p + ".corrupt-%d" % int(time.time()))
        except Exception:
            pass
        print("[todo_due] " + _due_last_error)
        return {}


def todo_due_set(todo_id, due):
    """设/清截止日（due=None 清）。写前 .bak 旧旁车（带时间戳）。"""
    p = _due_path()
    if os.path.isfile(p):
        try:
            shutil.copyfile(p, p + ".bak-%d" % int(time.time()))
        except Exception:
            pass
    due_map = todo_due_all()
    tid = str(int(todo_id))
    if due:
        due_map[tid] = str(due)
    else:
        due_map.pop(tid, None)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1,
                   "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "due": due_map}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    return {"ok": True}


def todo_move_to_recycle(todo_id):
    """删→回收站：整行快照进旁车 JSON（软删），todos 表该行移除。"""
    tid = int(todo_id)
    items = _recycle_load()
    if str(tid) in items:
        return {"ok": False, "error": "该条已在回收站"}
    try:
        conn = _todos_rw()
        row = conn.execute("SELECT * FROM todos WHERE id=?", (tid,)).fetchone()
        if row is None:
            conn.close()
            return {"ok": False, "error": "找不到 #%s" % tid}
        snap = dict(row)
        now = time.time()
        conn.execute("DELETE FROM todos WHERE id=?", (tid,))
        conn.commit()
        conn.close()
        items[str(tid)] = {"row": snap, "deleted_at": now,
                           "expire_at": now + RECYCLE_DAYS * 86400}
        _recycle_save(items)
        return {"ok": True, "id": tid,
                "title": str(snap.get("content", ""))[:40],
                "remain_days": RECYCLE_DAYS}
    except Exception as e:
        return {"ok": False, "error": repr(e)}


def todo_recycle_list(limit=8):
    """回收站列表（deleted_at 降序）：[{id,title,status,remain_days,deleted_at}]。"""
    items = _recycle_load()
    now = time.time()
    out = []
    for k, e in items.items():
        row = e.get("row") or {}
        remain = max(0, int(round((float(e.get("expire_at", 0)) - now)
                                  / 86400.0)))
        out.append({"id": int(k),
                    "title": str(row.get("content", ""))[:40],
                    "status": row.get("status", "?"),
                    "remain_days": remain,
                    "deleted_at": float(e.get("deleted_at", 0))})
    out.sort(key=lambda x: x["deleted_at"], reverse=True)
    return out[:limit], len(out)


def todo_restore_from_recycle(todo_id):
    """恢复：整行原样回插 todos（含 id），回收站条目移除（倒计时取消）。"""
    tid = int(todo_id)
    items = _recycle_load()
    e = items.pop(str(tid), None)
    if e is None:
        return {"ok": False, "error": "回收站中无 #%s" % tid}
    snap = e.get("row") or {}
    try:
        conn = _todos_rw()
        cols = ", ".join(snap.keys())
        qs = ", ".join("?" for _ in snap)
        conn.execute("INSERT OR REPLACE INTO todos (%s) VALUES (%s)"
                     % (cols, qs), tuple(snap.values()))
        conn.commit()
        conn.close()
        _recycle_save(items)
        return {"ok": True, "restored": snap}
    except Exception as ex:
        items[str(tid)] = e   # 回插失败：条目放回，绝不丢数据
        _recycle_save(items)
        return {"ok": False, "error": repr(ex)}


def todo_recycle_latest():
    """Ctrl+Z：最近移入回收站的一条原样回插（等价恢复）。"""
    items = _recycle_load()
    if not items:
        return {"ok": False, "error": "回收站是空的"}
    latest = max(items.items(), key=lambda kv: kv[1].get("deleted_at", 0))
    return todo_restore_from_recycle(int(latest[0]))


def todo_recycle_cleanup():
    """到期真删（唯一物理删除点）：expire_at 已过的条目从回收站丢弃。
    启动时顺带跑一次，轻量、无常驻。"""
    items = _recycle_load()
    now = time.time()
    purged = sorted(int(k) for k, e in items.items()
                    if float(e.get("expire_at", 0)) < now)
    if purged:
        for k in purged:
            items.pop(str(k), None)
        _recycle_save(items)
    return {"ok": True, "purged": purged}


# ------------------------------------------------------ GPU 温度（0.0.38）
# nvidia-smi 直读（驱动自带，零安装免管理员）→ LibreHardwareMonitor 共享内存
# 兜底（仅检测，数值解析未接、如实注明）→ 全无走「不可用」。
# 5 分钟缓存：不每次刷新都起进程；subprocess 全程 CREATE_NO_WINDOW 不闪黑框；
# 任何失败不抛异常（三态兜底纪律）。
_gpu_cache = {"ts": 0.0, "r": None, "proc_calls": 0}
_GPU_CACHE_S = 300


def _find_nvidia_smi():
    import shutil
    p = shutil.which("nvidia-smi")
    if p:
        return p
    for cand in (r"C:\Windows\System32\nvidia-smi.exe",
                 r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"):
        if os.path.isfile(cand):
            return cand
    return None


def _lhm_gpu_temp():
    """LibreHardwareMonitor 兜底：仅当它正跑着且共享内存开着才可能读到。
    本机无 LHM 场景实测不了 SMA 二进制解析，不写测不了的代码——
    检测到共享内存时如实返回「解析未接」，绝不编数。"""
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        for name in ("LibreHardwareMonitorLevel1", "LibreHardwareMonitor"):
            h = k32.OpenFileMappingW(0x0004, False, name)   # FILE_MAP_READ
            if h:
                k32.CloseHandle(h)
                return {"ok": False,
                        "error": "检测到 LibreHardwareMonitor 共享内存，"
                                 "数值解析未接（待有 LHM 实机后接）"}
        return None
    except Exception:
        return None


def gpu_temp_source():
    """GPU 温度＋占用。成功 {"ok":True,"temp":℃,"util":%,"via":"nvidia-smi",
    "proc_calls":真实进程调用次数}；失败 {"ok":False,"error":原因}。"""
    now = time.time()
    c = _gpu_cache
    if c["r"] is not None and now - c["ts"] < _GPU_CACHE_S:
        r = dict(c["r"])
        r["cached_s"] = round(now - c["ts"], 1)
        return r
    r = None
    smi = None
    try:
        smi = _find_nvidia_smi()
    except Exception:
        smi = None
    if smi:
        try:
            import subprocess
            out = subprocess.run(
                [smi, "--query-gpu=temperature.gpu,utilization.gpu",
                 "--format=csv,noheader"],
                capture_output=True, text=True, timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            c["proc_calls"] += 1
            line = (out.stdout or "").strip().splitlines()[0] \
                if (out.stdout or "").strip() else ""
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 2:
                temp = int(round(float(
                    parts[0].replace("C", "").replace("°", "").strip())))
                util = int("".join(ch for ch in parts[1] if ch.isdigit())
                           or 0)
                r = {"ok": True, "temp": temp, "util": util,
                     "via": "nvidia-smi", "smi_path": smi}
            else:
                r = {"ok": False,
                     "error": "nvidia-smi 输出解析失败：%r" % line}
        except Exception as e:
            r = {"ok": False, "error": "nvidia-smi 调用失败：%r" % e}
    if r is None or not r.get("ok"):
        lhm = _lhm_gpu_temp()
        if lhm is not None:
            r = lhm
    if r is None:
        r = {"ok": False, "error": "不可用（无 nvidia-smi / 未装监控组件）"}
    r["proc_calls"] = c["proc_calls"]   # 计数随缓存走（0.0.38 缓存取证）
    c["ts"] = now
    c["r"] = r
    out = dict(r)
    out["proc_calls"] = c["proc_calls"]
    return out


def disks_source():
    """本机真实固定盘枚举（0.0.40 照旧控制台多磁盘行）：C..Z 逐个试探，
    只列真实存在的盘；读不到的盘如实跳过并记原因，绝不装样子。"""
    out, skipped = [], []
    for ch in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        root = "%s:\\" % ch
        if not os.path.exists(root):
            continue
        try:
            t, u, _f = shutil.disk_usage(root)
            if t <= 0:
                continue
            out.append({"name": "%s:" % ch,
                        "total": round(t / 2 ** 30),
                        "used": round(u / 2 ** 30),
                        "pct": int(round(100.0 * u / t)) if t else 0})
        except Exception as e:
            skipped.append("%s: %r" % (ch, e))
    return {"ok": True, "disks": out, "skipped": skipped}


# ------------------------------------------------------ 系统状态详细（0.0.34）
def system_status_detailed():
    """CPU%/内存已用·总·%/磁盘C%/电池%/GPU温度（GPU 可能不可用）。"""
    try:
        import ctypes
        import ctypes.wintypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        mem = MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
        mem_used_gb = (mem.ullTotalPhys - mem.ullAvailPhys) / (1024 ** 3)
        mem_total_gb = mem.ullTotalPhys / (1024 ** 3)
        mem_pct = int(mem.dwMemoryLoad)

        # 磁盘 C
        import os
        c_total = c_free = 0
        try:
            import shutil
            c_total, _used, c_free = shutil.disk_usage("C:\\")
            c_pct = int((c_total - c_free) / c_total * 100) if c_total else 0
            c_used_gb = (c_total - c_free) / (1024 ** 3)
            c_total_gb = c_total / (1024 ** 3)
        except Exception:
            c_pct = c_used_gb = c_total_gb = 0

        # CPU（Windows API，零依赖）
        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLow", ctypes.c_ulong), ("dwHigh", ctypes.c_ulong)]

        idle1, kernel1, user1 = FILETIME(), FILETIME(), FILETIME()
        ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle1), ctypes.byref(kernel1), ctypes.byref(user1))
        time.sleep(0.3)
        idle2, kernel2, user2 = FILETIME(), FILETIME(), FILETIME()
        ctypes.windll.kernel32.GetSystemTimes(
            ctypes.byref(idle2), ctypes.byref(kernel2), ctypes.byref(user2))
        f = lambda ft: ft.dwHigh * 2 ** 32 + ft.dwLow
        idle_d = f(idle2) - f(idle1)
        total_d = (f(kernel2) - f(kernel1)) + (f(user2) - f(user1))
        cpu_pct = int(100 * (1 - idle_d / total_d)) if total_d > 0 else 0

        # 电池（0.0.39 修字段错位：原结构把 ACLineStatus 字节当 BatteryFlag、
        # 把 BatteryFlag 字节当 LifePercent 读——无电池台式机读出「1%」假数；
        # 现按 SYSTEM_POWER_STATUS 真实布局 12 字节重排，c_ubyte 无符号）
        class SYSPOWER(ctypes.Structure):
            _fields_ = [("ACLineStatus", ctypes.c_ubyte),
                        ("BatteryFlag", ctypes.c_ubyte),
                        ("BatteryLifePercent", ctypes.c_ubyte),
                        ("Reserved1", ctypes.c_ubyte),
                        ("BatteryLifeTime", ctypes.c_ulong),
                        ("BatteryFullLifeTime", ctypes.c_ulong)]

        sp = SYSPOWER()
        sp.BatteryLifePercent = 255
        ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(sp))
        has_batt = not (sp.BatteryFlag & 128 or sp.BatteryFlag == 255)
        if has_batt and sp.BatteryLifePercent <= 100:
            bat_pct = int(sp.BatteryLifePercent)
            if sp.ACLineStatus == 1:
                bat_txt = "已接电源 · %d%%" % bat_pct
            else:
                bat_txt = "%d%%" % bat_pct
        elif sp.ACLineStatus == 1:
            bat_pct = None
            bat_txt = "已连接电源 · --/--"   # 老板口径：台式机不显示 0%
        else:
            bat_pct = None
            bat_txt = "无电池 · --/--"

        # GPU 温度（0.0.38 起 gpu_temp_source 直读；这里保留三态字段）
        gpu_temp = None

        return {"ok": True, "cpu_pct": cpu_pct, "mem_pct": mem_pct,
                "mem_used": round(mem_used_gb, 1), "mem_total": round(mem_total_gb, 1),
                "disk_pct": c_pct, "disk_used": round(c_used_gb, 1),
                "disk_total": round(c_total_gb, 1),
                "battery": bat_txt, "battery_pct": bat_pct, "gpu_temp": gpu_temp,
        "disks": disks_source().get("disks", [])}
    except Exception as e:
        return {"ok": False, "error": repr(e)}


# ------------------------------------------------------ MESH 调度（0.0.34）
def mesh_dispatch_source():
    """MESH 调度计数与最近任务流水。读不到走三态。"""
    try:
        path = os.path.join(os.path.dirname(TODOS_DB), "mesh_tasks.json")
        if not os.path.isfile(path):
            alt = r"F:\Orangepi_number3\agent_state\mesh_tasks.json"
            if os.path.isfile(alt):
                path = alt
            else:
                return {"ok": False, "error": "mesh_tasks.json 不存在"}
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        # mesh_scheduler 真实格式是「task_id → 任务」字典（另有 _affinity 等
        # 非任务键，靠 task_id 识别）；旧列表格式兼容保留
        if isinstance(data, list):
            tasks = [t for t in data if isinstance(t, dict)]
        else:
            tasks = [t for t in data.values()
                     if isinstance(t, dict) and "task_id" in t]
        done = sum(1 for t in tasks if t.get("status") == "done")
        queued = sum(1 for t in tasks if t.get("status") in ("queued", "pending"))
        dispatched = sum(1 for t in tasks if t.get("status") == "dispatched")
        dead = sum(1 for t in tasks if t.get("status") in ("dead", "failed"))
        recent = []
        for t in sorted(tasks, key=lambda x: x.get("created_at", 0))[-8:]:
            recent.append({"action": t.get("cap") or t.get("action") or "?",
                           "status": t.get("status", "?"),
                           "target": t.get("assigned") or t.get("target")
                                     or t.get("device") or "待派"})
        return {"ok": True, "queued": queued, "dispatched": dispatched,
                "done": done, "dead": dead, "recent": recent}
    except Exception as e:
        return {"ok": False, "error": repr(e)}


def mesh_dispatch_test():
    """真派发一条测试任务（0.0.36 接线）：走 agent_state.mesh_scheduler 的
    真 submit（入队＋四因子仲裁，与板端心跳共用同一张 mesh_tasks.json）；
    打包环境导入不了命名空间包时，按同协议内联入队兜底。两种路都真写
    任务表、真改计数，绝不假报。"""
    before = mesh_dispatch_source()
    os.environ.setdefault("AGENT_STATE_DIR",
                          os.path.dirname(TODOS_DB))
    try:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if root not in sys.path:
            sys.path.insert(0, root)
        from agent_state import mesh_scheduler as MS
        ok, task, _created = MS.submit(
            "sensor.poll", {"note": "桌面 MESH 卡派发测试"}, deadline=60)
        return {"ok": bool(ok), "route": "mesh_scheduler",
                "task_id": task.get("task_id"), "status": task.get("status"),
                "assigned": task.get("assigned"),
                "before": before, "after": mesh_dispatch_source()}
    except Exception as e:
        try:
            path = os.path.join(os.path.dirname(TODOS_DB), "mesh_tasks.json")
            if not os.path.isfile(path):
                path = r"F:\Orangepi_number3\agent_state\mesh_tasks.json"
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                data = {t.get("task_id", str(i)): t
                        for i, t in enumerate(data) if isinstance(t, dict)}
            task = {"task_id": uuid.uuid4().hex[:12],
                    "cap": "sensor.poll",
                    "payload": {"note": "桌面 MESH 卡派发测试"},
                    "idempotency_key": uuid.uuid4().hex,
                    "meta": {}, "created_at": int(time.time()),
                    "deadline_s": 60, "status": "queued",
                    "dispatch_count": 0, "assigned": None, "history": []}
            data[task["task_id"]] = task
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
            return {"ok": True, "route": "inline",
                    "task_id": task["task_id"], "status": "queued",
                    "assigned": None,
                    "before": before, "after": mesh_dispatch_source()}
        except Exception as e2:
            return {"ok": False, "before": before,
                    "error": "派发失败：%r / %r" % (e, e2)}


# ------------------------------------------------------ 天气（0.0.34 联网功能）
# ------------------------------------------------------ 天气（0.0.36 中文+五天）
_WMO_ZH = {
    0: "晴", 1: "基本晴", 2: "局部多云", 3: "阴",
    45: "雾", 48: "冻雾",
    51: "毛毛雨", 53: "毛毛雨", 55: "大毛毛雨",
    56: "冻毛毛雨", 57: "强冻毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    66: "冻雨", 67: "强冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
    80: "小阵雨", 81: "阵雨", 82: "大阵雨",
    85: "小阵雪", 86: "大阵雪",
    95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "强雷阵雨伴冰雹",
}


# ------------------------------------------------------ 天气城市码与 IP 定位（0.0.36）
_CN_CITY_CODES = {
    "长沙": "101250101", "北京": "101010100", "上海": "101020100",
    "广州": "101280101", "深圳": "101280601", "杭州": "101210101",
    "武汉": "101200101", "南京": "101190101", "成都": "101270101",
    "重庆": "101040100", "西安": "101110101", "天津": "101030100",
}

# open-meteo 兜底用的城市经纬度（第三级数据源无城市码概念）
_CITY_COORDS = {
    "长沙": (28.23, 112.94), "北京": (39.90, 116.41), "上海": (31.23, 121.47),
    "广州": (23.13, 113.26), "深圳": (22.54, 114.06), "杭州": (30.27, 120.16),
    "武汉": (30.59, 114.31), "南京": (32.06, 118.80), "成都": (30.57, 104.07),
    "重庆": (29.56, 106.55), "西安": (34.34, 108.94), "天津": (39.34, 117.36),
}


def resolve_city(name):
    """城市名归一（去「市」后缀与空白）→ (归一名, 城市码)。查无返回 (None, None)。"""
    cn = str(name or "").strip()
    if cn.endswith("市"):
        cn = cn[:-1].strip()
    return cn, _CN_CITY_CODES.get(cn)


# 五接口降级链（0.0.47 老板令；本机 16:17 实测：ipip 181ms 通 / vore 932ms 通 /
# useragentinfo DNS 败 / qifu 404 / ip-api 超时——按此顺序降级，成功即用）
_IP_LOCATE_APIS = [
    ("ipip", "https://myip.ipip.net", "ipip_text"),
    ("useragentinfo", "https://ip.useragentinfo.com/json", "json_ua"),
    ("vore", "https://api.vore.top/api/IPdata", "json_vore"),
    ("qifu", "https://qifu-api.baidubce.com/ip/local/geo/v1/district",
     "json_qifu"),
    ("ip-api", "http://ip-api.com/json/?lang=zh-CN", "json_ipapi"),
]

_ISP_SUFFIX = ("电信", "联通", "移动", "铁通", "广电", "长城", "鹏博士")


def _read_system_proxy():
    """读 Windows 用户级系统代理（0.0.47）：开 → 供 urllib 带代理；关/无 → None。"""
    try:
        import winreg
        k = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            "Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings")
        en, _ = winreg.QueryValueEx(k, "ProxyEnable")
        try:
            sv, _ = winreg.QueryValueEx(k, "ProxyServer")
        except FileNotFoundError:
            sv = ""
        if en == 1 and sv:
            return {"http": "http://" + sv, "https": "http://" + sv,
                    "server": sv}
    except Exception:
        pass
    return None


def _norm_located_city(raw):
    """定位城市名归一：去省/市/区后缀、按空段取末个城市词（长沙/北京…）。"""
    t = re.sub("[省市区县]", "", str(raw or "").strip())
    toks = [x for x in t.split() if x]
    return toks[-1] if toks else t


def _city_from_ipip_text(text):
    """ipip 纯文本解析：『…来自于：中国 湖南 长沙 电信』→ 长沙（去运营商/中国）。"""
    m = re.search("来自于：\\s*(\\S.*)", str(text or ""))
    if not m:
        return ""
    toks = m.group(1).split()
    toks = [t for t in toks if not any(t.endswith(s) for s in _ISP_SUFFIX)]
    toks = [t for t in toks if t != "中国"]
    return toks[-1] if toks else ""


def ip_locate_city():
    """IP 归属地定位（0.0.47 五接口降级＋系统代理＋逐接口记录）：
    成功 {"ok": True, "city": 城市名, "log": [逐接口结果], "proxy_on": bool}
    全败 {"ok": False, "city": None, "log": [...], "error": 定位失败原因}
    XJ3_FAKE_OFFLINE=1 时模拟五接口全败（断网演示/探针用）。"""
    log = []
    if os.environ.get("XJ3_FAKE_OFFLINE") == "1":
        for name in ("ipip", "useragentinfo", "vore", "qifu", "ip-api"):
            log.append("%s → 失败（XJ3_FAKE_OFFLINE=1 模拟离线）" % name)
        return {"ok": False, "city": None, "log": log,
                "error": "定位失败（五个接口全试过）", "proxy_on": False}
    proxy = _read_system_proxy()
    if proxy:
        log.append("系统代理：开（请求已带代理，地址不打进日志）")
    else:
        log.append("系统代理：关（直连）")
    opener = None
    if proxy:
        try:
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": proxy["http"],
                                             "https": proxy["https"]}))
        except Exception:
            opener = None
    for name, url, kind in _IP_LOCATE_APIS:
        t0 = time.time()
        city = ""
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (xj3-loc/2.0)"})
            open_fn = opener.open if opener else urllib.request.urlopen
            with open_fn(req, timeout=3) as r:
                raw = r.read().decode("utf-8", "replace")
            ms = int((time.time() - t0) * 1000)
            if kind == "ipip_text":
                city = _city_from_ipip_text(raw)
            elif kind == "json_ua":
                city = json.loads(raw).get("city", "")
            elif kind == "json_vore":
                dd = json.loads(raw).get("ipdata", {})
                city = dd.get("info2") or dd.get("info3") or ""
            elif kind == "json_qifu":
                city = json.loads(raw).get("data", {}).get("city", "")
            elif kind == "json_ipapi":
                city = json.loads(raw).get("city", "")
            city = _norm_located_city(city)
            if city:
                log.append("%s → 成功(%dms)：定位到 %s" % (name, ms, city))
                return {"ok": True, "city": city, "log": log,
                        "proxy_on": bool(proxy)}
            log.append("%s → HTTP OK 但解析无城市(%dms)" % (name, ms))
        except Exception as e:
            ms = int((time.time() - t0) * 1000)
            log.append("%s → 失败(%dms)：%s" % (name, ms, type(e).__name__))
    return {"ok": False, "city": None, "log": log,
            "error": "定位失败（五个接口全试过）", "proxy_on": False}


def _weather_china_cn(city_code="101250101"):
    """中国天气网（t.weather.sojson.com）：免费无钥匙中文原生，15 天预报。
    城市代码见 _CN_CITY_CODES（长沙 101250101）。"""
    import urllib.request
    import json as _json
    import datetime
    try:
        url = ("http://t.weather.sojson.com/api/weather/city/%s" % city_code)
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (xj3-weather/1.0)"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = _json.loads(resp.read().decode("utf-8"))
        if data.get("status") != 200:
            return {"ok": False, "error": "status=%s" % data.get("status")}
        d = data.get("data", {})
        fc = d.get("forecast", [])
        cur_temp = d.get("wendu", "?")
        cur_desc = fc[0].get("type", "?") if fc else "?"
        humidity = d.get("shidu", "?").replace("%", "")
        wk = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        days = []
        for f_item in fc[:5]:
            ymd = f_item.get("ymd", "")
            try:
                dt = datetime.datetime.strptime(ymd, "%Y-%m-%d")
                day_name = wk[dt.weekday()]
            except Exception:
                day_name = f_item.get("date", "?")
            days.append({"day": day_name,
                         "desc": f_item.get("type", "?"),
                         "max": f_item.get("high", "").replace("高温 ", "").replace("℃", ""),
                         "min": f_item.get("low", "").replace("低温 ", "").replace("℃", "")})
        wind = (fc[0].get("fx", "?") + " " + fc[0].get("fl", "?")) if fc else "?"
        return {"ok": True, "temp": cur_temp, "desc": cur_desc,
                "humidity": humidity, "wind": wind, "days": days, "city": "长沙"}
    except Exception as e:
        return {"ok": False, "error": repr(e)}


def weather_source(city="长沙"):
    """天气适配层（0.0.36 四级降级，城市可切换）：
    中国天气网 → 和风 QWeather（有 Key 时）→ open-meteo → 全败三态。
    卡上标出当前数据源名；查无此城如实报「没找到」，绝不拿别城的数冒充。"""
    cn, code = resolve_city(city)
    if not code:
        return {"ok": False, "source": "无", "city": str(city or ""),
                "error": "没找到这个城市，试试：北京 / 上海 / 长沙"}
    r = _weather_china_cn(code)
    if r.get("ok"):
        r["source"] = "中国天气网"
        r["city"] = cn
        return r
    key = os.environ.get("QWEATHER_KEY", "")
    if key:
        r = _weather_qweather(cn, key)
        if r.get("ok"):
            r["source"] = "qweather"
            return r
    r = _weather_open_meteo(cn)
    if r.get("ok"):
        r["source"] = "open-meteo"
        r["city"] = cn
        return r
    return {"ok": False, "error": "联网功能，现在拿不到（全部数据源失败）",
            "source": "无", "city": cn}


def _weather_qweather(city, key):
    """和风天气 QWeather：GeoAPI 查 ID → now + 3d 预报（中文原生）。"""
    import urllib.request
    import json as _json
    try:
        geo_url = ("https://geoapi.qweather.com/v2/city/lookup"
                   "?location=%s&key=%s" % (urllib.parse.quote(city), key))
        req = urllib.request.Request(geo_url, headers={
            "User-Agent": "Mozilla/5.0 (xj3-weather/1.0)"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            geo = _json.loads(resp.read().decode("utf-8"))
        loc_id = geo["location"][0]["id"]
        now_url = ("https://devapi.qweather.com/v7/weather/now"
                   "?location=%s&key=%s" % (loc_id, key))
        req = urllib.request.Request(now_url, headers={
            "User-Agent": "Mozilla/5.0 (xj3-weather/1.0)"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            now = _json.loads(resp.read().decode("utf-8"))
        daily_url = ("https://devapi.qweather.com/v7/weather/3d"
                     "?location=%s&key=%s" % (loc_id, key))
        req = urllib.request.Request(daily_url, headers={
            "User-Agent": "Mozilla/5.0 (xj3-weather/1.0)"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            daily = _json.loads(resp.read().decode("utf-8"))
        now_d = now.get("now", {})
        import datetime
        wk = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        days = []
        for d in daily.get("daily", [])[:5]:
            dt = datetime.datetime.strptime(d.get("fxDate", ""), "%Y-%m-%d")
            days.append({"day": wk[dt.weekday()], "desc": d.get("textDay", "?"),
                         "max": d.get("tempMax", "?"), "min": d.get("tempMin", "?")})
        return {"ok": True, "temp": now_d.get("temp", "?"),
                "desc": now_d.get("text", "?"),
                "feels": now_d.get("feelsLike", "?"),   # 0.0.63 乙案指标条
                "humidity": now_d.get("humidity", "?"),
                "wind": now_d.get("windSpeed", "?") + " km/h",
                "days": days, "city": city}
    except Exception as e:
        return {"ok": False, "error": "QWeather: %s" % repr(e)}


def _weather_open_meteo(city="长沙"):
    """兜底：open-meteo 免费接口（零钥匙），中文天气词＋五天预报。"""
    import urllib.request
    import json as _json
    try:
        lat, lon = _CITY_COORDS.get(city, (None, None))
        if lat is None:
            return {"ok": False,
                    "error": "没找到这个城市，试试：北京 / 上海 / 长沙"}
        url = ("https://api.open-meteo.com/v1/forecast"
               "?latitude=%s&longitude=%s"
               "&current=temperature_2m,apparent_temperature,"
               "relative_humidity_2m,wind_speed_10m,weather_code"
               "&daily=temperature_2m_max,temperature_2m_min,weather_code"
               "&timezone=auto&forecast_days=7"
               % (lat, lon))
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (xj3-weather/1.0)"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = _json.loads(resp.read().decode("utf-8"))
        cur = data.get("current", {})
        temp_c = round(cur.get("temperature_2m", 0))
        wcode = cur.get("weather_code", 0)
        desc = _WMO_ZH.get(wcode, "未知(%d)" % wcode)
        humidity = cur.get("relative_humidity_2m", "?")
        wind = round(cur.get("wind_speed_10m", 0))
        daily = data.get("daily", {})
        dates = daily.get("time", [])
        tmax = daily.get("temperature_2m_max", [])
        tmin = daily.get("temperature_2m_min", [])
        wcodes = daily.get("weather_code", [])
        wk = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        days = []
        import datetime
        for i in range(min(len(dates), 5)):
            dt = datetime.datetime.strptime(dates[i], "%Y-%m-%d")
            days.append({"day": wk[dt.weekday()],
                         "desc": _WMO_ZH.get(wcodes[i], "?") if i < len(wcodes) else "?",
                         "max": tmax[i] if i < len(tmax) else "?",
                         "min": tmin[i] if i < len(tmin) else "?"})
        try:
            feels = round(float(cur.get("apparent_temperature", temp_c)))
        except Exception:
            feels = temp_c   # 0.0.63 乙案指标条（中国天气网源无此字段，卡上回落实时温）
        return {"ok": True, "temp": temp_c, "desc": desc, "feels": feels,
                "humidity": humidity, "wind": "%d km/h" % wind,
                "days": days, "city": city}
    except Exception as e:
        return {"ok": False, "error": "联网功能，现在拿不到（%s）" % type(e).__name__}




