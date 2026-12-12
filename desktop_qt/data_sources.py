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
import threading
import time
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
    """生产待办库只读：未完成条目（前 6 条）+ 计数。"""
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
            "WHERE status='pending' ORDER BY pin DESC, id DESC LIMIT 12").fetchall()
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




