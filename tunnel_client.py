#!/usr/bin/env python3
"""tunnel_client · PC 隧道守护客户端（M2 任务①，2026-11-01）。

职责：PC 侧作为加密隧道的**应答方**常驻——手机(发起方)经云中继服务器
（RS1 信令车站，wss://198.18.6.73:8443）与本端完成 wave/wave_ack 招手，
SealedBox 封装会话密钥(key_delivery)后，把 op:http 请求加密穿隧到本端，
本端桥接到本机 dashboard（http://127.0.0.1:5003）并把 op:http_resp 加密回投。

【线缆契约（双端共同遵守，不得擅改）——与 _dev/relay M1 实装一致】
  register:  {type:"register", account_id, device_id, device_type:"PC", token,
              protocol_version:1}   ← M2.7：三端同批递增；不匹配服务器回
                                       PROTOCOL_MISMATCH 显式文案（绝不静默）
  signal:    {type:"signal", to, signal_type:"wave"|"wave_ack"|"key_delivery", payload}
  relay_data:{type:"relay_data", to, data:b64(nonce24||xchacha密文), seq, final, mid}
  隧道载荷 op（JSON 序列化后整体作为一帧明文加密）:
    请求  {op:"http",    id:str, method:"GET"|"POST", path:"/api/...", body_b64:""}
    响应  {op:"http_resp", id, status:int, body_b64:""}
  correlation=id 严格匹配；手机端超时 10s（本端本地桥接超时 8s < 10s，
  保证超时前必回 status=0 本地失败帧——status=0 语义：PC 本地桥接失败，
  非 HTTP 状态码）。POST body 以 application/json 转发（契约未含 headers
  字段，5003 API 面 JSON-first 取默认）。>12KB 明文按 relay_data 分片规则
  由本传输层处理（12KB 明文/片，密文+b64 后单帧 ~21.9KB，居 WS 安全区）。
  握手时序：手机发 wave → PC 回 wave_ack → 手机才发 key_delivery（复刻
  _dev/relay/client_mock.py --secure 应答方流程）。

【硬前置②红线：异步/线程绝对隔离】
  - start_background() 在主线程只做：读 env（内存+一次 .env 读）→ 起
    threading.Thread(daemon=True) → 立即返回，绝不 import 阻塞库
    （aiohttp 在工作线程内延迟 import）、绝不占用主线程、绝不影响 5003
    （本端只是 5003 的一个普通 HTTP 客户端，且缺省关）。
  - 工作线程内 asyncio.run 起私有事件循环，重连退避（5s→10s→…→60s 封顶
    +随机抖动）全部发生在线程自己的循环里，任何异常兜在 try/except 内，
    日志走 print（前缀 [tunnel]），绝不向主进程抛出。
  - 缺省关：XIAOJU3_TUNNEL_ENABLED=1 才启动（对齐 collab_hub
    XIAOJU3_BUS_ENABLED 先例），未启用时 start_background 直接返回 False，
    零行为变化。

配置（env，os.environ 优先，.env 文件兜底——collab_hub _load_env 同款）:
  XIAOJU3_TUNNEL_ENABLED       =1 才启动（缺省关）
  XIAOJU3_TUNNEL_URL           缺省 wss://198.18.6.73:8443
  XIAOJU3_TUNNEL_SECRET       master_secret 文件路径（只读；与服务器同源，
                               token=SHA256(secret+device_id)，_dev/relay/auth.py 口径。
                               解析链 resolve_master_secret_path：显式配置 >
                               凭据管理器（vault:// 令牌，Windows 凭据管理器
                               渠道——2026-11-10 老板拍板，安全第一绝不明文
                               存储；secret_vault.py 实现）> 随包 xiaoju3_data/
                               relay/secret.key > 开发仓库 _dev/relay/secret.key；
                               显式配置缺失=报错不启动，绝不静默换文件）
  XIAOJU3_TUNNEL_SECRET_VAULT  凭据管理器级开关：缺省（键不存在）=开，
                               显式 "1"=开，其他（""/"0"）=关（测试隔离层
                               与特殊部署用；关后凭据管理器级整级跳过）
  XIAOJU3_TUNNEL_ACCOUNT       缺省 acc-001
  XIAOJU3_TUNNEL_DEVICE_ID     缺省 PC-S001
  XIAOJU3_TUNNEL_CAFILE        TLS 自签信任锚 PEM（wss+自签证书必须提供；
                               check_hostname=False=IP 直连自签口径。
                               路径三级解析 resolve_cafile_path：显式配置 >
                               随包 xiaoju3_data/relay/relay_cert.pem >
                               开发仓库 _dev/relay/cloud/relay_cert.pem）
  XIAOJU3_TUNNEL_IDENTITY      X25519 身份 JSON 路径（缺省 <ROOT>/agent_state/
                               tunnel_identity.json，首启缺失自动生成——
                               relay_crypto.load_or_create_identity）
  XIAOJU3_TUNNEL_LOCAL_BASE    缺省 http://127.0.0.1:5003
  XIAOJU3_TUNNEL_LOCAL_TIMEOUT 本地桥接超时秒数，缺省 8
"""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import paths
import random
import ssl
import sys
import threading
import time
import uuid

import relay_crypto
from relay_crypto import CryptoError, fingerprint, frame_decrypt, frame_encrypt

TAG = "[tunnel]"

# ---- M2.7（2026-11-01 队长裁决）：协议版本 + 中继来源打标 ----
# PROTOCOL_VERSION 进 register 帧（三端同批：server.py / 本端 / mobile_app.js（mobile.js 死件已归档））；
# 不匹配时服务器回 PROTOCOL_MISMATCH 错误帧 + 显式文案，绝不静默。
PROTOCOL_VERSION = 1
# 桥接注入的唯一新增头：X-XJ3-Via: relay（手机不可伪造——密文隧道内层
# 唯一可信源是本桥接函数；5003 据此对中继来源只收紧不放宽）。
# 常量与 xiaoju3_dashboard.RELAY_VIA_HEADER/RELAY_VIA_VALUE 镜像（测试锚双断言防漂移）。
RELAY_VIA_HEADER = "X-XJ3-Via"
RELAY_VIA_VALUE = "relay"

