#!/usr/bin/env python3
"""M2 任务① PC 隧道守护客户端测试（2026-11-01）——全部离线可跑，零外网依赖。

锚清单（M2 任务①实施令原文对照）:
  A1 帧编解码往返        —— encode_frame/decode_frame 对 register/signal/relay_data/op 四族帧往返；非法输入返 None 不抛
  A2 op 超时             —— 本地 5003 mock 慢端点 + 0.5s 超时 -> status=0 本地失败帧（id 严格回显，2s 内返回）
  A3 op 契约校验         —— 非 GET/POST 方法 / 非 "/" 开头 path / 坏 body_b64 / 缺 id -> status=0 帧不抛
  A4 桥接往返(mock 5003) —— threading http.server 模拟 5003 + 进程内 FakeRelay(手机+中继) WSS 全握手
                            （register(token)/ping-pong/wave/wave_ack/key_delivery/relay_data 加密分片往返）
                            GET/POST/30KB 大响应(≥3 片分片重组) 三 op 全部 id 严格匹配
  A5 线程隔离锚          —— start_background 指向死端口：主线程 1s 内返回 + 线程活着(退避重连中)
                            + 同窗口 mock 5003 请求不受影响 + stop_background 可停
  A6 crypto 向量对齐     —— relay_crypto dem_encrypt/dem_decrypt/kem_decapsulate 与 js-spike
                            （libsodium.js 互操作向量，_dev/relay/js-spike/vectors.json）逐字节一致；
                            向量同时内嵌本文件（_dev 为 git 外目录，fresh clone 不依赖）
  A7 分片/重组往返       —— 0B/1B/恰12KB/12KB+1/~30KB 边界片数；乱序容忍；重复片幂等
  A8 退避序列            —— 5s→10s→20s→40s→60s 封顶 + 抖动界内（采样断言）
  A9 token 派生口径      —— SHA256(secret||device_id) 与 _dev/relay/auth.py:63 公式钉死；secret 文件读写/坏文件
  A10 缺省关门           —— 无 XIAOJU3_TUNNEL_ENABLED -> start_background 返回 False 且零线程
  A11 身份持久化         —— relay_crypto 身份 JSON 重载指纹稳定
  A12 帧加密往返/防篡改  —— 多尺寸往返+空帧+12KB 边界；篡改/错钥必抛 CryptoError
"""
import asyncio
import base64
import hashlib
import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from nacl.public import PrivateKey

import relay_crypto
import tunnel_client
from relay_crypto import (CryptoError, KEY_BYTES, NONCE_BYTES, TAG_BYTES,
                          fingerprint, frame_decrypt, frame_encrypt)

