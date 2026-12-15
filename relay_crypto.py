#!/usr/bin/env python3
"""relay_crypto · PC 隧道守护客户端加密面（M2 任务①，2026-11-01）。

自 _dev/relay/crypto.py（M1 KEM-DEM 模块，2026-10-31 RS2 里程碑 b 片）提炼的
生产最小面——帧加密/身份/封装四件事，零 _dev 依赖、零仓库生产模块依赖
（本模块可被 tunnel_client 与测试独立 import，不触发主链装载）。

零自研密码学铁律：只做 PyNaCl 原生 API 的组合调用，不实现任何密码学原语。

  KEM（密钥封装）: X25519 静态身份密钥对 + libsodium SealedBox(crypto_box_seal)
      —— 发起方(手机)临时生成会话密钥，用 PC 静态公钥 SealedBox 封装经
         signal/key_delivery 投递，只有持有 PC 静态私钥的一方能拆出会话密钥。
  DEM（数据封装）: XChaCha20-Poly1305-IETF 对称加密（crypto_aead_xchacha20poly1305_ietf）
      —— 帧格式 = nonce(24B) || ciphertext(明文+16B Poly1305 tag)，
         每帧独立随机 nonce（nacl.utils.random(24)，192-bit）。
  fingerprint: sha256(静态公钥) 前 8 hex —— 供人眼/日志核对密钥身份。
  dem_encrypt/dem_decrypt: 显式 nonce/AAD 的 AEAD 薄封装（纯 binding 透传），
      供测试对齐 js-spike 跨语言向量（_dev/relay/js-spike/vectors.json，
      PyNaCl 1.6.2 ↔ libsodium.js 互操作已 M1 实证）。

纪律注释（nonce/密钥用量上限，libsodium 安全边界）:
  - 单个会话密钥加密帧数 < 2^32 后必须换钥（保守用量上限；隧道会话帧数
    远低于界，超限由发起方换会话密钥解决——重走 wave/key_delivery）。
  - 会话密钥永不做静态长期密钥；每次会话重新 random(32)。

持久化: 身份密钥对落 JSON（chmod 600 尽力而为，Windows 只有只读位语义），
        路径参数化，进程重启不换身份（fingerprint 稳定是"身份"语义的前提）。
        私钥文件属敏感数据：落 agent_state 运行时目录（git 外），永不入库。
"""
import base64
import hashlib
import json
import os
import time

from nacl.bindings import (crypto_aead_xchacha20poly1305_ietf_decrypt,
                           crypto_aead_xchacha20poly1305_ietf_encrypt)
from nacl.exceptions import CryptoError
from nacl.public import PrivateKey, PublicKey, SealedBox
from nacl.utils import random as nacl_random

NONCE_BYTES = 24   # XChaCha20-Poly1305-IETF 192-bit nonce
KEY_BYTES = 32     # 256-bit 会话密钥
TAG_BYTES = 16     # Poly1305 认证标签
MAX_FRAMES_PER_KEY = 2 ** 32  # 纪律上限: 单密钥 <2^32 帧，超限必换钥（见模块 docstring）


# ---------------- 静态身份密钥（X25519） ----------------

_DPAPI_MARKER = "xj3dpapi1:"   # 加密态文件前缀（其后= base64(DPAPI blob)）


def _dpapi_protect(data: bytes) -> bytes:
    """DPAPI（CurrentUser）加密：只能本机本用户解密，文件拷走即废（批T11）。"""
    if os.name != "nt":
        raise OSError("DPAPI 仅 Windows 可用")
    import ctypes
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_ulong),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    cin = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    cout = DATA_BLOB()
    ok = crypt32.CryptProtectData(
        ctypes.byref(cin), "xiaoju3 tunnel identity", None, None, None,
        0x1, ctypes.byref(cout))   # 0x1 = CRYPTPROTECT_UI_FORBIDDEN
    if not ok:
        raise OSError("CryptProtectData 失败 WinError=%d" % ctypes.get_last_error())
    out = ctypes.string_at(cout.pbData, cout.cbData)
    ctypes.windll.kernel32.LocalFree(cout.pbData)
    return out


