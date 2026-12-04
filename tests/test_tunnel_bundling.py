#!/usr/bin/env python3
"""#373 隧道三件套随安装包分发（机箱原则）测试锚——全部离线，零外网依赖。

背景（2026-11-10 批次）：
  - 生产 .env 曾硬编码开发仓库绝对路径（F:\\Orangepi_number3\\_dev\\relay\\...），
    新机器装包后三件套必然失效——外接显卡。
  - 三件套现状与去向（本批拍板语义，测试锁死防回退）：
      relay_cert.pem   纯公钥证书（BEGIN CERTIFICATE）→ iss [Files] 随包落
                       {app}\\xiaoju3_data\\relay\\；
      tunnel_identity.json  X25519 身份（含私钥）→ 不随包，首启缺失自动生成
                       （relay_crypto.load_or_create_identity，幂等）；
      secret.key       云中继 master_secret → 绝不随包（安装包进公开
                       GitHub Release，master_secret 进包=任何下载者可推导
                       所有设备 token 接管注册通道——已明确停止，等专用
                       安全渠道拍板）。
  - 路径解析统一三级：显式配置（唯一事实源，缺失=报错不启动，绝不静默
    换文件）> 随包 xiaoju3_data/relay/ > 开发仓库 _dev/relay/。

锚清单：
  B1 iss 随包段存在       —— [Files] 含 relay_cert.pem → {app}\\xiaoju3_data\\relay
  B2 iss 永不携带 secret  —— [Files] 段反向锚：secret.key Source 行禁回流
  B3 iss 编码完好         —— UTF-8 BOM + 纯 CRLF（test_installer_script 锚⑦同口径）
  B4 iss 头部政策声明     —— master_secret 不随包 / identity 首启生成注释在位
  P1 secret 三级解析      —— 显式优先（缺失也返回显式=不静默换文件）> 随包 > 仓库
  P2 cafile 三级解析      —— 显式非空 > 随包 > 仓库 > ""（系统信任库）
  S1 配置链接线           —— _build_config 用解析函数；裸拼 env.get/_dev 退役
  S2 显式 secret 缺失停机 —— _build_config 返 None 不抛（错误路径不崩）
  S3 显式 secret 损坏停机 —— 损坏文件报错，绝不回退随包好 secret（不瞎兜底）
  S4 随包 cert 命中       —— env 空串 + 随包 cert 在 → ssl_ctx 实建（真 PEM）
  S5 三级全缺系统信任库   —— cert 全缺 → ssl_ctx=None（系统信任库分支）
  S6 显式 cert 缺失停机   —— 显式指向不存在文件 → None（OSError 分支）
  D1 dashboard 接线       —— _m4_secret/pairing/pair_push 三处走解析函数，
                             仓库绝对路径裸拼退役（文件文本函数切片锚）
  I1 身份首启生成幂等     —— load_or_create_identity 首次生成+重载同指纹
                             （文件不被重建——#373「首启自动生成」核心锚）
"""
import inspect
import os
import re
import tempfile
import unittest
from unittest import mock

import tunnel_client
import relay_crypto

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ISS_PATH = os.path.join(PROJECT_ROOT, "xiaoju3.iss")
DASH_PATH = os.path.join(PROJECT_ROOT, "xiaoju3_dashboard.py")
DEV_CERT = os.path.join(PROJECT_ROOT, "_dev", "relay", "cloud", "relay_cert.pem")

SECRET_HEX = "11" * 32   # 32B master_secret（测试值，非真钥）


def _write_secret(tmpdir):
    p = os.path.join(tmpdir, "secret.key")
    with open(p, "w", encoding="ascii") as f:
        f.write(SECRET_HEX)
    return p


def _read_iss_bytes():
    with open(ISS_PATH, "rb") as f:
        return f.read()


def _section(text, name):
    """切任意 [Section] 段（test_installer_script 同款）。"""
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip() == name)
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("[")), len(lines))
    return "\n".join(lines[start:end])