# ==================== js-spike 跨语言向量（A6） ====================
# 来源：_dev/relay/js-spike/vectors.json（git 外；此处内嵌保 fresh clone 可跑，
# dev 机存在原文件时额外全量加载复核——见 test_js_spike_vectors_full_file）
XCHACHA_VECTORS = [
    {"key": "0101010101010101010101010101010101010101010101010101010101010101",
     "nonce": "000000000000000000000000000000000000000000000001",
     "aad": "",
     "plaintext": "e5b08fe6a99845324545e6b58be8af95e59091e9878f2d73686f7274",
     "ciphertext": "ab3704bf1e7b15b3ab38a353e7a5a4faebce5c24f36c21a0f1d3f5c551f891708e3949f4b0ec21c8891e3ee7"},
    {"key": "0101010101010101010101010101010101010101010101010101010101010101",
     "nonce": "000000000000000000000000000000000000000000000003",
     "aad": "726f7574652d6865616465722d7631",
     "plaintext": "6161642d636173652d726f7574652d686561646572",
     "ciphertext": "7c5fed74af528ef6833e1f8a1266a6eea45e3455ff6887764b3175bd16edb1a67a9771f2f8"},
]
# 大向量（816B 明文）单独内嵌（_dev 原文件全量复核时一并覆盖）
XCHACHA_LARGE = {
    "key": "0101010101010101010101010101010101010101010101010101010101010101",
    "nonce": "000000000000000000000000000000000000000000000002",
    "aad": "",
    "plaintext": "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f202122232425262728292a2b2c2d2e2f303132333435363738393a3b3c3d3e3f404142434445464748494a4b4c4d4e4f505152535455565758595a5b5c5d5e5f606162636465666768696a6b6c6d6e6f707172737475767778797a7b7c7d7e7f808182838485868788898a8b8c8d8e8f909192939495969798999a9b9c9d9e9fa0a1a2a3a4a5a6a7a8a9aaabacadaeafb0b1b2b3b4b5b6b7b8b9babbbcbdbebfc0c1c2c3c4c5c6c7c8c9cacbcccdcecfd0d1d2d3d4d5d6d7d8d9dadbdcdddedfe0e1e2e3e4e5e6e7e8e9eaebecedeeeff0f1f2f3f4f5f6f7f8f9fafbfcfdfeff000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f202122232425262728292a2b2c2d2e2f303132333435363738393a3b3c3d3e3f404142434445464748494a4b4c4d4e4f505152535455565758595a5b5c5d5e5f606162636465666768696a6b6c6d6e6f707172737475767778797a7b7c7d7e7f808182838485868788898a8b8c8d8e8f909192939495969798999a9b9c9d9e9fa0a1a2a3a4a5a6a7a8a9aaabacadaeafb0b1b2b3b4b5b6b7b8b9babbbcbdbebfc0c1c2c3c4c5c6c7c8c9cacbcccdcecfd0d1d2d3d4d5d6d7d8d9dadbdcdddedfe0e1e2e3e4e5e6e7e8e9eaebecedeeeff0f1f2f3f4f5f6f7f8f9fafbfcfdfeff000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f202122232425262728292a2b2c2d2e2f303132333435363738393a3b3c3d3e3f404142434445464748494a4b4c4d4e4f505152535455565758595a5b5c5d5e5f606162636465666768696a6b6c6d6e6f707172737475767778797a7b7c7d7e7f808182838485868788898a8b8c8d8e8f909192939495969798999a9b9c9d9e9fa0a1a2a3a4a5a6a7a8a9aaabacadaeafb0b1b2b3b4b5b6b7b8b9babbbcbdbebfc0c1c2c3c4c5c6c7c8c9cacbcccdcecfd0d1d2d3d4d5d6d7d8d9dadbdcdddedfe0e1e2e3e4e5e6e7e8e9eaebecedeeeff0f1f2f3f4f5f6f7f8f9fafbfcfdfeff000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f202122232425262728292a2b2c2d2e2f303132333435363738393a3b3c3d3e3f404142434445464748494a4b4c4d4e4f505152535455565758595a5b5c5d5e5f606162636465666768696a6b6c6d6e6f707172737475767778797a7b7c7d7e7f808182838485868788898a8b8c8d8e8f909192939495969798999a9b9c9d9e9fa0a1a2a3a4a5a6a7a8a9aaabacadaeafb0b1b2b3b4b5b6b7b8b9babbbcbdbebfc0c1c2c3c4c5c6c7c8c9cacbcccdcecfd0d1d2d3d4d5d6d7d8d9dadbdcdddedfe0e1e2e3e4e5e6e7e8e9eaebecedeeeff0f1f2f3f4f5f6f7f8f9fafbfcfdfeff",
    "ciphertext": "de62bd4543950262ff560b22802aba742beea2be6e0c3a2d1acc133824d067d8b83c5fe599caa08a47df6dcaad1148be2d44c26d0beb28b085fbfa94003d5c69240d7d7e0c9b0afa9e77bd2a91c519cdb4ea9e9b250b7b83855b5122bc1f1576c00f6ebdcf448c3fabc96230855452cb9e3d57a3a1f55b85e61c743ac125a7a698425dbff6569fcc436d9182534e0f46faaf937279dc736c6c9086573235b4798fba3fa6a099ab339668306490212d48a765ec6e722e80bc162cdb0f75fbcaab844c0473625ce9109e5dd3bf4a53c8ce7cfdd72aa046d840a2aa7e7a4d1847cb56cf83f7b8058322e183db94fc335a2bc28ebe52d845e83fe7fd3a53a5e44cc8ef1d28b8e88310a4c7bcb23c76c9f362a73891357e59f45a56bd653b3cf887a8c602dd36bb3b4bb08fd12bfc6421fdb9c7b90dcf5f6036e7e85eb51086dac783e23d5e3406a1bb9c20c6a975d52a6b7cbc3f42c8c76c8f0177f3cce4c1674b0517d70d535638dd3a84b3f0f3d907fd05780e3db2987fca4e7fe0271ec68a3cba719c2dd0cdb2dac2bfc7e74ac299c55bd3613bad203df4fc24f46762a00791c3b62777ed60371f9726d071c76324fa93d7ff4355ae432269604b29c9217dafda53a5885753e9fbbf0f652e5b8628c2a8199afb978bdfa5f56f2e65d6719c9d08de16e68abf9357d97cc41e1c39d15c04314004ac55410ce3209274f77e7bbb4589ebf2804a283993d4663967fcbafd4235cd7e8f620afd20333d36080e5804cafceeaa4f579ee43816efe58dbd3cefb9be58f993ac0741ab3ab77dab7f9ede2166cdc813e4424ab8ee99900fa79de34df970fbfcfdbf80c6c00c03d240d83af5a91ff5ac5222ad9e27ef85705aa5076fb9c139a481c2451037aa8fbee4e77a963d468e0e02decb51d1104fa1b3ab113790ac76d0848c67d0c61dcbf18aaa7d247ec48d0cfe24170e44630733de5aeb8266fce9dd7161456dd67597343a104282319cc33e47767a546d4ae32b3404397fb248f8029df6ecd62f819c2c9369afb9a7dea09529f5a841b9cb330ded22b91808b36cdaae5e9cd04b61139b4c3e435e48f1d8b9c161b09d3a9f07122bd9dcac250348d701a11308cd9aba8db1afe946d4d881919e04ebe5e55525ada341ec147e55346d2b54fade6aa7fa9fdf6367e8e82edce3a2b8f5ce55682146dc740cfa66c09052958acac2b061e06740376f9a66cc3cc2ba9081926279d15d71770cb4d2f70973a57c675ed99069076ff596083140fa97850d25ad8a825f04658f4675078991e9d43f619fcde134249edc98637821911bc5b144dd89b8e37d975fb39db0062a93812213f702c61fdd90358214925522022013c8c7ef98da840e1414ed2daba9512b25a598ba9bf2b62b1a7ce22b0d8bef7512bdcf4c2c01204b6927e4a6aa8d7edd3c65fa8c498705b8744241d9f36d31547da139206d18aa4a95ae67",
}
SEALED_BOX_VECTOR = {
    "sk": "0202020202020202020202020202020202020202020202020202020202020202",
    "pk": "ce8d3ad1ccb633ec7b70c17814a5c76ecd029685050d344745ba05870e587d59",
    "session_key": "9187eeffc9ba1d785c9cbfd61207b1f56d21ae2a6dace284e13def1c8198f27a",
    "sealed": "339fe6db181813d656342370bd4d0ed8caa8ca844bb22231c0dfa6bc15fbc942c247f7199cda8a296c740256c37ac95e9088f3962aced429bfe1e23170a3b6bf9ba814a134a44b349bf8f0ece20f01ec",
}
_DEV_VECTORS_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                 "_dev", "relay", "js-spike", "vectors.json")


