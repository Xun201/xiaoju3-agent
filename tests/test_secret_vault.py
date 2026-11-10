#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#373 凭据管理器渠道（Windows Credential Manager）测试锚——全部 mock ctypes 层，
绝不真读写本机凭据管理器（铁律）。

背景（2026-11-10 老板拍板）：secret 渠道 = Windows 凭据管理器，安全第一绝不明文
存储；机箱原则零新依赖（ctypes 直调 advapi32 CredWriteW/CredReadW/CredDeleteW）。

解析链四级（本批插入第 2 级）：显式配置 > 凭据管理器（命中返回 vault:// 令牌）>
随包 > 开发仓库；read_master_secret_file 识别令牌走 secret_vault 分支。

mock 形态（第一批 MagicMock 假实现教训）：ctypes 函数指针的 byref 出参无法用
MagicMock 写回——用 WINFUNCTYPE 真回调 + FakeDLL 整体替换 _advapi32，真
marshalling 真 marshalling、真指针写回（ppcred[0] = pointer(cred)），锚到的是
真实调用参数与真实返回形态。

锚清单：
  W1 写入参数锚   —— CredWriteW 调用形态：General 类型 / 凭据名 /
                     Persist=LOCAL_MACHINE / secret 落 32B Blob（绝不进
                     UserName/Comment 文本字段）
  W2 写失败报错   —— CredWriteW 返 0 → VaultError（带 Win32 码），绝不静默
  W3 输入校验     —— str/空 bytes 拒绝写入；非 Windows 平台显式 VaultError
  R1 读取返回锚   —— CredReadW 假实现返回 32B Blob → read_secret 原样 bytes；
                     CredFree 必调（内存释放纪律）
  R2 凭据不存在   —— GetLastError=1168 → VaultError「凭据不存在」人话；
                     VaultError 是 ValueError 子类（调用方口径不变）
  R3 读失败报错   —— 其他错误码 → VaultError「CredReadW 失败」
  R4 Blob 损坏    —— BlobSize=0 → VaultError（不瞎兜底）
  D1 删除成功锚   —— CredDeleteW(CRED_NAME, 1, 0) 参数形态
  D2 删不存在     —— 1168 → VaultError（配置漂移信号，不静默）
  D3 探测函数     —— has_credential 在位=True/不存在=False/异常=False 绝不抛
  V1 解析链插入点 —— 显式 > 凭据管理器（vault:// 令牌）> 随包 > 开发仓库；
                     开关 XIAOJU3_TUNNEL_SECRET_VAULT 关=整级跳过；
                     探测异常=降文件链；非 Windows=跳级
  V2 读取接线     —— vault:// 令牌 → secret_vault.read_secret；失败 →
                     ValueError（既有口径）；空名令牌 → 缺省凭据名
  V3 配置链集成   —— _build_config 全链走 vault：secret 正确 + token 派生
                     口径不变；vault 读失败 → None 不启动
  V4 语句形态锚   —— 解析函数/读取函数含 secret_vault 接线（防接线回退）
  C1-C4 CLI 锚    —— set（getpass 隐读 + CredWriteW 参数）/ 输入校验（拒绝
                     非法 hex，绝不写库）/ get（验在位+指纹，绝不回显
                     secret）/ delete
  X1 conftest 隔离层 —— 测试态全局硬置 XIAOJU3_TUNNEL_SECRET_VAULT=""（真机
                     已灌真凭据也不许 hermetic 测试命中真库）
  X2 spec 收录锚  —— secret_vault 显式列 hiddenimports（函数内延迟 import 铁律）
