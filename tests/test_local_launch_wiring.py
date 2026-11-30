# -*- coding: utf-8 -*-
"""断网按需拉起接线测试（老板 2026-11-30 拍板）。

锚点：
- 本地在线 → 直接可用，不碰拉起器；
- 本地不在但云端通 → 不拉起（省显存）；
- 本地不在且云端不通 → 请求拉起器，拉起成功再复探；
- 拉起器拒绝（四合一 HOLD）→ 返回不可用，绝不硬拉；
- 两个调用点都走 _probe_local_with_launch。
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import brain
import local_model_launcher as lml


def _clear_cloud_cache():
    brain._cloud_probe_cache["at"] = 0.0
    brain._cloud_probe_cache["reachable"] = True


class CloudReachableTests(unittest.TestCase):

    def setUp(self):
        _clear_cloud_cache()

    def test_tcp_ok_returns_true(self):
        with mock.patch.object(brain.socket, "create_connection") as m_conn, \
                mock.patch.object(brain, "CLOUD_KEY", "sk-test"), \
                mock.patch.object(brain, "CLOUD_URL",
                                  "https://api.deepseek.com/chat/completions"):
            m_conn.return_value.__enter__ = lambda s: s
            m_conn.return_value.__exit__ = lambda *a: False
            self.assertTrue(brain._cloud_reachable())

    def test_tcp_fail_returns_false(self):
        with mock.patch.object(brain.socket, "create_connection",
                               side_effect=OSError("no route")), \
                mock.patch.object(brain, "CLOUD_KEY", "sk-test"), \
                mock.patch.object(brain, "CLOUD_URL",
                                  "https://api.deepseek.com/chat/completions"):
            self.assertFalse(brain._cloud_reachable())

    def test_no_key_counts_as_unreachable(self):
        with mock.patch.object(brain, "CLOUD_KEY", ""):
            self.assertFalse(brain._cloud_reachable())

    def test_result_is_cached(self):
        _clear_cloud_cache()
        with mock.patch.object(brain.socket, "create_connection") as m_conn, \
                mock.patch.object(brain, "CLOUD_KEY", "sk-test"), \
                mock.patch.object(brain, "CLOUD_URL",
                                  "https://api.deepseek.com/chat"):
            m_conn.side_effect = OSError("down")
            brain._cloud_reachable()
            brain._cloud_reachable()
        self.assertEqual(m_conn.call_count, 1, "30 秒内只探一次")


class ProbeWithLaunchTests(unittest.TestCase):

    def setUp(self):
        _clear_cloud_cache()

    def test_local_online_skips_launcher(self):
        with mock.patch.object(brain, "probe_local", return_value=True), \
                mock.patch.object(lml, "ensure_local_ready") as m_launch:
            self.assertTrue(brain._probe_local_with_launch())
        m_launch.assert_not_called()

    def test_local_offline_but_cloud_ok_no_launch(self):
        with mock.patch.object(brain, "probe_local", return_value=False), \
                mock.patch.object(brain, "_cloud_reachable", return_value=True), \
                mock.patch.object(lml, "ensure_local_ready") as m_launch:
            self.assertFalse(brain._probe_local_with_launch())
        m_launch.assert_not_called()

    def test_offline_triggers_launcher_and_reprobes(self):
        calls = {"n": 0}

        def fake_probe():
            calls["n"] += 1
            return calls["n"] > 1      # 拉起后复探成功

        with mock.patch.object(brain, "probe_local", side_effect=fake_probe), \
                mock.patch.object(brain, "_cloud_reachable", return_value=False), \
                mock.patch.object(lml, "ensure_local_ready",
                                  return_value=(True, "已拉起")) as m_launch:
            self.assertTrue(brain._probe_local_with_launch())
        m_launch.assert_called_once()

    def test_offline_launcher_refuses_by_gate(self):
        with mock.patch.object(brain, "probe_local", return_value=False), \
                mock.patch.object(brain, "_cloud_reachable", return_value=False), \
                mock.patch.object(
                    lml, "ensure_local_ready",
                    return_value=(False, "当前电脑在忙，本地小脑已休眠（内存 85% >= 80%）")):
            self.assertFalse(brain._probe_local_with_launch())

    def test_launcher_exception_fails_open(self):
        with mock.patch.object(brain, "probe_local", return_value=False), \
                mock.patch.object(brain, "_cloud_reachable", return_value=False), \
                mock.patch.object(lml, "ensure_local_ready",
                                  side_effect=RuntimeError("boom")):
            self.assertFalse(brain._probe_local_with_launch())


class GateDependencyTests(unittest.TestCase):
    """拉起器必须强依赖四合一闸：HOLD 时 ensure_local_ready 直接拒绝。"""

    def test_gate_blocks_before_any_spawn(self):
        fake_guard = {"blocked": True, "reasons": ["可用显存 1.0GB <= 2.0GB"],
                      "hard": False}
        with mock.patch.object(brain, "probe_local", return_value=False), \
                mock.patch.object(brain, "_cloud_reachable", return_value=False), \
                mock.patch.object(lml.heavy_load, "guard",
                                  return_value=fake_guard), \
                mock.patch.object(lml, "_start_ollama") as m_start:
            self.assertFalse(brain._probe_local_with_launch())
        m_start.assert_not_called()


class WiringAnchorTests(unittest.TestCase):

    def test_both_call_sites_use_launch_probe(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        src = open(os.path.join(root, "brain.py"), encoding="utf-8").read()
        self.assertEqual(src.count("local_online = _probe_local_with_launch()"), 2)
        self.assertNotIn("local_online = probe_local()", src)


if __name__ == "__main__":
    unittest.main()
