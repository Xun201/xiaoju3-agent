"""bge 嵌入微服务与客户端测试（A 案卡点5，2026-12-02）。

覆盖：真 HTTP 往返（假服务、无 torch）/ 服务不可达回退＋原因显式打印 /
返回形态守卫 / doc_ingest 维度不符丢弃与重嵌入口（幂等、可中断、失败逐条
点名）/ 真实加载（缺 Hindsight venv 环境时 skip 而不是 fail）。
"""
import contextlib
import importlib
import importlib.util
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import bge_service_client as client

_VENV_PY = r"F:\Hindsight\venv\Scripts\python.exe"


def _load_doc_ingest():
    spec = importlib.util.spec_from_file_location(
        "doc_ingest_under_test",
        os.path.join(PROJECT_ROOT, "agent_state", "plugins", "doc_ingest.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeHandler(BaseHTTPRequestHandler):
    """假嵌入服务：/health、/embed（8 维假向量）、/shutdown；无 torch。"""

    def log_message(self, fmt, *args):
        return

    def _send(self, code, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?")[0] == "/health":
            self._send(200, {"ok": True, "dim": 8, "pid": 0,
                             "model": "fake"})
            return
        self._send(404, {"error": "no such path"})

    def do_POST(self):
        path = self.path.split("?")[0]
        n = int(self.headers.get("Content-Length") or 0)
        req = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        if path == "/shutdown":
            self._send(200, {"ok": True})
            threading.Thread(target=self.server.shutdown,
                             daemon=True).start()
            return
        if path != "/embed":
            self._send(404, {"error": "no such path"})
            return
        if getattr(self.server, "fail_embed", False):
            self._send(500, {"error": "boom"})
            return
        texts = req.get("texts") or []
        if getattr(self.server, "bad_shape", False):
            embs = [[0.1] * 8] * (len(texts) + 1)   # 条数不符
        else:
            embs = [[float(len(t) % 7)] + [0.5] * 7 for t in texts]
        self._send(200, {"embeddings": embs, "dim": 8, "n": len(embs)})


class FakeEmbedServer(object):
    def __init__(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeHandler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       daemon=True)
        self.thread.start()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def _set_client_env(port, autolaunch="0"):
    """只设 env、不 reload——客户端 2026-12-02 打回修正后 env 全部调用期
    现读，设完即生效；本 helper 同时是「调用期读取」的锚。"""
    os.environ["XIAOJU3_BGE_SERVICE_PORT"] = str(port)
    os.environ["XIAOJU3_BGE_SERVICE_AUTOLAUNCH"] = autolaunch
    return client


class ClientHttpTests(unittest.TestCase):
    """客户端 × 假服务：真 HTTP 往返与失败口径（无 torch、零 mock 网络层）。"""

    def setUp(self):
        self._old = {k: os.environ.get(k)
                     for k in ("XIAOJU3_BGE_SERVICE_PORT",
                               "XIAOJU3_BGE_SERVICE_AUTOLAUNCH")}
        self.srv = FakeEmbedServer()
        self.c = _set_client_env(self.srv.port)

    def tearDown(self):
        self.srv.stop()
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_autolaunch_env_read_at_call_time(self):
        """顺序依赖负向实验（秘书复核令 2026-12-02）：先置 1（模拟真加载
        用例残留），再关 0、不 reload——「不可达」路径必须不走到发现/拉起；
        对照臂证明闸真的在关（env=1 时必须试图发现）。旧实现（导入期求值）
        会真拉服务。"""
        _set_client_env(1, autolaunch="1")   # 端口 1＝必死端口
        called = {"n": 0}

        def _boom(*a, **k):
            called["n"] += 1
            return None, "boom（对照臂：证明 autolaunch=1 真的会走发现）"

        # 对照臂：env=1 → 必须试图发现/拉起（patch 住发现，不许真起进程）
        with patch.object(client, "discover_venv_python", _boom):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                vecs = client.embed_batch(["甲"])
        self.assertIsNone(vecs)
        self.assertEqual(called["n"], 1)

        # 正臂：关闸到 0（不 reload）→ 不得再碰发现/拉起
        os.environ["XIAOJU3_BGE_SERVICE_AUTOLAUNCH"] = "0"
        with patch.object(client, "discover_venv_python",
                          side_effect=AssertionError("不应走到发现/拉起")):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                vecs = client.embed_batch(["甲"])
        self.assertIsNone(vecs)
        self.assertIn("autolaunch=off", buf.getvalue())

    def test_embed_roundtrip_real_http(self):
        vecs = self.c.embed_batch(["甲", "乙"])
        self.assertEqual(len(vecs), 2)
        self.assertTrue(all(len(v) == 8 for v in vecs))

    def test_service_down_returns_none_with_reason(self):
        port = self.srv.port
        self.srv.stop()   # 服务没了
        c = _set_client_env(port, autolaunch="0")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            vecs = c.embed_batch(["甲"])
        self.assertIsNone(vecs)
        out = buf.getvalue()
        self.assertIn("bge", out)
        self.assertIn("回退", out)

    def test_shape_mismatch_returns_none(self):
        self.srv.httpd.bad_shape = True
        vecs = self.c.embed_batch(["甲", "乙"])
        self.assertIsNone(vecs)

    def test_embed_request_error_returns_none(self):
        self.srv.httpd.fail_embed = True
        vecs = self.c.embed_batch(["甲"])
        self.assertIsNone(vecs)


class DocIngestVecTests(unittest.TestCase):
    """doc_ingest：维度不符丢弃（_vector_top）＋重嵌入口（幂等/可中断/点名）。"""

    def setUp(self):
        self.mod = _load_doc_ingest()
        self.tmp = tempfile.mkdtemp(prefix="xj3_bge_t_")
        self.db = os.path.join(self.tmp, "knowledge.db")
        con = sqlite3.connect(self.db)
        con.execute("CREATE TABLE chunks (id INTEGER PRIMARY KEY "
                    "AUTOINCREMENT, doc_title TEXT, doc_path TEXT, "
                    "chunk_index INTEGER, text TEXT, ingested_at TEXT, "
                    "embedding BLOB)")
        v768 = [0.1] * 768      # 旧 nomic 形态（BLOB 3072B）
        v512 = [0.2] * 512      # 新 bge 形态（BLOB 2048B）
        con.execute("INSERT INTO chunks (doc_title, text, embedding) "
                    "VALUES ('旧维度文档','七百六十八维',?)",
                    (self.mod._pack_vec(v768),))
        con.execute("INSERT INTO chunks (doc_title, text, embedding) "
                    "VALUES ('新维度文档','五百一十二维',?)",
                    (self.mod._pack_vec(v512),))
        con.execute("INSERT INTO chunks (doc_title, text) "
                    "VALUES ('空缺文档','还没向量')")
        con.commit()
        con.close()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_vector_top_skips_dim_mismatch(self):
        def fake_embed(texts):
            return [[0.9] + [0.1] * 511 for _ in texts]   # 512 维查询
        with patch.object(self.mod, "_DATA", self.tmp), \
                patch.object(self.mod, "_service_embed", fake_embed):
            hits = self.mod._vector_top("五百一十二维", 3)
        self.assertEqual(len(hits), 1)                  # 768 行被丢弃
        self.assertIn("新维度文档", hits[0][2])          # 命中的是 512 行

    def test_reembed_updates_stale_rows(self):
        def fake_embed(texts):
            return [[0.3] * 512 for _ in texts]
        with patch.object(self.mod, "_service_embed", fake_embed):
            res = self.mod.reembed_stale_vectors(db_path=self.db)
        self.assertEqual(res["done"], 2)                # 768 行 + NULL 行
        self.assertEqual(res["remaining"], 0)
        self.assertEqual(res["dim"], 512)
        con = sqlite3.connect(self.db)
        lens = [r[0] for r in con.execute(
            "SELECT LENGTH(embedding) FROM chunks")]
        con.close()
        self.assertEqual(sorted(lens), [2048, 2048, 2048])

    def test_reembed_idempotent(self):
        def fake_embed(texts):
            return [[0.3] * 512 for _ in texts]
        with patch.object(self.mod, "_service_embed", fake_embed):
            self.mod.reembed_stale_vectors(db_path=self.db)
            res = self.mod.reembed_stale_vectors(db_path=self.db)
        self.assertEqual(res["done"], 0)
        self.assertEqual(res["remaining"], 0)

    def test_reembed_failure_names_rows(self):
        calls = {"n": 0}

        def fake_embed(texts):
            calls["n"] += 1
            if calls["n"] == 1:
                return [[0.3] * 512 for _ in texts]     # 探针成功
            return None                                  # 批量阶段挂
        with patch.object(self.mod, "_service_embed", fake_embed):
            res = self.mod.reembed_stale_vectors(db_path=self.db)
        self.assertEqual(res["done"], 0)
        self.assertTrue(res["failed"])
        for rid, title, reason in res["failed"]:
            self.assertTrue(title)
            self.assertTrue(reason)

    def test_reembed_stop_flag_interrupts(self):
        def fake_embed(texts):
            return [[0.3] * 512 for _ in texts]
        stops = {"n": 0}

        def stop():
            stops["n"] += 1
            return stops["n"] >= 1   # 第一批后即停
        with patch.object(self.mod, "_service_embed", fake_embed):
            res = self.mod.reembed_stale_vectors(db_path=self.db,
                                                 batch=1, stop=stop)
        self.assertEqual(res["done"], 1)    # 第一批（768 行）已提交
        self.assertEqual(res["remaining"], 1)   # 剩 NULL 行（初始陈旧=2）


@unittest.skipIf(not os.path.isfile(_VENV_PY),
                 "Hindsight venv 不在本机（缺真实加载环境），skip 不 fail")
class RealServiceLoadTests(unittest.TestCase):
    """真实加载：经客户端拉起真服务（Hindsight venv）出 512 维向量。"""

    def test_real_embed_512(self):
        c = _set_client_env(29765, autolaunch="1")
        vecs = c.embed_batch(["你好", "世界"])
        self.assertIsNotNone(vecs)
        self.assertEqual(len(vecs), 2)
        self.assertEqual(len(vecs[0]), 512)
        c.stop_service()   # 验完即停（不留常驻内存）


if __name__ == "__main__":
    unittest.main()
