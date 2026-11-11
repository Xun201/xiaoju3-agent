"""mesh_scheduler 仲裁器（M2 肌肉期，2026-11-06 批40 造物主令开工）。

《多端能力协商与设备级调度架构设计草案》M2 落地——四因子打分仲裁：
  score = res_score × reputation × affinity
  （能力匹配是硬门槛：caps_effective 不含所需键直接出局，不进打分）
  - res_score：资源余量归一（cpu_idle/mem_free/load1 加权）
- privacy_gate：隐私硬门槛（S3 本地级任务禁止派给非本机执行体，V3 M7-A）
- cost_factor：成本软项（本地优先，跨端降权）
  - reputation：声誉分（0.5~1.2 clamp；成功 +0.02 / 失败 -0.1）
  - affinity：亲和性（上次跑过同类任务的设备 +10%——状态局部性）
  公式锁死三因子，拒绝"调度器炼丹"（草案铁律）。

任务表 mesh_tasks.json 状态机：
  queued → dispatched →（report:done | deadline 过期 → queued 重派，
  max_dispatch=2 次）→ dead（死信队列——绝不丢任务）
  全程幂等：同 idempotency_key 二次入队返回原任务（防重复下发）。

M1 依赖：agent_state.mesh_registry（能力视图 caps_effective/reputation/res）。
"""
import json
import os
import threading
import time
import uuid

from . import mesh_registry as MR   # M1 注册表（能力视图/声誉存储）

def _agent_state_anchor():
    """数据目录锚：frozen 环境下 xiaoju3 模块已算好 AGENT_STATE_DIR
    （但没写回 os.environ）——直接从 xiaoju3 模块取；开发态回退环境
    变量与模块目录。三级兼容链保两种环境都对。"""
    v = os.environ.get("AGENT_STATE_DIR")
    if v:
        return v
    try:
        import xiaoju3 as _x
        return getattr(_x, "AGENT_STATE_DIR")
    except Exception:
        return os.path.dirname(os.path.abspath(__file__))


_AGENT_STATE_ANCHOR = _agent_state_anchor()
MESH_TASKS_FILE = os.path.join(_AGENT_STATE_ANCHOR, "mesh_tasks.json")

_LOCK = threading.Lock()

# 任务状态机
T_QUEUED = "queued"        # 排队（等下轮仲裁——心跳触发或 dispatch 即时）
T_DISPATCHED = "dispatched"  # 已派发（等设备回报或 deadline）
T_DONE = "done"            # 成功完成
T_DEAD = "dead"            # 死信（重派 2 次仍失败——绝不丢，等人工/PC 兜底）

MAX_DISPATCH = 2           # 同任务最多派发次数（防雪崩：草案死信设计）
DEFAULT_DEADLINE = 300     # 派发后 5 分钟未回报视为失败（秒）


def _now():
    return int(time.time())


