# -*- coding: utf-8 -*-
"""批T11：tunnel_identity 私钥 DPAPI 加密落盘——roundtrip／明文兼容迁移／
指纹不变／加密态解不开拒绝重生成（防静默换身份断连）。全部 tmp 目录，不碰真件。"""
import base64
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import relay_crypto  # noqa: E402
from nacl.public import PrivateKey  # noqa: E402


class TunnelIdentityDpapiTests(unittest.TestCase):
    def _tmp_path(self):
        d = tempfile.mkdtemp(prefix="xj3_id_dpapi_")
        return os.path.join(d, "tunnel_identity.json")

    def test_1_create_writes_encrypted_no_plaintext_key(self):
        """新建身份 → 文件为 xj3dpapi1: 加密态，raw 里无 private_key 明文。"""
        p = self._tmp_path()
        sk = relay_crypto.load_or_create_identity(p)
        self.assertIsInstance(sk, PrivateKey)
        with open(p, "r", encoding="ascii") as f:
            raw = f.read()
        self.assertTrue(raw.startswith("xj3dpapi1:"))
        self.assertNotIn("private_key", raw)
        self.assertNotIn(base64.b64encode(bytes(sk)).decode("ascii"), raw)

    def test_2_roundtrip_same_key_same_fingerprint(self):
        """加密读回 = 同一把私钥（fingerprint 一致）。"""
        p = self._tmp_path()
        sk1 = relay_crypto.load_or_create_identity(p)
        sk2 = relay_crypto.load_or_create_identity(p)
        self.assertEqual(bytes(sk1), bytes(sk2))
        self.assertEqual(relay_crypto.fingerprint(bytes(sk1.public_key)),
                         relay_crypto.fingerprint(bytes(sk2.public_key)))

    def test_3_plaintext_compat_read_once_auto_migrate(self):
        """旧明文 JSON → 兼容读出同一把私钥；文件自动转加密态、明文消失。"""
        p = self._tmp_path()
        sk = PrivateKey.generate()
        doc = {"private_key": base64.b64encode(bytes(sk)).decode("ascii"),
               "public_key": base64.b64encode(bytes(sk.public_key)).decode("ascii"),
               "fingerprint": relay_crypto.fingerprint(bytes(sk.public_key)),
               "created_at": "2026-12-06 00:00:00"}
        with open(p, "w", encoding="ascii") as f:
            f.write(json.dumps(doc, indent=2))
        sk2 = relay_crypto.load_or_create_identity(p)
        self.assertEqual(bytes(sk), bytes(sk2))   # 指纹不变=手机零重配
        with open(p, "r", encoding="ascii") as f:
            raw = f.read()
        self.assertTrue(raw.startswith("xj3dpapi1:"))
        self.assertNotIn("private_key", raw)      # 明文已消失

    def test_4_encrypted_unreadable_refuses_regenerate(self):
        """加密态解不开（他机拷贝）→ RuntimeError 拒绝重生成，绝不静默换身份。"""
        p = self._tmp_path()
        relay_crypto.load_or_create_identity(p)
        # 篡改密文（模拟拷到别的机器/用户解不开）
        with open(p, "r", encoding="ascii") as f:
            raw = f.read()
        broken = raw[:12] + ("A" if raw[12] != "A" else "B") + raw[13:]
        with open(p, "w", encoding="ascii") as f:
            f.write(broken)
        with self.assertRaises(RuntimeError):
            relay_crypto.load_or_create_identity(p)

    def test_5_corrupt_plaintext_keeps_legacy_regen(self):
        """明文损坏（旧口径）→ 重新生成+告警，新文件转加密态。"""
        p = self._tmp_path()
        with open(p, "w", encoding="ascii") as f:
            f.write("{broken json!!!")
        sk = relay_crypto.load_or_create_identity(p)
        self.assertIsInstance(sk, PrivateKey)
        with open(p, "r", encoding="ascii") as f:
            self.assertTrue(f.read().startswith("xj3dpapi1:"))


if __name__ == "__main__":
    unittest.main()
