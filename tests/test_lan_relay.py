# -*- coding: utf-8 -*-
"""批204（在家直连中继）离线测试。

覆盖：
- lan_relay 自签证书：生成在位、SAN 含 127.0.0.1/localhost（指纹稳定=TOFU 只问一次的前提）；
- ws 契约闭环（真跑真端口，单事件循环）：register→ack(devices_online)→
  presence→signal 转发(补 from)→relay_data 转发→delivery_failed→
  坏 token AUTH_FAILED→断开 presence offline；
- dashboard._lan_relay_token_validator：长期 token / S1-1 短期凭证 / 拒绝三档；
- /api/lan_relay/start|stop：桩掉真实隧道线程（不碰生产隧道），断言重指向
  env 三键与恢复；payload 字段与 pairing 同构（url=本机地址）；
- xiaoju3.iss 静态锚：规则名固定、profile=private、卸载删除、人话说明页在位。
未覆盖（如实挂账）：真机手机端 TOFU 弹窗连接、防火墙规则实际生效（需管理员
+专用网络），由真机验证清单覆盖。
"""
import asyncio
import json
import os
import socket
import ssl
import sys
import tempfile
import time
import unittest

sys_path_fix = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if sys_path_fix not in sys.path:
    sys.path.insert(0, sys_path_fix)

import aiohttp

import lan_relay

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULE_NAME = "小橘3号局域网连接"


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class CertTests(unittest.TestCase):
    def test_cert_generated_with_san_and_reused(self):
        tmp = tempfile.mkdtemp(prefix="xj3_lanrelay_test_")
        cert = os.path.join(tmp, "relay.crt")
        key = os.path.join(tmp, "relay.key")
        try:
            self.assertTrue(lan_relay.ensure_self_signed_cert(cert, key))
            self.assertTrue(os.path.isfile(cert))
            self.assertTrue(os.path.isfile(key))
            # 复用：第二次调用不重建（指纹稳定=手机 TOFU 只问一次）
            mtime1 = os.path.getmtime(cert)
            time.sleep(0.02)
            self.assertTrue(lan_relay.ensure_self_signed_cert(cert, key))
            self.assertEqual(mtime1, os.path.getmtime(cert))
            from cryptography import x509
            from cryptography.x509.oid import NameOID
            with open(cert, "rb") as fh:
                c = x509.load_pem_x509_certificate(fh.read())
            san = c.extensions.get_extension_for_class(
                x509.SubjectAlternativeName).value
            ips = [str(v) for v in san.get_values_for_type(x509.IPAddress)]
            names = san.get_values_for_type(x509.DNSName)
            self.assertIn("127.0.0.1", ips)
            self.assertIn("localhost", names)
            self.assertIn("xiaoju3-lan-relay",
                          c.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value)
        finally:
            for f in (cert, key):
                try:
                    os.remove(f)
                except OSError:
                    pass
            try:
                os.rmdir(tmp)
            except OSError:
                pass


class TokenValidatorTests(unittest.TestCase):
    def test_long_term_ttl_and_reject(self):
        import hashlib as _hl
        import time as _t
        import tunnel_client as tc
        import xiaoju3_dashboard as dashboard
        secret = b"K" * 32
        v = dashboard._lan_relay_token_validator(secret)
        device = "PHONE-AB12"
        good = {"device_id": device,
                "token": tc.derive_register_token(secret, device)}
        ok, why = v(good)
        self.assertTrue(ok, why)
        bad = {"device_id": device, "token": "deadbeef"}
        ok, _ = v(bad)
        self.assertFalse(ok)
        # S1-1 短期凭证（未来 7 天）→ 过；已过期 → 不过
        exp = int(_t.time()) + 7 * 86400
        ttl = _hl.sha256(secret + device.encode("utf-8")
                         + str(exp).encode("ascii")).hexdigest()
        ok, _ = v({"device_id": device, "token": "nope",
                   "ttl_token": ttl, "ttl_exp": str(exp)})
        self.assertTrue(ok)
        ok, _ = v({"device_id": device, "token": "nope",
                   "ttl_token": ttl, "ttl_exp": str(int(_t.time()) - 10)})
        self.assertFalse(ok)


