"""文件收件箱阶段一（手机 → 电脑 D:\\XJ3_收件箱）离线测试。

覆盖：
- 正常上传：落盘字节一致、回执含 name/size/saved_to；
- 路径穿越名（../..\\、Windows 反斜杠、绝对路径、盘符注入）只留纯文件名，绝不越出收件箱；
- 重名不覆盖：同名两次 → 第二次带时间戳，两个文件都在；
- 超大小上限拒收（env 压到 1MB，避免造 200MB 真文件）；
- 缺 file 字段 400、GET 405；
- /api/inbox/list 能列出刚传的文件。
"""
import io
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import xiaoju3_dashboard as dashboard


class FileDropTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_inbox_test_")
        self._old_dir = os.environ.get("XIAOJU3_INBOX_DIR")
        self._old_max = os.environ.get("XIAOJU3_INBOX_MAX_MB")
        os.environ["XIAOJU3_INBOX_DIR"] = self.tmp
        os.environ["XIAOJU3_INBOX_MAX_MB"] = "200"
        self.client = dashboard.app.test_client()

    def tearDown(self):
        if self._old_dir is None:
            os.environ.pop("XIAOJU3_INBOX_DIR", None)
        else:
            os.environ["XIAOJU3_INBOX_DIR"] = self._old_dir
        if self._old_max is None:
            os.environ.pop("XIAOJU3_INBOX_MAX_MB", None)
        else:
            os.environ["XIAOJU3_INBOX_MAX_MB"] = self._old_max
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _post(self, name, data, as_tuple=True):
        if as_tuple:
            payload = {"file": (io.BytesIO(data), name)}
        else:
            payload = {}
        return self.client.post("/api/file_drop", data=payload,
                                content_type="multipart/form-data")

    def test_normal_upload_saves_inside_inbox(self):
        j = self._post("合同.pdf", b"hello-inbox").get_json()
        self.assertEqual(j["code"], 200)
        saved = j["data"]["saved_to"]
        self.assertTrue(os.path.isfile(saved))
        self.assertEqual(j["data"]["size"], 11)
        self.assertEqual(os.path.dirname(os.path.realpath(saved)),
                         os.path.realpath(self.tmp))
        with open(saved, "rb") as fh:
            self.assertEqual(fh.read(), b"hello-inbox")

    def test_path_traversal_names_never_escape_inbox(self):
        for name in ("../../evil.txt", "..\\..\\a.apk",
                     "/etc/passwd", "C:\\Windows\\x.txt",
                     "..\\..\\..\\Windows\\system32\\a.txt"):
            j = self._post(name, b"x").get_json()
            self.assertEqual(j["code"], 200, name)
            saved = os.path.realpath(j["data"]["saved_to"])
            self.assertEqual(os.path.dirname(saved), os.path.realpath(self.tmp),
                             "越界落盘：%s -> %s" % (name, saved))
            self.assertFalse(os.path.sep in j["data"]["name"])

    def test_same_name_does_not_overwrite(self):
        j1 = self._post("a.apk", b"first").get_json()
        j2 = self._post("a.apk", b"second").get_json()
        self.assertEqual(j1["code"], 200)
        self.assertEqual(j2["code"], 200)
        self.assertNotEqual(j1["data"]["name"], j2["data"]["name"])
        with open(j1["data"]["saved_to"], "rb") as fh:
            self.assertEqual(fh.read(), b"first")
        with open(j2["data"]["saved_to"], "rb") as fh:
            self.assertEqual(fh.read(), b"second")

    def test_oversize_rejected(self):
        os.environ["XIAOJU3_INBOX_MAX_MB"] = "1"
        j = self._post("big.bin", b"x" * (1024 * 1024 + 1)).get_json()
        self.assertEqual(j["code"], 400)
        self.assertIn("上限", j["error"])

    def test_missing_file_field(self):
        j = self._post("", b"", as_tuple=False).get_json()
        self.assertEqual(j["code"], 400)

    def test_get_method_not_allowed(self):
        r = self.client.get("/api/file_drop")
        self.assertEqual(r.status_code, 405)

    def test_inbox_list_shows_uploaded_file(self):
        j = self._post("note.txt", b"abc").get_json()
        self.assertEqual(j["code"], 200)
        r = self.client.get("/api/inbox/list").get_json()
        self.assertEqual(r["code"], 200)
        names = [f["name"] for f in r["data"]["files"]]
        self.assertIn(j["data"]["name"], names)


class InboxPanelStaticTests(unittest.TestCase):
    """控制台收件箱面板：入口/页签/接口引用必须在位（防只做后端不做界面）。"""

    def test_markup_and_js_present(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        html = open(os.path.join(root, "index.html"), encoding="utf-8").read()
        js = open(os.path.join(root, "console.js"), encoding="utf-8").read()
        for token in ("inbox-entry", "inbox-pane", "inbox-list",
                      "inbox-back", "inbox-refresh"):
            self.assertIn(token, html)
        self.assertIn("/api/inbox/list", js)
        self.assertIn("inbox-entry", js)


if __name__ == "__main__":
    unittest.main()
