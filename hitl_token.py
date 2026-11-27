#!/usr/bin/env python3
"""hitl_token · 非对称密钥 HITL 熔断跨端确认（M5-2 安全红线，2026-11-10）。

【方案稿】.scratch/hitl_key_design_20261110.md（本文档头引用，含 Android
Keystore 非导出方案/WebCrypto 过渡态边界/换机吊销/一次性配对签名全流程）。

【生产开关纪律（队长裁定）】PC 侧代码与锚全可测，但生产接线开关
XIAOJU3_HITL_REMOTE_ENABLED **缺省关闭**——手机侧 WebCrypto（IndexedDB
软非导出，XSS 风险）属 M5 过渡态，Capacitor 原生 Keystore 桥接批次
上线并队长验收后才允许打开开关接 dashboard。关闭态下本模块在库不接线，
tools.py risk_class 拍板门（P1-2）原语义零改动。

【安全模型】私钥不出手机（Android Keystore/WebCrypto 非导出），PC 只存
公钥指纹表。高危操作（tool_registry risk_class=high 同款面）走两阶段
状态机：预留（上锁）→ 手机签名确认 → 执行；票据五元组 {tool, 参数摘要,
设备, nonce, exp} 强绑定，挑战-应答（PC 出 challenge → 手机用私钥签 →
PC 用注册公钥验签），nonce 一次性消费（进程级全局账），已用 nonce 清单
入事件库审计。

【零自研密码学铁律】只做 PyNaCl 原生 API 组合调用：签名用 Ed25519
（nacl.signing.SigningKey/VerifyKey），哈希 sha256，随机 nonce os.urandom。

【两阶段状态机】
    reserved（预留上锁，票据待签）→ confirmed（验签通过，票据生效）
    → executed（已消费） | cancelled（超时/吊销/主动取消）
    任何非法跃迁 fail-closed 拒绝；预留超时（默认 120s）自动取消并
    ntfy 脱敏推送（摘要级，正文不出网）。

【与既有链路关系】tools.py risk_class 拍板门（P1-2）是「挂起+请示卡」
语义；本模块是它的跨端确认升级刀：老板不在电脑前时，手机收到 ntfy
推送 → 手机端签名 → PC 验签放行。PC 本地 confirmed 凭据链路不变
（向后兼容：credentials={"confirmed": True} 依旧直接放行）。

【关键安全顺序】先验签后消费 nonce（防攻击者用废签名抢跑消费合法
用户的 nonce=DoS）；nonce 账进程级全局共享（防重放者重建会话对象绕过）；
EXPIRED 语义经 cancel_reason 穿透（断连 vs 手动取消可区分）。

【持久化】注册公钥表落 agent_state 运行时目录（git 外，永不入库）；
已用 nonce 清单入 _dev/agent_events.jsonl（结构化事件库，可审计）。

测试锚：tests/test_hitl_token.py（正负向 21 条，重放/篡改/断连超时
三类负向全覆盖）。
"""
import base64
import hashlib
import json
import os
import threading
import time

from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

import ui_events

# ---------------- 常量（全参数化，测试可注入） ----------------

TICKET_TTL_S = 120          # 预留票据有效期（秒）；超时=自动取消（fail-safe）
NONCE_BYTES = 16            # 128-bit 随机 nonce（重放防御核心）
RESERVED = "reserved"       # 阶段①：预留上锁（票据待手机签名）
CONFIRMED = "confirmed"     # 阶段②：验签通过（票据生效可执行）
EXECUTED = "executed"       # 终态：已消费（nonce 已用，绝不复活）
CANCELLED = "cancelled"     # 终态：超时/吊销/主动取消

DENY = "deny"               # 验签失败/重放/篡改/状态非法 → 拒绝
REPLAY = "replay"           # 已用 nonce 二次使用（重放攻击）
TAMPER = "tamper"           # 签名与票据不匹配（票据篡改）
EXPIRED = "expired"         # 票据过期（断连超时）

# ---------------- 注册公钥表（PC 侧唯一信任锚） ----------------


def _default_pubkeys_path():
    try:
        from paths import DATA_ROOT
        return os.path.join(DATA_ROOT, "agent_state", "hitl_pubkeys.json")
    except Exception:
        return os.path.join("agent_state", "hitl_pubkeys.json")