async def _contract_flow(t, port, ssl_ctx, secret):
    import tunnel_client as tc
    async with aiohttp.ClientSession() as session:
        async def connect():
            return await session.ws_connect(
                "wss://127.0.0.1:%d/ws" % port, ssl=ssl_ctx)

        async def expect(ws, pred, what, timeout=4.0):
            end = asyncio.get_event_loop().time() + timeout
            while True:
                left = end - asyncio.get_event_loop().time()
                if left <= 0:
                    raise AssertionError("等待帧超时: %s" % what)
                msg = await ws.receive(timeout=left)
                if msg.type != aiohttp.WSMsgType.TEXT:
                    if msg.type in (aiohttp.WSMsgType.CLOSED,
                                    aiohttp.WSMsgType.ERROR):
                        raise AssertionError("连接关闭: %s（等 %s）" % (msg, what))
                    continue
                frame = json.loads(msg.data)
                if pred(frame):
                    return frame

        # ① PC 注册 → ack（无在线设备）
        pc = await connect()
        await pc.send_json({"type": "register", "account_id": "xiaoju",
                            "device_id": "PC-S001", "device_type": "PC",
                            "token": tc.derive_register_token(secret, "PC-S001"),
                            "protocol_version": 1})
        ack = await expect(pc, lambda f: f.get("type") == "register_ack", "PC ack")
        t.assertEqual(ack.get("devices_online"), [])
        t.assertEqual(ack.get("protocol_version"), 1)
        # ② 手机注册 → ack 带在线 PC；PC 收 presence online
        phone = await connect()
        await phone.send_json({"type": "register", "account_id": "xiaoju",
                               "device_id": "PHONE-AB12", "device_type": "Phone",
                               "token": tc.derive_register_token(secret, "PHONE-AB12"),
                               "protocol_version": 1})
        ack2 = await expect(phone, lambda f: f.get("type") == "register_ack",
                            "phone ack")
        online_ids = [d["device_id"] for d in ack2.get("devices_online") or []]
        t.assertIn("PC-S001", online_ids)
        pres = await expect(pc, lambda f: f.get("type") == "presence"
                            and f.get("event") == "online", "presence online")
        t.assertEqual(pres.get("device_id"), "PHONE-AB12")
        # ③ signal 转发（补 from）
        await phone.send_json({"type": "signal", "to": "PC-S001",
                               "signal_type": "wave", "payload": {"pk": "AA=="}})
        sig = await expect(pc, lambda f: f.get("type") == "signal", "wave@PC")
        t.assertEqual(sig.get("signal_type"), "wave")
        t.assertEqual(sig.get("from"), "PHONE-AB12")
        # ④ relay_data 转发（补 from）
        await pc.send_json({"type": "relay_data", "to": "PHONE-AB12",
                            "data": "QUJD", "seq": 0, "final": True, "mid": "m1"})
        rd = await expect(phone, lambda f: f.get("type") == "relay_data",
                          "relay_data@phone")
        t.assertEqual(rd.get("from"), "PC-S001")
        t.assertEqual(rd.get("mid"), "m1")
        # ⑤ 目标不存在 → delivery_failed 回发送方
        await phone.send_json({"type": "signal", "to": "NOBODY",
                               "signal_type": "wave", "payload": {}})
        df = await expect(phone, lambda f: f.get("type") == "delivery_failed",
                          "delivery_failed")
        t.assertEqual(df.get("to"), "NOBODY")
        await phone.close()
        # ⑥ 手机断开 → PC 收 presence offline
        off = await expect(pc, lambda f: f.get("type") == "presence"
                           and f.get("event") == "offline", "presence offline")
        t.assertEqual(off.get("device_id"), "PHONE-AB12")
        await pc.close()


