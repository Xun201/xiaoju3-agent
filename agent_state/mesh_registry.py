"""device_mesh 注册表（M1 脊柱期，2026-11-06 批39 老板批复开工）。

《多端能力协商与设备级调度架构设计草案》M1 落地——设备能力注册表：
  - 存储：agent_state/device_mesh.json（原子写，tmp+os.replace）
  - 能力白名单：6 键初始集（大当家拍板，严禁野键泛滥）
  - 信任分级：self 自报级（传感器等，自报即信）/ pending→verified
    认证级（未来 llm.local 等，PC 下发探针验证才进表——防低配设备吹牛）
  - TTL：注册声明 TTL，过期=能力过期（心跳只续 last_seen 不自动续能力）
  - 能力指纹：caps_hash——心跳携带，指纹变化才重传全量（省流）
  - 自治边界：autonomy="local_automaton"（大当家拍板：PC 关机时允许
    极轻量本地规则如温度蜂鸣/继电器；严禁断网态调用大模型/生成新复杂任务）

M2 仲裁器消费本表做四因子打分（能力匹配×资源余量×声誉×亲和性）。
"""
import hashlib
import json
import os
import threading
import time

# ── 大当家拍板的 6 键初始集（严禁野键泛滥；新硬件须经审批加键）──
MESH_CAP_ALLOWLIST = (
    "sensor.poll",    # 传感器轮询（自报级）
    "timer.cron",     # 定时任务（自报级）
    "notify.push",    # 消息推送（自报级）
    "io.gpio",        # GPIO 继电器/蜂鸣（自报级）
    "tts.local",      # 本地 TTS（认证级：PC 探针验证延迟/音质）
    "asr.embedded",   # 嵌入式 ASR（认证级：PC 探针验证准确率）
)

# 认证级能力键（注册时信任=pending，需 PC 下发探针验证后才 verified）
MESH_CAP_VERIFIED_REQUIRED = ("tts.local", "asr.embedded")

# 自治模式档位（大当家 2026-11-06 拍板边界）
MESH_AUTONOMY_LEVELS = ("none", "local_automaton")

# 数据目录锚：优先 AGENT_STATE_DIR 环境变量（生产 frozen 环境由
# xiaoju3 设定）；回退模块目录（开发态）。PyInstaller 下模块 __file__
# 在 _internal/agent_state（不存在），必须用数据目录。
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
MESH_REGISTRY_FILE = os.path.join(_AGENT_STATE_ANCHOR, "device_mesh.json")

_LOCK = threading.Lock()
_DEFAULT_TTL = 86400   # 能力声明默认 24h（过期须重注册，防陈旧能力）


