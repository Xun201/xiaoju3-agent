# -*- coding: utf-8 -*-
"""批48 / M4 身份透传（2026-11-07，旧版零破坏）——云端中继侧契约测试。

覆盖：
  A. auth.py 四个新纯函数：derive_identity_sig / identity_sig_matches /
     derive_relay_attestation / relay_attestation_matches 的派生公式与校验
     （错误类型 / 过期 / 伪造 / 常数时间比较不抛异常）。
  B. server.py 源码锚：PROTOCOL_VERSION 仍为 1（防误升版本断连），
     S1-1 TTL 既有静态锚语句形态不被本批改动破坏，三处盖章接线在位。
  C. 真实本地 WS 端到端实测（进程内 aiohttp 起真实 RelayServer + build_app）：
     - 旧 register（无任何身份字段）→ 注册成功 / identity_id=None /
       连接不关闭（query_online 仍可应答）——旧版兼容实证；
     - 伪造签名 register → 注册成功 / identity_id=None / 不拒连；
     - 合法签名 register → identity_id 正确 / 服务端盖章可校验；
     - register_ack / presence(online+offline) / online_list 三处均含
       服务端覆盖写入的 identity_id + identity_sig，attestation 校验通过。

纪律：所有身份字段均为可选增量；任何情况下不因身份字段改变连接生命周期。
本文件按文件路径装载 _dev/relay 源码（临时 sys.modules 隔离，零污染），
不 import 仓库生产模块、不读写真 secret.key、零外网依赖。
"""
import asyncio
import hashlib
import hmac
import importlib.util
import json
import os
import re
import sys
import tempfile
import time
import unittest

import aiohttp
from aiohttp import web

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RELAY_DIR = os.path.join(ROOT, "_dev", "relay")


def _load_relay_modules():
    """按文件路径装载 _dev/relay/auth.py 与 server.py（临时 sys.modules 隔离）。

    server.py 顶层 `from auth import ...` 会命中 sys.modules['auth']；装载后
    立即恢复原状，避免污染其它测试对同名模块的 import（_dev 与仓库生产模块
    互不依赖铁律）。不动 sys.path，零副作用。
    """
    had_auth = "auth" in sys.modules
    old_auth = sys.modules.get("auth")
    try:
        auth_spec = importlib.util.spec_from_file_location(
            "auth", os.path.join(RELAY_DIR, "auth.py"))
        auth_mod = importlib.util.module_from_spec(auth_spec)
        sys.modules["auth"] = auth_mod
        auth_spec.loader.exec_module(auth_mod)
        server_spec = importlib.util.spec_from_file_location(
            "xj3_m4_relay_server", os.path.join(RELAY_DIR, "server.py"))
        server_mod = importlib.util.module_from_spec(server_spec)
        server_spec.loader.exec_module(server_mod)
    finally:
        if had_auth:
            sys.modules["auth"] = old_auth
        else:
            sys.modules.pop("auth", None)
    return auth_mod, server_mod


relay_auth, relay_server = _load_relay_modules()

_CLOSED_TYPES = (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING,
                 aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR)


def _reg(account, device_id, device_type, **extra):
    """构造 register 帧（protocol_version 恒 1，旧版五字段形态）。"""
    f = {"type": "register", "account_id": account,
         "device_id": device_id, "device_type": device_type,
         "protocol_version": 1, "token": ""}
    f.update(extra)
    return f


