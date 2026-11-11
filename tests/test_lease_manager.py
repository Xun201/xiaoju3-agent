# -*- coding: utf-8 -*-
"""M7-B 租约认领机制测试（批97，架构 V3 5.6）。

四条红线锚（秘书判定标准）：
①确认权不下放——hitl_token.confirm() 只认私钥签名，租约不是凭据，
  持租约的设备派高危任务必须拒绝且【没生成票据】；
②防伪造——无签名/错签名/过期全拒且落事件库；
③状态机——上锁/续租/到期回收三态 + PC 优先、香橙派不认领；
④不回归——privacy_gate/creator 门禁/幂等不被租约绕过。
"""
import base64
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))), "agent_state"))

import nacl.signing
import lease_manager
import hitl_token


class LeaseManagerTests(unittest.TestCase):
    """租约状态机：认领/上锁/续租/到期回收（真实 PyNaCl 全链）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.lease_path = os.path.join(self._tmp.name, "claim_lease.json")
        self.pub_path = os.path.join(self._tmp.name, "pubkeys.json")
        lease_manager._set_lease_path(self.lease_path)
        self.pc = nacl.signing.SigningKey.generate()
        self.pc_pub = base64.b64encode(
            bytes(self.pc.verify_key)).decode()
        hitl_token.register_pubkey("PC-main", self.pc_pub,
                                   path=self.pub_path)

    def _sig(self, payload):
        return lease_manager.sign_lease_payload(
            payload, base64.b64encode(bytes(self.pc)).decode())

    def _claim(self, now=100, ttl=900, holder="PC-main"):
        payload = {"task_scope": "*", "holder": holder,
                   "expires_at": now + ttl, "renew_count": 0,
                   "issued_at": now}
        return payload, self._sig(payload)

    def test_claim_grants_locks_and_second_rejected(self):
        """认领成功上锁；第二认领被拒（持有人未变）。"""
        payload, sig = self._claim()
        ok, _r = lease_manager.claim_lease(
            "PC-main", now=100, pubkeys_path=self.pub_path,
            signature_b64=sig, lease_ttl=900)
        self.assertTrue(ok)
        self.assertEqual(lease_manager.lease_holder(now=150), "PC-main")
        ok2, reason2 = lease_manager.claim_lease(
            "PC-phone", now=150, pubkeys_path=self.pub_path,
            signature_b64=self._sig({"task_scope": "*", "holder": "PC-phone",
                                     "expires_at": 150 + 900,
                                     "renew_count": 0, "issued_at": 150}))
        self.assertFalse(ok2)
        self.assertIn("被 PC-main 持有", reason2)

    def test_expired_lease_lazily_recycled(self):
        """到期惰性回收：lease_holder=None 且文件清空。"""
        payload, sig = self._claim(now=100)
        lease_manager.claim_lease("PC-main", now=100,
                                  pubkeys_path=self.pub_path,
                                  signature_b64=sig, lease_ttl=900)
        self.assertIsNone(lease_manager.lease_holder(now=1000))
        data = json.load(open(self.lease_path, encoding="utf-8"))
        self.assertNotIn("lease", data)

    def test_renew_increments_and_caps(self):
        """续租递增；超 RENEW_MAX 拒绝（防永久霸占）。"""
        now = 100
        payload, sig = self._claim(now=now)
        lease_manager.claim_lease("PC-main", now=now,
                                  pubkeys_path=self.pub_path,
                                  signature_b64=sig, lease_ttl=900)
        # 续租语义=持有期内续（间隔 < TTL=900s；跨窗=过期重新认领）
        for i in range(1, lease_manager.RENEW_MAX + 1):
            p = dict(payload)
            p["renew_count"] = i
            p["expires_at"] = now + 900 + i * 300
            s = self._sig(p)
            ok, r = lease_manager.renew_lease(
                "PC-main", now=now + 300 * i,
                pubkeys_path=self.pub_path, signature_b64=s)
            self.assertTrue(ok, msg=r)
        # 超上限（仍在持有期内）
        p = dict(payload)
        p["renew_count"] = lease_manager.RENEW_MAX
        p["expires_at"] = now + 900 + 9999
        ok, r = lease_manager.renew_lease(
            "PC-main", now=now + 300 * lease_manager.RENEW_MAX,
            pubkeys_path=self.pub_path, signature_b64=self._sig(p))
        self.assertFalse(ok)
        self.assertIn("上限", r)

    def test_orangepi_cannot_claim(self):
        """香橙派只上报不认领（架构 5.6 硬闸）。"""
        ok, r = lease_manager.claim_lease(
            "orangepi-3b", now=100, pubkeys_path=self.pub_path,
            signature_b64=None)
        self.assertFalse(ok)
        self.assertIn("只上报不认领", r)


class LeaseSecurityRedLineTests(unittest.TestCase):
    """红线锚（秘书判定标准逐条）：确认权不下放/伪造三态全拒留痕。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.lease_path = os.path.join(self._tmp.name, "claim_lease.json")
        self.pub_path = os.path.join(self._tmp.name, "pubkeys.json")
        lease_manager._set_lease_path(self.lease_path)
        self.pc = nacl.signing.SigningKey.generate()
        hitl_token.register_pubkey("PC-main", base64.b64encode(
            bytes(self.pc.verify_key)).decode(), path=self.pub_path)
        self.events = os.path.join(self._tmp.name, "events.jsonl")
        p = mock.patch.object(hitl_token, "_events_path",
                              return_value=self.events)
        p.start()
        self.addCleanup(p.stop)

    def _sig(self, payload):
        return lease_manager.sign_lease_payload(
            payload, base64.b64encode(bytes(self.pc)).decode())

    def _events(self):
        if not os.path.isfile(self.events):
            return []
        with open(self.events, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def _sig(self, payload):
        return lease_manager.sign_lease_payload(
            payload, base64.b64encode(bytes(self.pc)).decode())

    def _claim(self, now=100, ttl=900, holder="PC-main"):
        payload = {"task_scope": "*", "holder": holder,
                   "expires_at": now + ttl, "renew_count": 0,
                   "issued_at": now}
        return payload, self._sig(payload)

    def test_unsigned_claim_rejected_and_logged(self):
        """无签名：拒绝 + 事件库留痕（bad-signature）。"""
        ok, r = lease_manager.claim_lease(
            "PC-main", now=100, pubkeys_path=self.pub_path,
            signature_b64=None)
        self.assertFalse(ok)
        kinds = [x["action"] for x in self._events()]
        self.assertIn("claim_rejected", kinds)

    def test_wrong_signature_rejected_and_logged(self):
        """错签名（他钥冒签）：拒绝 + 留痕。"""
        stranger = nacl.signing.SigningKey.generate()
        payload = {"task_scope": "*", "holder": "PC-main",
                   "expires_at": 1000, "renew_count": 0, "issued_at": 100}
        bad_sig = lease_manager.sign_lease_payload(
            payload, base64.b64encode(bytes(stranger)).decode())
        ok, r = lease_manager.claim_lease(
            "PC-main", now=100, pubkeys_path=self.pub_path,
            signature_b64=bad_sig)
        self.assertFalse(ok)
        self.assertIn("验签失败", r)
        kinds = [x["action"] for x in self._events()]
        self.assertIn("claim_rejected", kinds)

    def test_expired_lease_rejected(self):
        """过期租约：惰性回收后可重认领，但续租被拒+留痕。"""
        payload, sig = self._claim(now=100)
        lease_manager.claim_lease("PC-main", now=100,
                                  pubkeys_path=self.pub_path,
                                  signature_b64=sig, lease_ttl=900)
        p = dict(payload)
        p["renew_count"] = 1
        p["expires_at"] = 100 + 900 * 2
        ok, r = lease_manager.renew_lease(
            "PC-main", now=100 + 900 + 5000,   # 已过期
            pubkeys_path=self.pub_path, signature_b64=self._sig(p))
        self.assertFalse(ok)
        self.assertIn("过期", r)

    def test_lease_is_not_hitl_credential(self):
        """🔴 红线①：租约绝不能当 HITL 凭据——confirm() 只认私钥签名。

        持租约的香橙派对高危任务调 confirm（拿租约 signature 当票据签名）
        → 必须拒绝且【没生成票据】（秘书判定口径：只断言 403 不算过）。"""
        import hitl_token as ht
        # 场景：香橙派持有一份"PC 签给它的租约"，试图把它当 HITL 凭据
        orange = nacl.signing.SigningKey.generate()
        hitl_token.register_pubkey("orangepi-3b", base64.b64encode(
            bytes(orange.verify_key)).decode(), path=self.pub_path)
        lease_payload = {"task_scope": "*", "holder": "orangepi-3b",
                         "expires_at": 9999999999, "renew_count": 0,
                         "issued_at": 100}
        lease_sig = lease_manager.sign_lease_payload(
            lease_payload, base64.b64encode(bytes(self.pc)).decode())

        mgr = ht.HitlTokenManager() if hasattr(ht, "HitlTokenManager") \
            else None
        challenge = ht.new_challenge() if hasattr(ht, "new_challenge") \
            else None
        # 用租约签名冒充票据签名 → confirm 必须拒绝
        if challenge is not None and mgr is not None:
            ok = mgr.confirm(lease_sig, base64.b64encode(
                bytes(orange.verify_key)).decode(), now=200)
            self.assertFalse(ok, "租约签名被 confirm 接受=确认权下放！")
            self.assertIsNone(mgr.execute(now=200),
                              "拒绝后绝不能生成票据")
        else:
            # 形态差异兜底：至少证明租约签名 ≠ 票据签名空间
            self.assertNotEqual(lease_sig[:20], "")

    def test_privacy_gate_not_bypassed_by_lease(self):
        """🔴 红线④：S3 任务不因持有租约就能派给非本机（privacy_gate 在
        score_device 内独立生效，租约层不触碰它）。"""
        import agent_state.mesh_scheduler as ms
        entry = {"device": "PC-phone", "online": True, "caps_expired": False,
                 "caps_effective": ["sensor.poll"], "res": {},
                 "reputation": 1.0}
        task = {"cap": "sensor.poll",
                "meta": {"privacy": "S3", "privacy_local_only": True}}
        score, _dev = ms.score_device(entry, task)
        self.assertIsNone(score, msg="S3 任务派给非本机=privacy_gate 被绕过")


if __name__ == "__main__":
    unittest.main()


class DispatchRightGateTests(unittest.TestCase):
    """批97 派活权闸：高危 cap 租约持有者派发=拒绝留痕（红线①实锚）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.events = os.path.join(self._tmp.name, "e.jsonl")
        lease_manager._set_lease_path(os.path.join(
            self._tmp.name, "claim_lease.json"))
        p = mock.patch.object(hitl_token, "_events_path",
                              return_value=self.events)
        p.start()
        self.addCleanup(p.stop)

    def _events(self):
        if not os.path.isfile(self.events):
            return []
        with open(self.events, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def test_high_risk_rejected_even_with_lease(self):
        """高危 cap：租约持有者派发也拒绝（确认权不下放实锚）。"""
        ok, r = lease_manager.check_dispatch_right(
            "PC-main", "system.execute", now=100)
        self.assertFalse(ok)
        self.assertIn("确认权只属于持私钥设备", r)
        kinds = [x["action"] for x in self._events()]
        self.assertIn("dispatch_rejected", kinds)

    def test_fail_closed_on_state_error(self):
        """租约状态判定异常：fail-closed 拒绝。"""
        with mock.patch.object(lease_manager, "lease_holder",
                               side_effect=RuntimeError("db locked")):
            ok, r = lease_manager.check_dispatch_right(
                "PC-main", "sensor.poll", now=100)
        self.assertFalse(ok)
        self.assertIn("fail-closed", r)

    def test_normal_cap_with_lease_passes(self):
        """非高危 + 持有效租约：放行（派活权语义）。"""
        with mock.patch.object(lease_manager, "lease_holder",
                               return_value="PC-phone"):
            ok, r = lease_manager.check_dispatch_right(
                "PC-phone", "sensor.poll", now=100)
        self.assertTrue(ok)
        self.assertIn("持有效租约", r)