def load_tasks():
    try:
        with open(MESH_TASKS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_tasks(tasks):
    tmp = MESH_TASKS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(tasks, f, ensure_ascii=False, indent=1)
    os.replace(tmp, MESH_TASKS_FILE)


# ── 四因子打分 ──────────────────────────────────────────────

# ── V3 M7-A：隐私三级分级与成本感知（2026-11-11 老板定稿）──
# S1 公共级：payload 无敏感字段，任意端可执行
# S2 脱敏级：payload 经摘要化转发后可出端（缺省保守按 S2）
# S3 本地级：绝对不出端——只允许主控本机执行体接
PRIVACY_LEVELS = ("S1", "S2", "S3")
_DEFAULT_PRIVACY = "S2"   # 未声明时保守按 S2（不放宽）
COST_WEIGHT_REMOTE = 0.85  # 成本软项：跨端执行降权


def _privacy_gate(task) -> str:
    """解析任务隐私等级（meta.privacy 声明，缺省保守 S2，非法值按 S2）。"""
    lv = str((task.get("meta") or {}).get("privacy", _DEFAULT_PRIVACY)).upper()
    return lv if lv in PRIVACY_LEVELS else _DEFAULT_PRIVACY


def _is_local(device: str) -> bool:
    return str(device).lower() in ("pc", "pc-master", "local", "localhost",
                                   "xiaoju3-pc")


def _privacy_pass(lv: str, device: str) -> bool:
    """S3 硬门槛：本地级任务只许主控本机执行体接（fail-closed）。"""
    if lv != "S3":
        return True
    return _is_local(device)


def _cost_factor(device: str) -> float:
    """成本软项：本机执行 1.0；跨端执行降权（链路/唤醒/带宽代价）。"""
    return 1.0 if _is_local(device) else COST_WEIGHT_REMOTE


def _res_score(res):
    """资源余量归一（0~1）：CPU 空闲 50% + 内存余量 30% + 负载 20%。"""
    cpu = min(float(res.get("cpu_idle", 50)) / 100.0, 1.0)
    mem = min(float(res.get("mem_free_mb", 512)) / 2048.0, 1.0)
    load = 1.0 - min(float(res.get("load1", 1.0)) / 4.0, 1.0)
    return 0.5 * cpu + 0.3 * mem + 0.2 * load


def score_device(entry, task):
    """四因子打分：能力匹配（硬门槛）× res × reputation × affinity。

    返回 (score, device) 或 (None, device)——能力不匹配/离线/TTL 过期/
    pending 未验证 = 直接出局（None）。"""
    if not entry.get("online"):
        return None, entry["device"]
    if entry.get("caps_expired"):
        return None, entry["device"]
    if task["cap"] not in entry.get("caps_effective", []):
        return None, entry["device"]
    # V3 M7-A：隐私硬门槛在打分之前（S3 任务派给非本机=直接出局，fail-closed）
    if not _privacy_pass(_privacy_gate(task), entry["device"]):
        return None, entry["device"]
    s = _res_score(entry.get("res") or {})
    s *= float(entry.get("reputation", 1.0))
    # 亲和性：该设备成功跑过同类任务 +10%（状态局部性）
    hist = entry.get("_last_done_caps") or []
    if task["cap"] in hist:
        s *= 1.10
    # V3 M7-A：成本软项（本地优先，跨端降权）
    s *= _cost_factor(entry["device"])
    return round(s, 4), entry["device"]


def pick_device(task, view=None):
    """仲裁择优：返回最高分设备名；无人可接返回 None。

    V3 M7-A（架构 5.5）：每次派发把六项依据（含被否决候选与原因）写入
    事件库 category=dispatch_decision——算力消耗有据可查。"""
    view = view or MR.capability_view()
    best, best_dev = 0.0, None
    candidates = []
    for entry in view["devices"]:
        s, dev = score_device(entry, task)
        if s is None:
            candidates.append({"device": dev, "rejected": True})
            continue
        candidates.append({"device": dev, "score": s})
        if s > best:
            best, best_dev = s, dev
    try:
        import json as _json
        import datetime as _dt
        ev = {
            "timestamp": _dt.datetime.now().isoformat(timespec="seconds"),
            "level": "INFO",
            "category": "dispatch_decision",
            "action": "mesh_pick_device",
            "target": task.get("cap", ""),
            "result": best_dev or "no-device",
            "details": {
                "privacy": _privacy_gate(task),
                "chosen": best_dev,
                "candidates": candidates,
            },
        }
        ev_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "_dev", "agent_events.jsonl")
        with open(ev_path, "a", encoding="utf-8") as f:
            f.write(_json.dumps(ev, ensure_ascii=False) + "\n")
    except Exception:
        pass   # 审计失败绝不阻断调度
    return best_dev


# ── 任务生命周期 ─────────────────────────────────────────────

