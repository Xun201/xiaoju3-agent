# -*- coding: utf-8 -*-
"""S1-1 TTL 认证契约锚（2026-11-04 老板批复：A 口径降级 + 默认 7 天）。

锚四组：
  A. auth.py：derive_ttl_token 派生口径 + ttl_token_matches 常数时间校验
  B. server.py 注册分支：ttl 优先 → fallback 长期 token（源码结构锚）
  C. tunnel_client.build_register_frame：secret 提供时双发 ttl 字段
  D. 手机端源码：relayTtl 读取器 + register 组包 + 领养落键（三源同步锚另测）
  E. 签发端：配对载荷含 ttl_token/ttl_exp 字段
"""

import hashlib
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELAY_DIR = os.path.join(ROOT, "_dev", "relay")
sys.path.insert(0, RELAY_DIR)

import auth as relay_auth            # noqa: E402  (_dev/relay/auth.py)
import tunnel_client                 # noqa: E402


class AuthTtlTests(unittest.TestCase):
    """A. auth 模块 TTL 派生与校验。"""

    def test_derive_ttl_token_formula(self):
        secret = b"\x01" * 32
        tok = relay_auth.derive_ttl_token(secret, "PHONE-AB12", 1700000000)
        expect = hashlib.sha256(
            secret + b"PHONE-AB12" + b"1700000000").hexdigest()
        self.assertEqual(tok, expect)

    def test_ttl_matches_true_false(self):
        secret = b"\x02" * 32
        tok = relay_auth.derive_ttl_token(secret, "PC-X", 1800000000)
        self.assertTrue(relay_auth.ttl_token_matches(
            secret, "PC-X", 1800000000, tok))
        self.assertFalse(relay_auth.ttl_token_matches(
            secret, "PC-X", 1800000001, tok))          # exp 变=凭证变
        self.assertFalse(relay_auth.ttl_token_matches(
            secret, "PC-Y", 1800000000, tok))          # 设备变=不匹配
        self.assertFalse(relay_auth.ttl_token_matches(
            secret, "PC-X", 1800000000, None))         # 非法类型
        self.assertFalse(relay_auth.ttl_token_matches(
            secret, "PC-X", "1800000000", tok))        # exp 非 int

    def test_ttl_differs_from_long_term(self):
        secret = b"\x03" * 32
        ttl = relay_auth.derive_ttl_token(secret, "D", 1800000000)
        long_term = relay_auth.derive_account_token(secret, "D")
        self.assertNotEqual(ttl, long_term)


class ServerRegisterBranchTests(unittest.TestCase):
    """B. server.py 注册分支源码锚（ttl 优先 + fallback 结构在位）。"""

    def test_register_branch_has_ttl_fallback(self):
        src = open(os.path.join(RELAY_DIR, "server.py"), encoding="utf-8").read()
        # ttl 优先校验逻辑在位
        self.assertIn('ttl_tok = frame.get("ttl_token")', src)
        self.assertIn('ttl_exp > int(time.time())', src)
        self.assertIn("ttl_token_matches(self.master_secret, device_id", src)
        # A 口径降级：ttl_ok or 长期 token（不拒连）
        self.assertIn(
            "token_ok = ttl_ok or token_matches(self.master_secret, device_id, token)",
            src)
        # ack 带 auth 来源提示
        self.assertIn('"auth": "ttl" if ttl_ok else "token"', src)

    def test_protocol_version_unchanged(self):
        """零破坏锚：协议版本仍=1（增量字段不升版）。"""
        src = open(os.path.join(RELAY_DIR, "server.py"), encoding="utf-8").read()
        self.assertIn("PROTOCOL_VERSION = 1", src)


class PcFrameTests(unittest.TestCase):
    """C. PC 端 register 帧：secret 双发 ttl，无 secret 旧形态。"""

    def test_frame_with_secret_has_ttl(self):
        secret = b"\x04" * 32
        frame = tunnel_client.build_register_frame(
            "acc", "PC-X", "long-token", secret=secret)
        self.assertEqual(frame["token"], "long-token")       # 长期 token 保留
        self.assertIn("ttl_token", frame)
        self.assertIn("ttl_exp", frame)
        # ttl 派生口径与 auth.py 一致
        expect = relay_auth.derive_ttl_token(
            secret, "PC-X", frame["ttl_exp"])
        self.assertEqual(frame["ttl_token"], expect)
        # 默认 7 天窗口
        self.assertGreater(frame["ttl_exp"], time.time() + 6.9 * 86400)
        self.assertLess(frame["ttl_exp"], time.time() + 7.1 * 86400)

    def test_frame_without_secret_legacy_shape(self):
        """旧调用形态（无 secret）：帧=旧五字段，绝无 ttl 字段（旧端零感知）。"""
        frame = tunnel_client.build_register_frame("acc", "PC-X", "tok")
        self.assertNotIn("ttl_token", frame)
        self.assertNotIn("ttl_exp", frame)
        self.assertEqual(frame["protocol_version"], 1)


class MobileSourceTests(unittest.TestCase):
    """D. 手机端源码锚。"""

    def test_relay_ttl_reader_present(self):
        js = open(os.path.join(ROOT, "mobile_app.js"), encoding="utf-8").read()
        self.assertIn("function relayTtl()", js)
        # 过期检查在位（未过期才带）
        self.assertIn("exp > Math.floor(Date.now() / 1000)", js)
        # register 组包附带逻辑
        self.assertIn("reg.ttl_token = ttl.token", js)
        # 领养落键
        self.assertIn("localStorage.setItem('xj3_relay_ttl_token'", js)

    def test_mobile_js_three_source_sync(self):
        """三源字节全等：源=www=assets。"""
        import hashlib
        h = []
        for p in ("mobile_app.js",
                  os.path.join("android_app", "www", "mobile_app.js"),
                  os.path.join("android_app", "android", "app", "src", "main",
                               "assets", "public", "mobile_app.js")):
            with open(os.path.join(ROOT, p), "rb") as f:
                h.append(hashlib.sha256(f.read()).hexdigest())
        self.assertEqual(len(set(h)), 1)


class IssuerPayloadTests(unittest.TestCase):
    """E. 签发端载荷结构锚。"""

    def test_pairing_payload_has_ttl_fields(self):
        src = open(os.path.join(ROOT, "xiaoju3_dashboard.py"),
                   encoding="utf-8").read()
        self.assertIn('"ttl_token": ttl_token', src)
        self.assertIn('"ttl_exp": ttl_exp', src)
        # 时长 env 可调 + 默认 7
        self.assertIn('XIAOJU3_TUNNEL_TTL_DAYS', src)


if __name__ == "__main__":
    unittest.main()
