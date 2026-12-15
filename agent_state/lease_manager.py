# -*- coding: utf-8 -*-
"""M7-B 租约认领机制（批97，架构 V3 5.6 定稿，2026-11-11 老板令）。

租约=「派活权」的借条，不是通行证。三条红线写死：
- 租约只转派活权——HITL 私钥与 creator 身份永不漂移（confirm() 唯一
  入口在 hitl_token.py，只认 Ed25519 私钥签名，租约不是凭据）；
- 租约凭证必须签名（无签名/错签名/过期=拒绝且落事件库）；
- PC 在线优先认领、离线交手机、香橙派只上报不认领。

状态机：unclaimed → claimed(holder, expires_at, renew_count) →
到期自动回收（惰性，不靠定时器）→ unclaimed。续租 renew_count 递增，
上限 RENEW_MAX 防永久霸占。

签名：复用 hitl_token 的 Ed25519 公钥注册表（零自研密码学铁律）——
租约签发方=持有注册私钥的设备（PC/手机），香橙派无私钥=签不出来。
payload 五元组 {task_id, holder, expires_at, renew_count, issued_at}
sorted-keys → base64 签名。
"""
import base64
import json
import os
import time

from hitl_token import (BadSignatureError, VerifyKey, load_pubkeys,
                        _log_event)

# 租约参数（架构 5.6 口径）
LEASE_TTL_S = 15 * 60        # PC 离线时手机拿 15 分钟临时租约
RENEW_MAX = 3                # 续租上限（防永久霸占）
ORANGEPI_DEVICE_PREFIX = "orangepi"   # 香橙派只上报不认领
PC_ONLINE_WINDOW_S = 90      # 保留：M7-B2 手机侧副本心跳窗口径（本模块暂不消费）

# PC 主控集合（代签资格白名单）——【测试/部署口径，非生产设备实名】：
# 生产注册表无 PC 设备条目（PC=主控不注册，2026-11-12 秘书复验实锤），
# 本集合只用于①测试构造②部署方经环境变量 XIAOJU3_PC_MASTERS 显式
# 覆盖为真实主控设备名（逗号分隔，大小写不敏感）。未覆盖时按缺省集合
# 保守放行自签/主控代签资格判定，签发资格本身仍被 Ed25519 验签硬闸兜底
# （无注册私钥=签不出来），不构成放权口子。
DEFAULT_PC_MASTERS = ("pc-master", "pc-main", "pc-s001")


def _pc_masters():
    v = os.environ.get("XIAOJU3_PC_MASTERS")
    if v:
        return tuple(x.strip().lower() for x in v.split(",") if x.strip())
    return DEFAULT_PC_MASTERS


def _is_pc_master(device):
    d = str(device or "").strip().lower()
    return d in _pc_masters()


def _same_device(a, b):
    return str(a or "").strip().lower() == str(b or "").strip().lower()


def _pc_master_online(now=None, registry=None):
    """PC 主控在线判定（批98 复验收正语义，架构 5.6 实现边界）。

    本模块跑在 PC 主进程内——进程活着=PC 在线，恒真；PC 不以 mesh
    设备身份注册（注册表里查 PC 条目=模型错误，2026-11-12 秘书复验
    实锤：包外 import mesh_registry 必失败→恒 True，可导入又无 PC
    条目→恒 False，两种形态各错一边）。

    registry 参数仅为向后兼容保留（调用方传入时：非空 registry 视为
    「手机侧副本视角」按 M7-B2 语义判——无 PC 主控条目=PC 离线；
    空/None=PC 进程内视角恒真）。「离线交手机」完整实现归 M7-B2
    手机侧组件（有自己的租约副本和时钟），不在 PC 模块内造假。"""
    del now   # 进程内视角无时钟语义；保留参数位兼容既有调用
    if registry:
        for dev in _pc_masters():
            e = registry.get(dev) or {}
            if e:
                return True   # 手机侧副本里有主控条目=主控可达
        return False
    return True

_LEASE_FILE = None