# ---- 批48 / M4 身份透传（2026-11-07，PC 侧桥接） ----
# 云端 server.py 在注册阶段验手机携带的 identity_sig，并在转发帧上盖章
# from_identity/from_identity_sig（服务端用 master_secret 重签，客户端
# 无法伪造）。本端验签后，把可信身份经**本机签名头**交给 5003 的 guard
# 落进 contextvars。旧服务端没有盖章字段 → 空身份 → 访客，不断连。
# 口径与 xiaoju3_dashboard.m4_derive_* / _dev/relay/auth.py 三处同源。
IDENTITY_ID_HEADER = "X-XJ3-Relay-Identity"
IDENTITY_SIG_HEADER = "X-XJ3-Relay-Identity-Sig"
IDENTITY_CONTRACT = 2
_PEER_IDENTITY = {}          # device_id -> 已验签的 identity_id（空串=访客）
_PEER_IDENTITY_LOCK = threading.Lock()


def derive_relay_attestation(secret, device_id, identity_id, account_id):
    """云端盖章口径（PC 侧复刻）：HMAC(secret, device|identity|account)。"""
    mac = hmac.new(bytes(secret),
                   ("%s|%s|%s" % (device_id, identity_id or "", account_id)).encode("utf-8"),
                   hashlib.sha256)
    return mac.hexdigest()


def verify_relay_attestation(secret, device_id, identity_id, account_id, presented):
    """常数时间校验云端盖章；密钥缺失/类型异常一律 False（不抛、不提权）。"""
    if not secret or not isinstance(presented, str) or not isinstance(identity_id, str):
        return False
    try:
        expected = derive_relay_attestation(secret, device_id, identity_id, account_id)
    except Exception:
        return False
    return hmac.compare_digest(presented, expected)


def derive_bridge_identity_sig(secret, identity_id, path):
    """本机桥接头签名：绑定身份 + 请求路径，防伪造与跨路径重放。"""
    mac = hmac.new(bytes(secret),
                   ("%s|%s" % (identity_id or "", path or "")).encode("utf-8"),
                   hashlib.sha256)
    return mac.hexdigest()


def build_identity_headers(secret, identity_id, path):
    """桥接请求头（always-on）：无密钥时不带头，guard 会把 relay 来源降级访客。"""
    if not secret:
        return {}
    ident = str(identity_id or "").strip()
    return {IDENTITY_ID_HEADER: ident,
            IDENTITY_SIG_HEADER: derive_bridge_identity_sig(secret, ident, path or "")}


def _remember_peer(device_id, identity_id):
    if not device_id:
        return
    with _PEER_IDENTITY_LOCK:
        _PEER_IDENTITY[str(device_id)] = str(identity_id or "")


def _peer_identity(device_id):
    with _PEER_IDENTITY_LOCK:
        return _PEER_IDENTITY.get(str(device_id or ""), "")


def observe_identity_frame(frame, cfg):
    """记录 presence / register_ack / online_list 里的服务端盖章身份（缓存兜底）。"""
    if not isinstance(frame, dict):
        return
    entries = []
    if frame.get("type") in ("presence", "register_ack"):
        entries.append((frame.get("device_id") or frame.get("from"),
                        frame.get("identity_id") or frame.get("from_identity"),
                        frame.get("identity_sig") or frame.get("from_identity_sig")))
    elif frame.get("type") == "online_list":
        for d in (frame.get("devices") or []):
            if isinstance(d, dict):
                entries.append((d.get("device_id"), d.get("identity_id"),
                                d.get("identity_sig")))
    for device, ident, sig in entries:
        if not device or not isinstance(ident, str) or not isinstance(sig, str):
            continue
        if verify_relay_attestation(getattr(cfg, "secret", None), device,
                                    ident, getattr(cfg, "account", ""), sig):
            _remember_peer(device, ident)


def trusted_peer_identity(frame, cfg, sender):
    """本帧可信身份：有盖章字段就只认验签结果（防篡改）；旧服务端无字段
    才回退缓存。任何失败都是空串=访客，绝不因身份问题丢弃数据帧。"""
    if "from_identity" not in frame and "identity_id" not in frame:
        return _peer_identity(sender)
    ident = frame.get("from_identity") or frame.get("identity_id") or ""
    sig = frame.get("from_identity_sig") or frame.get("identity_sig") or ""
    device = frame.get("from") or frame.get("device_id") or sender or ""
    if isinstance(ident, str) and isinstance(sig, str) and \
            verify_relay_attestation(getattr(cfg, "secret", None), device,
                                     ident, getattr(cfg, "account", ""), sig):
        _remember_peer(device, ident)
        return ident
    return ""

# 分片：>12KB 明文按 relay_data 分片规则处理（契约阈值，保守取 12KB 明文/片）
FRAGMENT_PLAIN_LIMIT = 12 * 1024

# 重连退避：5s → 10s → … → 60s 封顶，加 0~20% 随机抖动（防齐步走风暴）
BACKOFF_BASE_SEC = 5.0
BACKOFF_MAX_SEC = 60.0

# ws 接收切片（秒）：私有循环内周期性让出，保证 stop 事件最多 5s 内可见
RECV_SLICE_SEC = 5.0