def load_pubkeys(path=None):
    """读注册公钥表：{device_id: {"public_key": b64, "fingerprint": hex8,
    "registered_at": iso, "revoked": bool}}。损坏文件 fail-closed 返回空表
    （绝不带病放行）。"""
    path = path or _default_pubkeys_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def register_pubkey(device_id, public_key_b64, path=None):
    """注册/换机重绑：设备 → 公钥。换机场景 = 同 device_id 重写新公钥
    （旧公钥自然吊销——单一事实源，旧签名立即失效）。"""
    path = path or _default_pubkeys_path()
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    table = load_pubkeys(path)
    pk_bytes = base64.b64decode(public_key_b64)
    fp = hashlib.sha256(pk_bytes).hexdigest()[:8]
    table[device_id] = {
        "public_key": public_key_b64,
        "fingerprint": fp,
        "registered_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "revoked": False,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(table, f, indent=2, ensure_ascii=False)
    return table[device_id]


def revoke_pubkey(device_id, path=None):
    """吊销设备公钥（换机丢弃旧机/设备丢失场景）。已注册才 True。"""
    path = path or _default_pubkeys_path()
    table = load_pubkeys(path)
    if device_id in table:
        table[device_id]["revoked"] = True
        with open(path, "w", encoding="utf-8") as f:
            json.dump(table, f, indent=2, ensure_ascii=False)
        return True
    return False


# ---------------- 事件库审计（nonce 已用清单） ----------------


def _events_path():
    """与 exit_trace.py 同口径：走 AGENT_STATE_DIR（面板读的 agent_state\agent_events.jsonl）。

    2026-11-27 修复：旧版写 DATA_ROOT/_dev/agent_events.jsonl，该文件在生产不存在，
    HITL 事件永远不记账（面板 48 条事件里 category=hitl 为 0）。
    """
    try:
        from exit_trace import _state_dir
        return os.path.join(_state_dir(), "agent_events.jsonl")
    except Exception:
        pass
    try:
        from paths import AGENT_STATE_DIR
        return os.path.join(AGENT_STATE_DIR, "agent_events.jsonl")
    except Exception:
        return os.path.join("agent_state", "agent_events.jsonl")


_EVENTS_LOCK = threading.Lock()


def _log_event(category, action, result, details, level="INFO"):
    """结构化事件库写入（agent_events.jsonl 口径；失败静默零抛出）。"""
    try:
        entry = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "level": level,
            "category": category,
            "action": action,
            "target": "hitl_token",
            "result": result,
            "details": details,
        }
        path = _events_path()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with _EVENTS_LOCK:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ---------------- 两阶段状态机 ----------------


def _now():
    return time.time()


NONCE_LEDGER_LOCK = threading.Lock()
_CONSUMED_NONCES = set()    # 进程级 nonce 消费账（重放防御核心：全局共享，
                            # 绝不挂会话实例——新会话对象重放旧 nonce 必须照样拒绝）


def _reset_nonce_ledger_for_tests():
    """测试辅助：清空进程级 nonce 账（生产永不调用）。"""
    with NONCE_LEDGER_LOCK:
        _CONSUMED_NONCES.clear()


