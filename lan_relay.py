# -*- coding: utf-8 -*-
"""lan_relay.py — 在家直连中继（批204：电脑自己当连接站，用户零操作）。

机箱原则（AGENTS.md 铁律五）：中继作为主程序的一部分被拉起——本模块以
进程内线程跑 aiohttp WebSocket 服务端（aiohttp 已是锁定依赖，零新依赖），
不要求用户跑脚本、不依赖仓库路径（_dev/relay/server.py 是开发件，不进包）。

协议子集（与 _dev/relay/server.py、tunnel_client、mobile_app.js 三端契约
对齐的最小集）：
  C->S register {account_id, device_id, device_type, token, protocol_version,
                 [ttl_token, ttl_exp]}
  S->C register_ack {ok, account_id, device_id, devices_online, ping_interval,
                     pong_timeout, protocol_version}
  S->C presence {event: online|offline, device_id, device_type}
  C->S/S->C signal {to, signal_type, payload}（服务器补 from=发送方）
  C->S/S->C relay_data {to, data(b64密文), seq, final, mid}（同上补 from）
  C->S ping -> S->C pong
  版本不匹配 -> error PROTOCOL_MISMATCH + 关连接；token 不过 -> AUTH_FAILED。

安全：token 校验走回调（dashboard 注入 tunnel_client.derive_register_token
同口径派生），本模块不接触 master_secret 本体。TLS=自签证书（首启生成后
复用——指纹稳定，手机 TOFU 只问一次），信任边界=手机端指纹弹窗（TOFU）。
"""
import asyncio
import hashlib
import ipaddress
import json
import os
import socket
import ssl
import threading
import time

from aiohttp import web

PROTOCOL_VERSION = 1     # 三端同批：server/tunnel_client/mobile
PING_INTERVAL = 5        # 与云中继 server.py 同口径
PONG_TIMEOUT = 15


def lan_ipv4_list():
    """枚举本机局域网 IPv4（排除回环与链路本地），供证书 SAN 与二维码。"""
    out = []
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        for inf in infos:
            ip = inf[4][0]
            if ip.startswith("127.") or ip.startswith("169.254."):
                continue
            if ip not in out:
                out.append(ip)
    except OSError:
        pass
    return out


def _primary_lan_ip():
    ips = lan_ipv4_list()
    if ips:
        for ip in ips:                       # 优先 192.168.*（家用网段）
            if ip.startswith("192.168."):
                return ip
        return ips[0]
    return "127.0.0.1"


def ensure_self_signed_cert(certfile, keyfile):
    """首启生成自签证书（SAN 含 localhost/127.0.0.1/本机各网卡 IP）；已存在
    则复用——指纹稳定=手机 TOFU 只问一次。返回 False=生成失败（人话已记）。"""
    if os.path.isfile(certfile) and os.path.isfile(keyfile):
        return True
    os.makedirs(os.path.dirname(certfile), exist_ok=True)
    try:
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        import datetime

        key = ec.generate_private_key(ec.SECP256R1())
        san = [x509.DNSName("localhost"),
               x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
               x509.IPAddress(ipaddress.ip_address("::1"))]
        for ip in lan_ipv4_list():
            san.append(x509.IPAddress(ipaddress.ip_address(ip)))
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder()
                .subject_name(x509.Name([x509.NameAttribute(
                    NameOID.COMMON_NAME, "xiaoju3-lan-relay")]))
                .issuer_name(x509.Name([x509.NameAttribute(
                    NameOID.COMMON_NAME, "xiaoju3-lan-relay")]))
                .public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=3650))
                .add_extension(x509.SubjectAlternativeName(san), critical=False)
                .sign(key, hashes.SHA256()))
        with open(keyfile, "wb") as fh:
            fh.write(key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.TraditionalOpenSSL,
                serialization.NoEncryption()))
        with open(certfile, "wb") as fh:
            fh.write(cert.public_bytes(serialization.Encoding.PEM))
        return True
    except Exception as e:
        print("[lan-relay] 证书生成失败: %r" % e)
        return False