# 接收空闲上限（秒）——2026-11-25 实锤事故：服务端 16s 收不到 PONG 就把设备
# 踢出路由表并关闭 WS，本端 ws.receive() 却只在 asyncio.TimeoutError 上 continue；
# 连接一旦变成半开（FIN 没送达），本端会永远「安静地等在超时里」。实测
# PC-XIAOJU 断链 12 小时、一次重连都没有，云端 devices 恒 0。故给接收侧加空闲
# 上限，超时即判死、跳出内层循环走既有退避重连。
IDLE_RECONNECT_SEC = 45.0   # 3 个心跳周期；env XIAOJU3_TUNNEL_IDLE_SEC 可覆盖


def idle_limit_sec(env=None):
    """空闲重连上限（秒）：env 可覆盖，缺失/非法/过小（<10s）回退默认值。"""
    src = env if env is not None else os.environ
    try:
        val = float(src.get("XIAOJU3_TUNNEL_IDLE_SEC"))
    except (TypeError, ValueError):
        return IDLE_RECONNECT_SEC
    return val if val >= 10.0 else IDLE_RECONNECT_SEC


def should_reconnect_idle(last_rx_mono, now_mono, limit):
    """接收侧空闲判定（纯函数，测试锚用）：超过 limit 没收到任何帧就该重连。"""
    if last_rx_mono is None or limit is None:
        return False
    return (now_mono - last_rx_mono) >= limit


DEFAULT_URL = "wss://198.18.6.73:8443"
DEFAULT_ACCOUNT = "acc-001"
DEFAULT_DEVICE_ID = "PC-S001"
DEFAULT_LOCAL_BASE = "http://127.0.0.1:5003"
DEFAULT_LOCAL_TIMEOUT = 8.0

# frozen：项目根=exe 所在目录；源码运行=仓库根（collab_hub 同款口径）
if getattr(sys, "frozen", False):
    _ROOT = os.path.dirname(sys.executable)
else:
    _ROOT = os.path.dirname(os.path.abspath(__file__))

# [批88 #377 机箱原则] 生产 .env 路径改为 paths 推导（DATA_ROOT/
# xiaoju3_data/.env）——此前硬编码本机绝对路径=换机即断（通用性
# 纪律红线），非 frozen（开发仓）与 frozen（安装目录）两形态都自动对。
_PROD_ENV = os.path.join(paths.DATA_ROOT, "xiaoju3_data", ".env")
DEFAULT_IDENTITY = os.path.join(_ROOT, "agent_state", "tunnel_identity.json")

# 模块级单例（进程内一个隧道线程；stop 后可重启）
_LOCK = threading.Lock()
_THREAD = None
_STOP = threading.Event()


_ACTIVE_PEER = {"device": None, "since": 0.0}   # 当前经隧道相连的对端设备快照


def _session_up(sender):
    """会话密钥就绪（对端 key_delivery 拆封成功）→ 记对端设备快照。"""
    _ACTIVE_PEER["device"] = str(sender or "") or None
    _ACTIVE_PEER["since"] = time.time()


def _session_down():
    """连接重开/会话重置 → 清快照（对端下次 key_delivery 再记）。"""
    _ACTIVE_PEER["device"] = None
    _ACTIVE_PEER["since"] = 0.0


def connected_peer():
    """当前经隧道相连的对端设备（无活跃会话 → None）。公开 API：/api/devices。"""
    d = _ACTIVE_PEER["device"]
    return {"device": d, "since": _ACTIVE_PEER["since"]} if d else None


def _log(msg):
    """唯一日志出口：print 到本进程 stdout（dashboard frozen 已重定向 UTF-8）。
    绝不 raise、绝不写主进程外的任何东西。"""
    try:
        print(f"{TAG} {time.strftime('%Y-%m-%d %H:%M:%S')} {msg}")
    except Exception:
        pass


# ==================== 配置解析（主线程安全：纯内存 + 两次小文件读） ====================