class WsContractTests(unittest.TestCase):
    """真跑真端口（aiohttp 服务端 + aiohttp 客户端，同进程双 loop 各司其职）。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="xj3_lanrelay_ws_")
        cls.cert = os.path.join(cls.tmp, "relay.crt")
        cls.key = os.path.join(cls.tmp, "relay.key")
        cls.port = _free_port()
        import hmac as _hmac
        import tunnel_client as tc
        secret = b"S" * 32
        cls.secret = secret

        def validator(frame):
            want = tc.derive_register_token(secret, str(frame.get("device_id")))
            return _hmac.compare_digest(str(frame.get("token")), want), ""

        ok, reason = lan_relay.start_lan_relay(cls.port, cls.cert, cls.key,
                                               validator)
        assert ok, reason
        cls.ssl_ctx = ssl.create_default_context(cafile=cls.cert)
        cls.ssl_ctx.check_hostname = False

    @classmethod
    def tearDownClass(cls):
        lan_relay.stop_lan_relay()
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_full_contract_loop(self):
        asyncio.run(_contract_flow(self, self.port, self.ssl_ctx, self.secret))

    def test_bad_token_rejected(self):
        async def _run():
            async with aiohttp.ClientSession() as session:
                ws = await session.ws_connect(
                    "wss://127.0.0.1:%d/ws" % self.port, ssl=self.ssl_ctx)
                await ws.send_json({"type": "register", "account_id": "xiaoju",
                                    "device_id": "PHONE-BAD",
                                    "device_type": "Phone",
                                    "token": "forged", "protocol_version": 1})
                frames = []
                closed = False
                end = asyncio.get_event_loop().time() + 4.0
                while asyncio.get_event_loop().time() < end:
                    left = end - asyncio.get_event_loop().time()
                    msg = await ws.receive(timeout=max(0.1, left))
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        frames.append(json.loads(msg.data))
                        if any(f.get("code") == "AUTH_FAILED" for f in frames):
                            # 收到拒绝后服务器随即关连接——收 CLOSE/CLOSED 证实
                            msg2 = await ws.receive(timeout=4.0)
                            closed = msg2.type in (aiohttp.WSMsgType.CLOSE,
                                                   aiohttp.WSMsgType.CLOSED,
                                                   aiohttp.WSMsgType.ERROR)
                            break
                    elif msg.type in (aiohttp.WSMsgType.CLOSED,
                                      aiohttp.WSMsgType.ERROR):
                        closed = True
                        break
                await ws.close()
                return frames, closed
        frames, closed = asyncio.run(_run())
        self.assertTrue(any(f.get("code") == "AUTH_FAILED" for f in frames),
                        "坏 token 必须收到 AUTH_FAILED: %s" % frames)
        self.assertTrue(closed, "AUTH_FAILED 后必须关连接")


class DashboardLanRelayEndpoints(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_lanrelay_ep_")
        self.cert = os.path.join(self.tmp, "relay.crt")
        self.key = os.path.join(self.tmp, "relay.key")
        # 测试隔离（conftest）会把 XIAOJU3_TUNNEL_SECRET 指到占位文件——
        # 本端点要真派生 token，须自带一份真 secret 文件并显式指过去
        self._sec_file = os.path.join(self.tmp, "secret.key")
        with open(self._sec_file, "wb") as fh:
            fh.write(b"a1b2c3d4" * 8)   # 64 位 hex 文本（read_master_secret_file 口径）
        self._orig_secret_env = os.environ.get("XIAOJU3_TUNNEL_SECRET")
        os.environ["XIAOJU3_TUNNEL_SECRET"] = self._sec_file
        import xiaoju3_dashboard as dashboard
        self.dashboard = dashboard
        self._paths_orig = dashboard._lan_relay_paths
        dashboard._lan_relay_paths = lambda: (self.cert, self.key)
        import tunnel_client as tc
        self._tc = tc
        self._orig = (tc.start_background, tc.stop_background)
        self.calls = {}

        def fake_start(env=None):
            self.calls["env"] = dict(env or {})
            return True

        def fake_stop(timeout=10.0):
            self.calls["stopped"] = True
            return True

        tc.start_background, tc.stop_background = fake_start, fake_stop
        self.client = dashboard.app.test_client()

    def tearDown(self):
        import lan_relay
        lan_relay.stop_lan_relay()
        self._tc.start_background, self._tc.stop_background = self._orig
        self.dashboard._lan_relay_paths = self._paths_orig
        if self._orig_secret_env is None:
            os.environ.pop("XIAOJU3_TUNNEL_SECRET", None)
        else:
            os.environ["XIAOJU3_TUNNEL_SECRET"] = self._orig_secret_env
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_start_status_stop(self):
        port = _free_port()
        r = self.client.post("/api/lan_relay/start", json={"port": port})
        self.assertEqual(r.status_code, 200,
                         "start 失败原文: %s" % r.get_data(as_text=True)[:300])
        j = r.get_json()
        self.assertEqual(j["code"], 200)
        d = j["data"]
        self.assertTrue(d["device_id"].startswith("PHONE-"))
        self.assertIn(d["lan_ip"], d["url"])
        self.assertIn(":%d" % d["port"], d["url"])
        self.assertEqual(d["tunnel_redirected"], True)
        # 重指向 env 三键（其余键保留快照）
        self.assertEqual(self.calls["env"]["XIAOJU3_TUNNEL_URL"],
                         "wss://127.0.0.1:%d" % d["port"])
        self.assertEqual(self.calls["env"]["XIAOJU3_TUNNEL_CAFILE"], self.cert)
        self.assertEqual(self.calls["env"]["XIAOJU3_TUNNEL_ENABLED"], "1")
        # token 与 pairing 同口径可验证（重派生必须用与端点同源的显式路径——
        # 本机凭据管理器有真凭证，裸调 resolve 会撞 vault 源）
        import tunnel_client as tc
        secret = tc.read_master_secret_file(tc.resolve_master_secret_path(
            {"XIAOJU3_TUNNEL_SECRET": self._sec_file}))
        self.assertEqual(tc.derive_register_token(secret, d["device_id"]),
                         d["token"],
                         "token 不一致: 重派生=%s 载荷=%s secret=%r"
                         % (tc.derive_register_token(secret, d["device_id"]),
                            d["token"], secret[:8]))
        # 状态端点
        rs = self.client.get("/api/lan_relay/status")
        self.assertEqual(rs.get_json()["data"]["running"], True)
        # 停止：停中继 + 恢复隧道
        r2 = self.client.post("/api/lan_relay/stop")
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.get_json()["data"]["tunnel_restored"], True)
        self.assertIn("stopped", self.calls)
        rs2 = self.client.get("/api/lan_relay/status")
        self.assertEqual(rs2.get_json()["data"]["running"], False)


class InstallerIssAnchors(unittest.TestCase):
    """xiaoju3.iss 静态锚：规则命令原文与人话说明页在位（安装器行为不可
    单测，锚定语句形态防漂移）。"""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "xiaoju3.iss"), encoding="utf-8") as fh:
            cls.src = fh.read()

    def test_rule_add_and_delete_fixed_name(self):
        self.assertIn('advfirewall firewall add rule name="%s"' % RULE_NAME,
                      self.src)
        self.assertIn('advfirewall firewall delete rule name="%s"' % RULE_NAME,
                      self.src)
        self.assertIn("localport=18443", self.src)

    def test_private_profile_only(self):
        self.assertIn("profile=private", self.src)
        self.assertNotIn("profile=any", self.src)

    def test_install_and_uninstall_hooks(self):
        self.assertIn("ShellExec('runas', 'netsh'", self.src)
        self.assertIn("CurStepChanged", self.src)
        self.assertIn("CurUninstallStepChanged", self.src)
        self.assertIn("ssPostInstall", self.src)

    def test_human_notice_page(self):
        self.assertIn("管理员权限说明", self.src)
        self.assertIn("卸载小橘3号时，会自动删除这条放行规则", self.src)

    def test_elevation_readonly_checker_exists(self):
        with open(os.path.join(ROOT, "_dev", "tools", "check_fw_rule.py"),
                  encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn(RULE_NAME, src)
        self.assertIn("18443", src)


if __name__ == "__main__":
    unittest.main()