"""
import ctypes
from ctypes import wintypes
import contextlib
import hashlib
import importlib.util
import inspect
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import tunnel_client   # noqa: E402
import secret_vault    # noqa: E402

SECRET_HEX = "22" * 32          # 32B 测试 secret（非真钥）
SECRET_RAW = bytes.fromhex(SECRET_HEX)
VAULT_TOKEN = tunnel_client.SECRET_VAULT_SCHEME + secret_vault.CRED_NAME
NOT_WINDOWS = (os.name != "nt")

_is_windows = unittest.skipUnless(not NOT_WINDOWS, "仅 Windows 有 advapi32")


def _write_secret_file(directory):
    """tmp 内落一份合法 hex secret 文件（解析链文件级候选）。"""
    p = os.path.join(directory, "secret.key")
    with open(p, "w", encoding="ascii") as f:
        f.write(SECRET_HEX)
    return p


class FakeCredAPI(object):
    """advapi32 凭据三 API 假实现（WINFUNCTYPE 真回调，真指针写回）。

    read_result: "ok" | "notfound" | "fail:<code>" | "empty"
    write/delete_result: "ok" | "notfound" | "fail:<code>"
    calls: 每次调用追加 (api, 参数快照...)——锚断言数据源。
    """

    def __init__(self, blob=SECRET_RAW):
        self.blob = blob
        self.read_result = "ok"
        self.write_result = "ok"
        self.delete_result = "ok"
        self.calls = []
        self._keep = []   # 回调/Blob 缓冲防 GC
        P_PCRED = ctypes.POINTER(secret_vault.PCREDENTIAL)
        self.cb_read = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.LPCWSTR, wintypes.DWORD,
            wintypes.DWORD, P_PCRED)(self._read)
        self.cb_write = ctypes.WINFUNCTYPE(
            wintypes.BOOL, secret_vault.PCREDENTIAL,
            wintypes.DWORD)(self._write)
        self.cb_delete = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.LPCWSTR, wintypes.DWORD,
            wintypes.DWORD)(self._delete)

    # ---- 回调实现 ----
    def _read(self, name, cred_type, flags, ppcred):
        self.calls.append(("read", name, cred_type, flags))
        if self.read_result == "notfound":
            ctypes.set_last_error(secret_vault.ERROR_NOT_FOUND)
            return 0
        if self.read_result.startswith("fail:"):
            ctypes.set_last_error(int(self.read_result.split(":", 1)[1]))
            return 0
        if self.read_result == "empty":
            cred = secret_vault.CREDENTIAL()
            cred.CredentialBlobSize = 0
            cred.CredentialBlob = None
            self._keep.append(cred)
            ppcred[0] = ctypes.pointer(cred)
            return 1
        blob = (ctypes.c_byte * len(self.blob)).from_buffer_copy(self.blob)
        cred = secret_vault.CREDENTIAL()
        cred.Type = secret_vault.CRED_TYPE_GENERIC
        cred.CredentialBlobSize = len(self.blob)
        cred.CredentialBlob = ctypes.cast(blob, ctypes.POINTER(ctypes.c_byte))
        self._keep.extend((blob, cred))
        ppcred[0] = ctypes.pointer(cred)   # 标准出参写回（探针验证写穿）
        return 1

    def _write(self, pcred, flags):
        c = pcred.contents
        size = c.CredentialBlobSize
        blob = ctypes.string_at(c.CredentialBlob, size) if (size and c.CredentialBlob) else b""
        self.calls.append(("write", flags, c.Type, c.TargetName, c.Persist,
                           size, blob, c.Comment, c.UserName))
        if self.write_result == "ok":
            return 1
        ctypes.set_last_error(5 if self.write_result.startswith("fail:") else 0)
        return 0

    def _delete(self, name, cred_type, flags):
        self.calls.append(("delete", name, cred_type, flags))
        if self.delete_result == "ok":
            return 1
        if self.delete_result == "notfound":
            ctypes.set_last_error(secret_vault.ERROR_NOT_FOUND)
        else:
            ctypes.set_last_error(5)
        return 0

    # ---- 断言辅助 ----
    def as_dll(self):
        """整体替换 secret_vault._advapi32 的假 DLL（回调引用挂自身防 GC）。"""
        class _DLL(object):
            CredReadW = self.cb_read
            CredWriteW = self.cb_write
            CredDeleteW = self.cb_delete
            CredFree = staticmethod(lambda p: self.calls.append(("free",)))
        return _DLL()

    def writes(self):
        return [c for c in self.calls if c[0] == "write"]

    def reads(self):
        return [c for c in self.calls if c[0] == "read"]

    def deletes(self):
        return [c for c in self.calls if c[0] == "delete"]


def _patched(fake):
    return mock.patch.object(secret_vault, "_advapi32", fake.as_dll())


# ==================== W：CredWriteW 写入通道 ====================

@_is_windows
class VaultWriteTests(unittest.TestCase):

    def test_w1_write_params_and_blob(self):
        """W1：写入参数锚——General 类型/凭据名/Persist=LOCAL_MACHINE；
        secret 落 32B Blob，绝不进 UserName/Comment 文本字段。"""
        fake = FakeCredAPI()
        with _patched(fake):
            self.assertTrue(secret_vault.write_secret(SECRET_RAW))
        self.assertEqual(len(fake.writes()), 1)
        (_, flags, ctype, name, persist, size, blob, comment, username) = \
            fake.writes()[0]
        self.assertEqual(flags, 0)
        self.assertEqual(ctype, secret_vault.CRED_TYPE_GENERIC)
        self.assertEqual(name, secret_vault.CRED_NAME)
        self.assertEqual(persist, secret_vault.CRED_PERSIST_LOCAL_MACHINE)
        self.assertEqual(size, len(SECRET_RAW))
        self.assertEqual(blob, SECRET_RAW)                 # Blob=原始 32B
        self.assertNotIn(SECRET_HEX[:8], comment or "")    # 注释不带 hex
        self.assertIsNone(username)                        # 密钥不进 UserName

    def test_w2_write_failure_raises(self):
        """W2：CredWriteW 返 0 → VaultError 带 Win32 码，绝不静默成功。"""
        fake = FakeCredAPI()
        fake.write_result = "fail:5"
        with _patched(fake):
            with self.assertRaises(secret_vault.VaultError) as ctx:
                secret_vault.write_secret(SECRET_RAW)
            self.assertIn("CredWriteW", str(ctx.exception))

    def test_w3_input_validation(self):
        """W3：str 拒绝（绝不 hex 文本落库）/ 空 bytes 拒绝；非 Windows 显式报错。"""
        fake = FakeCredAPI()
        with _patched(fake):
            with self.assertRaises(secret_vault.VaultError):
                secret_vault.write_secret(SECRET_HEX)      # str 拒绝
            with self.assertRaises(secret_vault.VaultError):
                secret_vault.write_secret(b"")             # 空拒绝
            self.assertEqual(fake.writes(), [])            # 校验失败不触 API
        with mock.patch.object(secret_vault, "is_windows", return_value=False), \
             _patched(fake):
            with self.assertRaises(secret_vault.VaultError):
                secret_vault.write_secret(SECRET_RAW)


# ==================== R：CredReadW 读取通道 ====================

@_is_windows
class VaultReadTests(unittest.TestCase):

    def test_r1_read_returns_blob_and_frees(self):
        """R1：读取返回锚——假实现 Blob=32B → read_secret 原样 bytes；
        CredFree 必调一次（CRED 内存释放纪律）。"""
        fake = FakeCredAPI(blob=SECRET_RAW)
        with _patched(fake):
            got = secret_vault.read_secret()
            self.assertEqual(got, SECRET_RAW)
        self.assertEqual(fake.reads(),
                         [("read", secret_vault.CRED_NAME,
                           secret_vault.CRED_TYPE_GENERIC, 0)])
        self.assertEqual([c for c in fake.calls if c[0] == "free"], [("free",)])

    def test_r2_not_found_is_clear_error(self):
        """R2：凭据不存在（1168）→ VaultError 人话；VaultError ⊂ ValueError
        （调用方既有 except ValueError 口径不变）。"""
        self.assertTrue(issubclass(secret_vault.VaultError, ValueError))
        fake = FakeCredAPI()
        fake.read_result = "notfound"
        with _patched(fake):
            with self.assertRaises(secret_vault.VaultError) as ctx:
                secret_vault.read_secret()
            self.assertIn("凭据不存在", str(ctx.exception))
            self.assertIn(secret_vault.CRED_NAME, str(ctx.exception))
        self.assertEqual(fake.reads(),
                         [("read", secret_vault.CRED_NAME,
                           secret_vault.CRED_TYPE_GENERIC, 0)])

    def test_r3_read_failure_raises_with_code(self):
        """R3：其他错误码（ACCESS_DENIED=5）→ VaultError「CredReadW 失败」。"""
        fake = FakeCredAPI()
        fake.read_result = "fail:5"
        with _patched(fake):
            with self.assertRaises(secret_vault.VaultError) as ctx:
                secret_vault.read_secret()
            self.assertIn("CredReadW", str(ctx.exception))

    def test_r4_empty_blob_is_corrupt(self):
        """R4：BlobSize=0=损坏 → VaultError，不瞎兜底；CredFree 仍释放。"""
        fake = FakeCredAPI()
        fake.read_result = "empty"
        with _patched(fake):
            with self.assertRaises(secret_vault.VaultError):
                secret_vault.read_secret()
        self.assertEqual([c for c in fake.calls if c[0] == "free"], [("free",)])

    def test_r5_non_windows_explicit_error(self):
        """R5：非 Windows 平台 → 显式 VaultError（绝不静默降级）。"""
        fake = FakeCredAPI()
        with mock.patch.object(secret_vault, "is_windows", return_value=False), \
             _patched(fake):
            with self.assertRaises(secret_vault.VaultError):
                secret_vault.read_secret()
        self.assertEqual(fake.reads(), [])   # 平台闸在 API 之前


# ==================== D：CredDeleteW 删除通道 ====================

@_is_windows
class VaultDeleteTests(unittest.TestCase):

    def test_d1_delete_params(self):
        """D1：删除成功锚——CredDeleteW(凭据名, GENERIC, 0) 参数形态。"""
        fake = FakeCredAPI()
        with _patched(fake):
            self.assertTrue(secret_vault.delete_secret())
        self.assertEqual(fake.deletes(),
                         [("delete", secret_vault.CRED_NAME,
                           secret_vault.CRED_TYPE_GENERIC, 0)])

    def test_d2_delete_missing_is_error(self):
        """D2：删不存在的凭据（1168）→ VaultError（配置漂移信号，不静默）。"""
        fake = FakeCredAPI()
        fake.delete_result = "notfound"
        with _patched(fake):
            with self.assertRaises(secret_vault.VaultError) as ctx:
                secret_vault.delete_secret()
            self.assertIn("凭据不存在", str(ctx.exception))

    def test_d3_has_credential_probe_never_raises(self):
        """D3：解析链探测函数——在位=True / 不存在=False / 异常码=False，绝不抛。"""
        fake = FakeCredAPI()
        with _patched(fake):
            self.assertTrue(secret_vault.has_credential())
        fake2 = FakeCredAPI()
        fake2.read_result = "notfound"
        with _patched(fake2):
            self.assertFalse(secret_vault.has_credential())
        fake3 = FakeCredAPI()
        fake3.read_result = "fail:5"
        with _patched(fake3):
            self.assertFalse(secret_vault.has_credential())


# ==================== V：解析链插入点（tunnel_client 接线） ====================

class ResolveVaultPriorityTests(unittest.TestCase):
    """V1：四级解析顺序——显式配置 > 凭据管理器 > 随包 > 开发仓库。
    全程 mock secret_vault.has_credential（绝不碰真凭据库）。"""

    def _tmp(self, bundle=False, dev=False):
        tmp = tempfile.mkdtemp(prefix="xj3_vault_resolve_")
        if bundle:
            os.makedirs(os.path.join(tmp, "xiaoju3_data", "relay"), exist_ok=True)
            _write_secret_file(os.path.join(tmp, "xiaoju3_data", "relay"))
        if dev:
            os.makedirs(os.path.join(tmp, "_dev", "relay"), exist_ok=True)
            _write_secret_file(os.path.join(tmp, "_dev", "relay"))
        return tmp

    def test_v1a_explicit_wins_vault_not_even_probed(self):
        """V1a：显式配置=唯一事实源——凭据在位也不探测不命中。"""
        with mock.patch.object(secret_vault, "has_credential",
                               return_value=True) as hc:
            got = tunnel_client.resolve_master_secret_path(
                {"XIAOJU3_TUNNEL_SECRET": "explicit.key",
                 "XIAOJU3_TUNNEL_SECRET_VAULT": "1"})
        self.assertEqual(got, "explicit.key")
        hc.assert_not_called()

    def test_v1b_vault_second_beats_files(self):
        """V1b：凭据在位 + 随包/仓库文件都在场 → vault:// 令牌胜出（第 2 级）。"""
        tmp = self._tmp(bundle=True, dev=True)
        with mock.patch.object(secret_vault, "has_credential",
                               return_value=True) as hc:
            got = tunnel_client.resolve_master_secret_path(
                {"XIAOJU3_TUNNEL_SECRET_VAULT": "1"}, root=tmp)
        self.assertEqual(got, VAULT_TOKEN)
        hc.assert_called_once()

    def test_v1c_vault_miss_falls_to_bundle(self):
        """V1c：凭据不存在 → 随包文件命中（第 3 级）。"""
        tmp = self._tmp(bundle=True, dev=True)
        with mock.patch.object(secret_vault, "has_credential",
                               return_value=False):
            got = tunnel_client.resolve_master_secret_path(
                {"XIAOJU3_TUNNEL_SECRET_VAULT": "1"}, root=tmp)
        self.assertEqual(got, os.path.join(tmp, "xiaoju3_data", "relay",
                                           "secret.key"))

    def test_v1d_vault_probe_error_downgrades_to_files(self):
        """V1d：探测异常（如 advapi32 异常）→ 该级未命中走文件链，绝不抛。"""
        tmp = self._tmp(dev=True)
        with mock.patch.object(secret_vault, "has_credential",
                               side_effect=RuntimeError("boom")):
            got = tunnel_client.resolve_master_secret_path(
                {"XIAOJU3_TUNNEL_SECRET_VAULT": "1"}, root=tmp)
        self.assertEqual(got, os.path.join(tmp, "_dev", "relay", "secret.key"))

    def test_v1e_gate_off_skips_vault_level(self):
        """V1e：开关=空串/"0" → 整级跳过（测试隔离层同机制）；键缺省 →
        os.environ 兜底（"1"=开）。"""
        tmp = self._tmp(bundle=True)
        with mock.patch.object(secret_vault, "has_credential",
                               return_value=True) as hc:
            got = tunnel_client.resolve_master_secret_path(
                {"XIAOJU3_TUNNEL_SECRET_VAULT": ""}, root=tmp)
            self.assertEqual(got, os.path.join(tmp, "xiaoju3_data", "relay",
                                               "secret.key"))
            got2 = tunnel_client.resolve_master_secret_path(
                {"XIAOJU3_TUNNEL_SECRET_VAULT": "0"}, root=tmp)
            self.assertEqual(got2, os.path.join(tmp, "xiaoju3_data", "relay",
                                                "secret.key"))
            hc.assert_not_called()
            with mock.patch.dict(os.environ,
                                 {"XIAOJU3_TUNNEL_SECRET_VAULT": "1"}):
                got3 = tunnel_client.resolve_master_secret_path({}, root=tmp)
                self.assertEqual(got3, VAULT_TOKEN)   # env 无键 → os.environ 兜底
                hc.assert_called()

    def test_v1f_non_windows_skips_vault_level(self):
        """V1f：非 Windows → 跳级走文件链（渠道拍板只针对 Windows 生产机）。"""
        tmp = self._tmp(dev=True)
        with mock.patch.object(secret_vault, "is_windows", return_value=False), \
             mock.patch.object(secret_vault, "has_credential",
                               return_value=True):
            got = tunnel_client.resolve_master_secret_path(
                {"XIAOJU3_TUNNEL_SECRET_VAULT": "1"}, root=tmp)
        self.assertEqual(got, os.path.join(tmp, "_dev", "relay", "secret.key"))


