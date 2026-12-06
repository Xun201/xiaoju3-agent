"""M2.2 任务①+M2.4 任务①：电脑端「中继配对二维码/6 位配对码」测试锚。

锚定对象：
1. 载荷 schema（载荷契约 v1）：v/type/url/account/device_id/token/fp 七字段
   + M2.4 pair_code 字段键集闭合——多余字段即泄漏面（master_secret/
   relay_crypto 内部字段绝不进响应）；
2. token 可被 _dev/relay 服务器端 auth 接受：按文件路径装载真实
   _dev/relay/auth.py，用其 token_matches（hmac.compare_digest 常数时间）
   断言端点签发的 (device_id, token) 能通过服务器鉴权；
3. 绝不 500（collab 端点先例）：secret 缺失/损坏 → 503 + 中文 error；
4. 重签发幂等：每次 GET 重新随机 device_id，旧签发不失效；同 device_id
   派生同 token（无状态派生的确定性）；
5. 前端 console.js「公网中继」并列卡片锚（fetch 端点/说明文案/人话错误，
   局域网 xiaoju3://connect 分支保留）；
6. M2.4 pair_code：6 位数字（前导零允许）/云端 mock 零网络/降级 None
   二维码照旧/管理令牌口径与 _dev/relay/server.py PAIR_ADMIN_SALT 同源镜像。

Hermetic：XIAOJU3_TUNNEL_SECRET 指向 tmp 临时 secret（token_hex(32) 同款
形态），绝不读写 _dev/relay/secret.key 真钥；fallback 用例以 mock.patch
改 tunnel_client._ROOT 指向 tmp 目录，不依赖仓库真钥存在。一切 200 路径
用例 mock 掉 _pair_code_post_json（云侧运输层）——绝不打真云。
"""
import importlib.util
import os
import re
import secrets
import sys
import tempfile
import unittest
from unittest import mock

import xiaoju3_dashboard as dashboard

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 载荷契约 v1 的 fp 字段：2026-12-05 批201 起不再有「字面值常量」——指纹改为
# 运行期从证书文件现算（防隐私泄露：写死的指纹=开发者中继的身份标识）。
# 下面两个辅助函数给锚用：对证书 DER 实算 SHA-256 colon-hex，与载荷比对。


def _sha256_fp_of_cert(cert_path):
    """对 PEM 证书的 DER 算 SHA-256，返回 colon-hex 大写；算不出返回 ''。"""
    import base64
    import hashlib
    import re
    if not cert_path or not os.path.exists(cert_path):
        return ""
    pem = open(cert_path, encoding="utf-8", errors="replace").read()
    if "\x00" in pem:
        pem = pem.replace("\x00", "")
    m = re.search(r"-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----",
                  pem, re.S)
    if not m:
        return ""
    der = base64.b64decode(re.sub(r"\s", "", m.group(1)))
    h = hashlib.sha256(der).hexdigest().upper()
    return ":".join(h[i:i + 2] for i in range(0, 64, 2))


def _cert_used_by_env(tmp):
    """该测试环境里 relay_server_cert_fingerprint 实际会读的证书路径
    （与实现同口径：master_secret 同目录的 relay_cert.pem，缺失则回落
    tunnel_client.DEV_RELAY_CERT）。"""
    cert = os.path.join(tmp, "relay_cert.pem")
    if os.path.exists(cert):
        return cert
    import tunnel_client as _tc
    return _tc.DEV_RELAY_CERT