def _agent_state_anchor():
    """数据目录锚（批99 修正，同 mesh_scheduler 三级兼容链）：
    env AGENT_STATE_DIR → xiaoju3.AGENT_STATE_DIR（frozen 下 xiaoju3 已算好
    但不写回 os.environ）→ 模块目录回退。批97 旧写法 import paths 取
    paths.AGENT_STATE_DIR——paths 根本没有该属性，AttributeError 被
    _load() 静默吞掉=租约永远落不了盘（2026-11-12 接线探针实锤）。"""
    v = os.environ.get("AGENT_STATE_DIR")
    if v:
        return v
    try:
        import xiaoju3 as _x
        return getattr(_x, "AGENT_STATE_DIR")
    except Exception:
        return os.path.dirname(os.path.abspath(__file__))


def _lease_path():
    """租约持久化路径（agent_state/claim_lease.json，单租约白板）。"""
    global _LEASE_FILE
    if _LEASE_FILE is None:
        _LEASE_FILE = os.path.join(_agent_state_anchor(), "claim_lease.json")
    return _LEASE_FILE


def _set_lease_path(path):
    """测试注入钩子。"""
    global _LEASE_FILE
    _LEASE_FILE = path


def _now():
    return time.time()


def _load():
    p = _lease_path()
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save(data):
    p = _lease_path()
    os.makedirs(os.path.dirname(os.path.abspath(p)) or ".", exist_ok=True)
    tmp = p + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def sign_lease_payload(payload, signing_key_b64):
    """租约凭证签名：sorted-keys JSON → base64 Ed25519 签名。

    signing_key_b64=设备注册私钥（base64）。零自研密码学：PyNaCl 原生。"""
    import nacl.signing
    key = nacl.signing.SigningKey(base64.b64decode(signing_key_b64))
    msg = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    return base64.b64encode(key.sign(msg).signature).decode()


def verify_lease_signature(payload, signature_b64, pubkeys_path=None):
    """验签：payload 逐字节还原 → 注册公钥表逐设备试验。

    返回 (True, device_id) 或 (False, 原因)。无签名/错签名/无注册公钥
    一律 False，且调用方负责落事件库（本函数只判不记，记在 claim）。

    注意：本函数只回答「签名是不是注册设备签的」，签发资格（自签/代签
    授权）在 claim_lease 的 _check_binding 里判定——两层缺一不可。"""
    if not signature_b64:
        return False, "无签名"
    try:
        import nacl.signing
        vk_raw = base64.b64decode(signature_b64)   # 先验证签名是合法 base64
    except Exception as e:
        return False, "签名非 base64: %s" % type(e).__name__
    del vk_raw
    msg = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    try:
        pubkeys = load_pubkeys(path=pubkeys_path)
    except Exception as e:
        return False, "公钥表读取失败: %s" % type(e).__name__
    sig = base64.b64decode(signature_b64)
    for device_id, info in (pubkeys or {}).items():
        # 表形态：{device_id: {public_key: b64, revoked: bool, ...}}
        if not isinstance(info, dict) or info.get("revoked"):
            continue   # 已吊销设备=跳过（不验、不放行）
        pub_b64 = info.get("public_key")
        if not pub_b64:
            continue
        try:
            vk = nacl.signing.VerifyKey(base64.b64decode(pub_b64))
            vk.verify(msg, sig)
            return True, device_id
        except BadSignatureError:
            continue
        except Exception:
            continue
    return False, "无匹配注册公钥（伪造或未注册设备）"


def _check_binding(payload, signer, holder):
    """签发资格判定（架构 5.6 身份绑定，批98 补）：signer 与 holder 必须有
    授权关系——自签（holder 自己签）或 PC 主控代签。其余一律拒绝。

    返回 None（通过）或拒绝原因字符串。"""
    if _same_device(signer, holder):
        return None
    if _is_pc_master(signer):
        return None
    return ("身份绑定失败：签发方 %s 既非 holder 本人也无 PC 主控代签资格"
            % signer)