def _py_func_body(text, signature):
    """py 源码函数切片：签名行起至首个顶格 def/class（不含）或文件尾。
    只锚语句形态、不扫全文件子串（静态锚编写规范：docstring 同形词防误触）。"""
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith(signature))
    end = next((i for i in range(start + 1, len(lines))
                if re.match(r"^(def |class |@app)", lines[i])), len(lines))
    return "\n".join(lines[start:end])


# ==================== B：iss 静态锚 ====================

class BundledIssAnchorTests(unittest.TestCase):
    """#373 安装器随包分发静态锚（只防回退；真机安装行为归 build_exe 演练）。"""

    @classmethod
    def setUpClass(cls):
        cls.raw = _read_iss_bytes()
        cls.full = cls.raw.decode("utf-8-sig")
        cls.files = _section(cls.full, "[Files]")

    def test_b1_bundles_relay_cert_to_data_relay(self):
        """B1（2026-12-04 反向重写·老板红线「不能把我家设备变成别人家的」）：
        发行包严禁捆绑开发者中继证书（CN=私有云地址会装进每个人机器）。
        [Files] 段必须零 relay_cert 行；中继证书改为使用者自建自放。"""
        source_lines = [l for l in self.files.splitlines()
                        if l.strip().startswith("Source:")]
        hits = [l for l in source_lines if "relay_cert" in l]
        self.assertEqual(hits, [],
                         "开发者云证书严禁随发行包分发（Source 行级断言）")
        self.assertNotIn('DestDir: "{app}\\xiaoju3_data\\relay"', self.files)

    def test_b2_never_bundles_master_secret(self):
        """B2（红线反向锚）：[Files] 段禁出现 secret.key Source 行——
        master_secret 进安装包=进公开 Release=注册通道接管，永禁回流。"""
        self.assertNotRegex(self.files, r'Source:\s*"[^"]*secret[^"]*"')

    def test_b3_encoding_bom_crlf_intact(self):
        """B3：字节级 UTF-8 带 BOM + 纯 CRLF（本批 edit 曾剥 BOM，实锤后
        加此锚防回归——与 test_installer_script 锚⑦同口径双保险）。"""
        self.assertTrue(self.raw.startswith(b"\xef\xbb\xbf"))
        self.assertGreater(self.raw.count(b"\n"), 0)
        self.assertEqual(self.raw.count(b"\n"), self.raw.count(b"\r\n"))

    def test_b4_header_declares_bundle_policy(self):
        """B4：头部铁律注释声明三件套去向（不随包 secret / 首启生成 identity）。"""
        head = self.full.split("[Setup]", 1)[0]
        self.assertIn("master_secret", head)
        self.assertIn("绝不随包", head)
        self.assertIn("relay_crypto.load_or_create_identity", head)


# ==================== P：三级路径解析 ====================