class HitlSession:
    """单次高危操作的跨端确认会话（两阶段状态机实例）。

    线程安全：所有跃迁经 _LOCK 串行化（dashboard 多线程并发可达）。"""

    def __init__(self, tool, args_digest, device_id, nonce, exp_ts):
        self.tool = tool
        self.args_digest = args_digest
        self.device_id = device_id
        self.nonce = nonce
        self.exp_ts = exp_ts
        self.state = RESERVED
        self.challenge = None
        self.cancel_reason = None   # 取消原因档（timeout/manual）——语义区分用
        self._LOCK = threading.Lock()

    def new_challenge(self):
        """阶段①预留完成 → 生成挑战（nonce 即挑战值，128-bit 随机）。"""
        with self._LOCK:
            if self.state != RESERVED:
                return None
            self.challenge = self.nonce
            return self.challenge

    def confirm(self, signature_b64, public_key_b64, now=None):
        """阶段②手机签名 → PC 验签跃迁。

        验签输入 = 票据五元组规范序列化（json sorted keys，防序攻击）。
        任何失败 fail-closed（state 不变或 → cancelled）。"""
        now = _now() if now is None else now
        with self._LOCK:
            if self.state == CANCELLED and self.cancel_reason == "timeout":
                return (EXPIRED, "票据已过期（断连超时自动取消）")
            if self.state != RESERVED:
                return (DENY, "state=%s 非 reserved，拒绝确认" % self.state)
            if now > self.exp_ts:
                self.state = CANCELLED
                self.cancel_reason = "timeout"
                _log_event("hitl", "confirm", "timeout",
                           {"tool": self.tool, "device": self.device_id,
                            "note": "预留超时自动取消（fail-safe）"}, "WARN")
                return (EXPIRED, "票据已过期（>%ds），预留自动取消" % TICKET_TTL_S)
            # 先验签后消费（顺序即安全）：篡改/错钥先失败且不烧 nonce
            # （防攻击者用废签名抢跑消费合法用户的 nonce = DoS）；验签
            # 通过才进 nonce 账，并发双确认同 nonce 只有先到者赢。
            try:
                ticket = self._ticket_bytes()
                VerifyKey(base64.b64decode(public_key_b64)).verify(
                    ticket, base64.b64decode(signature_b64))
            except (BadSignatureError, ValueError, TypeError):
                self.state = CANCELLED
                _log_event("hitl", "confirm", "tamper",
                           {"tool": self.tool, "device": self.device_id,
                            "note": "签名/票据不匹配（篡改或错钥）"}, "WARN")
                return (TAMPER, "验签失败：签名与票据不匹配")
            # nonce 一次性消费（重放防御核心）：进程级全局账——同 nonce
            # 二次确认（重放攻击）与合法二次确认同样拒绝。
            with NONCE_LEDGER_LOCK:
                if self.nonce in _CONSUMED_NONCES:
                    replayed = True
                else:
                    _CONSUMED_NONCES.add(self.nonce)
                    replayed = False
            if replayed:
                self.state = CANCELLED
                _log_event("hitl", "confirm", "replay",
                           {"tool": self.tool, "device": self.device_id,
                            "nonce": self.nonce.hex()[:16] + "…（脱敏）"}, "WARN")
                return (REPLAY, "nonce 已消费：重放攻击拒绝")
            self.state = CONFIRMED
            _log_event("hitl", "confirm", "ok",
                       {"tool": self.tool, "device": self.device_id,
                        "args_digest": self.args_digest[:64],
                        "nonce_used": self.nonce.hex()[:16] + "…（脱敏）"})
            return (CONFIRMED, "验签通过：票据生效")

    def execute(self, now=None):
        """确认态 → 执行态（nonce 最终消费入事件库；单向门，绝不复活）。"""
        now = _now() if now is None else now
        with self._LOCK:
            if self.state != CONFIRMED:
                return (DENY, "state=%s 非 confirmed，拒绝执行" % self.state)
            if now > self.exp_ts:
                self.state = CANCELLED
                return (EXPIRED, "确认后票据过期，执行拒绝（fail-safe）")
            self.state = EXECUTED
            return (EXECUTED, "已执行")

    def cancel(self, reason="manual"):
        """主动取消/吊销（老板改主意/设备吊销联动）。"""
        with self._LOCK:
            if self.state in (EXECUTED, CANCELLED):
                return False
            self.state = CANCELLED
            self.cancel_reason = str(reason)[:40]
            _log_event("hitl", "cancel", reason,
                       {"tool": self.tool, "device": self.device_id})
            return True

    def expired(self, now=None):
        """超时探测：预留态且过 exp → 自动取消（断连 fail-safe 主路径）。"""
        now = _now() if now is None else now
        with self._LOCK:
            if self.state == RESERVED and now > self.exp_ts:
                self.state = CANCELLED
                self.cancel_reason = "timeout"
                _log_event("hitl", "timeout", "auto_cancel",
                           {"tool": self.tool, "device": self.device_id,
                            "ttl_s": TICKET_TTL_S}, "WARN")
                _notify_cancel(self.tool, self.device_id, "超时自动取消")
                return True
            return False

    def _ticket_bytes(self):
        """票据五元组规范序列化（签验两侧同一字节串；sorted keys 防序攻击）。"""
        ticket = {
            "tool": self.tool,
            "args_digest": self.args_digest,
            "device": self.device_id,
            "nonce": base64.b64encode(self.nonce).decode("ascii"),
            "exp": int(self.exp_ts),
        }
        return json.dumps(ticket, sort_keys=True, ensure_ascii=False).encode("utf-8")


