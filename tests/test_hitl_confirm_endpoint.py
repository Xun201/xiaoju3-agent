# -*- coding: utf-8 -*-
"""批112 HITL 闭环端到端测试：预留→签名→确认→执行 / 拒绝路径 / 公钥注册。"""
import base64
import os
import tempfile
import unittest
from unittest import mock

import hitl_token
import tools



def _new_keypair():
    from nacl.signing import SigningKey
    sk = SigningKey.generate()
    pk_b64 = base64.b64encode(bytes(sk.verify_key)).decode("ascii")
    return sk, pk_b64


def _sign(sk, sess):
    ticket = sess._ticket_bytes()
    return base64.b64encode(sk.sign(ticket).signature).decode("ascii")


class HitlE2ETests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hitl112_")
        self.pk_path = os.path.join(self.tmp, "pubkeys.json")
        self.sk, self.pk_b64 = _new_keypair()
        hitl_token.register_pubkey("console", self.pk_b64, path=self.pk_path)
        # 注入隔离管理器（不碰真实 agent_state/hitl_pubkeys.json）
        tools._HITL_MGR = hitl_token.HitlManager(pubkeys_path=self.pk_path)
        tools._HITL_PENDING.clear()
        # standing_orders 保守回落关闭：强制 require_ask=True 走 HITL 链
        import proactive
        self._patchers = [
            mock.patch.object(proactive, "load_standing_orders",
                              return_value={"valid": True}),
            mock.patch.object(proactive, "standing_orders_require_ask",
                              return_value=True),
        ]
        for p in self._patchers:
            p.start()

    def tearDown(self):
        for p in self._patchers:
            p.stop()
        tools._HITL_PENDING.clear()

    def _reserve(self, tool="delete_file", args=None):
        reply = tools._deny_high_risk(tool, args or {"path": "demo"})
        self.assertIn("挑战 nonce", reply)
        # 差量断言（批111 口径）：模块全局簿可能被全仓时序写入，不设绝对值
        self.assertGreaterEqual(len(tools._HITL_PENDING), 1)
        nonce = next(iter(tools._HITL_PENDING))
        sess = tools._HITL_PENDING[nonce]["sess"]
        return nonce, sess

    def test_end_to_end_reserve_confirm_execute(self):
        """全链：高危→预留→签名→确认→执行 EXECUTED。"""
        nonce, sess = self._reserve()
        sig = _sign(self.sk, sess)
        st, msg, tool, _ = tools.hitl_confirm_and_execute(
            nonce, sig, device_id="console")
        self.assertEqual(st, hitl_token.EXECUTED)
        self.assertEqual(tool, "delete_file")
        self.assertNotIn(nonce, tools._HITL_PENDING)   # 已消费出簿

    def test_unconfirmed_execute_denied(self):
        """未确认直接 execute → DENY（'同意'文本不是凭据）。"""
        nonce, _ = self._reserve()
        st, msg, _, _ = tools.hitl_confirm_and_execute(
            nonce, "bGllbl9zaWdfZm9yZ2VyeQ==", device_id="console")
        self.assertNotEqual(st, hitl_token.EXECUTED)
        self.assertEqual(tools._HITL_MGR._sessions[nonce].state,
                         hitl_token.CANCELLED)   # 错签烧票 fail-closed

    def test_wrong_signature_denied(self):
        """错签（对错误票据字节签名）→ TAMPER 拒绝且 execute 拒绝。"""
        nonce, sess = self._reserve()
        forged = base64.b64encode(b"x" * 64).decode("ascii")
        st, msg, _, _ = tools.hitl_confirm_and_execute(nonce, forged)
        self.assertEqual(st, hitl_token.TAMPER)
        st2, msg2 = tools._HITL_MGR.execute(nonce)
        self.assertNotEqual(st2, hitl_token.EXECUTED)

    def test_endpoint_confirm_via_dashboard(self):
        """dashboard /api/hitl/confirm 一条命令端到端（flask test client）。"""
        import xiaoju3_dashboard as dashboard
        client = dashboard.app.test_client()
        nonce, sess = self._reserve()
        sig = _sign(self.sk, sess)
        r = client.post("/api/hitl/confirm", json={
            "nonce": nonce.hex(), "signature": sig})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["data"]["state"], hitl_token.EXECUTED)

    def test_endpoint_bad_nonce_400(self):
        import xiaoju3_dashboard as dashboard
        client = dashboard.app.test_client()
        r = client.post("/api/hitl/confirm", json={"nonce": "zz", "signature": "x"})
        self.assertEqual(r.status_code, 400)

    def test_pubkey_register_endpoint(self):
        import xiaoju3_dashboard as dashboard
        client = dashboard.app.test_client()
        sk2, pk2 = _new_keypair()
        with mock.patch.object(tools, "_HITL_MGR",
                               hitl_token.HitlManager(pubkeys_path=self.pk_path)):
            r = client.post("/api/hitl/pubkey", json={
                "device_id": "phone_a", "public_key": pk2})
            self.assertEqual(r.status_code, 200)
            table = hitl_token.load_pubkeys(self.pk_path)
            self.assertIn("phone_a", table)
            self.assertFalse(table["phone_a"]["revoked"])


if __name__ == "__main__":
    unittest.main()