def _dpapi_unprotect(blob: bytes) -> bytes:
    if os.name != "nt":
        raise OSError("DPAPI 仅 Windows 可用")
    import ctypes
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_ulong),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(blob, len(blob))
    cin = DATA_BLOB(len(blob), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    cout = DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(cin), None, None, None, None, 0x1, ctypes.byref(cout))
    if not ok:
        raise OSError("CryptUnprotectData 失败 WinError=%d（本机本用户才解得开）"
                      % ctypes.get_last_error())
    out = ctypes.string_at(cout.pbData, cout.cbData)
    ctypes.windll.kernel32.LocalFree(cout.pbData)
    return out


def _write_identity_protected(path: str, plain_ascii: bytes) -> None:
    blob = _dpapi_protect(plain_ascii)
    enc = (_DPAPI_MARKER + base64.b64encode(blob).decode("ascii")).encode("ascii")
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, enc)
    finally:
        os.close(fd)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_or_create_identity(path: str) -> PrivateKey:
    """加载或首次生成 X25519 静态身份密钥对（批T11：私钥 DPAPI 加密落盘）。

    文件三态：
    ① 加密态（xj3dpapi1: 前缀）→ 本机本用户解密；解不开（拷贝自其它机器/
       用户）→ **拒绝重新生成并抛错**（静默换身份=对端全断连，绝对禁止）；
    ② 明文 JSON（旧格式）→ 兼容读一次，**立即自动转加密重写**（转写失败
       保明文可用并打印）；私钥绝不进日志；
    ③ 不存在 → 新生成并以加密态落盘（非 Windows 环境 DPAPI 不可用=明文
       兜底并打印，生产全 Windows 不触发）。
    JSON 明文格式: {"private_key": b64(32B), "public_key": b64, "fingerprint": hex8, ...}
    公钥由私钥推导，不信任文件里的公钥字段——单一事实源。
    """
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="ascii") as f:
                raw = f.read()
            if raw.startswith(_DPAPI_MARKER):
                try:
                    plain = _dpapi_unprotect(
                        base64.b64decode(raw[len(_DPAPI_MARKER):].strip()))
                except OSError as e:
                    raise RuntimeError(
                        "身份文件为 DPAPI 加密态但本机解不开（%s）——"
                        "多半拷贝自其它机器/用户；拒绝自动重新生成"
                        "（换身份=手机全断连）。恢复原 .bak 或删除文件须老板拍板: %s"
                        % (e, path))
                data = json.loads(plain.decode("ascii"))
            else:
                data = json.loads(raw)
                try:
                    _write_identity_protected(path, raw.encode("ascii"))
                    print(f"[tunnel-crypto] 私钥原为明文，已自动转 DPAPI 加密存放: {path}")
                except OSError as _e:
                    print(f"[tunnel-crypto] 明文转加密失败（暂保明文可用）: {_e}")
            sk_bytes = base64.b64decode(data["private_key"])
            if len(sk_bytes) == KEY_BYTES:
                return PrivateKey(sk_bytes)
        except RuntimeError:
            raise   # 加密态解不开=绝不静默换身份（批T11 红线）
        except (ValueError, KeyError, TypeError, OSError):
            pass  # 明文损坏文件 -> 重新生成身份（打印告警；旧口径保留）
        print(f"[tunnel-crypto] 身份文件损坏，重新生成身份: {path}")
    sk = PrivateKey.generate()
    doc = {"private_key": base64.b64encode(bytes(sk)).decode("ascii"),
           "public_key": base64.b64encode(bytes(sk.public_key)).decode("ascii"),
           "fingerprint": fingerprint(bytes(sk.public_key)),
           "created_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        _write_identity_protected(path, json.dumps(doc, indent=2).encode("ascii"))
    except OSError as e:
        # 非 Windows / DPAPI 异常：明文兜底（打印；生产 Windows 不触发）
        print(f"[tunnel-crypto] 加密落盘失败，退回明文（仅限非 Windows）: {e}")
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, json.dumps(doc, indent=2).encode("ascii"))
        finally:
            os.close(fd)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return sk