def _load_env(env=None):
    """os.environ 优先，生产 .env 文件兜底（setdefault 语义，collab_hub _load_env 同款）。"""
    merged = dict(os.environ) if env is None else dict(env)
    try:
        with open(_PROD_ENV, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    merged.setdefault(k.strip(), v.strip())
    except Exception:
        pass
    return merged


# ==================== 三件套路径解析（机箱原则：随包 > 开发仓库） ====================

# 随包分发目录（安装器把 relay_cert.pem 随包放这里；secret.key 渠道另定——
# master_secret 绝不进公开安装包，见 /api/relay/pairing 的 503 人话提示）
RELAY_BUNDLE_DIR = os.path.join("xiaoju3_data", "relay")
# 开发仓库兜底（源码运行场景沿用既有布局；frozen 生产机器上该路径不存在）
DEV_RELAY_SECRET = os.path.join("_dev", "relay", "secret.key")
DEV_RELAY_CERT = os.path.join("_dev", "relay", "cloud", "relay_cert.pem")

# #373 secret 渠道（2026-11-10 老板拍板：Windows 凭据管理器，安全第一绝不明文）：
# 凭据管理器命中时 resolve_master_secret_path 返回 vault:// 令牌（不是文件路径），
# read_master_secret_file 识别令牌走 secret_vault 读取分支——解析函数保持「返回
# 可读源定位符」语义，三个调用点（隧道 _build_config / dashboard _m4_secret /
# pairing）零改动。
SECRET_VAULT_SCHEME = "vault://"


def resolve_master_secret_path(env=None, root=None):
    """master_secret 读取源四级解析：显式配置 > 凭据管理器 > 随包 > 开发仓库。

    语义（机箱原则 #373 + 不许瞎兜底铁律）：
    - env 显式指定 = 唯一事实源：缺失/损坏由调用方按既有 ValueError 口径
      报错，绝不静默换文件；
    - env 缺省时才兜底：凭据管理器（Windows 凭据管理器渠道，2026-11-10
      老板拍板；命中返回 vault:// 令牌，供 read_master_secret_file 读取；
      平台不支持/读失败/凭据不存在=该级未命中，继续走文件链——错误细节由
      read_master_secret_file 在命中令牌时如实抛出）> 随包
      <root>/xiaoju3_data/relay/secret.key（安装器渠道）> 开发仓库
      <root>/_dev/relay/secret.key（源码运行）；
    - 全部不存在返回原样相对形态的最后一个候选（调用方读文件时自然报错）。
    """
    env = env or {}
    explicit = str(env.get("XIAOJU3_TUNNEL_SECRET") or "").strip()
    if explicit:
        return explicit
    # 凭据管理器级（#373）：运行时开关 XIAOJU3_TUNNEL_SECRET_VAULT——缺省开
    # （老板拍板渠道），显式非 "1"（空串/"0"）=关（测试隔离层用；生产 .env
    # 可显式关回文件链）。开关开且 Windows 且凭据在位 → 返回 vault:// 令牌。
    gate = env.get("XIAOJU3_TUNNEL_SECRET_VAULT")
    if gate is None:
        gate = os.environ.get("XIAOJU3_TUNNEL_SECRET_VAULT")
    if gate is None or str(gate).strip() == "1":
        try:
            import secret_vault
            if secret_vault.is_windows() and secret_vault.has_credential():
                return SECRET_VAULT_SCHEME + secret_vault.CRED_NAME
        except Exception:
            pass   # 该级未命中：非 Windows / advapi32 缺失 / 探测异常 → 走文件链
    base = root if root is not None else _ROOT
    candidates = (
        os.path.join(base, RELAY_BUNDLE_DIR, "secret.key"),
        os.path.join(base, DEV_RELAY_SECRET),
    )
    for cand in candidates:
        if os.path.exists(cand):
            return cand
    return candidates[-1]


def resolve_cafile_path(env=None, root=None):
    """TLS 信任锚 PEM 路径三级解析：显式配置 > 随包 > 开发仓库。

    relay_cert.pem 是纯公钥证书（BEGIN CERTIFICATE），随包分发零泄露风险；
    env 显式指定（含显式空串=用系统信任库）语义不变：显式非空缺失时由
    调用方报错，绝不静默换文件。
    """
    env = env or {}
    explicit = env.get("XIAOJU3_TUNNEL_CAFILE")
    if explicit is not None and str(explicit).strip():
        return str(explicit)
    base = root if root is not None else _ROOT
    candidates = (
        os.path.join(base, RELAY_BUNDLE_DIR, "relay_cert.pem"),
        os.path.join(base, DEV_RELAY_CERT),
    )
    for cand in candidates:
        if os.path.exists(cand):
            return cand
    return ""   # 三级全缺：wss 走系统信任库（_build_config 既有人话口径）


def read_master_secret_file(path):
    """只读 master_secret（hex 文本 64 位=32B）；缺失/损坏抛 ValueError——生成权在服务器。

    #373 凭据管理器渠道（2026-11-10 老板拍板）：path 为 vault:// 令牌时走
    secret_vault 读取分支（凭据 Blob 存 32B 原始字节）；读取失败原样抛
    VaultError（ValueError 子类，调用方既有 except ValueError 口径不变）。
    """
    if isinstance(path, str) and path.startswith(SECRET_VAULT_SCHEME):
        import secret_vault
        try:
            return secret_vault.read_secret(
                path[len(SECRET_VAULT_SCHEME):] or secret_vault.CRED_NAME)
        except secret_vault.VaultError as e:
            raise ValueError(f"secret 凭据管理器读取失败: {e}")
    try:
        with open(path, "r", encoding="ascii") as f:
            hexstr = f.read().strip()
    except OSError as e:
        raise ValueError(f"secret 文件不可读: {path} ({e!r})")
    if len(hexstr) != relay_crypto.KEY_BYTES * 2:
        raise ValueError(f"{path} 不是合法 secret 文件（长度 {len(hexstr)} != 64 hex）")
    return bytes.fromhex(hexstr)


def derive_register_token(secret_bytes, device_id):
    """token = SHA256(master_secret || device_id) hex（_dev/relay/auth.py 口径，device_salt=device_id）。"""
    return hashlib.sha256(secret_bytes + device_id.encode("utf-8")).hexdigest()


class TunnelConfig(object):
    """一次启动的不可变配置（工作线程只读）。"""

    __slots__ = ("url", "ws_url", "account", "device_id", "token", "identity_path",
                 "ssl_ctx", "local_base", "local_timeout", "secret")

    def __init__(self, url, account, device_id, token, identity_path,
                 ssl_ctx, local_base, local_timeout, secret=None):
        self.url = url
        self.ws_url = url.rstrip("/") + "/ws"
        self.account = account
        self.device_id = device_id
        self.token = token
        self.identity_path = identity_path
        self.ssl_ctx = ssl_ctx
        self.local_base = local_base.rstrip("/")
        self.local_timeout = local_timeout
        self.secret = secret   # S1-1 TTL：master_secret（可缺省=只发长期 token）


def _build_config(env):
    """env -> TunnelConfig；不启动（门关/配置缺）返回 None 并打印原因（绝不抛）。"""
    if env.get("XIAOJU3_TUNNEL_ENABLED") != "1":
        return None   # 缺省关：静默（零行为变化——未配置的机器不刷日志）
    url = env.get("XIAOJU3_TUNNEL_URL") or DEFAULT_URL
    account = env.get("XIAOJU3_TUNNEL_ACCOUNT") or DEFAULT_ACCOUNT
    device_id = env.get("XIAOJU3_TUNNEL_DEVICE_ID") or DEFAULT_DEVICE_ID
    local_base = env.get("XIAOJU3_TUNNEL_LOCAL_BASE") or DEFAULT_LOCAL_BASE
    try:
        local_timeout = float(env.get("XIAOJU3_TUNNEL_LOCAL_TIMEOUT") or DEFAULT_LOCAL_TIMEOUT)
    except (TypeError, ValueError):
        local_timeout = DEFAULT_LOCAL_TIMEOUT
    identity_path = env.get("XIAOJU3_TUNNEL_IDENTITY") or DEFAULT_IDENTITY

    secret_path = resolve_master_secret_path(env)
    if not secret_path:
        _log("已启用但缺 XIAOJU3_TUNNEL_SECRET（master_secret 文件路径）——不启动")
        return None
    try:
        secret = read_master_secret_file(secret_path)
    except ValueError as e:
        _log(f"secret 读取失败，不启动: {e}")
        return None
    token = derive_register_token(secret, device_id)

    ssl_ctx = None
    if url.lower().startswith("wss://"):
        cafile = resolve_cafile_path(env)
        if cafile:
            try:
                ssl_ctx = ssl.create_default_context(cafile=cafile)
                ssl_ctx.check_hostname = False   # IP 直连自签：信任锚=cafile 文件本身
            except (OSError, ssl.SSLError) as e:
                _log(f"CA 文件加载失败，不启动: {cafile} ({e!r})")
                return None
        else:
            _log("wss 未提供 XIAOJU3_TUNNEL_CAFILE——将用系统信任库校验"
                 "（自签证书会握手失败，云中继部署须提供 cafile）")
    return TunnelConfig(url, account, device_id, token, identity_path,
                        ssl_ctx, local_base, local_timeout, secret)


# ==================== 帧编解码 / 分片（纯函数，测试锚） ====================

def encode_frame(obj):
    """dict -> JSON 文本帧（UTF-8，ensure_ascii=False）。"""
    return json.dumps(obj, ensure_ascii=False)


def decode_frame(text):
    """JSON 文本帧 -> dict；非法/非对象返回 None（绝不抛——未知帧一律丢弃）。"""
    try:
        frame = json.loads(text)
    except (ValueError, TypeError):
        return None
    return frame if isinstance(frame, dict) else None


def fragment_payload(plaintext, limit=FRAGMENT_PLAIN_LIMIT):
    """明文切片（≤limit B/片）：空消息也是 1 片（seq=0, final=1）。"""
    if limit <= 0:
        raise ValueError("limit 必须为正")
    if not plaintext:
        return [b""]
    return [plaintext[i:i + limit] for i in range(0, len(plaintext), limit)]


class Reassembler(object):
    """按 mid 收片、按 seq 重组（乱序容忍）；状态机与 _dev/relay/framing.py 同构:
    ("pending",None) / ("complete",bytes) / ("duplicate",None) / ("corrupt",None)。"""

    def __init__(self):
        self._msgs = {}   # mid -> {"parts": {seq: bytes}, "final_seq": int|None}

    def feed(self, mid, seq, final, data):
        parts_map = self._msgs.setdefault(mid, {"parts": {}, "final_seq": None})
        if seq in parts_map["parts"]:
            return ("duplicate", None)
        parts_map["parts"][seq] = data
        if final:
            parts_map["final_seq"] = seq
        fseq = parts_map["final_seq"]
        if fseq is None:
            return ("pending", None)
        if all(s in parts_map["parts"] for s in range(fseq + 1)):
            assembled = b"".join(parts_map["parts"][s] for s in range(fseq + 1))
            del self._msgs[mid]
            return ("complete", assembled)
        if len(parts_map["parts"]) > fseq + 1:
            del self._msgs[mid]
            return ("corrupt", None)
        return ("pending", None)


def backoff_delay(attempt):
    """重连退避：第 attempt 次失败后 sleep = min(60, 5*2^attempt) + jitter(0~20%, ≤2s)。"""
    base = min(BACKOFF_MAX_SEC, BACKOFF_BASE_SEC * (2 ** max(0, attempt)))
    return base + random.uniform(0.0, min(2.0, base * 0.2))


# ==================== 本地桥接（op:http -> op:http_resp） ====================

def build_error_resp(rid, reason):
    """本地桥接失败帧：status=0（非 HTTP 状态码语义）+ 原因短文。id 严格回显。"""
    return {"op": "http_resp", "id": rid, "status": 0,
            "body_b64": base64.b64encode(f"tunnel-local-error: {reason}".encode("utf-8")).decode("ascii")}


async def handle_http_op(op, local_base, timeout, session, extra_headers=None):
    """op:http -> 本机 aiohttp 调用 -> op:http_resp。任何失败回落 status=0 帧（绝不抛）。
    契约校验：method 仅 GET|POST；path 必须 str 且以 "/" 开头；correlation id 原样回显。
    M2.7：所有桥接请求注入 X-XJ3-Via: relay（唯一新增头）——5003 端据此对
    中继来源只收紧不放宽（提权族/高危端点族 403、高危词挂起 HITL）。"""
    rid = op.get("id")
    if not isinstance(rid, str) or not rid:
        return build_error_resp(None, "missing id")
    method = (op.get("method") or "GET").upper()
    if method not in ("GET", "POST"):
        return build_error_resp(rid, f"unsupported method {method!r}")
    path = op.get("path")
    if not isinstance(path, str) or not path.startswith("/"):
        return build_error_resp(rid, f"bad path {path!r}")
    body_b64 = op.get("body_b64") or ""
    try:
        body = base64.b64decode(body_b64) if body_b64 else b""
    except (ValueError, TypeError):
        return build_error_resp(rid, "bad body_b64")
    url = local_base + path
    try:
        import aiohttp   # 延迟导入：工作线程/测试事件循环内装载，不进主线程 import 链
        headers = {RELAY_VIA_HEADER: RELAY_VIA_VALUE}   # M2.7：唯一新增头
        headers.update(extra_headers or {})   # [批48] 云端盖章身份 + 本机签名
        if method == "POST" and body:
            headers["Content-Type"] = "application/json"
        timeout_cfg = aiohttp.ClientTimeout(total=timeout)
        async with session.request(method, url, data=body if method == "POST" else None,
                                   headers=headers, timeout=timeout_cfg) as resp:
            status = int(resp.status)
            payload = await resp.read()
        return {"op": "http_resp", "id": rid, "status": status,
                "body_b64": base64.b64encode(payload).decode("ascii")}
    except Exception as e:   # 超时/连接拒绝/读失败 -> status=0 帧（手机端 10s 窗口内必达）
        return build_error_resp(rid, repr(e))


# 流式桥参数（对齐手机端 SSE 看门狗 30/90/190s 三档的顶档）
STREAM_SOCK_READ_SEC = 190.0
STREAM_CHUNK_BYTES = 4096


async def handle_http_op_stream(op, local_base, first_timeout, session, send_op,
                                extra_headers=None):
    """流式桥（2026-11-01 思维链逐字直出修复）：op:http -> 多帧 op:http_resp。

    旧行为（handle_http_op 保留供兼容/测试）把整个响应攒齐一帧回投——SSE
    流经隧道被拍成整块，思维链失去逐字效果（队长真机实锤）。新行为：
      首帧   {op:http_resp, id, status, stream:true, chunk_b64:"", final:false}
      数据帧 {op:http_resp, id, status, chunk_b64:<块>, final:false}（4KB/块，
             上游每 flush 一次即回投一次）
      收口帧 {op:http_resp, id, status, chunk_b64:"", final:true}
    超时：连接/首字节受 first_timeout；进入流后 sock_read=STREAM_SOCK_READ_SEC。
    send_op：异步回调（加密分片回投），失败自兜 status=0 单帧，绝不抛。"""
    rid = op.get("id")
    if not isinstance(rid, str) or not rid:
        await send_op(build_error_resp(None, "missing id"))
        return
    method = (op.get("method") or "GET").upper()
    if method not in ("GET", "POST"):
        await send_op(build_error_resp(rid, f"unsupported method {method!r}"))
        return
    path = op.get("path")
    if not isinstance(path, str) or not path.startswith("/"):
        await send_op(build_error_resp(rid, f"bad path {path!r}"))
        return
    body_b64 = op.get("body_b64") or ""
    try:
        body = base64.b64decode(body_b64) if body_b64 else b""
    except (ValueError, TypeError):
        await send_op(build_error_resp(rid, "bad body_b64"))
        return
    url = local_base + path
    try:
        import aiohttp   # 延迟导入：工作线程/测试事件循环内装载
        headers = {RELAY_VIA_HEADER: RELAY_VIA_VALUE}
        headers.update(extra_headers or {})   # [批48] 云端盖章身份 + 本机签名
        if method == "POST" and body:
            headers["Content-Type"] = "application/json"
        timeout_cfg = aiohttp.ClientTimeout(total=None,
                                            connect=first_timeout,
                                            sock_read=STREAM_SOCK_READ_SEC)
        async with session.request(method, url, data=body if method == "POST" else None,
                                   headers=headers, timeout=timeout_cfg) as resp:
            status = int(resp.status)
            await send_op({"op": "http_resp", "id": rid, "status": status,
                           "stream": True, "chunk_b64": "", "final": False})
            async for chunk in resp.content.iter_chunked(STREAM_CHUNK_BYTES):
                if chunk:
                    await send_op({"op": "http_resp", "id": rid, "status": status,
                                   "stream": True,
                                   "chunk_b64": base64.b64encode(chunk).decode("ascii"),
                                   "final": False})
            await send_op({"op": "http_resp", "id": rid, "status": status,
                           "stream": True, "chunk_b64": "", "final": True})
    except Exception as e:
        await send_op(build_error_resp(rid, repr(e)))


def dispatch_plain_payload(plaintext):
    """重组完成的明文 -> op dict；非 JSON/非 http op 返回 (None, 原因)。"""
    try:
        op = json.loads(plaintext.decode("utf-8", errors="strict"))
    except (ValueError, UnicodeDecodeError):
        return None, "payload not JSON"
    if not isinstance(op, dict):
        return None, "payload not object"
    if op.get("op") != "http":
        return None, f"unsupported op {op.get('op')!r}"
    # [批48 / M4] 客户端自报的 headers 一律不采信：隧道身份只认服务端
    # 盖章（from_identity + 签名）经本机桥接签名头落地，绝不读手机自报头。
    # 旧端/手机预留字段在此显式丢弃，防止未来有人误把它当身份来源。
    op.pop("headers", None)
    return op, ""


# ==================== 工作线程（私有 asyncio loop） ====================

def build_register_frame(account, device_id, token, device_type="PC",
                         secret=None, ttl_days=7):
    """register 帧构造（纯函数，测试锚）：含 PROTOCOL_VERSION（M2.7 三端
    同批纪律——服务器不匹配回 PROTOCOL_MISMATCH 显式文案，绝不静默）。
    S1-1 TTL（2026-11-04 老板批复 A 口径）：secret 提供（bytes，master_secret）
    且 ttl_days>0 时追加 ttl_token/ttl_exp 短时凭证字段——服务器优先校验，
    缺失/过期 fallback 长期 token（旧路径零变化，PC 端双发保底）。"""
    frame = {"type": "register", "account_id": account, "device_id": device_id,
             "device_type": device_type, "token": token,
             "protocol_version": PROTOCOL_VERSION}
    if secret:
        ttl_exp = int(time.time()) + int(ttl_days) * 86400
        frame["ttl_exp"] = ttl_exp
        frame["ttl_token"] = hashlib.sha256(
            secret + device_id.encode("utf-8")
            + str(ttl_exp).encode("ascii")).hexdigest()
    return frame


async def _client_loop(cfg, stop_event):
    """隧道主循环：连接 → 注册 → 招手应答 → 密钥拆封 → 加密桥接。
    全部异常兜在本函数（线程绝不向主进程抛出）；重连退避只在本私有循环内。"""
    import aiohttp
    from aiohttp import WSMsgType

    sk = relay_crypto.load_or_create_identity(cfg.identity_path)
    my_pk = bytes(sk.public_key)
    my_fp = fingerprint(my_pk)
    _log(f"身份就绪 fp={my_fp} identity={cfg.identity_path} "
         f"server={cfg.url} device={cfg.device_id}({cfg.account})")

    state = {"session_key": None, "peer_id": None}
    reasm = Reassembler()
    attempt = 0

    async with aiohttp.ClientSession() as sess:
        while not stop_event.is_set():
            ws = None
            try:
                connect_kwargs = {"ssl": cfg.ssl_ctx} if cfg.ssl_ctx else {}
                ws = await sess.ws_connect(cfg.ws_url, **connect_kwargs)
                send_lock = asyncio.Lock()

                async def send(payload):
                    async with send_lock:
                        await ws.send_str(encode_frame(payload))

                await send(build_register_frame(
                    cfg.account, cfg.device_id, cfg.token, device_type="PC",
                    secret=cfg.secret))   # S1-1 TTL：携带则双发短时凭证
                state["session_key"] = None   # 新连接旧会话密钥作废（对端须重走 wave/key_delivery）
                _session_down()               # 对端快照同步清（重连后由新 key_delivery 再记）
                state["peer_id"] = None
                last_rx = time.monotonic()     # 接收侧空闲计时起点（新连接重新算）
                idle_limit = idle_limit_sec()

                while not stop_event.is_set():
                    try:
                        msg = await ws.receive(timeout=RECV_SLICE_SEC)
                    except asyncio.TimeoutError:
                        if should_reconnect_idle(last_rx, time.monotonic(),
                                                 idle_limit):
                            _log(f"接收空闲超过 {idle_limit:.0f}s（半开连接或已被"
                                 f"服务端踢出路由表）——主动断开重连")
                            try:
                                await ws.close()
                            except Exception:
                                pass
                            break
                        continue
                    last_rx = time.monotonic()
                    if msg.type != WSMsgType.TEXT:
                        _log(f"连接关闭 type={msg.type} code={ws.close_code}——进入重连")
                        break
                    frame = decode_frame(msg.data)
                    if frame is None:
                        _log(f"收到非JSON帧，丢弃: {str(msg.data)[:120]!r}")
                        continue
                    mtype = frame.get("type")
                    # [批48 / M4] 记录服务端在注册/在线广播里盖章的身份
                    observe_identity_frame(frame, cfg)

                    if mtype == "register_ack":
                        attempt = 0   # 注册成功重置退避
                        _log(f"注册成功 device={cfg.device_id} fp={my_fp} "
                             f"devices_online={len(frame.get('devices_online') or [])}")
                    elif mtype == "ping":
                        await send({"type": "pong", "ts": frame.get("ts")})
                    elif mtype == "signal":
                        st = frame.get("signal_type")
                        payload = frame.get("payload") or {}
                        sender = frame.get("from")
                        if st == "wave":
                            try:
                                peer_pk = base64.b64decode(payload.get("pk", ""))
                            except (ValueError, TypeError):
                                peer_pk = b""
                            claimed_fp = payload.get("fp")
                            if len(peer_pk) != relay_crypto.KEY_BYTES:
                                _log(f"wave 公钥非法，忽略 from={sender}")
                                continue
                            if fingerprint(peer_pk) != claimed_fp:
                                _log(f"wave 指纹不符(自报={claimed_fp} 实算={fingerprint(peer_pk)})——继续但请人眼核对")
                            state["peer_id"] = sender
                            _log(f"收到招手 from={sender} 对端fp={fingerprint(peer_pk)} -> 回 wave_ack(fp={my_fp})")
                            await send({"type": "signal", "to": sender, "signal_type": "wave_ack",
                                        "payload": {"pk": base64.b64encode(my_pk).decode("ascii"),
                                                    "fp": my_fp, "accept": True}})
                        elif st == "key_delivery":
                            try:
                                sealed = base64.b64decode(payload.get("kem", ""))
                                state["session_key"] = relay_crypto.kem_decapsulate(sk, sealed)
                                _session_up(sender)   # 对端设备快照（/api/devices 用）
                                _log(f"会话密钥已拆封(SealedBox) 发起方fp={payload.get('fp')}——隧道数据面就绪")
                            except (CryptoError, ValueError, TypeError) as e:
                                state["session_key"] = None
                                _log(f"key_delivery 拆封失败(错钥/篡改)，本条丢弃: {e!r}")
                        else:
                            _log(f"未识别 signal_type={st!r}，忽略")
                    elif mtype == "relay_data":
                        sender = frame.get("from")
                        # [批48 / M4] 本帧可信身份（服务端盖章验签；旧服务端
                        # 无字段则回退缓存；失败=空串访客，绝不丢数据帧）
                        peer_ident = trusted_peer_identity(frame, cfg, sender)
                        if state["session_key"] is None:
                            _log("密文先于会话密钥到达(协议乱序)，丢弃本帧")
                            continue
                        try:
                            frag = frame_decrypt(state["session_key"],
                                                 base64.b64decode(frame.get("data", "")))
                        except (CryptoError, ValueError, TypeError):
                            _log(f"帧解密失败(篡改/错钥/截断)，丢弃 seq={frame.get('seq')!r}")
                            continue
                        status, assembled = reasm.feed(frame.get("mid", "default"),
                                                       int(frame.get("seq", 0)),
                                                       bool(frame.get("final")), frag)
                        if status == "complete":
                            asyncio.ensure_future(_on_assembled(sess, state, sender,
                                                                assembled, send_lock, ws, cfg,
                                                                peer_ident))
                    elif mtype == "delivery_failed":
                        _log(f"投递失败回执: {encode_frame(frame)[:200]}")
                    elif mtype == "error":
                        _log(f"服务器错误帧: {encode_frame(frame)[:200]}"
                             f"{'（token 被拒——检查 XIAOJU3_TUNNEL_SECRET 与服务器 secret 是否同源）' if frame.get('code') == 'AUTH_FAILED' else ''}")
                        if frame.get("code") == "PROTOCOL_MISMATCH":
                            # M2.7 三端同步纪律：显式人话，绝不静默失联。
                            # 停止重连（升级前重连无意义，防退避刷屏）——stop 语义
                            # 与正常关停一致，升级后重启进程即恢复。
                            _log("🔴 协议版本不兼容，请升级电脑端/手机端"
                                 f"（本端 protocol={PROTOCOL_VERSION}，服务器要求"
                                 f" {frame.get('server_protocol')!r}）——隧道线程停止，"
                                 "待两端同批升级后重启程序")
                            stop_event.set()
                    else:
                        _log(f"未识别帧类型 {mtype!r}，忽略")
                if ws is not None and not ws.closed:
                    try:
                        await ws.close()
                    except Exception:
                        pass
            except Exception as e:
                _log(f"连接异常: {e!r}")
                try:
                    if ws is not None and not ws.closed:
                        await ws.close()
                except Exception:
                    pass
            if stop_event.is_set():
                break
            delay = backoff_delay(attempt)
            attempt += 1
            _log(f"{delay:.1f}s 后第 {attempt} 次重连（退避 5→60s 封顶+抖动，仅本线程循环内）")
            if stop_event.wait(delay):   # 阻塞的是本私有循环（此刻无其他任务），stop 即时可见
                break
    _log("隧道线程退出")


async def _on_assembled(sess, state, sender, assembled, send_lock, ws, cfg,
                        identity=""):
    """重组完成的明文 -> op:http -> 流式桥 -> 加密分片回投。
    独立任务执行（不阻塞接收循环）；任何异常自兜（红线：绝不向主进程抛）。
    2026-11-01：切换 handle_http_op_stream（SSE 逐块回投，思维链逐字直出）。"""
    async def send_op(obj):
        """加密分片回投回调：一个完整 op 帧自动按 relay_data 分片发出。"""
        if state["session_key"] is None:
            _log("回投前会话密钥已失效（对端重连中），丢弃本帧")
            return
        mid = uuid.uuid4().hex[:12]
        plaintext = encode_frame(obj).encode("utf-8")
        frags = fragment_payload(plaintext)
        for seq, frag in enumerate(frags):
            data = base64.b64encode(frame_encrypt(state["session_key"], frag)).decode("ascii")
            async with send_lock:
                await ws.send_str(encode_frame(
                    {"type": "relay_data", "to": sender, "data": data,
                     "seq": seq, "final": seq == len(frags) - 1, "mid": mid}))
    try:
        op, why = dispatch_plain_payload(assembled)
        if op is None:
            _log(f"丢弃无法派发的载荷: {why}")
            return
        # [批48 / M4] 身份绑定请求路径的本机签名头（guard 校验后落 contextvars）
        extra_headers = build_identity_headers(
            cfg.secret, identity, op.get("path") or "")
        await handle_http_op_stream(op, cfg.local_base, cfg.local_timeout, sess,
                                    send_op, extra_headers=extra_headers)
        _log(f"op 流式桥完成 id={op.get('id')!r}")
    except Exception as e:
        _log(f"op 处理异常(已兜住): {e!r}")


def _thread_main(cfg, stop_event):
    """工作线程入口：asyncio.run 起私有循环；一切异常兜住打印（红线）。"""
    try:
        asyncio.run(_client_loop(cfg, stop_event))
    except Exception as e:
        _log(f"隧道线程私有循环异常退出(已兜住，不影响主进程): {e!r}")


# ==================== 对外入口（挂点调用） ====================

def start_background(env=None):
    """启动隧道守护线程。返回 True=线程已启动；False=未启动（缺省关/配置不全/已在跑）。
    主线程只做 env 解析与起线程，毫秒级返回（硬前置②红线）。"""
    global _THREAD
    with _LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return False
        try:
            cfg = _build_config(_load_env(env))
        except Exception as e:
            _log(f"配置解析异常，不启动: {e!r}")
            return False
        if cfg is None:
            return False
        _STOP.clear()
        _THREAD = threading.Thread(target=_thread_main, args=(cfg, _STOP),
                                   daemon=True, name="xj3-tunnel")
        _THREAD.start()
        _log(f"隧道守护线程已启动（daemon，独立 asyncio loop；本地桥接 {cfg.local_base}）")
        return True


def stop_background(timeout=10.0):
    """停止隧道线程（测试/关停用）：置 stop 事件并 join。"""
    global _THREAD
    with _LOCK:
        _STOP.set()
        t, _THREAD = _THREAD, None
    if t is not None and t.is_alive():
        t.join(timeout=timeout)
        return not t.is_alive()
    return True


def is_running():
    return _THREAD is not None and _THREAD.is_alive()


__all__ = ["start_background", "stop_background", "is_running",
           "encode_frame", "decode_frame", "fragment_payload", "Reassembler",
           "backoff_delay", "handle_http_op", "dispatch_plain_payload",
           "read_master_secret_file", "derive_register_token", "build_error_resp",
           "build_register_frame", "TunnelConfig", "FRAGMENT_PLAIN_LIMIT",
           "PROTOCOL_VERSION", "RELAY_VIA_HEADER", "RELAY_VIA_VALUE",
           "resolve_master_secret_path", "resolve_cafile_path",
           "SECRET_VAULT_SCHEME"]