async def _recv_type(ws, want_type, timeout=5.0, match=None):
    """收帧直到命中 want_type（跳过 ping/pong 等其它帧）；关闭/超时返 None。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            msg = await ws.receive(timeout=max(0.1, deadline - time.monotonic()))
        except asyncio.TimeoutError:
            return None
        if msg.type == aiohttp.WSMsgType.TEXT:
            try:
                f = json.loads(msg.data)
            except (ValueError, TypeError):
                continue
            if isinstance(f, dict) and f.get("type") == want_type \
                    and (match is None or match(f)):
                return f
        elif msg.type in _CLOSED_TYPES:
            return None
    return None


# ===========================================================================
# A. auth.py 四个新纯函数
# ===========================================================================
class AuthIdentityPureTests(unittest.TestCase):
    SECRET = b"\x11" * 32

    def test_derive_identity_sig_formula(self):
        got = relay_auth.derive_identity_sig(self.SECRET, "PHONE-AB12", "id-x", 1700000000)
        expect = hmac.new(self.SECRET, b"PHONE-AB12|id-x|1700000000",
                          hashlib.sha256).hexdigest()
        self.assertEqual(got, expect)
        self.assertRegex(got, r"^[0-9a-f]{64}$")

    def test_identity_sig_matches_true_expiry_and_forgery(self):
        s = self.SECRET
        exp = 1800000000
        sig = relay_auth.derive_identity_sig(s, "D1", "id-1", exp)
        # 合法：now < exp
        self.assertTrue(relay_auth.identity_sig_matches(s, "D1", "id-1", exp, sig, now=exp - 1))
        # 过期：now >= exp 一律 False（含相等，契约要求严格 >）
        self.assertFalse(relay_auth.identity_sig_matches(s, "D1", "id-1", exp, sig, now=exp))
        self.assertFalse(relay_auth.identity_sig_matches(s, "D1", "id-1", exp, sig, now=exp + 1))
        # 伪造 / 错参：任一因子变化即不匹配
        self.assertFalse(relay_auth.identity_sig_matches(s, "D2", "id-1", exp, sig, now=exp - 1))
        self.assertFalse(relay_auth.identity_sig_matches(s, "D1", "id-2", exp, sig, now=exp - 1))
        self.assertFalse(relay_auth.identity_sig_matches(b"\x00" * 32, "D1", "id-1", exp, sig, now=exp - 1))
        self.assertFalse(relay_auth.identity_sig_matches(s, "D1", "id-1", exp + 1, sig, now=exp - 1))
        self.assertFalse(relay_auth.identity_sig_matches(s, "D1", "id-1", exp, "0" * 64, now=exp - 1))
        # 非法类型：exp 非 int / presented 非 str
        self.assertFalse(relay_auth.identity_sig_matches(s, "D1", "id-1", "1800000000", sig))
        self.assertFalse(relay_auth.identity_sig_matches(s, "D1", "id-1", True, sig))
        self.assertFalse(relay_auth.identity_sig_matches(s, "D1", "id-1", None, sig))
        self.assertFalse(relay_auth.identity_sig_matches(s, "D1", "id-1", exp, None))
        self.assertFalse(relay_auth.identity_sig_matches(s, "D1", "id-1", exp, 12345))
        # now 缺省走 time.time()：未来 exp 应通过
        future = int(time.time()) + 3600
        sig2 = relay_auth.derive_identity_sig(s, "D1", "id-1", future)
        self.assertTrue(relay_auth.identity_sig_matches(s, "D1", "id-1", future, sig2))

    def test_identity_sig_matches_never_raises(self):
        """任何类型/密钥组合一律返回 bool False，绝不抛异常（常数时间口径）。"""
        s = self.SECRET
        bad = [
            (s, "D", "i", "not-int", "sig"),
            (s, "D", "i", None, "sig"),
            (s, "D", "i", True, "sig"),
            (s, "D", "i", 9999999999, 12345),
            (s, "D", "i", 9999999999, ["a"]),
            (None, "D", "i", 9999999999, "sig"),          # hmac.new(None) 抛 -> 捕获
            ("not-bytes", "D", "i", 9999999999, "sig"),
            (s, 123, "i", 9999999999, "sig"),
            (s, "D", ["i"], 9999999999, "sig"),
        ]
        for args in bad:
            with self.subTest(args=repr(args)[:90]):
                r = relay_auth.identity_sig_matches(*args)
                self.assertIsInstance(r, bool)
                self.assertFalse(r)

    def test_derive_relay_attestation_formula(self):
        got = relay_auth.derive_relay_attestation(self.SECRET, "PC-X", "id-9", "acc")
        expect = hmac.new(self.SECRET, b"PC-X|id-9|acc", hashlib.sha256).hexdigest()
        self.assertEqual(got, expect)
        self.assertRegex(got, r"^[0-9a-f]{64}$")
        # 消息域隔离：与 identity_sig 口径不同，绝不相等
        self.assertNotEqual(got, relay_auth.derive_identity_sig(self.SECRET, "PC-X", "id-9", 0))

    def test_relay_attestation_matches_true_false(self):
        s = self.SECRET
        sig = relay_auth.derive_relay_attestation(s, "PC-X", "id-9", "acc")
        self.assertTrue(relay_auth.relay_attestation_matches(s, "PC-X", "id-9", "acc", sig))
        self.assertFalse(relay_auth.relay_attestation_matches(s, "PC-Y", "id-9", "acc", sig))
        self.assertFalse(relay_auth.relay_attestation_matches(s, "PC-X", "id-8", "acc", sig))
        self.assertFalse(relay_auth.relay_attestation_matches(s, "PC-X", "id-9", "acc2", sig))
        self.assertFalse(relay_auth.relay_attestation_matches(b"\x00" * 32, "PC-X", "id-9", "acc", sig))
        self.assertFalse(relay_auth.relay_attestation_matches(s, "PC-X", "id-9", "acc", "0" * 64))
        self.assertFalse(relay_auth.relay_attestation_matches(s, "PC-X", "id-9", "acc", None))
        self.assertFalse(relay_auth.relay_attestation_matches(s, "PC-X", "id-9", "acc", 12345))

    def test_relay_attestation_matches_never_raises(self):
        s = self.SECRET
        bad = [
            (None, "D", "i", "acc", "sig"),
            ("not-bytes", "D", "i", "acc", "sig"),
            (s, "D", "i", "acc", None),
            (s, "D", "i", "acc", 123),
            (s, "D", "i", "acc", ["x"]),
            (s, 1, 2, 3, "sig"),
        ]
        for args in bad:
            with self.subTest(args=repr(args)[:90]):
                r = relay_auth.relay_attestation_matches(*args)
                self.assertIsInstance(r, bool)
                self.assertFalse(r)


# ===========================================================================
# B. server.py 源码锚（版本冻结 + 既有锚不破坏 + 三处盖章接线）
# ===========================================================================
class ServerSourceAnchorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(RELAY_DIR, "server.py"), encoding="utf-8") as f:
            cls.src = f.read()

    def test_protocol_version_still_1(self):
        """PROTOCOL_VERSION 绝不提升（升版=强制字段=断连，队令最高纪律）。"""
        self.assertEqual(relay_server.PROTOCOL_VERSION, 1)
        self.assertIn("PROTOCOL_VERSION = 1", self.src)

    def test_s11_ttl_static_anchors_preserved(self):
        """test_s11_ttl_auth.py 依赖的既有语句形态一字未动。"""
        for anchor in (
            'ttl_tok = frame.get("ttl_token")',
            'ttl_exp > int(time.time())',
            'ttl_token_matches(self.master_secret, device_id',
            'token_ok = ttl_ok or token_matches(self.master_secret, device_id, token)',
            '"auth": "ttl" if ttl_ok else "token"',
        ):
            with self.subTest(anchor=anchor):
                self.assertIn(anchor, self.src, "S1-1 静态锚失配: " + anchor)

    def test_m4_attestation_wiring_anchors(self):
        for anchor in (
            '"token_ok", "identity_id"',                 # Device.__slots__
            'self.identity_id = identity_id',             # Device 默认 None
            'def _identity_attest(',                      # 服务端盖章 helper
            'raw_iid = frame.get("identity_id")',         # 注册读可选字段
            'identity_sig_matches(self.master_secret, device_id',
            'derive_relay_attestation(',
            '"identity_id": iid, "identity_sig": isig',
            # 批48-fix：relay_data 外层转发帧盖章（密文 data 原样透传）
            '_iid, _isig = self._identity_attest(dev)',
            '"from_identity": _iid, "from_identity_sig": _isig',
            '"data": data, "seq": frame.get("seq")',
        ):
            with self.subTest(anchor=anchor):
                self.assertIn(anchor, self.src)
        # register_ack / presence / snapshot_online / relay_data 四处均调用盖章 helper
        self.assertGreaterEqual(self.src.count("self._identity_attest("), 4)


# ===========================================================================
# B2. 批48-fix 部署红线：server.py 内联自包含 + auth.py 契约副本一致
# ===========================================================================
class ServerSelfContainedTests(unittest.TestCase):
    """deploy_cloud.py 只上传 server.py，云端 auth.py 为旧版（无 M4 符号）。

    server.py 必须自带 4 个 helper（运行期零依赖 auth.py 新符号）；auth.py
    同名函数保留为契约副本，两副本派生/校验结果逐字一致。
    """
    SECRET = b"\x33" * 32

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(RELAY_DIR, "server.py"), encoding="utf-8") as f:
            cls.src = f.read()

    def test_from_auth_import_is_legacy_only(self):
        """`from auth import` 恢复老符号列表，绝不含 M4 新符号（防部署 ImportError）。"""
        self.assertIn(
            "from auth import (load_or_create_master_secret, token_matches,\n"
            "                   derive_ttl_token, ttl_token_matches)", self.src)
        m = re.search(r"from auth import \([^)]*\)", self.src)
        self.assertIsNotNone(m, "未找到 from auth import 语句")
        for name in ("derive_identity_sig", "identity_sig_matches",
                     "derive_relay_attestation", "relay_attestation_matches"):
            self.assertNotIn(name, m.group(0),
                             "from auth import 泄漏 M4 新符号（部署会 ImportError）: " + name)

    def test_four_helpers_inlined_as_module_defs(self):
        """4 个 helper 在 server.py 模块级自带 define（不靠 import）。"""
        for name in ("derive_identity_sig", "identity_sig_matches",
                     "derive_relay_attestation", "relay_attestation_matches"):
            with self.subTest(name=name):
                self.assertIn("def " + name + "(", self.src)

    def test_derive_helpers_identical_to_auth_copy(self):
        """server 内联副本与 auth.py 契约副本派生结果逐字一致。"""
        s = self.SECRET
        for did, iid, exp in (("PHONE-A", "id-x", 1700000000),
                              ("PC-B", "creator-01", int(time.time()) + 3600),
                              ("D", "", 1)):
            with self.subTest(case=(did, iid, exp)):
                self.assertEqual(
                    relay_server.derive_identity_sig(s, did, iid, exp),
                    relay_auth.derive_identity_sig(s, did, iid, exp))
        for did, iid, acc in (("PC-A", "id-A", "acc-1"),
                              ("PHONE-B", "", "acc-2")):
            with self.subTest(case=(did, iid, acc)):
                self.assertEqual(
                    relay_server.derive_relay_attestation(s, did, iid, acc),
                    relay_auth.derive_relay_attestation(s, did, iid, acc))

    def test_matches_helpers_identical_to_auth_copy(self):
        """两副本 matches 对同一输入（含非法/过期/伪造）返回同一 bool。"""
        s = self.SECRET
        exp = int(time.time()) + 3600
        sig = relay_server.derive_identity_sig(s, "D", "id", exp)
        att = relay_server.derive_relay_attestation(s, "D", "id", "acc")
        for name, args in (
            ("identity_ok", (s, "D", "id", exp, sig, exp - 1)),
            ("identity_expired", (s, "D", "id", exp, sig, exp + 1)),
            ("identity_forged", (s, "D", "id", exp, "0" * 64, exp - 1)),
            ("identity_badtype", (s, "D", "id", "x", sig, None)),
        ):
            with self.subTest(name=name):
                self.assertEqual(
                    relay_server.identity_sig_matches(*args),
                    relay_auth.identity_sig_matches(*args))
        for name, args in (
            ("att_ok", (s, "D", "id", "acc", att)),
            ("att_forged", (s, "D", "id", "acc", "0" * 64)),
            ("att_badtype", (s, "D", "id", "acc", None)),
        ):
            with self.subTest(name=name):
                self.assertEqual(
                    relay_server.relay_attestation_matches(*args),
                    relay_auth.relay_attestation_matches(*args))


# ===========================================================================
# C. 真实本地 WS 端到端实测（进程内 aiohttp，零外网依赖）
# ===========================================================================
class RelayIdentityWsE2ETests(unittest.TestCase):
    """起真实 RelayServer + build_app，用 aiohttp 客户端打 /ws 全握手。"""

    SECRET = b"\x5a" * 32

    def _run(self, scenario, require_auth=False):
        secret = self.SECRET
        with tempfile.TemporaryDirectory(prefix="xj3_m4_") as tmp:
            async def _main():
                srv = relay_server.RelayServer(
                    master_secret=secret, require_auth=require_auth)
                srv._rate_state_path = os.path.join(tmp, "rate_state.json")
                app = relay_server.build_app(srv)
                runner = web.AppRunner(app)
                await runner.setup()
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                port = runner.addresses[0][1]
                try:
                    async with aiohttp.ClientSession() as sess:
                        return await scenario(sess, port, srv, secret)
                finally:
                    await runner.cleanup()
            return asyncio.run(_main())

    @staticmethod
    async def _probe(sess, port, srv, reg, account, device_id):
        """单客户端：注册 -> 收 ack -> 查在线（连接存活实证）-> 读服务端 Device。"""
        ws = await sess.ws_connect(f"http://127.0.0.1:{port}/ws")
        try:
            await ws.send_json(reg)
            ack = await _recv_type(ws, "register_ack")
            closed = ws.closed
            online = None
            if not closed:
                await ws.send_json({"type": "query_online"})
                online = await _recv_type(ws, "online_list")
            dev = srv.routes.get(account, {}).get(device_id)
            return {"ack": ack, "closed": closed, "online": online,
                    "dev_iid": getattr(dev, "identity_id", "NO_DEV")}
        finally:
            await ws.close()

    def test_legacy_register_no_identity_fields(self):
        """旧版兼容实证：不带任何身份字段 → 注册成功 / identity_id=None /
        连接不关闭（query_online 仍收到 online_list）/ ack 仍带空身份盖章。"""
        secret = self.SECRET
        account, did = "acc-m4", "PC-LEGACY"

        async def scenario(sess, port, srv, sec):
            return await self._probe(sess, port, srv,
                                     _reg(account, did, "PC"), account, did)

        r = self._run(scenario)
        self.assertIsNotNone(r["ack"], "旧版 register 必须收到 register_ack")
        self.assertTrue(r["ack"].get("ok"))
        self.assertFalse(r["closed"], "旧版 register 不得关闭连接")
        self.assertIsNotNone(r["online"], "连接存活实证：query_online 仍收到 online_list")
        self.assertIsNone(r["dev_iid"], "旧端 Device.identity_id 必须为 None")
        # register_ack 两字段由服务端覆盖写入：身份空串 + 对空串盖章
        self.assertEqual(r["ack"].get("identity_id"), "")
        self.assertEqual(
            r["ack"].get("identity_sig"),
            relay_auth.derive_relay_attestation(secret, did, "", account))
        for d in r["online"]["devices"]:
            self.assertIn("identity_id", d)
            self.assertIn("identity_sig", d)

    def test_forged_identity_sig_still_registers(self):
        """伪造签名 → 注册成功 / identity_id=None / 不拒连 / 不关闭；
        客户端自带的 identity_sig 绝不原样转发。"""
        secret = self.SECRET
        account, did = "acc-m4", "PC-FORGE"
        exp = int(time.time()) + 3600
        reg = _reg(account, did, "PC", identity_id="id-evil",
                   identity_sig="0" * 64, identity_exp=exp)

        async def scenario(sess, port, srv, sec):
            return await self._probe(sess, port, srv, reg, account, did)

        r = self._run(scenario)
        self.assertIsNotNone(r["ack"], "伪造签名绝不拒连")
        self.assertTrue(r["ack"].get("ok"))
        self.assertFalse(r["closed"], "伪造签名不得关闭连接")
        self.assertIsNotNone(r["online"], "伪造签名后连接仍存活")
        self.assertIsNone(r["dev_iid"], "伪造签名采信为 None（访客）")
        self.assertEqual(r["ack"].get("identity_id"), "")
        self.assertNotEqual(r["ack"].get("identity_sig"), reg["identity_sig"],
                            "服务端不得原样转发客户端 identity_sig")
        self.assertEqual(
            r["ack"].get("identity_sig"),
            relay_auth.derive_relay_attestation(secret, did, "", account))

    def test_valid_identity_sig_and_ack_attestation(self):
        """合法签名 → identity_id 正确；register_ack / online_list 盖章可校验。"""
        secret = self.SECRET
        account, did, iid = "acc-m4", "PC-VALID", "id-alice"
        exp = int(time.time()) + 3600
        client_sig = relay_auth.derive_identity_sig(secret, did, iid, exp)
        reg = _reg(account, did, "PC", identity_id=iid,
                   identity_sig=client_sig, identity_exp=exp)

        async def scenario(sess, port, srv, sec):
            return await self._probe(sess, port, srv, reg, account, did)

        r = self._run(scenario)
        self.assertIsNotNone(r["ack"])
        self.assertFalse(r["closed"])
        self.assertIsNotNone(r["online"])
        self.assertEqual(r["dev_iid"], iid)
        self.assertEqual(r["ack"].get("identity_id"), iid)
        self.assertTrue(relay_auth.relay_attestation_matches(
            secret, did, iid, account, r["ack"].get("identity_sig")))
        self.assertNotEqual(r["ack"].get("identity_sig"), client_sig,
                            "服务端盖章 ≠ 客户端签发的 identity_sig")
        entry = next(d for d in r["online"]["devices"] if d["device_id"] == did)
        self.assertEqual(entry["identity_id"], iid)
        self.assertTrue(relay_auth.relay_attestation_matches(
            secret, did, iid, account, entry["identity_sig"]))

    def test_presence_and_online_list_attestation(self):
        """两客户端在线：presence(online/offline) 与 online_list 三处帧均含
        服务端覆盖写入的 identity_id + identity_sig，attestation 校验通过。"""
        secret = self.SECRET
        account = "acc-m4"
        id_a, id_b = "id-A", "id-B"
        exp = int(time.time()) + 3600
        reg_a = _reg(account, "PC-A", "PC", identity_id=id_a,
                     identity_sig=relay_auth.derive_identity_sig(secret, "PC-A", id_a, exp),
                     identity_exp=exp)
        reg_b = _reg(account, "PHONE-B", "Phone", identity_id=id_b,
                     identity_sig=relay_auth.derive_identity_sig(secret, "PHONE-B", id_b, exp),
                     identity_exp=exp)

        async def scenario(sess, port, srv, sec):
            url = f"http://127.0.0.1:{port}/ws"
            wa = await sess.ws_connect(url)
            await wa.send_json(reg_a)
            ack_a = await _recv_type(wa, "register_ack")
            wb = await sess.ws_connect(url)
            await wb.send_json(reg_b)
            ack_b = await _recv_type(wb, "register_ack")
            # B 上线 -> A 收到 presence online（对 B 盖章）
            presence_online = await _recv_type(
                wa, "presence", match=lambda f: f.get("event") == "online")
            # A 查询 -> online_list 含 A、B 两台，均盖章
            await wa.send_json({"type": "query_online"})
            online = await _recv_type(wa, "online_list")
            # B 断开 -> A 收到 presence offline（offline 时 identity 仍保留）
            await wb.close()
            presence_offline = await _recv_type(
                wa, "presence", match=lambda f: f.get("event") == "offline")
            await wa.close()
            return {"ack_a": ack_a, "ack_b": ack_b,
                    "po": presence_online, "pf": presence_offline,
                    "online": online}

        r = self._run(scenario)
        self.assertIsNotNone(r["ack_a"])
        self.assertIsNotNone(r["ack_b"])
        # presence online
        po = r["po"]
        self.assertIsNotNone(po, "A 应收到 B 的 presence online")
        self.assertEqual(po["device_id"], "PHONE-B")
        self.assertEqual(po.get("identity_id"), id_b)
        self.assertTrue(relay_auth.relay_attestation_matches(
            secret, "PHONE-B", id_b, account, po.get("identity_sig")))
        # online_list 两台均盖章
        self.assertEqual(r["online"]["count"], 2)
        by_id = {d["device_id"]: d for d in r["online"]["devices"]}
        self.assertEqual(set(by_id), {"PC-A", "PHONE-B"})
        for did, iid in (("PC-A", id_a), ("PHONE-B", id_b)):
            self.assertEqual(by_id[did]["identity_id"], iid)
            self.assertTrue(relay_auth.relay_attestation_matches(
                secret, did, iid, account, by_id[did]["identity_sig"]))
        # presence offline
        pf = r["pf"]
        self.assertIsNotNone(pf, "A 应收到 B 的 presence offline")
        self.assertEqual(pf["device_id"], "PHONE-B")
        self.assertEqual(pf.get("identity_id"), id_b)
        self.assertTrue(relay_auth.relay_attestation_matches(
            secret, "PHONE-B", id_b, account, pf.get("identity_sig")))

    def test_relay_data_forward_attestation_and_cipher_untouched(self):
        """批48-fix：A(合法身份+合法token)发 relay_data -> B 收到的外层转发帧
        带服务端覆盖写入的 from_identity/from_identity_sig（校验通过），
        密文 data 逐字节不变、from 绑定 sender，且不断连。
        """
        secret = self.SECRET
        account = "acc-m4"
        id_a = "id-sender"
        exp = int(time.time()) + 3600
        # relay_data 转发门槛 dev.token_ok：token = SHA256(secret||device_id)
        reg_a = _reg(account, "PC-SENDER", "PC",
                     token=relay_auth.derive_account_token(secret, "PC-SENDER"),
                     identity_id=id_a,
                     identity_sig=relay_auth.derive_identity_sig(
                         secret, "PC-SENDER", id_a, exp),
                     identity_exp=exp)
        reg_b = _reg(account, "PHONE-RECV", "Phone",
                     token=relay_auth.derive_account_token(secret, "PHONE-RECV"))
        cipher = "YmFzZTY0LXNlbnRpbmVsLWNpcGhlci0wMTIzNDU2Nzg5"  # 假 b64 密文，服务端不解码

        async def scenario(sess, port, srv, sec):
            url = f"http://127.0.0.1:{port}/ws"
            wa = await sess.ws_connect(url)
            await wa.send_json(reg_a)
            ack_a = await _recv_type(wa, "register_ack")
            wb = await sess.ws_connect(url)
            await wb.send_json(reg_b)
            ack_b = await _recv_type(wb, "register_ack")
            await wa.send_json({"type": "relay_data", "to": "PHONE-RECV",
                                "data": cipher, "seq": 0, "final": True, "mid": "m1"})
            fwd = await _recv_type(wb, "relay_data")
            await wa.close()
            await wb.close()
            return {"ack_a": ack_a, "ack_b": ack_b, "fwd": fwd}

        r = self._run(scenario)
        self.assertIsNotNone(r["ack_a"], "A 注册成功")
        self.assertIsNotNone(r["ack_b"], "B 注册成功")
        fwd = r["fwd"]
        self.assertIsNotNone(fwd, "B 应收到 relay_data 转发帧（未断连/未拒投）")
        self.assertEqual(fwd["from"], "PC-SENDER")
        self.assertEqual(fwd["to"], "PHONE-RECV")
        # 密文 data 逐字节不变（盲中继，服务端不解码不改写）
        self.assertEqual(fwd["data"], cipher)
        self.assertEqual(fwd["seq"], 0)
        self.assertTrue(fwd["final"])
        self.assertEqual(fwd["mid"], "m1")
        # 服务端覆盖写入的外层盖章（客户端无法自报伪造）
        self.assertEqual(fwd.get("from_identity"), id_a)
        self.assertTrue(relay_auth.relay_attestation_matches(
            secret, "PC-SENDER", id_a, account, fwd.get("from_identity_sig")))


if __name__ == "__main__":
    unittest.main()
