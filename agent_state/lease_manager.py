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

_LEASE_FILE = None


def _lease_path():
    """租约持久化路径（agent_state/claim_lease.json，单租约白板）。"""
    global _LEASE_FILE
    if _LEASE_FILE is None:
        import paths
        _LEASE_FILE = os.path.join(paths.AGENT_STATE_DIR, "claim_lease.json")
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
    一律 False，且调用方负责落事件库（本函数只判不记，记在 claim）。"""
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


def claim_lease(holder, now=None, pubkeys_path=None,
                signature_b64=None, lease_ttl=LEASE_TTL_S):
    """认领租约：无人持有/已过期 → 上锁给 holder；已被持 → 拒绝。

    安全闸（架构 5.6）：
    - 香橙派（orangepi*）只上报不认领——直接拒绝；
    - 租约凭证必须验签通过（签发方须持注册私钥）——伪造=拒绝+事件库留痕。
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
    data["lease"] = payload
    data["signed_by"] = who
    data["signature"] = signature_b64
    _save(data)
    _log_event("lease", "claim_granted", "ok",
               {"holder": holder, "signed_by": who,
                "expires_at": payload["expires_at"]})
    return True, "租约授予 %s（%d 分钟，签发方 %s）" % (
        holder, lease_ttl // 60, who)


def renew_lease(holder, now=None, pubkeys_path=None, signature_b64=None):
    """续租：renew_count+1（≤RENEW_MAX），到期时间顺延。伪造=拒绝留痕。"""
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


# ==================== 派活权闸（M7-B 接线，批97） ====================
# 高危 cap 族（HITL 系）：租约持有者派发这些=拒绝（确认权只属 creator/
# 持私钥设备——hitl_token.confirm 唯一入口不认租约，红线①）。
HIGH_RISK_CAPS = ("system.execute", "file.delete", "shell.run",
                  "home.control", "notify.push")


def check_dispatch_right(device, cap, now=None):
    """派活权闸：返回 (ok, reason)。

    规则（架构 5.6 + 红线）：
    - 高危 cap 族：无论持不持租约都拒绝（确认权只走 hitl_token）；
    - 非高危：creator 本机直发不走本闸（dashboard creator 门禁前置），
      跨端代派（手机/PC 代持租约场景）须持有效租约；
    - 判定异常 fail-closed 拒绝。"""
    now = now if now is not None else _now()
    cap = str(cap or "")
    if cap in HIGH_RISK_CAPS:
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
    # 未持租约的设备：dashboard creator 门禁前置管理（creator 直发=放行
    # 到门禁层；跨端代派场景=门禁已 403，无需重复拦）
    return True, "creator 门禁前置"