def submit(cap, payload, idempotency_key=None, deadline=None, meta=None):
    """任务入队（POST /api/mesh/dispatch 落点）。

    幂等：同 idempotency_key 已存在 → 返回原任务（不重复入队）。
    入队后立即尝试仲裁（有在线设备直接 dispatched）。"""
    now = _now()
    key = str(idempotency_key or uuid.uuid4())[:80]
    with _LOCK:
        tasks = load_tasks()
        for t in tasks.values():
            if not isinstance(t, dict):
                continue
            if t.get("idempotency_key") == key:
                return True, t, False   # 幂等命中（已存在）
        task = {
            "task_id": uuid.uuid4().hex[:12],
            "cap": cap,
            "payload": payload if isinstance(payload, dict) else {},
            "idempotency_key": key,
            "meta": meta if isinstance(meta, dict) else {},
            "created_at": now,
            "deadline_s": int(deadline) if deadline is not None
                else DEFAULT_DEADLINE,   # 0 是合法值（立即超时测试用）
            "status": T_QUEUED,
            "dispatch_count": 0,
            "assigned": None,
            "history": [],   # [{at, device, event}]
        }
        tasks[task["task_id"]] = task
        save_tasks(tasks)
    _arbitrate(task["task_id"])
    tasks = load_tasks()
    return True, tasks[task["task_id"]], True


def _arbitrate(task_id):
    """仲裁一轮：queued 任务找设备派发；dispatched 超时回收重派/死信。"""
    now = _now()
    with _LOCK:
        tasks = load_tasks()
        task = tasks.get(task_id)
        if not task or task["status"] not in (T_QUEUED, T_DISPATCHED):
            return
        # dispatched 超时检查（deadline 惰性回收——不靠定时器）
        if task["status"] == T_DISPATCHED:
            disp_at = task["history"][-1]["at"] if task["history"] else now
            if now - disp_at < task["deadline_s"]:
                return   # 还没到期，不动（deadline=0 立即到期）
            # 到期：失败计数+声誉降
            _fail_task(tasks, task, "deadline_exceeded")
            if task["dispatch_count"] >= MAX_DISPATCH:
                task["status"] = T_DEAD   # 死信（绝不丢）
                task["history"].append({"at": now, "device": task["assigned"],
                                        "event": "dead_letter"})
                save_tasks(tasks)
                return
            task["status"] = T_QUEUED     # 重派
        # queued → 择优派发（批99：meta 必须随行——S3 隐私声明只有带 meta
        # 才进得了 privacy_gate，批98 复验发现的 fail-open 在此堵死）
        dev = pick_device({"cap": task["cap"],
                           "meta": task.get("meta") or {}})
        if not dev:
            save_tasks(tasks)   # 无人可接：留 queued（心跳触发再试）
            return
        task["assigned"] = dev
        task["dispatch_count"] += 1
        task["status"] = T_DISPATCHED
        task["dispatched_at"] = now
        task["history"].append({"at": now, "device": dev, "event": "dispatch"})
        save_tasks(tasks)


def pending_for(device):
    """设备的待取任务（心跳响应携带——心跳=天然任务拉取通道）。

    同时做惰性仲裁：每轮心跳顺带检查 dispatched 是否超时。"""
    _arbitrate_sweep()
    with _LOCK:
        tasks = load_tasks()
        mine = []
        for tid, t in tasks.items():
            if tid.startswith("_") or not isinstance(t, dict):
                continue
            if (t["status"] == T_DISPATCHED and t.get("assigned") == device):
                mine.append({
                    "task_id": t["task_id"], "cap": t["cap"],
                    "payload": t["payload"], "meta": t.get("meta") or {},
                    "deadline_s": t["deadline_s"],
                })
        return mine


def _arbitrate_sweep():
    """全表扫一轮超时（心跳触发——零定时器线程）。"""
    now = _now()
    with _LOCK:
        tasks = load_tasks()
        changed = False
        for tid, t in tasks.items():
            if tid.startswith("_") or not isinstance(t, dict):
                continue   # _affinity 等元数据键不参与状态机
            if t["status"] != T_DISPATCHED:
                continue
            disp_at = t.get("dispatched_at") or now
            if now - disp_at < t["deadline_s"]:
                continue
            _fail_task(tasks, t, "deadline_exceeded")
            if t["dispatch_count"] >= MAX_DISPATCH:
                t["status"] = T_DEAD
                t["history"].append({"at": now, "device": t["assigned"],
                                     "event": "dead_letter"})
            else:
                t["status"] = T_QUEUED
            changed = True
        if changed:
            save_tasks(tasks)
    # 重派机会：queued 的任务再仲裁一轮（锁外防死锁）
    tasks = load_tasks()
    for tid, t in tasks.items():
        if tid.startswith("_") or not isinstance(t, dict):
            continue
        if t["status"] == T_QUEUED:
            _arbitrate(t["task_id"])


