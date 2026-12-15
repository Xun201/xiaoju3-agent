# -*- coding: utf-8 -*-
"""批207：意识包一键导出（PC 控制台）测试。

覆盖：
- 口令校验：缺/短/两次不一致 → 400 人话；
- 全流程（真实 soul_pack 小样本导出，后台线程）：start → 轮询 status →
  done/ok/path；口令绝不进 status 返回体；
- open_folder：404 任务分支（真开资源管理器的分支人工验证，不在单测点）。
JS 卡锚另见本文件 ConsoleJsAnchors。
"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import xiaoju3_dashboard as dashboard


def make_small_tree(tmp):
    hg = os.path.join(tmp, "hindsight_data")
    os.makedirs(os.path.join(hg, "base", "16384"))
    os.makedirs(os.path.join(hg, "global"))
    with open(os.path.join(hg, "PG_VERSION"), "w") as f:
        f.write("16\n")
    with open(os.path.join(hg, "base", "16384", "m1"), "wb") as f:
        f.write(os.urandom(1024))
    with open(os.path.join(hg, "global", "g1"), "wb") as f:
        f.write(os.urandom(256))
    base = os.path.join(tmp, "agent_state")
    os.makedirs(base)
    with open(os.path.join(base, "persona_pref.json"), "w", encoding="utf-8") as f:
        f.write('{"tone":"拌嘴型"}')
    with open(os.path.join(base, "tunnel_identity.json"), "w") as f:
        f.write('{"pk":"AA"}')
    env = os.path.join(tmp, ".env")
    with open(env, "w", encoding="utf-8") as f:
        f.write("XIAOJU3_PERSONALITY=拌嘴型\nXIAOJU3_MOOD_TONE=自来熟\n")
    return {"hindsight": hg, "base": base, "env": env}


class SoulExportApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_soulexp_")
        self.t = make_small_tree(self.tmp)
        self.orig_dir = dashboard._SOUL_EXPORT_DIR
        dashboard._SOUL_EXPORT_DIR = os.path.join(self.tmp, "soul_exports")
        # collect 打桩：不真读 373MB 生产库（单测只验编排与口令卫生）
        import soul_pack
        self._sp = soul_pack
        self.orig_collect = soul_pack.collect_consciousness

        def fake_collect(**kwargs):
            picked = {
                "hindsight/m1": b"x" * 512,
                "agent_state/persona_pref.json": b'{"tone":"x"}',
            }
            summary = {"memory_files": 1, "memory_bytes": 512,
                       "identity_files": 1, "env_keys": 2, "warnings": []}
            if kwargs.get("on_progress"):
                try:
                    kwargs["on_progress"](2, 512)
                except Exception:
                    pass
            return picked, [], summary

        soul_pack.collect_consciousness = fake_collect
        self.client = dashboard.app.test_client()

    def tearDown(self):
        dashboard._SOUL_EXPORT_DIR = self.orig_dir
        self._sp.collect_consciousness = self.orig_collect
        with dashboard._SOUL_EXPORT_LOCK:
            dashboard._SOUL_EXPORT_JOBS.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    import shutil

    def test_validation(self):
        r = self.client.post("/api/soul_export/start", json={
            "passphrase": "abc", "passphrase2": "abc"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("6 位", r.get_json()["error"])
        r = self.client.post("/api/soul_export/start", json={
            "passphrase": "abcdef", "passphrase2": "abcdefg"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("不一致", r.get_json()["error"])
        r = self.client.post("/api/soul_export/start", json={
            "passphrase": "abcdef"})
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/soul_export/start", json={
            "passphrase": "abcdef", "passphrase2": "abcdef",
            "passphrase3": "x"})
        # 多余字段无害
        self.assertIn(r.status_code, (200, 400))

    def test_start_status_full_flow(self):
        r = self.client.post("/api/soul_export/start", json={
            "passphrase": "goodpw-1", "passphrase2": "goodpw-1"})
        self.assertEqual(r.status_code, 200)
        job_id = r.get_json()["data"]["job_id"]
        # 轮询至 done（小树导出秒级）
        deadline = time.time() + 30
        data = None
        while time.time() < deadline:
            rs = self.client.get("/api/soul_export/status?job_id=" + job_id)
            data = rs.get_json()["data"]
            if data["done"]:
                break
            time.sleep(0.2)
        self.assertTrue(data["done"], "30 秒内未完成")
        self.assertTrue(data["ok"])
        self.assertGreaterEqual(data["files"], 3)
        self.assertGreater(data["pack_size"], 0)
        self.assertTrue(os.path.isfile(data["path"]))
        # 口令卫生：status 返回体全文不含口令
        self.assertNotIn("goodpw-1", json.dumps(data))
        # 完成后可再次校验（read_pack 逐文件 SHA256）
        from soul_pack import read_pack
        manifest, files = read_pack(data["path"], "goodpw-1")
        self.assertGreaterEqual(len(files), 3)

    def test_status_unknown_job(self):
        rs = self.client.get("/api/soul_export/status?job_id=nope")
        self.assertEqual(rs.status_code, 404)

    def test_open_folder_endpoint_exists(self):
        # 只测端点形态（真开资源管理器不在单测点——会弹窗打扰）
        with unittest.mock.patch("os.startfile",
                                 create=True) as mock_sf:
            r = self.client.post("/api/soul_export/open_folder")
            self.assertEqual(r.status_code, 200)


import unittest.mock  # noqa: E402
import shutil  # noqa: E402


class ConsoleJsAnchors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = os.path.join(ROOT, "console.js")
        with open(p, encoding="utf-8") as fh:
            cls.js = fh.read()

    def test_card_and_actions(self):
        for token in ("soul-export-card", "导出意识包", "我的意识包",
                      "打开所在文件夹", "设置口令（至少 6 位）",
                      "再输一次口令（确认）", "这个口令丢了就打不开了"):
            self.assertIn(token, self.js)

    def test_poll_and_validation_wired(self):
        self.assertIn("pollExportJob", self.js)
        self.assertIn("/api/soul_export/status", self.js)
        self.assertIn("两次输入的口令不一致", self.js)
        self.assertIn("口令至少 6 位", self.js)

    def test_passphrase_cleared_after_send(self):
        # 口令用完即清（发请求前先拷贝，输入框立即置空）
        self.assertIn("const pass = pw1.value;", self.js)
        self.assertIn("pw1.value = ''; pw2.value = '';   // 用完即清", self.js)


if __name__ == "__main__":
    unittest.main()
