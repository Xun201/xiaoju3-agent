# -*- coding: utf-8 -*-
"""批48 / M4 身份透传（2026-11-07）：PC 侧桥接与 contextvars 落地契约。

覆盖三层：
  ① PC 配对签发 / 云端盖章 / 本机桥接头三处签名口径同源（含 _dev/relay/auth.py
     部署时只上传 server.py，故口径以 PC 侧内联函数为准）；
  ② guard：回环=造物主、relay 必须验本机签名（旧手机空身份=访客、伪造签名
     =访客）、LAN 直连手机四头验签；contextvars 并发不串号；
  ③ /api/mesh/dispatch 造物主门禁 + /api/identity/status 身份视图。
"""
import hashlib
import hmac
import os
import tempfile
import threading
import unittest
from unittest import mock

import tunnel_client as tc
import xiaoju3_dashboard as dash
from agent_state import identity_manager as idm

SECRET_HEX = "11" * 32          # 32 bytes master_secret
FAR_FUTURE = 4102444800         # 2100-01-01，测试用长效 exp


def _secret_file(tmpdir):
    p = os.path.join(tmpdir, "secret.key")
    with open(p, "w", encoding="ascii") as f:
        f.write(SECRET_HEX)
    return p


class M4BridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {"XIAOJU3_TUNNEL_SECRET": _secret_file(self.tmp.name),
               "XIAOJU3_TUNNEL_ACCOUNT": "acc-m4",
               "XIAOJU3_TEST_NO_LAN_AUTH": "1"}
        self._env = mock.patch.dict(os.environ, env, clear=False)
        self._env.start()
        self._lan = mock.patch.object(dash, "_LAN_AUTH", None)
        self._lan.start()
        dash.m4_reset_secret_cache()
        tc._PEER_IDENTITY.clear()
        self.client = dash.app.test_client()

    def tearDown(self):
        self._lan.stop()
        self._env.stop()
        dash.m4_reset_secret_cache()
        tc._PEER_IDENTITY.clear()
        idm.clear_current_identity()
        self.tmp.cleanup()

    # ---- ① 签名口径三处同源 ----
    def test_sig_formula_consistent_across_modules(self):
        s = bytes.fromhex(SECRET_HEX)
        self.assertEqual(
            dash.m4_derive_relay_attestation(s, "PHONE-A", idm.CREATOR_ID, "acc-m4"),
            tc.derive_relay_attestation(s, "PHONE-A", idm.CREATOR_ID, "acc-m4"))
        self.assertEqual(
            dash.m4_derive_bridge_sig(s, idm.CREATOR_ID, "/api/identity/status"),
            tc.derive_bridge_identity_sig(s, idm.CREATOR_ID, "/api/identity/status"))
        expect = hmac.new(s, b"PHONE-A|ID-000001|1700000000",
                          hashlib.sha256).hexdigest()
        self.assertEqual(
            dash.m4_derive_identity_sig(s, "PHONE-A", "ID-000001", 1700000000),
            expect)
        # 桥接签名绑定路径：换个 path 签名必须不同，防跨路径重放
        p1 = dash.m4_derive_bridge_sig(s, idm.CREATOR_ID, "/api/health")
        p2 = dash.m4_derive_bridge_sig(s, idm.CREATOR_ID, "/api/mesh/dispatch")
        self.assertNotEqual(p1, p2)
        self.assertTrue(dash.m4_verify_bridge_sig(
            s, idm.CREATOR_ID, "/api/health", p1))
        self.assertFalse(dash.m4_verify_bridge_sig(
            s, idm.CREATOR_ID, "/api/health", "0" * 64))
        self.assertFalse(dash.m4_verify_bridge_sig(
            None, idm.CREATOR_ID, "/api/health", p1))

    def test_build_identity_headers(self):
        s = bytes.fromhex(SECRET_HEX)
        self.assertEqual(tc.build_identity_headers(None, idm.CREATOR_ID, "/x"), {})
        h = tc.build_identity_headers(s, "", "/api/health")
        self.assertEqual(h[tc.IDENTITY_ID_HEADER], "")
        self.assertTrue(dash.m4_verify_bridge_sig(
            s, "", "/api/health", h[tc.IDENTITY_SIG_HEADER]))

    # ---- ② guard：身份落 contextvars ----
    def _relay_headers(self, ident, path, sig=None):
        s = bytes.fromhex(SECRET_HEX)
        return {dash.RELAY_VIA_HEADER: "relay",
                dash.IDENTITY_ID_HEADER: ident,
                dash.IDENTITY_SIG_HEADER: (sig if sig is not None else
                                           dash.m4_derive_bridge_sig(s, ident, path))}

    def test_loopback_creator_and_relay_levels(self):
        path = "/api/identity/status"
        r = self.client.get(path)
        d = r.get_json()["data"]
        self.assertEqual(d["level"], "creator")
        self.assertEqual(d["via"], "loopback")
        self.assertEqual(d["identity_contract"], 2)

        r = self.client.get(path, headers=self._relay_headers(idm.CREATOR_ID, path))
        d = r.get_json()["data"]
        self.assertEqual(d["level"], "creator")
        self.assertEqual(d["via"], "relay")

        # 旧手机（无身份凭证）经隧道=访客，绝不因回环误判造物主
        r = self.client.get(path, headers=self._relay_headers("", path))
        self.assertEqual(r.get_json()["data"]["level"], "guest")

        # 伪造签名一律访客
        r = self.client.get(path, headers=self._relay_headers(
            idm.CREATOR_ID, path, "0" * 64))
        self.assertEqual(r.get_json()["data"]["level"], "guest")

        # 缺签名头也一律访客（只收紧不放宽）
        r = self.client.get(path, headers={dash.RELAY_VIA_HEADER: "relay"})
        self.assertEqual(r.get_json()["data"]["level"], "guest")

    def test_lan_phone_signed_identity(self):
        s = bytes.fromhex(SECRET_HEX)
        dev = "PHONE-A1B2"
        sig = dash.m4_derive_identity_sig(s, dev, idm.CREATOR_ID, FAR_FUTURE)
        headers = {"X-XJ3-Identity-Id": idm.CREATOR_ID,
                   "X-XJ3-Identity-Sig": sig,
                   "X-XJ3-Identity-Exp": str(FAR_FUTURE),
                   "X-XJ3-Identity-Device": dev}
        base = {"REMOTE_ADDR": "198.18.1.0"}
        r = self.client.get("/api/identity/status", headers=headers,
                            environ_base=base)
        self.assertEqual(r.get_json()["data"]["level"], "creator")
        bad = dict(headers)
        bad["X-XJ3-Identity-Sig"] = "0" * 64
        r2 = self.client.get("/api/identity/status", headers=bad,
                             environ_base=base)
        self.assertEqual(r2.get_json()["data"]["level"], "guest")
        # 过期凭证不认
        old = dict(headers)
        old["X-XJ3-Identity-Exp"] = "1"
        r3 = self.client.get("/api/identity/status", headers=old,
                             environ_base=base)
        self.assertEqual(r3.get_json()["data"]["level"], "guest")

    def test_concurrent_pc_and_phone_no_bleed(self):
        """PC(creator) 与手机(guest) 并发同端点，身份绝不串号。"""
        path = "/api/identity/status"
        barrier = threading.Barrier(2, timeout=20)
        out = {}

        def fire(tag, headers):
            c = dash.app.test_client()
            barrier.wait()
            r = c.get(path, headers=headers)
            out[tag] = r.get_json()["data"]["level"]

        t1 = threading.Thread(target=fire, args=("pc", {}))
        t2 = threading.Thread(target=fire, args=(
            "phone", self._relay_headers("", path)))
        t1.start(); t2.start(); t1.join(30); t2.join(30)
        self.assertEqual(out, {"pc": "creator", "phone": "guest"})

    # ---- ③ 云端盖章验签 + 派发门禁 ----
    def test_trusted_peer_identity_attestation(self):
        s = bytes.fromhex(SECRET_HEX)
        cfg = mock.Mock(secret=s, account="acc-m4")
        sig = tc.derive_relay_attestation(s, "PHONE-X", idm.CREATOR_ID, "acc-m4")
        frame = {"type": "relay_data", "from": "PHONE-X",
                 "from_identity": idm.CREATOR_ID, "from_identity_sig": sig}
        self.assertEqual(tc.trusted_peer_identity(frame, cfg, "PHONE-X"),
                         idm.CREATOR_ID)
        frame["from_identity_sig"] = "0" * 64
        self.assertEqual(tc.trusted_peer_identity(frame, cfg, "PHONE-X"), "")
        # 旧服务端无盖章字段 → 回退缓存（上一轮验签已记住）
        self.assertEqual(tc.trusted_peer_identity(
            {"type": "relay_data", "from": "PHONE-X"}, cfg, "PHONE-X"),
            idm.CREATOR_ID)

    def test_dispatch_requires_lv4_creator(self):
        body = {"cap": "shell", "payload": {"text": "ping"}}
        with mock.patch("agent_state.mesh_scheduler.submit",
                        return_value=(True, {"task_id": "T1"}, True)) as sub:
            r = self.client.post("/api/mesh/dispatch", json=body)
            self.assertEqual(r.status_code, 200)
            self.assertTrue(sub.called)
        path = "/api/mesh/dispatch"
        with mock.patch("agent_state.mesh_scheduler.submit",
                        return_value=(True, {"task_id": "T2"}, True)) as sub2:
            r2 = self.client.post(path, json=body,
                                  headers=self._relay_headers("", path))
            self.assertEqual(r2.status_code, 403)
            self.assertIn("LV4", r2.get_json()["error"])
            self.assertFalse(sub2.called)

    def test_cors_allows_identity_headers(self):
        r = self.client.get("/api/identity/status",
                            headers={"Origin": "http://localhost"})
        allow = r.headers.get("Access-Control-Allow-Headers", "")
        for h in ("X-XJ3-Identity-Id", "X-XJ3-Identity-Sig",
                  "X-XJ3-Relay-Identity", "X-XJ3-Relay-Identity-Sig"):
            self.assertIn(h, allow)


if __name__ == "__main__":
    unittest.main()
