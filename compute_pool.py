# -*- coding: utf-8 -*-
"""算力池（批154 落地：任务画像打分器 + 宽限期可取消跨端派发）。

节点画像三来源：
- 本机 PC：psutil 实时采样（cpu_idle/mem_free/电池）；
- mesh 注册表：device_mesh.json 各设备 res 自报（sensor.poll 心跳回传）；
- 打分口径：能力命中 > 资源余量 > 电源稳定性（批152 PoC1 同款，电池
  <BATTERY_FLOOR_PCT 的节点自动退出候选池——手机省电保护）。

派发协议（安全阀，批154 落地）：
- 高危 cap（lease_manager.is_high_risk_cap）→ 拒绝走本通道，仍归 HITL 强确认；
- 普通任务：8s 宽限期 toast 可取消（cancel_pending），到期真派发；
- 同类任务记住选择：agent_state/compute_pool.json {cap: node_id}。
"""
import json
import os
import random
import threading

BATTERY_FLOOR_PCT = 30
GRACE_SECONDS = 8
SELF_NODE = "PC-main"
KV_FILE = "compute_pool.json"

_pending = {}          # dispatch_id -> {timer, task}
_kv_lock = threading.Lock()


# ── 节点画像 ──

def pc_profile():
    """本机 PC 画像（psutil 实时）。异常回退保守静态值。"""
    prof = {"node": SELF_NODE, "kind": "pc", "cpu_idle": 50.0,
            "mem_free_mb": 0, "power": "AC", "gpu": False, "battery_pct": None}
    try:
        import psutil
        prof["cpu_idle"] = round(100.0 - psutil.cpu_percent(interval=0.15), 1)
        prof["mem_free_mb"] = int(psutil.virtual_memory().available / 1048576)
        b = getattr(psutil, "sensors_battery", lambda: None)()
        if b is not None:
            prof["battery_pct"] = round(b.percent, 0)
            prof["power"] = "AC" if b.power_plugged else \
                "battery_%d" % round(b.percent)
    except Exception:
        pass
    return prof


def mesh_profiles():
    """mesh 注册表设备画像（res 自报字段；缺字段按 None 跳过打分）。"""
    try:
        from agent_state import mesh_registry as MR
        reg = MR.load_registry() if hasattr(MR, "load_registry") else None
        if reg is None and hasattr(MR, "_load_registry"):
            reg = MR._load_registry()
        if reg is None:
            import json as _j
            p = os.path.join("agent_state", "device_mesh.json")
            reg = _j.load(open(p, encoding="utf-8")) if os.path.isfile(p) else {}
        out = {}
        for dev, info in (reg or {}).items():
            caps = info.get("caps") or info.get("caps_effective") or []
            res = info.get("res") or {}
            out[dev] = {"node": dev, "kind": "mesh", "caps": caps,
                        "res": res, "online": info.get("online", True)}
        return out
    except Exception:
        return {}


def all_nodes():
    """全池画像列表（PC 自采 + mesh 自报）。"""
    nodes = [pc_profile()]
    for dev, info in mesh_profiles().items():
        if dev == SELF_NODE:
            continue
        res = info.get("res") or {}
        nodes.append({"node": dev, "kind": "mesh",
                      "cpu_idle": res.get("cpu_idle"),
                      "mem_free_mb": res.get("mem_free_mb"),
                      "battery_pct": res.get("battery_pct"),
                      "power": ("AC" if res.get("battery_pct") is None
                                else "battery_%s" % res.get("battery_pct")),
                      "caps": info.get("caps", []),
                      "online": info.get("online", True)})
    return nodes


# ── 打分器（批152 PoC1 口径）──