def fingerprint(public_key_bytes: bytes) -> str:
    """fingerprint = sha256(公钥)[:8] hex —— 16 hex 字符，日志人眼可比对。"""
    return hashlib.sha256(public_key_bytes).hexdigest()[:8]


# ---------------- 会话密钥 + KEM 封装/拆封 ----------------

def new_session_key() -> bytes:
    """每会话独立 256-bit 随机会话密钥（绝不复用、绝不做长期密钥）。"""
    return nacl_random(KEY_BYTES)


def kem_encapsulate(peer_public_key: bytes, session_key: bytes) -> bytes:
    """KEM 交付: SealedBox(对端静态公钥).encrypt(会话密钥) -> 密封盒（含临时 X25519 公钥）。"""
    if len(session_key) != KEY_BYTES:
        raise ValueError(f"会话密钥必须 {KEY_BYTES} 字节, 实得 {len(session_key)}")
    return SealedBox(PublicKey(peer_public_key)).encrypt(session_key)


def kem_decapsulate(my_private_key: PrivateKey, sealed: bytes) -> bytes:
    """KEM 拆封: 只有持有目标静态私钥的一方能还原会话密钥；错钥/篡改 -> CryptoError。"""
    return SealedBox(my_private_key).decrypt(sealed)


# ---------------- DEM 帧加密（XChaCha20-Poly1305-IETF） ----------------

def frame_encrypt(session_key: bytes, plaintext: bytes) -> bytes:
    """帧加密: 输出 = nonce(24B) || ciphertext(plaintext+tag16B)。每帧独立随机 nonce。"""
    if len(session_key) != KEY_BYTES:
        raise ValueError(f"会话密钥必须 {KEY_BYTES} 字节, 实得 {len(session_key)}")
    nonce = nacl_random(NONCE_BYTES)
    ct = crypto_aead_xchacha20poly1305_ietf_encrypt(plaintext, None, nonce, session_key)
    return nonce + ct


def frame_decrypt(session_key: bytes, frame: bytes) -> bytes:
    """帧解密: 拆 nonce(24B) || ciphertext -> 明文。错钥/篡改/截断 -> CryptoError。"""
    if len(session_key) != KEY_BYTES:
        raise ValueError(f"会话密钥必须 {KEY_BYTES} 字节, 实得 {len(session_key)}")
    if len(frame) < NONCE_BYTES + TAG_BYTES:
        raise CryptoError(f"帧过短({len(frame)}B < {NONCE_BYTES + TAG_BYTES}B)，不可能合法")
    nonce, ct = frame[:NONCE_BYTES], frame[NONCE_BYTES:]
    return crypto_aead_xchacha20poly1305_ietf_decrypt(ct, None, nonce, session_key)


# ---------------- 显式 nonce/AAD 薄封装（js-spike 向量对齐用） ----------------

def dem_encrypt(session_key: bytes, nonce: bytes, plaintext: bytes, aad: bytes = None) -> bytes:
    """AEAD 加密薄封装（binding 透传，不自研）：密文不含 nonce——向量测试口径。"""
    if aad is None:
        aad = b""
    return crypto_aead_xchacha20poly1305_ietf_encrypt(plaintext, aad, nonce, session_key)


def dem_decrypt(session_key: bytes, nonce: bytes, ciphertext: bytes, aad: bytes = None) -> bytes:
    """AEAD 解密薄封装（binding 透传）：AAD 不匹配 -> CryptoError。"""
    if aad is None:
        aad = b""
    return crypto_aead_xchacha20poly1305_ietf_decrypt(ciphertext, aad, nonce, session_key)


__all__ = ["load_or_create_identity", "fingerprint", "new_session_key",
           "kem_encapsulate", "kem_decapsulate", "frame_encrypt", "frame_decrypt",
           "dem_encrypt", "dem_decrypt",
           "NONCE_BYTES", "KEY_BYTES", "TAG_BYTES", "MAX_FRAMES_PER_KEY",
           "CryptoError"]