class ResolvePathOrderTests(unittest.TestCase):
    """P1/P2：resolve_master_secret_path / resolve_cafile_path 解析顺序
    （root 参数化 tmp，hermetic——不依赖真仓库布局）。"""

    def _mk(self, tmp, bundle_secret=False, dev_secret=False,
            bundle_cert=False, dev_cert=False):
        bundle = os.path.join(tmp, "xiaoju3_data", "relay")
        dev = os.path.join(tmp, "_dev", "relay")
        if bundle_secret or bundle_cert:
            os.makedirs(bundle, exist_ok=True)
        if dev_secret:
            os.makedirs(dev, exist_ok=True)
        if dev_cert:
            os.makedirs(os.path.join(dev, "cloud"), exist_ok=True)
        if bundle_secret:
            _write_secret(bundle)
        if dev_secret:
            _write_secret(dev)
        if bundle_cert:
            with open(os.path.join(bundle, "relay_cert.pem"), "w",
                      encoding="ascii") as f:
                f.write("CERT")
        if dev_cert:
            with open(os.path.join(dev, "cloud", "relay_cert.pem"), "w",
                      encoding="ascii") as f:
                f.write("CERT")

    def test_p1_explicit_secret_wins_even_if_missing(self):
        """P1a：显式配置=唯一事实源——指向不存在文件也原样返回（缺失由
        读侧 ValueError 报错），绝不静默换随包/仓库文件。"""
        with tempfile.TemporaryDirectory() as tmp:
            self._mk(tmp, bundle_secret=True, dev_secret=True)
            explicit = os.path.join(tmp, "nope", "gone.key")
            got = tunnel_client.resolve_master_secret_path(
                {"XIAOJU3_TUNNEL_SECRET": explicit}, root=tmp)
            self.assertEqual(got, explicit)

    def test_p1_empty_secret_falls_bundle_then_dev(self):
        """P1b：env 空串 → 随包 > 开发仓库；全缺返回仓库候选路径（读侧报错）。"""
        with tempfile.TemporaryDirectory() as tmp:
            self._mk(tmp, bundle_secret=True, dev_secret=True)
            got = tunnel_client.resolve_master_secret_path(
                {"XIAOJU3_TUNNEL_SECRET": ""}, root=tmp)
            self.assertEqual(got, os.path.join(
                tmp, "xiaoju3_data", "relay", "secret.key"))
            # 随包缺 → 仓库
            os.remove(os.path.join(tmp, "xiaoju3_data", "relay", "secret.key"))
            got2 = tunnel_client.resolve_master_secret_path(
                {"XIAOJU3_TUNNEL_SECRET": ""}, root=tmp)
            self.assertEqual(got2, os.path.join(tmp, "_dev", "relay", "secret.key"))
            # 全缺 → 返回最后候选（读侧 ValueError 兜错误上报）
            os.remove(os.path.join(tmp, "_dev", "relay", "secret.key"))
            got3 = tunnel_client.resolve_master_secret_path(
                {"XIAOJU3_TUNNEL_SECRET": ""}, root=tmp)
            self.assertEqual(got3, os.path.join(tmp, "_dev", "relay", "secret.key"))
            self.assertFalse(os.path.exists(got3))

    def test_p1_none_and_absent_same_as_empty(self):
        """P1c：键缺失/None 与空串同语义（走兜底链）。"""
        with tempfile.TemporaryDirectory() as tmp:
            self._mk(tmp, dev_secret=True)
            self.assertEqual(
                tunnel_client.resolve_master_secret_path({}, root=tmp),
                os.path.join(tmp, "_dev", "relay", "secret.key"))
            self.assertEqual(
                tunnel_client.resolve_master_secret_path(
                    {"XIAOJU3_TUNNEL_SECRET": None}, root=tmp),
                os.path.join(tmp, "_dev", "relay", "secret.key"))

    def test_p2_cafile_explicit_wins_and_empty_falls(self):
        """P2：cafile 显式非空优先；显式空串 → 随包 > 仓库 > ""（系统信任库）。"""
        with tempfile.TemporaryDirectory() as tmp:
            self._mk(tmp, bundle_cert=True, dev_cert=True)
            explicit = os.path.join(tmp, "other.pem")
            self.assertEqual(tunnel_client.resolve_cafile_path(
                {"XIAOJU3_TUNNEL_CAFILE": explicit}, root=tmp), explicit)
            self.assertEqual(tunnel_client.resolve_cafile_path(
                {"XIAOJU3_TUNNEL_CAFILE": ""}, root=tmp),
                os.path.join(tmp, "xiaoju3_data", "relay", "relay_cert.pem"))
            os.remove(os.path.join(tmp, "xiaoju3_data", "relay", "relay_cert.pem"))
            self.assertEqual(tunnel_client.resolve_cafile_path(
                {"XIAOJU3_TUNNEL_CAFILE": ""}, root=tmp),
                os.path.join(tmp, "_dev", "relay", "cloud", "relay_cert.pem"))
            self.assertEqual(tunnel_client.resolve_cafile_path(
                {"XIAOJU3_TUNNEL_CAFILE": ""}, root=tmp + "_empty"), "")

    def test_p2_whitespace_explicit_is_not_explicit(self):
        """P2b：显式值纯空白=视为未配置（走兜底链，防 .env 手滑空格锁死）。"""
        with tempfile.TemporaryDirectory() as tmp:
            self._mk(tmp, bundle_cert=True)
            self.assertEqual(tunnel_client.resolve_cafile_path(
                {"XIAOJU3_TUNNEL_CAFILE": "   "}, root=tmp),
                os.path.join(tmp, "xiaoju3_data", "relay", "relay_cert.pem"))


