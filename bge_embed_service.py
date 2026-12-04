# -*- coding: utf-8 -*-
"""bge_embed_service.py · 本地 bge 嵌入微服务（A 案，2026-12-02）。

职责：给小橘的语义筛/知识库向量链提供 127.0.0.1 嵌入 HTTP 通道。
- 用「发现的 Hindsight venv python」拉起（torch/sentence_transformers 全在它那边，
  小橘 exe 零 torch——机箱原则：依赖随 Hindsight 装，不随小橘带）。
- 模型文件与 Hindsight 共享缓存（BAAI/bge-small-zh-v1.5，512 维，零下载）。
- 闲置 5 分钟自动退出（内存不常驻）；同端口二次拉起=单实例锁（立即退出）。
- 通路：GET /health、POST /embed {"texts":[...]}、POST /shutdown。
零新增第三方依赖（服务侧只用 stdlib + 环境里已有的 sentence_transformers）。
"""
import argparse
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_START = time.time()
_LAST_USE = time.time()   # 仅 /embed 续命；/health 不续（防闲轮询养僵尸）
_MODEL = None
_DIM = 0
_MODEL_NAME = ""
_SHUTTING = False


def _default_model_dir():
    """模型缓存目录默认值：跟随本服务 venv 的位置推导（不写死盘符）。
    <home>/venv/Scripts/python.exe → <home>/models/hub；推导不出再退 env/
    常见位。"""
    exe = os.path.abspath(sys.executable)
    home = os.path.dirname(os.path.dirname(os.path.dirname(exe)))
    cand = os.path.join(home, "models", "hub")
    if os.path.isdir(cand):
        return cand
    env = os.environ.get("XIAOJU3_BGE_MODEL_DIR")
    if env and os.path.isdir(env):
        return env
    for drive in ("F", "D", "E"):
        c = "%s:\\Hindsight\\models\\hub" % drive
        if os.path.isdir(c):
            return c
    return cand


def _load_model(name, model_dir):
    global _MODEL, _DIM, _MODEL_NAME
    from sentence_transformers import SentenceTransformer
    _MODEL = SentenceTransformer(name, cache_folder=model_dir,
                                 local_files_only=True)
    probe = _MODEL.encode(["探针"], normalize_embeddings=True)
    _DIM = int(len(probe[0]))
    _MODEL_NAME = name
    print("[bge-service] model ready: %s dim=%d load_s=%.2f"
          % (name, _DIM, time.time() - _START), flush=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):   # 静默默认访问日志（日志走关键事件打印）
        return

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        global _LAST_USE
        if self.path.split("?")[0] == "/health":
            self._send(200, {"ok": True, "ready": _MODEL is not None,
                             "dim": _DIM, "model": _MODEL_NAME,
                             "pid": os.getpid(),
                             "uptime_s": round(time.time() - _START, 1),
                             "idle_s": round(time.time() - _LAST_USE, 1)})
            return
        self._send(404, {"error": "no such path"})

    def do_POST(self):
        global _LAST_USE
        path = self.path.split("?")[0]
        try:
            n = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        except Exception as e:
            self._send(400, {"error": "bad json: %s" % e})
            return
        if path == "/shutdown":
            self._send(200, {"ok": True})
            threading.Thread(target=_shutdown, daemon=True).start()
            return
        if path != "/embed":
            self._send(404, {"error": "no such path"})
            return
        if _MODEL is None:
            self._send(503, {"error": "model not ready"})
            return
        texts = req.get("texts")
        if not isinstance(texts, list) or not texts:
            self._send(400, {"error": "texts must be a non-empty list"})
            return
        if len(texts) > 256:
            self._send(400, {"error": "too many texts (max 256)"})
            return
        items = [str(t)[:8000] for t in texts]
        try:
            vecs = _MODEL.encode(items, normalize_embeddings=True,
                                 batch_size=16)
            out = [[float(x) for x in v] for v in vecs]
        except Exception as e:
            self._send(500, {"error": "%s: %s" % (type(e).__name__, e)})
            return
        _LAST_USE = time.time()
        self._send(200, {"embeddings": out, "dim": _DIM, "n": len(out),
                         "model": _MODEL_NAME})


def _shutdown():
    global _SHUTTING
    if _SHUTTING:
        return
    _SHUTTING = True
    print("[bge-service] shutdown requested", flush=True)
    threading.Thread(target=server.shutdown, daemon=True).start()


def _idle_watchdog(idle_s):
    while not _SHUTTING:
        time.sleep(10)
        idle = time.time() - _LAST_USE
        if idle > idle_s:
            print("[bge-service] idle %.0fs > %ds -> auto exit"
                  % (idle, idle_s), flush=True)
            os._exit(0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int,
                    default=int(os.environ.get("XIAOJU3_BGE_SERVICE_PORT",
                                               "29765")))
    ap.add_argument("--idle-exit", type=float, default=300.0)
    ap.add_argument("--model",
                    default=os.environ.get("XIAOJU3_EMBED_MODEL",
                                           "BAAI/bge-small-zh-v1.5"))
    ap.add_argument("--model-dir", default=None)
    args = ap.parse_args()
    model_dir = args.model_dir or _default_model_dir()

    global server
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError as e:
        # 端口已被占：要么已有同款服务在跑（客户端 health 会直接用它），
        # 要么被无关程序占了（客户端 health 探不到 /health 会显式报原因）。
        print("[bge-service] port %d unavailable (%s) -> exit"
              % (args.port, e), flush=True)
        return 0
    server.daemon_threads = True
    print("[bge-service] listening 127.0.0.1:%d model_dir=%s idle_exit=%.0fs"
          % (args.port, model_dir, args.idle_exit), flush=True)
    threading.Thread(target=_idle_watchdog, args=(args.idle_exit,),
                     daemon=True).start()
    try:
        _load_model(args.model, model_dir)
    except Exception as e:
        print("[bge-service] model load failed: %s: %s"
              % (type(e).__name__, e), flush=True)
        return 1
    server.serve_forever(poll_interval=0.5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