# ---------------- 会话簿（dashboard 层持有） ----------------


class HitlManager:
    """跨端确认会话簿：预留 → 确认 → 执行全生命周期 + 断连超时巡检。"""

    def __init__(self, pubkeys_path=None, ttl_s=TICKET_TTL_S):
        self._sessions = {}
        self._LOCK = threading.Lock()
        self._pubkeys_path = pubkeys_path
        self._ttl_s = ttl_s

    def reserve(self, tool, args, device_id, now=None):
        """阶段①：高危工具挂起时创建预留会话（上锁）+ 出挑战。
        参数摘要 = sha256(json sorted args)[:16]（脱敏，日志/推送只用摘要）。"""
        now = _now() if now is None else now
        args_digest = hashlib.sha256(
            json.dumps(args or {}, sort_keys=True, ensure_ascii=False)
            .encode("utf-8")).hexdigest()[:16]
        nonce = os.urandom(NONCE_BYTES)
        sess = HitlSession(tool, args_digest, device_id, nonce, now + self._ttl_s)
        challenge = sess.new_challenge()
        if challenge is None:
            return None   # 理论不可达（新会话必 RESERVED），防御性保留
        with self._LOCK:
            self._sessions[nonce] = sess
        _log_event("hitl", "reserve", "ok",
                   {"tool": tool, "device": device_id,
                    "args_digest": args_digest,
                    "challenge": challenge.hex()[:16] + "…（脱敏）"})
        return sess

    def confirm(self, nonce, signature_b64, device_id=None, now=None):
        """阶段②：手机端签名回传 → 按 nonce 定位会话验签。
        公钥从注册表取（device_id 不符/未注册/已吊销一律 fail-closed）。"""
        with self._LOCK:
            sess = self._sessions.get(nonce)
        if sess is None:
            return (DENY, "未知 nonce（未预留/已消费/伪造）")
        if device_id is not None and device_id != sess.device_id:
            return (DENY, "设备不匹配：票据绑定 device=%s" % sess.device_id)
        table = load_pubkeys(self._pubkeys_path)
        entry = table.get(sess.device_id)
        if not entry or entry.get("revoked"):
            _log_event("hitl", "confirm", "untrusted",
                       {"tool": sess.tool, "device": sess.device_id,
                        "note": "设备未注册或已吊销"}, "WARN")
            return (DENY, "设备未注册或公钥已吊销")
        result = sess.confirm(signature_b64, entry["public_key"], now=now)
        _notify_result(sess, result)
        return result

    def execute(self, nonce, now=None):
        """确认态票据消费执行（单向门）。"""
        with self._LOCK:
            sess = self._sessions.get(nonce)
        if sess is None:
            return (DENY, "未知 nonce")
        return sess.execute(now=now)

    def sweep_expired(self, now=None):
        """断连 fail-safe 巡检：全部预留态超时会话自动取消 + 脱敏推送。"""
        now = _now() if now is None else now
        swept = []
        with self._LOCK:
            for sess in self._sessions.values():
                if sess.expired(now=now):
                    swept.append(sess)
        return swept

    def session(self, nonce):
        with self._LOCK:
            return self._sessions.get(nonce)


# ---------------- ntfy 脱敏推送（摘要级，正文不出网） ----------------


def _notify_result(sess, result):
    """确认结果推送：只推「工具名+设备指纹+结果档」三要素摘要，
    参数原文/票据原文/nonce 全文绝不出网（脱敏红线同 ntfy_push §5.2）。"""
    try:
        ui_events.publish("hitl_confirm", tool=sess.tool,
                          device=sess.device_id,
                          result=result[0], note=result[1][:80])
    except Exception:
        pass


def _notify_cancel(tool, device_id, reason):
    """超时自动取消推送（脱敏：只推工具名+取消原因档）。"""
    try:
        ui_events.publish("hitl_timeout", tool=tool, device=device_id,
                          note=str(reason)[:80])
    except Exception:
        pass


__all__ = ["HitlSession", "HitlManager", "register_pubkey", "revoke_pubkey",
           "load_pubkeys", "RESERVED", "CONFIRMED", "EXECUTED", "CANCELLED",
           "DENY", "REPLAY", "TAMPER", "EXPIRED", "TICKET_TTL_S", "NONCE_BYTES"]