# ==================== S：配置链集成（_build_config） ====================

class BuildConfigFallbackTests(unittest.TestCase):
    """S1-S6：_build_config 接线与异常路径（env dict 直传，hermetic；
    wss 目标只用于 ssl_ctx 分支判定，绝不发起网络连接）。"""

    def _env(self, tmp, **over):
        env = {
            "XIAOJU3_TUNNEL_ENABLED": "1",
            "XIAOJU3_TUNNEL_URL": "wss://127.0.0.1:1",
            "XIAOJU3_TUNNEL_SECRET": _write_secret(tmp),
            "XIAOJU3_TUNNEL_CAFILE": "",
            "XIAOJU3_TUNNEL_IDENTITY": os.path.join(tmp, "identity.json"),
        }
        env.update(over)
        return env

    def test_s1_uses_resolver_functions(self):
        """S1：_build_config 走两级解析函数；裸拼 env.get 退役。"""
        src = inspect.getsource(tunnel_client._build_config)
        self.assertIn("resolve_master_secret_path(env)", src)
        self.assertIn("resolve_cafile_path(env)", src)
        self.assertNotIn('env.get("XIAOJU3_TUNNEL_SECRET")', src)
        self.assertNotIn('env.get("XIAOJU3_TUNNEL_CAFILE")', src)

    def test_s2_explicit_missing_secret_stops_clean(self):
        """S2：显式 secret 指向不存在文件 → 返 None 不抛（错误路径不崩）。"""
        with tempfile.TemporaryDirectory() as tmp:
            cfg = tunnel_client._build_config(self._env(
                tmp, XIAOJU3_TUNNEL_SECRET=os.path.join(tmp, "nope.key")))
            self.assertIsNone(cfg)

    def test_s3_corrupt_secret_never_falls_back_to_bundle(self):
        """S3（不瞎兜底核心锚）：显式 secret 损坏 + 随包好 secret 在场 →
        仍 None（显式配置缺失/损坏=报错，绝不静默换文件）。"""
        with tempfile.TemporaryDirectory() as tmp:
            bundle = os.path.join(tmp, "xiaoju3_data", "relay")
            os.makedirs(bundle)
            _write_secret(bundle)
            garbage = os.path.join(tmp, "garbage.key")
            with open(garbage, "w", encoding="ascii") as f:
                f.write("garbage")
            cfg = tunnel_client._build_config(self._env(
                tmp, XIAOJU3_TUNNEL_SECRET=garbage))
            self.assertIsNone(cfg)

    @unittest.skipUnless(os.path.exists(DEV_CERT),
                         "开发仓库无 relay_cert.pem（fresh clone 跳过）")
    def test_s4_bundled_cafile_builds_ssl_ctx(self):
        """S4：env CAFILE 空串 + 随包 cert（真 PEM 复制件）→ ssl_ctx 实建
        （证明解析链真命中随包文件；假 PEM 会 SSLError→None，锚有区分力）。"""
        with tempfile.TemporaryDirectory() as tmp:
            bundle = os.path.join(tmp, "xiaoju3_data", "relay")
            os.makedirs(bundle)
            with open(DEV_CERT, "rb") as f:
                cert_bytes = f.read()
            with open(os.path.join(bundle, "relay_cert.pem"), "wb") as f:
                f.write(cert_bytes)
            cfg = tunnel_client._build_config(self._env(tmp))
            self.assertIsNotNone(cfg)
            self.assertIsNotNone(cfg.ssl_ctx)

    def test_s5_no_cert_anywhere_uses_system_trust(self):
        """S5：随包/仓库 cert 全缺 + env 空串 → ssl_ctx=None（系统信任库
        分支，_build_config 既有人话口径）。_ROOT patch 到 tmp 隔离真仓库
        dev cert（否则解析器正确命中开发机仓库文件，前提不成立）。"""
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(tunnel_client, "_ROOT", tmp):
                cfg = tunnel_client._build_config(self._env(tmp))
            self.assertIsNotNone(cfg)
            self.assertIsNone(cfg.ssl_ctx)

    def test_s6_explicit_cafile_missing_stops(self):
        """S6：显式 cert 指向不存在文件 → None（OSError 分支，不静默换文件）。"""
        with tempfile.TemporaryDirectory() as tmp:
            cfg = tunnel_client._build_config(self._env(
                tmp, XIAOJU3_TUNNEL_CAFILE=os.path.join(tmp, "nope.pem")))
            self.assertIsNone(cfg)