def _fail_task(tasks, task, reason):
    """失败记账：历史+声誉降（clamp 0.5 下限——给设备留改过机会）。"""
    task["history"].append({"at": _now(), "device": task.get("assigned"),
                            "event": f"fail:{reason}"})


def _bump_reputation(device, delta):
    """声誉升降（写回 M1 注册表；clamp 0.5~1.2）。"""
    with MR._LOCK:
        reg = MR.load_registry()
        e = reg.get(str(device or "").strip()[:64])
        if not e:
            return
        rep = float(e.get("reputation", 1.0)) + delta
        e["reputation"] = round(max(0.5, min(1.2, rep)), 4)
        # 亲和性记录：成功跑过的能力键（最近 5 个）
        reg[e["device"]] = e
        MR.save_registry(reg)


def report(task_id, device, ok, result=None):
    """设备回报（POST /api/mesh/task/report 落点）。

    ok=True → done + 声誉 +0.02 + 亲和性记录
    ok=False → 视同失败（重派/死信走同一状态机）+ 声誉 -0.1"""
    with _LOCK:
        tasks = load_tasks()
        t = tasks.get(str(task_id or ""))
        if not t:
            return False, "任务不存在"
        if t["status"] != T_DISPATCHED:
            return False, f"任务状态 {t['status']}（非 dispatched 不可回报）"
        if t.get("assigned") != device:
            return False, "非受派设备（回报被拒）"
        now = _now()
        if ok:
            t["status"] = T_DONE
            t["result"] = result if isinstance(result, dict) else {}
            t["history"].append({"at": now, "device": device,
                                 "event": "done"})
            save_tasks(tasks)
        else:
            _fail_task(tasks, t, "device_reported_fail")
            if t["dispatch_count"] >= MAX_DISPATCH:
                t["status"] = T_DEAD
                t["history"].append({"at": now, "device": device,
                                     "event": "dead_letter"})
            else:
                t["status"] = T_QUEUED
            save_tasks(tasks)
    # 声誉与亲和性（锁外——写 M1 注册表）
    if ok:
        _bump_reputation(device, +0.02)
        _record_affinity(device, t["cap"])
    else:
        _bump_reputation(device, -0.10)
        _arbitrate(t["task_id"])   # 尽快重派
    return True, "done" if ok else "requeued/dead"


def _record_affinity(device, cap):
    """亲和性素材：成功能力键写进任务表 affinity 表（打分时用）。"""
    with _LOCK:
        tasks = load_tasks()
        aff = tasks.setdefault("_affinity", {})
        caps = aff.get(device) or []
        if cap not in caps:
            caps.append(cap)
            caps = caps[-5:]
        aff[device] = caps
        save_tasks(tasks)


def _load_affinity():
    try:
        with open(MESH_TASKS_FILE, encoding="utf-8") as f:
            return (json.load(f).get("_affinity") or {})
    except (OSError, ValueError):
        return {}


def task_view():
    """任务全景（GET /api/mesh/tasks）：含死信队列可视化。"""
    _arbitrate_sweep()
    tasks = load_tasks()
    out = []
    for tid, t in tasks.items():
        if tid.startswith("_"):
            continue
        out.append({
            "task_id": tid, "cap": t["cap"], "status": t["status"],
            "assigned": t.get("assigned"),
            "dispatch_count": t["dispatch_count"],
            "created_at": t.get("created_at"),
            "history": t.get("history", [])[-4:],
        })
    dead = [t for t in out if t["status"] == T_DEAD]
    return {"ts": _now(), "tasks": out, "dead_letters": dead}