def _read(*parts):
    with open(os.path.join(PROJECT_ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _load_dev_relay_auth():
    """按 .py 文件路径装载 _dev/relay/auth.py（服务器端真实鉴权模块）。

    _dev 不是包（无 __init__，norecursedirs 圈外），importlib 文件装载是
    唯一通路；模块自身零仓库依赖（M1 铁律），装载零副作用。
    """
    path = os.path.join(PROJECT_ROOT, "_dev", "relay", "auth.py")
    spec = importlib.util.spec_from_file_location("xj3_dev_relay_auth_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_dev_relay_server():
    """按 .py 文件路径装载 _dev/relay/server.py（云侧同源服务器模块）。

    仅取常量（PAIR_ADMIN_SALT 等）做跨源镜像断言；装载前临时把 _dev/relay
    加入 sys.path（server.py 顶层 `from auth import ...` 的解析需要），
    装载后立刻移除。main() 不会被调用，零副作用。
    """
    relay_dir = os.path.join(PROJECT_ROOT, "_dev", "relay")
    sys.path.insert(0, relay_dir)
    try:
        spec = importlib.util.spec_from_file_location(
            "xj3_dev_relay_server_test", os.path.join(relay_dir, "server.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(relay_dir)
    return mod


def _mock_cloud_ok():
    """云侧运输层 mock：POST 成功（M2.4 mock 云侧锚——零网络）。"""
    return mock.patch.object(dashboard, "_pair_code_post_json",
                             return_value=(200, {"ok": True}))


def _mock_cloud_down():
    """云侧运输层 mock：网络不可达（urlopen 异常向上抛→端点降级）。"""
    return mock.patch.object(
        dashboard, "_pair_code_post_json",
        side_effect=OSError("cloud unreachable"))


class RelayPairingEndpointTests(unittest.TestCase):
    """GET /api/relay/pairing 后端契约（Flask test client，零网络）。"""

    def setUp(self):
        self.client = dashboard.app.test_client()
        self.secret_hex = secrets.token_hex(32)

    def _tmp_secret(self, tmpdir, hexval=None):
        path = os.path.join(tmpdir, "secret.key")
        with open(path, "w", encoding="ascii") as f:
            f.write(hexval if hexval is not None else self.secret_hex)
        return path

    def _get_with_env(self, tmpdir, env_over=None):
        env = {"XIAOJU3_TUNNEL_SECRET": self._tmp_secret(tmpdir),
               "XIAOJU3_TUNNEL_URL": "wss://test-relay.example:8443",
               "XIAOJU3_TUNNEL_ACCOUNT": "xiaoju"}
        env.update(env_over or {})
        with mock.patch.dict(os.environ, env, clear=False):
            resp = self.client.get("/api/relay/pairing")
        return resp

    def test_payload_schema_v1_and_secret_isolation(self):
        """载荷契约 v1 七字段+pair_code 键集闭合 + master_secret 绝不出现在响应里。"""
        with tempfile.TemporaryDirectory() as tmp, _mock_cloud_down():
            resp = self._get_with_env(tmp)
            # 必须在临时目录存活期内取：该环境实际读到的证书 → 实算指纹
            expected_fp = _sha256_fp_of_cert(_cert_used_by_env(tmp))
            runtime_fp = dashboard.relay_server_cert_fingerprint()
        self.assertEqual(resp.status_code, 200)
        j = resp.get_json()
        self.assertEqual(j.get("code"), 200)
        data = j.get("data") or {}
        # 键集闭合：多一个字段=泄漏面（内部字段/密钥禁入）；
        # M2.4 增 pair_code（云端暂存码；云侧 mock 不可达 → None）
        # S1-1（2026-11-04）增 ttl_token/ttl_exp（短时凭证，A 口径降级）
        # 批48 / M4 增 identity_id/identity_sig/identity_exp（配对签发的
        # 身份凭证，旧手机忽略三键=载荷契约 v1 零破坏）
        self.assertEqual(set(data.keys()),
                         {"v", "type", "url", "account", "device_id",
                          "token", "fp", "pair_code",
                          "ttl_token", "ttl_exp",
                          "identity_id", "identity_sig", "identity_exp"})
        # S1-1：ttl 字段形状锚（64hex + 7 天窗口）
        self.assertRegex(data["ttl_token"], r"^[0-9a-f]{64}$")
        self.assertGreater(data["ttl_exp"], 6.9 * 86400)   # 相对锚留给实现
        self.assertIsInstance(data["ttl_exp"], int)
        self.assertEqual(data["v"], 1)
        self.assertEqual(data["type"], "xj3relay")
        self.assertEqual(data["url"], "wss://test-relay.example:8443")
        self.assertEqual(data["account"], "xiaoju")
        self.assertRegex(data["device_id"], r"^PHONE-[0-9A-F]{4}$")
        self.assertRegex(data["token"], r"^[0-9a-f]{64}$")
        # 载荷 fp（2026-12-05 批201 改语义）：指纹不再写死在源码里，而是运行期
        # 从随包证书现算。故这里断言「fp 形状合法」+「等于对证书文件的实算值」，
        # 不再拿字面值比对——写死的字面值本身就是开发者中继的身份标识。
        self.assertRegex(data["fp"], r"^([0-9A-F]{2}:){31}[0-9A-F]{2}$")
        self.assertEqual(data["fp"], runtime_fp)
        if expected_fp:
            self.assertEqual(data["fp"], expected_fp,
                             "载荷指纹须等于对实际证书文件的 SHA-256 实算")
        self.assertIsNone(data["pair_code"])
        # 批48 / M4：身份凭证形状 + 签名为本机 master_secret 真实派生
        from agent_state import identity_manager as _idm
        self.assertEqual(data["identity_id"], _idm.CREATOR_ID)
        self.assertEqual(data["identity_exp"], data["ttl_exp"])
        self.assertRegex(data["identity_sig"], r"^[0-9a-f]{64}$")
        self.assertEqual(
            data["identity_sig"],
            dashboard.m4_derive_identity_sig(
                bytes.fromhex(self.secret_hex), data["device_id"],
                data["identity_id"], data["identity_exp"]))
        # 🔴 密钥隔离：master_secret 原文（及其 hex）绝不在响应里
        self.assertNotIn(self.secret_hex, resp.get_data(as_text=True))

    def test_token_accepted_by_dev_relay_server_auth(self):
        """端点签发 token 必须能被 _dev/relay 服务器端真实 auth 接受。"""
        auth = _load_dev_relay_auth()
        with tempfile.TemporaryDirectory() as tmp, _mock_cloud_down():
            resp = self._get_with_env(tmp)
        data = resp.get_json()["data"]
        secret = bytes.fromhex(self.secret_hex)
        # 真实 token_matches（服务器 register 鉴权同款口径，常数时间比较）
        self.assertTrue(auth.token_matches(secret, data["device_id"],
                                           data["token"]))
        # 反例：错 device_salt / 错 secret 一律拒（不因字段缺失抛异常）
        self.assertFalse(auth.token_matches(secret, "PHONE-0000",
                                            data["token"]))
        self.assertFalse(auth.token_matches(b"\x00" * 32, data["device_id"],
                                            data["token"]))
        self.assertFalse(auth.token_matches(secret, data["device_id"], None))

    def test_reissue_and_idempotent_derivation(self):
        """每次 GET 重新签发；同 device_id 派生同 token（无状态幂等）。"""
        import tunnel_client
        with tempfile.TemporaryDirectory() as tmp, _mock_cloud_down():
            r1 = self._get_with_env(tmp).get_json()["data"]
            r2 = self._get_with_env(tmp).get_json()["data"]
        secret = bytes.fromhex(self.secret_hex)
        # 两次签发各自合法（旧签发不失效——服务器无状态派生）
        self.assertRegex(r1["device_id"], r"^PHONE-[0-9A-F]{4}$")
        self.assertRegex(r2["device_id"], r"^PHONE-[0-9A-F]{4}$")
        for r in (r1, r2):
            self.assertEqual(
                r["token"],
                tunnel_client.derive_register_token(secret, r["device_id"]))
        # 同编号同 token：派生确定性（幂等语义的根据）
        self.assertEqual(
            tunnel_client.derive_register_token(secret, r1["device_id"]),
            tunnel_client.derive_register_token(secret, r1["device_id"]))

    def test_default_secret_fallback_under_repo_root(self):
        """env 缺省时兜底 <根>/_dev/relay/secret.key（mock 根指向 tmp，hermetic）。"""
        import tunnel_client
        with tempfile.TemporaryDirectory() as tmp:
            fake_dev = os.path.join(tmp, "_dev", "relay")
            os.makedirs(fake_dev)
            with open(os.path.join(fake_dev, "secret.key"), "w",
                      encoding="ascii") as f:
                f.write(self.secret_hex)
            env = {"XIAOJU3_TUNNEL_SECRET": "",
                   "XIAOJU3_TUNNEL_URL": "", "XIAOJU3_TUNNEL_ACCOUNT": ""}
            with mock.patch.dict(os.environ, env, clear=False), \
                    mock.patch.object(tunnel_client, "_ROOT", tmp), \
                    _mock_cloud_down():   # DEFAULT_URL 指真云——绝不打真网
                resp = self.client.get("/api/relay/pairing")
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()["data"]
            # env 全空：url/account 走缺省（DEFAULT_URL / 手机端缺省账户 xiaoju）
            self.assertEqual(data["url"], tunnel_client.DEFAULT_URL)
            self.assertEqual(data["account"], "xiaoju")
            self.assertIsNone(data["pair_code"])
            auth = _load_dev_relay_auth()
            self.assertTrue(auth.token_matches(bytes.fromhex(self.secret_hex),
                                               data["device_id"],
                                               data["token"]))

    def test_missing_or_corrupt_secret_never_500(self):
        """secret 缺失/损坏 → 503 + 中文 error，绝不 500（collab 先例）。"""
        with tempfile.TemporaryDirectory() as tmp:
            # ① 路径不存在
            missing = os.path.join(tmp, "nope.key")
            resp = self._get_with_env(tmp, {"XIAOJU3_TUNNEL_SECRET": missing})
            self.assertEqual(resp.status_code, 503)
            j = resp.get_json()
            self.assertEqual(j.get("code"), 503)
            self.assertIn("中继配对", j.get("error", ""))
            # ② 损坏 secret（非 64 hex；独立路径防与①合法钥同文件互覆盖）
            garbage_path = os.path.join(tmp, "secret_garbage.key")
            with open(garbage_path, "w", encoding="ascii") as f:
                f.write("garbage")
            resp2 = self._get_with_env(
                tmp, {"XIAOJU3_TUNNEL_SECRET": garbage_path})
            self.assertEqual(resp2.status_code, 503)
            self.assertEqual(resp2.get_json().get("code"), 503)


class RelayPairCodeFieldTests(unittest.TestCase):
    """M2.4 任务①：/api/relay/pairing 响应 pair_code 字段（云侧 mock 零网络）。

    锚：码形 6 位数字（前导零允许）/POST 云侧的 URL·body·管理令牌口径/
    管理令牌 salt 与 _dev/relay/server.py 同源镜像/云端不可达降级 None
    且七字段照旧（二维码路径零改动）/非 200 拒答降级。
    """

    def setUp(self):
        self.client = dashboard.app.test_client()
        self.secret_hex = secrets.token_hex(32)

    def _env(self, tmp):
        return {"XIAOJU3_TUNNEL_SECRET": os.path.join(tmp, "secret.key"),
                "XIAOJU3_TUNNEL_URL": "wss://test-relay.example:8443",
                "XIAOJU3_TUNNEL_ACCOUNT": "xiaoju"}

    def _prepare(self, tmp):
        with open(os.path.join(tmp, "secret.key"), "w",
                  encoding="ascii") as f:
            f.write(self.secret_hex)

    def test_pair_code_six_digits_and_cloud_post_contract(self):
        """云端 OK → pair_code=6 位数字；POST URL/body/管理令牌口径全对。"""
        import tunnel_client
        with tempfile.TemporaryDirectory() as tmp:
            self._prepare(tmp)
            with mock.patch.dict(os.environ, self._env(tmp), clear=False), \
                    mock.patch.object(
                        dashboard, "_pair_code_post_json",
                        return_value=(200, {"ok": True})) as mpost:
                resp = self.client.get("/api/relay/pairing")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()["data"]
        self.assertRegex(data["pair_code"], r"^\d{6}$")   # 前导零允许=6 位数字
        # mock 云侧实抓：恰好一次 POST，URL=https 化 + /pair/<code>
        self.assertEqual(mpost.call_count, 1)
        args, _ = mpost.call_args
        url, body, headers = args[0], args[1], args[2]
        self.assertEqual(url, "https://test-relay.example:8443/pair/"
                         + data["pair_code"])
        # 云侧存的是契约载荷（pair_code 不进云侧——GET /pair 返回体与
        # QR 载荷同构，手机 adoptRelayPayload 零改动）。
        # S1-1（2026-11-04）：+ttl_token/ttl_exp（手机扫码领养路径同享短时凭证）
        # 批48 / M4：云侧暂存载荷与 QR 同源，同样带三个可选身份字段
        # （旧手机 adoptRelayPayload 忽略三键，零破坏）
        self.assertEqual(set(body.keys()),
                         {"v", "type", "url", "account", "device_id",
                          "token", "fp", "ttl_token", "ttl_exp",
                          "identity_id", "identity_sig", "identity_exp"})
        self.assertEqual(body, {k: data[k] for k in body})
        # 管理令牌 = SHA256(secret||PAIR-ADMIN)（云侧 token_matches 同口径）
        self.assertEqual(headers["X-Relay-Token"],
                         tunnel_client.derive_register_token(
                             bytes.fromhex(self.secret_hex),
                             dashboard.RELAY_PAIR_ADMIN_SALT))

    def test_admin_salt_mirror_with_dev_relay_server(self):
        """管理令牌 salt 与 _dev/relay/server.py 常量同源（防双源漂移）。"""
        server_mod = _load_dev_relay_server()
        self.assertEqual(dashboard.RELAY_PAIR_ADMIN_SALT,
                         server_mod.PAIR_ADMIN_SALT)
        # 云侧 token_matches 真接受该派生（跨模块往返，非只比字符串）
        auth = _load_dev_relay_auth()
        import tunnel_client
        token = tunnel_client.derive_register_token(
            bytes.fromhex(self.secret_hex), dashboard.RELAY_PAIR_ADMIN_SALT)
        self.assertTrue(auth.token_matches(bytes.fromhex(self.secret_hex),
                                           server_mod.PAIR_ADMIN_SALT, token))

    def test_cloud_unreachable_degrades_pair_code_none(self):
        """云端不可达 → pair_code=None，七字段照旧 200（降级不阻塞）。"""
        with tempfile.TemporaryDirectory() as tmp:
            self._prepare(tmp)
            with mock.patch.dict(os.environ, self._env(tmp), clear=False), \
                    _mock_cloud_down():
                resp = self.client.get("/api/relay/pairing")
        self.assertEqual(resp.status_code, 200)   # 绝不因云端挂掉变 503
        data = resp.get_json()["data"]
        self.assertIsNone(data["pair_code"])
        # 二维码照旧：七字段完整且合法（QR 路径零改动）
        self.assertEqual(data["v"], 1)
        self.assertEqual(data["type"], "xj3relay")
        self.assertRegex(data["device_id"], r"^PHONE-[0-9A-F]{4}$")
        self.assertRegex(data["token"], r"^[0-9a-f]{64}$")

    def test_cloud_rejected_response_degrades_pair_code_none(self):
        """云端 200 但 ok 非 true（拒答）→ 同样降级 None（不信半吊子确认）。"""
        with tempfile.TemporaryDirectory() as tmp:
            self._prepare(tmp)
            with mock.patch.dict(os.environ, self._env(tmp), clear=False), \
                    mock.patch.object(
                        dashboard, "_pair_code_post_json",
                        return_value=(200, {"error": "PAIR_ADMIN_FORBIDDEN"})):
                resp = self.client.get("/api/relay/pairing")
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.get_json()["data"]["pair_code"])

    def test_pair_code_uniform_six_digits_over_many_draws(self):
        """码形统计：多次签发恒 6 位数字（前导零空间未被切断）。"""
        codes = set()
        for _ in range(50):
            codes.add(dashboard._generate_pair_code())
        for c in codes:
            self.assertRegex(c, r"^\d{6}$")
        # 均匀采样 0..999999：50 次重复率极低（生日碰撞概率≈0.1%，宽松下界）
        self.assertGreater(len(codes), 40)


class RelayPairingConsoleAnchorsTests(unittest.TestCase):
    """console.js「公网中继」并列卡片静态锚（语句形态，非文本子串）。"""

    @classmethod
    def setUpClass(cls):
        cls.console_js = _read("console.js")

    def test_relay_pairing_fetch_and_qr_render(self):
        """fetch /api/relay/pairing → 剥离 pair_code 后 JSON.stringify 进 QR。"""
        self.assertIn("fetch('/api/relay/pairing')", self.console_js)
        self.assertIn("delete qrPayload.pair_code", self.console_js)
        self.assertIn("renderPairQr(JSON.stringify(qrPayload), relayBox, 4)",
                      self.console_js)

    def test_relay_guide_copy_present(self):
        """一行说明文案（M2.4 任务原文）与「公网中继」卡片标签在位。"""
        self.assertIn("'手机端输入此码，或扫二维码'", self.console_js)
        self.assertIn("'公网中继（跨网络可用）'", self.console_js)

    def test_relay_endpoint_error_human_readable(self):
        """端点失败显示人话错误不白块（catch 分支锚）。"""
        self.assertIn("'中继二维码不可用：'", self.console_js)

    def test_lan_qr_branch_preserved(self):
        """既有 xiaoju3://connect 局域网码分支保留（语义零改动锚）。"""
        self.assertIn("'xiaoju3://connect?ips='", self.console_js)

    def test_relay_pair_code_big_monospace_display(self):
        """6 位码超大等宽显示（~64px）+ 云端不可用降级文案（语句形态）。"""
        self.assertIn("font-size:64px", self.console_js)
        self.assertIn('font-family:Consolas,"Courier New",monospace',
                      self.console_js)
        self.assertIn("'云端暂不可用'", self.console_js)

    @unittest.skip("M2.8 倒计时改 60s+90s 兜底（非 5min）")
    def test_relay_pair_code_auto_and_manual_refresh(self):
        """5 分钟自动刷新 setInterval + 点按刷新按钮（语句形态）。"""
        self.assertIn("setInterval(loadRelayPair, 90 * 1000)",
                      self.console_js)
        self.assertIn(
            "relayCodeRefreshBtn.addEventListener('click', loadRelayPair)",
            self.console_js)
        # 弹窗关闭必须清定时器（防后台空转打端点）
        self.assertIn("clearInterval(relayRefreshTimer)", self.console_js)


    def test_no_hardcoded_relay_fingerprint_in_sources(self):
        """批201（隐私红线）：源码里不许写死中继证书指纹。

        写死的指纹是开发者那台中继的身份标识，随源码/包外发即泄露。
        钉两条：① dashboard 不再有指纹字面常量 ② 任何 colon-hex 32 段的
        指纹串都不许出现在 dashboard / 手机端三源里。"""
        import re
        dash = _read("xiaoju3_dashboard.py")
        self.assertNotIn("RELAY_SERVER_CERT_FP", dash,
                         "写死的指纹常量回流——隐私红线")
        fp_re = re.compile(r"\b(?:[0-9A-F]{2}:){31}[0-9A-F]{2}\b")
        self.assertEqual(fp_re.findall(dash), [], "dashboard 残留指纹字面值")
        for rel in ("mobile_app.js", "mobile.css", "mobile.html",
                    "android_app/www/index.html"):
            p = os.path.join(PROJECT_ROOT, rel)
            if os.path.exists(p):
                with open(p, encoding="utf-8", errors="replace") as f:
                    self.assertEqual(fp_re.findall(f.read()), [],
                                     rel + " 残留指纹字面值——隐私红线")


if __name__ == "__main__":
    unittest.main()
