"""文件收件箱阶段二（电脑 → 手机取回）离线测试。

覆盖：
- 取回前信息 / 下载：字节一致、SHA256 自算能对上、Content-Disposition 是附件；
- Range 请求 → 206 且只回请求的那几字节（断点续传/分块拉取都靠它）；
- 路径穿越（../、反斜杠、绝对路径、盘符注入、URL 编码）绝不越出收件箱，
  收件箱外的同名文件绝不被带出去；
- 中继回程超上限给人话（不静默失败）；上传超限仍 400（阶段一锚回归）；
- 门禁：中继无签 / 错签 / 访客身份 / 局域网来源一律 403，回环放行；
- 重名不覆盖：同名两次落在两个文件里，取回内容各自正确。
"""
import hashlib
import io
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import xiaoju3_dashboard as dashboard
from agent_state import identity_manager as _idm

VIA = {dashboard.RELAY_VIA_HEADER: dashboard.RELAY_VIA_VALUE}
LAN = {"REMOTE_ADDR": "192.0.2.10"}
SECRET = b"F" * 32


class FileGetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_fileget_test_")
        self.root = os.path.join(self.tmp, "inbox")
        os.makedirs(self.root, exist_ok=True)
        self._env = {k: os.environ.get(k) for k in
                     ("XIAOJU3_INBOX_DIR", "XIAOJU3_INBOX_MAX_MB",
                      "XIAOJU3_RELAY_FILE_MAX_MB")}
        os.environ["XIAOJU3_INBOX_DIR"] = self.root
        os.environ["XIAOJU3_INBOX_MAX_MB"] = "200"
        os.environ.pop("XIAOJU3_RELAY_FILE_MAX_MB", None)
        self._old_secret = dict(dashboard._M4_SECRET_CACHE)
        self.client = dashboard.app.test_client()

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        dashboard._M4_SECRET_CACHE.clear()
        dashboard._M4_SECRET_CACHE.update(self._old_secret)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _put(self, name, data):
        with open(os.path.join(self.root, name), "wb") as fh:
            fh.write(data)
        return data

    def _relay(self):
        """把 master_secret 缓存换成测试密钥（桥签可复算）。"""
        dashboard._M4_SECRET_CACHE["secret"] = SECRET
        dashboard._M4_SECRET_CACHE["tried"] = True

    def _relay_headers(self, path, ident=None, secret=None):
        ident = _idm.CREATOR_ID if ident is None else ident
        secret = SECRET if secret is None else secret
        return {**VIA, "X-XJ3-Relay-Identity": ident,
                "X-XJ3-Relay-Identity-Sig":
                    dashboard.m4_derive_bridge_sig(secret, ident, path)}

    # ---- 正向：信息 + 下载 ----
    def test_info_and_download_roundtrip(self):
        data = self._put("合同.pdf", b"hello-stage2")
        info = self.client.get("/api/file_info",
                               query_string={"name": "合同.pdf"}).get_json()
        self.assertEqual(info["code"], 200)
        self.assertEqual(info["data"]["size"], len(data))
        self.assertEqual(info["data"]["sha256"],
                         hashlib.sha256(data).hexdigest())

        r = self.client.get("/api/file_get", query_string={"name": "合同.pdf"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data, data)
        self.assertIn("attachment", r.headers.get("Content-Disposition", ""))

    def test_range_request_returns_partial(self):
        self._put("a.apk", b"0123456789")
        r = self.client.get("/api/file_get", query_string={"name": "a.apk"},
                            headers={"Range": "bytes=0-3"})
        self.assertEqual(r.status_code, 206)
        self.assertEqual(r.data, b"0123")

    # ---- 越界 ----
    def test_path_traversal_never_escapes_inbox(self):
        secret = "SECRET-OUTSIDE"
        with open(os.path.join(self.tmp, "outside_secret.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write(secret)
        for name in ("../outside_secret.txt", "..\\outside_secret.txt",
                     "/etc/passwd", "C:\\Windows\\outside_secret.txt",
                     "%2e%2e%2foutside_secret.txt", ""):
            r = self.client.get("/api/file_get", query_string={"name": name})
            self.assertIn(r.status_code, (400, 404), name)
            self.assertNotIn(secret.encode(), r.data, name)
            inf = self.client.get("/api/file_info", query_string={"name": name})
            self.assertIn(inf.status_code, (400, 404), name)

    def test_missing_file_404(self):
        r = self.client.get("/api/file_get", query_string={"name": "nope.txt"})
        self.assertEqual(r.status_code, 404)
        self.assertIn("没有这个文件", r.get_json()["error"])

    # ---- 大小 ----
    def test_relay_oversize_gets_human_message(self):
        """中继回程超上限 → 400 且明说「回家在局域网里传」。"""
        os.environ["XIAOJU3_RELAY_FILE_MAX_MB"] = "1"
        self._put("big.apk", b"x" * (1024 * 1024 + 1))
        self._relay()
        r = self.client.get("/api/file_get",
                            query_string={"name": "big.apk"},
                            headers=self._relay_headers("/api/file_get"))
        self.assertEqual(r.status_code, 400)
        msg = r.get_json()["error"]
        self.assertIn("外网", msg)
        self.assertIn("局域网", msg)

    def test_relay_under_cap_streams(self):
        data = self._put("small.txt", b"ok-through-relay")
        self._relay()
        r = self.client.get("/api/file_get",
                            query_string={"name": "small.txt"},
                            headers=self._relay_headers("/api/file_get"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data, data)

    def test_upload_oversize_still_400(self):
        os.environ["XIAOJU3_INBOX_MAX_MB"] = "1"
        r = self.client.post("/api/file_drop",
                             data={"file": (io.BytesIO(b"x" * (1024 * 1024 + 1)),
                                            "big.bin")},
                             content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        self.assertIn("上限", r.get_json()["error"])

    # ---- 门禁 ----
    def test_relay_without_sig_403(self):
        self._put("a.txt", b"x")
        r = self.client.get("/api/file_get", query_string={"name": "a.txt"},
                            headers={**VIA,
                                     "X-XJ3-Relay-Identity": _idm.CREATOR_ID})
        self.assertEqual(r.status_code, 403)

    def test_relay_wrong_sig_403(self):
        self._put("a.txt", b"x")
        self._relay()
        h = self._relay_headers("/api/file_get")
        h["X-XJ3-Relay-Identity-Sig"] = "0" * 64
        r = self.client.get("/api/file_get", query_string={"name": "a.txt"},
                            headers=h)
        self.assertEqual(r.status_code, 403)

    def test_relay_guest_identity_403(self):
        """验签通过但身份是访客 → 403（只认已配对主设备）。"""
        self._put("a.txt", b"x")
        self._relay()
        r = self.client.get(
            "/api/file_get", query_string={"name": "a.txt"},
            headers=self._relay_headers("/api/file_get", ident="ID-G-abcdef"))
        self.assertEqual(r.status_code, 403)

    def test_lan_source_403(self):
        self._put("a.txt", b"x")
        r = self.client.get("/api/file_get", query_string={"name": "a.txt"},
                            environ_base=dict(LAN))
        self.assertEqual(r.status_code, 403)

    def test_upload_gate_rejects_lan(self):
        r = self.client.post("/api/file_drop",
                             data={"file": (io.BytesIO(b"x"), "a.txt")},
                             content_type="multipart/form-data",
                             environ_base=dict(LAN))
        self.assertEqual(r.status_code, 403)

    def test_inbox_list_rejects_lan(self):
        r = self.client.get("/api/inbox/list", environ_base=dict(LAN))
        self.assertEqual(r.status_code, 403)

    # ---- 重名 ----
    def test_same_name_two_files_both_downloadable(self):
        j1 = self.client.post(
            "/api/file_drop",
            data={"file": (io.BytesIO(b"first"), "a.apk")},
            content_type="multipart/form-data").get_json()
        j2 = self.client.post(
            "/api/file_drop",
            data={"file": (io.BytesIO(b"second"), "a.apk")},
            content_type="multipart/form-data").get_json()
        self.assertNotEqual(j1["data"]["name"], j2["data"]["name"])
        b1 = self.client.get("/api/file_get",
                             query_string={"name": j1["data"]["name"]}).data
        b2 = self.client.get("/api/file_get",
                             query_string={"name": j2["data"]["name"]}).data
        self.assertEqual((b1, b2), (b"first", b"second"))

    # ---- 纯函数锚（防门被改成恒真）----
    def test_gate_helper_fail_closed(self):
        with dashboard.app.test_request_context(
                "/api/file_get", environ_base={"REMOTE_ADDR": "127.0.0.1"}):
            dashboard.g.relay = False
            self.assertTrue(dashboard._file_transfer_allowed())    # 回环
        with dashboard.app.test_request_context(
                "/api/file_get", environ_base={"REMOTE_ADDR": "10.0.0.5"}):
            dashboard.g.relay = False
            self.assertFalse(dashboard._file_transfer_allowed())   # 非回环
        with dashboard.app.test_request_context("/api/file_get"):
            dashboard.g.relay = True
            # 身份是 ContextVar：全仓顺序中前位用例留下的 creator 身份会残留，
            # 显式清空才能测「中继×未配对 → 拒」本身（防顺序依赖假绿/假红）。
            _idm.set_current_identity("")
            self.assertFalse(dashboard._file_transfer_allowed())   # 中继未配对


if __name__ == "__main__":
    unittest.main()