# ==================== D：dashboard 接线（文件文本切片，零 import） ====================

class DashboardWiringAnchorTests(unittest.TestCase):
    """D1：dashboard 三处隧道路径全部走解析函数，仓库绝对路径裸拼退役。
    用文件文本+函数切片锚语句形态（不 import 重模块，docstring 同形词防误触）。"""

    @classmethod
    def setUpClass(cls):
        with open(DASH_PATH, encoding="utf-8") as f:
            cls.src = f.read()

    def test_d1_m4_secret_uses_resolver(self):
        body = _py_func_body(self.src, "def _m4_secret(")
        self.assertIn("tunnel_client.resolve_master_secret_path(env)", body)
        self.assertNotIn('os.path.join(', body)
        self.assertNotIn('"_dev"', body)

    def test_d2_pairing_uses_resolver(self):
        body = _py_func_body(self.src, "def api_relay_pairing(")
        self.assertIn("tunnel_client.resolve_master_secret_path(env)", body)
        self.assertNotIn('"_dev", "relay"', body)

    def test_d3_pair_push_uses_resolver(self):
        body = _py_func_body(self.src, "def _push_pair_code_to_cloud(")
        self.assertIn("tunnel_client.resolve_cafile_path(env)", body)
        self.assertNotIn('"_dev", "relay"', body)


# ==================== I：身份首启生成幂等 ====================

class IdentityFirstBootTests(unittest.TestCase):
    """I1：#373「首启缺失自动生成 tunnel_identity.json」——复用既有
    relay_crypto.load_or_create_identity（幂等），锁死幂等语义防回退。"""

    def test_i1_firstboot_generate_then_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "xiaoju3_data", "relay", "tunnel_identity.json")
            self.assertFalse(os.path.exists(path))
            sk1 = relay_crypto.load_or_create_identity(path)
            self.assertTrue(os.path.exists(path))          # 首启自动生成
            fp1 = relay_crypto.fingerprint(bytes(sk1.public_key))
            with open(path, encoding="ascii") as f:
                doc1 = f.read()
            sk2 = relay_crypto.load_or_create_identity(path)
            fp2 = relay_crypto.fingerprint(bytes(sk2.public_key))
            with open(path, encoding="ascii") as f:
                doc2 = f.read()
            self.assertEqual(fp1, fp2)                     # 重载同指纹
            self.assertEqual(doc1, doc2)                   # 文件不被重建（幂等）


if __name__ == "__main__":
    unittest.main()