# ==================== mock 5003（threading http.server，A2/A4/A5） ====================

class _Mock5003Handler(BaseHTTPRequestHandler):
    """模拟 dashboard 后端：/api/ping /api/echo /api/big(30KB) /api/slow(睡 3s)。"""

    def log_message(self, *args):   # 静默（测试输出不刷屏）
        pass

    def _send(self, status, body):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/api/ping"):
            self._send(200, b"pong-ok")
        elif self.path.startswith("/api/big"):
            self._send(200, b"B" * 30000)   # 30KB 响应 -> 手机侧 ≥3 片分片重组
        elif self.path.startswith("/api/slow"):
            time.sleep(3.0)
            self._send(200, b"too-late")
        else:
            self._send(404, b'{"error":"not found"}')

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        if self.path.startswith("/api/echo"):
            self._send(200, body)   # 原样回显（桥接 POST 往返断言用）
        else:
            self._send(404, b'{"error":"not found"}')


class Mock5003:
    """threading 起 http.server 模拟本机 5003（实施令原文：mock 本地 5003）。"""

    def __init__(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Mock5003Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True,
                                       name="mock-5003")

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}"

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


# ==================== FakeRelay（进程内手机+中继，A4） ====================

class FakeRelay:
    """进程内 aiohttp WSS 服务器，同时扮演：信令中继（register_ack/ping/投递）
    + 手机发起方（wave -> 收 wave_ack -> key_delivery -> 加密 op:http ->
    收加密 op:http_resp 重组解密校验）。离线全握手——零外网依赖。"""

    def __init__(self, secret_bytes, pc_device_id="PC-T1", phone_device_id="P-T1",
                 account="acc-t1", local_base="http://127.0.0.1:5003"):
        self.secret = secret_bytes
        self.pc_device_id = pc_device_id
        self.phone_device_id = phone_device_id
        self.account = account
        self.local_base = local_base
        self.port = None
        self.port_ready = threading.Event()
        self.done = threading.Event()
        self.ok = False
        self.fail_reason = ""
        self.register_frame = None
        self.pong_seen = False
        self.responses = {}

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="fake-relay").start()
        if not self.port_ready.wait(10):
            raise RuntimeError("FakeRelay 端口就绪超时")
        return self

    def _run(self):
        try:
            asyncio.run(self._serve())
        except Exception as e:
            self.fail_reason = f"FakeRelay 服务异常: {e!r}"
            self.done.set()

    async def _serve(self):
        from aiohttp import web
        app = web.Application()
        app.router.add_get("/ws", self._ws_handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        self.port = runner.addresses[0][1]
        self.port_ready.set()
        # 会话完成或 40s 硬超时后关站
        for _ in range(200):
            if self.done.is_set():
                break
            await asyncio.sleep(0.2)
        await runner.cleanup()

    async def _recv_json(self, ws, match, timeout=6.0):
        """收帧直到 match 命中；pong/不匹配帧跳过；超时返 None。"""
        from aiohttp import WSMsgType
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                msg = await ws.receive(timeout=max(0.1, deadline - time.monotonic()))
            except asyncio.TimeoutError:
                return None
            if msg.type != WSMsgType.TEXT:
                return None
            frame = tunnel_client.decode_frame(msg.data)
            if frame is None:
                continue
            if frame.get("type") == "pong":
                self.pong_seen = True
            if match(frame):
                return frame
        return None

    async def _ws_handler(self, request):
        from aiohttp import web
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        try:
            await self._session(ws)
        except Exception as e:
            self.fail_reason = self.fail_reason or f"FakeRelay 会话异常: {e!r}"
        finally:
            self.done.set()
            try:
                await ws.close()
            except Exception:
                pass
        return ws

    async def _session(self, ws):
        # 1) register（首帧，token 必须与 auth 口径一致）
        reg = await self._recv_json(ws, lambda f: f.get("type") == "register")
        if reg is None:
            self.fail_reason = "未收到 register 帧"
            return
        self.register_frame = reg
        expected_token = tunnel_client.derive_register_token(self.secret, self.pc_device_id)
        if reg.get("token") != expected_token:
            self.fail_reason = f"token 不符: {reg.get('token')!r}"
            return
        if reg.get("device_type") != "PC" or reg.get("device_id") != self.pc_device_id \
                or reg.get("account_id") != self.account:
            self.fail_reason = f"register 字段不符: {reg!r}"
            return
        await ws.send_str(tunnel_client.encode_frame({
            "type": "register_ack", "ok": True, "account_id": self.account,
            "device_id": self.pc_device_id,
            "devices_online": [{"device_id": self.phone_device_id, "device_type": "Phone"}],
            "ping_interval": 5, "pong_timeout": 15}))
        # 2) ping -> 客户端须回 pong
        await ws.send_str(tunnel_client.encode_frame({"type": "ping", "ts": time.time()}))
        # 3) wave（手机发起方招手）
        phone_sk = PrivateKey.generate()
        phone_pk = bytes(phone_sk.public_key)
        phone_fp = fingerprint(phone_pk)
        await ws.send_str(tunnel_client.encode_frame({
            "type": "signal", "from": self.phone_device_id, "to": self.pc_device_id,
            "signal_type": "wave",
            "payload": {"pk": base64.b64encode(phone_pk).decode("ascii"),
                        "fp": phone_fp, "hello": "M2 test wave"}}))
        # 4) 收 wave_ack（须附 PC 静态公钥，指纹自洽）
        ack = await self._recv_json(
            ws, lambda f: f.get("type") == "signal" and f.get("signal_type") == "wave_ack")
        if ack is None:
            self.fail_reason = "未收到 wave_ack"
            return
        payload = ack.get("payload") or {}
        try:
            pc_pk = base64.b64decode(payload.get("pk", ""))
        except (ValueError, TypeError):
            pc_pk = b""
        if len(pc_pk) != KEY_BYTES:
            self.fail_reason = f"wave_ack 公钥非法({len(pc_pk)}B)"
            return
        if fingerprint(pc_pk) != payload.get("fp"):
            self.fail_reason = "wave_ack 指纹不自洽"
            return
        # 5) key_delivery（SealedBox 封会话密钥给 PC）
        skey = relay_crypto.new_session_key()
        sealed = relay_crypto.kem_encapsulate(pc_pk, skey)
        await ws.send_str(tunnel_client.encode_frame({
            "type": "signal", "from": self.phone_device_id, "to": self.pc_device_id,
            "signal_type": "key_delivery",
            "payload": {"kem": base64.b64encode(sealed).decode("ascii"), "fp": phone_fp}}))
        # 6) 三个 op（GET / POST / 30KB 大响应），加密分片投递
        post_body = json.dumps({"hello": "隧道桥接", "n": 42}, ensure_ascii=False).encode("utf-8")
        ops = [
            {"op": "http", "id": "req-1", "method": "GET", "path": "/api/ping", "body_b64": ""},
            {"op": "http", "id": "req-2", "method": "POST", "path": "/api/echo",
             "body_b64": base64.b64encode(post_body).decode("ascii")},
            {"op": "http", "id": "req-3", "method": "GET", "path": "/api/big", "body_b64": ""},
        ]
        for i, op in enumerate(ops):
            pt = tunnel_client.encode_frame(op).encode("utf-8")
            frags = tunnel_client.fragment_payload(pt)
            for seq, frag in enumerate(frags):
                await ws.send_str(tunnel_client.encode_frame({
                    "type": "relay_data", "from": self.phone_device_id, "to": self.pc_device_id,
                    "data": base64.b64encode(frame_encrypt(skey, frag)).decode("ascii"),
                    "seq": seq, "final": seq == len(frags) - 1, "mid": f"m{i}"}))
        # 7) 收 op:http_resp（加密回投，重组解密，correlation=id 严格匹配）
        from aiohttp import WSMsgType
        reasm = tunnel_client.Reassembler()
        deadline = time.monotonic() + 25
        while len([r for r in self.responses.values() if "_chunks" not in r]) < len(ops) and time.monotonic() < deadline:
            try:
                msg = await ws.receive(timeout=2.0)
            except asyncio.TimeoutError:
                continue
            if msg.type != WSMsgType.TEXT:
                break
            f = tunnel_client.decode_frame(msg.data)
            if not f or f.get("type") != "relay_data":
                continue
            # 客户端出站帧按契约只带 to——from 由中继服务器加盖（server.py 盲转发口径）
            if f.get("to") != self.phone_device_id:
                self.fail_reason = f"relay_data 路由目标不符: to={f.get('to')!r}"
                return
            frag = frame_decrypt(skey, base64.b64decode(f.get("data", "")))
            status, assembled = reasm.feed(f.get("mid"), int(f.get("seq", 0)),
                                           bool(f.get("final")), frag)
            if status == "complete":
                resp = json.loads(assembled.decode("utf-8"))
                # 流式帧序列（2026-11-01 桥升级）：同 id 多帧按 chunk 聚合，
                # final 帧到齐才视为完整响应（旧单帧无 stream 标记直接收）
                rid = resp.get("id")
                if resp.get("stream"):
                    acc = self.responses.get(rid)
                    if acc is None:
                        acc = {"op": "http_resp", "id": rid,
                               "status": resp.get("status"), "_chunks": []}
                        self.responses[rid] = acc
                    if resp.get("chunk_b64"):
                        acc["_chunks"].append(resp["chunk_b64"])
                    if resp.get("final"):
                        raw = b"".join(base64.b64decode(c) for c in acc.pop("_chunks"))
                        acc["body_b64"] = base64.b64encode(raw).decode("ascii")
                else:
                    self.responses[rid] = resp
        # 8) 校验三响应
        r1, r2, r3 = (self.responses.get(k) for k in ("req-1", "req-2", "req-3"))
        checks = []
        checks.append(("req-1 到达", r1 is not None))
        checks.append(("req-2 到达", r2 is not None))
        checks.append(("req-3 到达", r3 is not None))
        if r1:
            checks.append(("req-1 status=200", r1.get("status") == 200))
            checks.append(("req-1 body", base64.b64decode(r1.get("body_b64", "")) == b"pong-ok"))
            checks.append(("req-1 op 名", r1.get("op") == "http_resp"))
        if r2:
            checks.append(("req-2 status=200", r2.get("status") == 200))
            checks.append(("req-2 body 回显", base64.b64decode(r2.get("body_b64", "")) == post_body))
        if r3:
            checks.append(("req-3 status=200", r3.get("status") == 200))
            checks.append(("req-3 body 30KB", len(base64.b64decode(r3.get("body_b64", ""))) == 30000))
        self.ok = all(ok for _, ok in checks) and not self.fail_reason
        if not self.ok:
            self.fail_reason = self.fail_reason or "; ".join(n for n, ok in checks if not ok)


# ==================== 夹具 ====================

@pytest.fixture
def mock_5003():
    srv = Mock5003().start()
    yield srv
    srv.stop()


@pytest.fixture
def stop_tunnel_after():
    yield
    tunnel_client.stop_background(timeout=12)


def _write_secret(tmp_path):
    import secrets as _secrets
    path = tmp_path / "secret.key"
    path.write_text(_secrets.token_hex(32), encoding="ascii")
    return str(path), None


def _tunnel_env(tmp_path, url, local_base, extra=None):
    """构造一份完整 Hermetic env（_load_env(env) 不合并 os.environ）。"""
    secret_path, _ = _write_secret(tmp_path)
    env = {
        "XIAOJU3_TUNNEL_ENABLED": "1",
        "XIAOJU3_TUNNEL_URL": url,
        "XIAOJU3_TUNNEL_SECRET": secret_path,
        "XIAOJU3_TUNNEL_ACCOUNT": "acc-t1",
        "XIAOJU3_TUNNEL_DEVICE_ID": "PC-T1",
        "XIAOJU3_TUNNEL_IDENTITY": str(tmp_path / "identity.json"),
        "XIAOJU3_TUNNEL_LOCAL_BASE": local_base,
        "XIAOJU3_TUNNEL_LOCAL_TIMEOUT": "8",
    }
    env.update(extra or {})
    return env


# ==================== A6 crypto 向量与 js-spike 对齐 ====================

def test_js_spike_xchacha_vectors():
    for v in XCHACHA_VECTORS + [XCHACHA_LARGE]:
        key, nonce = bytes.fromhex(v["key"]), bytes.fromhex(v["nonce"])
        aad = bytes.fromhex(v["aad"]) if v["aad"] else None
        pt, ct = bytes.fromhex(v["plaintext"]), bytes.fromhex(v["ciphertext"])
        assert relay_crypto.dem_encrypt(key, nonce, pt, aad) == ct, \
            f"加密与 js 向量不一致 nonce={v['nonce'][:8]}…"
        assert relay_crypto.dem_decrypt(key, nonce, ct, aad) == pt


def test_js_spike_sealed_box_vector():
    sk = PrivateKey(bytes.fromhex(SEALED_BOX_VECTOR["sk"]))
    assert bytes(sk.public_key) == bytes.fromhex(SEALED_BOX_VECTOR["pk"]), "sk/pk 向量不自洽"
    session_key = relay_crypto.kem_decapsulate(sk, bytes.fromhex(SEALED_BOX_VECTOR["sealed"]))
    assert session_key == bytes.fromhex(SEALED_BOX_VECTOR["session_key"]), \
        "SealedBox 拆封与 js 向量不一致"


def test_js_spike_vectors_match_dev_file_when_present():
    """dev 机存在 _dev 原文件时全量复核（fresh clone 无 _dev 则跳过——内嵌向量已覆盖）。"""
    if not os.path.exists(_DEV_VECTORS_PATH):
        pytest.skip("_dev/relay/js-spike/vectors.json 不存在（git 外目录，fresh clone 预期）")
    with open(_DEV_VECTORS_PATH, encoding="utf-8") as f:
        doc = json.load(f)
    embedded = {v["nonce"]: v for v in XCHACHA_VECTORS}
    embedded[XCHACHA_LARGE["nonce"]] = XCHACHA_LARGE
    for v in doc["xchacha"]:   # 原文件全部向量（含未内嵌的）逐字节跑通
        key, nonce = bytes.fromhex(v["key"]), bytes.fromhex(v["nonce"])
        aad = bytes.fromhex(v["aad"]) if v["aad"] else None
        assert relay_crypto.dem_encrypt(key, nonce, bytes.fromhex(v["plaintext"]), aad) \
            == bytes.fromhex(v["ciphertext"])
        if v["nonce"] in embedded:   # 内嵌副本与原文件防漂移
            assert embedded[v["nonce"]]["ciphertext"] == v["ciphertext"]
    sb = doc["sealed_box"]
    assert sb["ciphertext"] == SEALED_BOX_VECTOR["sealed"]
    assert sb["plaintext_session_key"] == SEALED_BOX_VECTOR["session_key"]


# ==================== A12 帧加密往返/防篡改（生产 relay_crypto 面） ====================

def test_frame_encrypt_roundtrip_tamper_wrongkey():
    key = relay_crypto.new_session_key()
    for n in (0, 1, 100, 12 * 1024):   # 含空帧与 12KB 分片边界
        pt = os.urandom(n)
        frame = frame_encrypt(key, pt)
        assert frame_decrypt(key, frame) == pt
        assert len(frame) == n + NONCE_BYTES + TAG_BYTES
    broken = bytearray(frame_encrypt(key, b"tamper-me"))
    broken[len(broken) // 2] ^= 0x01
    with pytest.raises(CryptoError):
        frame_decrypt(key, bytes(broken))
    with pytest.raises(CryptoError):
        frame_decrypt(relay_crypto.new_session_key(), frame_encrypt(key, b"x"))
    with pytest.raises(CryptoError):
        frame_decrypt(key, b"short")


# ==================== A11 身份持久化 ====================

def test_identity_persistence_fp_stable(tmp_path):
    path = str(tmp_path / "id.json")
    sk1 = relay_crypto.load_or_create_identity(path)
    sk2 = relay_crypto.load_or_create_identity(path)
    assert bytes(sk1) == bytes(sk2)
    fp1, fp2 = fingerprint(bytes(sk1.public_key)), fingerprint(bytes(sk2.public_key))
    assert fp1 == fp2 and len(fp1) == 8
    # 批T11：文件改为 DPAPI 加密态——不再断言明文 JSON 字段，改为断言
    # 「加密态前缀 + 文件内无私钥明文」，持久性语义由上面双加载同指纹承载。
    with open(path, encoding="ascii") as f:
        raw = f.read()
    assert raw.startswith(relay_crypto._DPAPI_MARKER)
    assert "private_key" not in raw


# ==================== A1 帧编解码往返 ====================

def test_frame_codec_roundtrip():
    frames = [
        {"type": "register", "account_id": "acc-001", "device_id": "PC-S001",
         "device_type": "PC", "token": "a" * 64},
        {"type": "signal", "to": "P-001", "signal_type": "wave",
         "payload": {"pk": "AQID", "fp": "abcd1234", "hello": "中文招手"}},
        {"type": "relay_data", "to": "PC-S001", "data": base64.b64encode(os.urandom(48)).decode(),
         "seq": 0, "final": True, "mid": "m-1"},
        {"op": "http", "id": "req-9", "method": "POST", "path": "/api/x?y=1",
         "body_b64": base64.b64encode(b'{"k":1}').decode()},
        {"op": "http_resp", "id": "req-9", "status": 200, "body_b64": ""},
    ]
    for f in frames:
        assert tunnel_client.decode_frame(tunnel_client.encode_frame(f)) == f
    # 非法输入一律 None，绝不抛
    for bad in ("", "not json", "[1,2]", "null", "42", '"str"'):
        assert tunnel_client.decode_frame(bad) is None


# ==================== A7 分片/重组 ====================

def test_fragment_reassemble_roundtrip_and_edges():
    f12k = tunnel_client.FRAGMENT_PLAIN_LIMIT
    assert f12k == 12 * 1024, "契约阈值：>12KB 按 relay_data 分片规则处理"
    cases = [(b"", 1), (b"x", 1), (os.urandom(f12k), 1),
             (os.urandom(f12k + 1), 2), (os.urandom(30000), 3)]
    for pt, want_frags in cases:
        frags = tunnel_client.fragment_payload(pt)
        assert len(frags) == want_frags, f"{len(pt)}B 应 {want_frags} 片实得 {len(frags)}"
        reasm = tunnel_client.Reassembler()
        status = None
        for seq, frag in enumerate(frags):
            status, assembled = reasm.feed("m", seq, seq == len(frags) - 1, frag)
        assert (status, assembled) == ("complete", pt)
    # 乱序容忍（final 先到，空洞补齐后 complete）
    reasm = tunnel_client.Reassembler()
    assert reasm.feed("n", 1, True, b"BC")[0] == "pending"
    assert reasm.feed("n", 0, False, b"A") == ("complete", b"ABC")
    # 重复片幂等（语义=同一未完成 mid 内重复 seq；完成后 mid 删除，重放视为新片）
    assert reasm.feed("d", 0, False, b"Z")[0] == "pending"
    assert reasm.feed("d", 0, False, b"Z") == ("duplicate", None)
    assert reasm.feed("d", 1, True, b"W") == ("complete", b"ZW")


# ==================== A8 退避序列 ====================

def test_backoff_sequence_cap_and_jitter():
    bounds = {0: (5.0, 6.0), 1: (10.0, 12.0), 2: (20.0, 24.0), 3: (40.0, 48.0),
              4: (60.0, 62.0), 7: (60.0, 62.0)}   # 5*2^7=640 -> 封顶 60
    for attempt, (lo, hi) in bounds.items():
        for _ in range(20):
            d = tunnel_client.backoff_delay(attempt)
            assert lo <= d <= hi, f"attempt={attempt} 退避 {d}s 越界 [{lo},{hi}]"


# ==================== A9 token 派生口径 ====================

def test_token_derivation_and_secret_file(tmp_path):
    secret = bytes(range(32))
    assert tunnel_client.derive_register_token(secret, "PC-S001") == \
        hashlib.sha256(secret + b"PC-S001").hexdigest(), "口径：SHA256(secret||device_id)"
    p = tmp_path / "s.key"
    p.write_text(secret.hex(), encoding="ascii")
    assert tunnel_client.read_master_secret_file(str(p)) == secret
    bad = tmp_path / "bad.key"
    bad.write_text("tooshort", encoding="ascii")
    with pytest.raises(ValueError):
        tunnel_client.read_master_secret_file(str(bad))
    with pytest.raises(ValueError):
        tunnel_client.read_master_secret_file(str(tmp_path / "none.key"))


# ==================== A2/A3 op 超时与契约校验 ====================

def test_op_timeout_returns_status0_frame(mock_5003):
    async def go():
        import aiohttp
        async with aiohttp.ClientSession() as sess:
            t0 = time.monotonic()
            resp = await tunnel_client.handle_http_op(
                {"op": "http", "id": "t-1", "method": "GET", "path": "/api/slow",
                 "body_b64": ""}, mock_5003.base, 0.5, sess)
            return resp, time.monotonic() - t0

    resp, elapsed = asyncio.run(go())
    assert resp["op"] == "http_resp" and resp["id"] == "t-1", "correlation=id 严格回显"
    assert resp["status"] == 0, "本地桥接超时必须回落 status=0"
    assert b"tunnel-local-error" in base64.b64decode(resp["body_b64"])
    assert elapsed < 2.0, "0.5s 超时必须在 2s 内返回（手机端 10s 窗口内必达）"


def test_op_contract_validation_rejects_bad_ops():
    async def go():
        import aiohttp
        async with aiohttp.ClientSession() as sess:
            bad_ops = [
                {"op": "http", "id": "b1", "method": "PUT", "path": "/api/x", "body_b64": ""},
                {"op": "http", "id": "b2", "method": "GET", "path": "api/x", "body_b64": ""},
                {"op": "http", "id": "b3", "method": "GET", "path": "/api/x", "body_b64": "!!!not-b64"},
                {"op": "http", "method": "GET", "path": "/api/x", "body_b64": ""},
            ]
            return [await tunnel_client.handle_http_op(op, "http://127.0.0.1:1", 1.0, sess)
                    for op in bad_ops]

    resps = asyncio.run(go())
    assert [r["status"] for r in resps] == [0, 0, 0, 0]
    assert resps[0]["id"] == "b1" and resps[1]["id"] == "b2" and resps[2]["id"] == "b3"
    assert resps[3]["id"] is None


def test_dispatch_plain_payload():
    op, why = tunnel_client.dispatch_plain_payload(b'{"op":"http","id":"x","method":"GET","path":"/a"}')
    assert op["id"] == "x" and why == ""
    assert tunnel_client.dispatch_plain_payload(b"not-json")[0] is None
    assert tunnel_client.dispatch_plain_payload(b'[1,2]')[0] is None
    assert tunnel_client.dispatch_plain_payload(b'{"op":"ws","id":"x"}')[0] is None


# ==================== A4 桥接往返（mock 5003 + FakeRelay 全握手） ====================

def test_bridge_roundtrip_mock_5003(tmp_path, mock_5003, stop_tunnel_after):
    secret_hex_path = None
    # FakeRelay 与 tunnel_client 必须同源 secret -> 从同一 env 构造（重写：直接共用 env 的 secret）
    env = _tunnel_env(tmp_path, "ws://127.0.0.1:PLACEHOLDER", mock_5003.base)
    with open(env["XIAOJU3_TUNNEL_SECRET"], encoding="ascii") as f:
        secret_bytes = bytes.fromhex(f.read().strip())
    relay = FakeRelay(secret_bytes, local_base=mock_5003.base).start()
    env["XIAOJU3_TUNNEL_URL"] = f"ws://127.0.0.1:{relay.port}"
    assert tunnel_client.start_background(env), "隧道线程应启动成功"
    assert relay.done.wait(30), f"FakeRelay 会话未完成: fail={relay.fail_reason}"
    assert relay.ok, f"桥接往返校验失败: fail={relay.fail_reason} responses={list(relay.responses)}"
    assert relay.pong_seen, "客户端必须应答服务器 ping"
    assert relay.register_frame is not None


# ==================== A5 线程隔离锚（硬前置②） ====================

def test_thread_isolation_dead_port(tmp_path, mock_5003, stop_tunnel_after):
    env = _tunnel_env(tmp_path, "ws://127.0.0.1:9", mock_5003.base)   # 9=discard 死端口
    t0 = time.monotonic()
    started = tunnel_client.start_background(env)
    elapsed = time.monotonic() - t0
    assert started, "指向死端口也必须启动成功（守护重连是本职）"
    assert elapsed < 1.0, f"start_background 必须毫秒级返回，实测 {elapsed:.3f}s（主线程不得阻塞）"
    time.sleep(1.5)   # 给线程至少一轮"连接失败 -> 退避等待"
    assert tunnel_client.is_running(), "死端口下线程必须活着（退避重连中），绝不退出崩溃"
    # 同窗口内 mock 5003 请求不受隧道线程影响（5003 服务面零干扰）
    import urllib.request
    with urllib.request.urlopen(mock_5003.base + "/api/ping", timeout=3) as r:
        assert r.status == 200 and r.read() == b"pong-ok"
    assert tunnel_client.stop_background(timeout=12), "stop_background 必须可停（测试收尾）"


# ==================== A10 缺省关门 ====================

def test_disabled_by_default(tmp_path, mock_5003, monkeypatch):
    # 2026-11-02 隔离修正：_load_env 会 setdefault 读真身生产 .env——
    # 生产机开了 XIAOJU3_TUNNEL_ENABLED=1 后，本测试的"缺省关"假设被本机
    # 配置污染（env.pop 后又被 .env 兜底捞回）。钉 _PROD_ENV 到不存在的
    # 临时路径=测试只受自己传的 env 支配，与部署机配置彻底解耦。
    monkeypatch.setattr(tunnel_client, "_PROD_ENV", str(tmp_path / "no_such_prod.env"))
    env = _tunnel_env(tmp_path, "ws://127.0.0.1:9", mock_5003.base)
    env.pop("XIAOJU3_TUNNEL_ENABLED")
    t0 = time.monotonic()
    assert tunnel_client.start_background(env) is False, "未置 ENABLED=1 不得启动"
    assert time.monotonic() - t0 < 1.0
    assert not tunnel_client.is_running()
    # 缺 secret 文件：置了 ENABLED 也不启动（快速失败不炸）
    env2 = dict(env)
    env2["XIAOJU3_TUNNEL_ENABLED"] = "1"
    env2["XIAOJU3_TUNNEL_SECRET"] = str(tmp_path / "missing.key")
    assert tunnel_client.start_background(env2) is False
    assert not tunnel_client.is_running()


class StreamBridgeTests(unittest.TestCase):
    """流式桥锚（2026-11-01 思维链逐字直出修复）：多帧 op:http_resp 有序回投。"""

    def test_stream_bridge_emits_chunk_frames_in_order(self):
        """SSE 上游分 3 次 flush -> 桥回投 首帧+3 数据帧+收口帧，顺序与内容逐块对应。"""
        import asyncio

        async def run():
            import tunnel_client as tc
            from aiohttp import web

            events = []

            async def sse(request):
                resp = web.StreamResponse()
                resp.headers["Content-Type"] = "text/event-stream"
                await resp.prepare(request)
                for i in range(3):
                    await resp.write(f"event: think\ndata: {{\"delta\": \"块{i}\"}}\n\n".encode())
                    await asyncio.sleep(0.05)
                return resp

            app = web.Application()
            app.router.add_get("/sse", sse)
            runner = web.AppRunner(app)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            port = runner.addresses[0][1]

            import aiohttp
            sent = []

            async def send_op(obj):
                sent.append(obj)

            async with aiohttp.ClientSession() as sess:
                await tc.handle_http_op_stream(
                    {"op": "http", "id": "t1", "method": "GET", "path": "/sse",
                     "body_b64": ""},
                    f"http://127.0.0.1:{port}", 5.0, sess, send_op)
            await runner.cleanup()

            self.assertGreaterEqual(len(sent), 5)               # 首帧+3 数据+收口
            self.assertTrue(sent[0].get("stream"))
            self.assertEqual(sent[0].get("final"), False)
            self.assertEqual(sent[0].get("chunk_b64"), "")      # 首帧无数据
            bodies = "".join(
                __import__("base64").b64decode(f["chunk_b64"]).decode("utf-8", "replace")
                for f in sent if f.get("chunk_b64"))
            for i in range(3):
                self.assertIn(f"块{i}", bodies)                  # 内容完整有序
            self.assertEqual(sent[-1].get("final"), True)        # 收口帧
            self.assertEqual(sent[-1].get("chunk_b64"), "")

        asyncio.run(run())

    def test_stream_bridge_error_falls_back_single_frame(self):
        """上游不可达 -> 回落 status=0 单帧（绝不抛）。"""
        import asyncio

        async def run():
            import tunnel_client as tc
            import aiohttp
            sent = []

            async def send_op(obj):
                sent.append(obj)

            async with aiohttp.ClientSession() as sess:
                await tc.handle_http_op_stream(
                    {"op": "http", "id": "t2", "method": "GET",
                     "path": "/x", "body_b64": ""},
                    "http://127.0.0.1:1", 0.5, sess, send_op)
            self.assertEqual(len(sent), 1)
            self.assertEqual(sent[0].get("status"), 0)

        asyncio.run(run())