def claim_lease(holder, now=None, pubkeys_path=None,
                signature_b64=None, lease_ttl=LEASE_TTL_S,
                registry=None):
    """认领租约：无人持有/已过期 → 上锁给 holder；已被持 → 拒绝。

    安全闸（架构 5.6，批98 收严）：
    - 香橙派（orangepi*）只上报不认领——直接拒绝；
    - 租约凭证必须验签通过（签发方须持注册私钥）——伪造=拒绝+事件库留痕；
    - 身份绑定：自签或 PC 主控代签，其余拒绝（防香橙派私钥签给第三者）；
    - PC 在线（心跳 ≤90s）时只许 PC 主控认领——PC 优先实装。
    返回 (ok, reason)。"""
    now = now if now is not None else _now()
    if str(holder or "").startswith(ORANGEPI_DEVICE_PREFIX):
        _log_event("lease", "claim_rejected", "refused",
                   {"holder": holder,
                    "reason": "香橙派只上报不认领（架构 5.6）"})
        return False, "香橙派只上报不认领"

    data = _load()
    lease = data.get("lease")
    if lease and lease.get("expires_at", 0) > now:
        _log_event("lease", "claim_rejected", "held",
                   {"holder": lease.get("holder"),
                    "requested_by": holder,
                    "expires_at": lease.get("expires_at")})
        return False, "租约被 %s 持有（至 %s）" % (
            lease.get("holder"),
            time.strftime("%H:%M:%S", time.localtime(
                lease["expires_at"])))

    # 过期租约：先回收（惰性）再验签发新约
    payload = {"task_scope": data.get("task_scope") or "*",
               "holder": holder,
               "expires_at": int(now + lease_ttl),
               "renew_count": 0,
               "issued_at": int(now)}
    ok, who = verify_lease_signature(payload, signature_b64,
                                     pubkeys_path=pubkeys_path)
    if not ok:
        _log_event("lease", "claim_rejected", "bad-signature",
                   {"holder": holder, "reason": who})
        return False, "租约验签失败: %s" % who
    # 身份绑定：验签通过≠有资格签（香橙派私钥冒签给他人在此拦截）
    binding_err = _check_binding(payload, who, holder)
    if binding_err:
        _log_event("lease", "claim_rejected", "identity-binding",
                   {"holder": holder, "signed_by": who,
                    "reason": binding_err})
        return False, binding_err
    # PC 在线优先（批98 复验收正）：PC 进程内=在线恒真——非主控设备在
    # PC 本机认领一律拒绝（确认权/派活权源头都在主控）；「离线交手机」
    # 归 M7-B2 手机侧组件（带自己的租约副本视角），不在本模块造假。
    if not _is_pc_master(holder) and _pc_master_online(registry=registry):
        _log_event("lease", "claim_rejected", "pc-online-priority",
                   {"holder": holder, "signed_by": who})
        return False, "PC 主控在线（本机进程内），非主控设备不得认领租约"
    data["lease"] = payload
    data["signed_by"] = who
    data["signature"] = signature_b64
    _save(data)
    _log_event("lease", "claim_granted", "ok",
               {"holder": holder, "signed_by": who,
                "expires_at": payload["expires_at"]})
    return True, "租约授予 %s（%d 分钟，签发方 %s）" % (
        holder, lease_ttl // 60, who)


def renew_lease(holder, now=None, pubkeys_path=None, signature_b64=None,
                registry=None):
    """续租：renew_count+1（≤RENEW_MAX），到期时间顺延。伪造=拒绝留痕。

    批98 收严：续租凭证同样过身份绑定（自签/主控代签），签发方与原租约
    签发方不一致也要 PC 主控资格——防「验签过但资格不够」的横向渗透。"""
    now = now if now is not None else _now()
    data = _load()
    lease = data.get("lease")
    if not lease:
        return False, "无租约可续"
    if lease.get("expires_at", 0) <= now:
        _log_event("lease", "renew_rejected", "expired",
                   {"holder": holder})
        return False, "租约已过期（重新认领而非续租）"
    if lease.get("holder") != holder:
        _log_event("lease", "renew_rejected", "not-holder",
                   {"holder": holder, "actual": lease.get("holder")})
        return False, "租约被 %s 持有" % lease.get("holder")
    if int(lease.get("renew_count", 0)) >= RENEW_MAX:
        _log_event("lease", "renew_rejected", "max-reached",
                   {"holder": holder, "renew_count": lease.get("renew_count")})
        return False, "续租已达上限 %d 次（防永久霸占）" % RENEW_MAX
    payload = dict(lease)
    payload["expires_at"] = int(now + LEASE_TTL_S)
    payload["renew_count"] = int(lease.get("renew_count", 0)) + 1
    ok, who = verify_lease_signature(payload, signature_b64,
                                     pubkeys_path=pubkeys_path)
    if not ok:
        _log_event("lease", "renew_rejected", "bad-signature",
                   {"holder": holder, "reason": who})
        return False, "续租验签失败: %s" % who
    binding_err = _check_binding(payload, who, holder)
    if binding_err:
        _log_event("lease", "renew_rejected", "identity-binding",
                   {"holder": holder, "signed_by": who, "reason": binding_err})
        return False, binding_err
    data["lease"] = payload
    data["signed_by"] = who
    data["signature"] = signature_b64
    _save(data)
    _log_event("lease", "renew_granted", "ok",
               {"holder": holder, "renew_count": payload["renew_count"]})
    return True, "续租成功（第 %d 次，至 %s）" % (
        payload["renew_count"],
        time.strftime("%H:%M:%S", time.localtime(payload["expires_at"])))


def release_lease(holder, now=None):
    """主动释放（持有人本人或到期惰性回收）。"""
    now = now if now is not None else _now()
    data = _load()
    lease = data.get("lease")
    if not lease:
        return False, "无租约"
    if lease.get("holder") != holder and lease.get("expires_at", 0) > now:
        return False, "租约被 %s 持有" % lease.get("holder")
    _log_event("lease", "released", "ok", {"holder": lease.get("holder")})
    _save({})
    return True, "已释放"


def lease_holder(now=None):
    """当前持有人（过期=惰性回收返回 None）。"""
    now = now if now is not None else _now()
    data = _load()
    lease = data.get("lease")
    if lease and lease.get("expires_at", 0) > now:
        return lease.get("holder")
    if lease:
        _save({})   # 惰性回收
    return None


def lease_status(now=None):
    """只读状态口（拼桌子·控制台租约灰字数据源）：返回当前租约快照或 None。
    纯读不写——过期不做惰性回收（写路径专属 lease_holder），绝不碰锁文件。"""
    now = now if now is not None else _now()
    lease = _load().get("lease")
    if not lease or lease.get("expires_at", 0) <= now:
        return None
    return {"holder": lease.get("holder", ""),
            "expires_at": int(lease.get("expires_at", 0)),
            "renew_count": int(lease.get("renew_count", 0)),
            "issued_at": int(lease.get("issued_at", 0)) or None}


# ==================== 派活权闸（M7-B 接线，批97；批98 fail-closed 收严） ====================
# 高危 cap 族（HITL 系）：租约持有者派发这些=拒绝（确认权只属 creator/
# 持私钥设备——hitl_token.confirm 唯一入口不认租约，红线①）。
# notify.push 是自报级通知键（mesh_registry 白名单），非高危——批98 移出。
HIGH_RISK_CAPS = ("system.execute", "file.delete", "shell.run",
                  "home.control")


def is_high_risk_cap(cap):
    """高危 cap 判定（批99-R1 抽出共用）：dispatch/auto_dispatch 两端口
    同一口径——高危恒拒（确认权只属持私钥设备，hitl_token 唯一入口）。"""
    return str(cap or "") in HIGH_RISK_CAPS


def check_dispatch_right(device, cap, now=None):
    """派活权闸：返回 (ok, reason)——批98 起 fail-closed。

    规则（架构 5.6「跨端代派须持有效租约」实装）：
    - 高危 cap 族：无论持不持租约都拒绝（确认权只走 hitl_token）；
    - 非高危：持有效租约 → 放行；无租约 → 拒绝（fail-closed）。
      creator 本机直发不经本闸（dashboard creator 门禁前置），走本闸的
      都是跨端代派设备，必须持租约——没有借条就不派活；
    - 判定异常 fail-closed 拒绝。"""
    now = now if now is not None else _now()
    cap = str(cap or "")
    if is_high_risk_cap(cap):
        _log_event("lease", "dispatch_rejected", "high-risk",
                   {"device": device, "cap": cap})
        return False, "高危操作（%s）不走租约——确认权只属于持私钥设备" % cap
    try:
        holder = lease_holder(now=now)
    except Exception as e:
        _log_event("lease", "dispatch_rejected", "fail-closed",
                   {"device": device, "cap": cap, "cause": str(e)[:120]})
        return False, "租约状态判定异常（fail-closed）"
    if holder == device:
        return True, "持有效租约"
    _log_event("lease", "dispatch_rejected", "no-lease",
               {"device": device, "cap": cap, "actual_holder": holder})
    return False, "无有效租约——跨端代派须先认领（架构 5.6 fail-closed）"