class _Device:
    __slots__ = ("ws", "account_id", "device_id", "device_type")

    def __init__(self, ws, account_id, device_id, device_type):
        self.ws = ws
        self.account_id = account_id
        self.device_id = device_id
        self.device_type = device_type


class LanRelayServer:
    """进程内中继站。线程里跑独立 asyncio loop（aiohttp TCPSite+SSL）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._thread = None
        self._loop = None
        self._runner = None
        self._ready = threading.Event()
        self._stop_evt = None
        self._port = 0
        self._error = ""
        # account_id -> {device_id: _Device}
        self._devices = {}
        self.validator = None      # callable(frame_dict) -> (ok: bool, reason: str)
        self.ping_interval = PING_INTERVAL
        self.pong_timeout = PONG_TIMEOUT

    # ---------- 对外 API（线程安全） ----------
    def start(self, port, certfile, keyfile, validator):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return True, self._error or "已在运行"
            self.validator = validator
            self._error = ""
            self._ready.clear()
            self._port = port
            ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            try:
                ssl_ctx.load_cert_chain(certfile, keyfile)
            except (OSError, ssl.SSLError) as e:
                self._error = "证书加载失败：%r" % e
                return False, self._error
            self._thread = threading.Thread(
                target=self._run, args=(port, ssl_ctx),
                daemon=True, name="xj3-lan-relay")
            self._thread.start()
            if not self._ready.wait(timeout=10.0):
                return False, self._error or "中继启动超时"
            if self._error:
                return False, self._error
            return True, ""

    def stop(self):
        with self._lock:
            thread, loop, runner = self._thread, self._loop, self._runner
            self._thread = None
            self._loop = None
            self._runner = None
            self._devices = {}
        if loop is not None and runner is not None:
            fut = asyncio.run_coroutine_threadsafe(runner.cleanup(), loop)
            try:
                fut.result(timeout=5)
            except Exception:
                pass
            loop.call_soon_threadsafe(loop.stop)
        if thread is not None and thread.is_alive():
            thread.join(timeout=5)
        return True

    def is_running(self):
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def snapshot_online(self, account_id):
        with self._lock:
            return [
                {"device_id": d.device_id, "device_type": d.device_type}
                for d in self._devices.get(account_id, {}).values()]

    def _run(self, port, ssl_ctx):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop

        async def _main():
            app = web.Application()
            app.router.add_get("/{tail:.*}", self._ws_handler)
            runner = web.AppRunner(app)
            self._runner = runner
            await runner.setup()
            site = web.TCPSite(runner, "0.0.0.0", port, ssl_context=ssl_ctx)
            await site.start()
            self._ready.set()
            await asyncio.Event().wait()   # 挂起至 stop()

        try:
            loop.run_until_complete(_main())
        except Exception as e:
            self._error = "中继启动失败（端口被占？%r）" % e
            self._ready.set()
        finally:
            try:
                loop.close()
            except Exception:
                pass

    # ---------- 协议 ----------
    async def _ws_handler(self, request):
        ws = web.WebSocketResponse(heartbeat=self.pong_timeout)
        await ws.prepare(request)
        me = None
        try:
            async for msg in ws:
                if msg.type != aiohttp_msg_text():
                    continue
                frame = _decode(msg.data)
                if frame is None:
                    continue
                mtype = frame.get("type")
                if mtype == "ping":
                    await ws.send_json({"type": "pong", "ts": frame.get("ts")})
                    continue
                if me is None:
                    me = await self._handle_register(ws, frame)
                    if me is None:
                        break     # 注册被拒（已发 error 并关连接）
                    continue
                await self._handle_traffic(me, frame)
        finally:
            if me is not None:
                self._remove_device(me)
        return ws

    async def _handle_register(self, ws, frame):
        proto = frame.get("protocol_version")
        if proto != PROTOCOL_VERSION:
            try:
                await ws.send_json({"type": "error", "code": "PROTOCOL_MISMATCH",
                                    "message": "版本不兼容，请升级电脑端/手机端"
                                               "（server protocol=%d）" % PROTOCOL_VERSION})
                await ws.close()
            except Exception:
                pass
            return None
        account_id = str(frame.get("account_id") or "xiaoju")
        device_id = str(frame.get("device_id") or "")
        if not device_id:
            await _reject(ws, "AUTH_FAILED", "缺 device_id")
            return None
        ok, reason = (self.validator(frame) if self.validator else (True, ""))
        if not ok:
            await _reject(ws, "AUTH_FAILED", reason or "token 校验失败")
            return None
        dev = _Device(ws, account_id, device_id,
                      str(frame.get("device_type") or "Phone"))
        with self._lock:
            self._devices.setdefault(account_id, {})[device_id] = dev
        others = [d for d in self.snapshot_online(account_id)
                  if d["device_id"] != device_id]
        await ws.send_json({"type": "register_ack", "ok": True,
                            "account_id": account_id, "device_id": device_id,
                            "devices_online": others,
                            "ping_interval": self.ping_interval,
                            "pong_timeout": self.pong_timeout,
                            "protocol_version": PROTOCOL_VERSION})
        await self._broadcast_presence(account_id, dev, True)
        return dev

    async def _handle_traffic(self, sender, frame):
        mtype = frame.get("type")
        if mtype not in ("signal", "relay_data"):
            return                      # 未知帧丢弃（server 同口径，绝不抛）
        target_id = str(frame.get("to") or "")
        with self._lock:
            target = self._devices.get(sender.account_id, {}).get(target_id)
        if target is None:
            try:
                await sender.ws.send_json({"type": "delivery_failed",
                                           "to": target_id})
            except Exception:
                pass
            return
        out = dict(frame)
        out.setdefault("from", sender.device_id)
        try:
            await target.ws.send_json(out)
        except Exception:
            pass                        # 对端断开由各自 finally 清场

    async def _broadcast_presence(self, account_id, dev, online):
        frame = {"type": "presence",
                 "event": "online" if online else "offline",
                 "device_id": dev.device_id, "device_type": dev.device_type}
        with self._lock:
            peers = [d for d in self._devices.get(account_id, {}).values()
                     if d.device_id != dev.device_id]
        for peer in peers:
            try:
                await peer.ws.send_json(frame)
            except Exception:
                pass

    def _remove_device(self, dev):
        with self._lock:
            bucket = self._devices.get(dev.account_id) or {}
            if bucket.get(dev.device_id) is dev:
                del bucket[dev.device_id]
            if not bucket:
                self._devices.pop(dev.account_id, None)
        # 本函数只在中继 loop 线程（ws handler finally）里被调——直接排任务
        asyncio.ensure_future(
            self._broadcast_presence(dev.account_id, dev, False))


def aiohttp_msg_text():
    from aiohttp import WSMsgType
    return WSMsgType.TEXT


def _decode(text):
    try:
        frame = json.loads(text)
    except (ValueError, TypeError):
        return None
    return frame if isinstance(frame, dict) else None


async def _reject(ws, code, message):
    try:
        await ws.send_json({"type": "error", "code": code, "message": message})
        await ws.close()
    except Exception:
        pass


# ---- 进程级单例（dashboard 经以下三个函数操作，从不直接摸类内状态） ----
_SERVER = LanRelayServer()


def start_lan_relay(port, certfile, keyfile, validator):
    """起中继。返回 (ok, reason)。cert 缺失会先尝试生成（失败=False）。"""
    if not ensure_self_signed_cert(certfile, keyfile):
        return False, "自签证书生成失败（cryptography 库异常，见日志）"
    return _SERVER.start(port, certfile, keyfile, validator)


def stop_lan_relay():
    return _SERVER.stop()


def lan_relay_running():
    return _SERVER.is_running()


def lan_relay_online(account_id):
    return _SERVER.snapshot_online(account_id)


def lan_relay_primary_ip():
    return _primary_lan_ip()