def caps_hash(caps, res=None):
    """能力指纹：caps 排序 + res 归一 → sha1 前 12 位。

    心跳携带指纹，与注册表比对——一致则只续 last_seen（零全量重传），
    不一致才要求设备重传全量（省流，30s 心跳不浪费带宽）。"""
    norm = json.dumps({"caps": sorted(caps or []),
                       "res": res or {}}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def _now():
    return int(time.time())


def load_registry():
    """读注册表（损坏/缺失返回空表）。

    [批49+++ trust 防呆·2026-11-07 秘书工单] 2026-11-07 18:0x 事故：手工
    修声誉时把 trust（per-cap dict）误覆盖为 float 1.0 → capability_view
    的 `(e.get("trust") or {}).get(c)` 对 float 真值调 .get() →
    AttributeError → /api/mesh/devices 500。防呆：读入时逐条目矫正类型
    ——trust 非 dict → 置 {}（按 caps 重建 self 语义）、reputation 非
    float/int → 置 1.0、caps 非 list → 置 []。坏类型不落盘扩散，接口
    恒 200；原始文件不动（下次 register 覆写自愈）。"""
    try:
        with open(MESH_REGISTRY_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        for e in data.values():
            if not isinstance(e, dict):
                continue
            tr = e.get("trust")
            if not isinstance(tr, dict):
                caps = e.get("caps") if isinstance(e.get("caps"), list) else []
                e["trust"] = {c: ("pending" if c in MESH_CAP_VERIFIED_REQUIRED
                                  else "self") for c in caps}
            rep = e.get("reputation")
            if not isinstance(rep, (int, float)) or isinstance(rep, bool):
                e["reputation"] = 1.0
            if not isinstance(e.get("caps"), list):
                e["caps"] = []
        return data
    except (OSError, ValueError):
        return {}


def save_registry(registry):
    """原子写注册表（tmp+replace，防半写损坏）。

    [批49+++ 双保险·秘书工单] 写前类型校验：trust 必须 dict、reputation
    必须 int/float、caps 必须 list——类型不对**拒绝落盘**并抛
    TypeError（调用方可见），坏数据不再静默扩散（load 层矫正是第二道墙，
    见 load_registry 注释：读时容错防崩接口，写时拒绝防落盘）。"""
    for device, e in registry.items():
        if not isinstance(e, dict):
            continue
        tr = e.get("trust")
        if tr is not None and not isinstance(tr, dict):
            raise TypeError(
                "save_registry: %s.trust 必须 dict（per-cap 分级），"
                "收到 %r——疑似 reputation 误写（float）" % (device, tr))
        rep = e.get("reputation")
        if rep is not None and (not isinstance(rep, (int, float))
                                or isinstance(rep, bool)):
            raise TypeError(
                "save_registry: %s.reputation 必须 float，收到 %r"
                % (device, rep))
        if e.get("caps") is not None and not isinstance(e.get("caps"), list):
            raise TypeError(
                "save_registry: %s.caps 必须 list，收到 %r"
                % (device, e.get("caps")))
    tmp = MESH_REGISTRY_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(registry, f, ensure_ascii=False, indent=1)
    os.replace(tmp, MESH_REGISTRY_FILE)


def register(device, caps, res=None, ttl=None, autonomy="local_automaton",
             level="L0", meta=None):
    """设备注册/更新（POST /api/mesh/register 落点）。

    返回 (ok, entry_or_error)：
      - 野键过滤：非白名单键直接拒（rejected_caps 回传让设备知道）
      - 信任分级：tts.local/asr.embedded → trust=pending（探针验证前
        仲裁器不给派认证级任务）；其余 → trust=self
      - autonomy 只认 local_automaton/none（边界白名单，防设备自报
        “全自治”越权——大当家红线：断网态严禁大模型）
    """
    device = str(device or "").strip()[:64]
    if not device:
        return False, "device 不能为空"
    caps_in = caps if isinstance(caps, list) else []
    # 野键过滤（保留下次审批空间：拒绝即拒绝，不静默丢弃——设备能感知）
    rejected = [c for c in caps_in if c not in MESH_CAP_ALLOWLIST]
    clean_caps = [c for c in caps_in if c in MESH_CAP_ALLOWLIST]
    if autonomy not in MESH_AUTONOMY_LEVELS:
        return False, f"autonomy 非法（仅 {MESH_AUTONOMY_LEVELS}）"
    res = res if isinstance(res, dict) else {}
    # res 白名单归一（只收数值型余量键，防任意结构注入）
    res_clean = {}
    for k in ("cpu_idle", "mem_free_mb", "disk_free_mb", "battery_pct",
              "load1"):
        v = res.get(k)
        if isinstance(v, (int, float)) and 0 <= v < 1e9:
            res_clean[k] = round(float(v), 2)
    now = _now()
    entry = {
        "device": device,
        "level": str(level or "L0")[:4],
        "caps": clean_caps,
        "rejected_caps": rejected,
        # 认证级键信任挂 pending（探针验证升级 verified）
        "trust": {c: ("pending" if c in MESH_CAP_VERIFIED_REQUIRED else "self")
                  for c in clean_caps},
        "res": res_clean,
        "caps_hash": caps_hash(clean_caps, res_clean),
        "autonomy": autonomy,
        "meta": meta if isinstance(meta, dict) else {},
        "registered_at": now,
        "caps_ttl": int(ttl or _DEFAULT_TTL),
        "caps_expire_at": now + int(ttl or _DEFAULT_TTL),
        "last_seen": now,
    }
    with _LOCK:
        reg = load_registry()
        # 保留声誉分（M2 用；重注册不清零——声誉跨会话累积）
        old = reg.get(device) or {}
        entry["reputation"] = old.get("reputation", 1.0)
        reg[device] = entry
        save_registry(reg)
    return True, entry


def touch(device, fingerprint=None, res=None):
    """心跳续约（/api/l0/heartbeat 扩展路径）。

    指纹一致 → 只续 last_seen + res 余量（省流）；不一致 → 返回
    mismatch=True 让端点回传 full_sync 指令，设备下次心跳带全量。"""
    device = str(device or "").strip()[:64]
    now = _now()
    with _LOCK:
        reg = load_registry()
        entry = reg.get(device)
        if not entry:
            return False, "未注册（先 POST /api/mesh/register）"
        entry["last_seen"] = now
        # [批61 定时炸弹修复] 心跳续约顺带续 caps TTL——原实现只续
        # last_seen 不续 caps_expire_at，注册满 24h 后设备明明在线心跳
        # 正常，调度器 caps 硬门槛却永远出局（任务永远 queued，真机
        # 「一次发问出结果」被此坑拖死）。指纹一致=能力指纹没变，续约
        # 合理；指纹漂移走 mismatch→full_sync→重注册拿新 TTL。
        entry["caps_expire_at"] = now + int(entry.get("caps_ttl")
                                            or _DEFAULT_TTL)
        if isinstance(res, dict):
            for k in ("cpu_idle", "mem_free_mb", "disk_free_mb",
                      "battery_pct", "load1"):
                v = res.get(k)
                if isinstance(v, (int, float)) and 0 <= v < 1e9:
                    entry["res"][k] = round(float(v), 2)
            # 批163：sense_state（边缘哨兵 CNN 判定回传，批160/163）——
            # dict 形态直存；字段全是脱敏元数据（model_ver/how/label/
            # probs/window_min/ts），无进程名无窗口标题（批136/147 合规）。
            _sense = res.get("sense_state")
            if isinstance(_sense, dict):
                entry["res"]["sense_state"] = {
                    str(k)[:64]: (v if isinstance(v, (str, int, float))
                                  else str(v))
                    for k, v in list(_sense.items())[:8]}
        mismatch = (fingerprint is not None
                    and fingerprint != entry.get("caps_hash"))
        reg[device] = entry
        save_registry(reg)
    return True, {"mismatch": mismatch, "full_sync": mismatch}


def capability_view(online_window=90):
    """能力视图（GET /api/mesh/devices + M2 仲裁器数据源）。

    合并注册表与在线判定：
      online   = last_seen 距今 ≤ online_window（与心跳 90s 口径一致）
      caps_ok  = online 且未过 TTL（过期能力不参与调度）
      expirable 认证级 pending 键单独标出（仲裁器跳过）
    """
    prune_stale()   # [批42] 惰性清僵尸（48h 离线）——每次能力视图顺带
    now = _now()
    reg = load_registry()
    out = []
    for device, e in reg.items():
        stale = now - int(e.get("last_seen") or 0)
        online = 0 <= stale <= online_window
        expired = now > int(e.get("caps_expire_at") or 0)
        caps_effective = [
            c for c in (e.get("caps") or [])
            if not expired and (e.get("trust") or {}).get(c) != "pending"
        ]
        out.append({
            "device": device,
            "level": e.get("level", "L0"),
            "online": online,
            "stale": stale if stale >= 0 else -1,
            "caps_effective": caps_effective,   # 仲裁器只用这个
            "caps_registered": e.get("caps") or [],
            "caps_pending_verify": [c for c in (e.get("caps") or [])
                                    if (e.get("trust") or {}).get(c) == "pending"],
            "res": e.get("res") or {},
            "autonomy": e.get("autonomy", "none"),
            "reputation": e.get("reputation", 1.0),
            "caps_expired": expired,
        })
    return {"ts": now, "devices": out}


def prune_stale(max_offline_s=48 * 3600):
    """清僵尸节点（M3 批42）：离线超 48h 的设备移出注册表。

    真实设备重启后心跳恢复 last_seen 即回归——被 prune 只影响长期
    死亡的测试残留/退役硬件。capability_view 每次调用顺带执行（惰性，
    零定时器）。返回被清设备名列表。"""
    now = _now()
    removed = []
    with _LOCK:
        reg = load_registry()
        for dev in list(reg.keys()):
            if dev.startswith("_"):
                continue
            e = reg[dev]
            if not isinstance(e, dict):
                del reg[dev]
                continue
            last = int(e.get("last_seen") or 0)
            if last and now - last > max_offline_s:
                del reg[dev]
                removed.append(dev)
        if removed:
            save_registry(reg)
    return removed


def verify_capability(device, cap):
    """认证级能力验证通过（PC 探针验证后调用）——trust pending→verified。"""
    if cap not in MESH_CAP_VERIFIED_REQUIRED:
        return False, "非认证级键无需验证"
    with _LOCK:
        reg = load_registry()
        entry = reg.get(str(device or "").strip()[:64])
        if not entry:
            return False, "设备未注册"
        if cap not in (entry.get("caps") or []):
            return False, "设备未声明该能力"
        entry.setdefault("trust", {})[cap] = "verified"
        reg[entry["device"]] = entry
        save_registry(reg)
    return True, "verified"