class TunnelClientVaultWiringTests(unittest.TestCase):
    """V2/V3/V4：read_master_secret_file 令牌分支 + _build_config 集成。"""

    def test_v2_token_reads_via_vault(self):
        """V2：vault:// 令牌 → secret_vault.read_secret（缺省凭据名）。"""
        with mock.patch.object(secret_vault, "read_secret",
                               return_value=SECRET_RAW) as rs:
            got = tunnel_client.read_master_secret_file(VAULT_TOKEN)
        self.assertEqual(got, SECRET_RAW)
        rs.assert_called_once_with(secret_vault.CRED_NAME)

    def test_v2b_empty_name_token_uses_default(self):
        """V2b：vault://（空名）→ 缺省凭据名。"""
        with mock.patch.object(secret_vault, "read_secret",
                               return_value=SECRET_RAW) as rs:
            got = tunnel_client.read_master_secret_file(
                tunnel_client.SECRET_VAULT_SCHEME)
        self.assertEqual(got, SECRET_RAW)
        rs.assert_called_once_with(secret_vault.CRED_NAME)

    def test_v2c_vault_failure_raises_valueerror(self):
        """V2c：vault 读取失败 → ValueError（既有口径，调用方零改动）。"""
        with mock.patch.object(secret_vault, "read_secret",
                               side_effect=secret_vault.VaultError(
                                   "凭据不存在 (%s)" % secret_vault.CRED_NAME)):
            with self.assertRaises(ValueError) as ctx:
                tunnel_client.read_master_secret_file(VAULT_TOKEN)
        self.assertIn("凭据管理器", str(ctx.exception))

    def test_v3_build_config_full_vault_chain(self):
        """V3：_build_config 全链走 vault（env 不给 SECRET）——secret 正确 +
        token 派生口径不变。"""
        tmp = tempfile.mkdtemp(prefix="xj3_vault_cfg_")
        env = {
            "XIAOJU3_TUNNEL_ENABLED": "1",
            "XIAOJU3_TUNNEL_URL": "wss://127.0.0.1:1",
            "XIAOJU3_TUNNEL_CAFILE": "",
            "XIAOJU3_TUNNEL_IDENTITY": os.path.join(tmp, "identity.json"),
            "XIAOJU3_TUNNEL_SECRET_VAULT": "1",
        }
        expected_token = hashlib.sha256(
            SECRET_RAW + tunnel_client.DEFAULT_DEVICE_ID.encode("utf-8")).hexdigest()
        with mock.patch.object(secret_vault, "has_credential",
                               return_value=True), \
             mock.patch.object(secret_vault, "read_secret",
                               return_value=SECRET_RAW) as rs:
            cfg = tunnel_client._build_config(env)
        self.assertIsNotNone(cfg)
        self.assertEqual(cfg.secret, SECRET_RAW)
        self.assertEqual(cfg.token, expected_token)
        rs.assert_called_once_with(secret_vault.CRED_NAME)

    def test_v3b_build_config_vault_fail_stops(self):
        """V3b：vault 读失败 → _build_config 返 None 不启动（错误路径不崩）。"""
        tmp = tempfile.mkdtemp(prefix="xj3_vault_cfg2_")
        env = {
            "XIAOJU3_TUNNEL_ENABLED": "1",
            "XIAOJU3_TUNNEL_URL": "wss://127.0.0.1:1",
            "XIAOJU3_TUNNEL_CAFILE": "",
            "XIAOJU3_TUNNEL_IDENTITY": os.path.join(tmp, "identity.json"),
            "XIAOJU3_TUNNEL_SECRET_VAULT": "1",
        }
        with mock.patch.object(secret_vault, "has_credential",
                               return_value=True), \
             mock.patch.object(secret_vault, "read_secret",
                               side_effect=secret_vault.VaultError("凭据不存在")):
            cfg = tunnel_client._build_config(env)
        self.assertIsNone(cfg)

    def test_v4_source_anchors(self):
        """V4：语句形态锚——解析函数/读取函数的 secret_vault 接线在位（防回退）。"""
        src = inspect.getsource(tunnel_client.resolve_master_secret_path)
        self.assertIn("secret_vault.has_credential()", src)
        self.assertIn("SECRET_VAULT_SCHEME", src)
        self.assertIn("XIAOJU3_TUNNEL_SECRET_VAULT", src)
        src2 = inspect.getsource(tunnel_client.read_master_secret_file)
        self.assertIn("startswith(SECRET_VAULT_SCHEME)", src2)
        self.assertIn("secret_vault.read_secret", src2)
        self.assertIn("ValueError", src2)