def score_node(node, need_mem_mb=500, long_task=True):
    """返回 (score|拒绝原因, 明细)。battery<floor 或 offline 直接淘汰。"""
    if node.get("node") != SELF_NODE and not node.get("online", True):
        return -999, "离线"
    b = node.get("battery_pct")
    if b is not None and b < BATTERY_FLOOR_PCT:
        return -999, "电量低于%d%%，退出候选池" % BATTERY_FLOOR_PCT
    mem = node.get("mem_free_mb")
    if mem is not None and mem < need_mem_mb:
        return -500, "内存不足(%sMB<%sMB)" % (mem, need_mem_mb)
    idle = node.get("cpu_idle")
    s = idle if isinstance(idle, (int, float)) else 50.0
    power = node.get("power", "AC")
    if long_task:
        s += 30 if power == "AC" else -40
    detail = "cpu_idle=%s power=%s" % (idle, power)
    return round(s, 1), detail


def pick_node(need_mem_mb=500, long_task=True, cap=None, nodes=None):
    """打分选节点；同类记住选择（KV）优先且仍过资源闸。返回 node 名或 None。"""
    nodes = nodes if nodes is not None else all_nodes()
    if cap:
        remembered = kv_get(cap)
        if remembered:
            for n in nodes:
                if n["node"] == remembered:
                    s, _d = score_node(n, need_mem_mb, long_task)
                    if s > 0:
                        return remembered
    ranked = []
    for n in nodes:
        s, d = score_node(n, need_mem_mb, long_task)
        ranked.append((s, n["node"], d))
    ranked.sort(reverse=True)
    return ranked[0][1] if ranked and ranked[0][0] > 0 else None


# ── 记住选择 KV ──

def _kv_path():
    try:
        from xiaoju3 import AGENT_STATE_DIR as d
        if d:
            return os.path.join(d, KV_FILE)
    except Exception:
        pass
    return os.path.join("agent_state", KV_FILE)


def kv_get(cap):
    try:
        return json.load(open(_kv_path(), encoding="utf-8")).get(cap)
    except Exception:
        return None


def kv_set(cap, node):
    with _kv_lock:
        try:
            p = _kv_path()
            data = {}
            if os.path.isfile(p):
                data = json.load(open(p, encoding="utf-8"))
            data[cap] = node
            json.dump(data, open(p, "w", encoding="utf-8"),
                      ensure_ascii=False, indent=1)
            return True
        except Exception:
            return False


# ── 宽限期可取消派发（安全阀） ──

def stage_dispatch(cap, payload, dispatch_fn, grace=GRACE_SECONDS):
    """普通任务宽限期派发：grace 秒后真派发；期间可 cancel。
    dispatch_fn(node, cap, payload)->bool 由调用方注入（真派发走
    mesh_scheduler.submit）。返回 dispatch_id 或 None（无可用节点）。"""
    node = pick_node(cap=cap)
    if not node:
        return None
    did = "%s-%d" % (cap.replace(".", "-"), random.randint(1000, 9999))
    _pending[did] = {"node": node, "cap": cap, "payload": payload}

    def _fire():
        info = _pending.get(did)
        if not info:
            return   # 已取消
        ok = dispatch_fn(info["node"], info["cap"], info["payload"])
        _pending.pop(did, None)
        try:
            import ui_events
            ui_events.publish(
                "pool_dispatched",
                text="任务 %s 已派发至 %s%s"
                     % (info["cap"], info["node"],
                        "" if ok else "（派发失败，可重试）"))
        except Exception:
            pass
    t = threading.Timer(grace, _fire)
    t.daemon = True
    _pending[did]["timer"] = t
    t.start()
    return did


def cancel_pending(did):
    """宽限期内取消（toast「点此可取消」的消费端）。返回是否取消成功。"""
    info = _pending.pop(did, None)
    if not info:
        return False
    t = info.get("timer")
    if t:
        t.cancel()
    try:
        import ui_events
        ui_events.publish("pool_dispatch_cancelled",
                          text="任务 %s 已取消（原定 %s）"
                               % (info["cap"], info["node"]))
    except Exception:
        pass
    return True


def pending_list():
    return [{"id": k, "node": v["node"], "cap": v["cap"]}
            for k, v in list(_pending.items())]


def reset_pending_for_tests():
    for did, info in list(_pending.items()):
        t = info.get("timer")
        if t:
            t.cancel()
    _pending.clear()
