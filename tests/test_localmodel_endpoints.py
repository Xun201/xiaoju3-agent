"""批160 锚：本地模型驻留状态/休眠端点（模型驻留排查定论任务）。

- /api/localmodel/status：GET /api/ps 转人话（name/size_vram_mb/expires_at）；
- /api/localmodel/unload：对每个已载模型发 keep_alive=0 空生成=立即卸载；
- Lv.3 权限门（<3 一律 403）；
- Ollama 不可达=502 人话（不瞎兜底）。
mock requests 层（零真 Ollama 依赖——真链路已由开发机 11434 实测：
status 实抓 r1:1.5b 1115.2MB 驻留 → unload → models=[]）。
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import xiaoju3_dashboard as dashboard
import main


class _FakeResp:
    def __init__(self, payload, ok=True):
        self._payload = payload
        self.ok = ok

    def json(self):
        return self._payload


class LocalModelStatusTests(unittest.TestCase):
    """status 端点：ps 转人话 + 权限门。"""

    def setUp(self):
        self.client = dashboard.app.test_client()

    @staticmethod
    def _lv(ctx=4):
        return mock.patch.object(main.permission_manager, "level_value",
                                 return_value=ctx)

    def test_status_maps_models(self):
        """ps 模型映射：name/size_vram_mb/expires_at/合计。"""
        ps_payload = {"models": [
            {"name": "deepseek-r1:1.5b", "size_vram": 1115.2 * 1048576,
             "expires_at": "2319-02-26T23:15:47+08:00"},
            {"name": "qwen2.5:1.5b", "size_vram": 996 * 1048576,
             "expires_at": None},
        ]}
        import requests as _rq
        with self._lv(), \
                mock.patch.object(_rq, "get",
                                  return_value=_FakeResp(ps_payload)):
            r = self.client.get("/api/localmodel/status")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()["data"]
        self.assertEqual(d["resident_count"], 2)
        self.assertEqual(d["models"][0]["name"], "deepseek-r1:1.5b")
        self.assertAlmostEqual(d["models"][0]["size_vram_mb"], 1115.2, 1)
        self.assertGreater(d["total_vram_mb"], 2000)

    def test_status_permission_denied(self):
        """Lv<3：403（改模型运行态属敏感操作）。"""
        with self._lv(1):
            r = self.client.get("/api/localmodel/status")
        self.assertEqual(r.status_code, 403)

    def test_status_ollama_down_502(self):
        """Ollama 不可达：502 人话（不瞎兜底）。"""
        import requests as _rq
        with self._lv(), \
                mock.patch.object(_rq, "get",
                                  side_effect=ConnectionError("refused")):
            r = self.client.get("/api/localmodel/status")
        self.assertEqual(r.status_code, 502)
        self.assertIn("不可达", r.get_json()["error"])


class LocalModelUnloadTests(unittest.TestCase):
    """unload 端点：keep_alive=0 空生成=卸载。"""

    def setUp(self):
        self.client = dashboard.app.test_client()

    @staticmethod
    def _lv(ctx=4):
        return mock.patch.object(main.permission_manager, "level_value",
                                 return_value=ctx)

    def test_unload_sends_keep_alive_zero(self):
        """对每个已载模型发 keep_alive=0 空生成；返回 unloaded 名单。"""
        import requests as _rq
        ps_payload = {"models": [{"name": "deepseek-r1:1.5b",
                                  "size_vram": 1115.2 * 1048576}]}
        calls = []

        def fake_post(url, json=None, timeout=None):
            calls.append((url, json))
            if url.endswith("/api/ps"):
                return _FakeResp(ps_payload)
            return _FakeResp({"done": True})

        with self._lv(), \
                mock.patch.object(_rq, "post", side_effect=fake_post), \
                mock.patch.object(_rq, "get",
                                  return_value=_FakeResp(ps_payload)):
            r = self.client.post("/api/localmodel/unload")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()["data"]
        self.assertEqual(d["unloaded"], ["deepseek-r1:1.5b"])
        gen = [c for c in calls if c[0].endswith("/api/generate")]
        self.assertEqual(len(gen), 1)
        self.assertEqual(gen[0][1]["keep_alive"], 0)
        self.assertEqual(gen[0][1]["model"], "deepseek-r1:1.5b")

    def test_unload_permission_denied(self):
        """Lv<3：403。"""
        with self._lv(2):
            r = self.client.post("/api/localmodel/unload")
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main()