# ==================== C：CLI（scripts/relay_secret_vault.py） ====================

@_is_windows
class CliTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.cli = _load_cli()

    def test_c1_set_reads_stdin_and_writes_blob(self):
        """C1：set 动作——getpass 隐读（绝不进命令行历史）+ CredWriteW 真参。"""
        fake = FakeCredAPI()
        with mock.patch("getpass.getpass", return_value=SECRET_HEX) as gp, \
             _patched(fake):
            rc = self.cli.main(["prog", "set"])
        self.assertEqual(rc, 0)
        gp.assert_called_once()
        (_, flags, ctype, name, _persist, size, blob, _c, _u) = fake.writes()[0]
        self.assertEqual(name, secret_vault.CRED_NAME)
        self.assertEqual(size, len(SECRET_RAW))
        self.assertEqual(blob, SECRET_RAW)

    def test_c2_set_rejects_bad_hex(self):
        """C2：输入校验——非 64 hex 拒绝并 SystemExit，绝不触 API 写库。"""
        for bad in ("tooshort", "zz" * 32, "ab" * 10, ""):
            fake = FakeCredAPI()
            with mock.patch("getpass.getpass", return_value=bad), \
                 _patched(fake):
                with self.assertRaises(SystemExit):
                    self.cli.main(["prog", "set"])
                self.assertEqual(fake.writes(), [])

    def test_c3_get_never_prints_secret(self):
        """C3：get 动作——只报在位/长度/指纹前 16 位，secret 内容绝不回显。"""
        fp = hashlib.sha256(SECRET_RAW).hexdigest()[:16]
        fake = FakeCredAPI(blob=SECRET_RAW)
        buf = io.StringIO()
        with _patched(fake):
            with contextlib.redirect_stdout(buf):
                rc = self.cli.main(["prog", "get"])
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn(secret_vault.CRED_NAME, out)
        self.assertIn("32B", out)
        self.assertIn(fp, out)
        self.assertNotIn(SECRET_HEX, out)              # hex 绝不出现
        self.assertNotIn(str(SECRET_RAW), out)         # 明文绝不出现

    def test_c4_delete_params_and_missing_error(self):
        """C4：delete 动作——成功参数形态；不存在 → VaultError 直接透传
        （清晰报错不瞎兜底）。"""
        fake = FakeCredAPI()
        with _patched(fake):
            rc = self.cli.main(["prog", "delete"])
        self.assertEqual(rc, 0)
        self.assertEqual(fake.deletes(),
                         [("delete", secret_vault.CRED_NAME,
                           secret_vault.CRED_TYPE_GENERIC, 0)])
        fake2 = FakeCredAPI()
        fake2.delete_result = "notfound"
        with _patched(fake2):
            with self.assertRaises(secret_vault.VaultError):
                self.cli.main(["prog", "delete"])


