# -*- coding: utf-8 -*-
"""本地小脑按需拉起器单测（老板 2026-11-30「书桌与书」口径）。

一律 mock：绝不真起 ollama、绝不真加载模型。
锚点：闸拦截时不拉起；闸放行才拉；端口已在听不重复起进程；
拉起失败要人话原因；只读探针失败按 fail-open。
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import heavy_load
import local_model_launcher as lml


class GateBlockTests(unittest.TestCase):

    def test_blocked_returns_false_with_reason(self):
        fake_guard = {"blocked": True, "reasons": ["内存 85% >= 80%"],
                      "hard": True, "ram_pct": 85, "vram_free_gb": 6.0,
                      "fullscreen": False, "whitelist": []}
        with mock.patch.object(heavy_load, "guard", return_value=fake_guard), \
                mock.patch.object(lml, "_start_ollama") as m_start, \
                mock.patch.object(lml, "warm_model") as m_warm:
            ok, msg = lml.ensure_local_ready()
        self.assertFalse(ok)
        self.assertIn("本地小脑已休眠", msg)
        self.assertIn("内存 85%", msg)
        m_start.assert_not_called()      # 闸拦了绝不起进程
        m_warm.assert_not_called()

    def test_allowed_but_process_missing(self):
        fake_guard = {"blocked": False, "reasons": [], "hard": False,
                      "ram_pct": 40, "vram_free_gb": 6.0,
                      "fullscreen": False, "whitelist": []}
        with mock.patch.object(heavy_load, "guard", return_value=fake_guard), \
                mock.patch.object(lml, "_start_ollama", return_value=False):
            ok, msg = lml.ensure_local_ready()
        self.assertFalse(ok)
        self.assertIn("起不来", msg)

    def test_allowed_but_warm_fails(self):
        fake_guard = {"blocked": False, "reasons": [], "hard": False,
                      "ram_pct": 40, "vram_free_gb": 6.0,
                      "fullscreen": False, "whitelist": []}
        with mock.patch.object(heavy_load, "guard", return_value=fake_guard), \
                mock.patch.object(lml, "_start_ollama", return_value=True), \
                mock.patch.object(lml, "warm_model", return_value=False):
            ok, msg = lml.ensure_local_ready()
        self.assertFalse(ok)
        self.assertIn("加载失败", msg)

    def test_happy_path(self):
        fake_guard = {"blocked": False, "reasons": [], "hard": False,
                      "ram_pct": 40, "vram_free_gb": 6.0,
                      "fullscreen": False, "whitelist": []}
        with mock.patch.object(heavy_load, "guard", return_value=fake_guard), \
                mock.patch.object(lml, "_start_ollama", return_value=True), \
                mock.patch.object(lml, "warm_model", return_value=True):
            ok, msg = lml.ensure_local_ready()
        self.assertTrue(ok)
        self.assertIn("已拉起", msg)
        self.assertIn("60s", msg)


class StartOllamaTests(unittest.TestCase):

    def test_already_listening_does_not_spawn(self):
        with mock.patch.object(lml, "_port_open", return_value=True), \
                mock.patch.object(lml.subprocess, "Popen") as m_popen:
            self.assertTrue(lml._start_ollama())
        m_popen.assert_not_called()

    def test_missing_exe_returns_false(self):
        with mock.patch.object(lml, "_port_open", return_value=False), \
                mock.patch.object(lml.os.path, "exists", return_value=False):
            self.assertFalse(lml._start_ollama())

    def test_spawn_uses_hidden_flag_and_waits_ready(self):
        calls = {"n": 0}

        def fake_open(*a, **k):
            calls["n"] += 1
            return calls["n"] > 1      # 第一次不在听，启动后算就绪

        with mock.patch.object(lml, "_port_open", side_effect=fake_open), \
                mock.patch.object(lml.os.path, "exists", return_value=True), \
                mock.patch.object(lml.subprocess, "Popen") as m_popen, \
                mock.patch.object(lml.time, "sleep", return_value=None):
            self.assertTrue(lml._start_ollama())
        m_popen.assert_called_once()
        args, kwargs = m_popen.call_args
        self.assertIn("serve", args[0])
        self.assertTrue(kwargs.get("creationflags", 0) & 0x08000000)

    def test_timeout_returns_false(self):
        # 第一次取时间是算截止时间（0），之后立刻跳到截止之后（1e9）
        ticks = iter([0, 10 ** 9, 10 ** 9, 10 ** 9])
        with mock.patch.object(lml, "_port_open", return_value=False), \
                mock.patch.object(lml.os.path, "exists", return_value=True), \
                mock.patch.object(lml.subprocess, "Popen"), \
                mock.patch.object(lml.time, "sleep", return_value=None), \
                mock.patch.object(lml.time, "time",
                                  side_effect=lambda: next(ticks, 10 ** 9)):
            # 截止时间已过 → 立即 False，不空转
            self.assertFalse(lml._start_ollama())


class WarmTests(unittest.TestCase):

    def test_warm_posts_keep_alive(self):
        fake_resp = mock.Mock(status_code=200)
        with mock.patch("requests.post", return_value=fake_resp) as m_post:
            self.assertTrue(lml.warm_model("m:1b", "http://127.0.0.1:11434"))
        payload = m_post.call_args.kwargs["json"]
        self.assertEqual(payload["keep_alive"], lml.KEEP_ALIVE)
        self.assertEqual(payload["model"], "m:1b")
        self.assertEqual(payload["prompt"], "")

    def test_warm_failure_returns_false(self):
        with mock.patch("requests.post", side_effect=RuntimeError("boom")):
            self.assertFalse(lml.warm_model())


class NoAutoStartAnchorTests(unittest.TestCase):
    """拉起器不许被自动调用：源码里只允许出现在 CLI 入口。"""

    def test_no_auto_call_outside_main(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        src = open(os.path.join(root, "local_model_launcher.py"),
                   encoding="utf-8").read()
        body, _, cli = src.partition('if __name__ == "__main__":')
        self.assertNotIn("ensure_local_ready(", body.split("def ensure_local_ready")[0])
        self.assertIn("ensure_local_ready(", cli)


if __name__ == "__main__":
    unittest.main()
