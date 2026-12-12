# -*- coding: utf-8 -*-
"""手机配对入口（0.0.6 安全骨架 · 只听 127.0.0.1）：
ThreadingHTTPServer 端口从 9099 起找空闲（占用自动顺延，实际端口经 status 暴露给界面）。
三只端点：
  GET  /pair/status   → 6 位配对码 + 剩余秒 + 已配对设备清单（码 TTL 300 秒一次性）
  POST /pair/exchange {code, device_name} → 码换长期 token（一次性消费）
  POST /pair/verify   {token} → 验 token 是否仍有效
安全口径：
  6 位码用 secrets 模块；签名/令牌密钥首启随机生成独立文件
  %LOCALAPPDATA%\\小橘3号\\pair_secret.key（0600 口径），绝不复用旧链任何 secret；
  token 只存 sha256 哈希（paired_devices.json 原子写），原文不出本模块。
零新依赖：标准库 http.server / threading / secrets / hashlib / json。
测试钩子：XJ3_QT_PAIR_OFFNET=1 时同样只听 127.0.0.1（无外联行为，本模块天生无外联）。"""
import hashlib
import json
import os
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CODE_TTL_S = 300          # 配对码有效期 300 秒（与旧实现口径一致）
PORT_HINT = 9099
PORT_SCAN_RANGE = 20      # 9099 起顺延最多 20 个端口


def _data_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "小橘3号")
    os.makedirs(d, exist_ok=True)
    return d


def _secret_path():
    return os.path.join(_data_dir(), "pair_secret.key")


def _devices_path():
    return os.path.join(_data_dir(), "paired_devices.json")


def _load_or_create_secret():
    """首启随机生成签名密钥文件（0600 口径）；已存在则原样读取。"""
    p = _secret_path()
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                s = f.read().strip()
            if s:
                return s
        except Exception:
            pass
    s = secrets.token_hex(32)
    fd = os.open(p, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    try:
        os.write(fd, s.encode("utf-8"))
    finally:
        os.close(fd)
    return s


def _load_devices():
    try:
        with open(_devices_path(), "r", encoding="utf-8") as f:
            d = json.loads(f.read().encode("utf-8").decode("utf-8"))
            return d if isinstance(d, list) else []
    except Exception:
        return []


def _save_devices(devs):
    """原子写（tmp + os.replace），避免半截 JSON。"""
    tmp = _devices_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(devs, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _devices_path())


def _token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _find_free_port(hint):
    for off in range(PORT_SCAN_RANGE):
        p = hint + off
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("127.0.0.1", p))
            s.close()
            return p
        except OSError:
            continue
    raise OSError("9099~%d 全被占用，找不到空闲端口" % (hint + PORT_SCAN_RANGE - 1))


class PairingServer:

    def __init__(self, port_hint=PORT_HINT):
        self.secret = _load_or_create_secret()
        self.devices = _load_devices()      # [{device_id,name,token_hash,paired_at}]
        self._code = None                   # {"code","device_id","exp"}
        self._lock = threading.Lock()
        self.port = _find_free_port(port_hint)
        self._httpd = ThreadingHTTPServer(("127.0.0.1", self.port), _Handler)
        self._httpd.daemon_threads = True
        self._httpd.pairing = self          # handler 反查用
        self._thread = threading.Thread(target=self._httpd.serve_forever,
                                        daemon=True, name="xj3-pairing-http")

    def start(self):
        self._thread.start()

    # ---- 状态/动作（进程内调用，UI 直接用）----
    def new_code_locked(self):
        with self._lock:
            code = "".join(secrets.choice("0123456789") for _ in range(6))
            device_id = "PHONE-" + secrets.token_hex(4).upper()
            self._code = {"code": code, "device_id": device_id,
                          "exp": int(time.time()) + CODE_TTL_S}
            return dict(self._code)

    def status(self):
        with self._lock:
            c = self._code
            if c is not None and c["exp"] < time.time():
                c = None                       # 过期码作废
            if c is None:
                # 按需出新码：面板/手机随时来问都能拿到当前有效码（TTL 内有效）
                code = "".join(secrets.choice("0123456789") for _ in range(6))
                device_id = "PHONE-" + secrets.token_hex(4).upper()
                self._code = {"code": code, "device_id": device_id,
                              "exp": int(time.time()) + CODE_TTL_S}
                c = dict(self._code)
        out = {"port": self.port, "code": c["code"],
               "expires_in": max(0, int(c["exp"] - time.time())),
               "devices": [{k: d[k] for k in ("device_id", "name", "paired_at")}
                           for d in self.devices]}
        return out

    def exchange(self, code, device_name=""):
        with self._lock:
            c = self._code
            self._code = None                 # 一次性消费（对错码都作废当次码）
        if not c or str(code or "").strip() != c["code"] or c["exp"] < time.time():
            return {"ok": False, "error": "配对码无效或已过期——请在电脑端重新生成"}
        token = secrets.token_hex(32)
        dev = {"device_id": c["device_id"],
               "name": str(device_name or "").strip()[:40] or "手机",
               "token_hash": _token_hash(token),
               "paired_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        with self._lock:
            self.devices = [d for d in self.devices
                            if d.get("device_id") != dev["device_id"]]
            self.devices.append(dev)
            _save_devices(self.devices)
        return {"ok": True, "token": token, "device_id": dev["device_id"],
                "name": dev["name"]}

    def verify(self, token):
        h = _token_hash(str(token or ""))
        with self._lock:
            for d in self.devices:
                if d.get("token_hash") == h:
                    return {"ok": True, "device_id": d.get("device_id"),
                            "name": d.get("name")}
        return {"ok": False, "error": "token 无效或已吊销"}

    def revoke(self, device_id):
        with self._lock:
            before = len(self.devices)
            self.devices = [d for d in self.devices
                            if d.get("device_id") != device_id]
            removed = before - len(self.devices)
            _save_devices(self.devices)
        return removed

    def revoke_all(self):
        with self._lock:
            n = len(self.devices)
            self.devices = []
            _save_devices(self.devices)
        return n


class _Handler(BaseHTTPRequestHandler):

    def log_message(self, *a):     # 静默：不往隐藏控制台刷访问行
        pass

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 4096:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        if self.path.rstrip("/") == "/pair/status":
            self._json(200, self.server.pairing.status())
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        b = self._body()
        if self.path.rstrip("/") == "/pair/exchange":
            r = self.server.pairing.exchange(b.get("code"),
                                             b.get("device_name"))
            self._json(200 if r.get("ok") else 403, r)
        elif self.path.rstrip("/") == "/pair/verify":
            r = self.server.pairing.verify(b.get("token"))
            self._json(200 if r.get("ok") else 403, r)
        else:
            self._json(404, {"error": "not found"})

    def do_DELETE(self):
        if self.path.startswith("/pair/devices/"):
            dev = self.path.rsplit("/", 1)[-1]
            n = self.server.pairing.revoke(dev)
            self._json(200, {"revoked": n})
        else:
            self._json(404, {"error": "not found"})


_ACTIVE = None


def start_pairing_server(port_hint=PORT_HINT):
    """启动（进程内单例）。返回 PairingServer；端口顺延与异常由调用方处理。"""
    global _ACTIVE
    if _ACTIVE is None:
        _ACTIVE = PairingServer(port_hint)
        _ACTIVE.start()
    return _ACTIVE


def get_active():
    return _ACTIVE