def _load_cli():
    """加载 scripts/relay_secret_vault.py（独立脚本，非包模块）。"""
    path = os.path.join(PROJECT_ROOT, "scripts", "relay_secret_vault.py")
    spec = importlib.util.spec_from_file_location("relay_secret_vault_cli", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ==================== X：隔离层与打包收录锚 ====================

class IsolationAndPackagingAnchors(unittest.TestCase):

    def test_x1_conftest_isolation_layer_in_place(self):
        """X1：conftest 测试态隔离层在位——真机已灌真凭据也不许 hermetic
        测试命中真库（全局硬置 XIAOJU3_TUNNEL_SECRET_VAULT=""）。"""
        with open(os.path.join(PROJECT_ROOT, "tests", "conftest.py"),
                  encoding="utf-8") as f:
            src = f.read()
        self.assertIn("_isolate_secret_vault", src)
        self.assertIn("XIAOJU3_TUNNEL_SECRET_VAULT", src)
        self.assertIn("autouse=True", src)

    def test_x2_spec_hiddenimports_in_place(self):
        """X2：spec 收录锚——secret_vault 显式列 hiddenimports（tunnel_client
        函数内延迟 import 对 PyInstaller 静态分析不可见，动态引用铁律）。"""
        with open(os.path.join(PROJECT_ROOT, "xiaoju3.spec"),
                  encoding="utf-8") as f:
            src = f.read()
        self.assertRegex(src, r"'secret_vault'")

    def test_x3_test_env_gate_is_off(self):
        """X3：测试进程环境态——隔离层生效（本测试自身受 autouse 夹具保护）。"""
        self.assertEqual(os.environ.get("XIAOJU3_TUNNEL_SECRET_VAULT"), "")


if __name__ == "__main__":
    unittest.main()
