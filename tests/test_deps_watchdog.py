# -*- coding: utf-8 -*-
"""P1 本地依赖看门狗（2026-11-05 老板批复，产品化加固批）。

契约：
- probe_deps：Hindsight(9077)/Ollama(11434) 探活，节流 5 分钟（窗口内
  返回缓存 changed=False）；首探建立基线（changed 恒 False——首次不
  算翻转）；状态翻转打日志；
- 状态落 deps_watchdog.json（get_status 轻读不触发网络）；
- heartbeat_tick：翻转+掉线 → 告警串；自身任何异常 → None（绝不拖垮
  心跳——看门狗挂了不能把主人也挂了）。
"""

import os
import tempfile
import unittest
from unittest import mock

import deps_watchdog as dw


class WatchdogTests(unittest.TestCase):
    def setUp(self):
        self._orig_file = dw._STATE_FILE
        dw._STATE_FILE = os.path.join(tempfile.mkdtemp(), "wd.json")
        dw._last_state = {}
        dw._last_probe = 0.0

    def tearDown(self):
        dw._STATE_FILE = self._orig_file

    @staticmethod
    def _resp(code):
        m = mock.Mock()
        m.status_code = code
        return m

    def test_up_down_flip_lifecycle(self):
        with mock.patch.object(dw.requests, "get",
                               return_value=self._resp(200)):
            r1 = dw.probe_deps(force=True)
        self.assertTrue(all(v["up"] for v in r1.values()))
        self.assertTrue(all(not v["changed"] for v in r1.values()))

        with mock.patch.object(dw.requests, "get",
                               side_effect=Exception("down")):
            r2 = dw.probe_deps(force=True)
        self.assertFalse(any(v["up"] for v in r2.values()))
        self.assertTrue(all(v["changed"] for v in r2.values()))

        with mock.patch.object(dw.requests, "get",
                               return_value=self._resp(200)):
            r3 = dw.probe_deps(force=True)
        self.assertTrue(all(v["up"] for v in r3.values()))
        self.assertTrue(all(v["changed"] for v in r3.values()))   # down→up

    def test_throttle_window_cached(self):
        with mock.patch.object(dw.requests, "get",
                               return_value=self._resp(200)) as mg:
            dw.probe_deps(force=True)
            dw.probe_deps()          # 节流窗口内：零网络
            dw.probe_deps()
        self.assertEqual(mg.call_count, len(dw.DEPS))

    def test_state_file_persisted(self):
        with mock.patch.object(dw.requests, "get",
                               return_value=self._resp(200)):
            dw.probe_deps(force=True)
        self.assertTrue(os.path.exists(dw._STATE_FILE))
        st = dw.get_status()
        self.assertTrue(all(v["up"] for v in st.values()))

    def test_heartbeat_tick_never_raises(self):
        with mock.patch.object(dw, "probe_deps",
                               side_effect=RuntimeError("x")):
            self.assertIsNone(dw.heartbeat_tick())

    def test_deps_list_frozen(self):
        """依赖清单锚：Hindsight+Ollama（2026-11-05 重嵌事故两主角）。"""
        self.assertEqual(set(dw.DEPS), {"hindsight", "ollama"})


if __name__ == "__main__":
    unittest.main()
