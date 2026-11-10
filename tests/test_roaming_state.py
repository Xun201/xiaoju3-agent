# -*- coding: utf-8 -*-
"""#371 状态漫游端点测试（批84 巡航 tick3）。

覆盖：creator 200 三段聚合 / 访客 403 / 身份链异常 403 / 只读无副作用。
全部 tmp + mock，零碰生产。
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import xiaoju3_dashboard as dashboard


class RoamingStateTests(unittest.TestCase):
    """GET /api/roaming/state：瘦端只读漫游聚合（#371）。"""

    def setUp(self):
        self.client = dashboard.app.test_client()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        p = mock.patch.object(dashboard.paths, "DATA_ROOT", self._tmp.name)
        p.start()
        self.addCleanup(p.stop)
        # dashboard 顶层 from xiaoju3 import 的模块级常量（L87/L1853）——
        # _read_console_history 读 HISTORY_FILE，ui_pref 读 AGENT_STATE_DIR
        pp = mock.patch.object(dashboard, "AGENT_STATE_DIR", self._tmp.name)
        pp.start()
        self.addCleanup(pp.stop)
        pp2 = mock.patch.object(
            dashboard, "HISTORY_FILE",
            os.path.join(self._tmp.name, "agent_state",
                         "history_console.json"))
        pp2.start()
        self.addCleanup(pp2.stop)
        # 种历史 + ui_pref + 记忆库
        agent_state = os.path.join(self._tmp.name, "agent_state")
        os.makedirs(agent_state, exist_ok=True)
        with open(os.path.join(agent_state, "history_console.json"), "w",
                  encoding="utf-8") as f:
            json.dump([{"role": "user", "content": "漫游预览测试",
                        "ts": "2026-11-10 10:00:00"}], f, ensure_ascii=False)
        with open(os.path.join(self._tmp.name, "ui_pref.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"sidebar_w": 320, "exit": "ask"}, f)

    @staticmethod
    def _ident_ctx(ident):
        from agent_state import identity_manager
        return mock.patch.object(identity_manager, "current_identity",
                                 return_value=ident)

    def test_creator_gets_full_snapshot(self):
        """creator：三段聚合（历史摘要/ui_pref/记忆统计）。"""
        with self._ident_ctx("ID-000001"):
            r = self.client.get("/api/roaming/state")
        self.assertEqual(r.status_code, 200)
        d = r.get_json()["data"]
        self.assertEqual(d["history_summary"][0]["preview"], "漫游预览测试")
        self.assertEqual(d["ui_pref"].get("sidebar_w"), 320)
        self.assertIn("total", d["memory_stats"])

    def test_guest_403(self):
        """访客（含中继豁免路径）：403——漫游数据比单页历史更敏。"""
        import xiaoju3_dashboard as _dash
        with self._ident_ctx(None):
            r = self.client.get(
                "/api/roaming/state",
                headers={_dash.RELAY_VIA_HEADER: "relay"})
        self.assertEqual(r.status_code, 403)

    def test_identity_chain_broken_403(self):
        """身份链异常 fail-closed 403。"""
        from agent_state import identity_manager
        with mock.patch.object(identity_manager, "current_identity",
                               side_effect=RuntimeError("broken")):
            r = self.client.get("/api/roaming/state")
        self.assertEqual(r.status_code, 403)

    def test_readonly_no_side_effect(self):
        """只读语义：调用前后 agent_state 文件零变化（M4 冻结口径）。"""
        agent_state = os.path.join(self._tmp.name, "agent_state")
        before = {n: os.path.getmtime(os.path.join(agent_state, n))
                  for n in os.listdir(agent_state)}
        with self._ident_ctx("ID-000001"):
            self.client.get("/api/roaming/state")
        after = {n: os.path.getmtime(os.path.join(agent_state, n))
                 for n in os.listdir(agent_state)}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
