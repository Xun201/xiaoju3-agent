# -*- coding: utf-8 -*-
"""hitl_token 测试锚（M5-2 安全红线，2026-11-10，t9）。

覆盖四组：
- 形态锚：模块/状态机/票据五元组/零自研密码学声明在位；
- 正向行为：注册→预留→挑战→签名→确认→执行全链 + 换机重绑 + 吊销；
- 负向三类（秘书要求，每坑一锚）：重放攻击/票据篡改/断连超时；
- 边界：设备不匹配、未注册/吊销设备、双确认、确认后过期、事件库审计。
"""

import base64
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

import hitl_token
from hitl_token import (HitlManager, HitlSession, RESERVED, CONFIRMED,
                        EXECUTED, CANCELLED, DENY, REPLAY, TAMPER, EXPIRED,
                        TICKET_TTL_S, NONCE_BYTES)
from nacl.signing import SigningKey


def _b64(data):
    return base64.b64encode(data).decode("ascii")


def _keypair():
    sk = SigningKey.generate()
    return sk, _b64(bytes(sk.verify_key))


class HitlShapeTests(unittest.TestCase):
    """形态锚：模块常量与状态机骨架在位（锚代码不锚注释）。"""

    def test_module_constants_frozen(self):
        self.assertEqual(TICKET_TTL_S, 120)
        self.assertEqual(NONCE_BYTES, 16)
        self.assertEqual(
            (RESERVED, CONFIRMED, EXECUTED, CANCELLED),
            ("reserved", "confirmed", "executed", "cancelled"))

    def test_ticket_has_five_fields(self):
        """票据五元组强绑定：tool/args_digest/device/nonce/exp 缺一不可。"""
        sk, _ = _keypair()
        sess = HitlSession("system_manage", "d" * 16, "phone-1",
                           os.urandom(NONCE_BYTES), time.time() + 60)
        ticket = json.loads(sess._ticket_bytes().decode("utf-8"))
        self.assertEqual(
            set(ticket.keys()),
            {"tool", "args_digest", "device", "nonce", "exp"})

    def test_ticket_sorted_keys_serialization(self):
        """签验两侧同一字节串：sorted keys 规范序列化（防序攻击）。"""
        s1 = HitlSession("t", "d", "dev", b"n" * NONCE_BYTES, 1794290000)
        self.assertEqual(
            s1._ticket_bytes(),
            json.dumps({"tool": "t", "args_digest": "d", "device": "dev",
                        "nonce": _b64(b"n" * NONCE_BYTES), "exp": 1794290000},
                       sort_keys=True, ensure_ascii=False).encode("utf-8"))

    def test_pubkeys_fail_closed_on_corrupt_file(self):
        """注册表损坏 → 空表 fail-closed（绝不带病放行）。"""
        tmp = tempfile.mkdtemp(prefix="xj3_hitl_")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        p = os.path.join(tmp, "pk.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write("{corrupted!!")
        self.assertEqual(hitl_token.load_pubkeys(p), {})


class HitlHappyPathTests(unittest.TestCase):
    """正向行为锚：全链注册→预留→确认→执行 + 换机/吊销管理面。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_hitl_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.pk_path = os.path.join(self.tmp, "pubkeys.json")
        self.ev_path = os.path.join(self.tmp, "events.jsonl")
        self.sk, self.pk_b64 = _keypair()
        hitl_token.register_pubkey("phone-1", self.pk_b64, path=self.pk_path)
        pe = mock.patch.object(hitl_token, "_events_path", return_value=self.ev_path)
        pe.start()
        self.addCleanup(pe.stop)
        hitl_token._reset_nonce_ledger_for_tests()
        self.addCleanup(hitl_token._reset_nonce_ledger_for_tests)

    def _sign(self, sess):
        return _b64(sk_bytes(self.sk, sess._ticket_bytes()))

    def test_full_reserve_confirm_execute(self):
        """全链正向：预留出挑战 → 手机签名 → PC 验签 → 执行消费。"""
        mgr = HitlManager(pubkeys_path=self.pk_path, ttl_s=120)
        now = time.time()
        sess = mgr.reserve("system_manage", {"action": "install"}, "phone-1",
                           now=now)
        self.assertEqual(sess.state, RESERVED)
        self.assertEqual(len(sess.challenge), NONCE_BYTES)
        sig = self._sign(sess)
        r = mgr.confirm(sess.nonce, sig, device_id="phone-1", now=now + 1)
        self.assertEqual(r, (CONFIRMED, "验签通过：票据生效"))
        self.assertEqual(sess.state, CONFIRMED)
        r2 = mgr.execute(sess.nonce, now=now + 2)
        self.assertEqual(r2, (EXECUTED, "已执行"))
        self.assertEqual(sess.state, EXECUTED)

    def test_args_digest_stable_and_sanitized(self):
        """参数摘要稳定且脱敏：同 args 同摘要；摘要不出原文。"""
        mgr = HitlManager(pubkeys_path=self.pk_path)
        secret = {"cmd": "SECRET-ORIGINAL-ARGS"}
        s1 = mgr.reserve("t", secret, "phone-1")
        self.assertEqual(len(s1.args_digest), 16)
        self.assertNotIn("SECRET-ORIGINAL-ARGS", s1.args_digest)

    def test_rebind_rotates_pubkey(self):
        """换机重绑：同 device_id 注册新公钥 → 旧签名立即失效（自然吊销）。"""
        mgr = HitlManager(pubkeys_path=self.pk_path)
        sess = mgr.reserve("t", {}, "phone-1")
        old_sig = self._sign(sess)
        sk2, pk2 = _keypair()
        hitl_token.register_pubkey("phone-1", pk2, path=self.pk_path)
        r = mgr.confirm(sess.nonce, old_sig, device_id="phone-1")
        self.assertEqual(r[0], TAMPER)
        sess2 = mgr.reserve("t", {}, "phone-1")
        sig2 = _b64(sk_bytes(sk2, sess2._ticket_bytes()))
        r2 = mgr.confirm(sess2.nonce, sig2, device_id="phone-1")
        self.assertEqual(r2[0], CONFIRMED)

    def test_revoke_device_fails_closed(self):
        """吊销设备：revoke 后验签拒绝（fail-closed）。"""
        mgr = HitlManager(pubkeys_path=self.pk_path)
        sess = mgr.reserve("t", {}, "phone-1")
        sig = self._sign(sess)
        self.assertTrue(hitl_token.revoke_pubkey("phone-1", path=self.pk_path))
        r = mgr.confirm(sess.nonce, sig, device_id="phone-1")
        self.assertEqual(r[0], DENY)


def sk_bytes(sk, data):
    """Ed25519 签名（PyNaCl 原生 API，零自研）。"""
    return sk.sign(data).signature


class HitlNegativeTests(unittest.TestCase):
    """负向三类锚（秘书要求）：重放攻击 / 票据篡改 / 断连超时。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_hitl_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.pk_path = os.path.join(self.tmp, "pubkeys.json")
        self.ev_path = os.path.join(self.tmp, "events.jsonl")
        self.sk, self.pk_b64 = _keypair()
        hitl_token.register_pubkey("phone-1", self.pk_b64, path=self.pk_path)
        pe = mock.patch.object(hitl_token, "_events_path", return_value=self.ev_path)
        pe.start()
        self.addCleanup(pe.stop)
        hitl_token._reset_nonce_ledger_for_tests()
        self.addCleanup(hitl_token._reset_nonce_ledger_for_tests)
        self.mgr = HitlManager(pubkeys_path=self.pk_path, ttl_s=120)

    def test_replay_same_nonce_twice_rejected(self):
        """负向①重放攻击：同 nonce 二次确认 = REPLAY 拒绝（进程级一次性消费，
        换新会话对象重放旧 nonce 同样拒绝——账本全局共享）。"""
        sess = self.mgr.reserve("t", {}, "phone-1")
        sig = _b64(sk_bytes(self.sk, sess._ticket_bytes()))
        r1 = self.mgr.confirm(sess.nonce, sig, device_id="phone-1")
        self.assertEqual(r1[0], CONFIRMED)
        # 攻击者截获 (nonce, sig) 二次重放：换全新会话对象装作新预留
        sess2 = HitlSession(sess.tool, sess.args_digest, sess.device_id,
                            sess.nonce, sess.exp_ts)
        r2 = sess2.confirm(sig, self.pk_b64)
        self.assertEqual(r2[0], REPLAY)
        # 执行后票据绝不复活（execute 单向门）
        self.mgr.execute(sess.nonce)
        r3 = self.mgr.execute(sess.nonce)
        self.assertEqual(r3[0], DENY)

    def test_tampered_args_digest_rejected(self):
        """负向②票据篡改：改 args_digest/tool/device 任意一位 → 验签崩。"""
        sess = self.mgr.reserve("system_manage", {"action": "install"}, "phone-1")
        sig = _b64(sk_bytes(self.sk, sess._ticket_bytes()))
        # 篡改①：换参数摘要（重放真签名到另一张票据上）
        evil = HitlSession("system_manage", "f" * 16, "phone-1",
                           sess.nonce, sess.exp_ts)
        r = evil.confirm(sig, self.pk_b64)
        self.assertEqual(r[0], TAMPER)
        # 篡改②：换工具名（把确认票据挪给别的工具）
        evil2 = HitlSession("restart_service", sess.args_digest, "phone-1",
                            sess.nonce, sess.exp_ts)
        self.assertEqual(evil2.confirm(sig, self.pk_b64)[0], TAMPER)
        # 篡改③：换设备（把确认挪给别的设备）
        evil3 = HitlSession("system_manage", sess.args_digest, "phone-9",
                            sess.nonce, sess.exp_ts)
        self.assertEqual(evil3.confirm(sig, self.pk_b64)[0], TAMPER)
        # 篡改④：错钥签名（未注册设备私钥）
        sk_evil, _ = _keypair()
        sig_evil = _b64(sk_bytes(sk_evil, sess._ticket_bytes()))
        self.assertEqual(sess.confirm(sig_evil, self.pk_b64)[0], TAMPER)

    def test_disconnect_timeout_auto_cancels(self):
        """负向③断连超时：预留超 exp → sweep 自动取消 + 状态 CANCELLED。"""
        now = time.time()
        sess = self.mgr.reserve("t", {}, "phone-1", now=now)
        self.assertEqual(sess.state, RESERVED)
        swept = self.mgr.sweep_expired(now=now + TICKET_TTL_S + 1)
        self.assertEqual([s.nonce for s in swept], [sess.nonce])
        self.assertEqual(sess.state, CANCELLED)
        # 超时后确认 → EXPIRED（fail-safe，绝不带病放行）
        r = self.mgr.confirm(sess.nonce, _b64(sk_bytes(self.sk, sess._ticket_bytes())),
                             device_id="phone-1")
        self.assertEqual(r[0], EXPIRED)
        # 超时后执行 → DENY
        r2 = self.mgr.execute(sess.nonce)
        self.assertEqual(r2[0], DENY)

    def test_confirm_within_ttl_ok_after_sweep_not_fired(self):
        """TTL 内确认不受影响（sweep 只吃过期会话）。"""
        now = time.time()
        sess = self.mgr.reserve("t", {}, "phone-1", now=now)
        self.mgr.sweep_expired(now=now + TICKET_TTL_S - 1)
        self.assertEqual(sess.state, RESERVED)


class HitlBoundaryTests(unittest.TestCase):
    """边界锚：设备不匹配/未注册/双确认/事件库审计/ntfy 脱敏推送。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_hitl_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.pk_path = os.path.join(self.tmp, "pubkeys.json")
        self.ev_path = os.path.join(self.tmp, "events.jsonl")
        self.sk, self.pk_b64 = _keypair()
        hitl_token.register_pubkey("phone-1", self.pk_b64, path=self.pk_path)
        pe = mock.patch.object(hitl_token, "_events_path", return_value=self.ev_path)
        pe.start()
        self.addCleanup(pe.stop)
        hitl_token._reset_nonce_ledger_for_tests()
        self.addCleanup(hitl_token._reset_nonce_ledger_for_tests)
        self.mgr = HitlManager(pubkeys_path=self.pk_path)

    def test_device_mismatch_denied(self):
        """确认时 device_id 与票据绑定设备不符 → DENY（票据强绑定）。"""
        sess = self.mgr.reserve("t", {}, "phone-1")
        sig = _b64(sk_bytes(self.sk, sess._ticket_bytes()))
        r = self.mgr.confirm(sess.nonce, sig, device_id="phone-2")
        self.assertEqual(r[0], DENY)

    def test_unregistered_device_denied(self):
        """未注册设备（公钥表无此 device）→ DENY。"""
        sk2, pk2 = _keypair()
        hitl_token.register_pubkey("phone-2", pk2, path=self.pk_path)
        sess = self.mgr.reserve("t", {}, "phone-X")
        sig = _b64(sk_bytes(sk2, sess._ticket_bytes()))
        r = self.mgr.confirm(sess.nonce, sig, device_id="phone-X")
        self.assertEqual(r[0], DENY)

    def test_double_confirm_second_is_replay_or_deny(self):
        """同一会话二次 confirm：已消费 nonce → REPLAY（不放行）。"""
        sess = self.mgr.reserve("t", {}, "phone-1")
        sig = _b64(sk_bytes(self.sk, sess._ticket_bytes()))
        self.assertEqual(self.mgr.confirm(sess.nonce, sig, device_id="phone-1")[0],
                         CONFIRMED)
        r2 = self.mgr.confirm(sess.nonce, sig, device_id="phone-1")
        self.assertIn(r2[0], (REPLAY, DENY))

    def test_nonce_audit_into_events(self):
        """nonce 已用清单入事件库（hitl/confirm/ok，脱敏 hex 前缀）。"""
        sess = self.mgr.reserve("t", {}, "phone-1")
        sig = _b64(sk_bytes(self.sk, sess._ticket_bytes()))
        self.mgr.confirm(sess.nonce, sig, device_id="phone-1")
        with open(self.ev_path, "r", encoding="utf-8") as f:
            entries = [json.loads(l) for l in f if l.strip()]
        hitl_ok = [e for e in entries
                   if e["category"] == "hitl" and e["action"] == "confirm"]
        self.assertTrue(any(e["result"] == "ok" for e in hitl_ok))
        ok = [e for e in hitl_ok if e["result"] == "ok"][0]
        self.assertTrue(ok["details"]["nonce_used"].endswith("…（脱敏）"))
        # 攻击面审计：篡改/超时也入事件库（WARN 档）
        sess2 = self.mgr.reserve("t", {}, "phone-1")
        self.mgr.confirm(sess2.nonce, "AAAA", device_id="phone-1")
        with open(self.ev_path, "r", encoding="utf-8") as f:
            entries2 = [json.loads(l) for l in f if l.strip()]
        self.assertTrue(any(e["result"] == "tamper" for e in entries2))

    def test_timeout_push_is_sanitized(self):
        """断连超时推送脱敏：ui_events 只收工具名+设备+取消档，零参数原文。"""
        now = time.time()
        secret_args = {"cmd": "TOP-SECRET-PAYLOAD"}
        sess = self.mgr.reserve("t", secret_args, "phone-1", now=now)
        with mock.patch.object(hitl_token.ui_events, "publish") as pub:
            self.mgr.sweep_expired(now=now + TICKET_TTL_S + 1)
        calls = [c for c in pub.call_args_list
                 if c.args and c.args[0] == "hitl_timeout"]
        self.assertEqual(len(calls), 1)
        body = calls[0].kwargs
        self.assertEqual(body["tool"], "t")
        self.assertEqual(body["device"], "phone-1")
        self.assertNotIn("TOP-SECRET-PAYLOAD", str(body))

    def test_unknown_nonce_denied(self):
        """伪造 nonce 确认/执行 → DENY（未预留）。"""
        self.assertEqual(self.mgr.confirm(os.urandom(NONCE_BYTES), "sig",
                                          device_id="phone-1")[0], DENY)
        self.assertEqual(self.mgr.execute(os.urandom(NONCE_BYTES))[0], DENY)

    def test_manual_cancel_blocks_confirm(self):
        """主动取消后确认 → DENY（状态机非法跃迁 fail-closed）。"""
        sess = self.mgr.reserve("t", {}, "phone-1")
        sig = _b64(sk_bytes(self.sk, sess._ticket_bytes()))
        self.assertTrue(sess.cancel("boss_changed_mind"))
        r = self.mgr.confirm(sess.nonce, sig, device_id="phone-1")
        self.assertEqual(r[0], DENY)

    def test_confirm_pushes_sanitized_event(self):
        """确认结果经 ui_events 广播（ntfy 链上游）：只含三要素摘要。
        测试态 ntfy 出口未配 env（XIAOJU3_NTFY_TOPIC 缺省关）→ 生产
        开关缺省关闭（队长裁定：原生化批次前不进生产 HITL 链）。"""
        sess = self.mgr.reserve("t", {"secret": "ORIG"}, "phone-1")
        sig = _b64(sk_bytes(self.sk, sess._ticket_bytes()))
        with mock.patch.object(hitl_token.ui_events, "publish") as pub:
            self.mgr.confirm(sess.nonce, sig, device_id="phone-1")
        calls = [c for c in pub.call_args_list
                 if c.args and c.args[0] == "hitl_confirm"]
        self.assertEqual(len(calls), 1)
        body = calls[0].kwargs
        self.assertEqual(body["tool"], "t")
        self.assertEqual(body["result"], "confirmed")
        self.assertNotIn("ORIG", str(body))   # 参数原文不出网

    def test_ntfy_whitelist_includes_hitl_events(self):
        """ntfy 白名单含 hitl_confirm/hitl_timeout（t9 追加，priority 4）。"""
        import ntfy_push
        self.assertEqual(ntfy_push._WHITELIST.get("hitl_confirm"), 4)
        self.assertEqual(ntfy_push._WHITELIST.get("hitl_timeout"), 4)


if __name__ == "__main__":
    unittest.main()
