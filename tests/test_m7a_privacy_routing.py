# -*- coding: utf-8 -*-
"""批96 锚：M7-A 隐私三级分流 + 六因子路由（架构 V3 5.5/5.6）。

四因子→六因子：能力硬门槛 × res × reputation × affinity × **privacy_gate（新增，硬门槛）** × **cost_factor（新增，软项）**。
每次派发的决策依据写进事件库（老板令：每笔算力消耗有据可查）。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_state import mesh_scheduler as MS  # noqa: E402


def _dev(name="orangepi-3b", caps=("sensor.poll",), online=True, rep=1.0,
         res=None, hist=()):
    return {"device": name, "online": online, "caps_expired": False,
            "caps_effective": list(caps), "reputation": rep,
            "res": res or {"cpu_idle": 60, "mem_free_mb": 1024, "load1": 1.0},
            "_last_done_caps": list(hist)}


def _task(cap="sensor.poll", privacy=None):
    t = {"cap": cap, "meta": {}}
    if privacy:
        t["meta"]["privacy"] = privacy
    return t


class PrivacyGateTests(unittest.TestCase):
    """隐私硬门槛（S3 fail-closed）。"""

    def test_s3_blocks_remote_device(self):
        s, dev = MS.score_device(_dev("orangepi-3b"), _task(privacy="S3"))
        self.assertIsNone(s, "S3 任务派给非本机=必须出局")

    def test_s3_allows_local(self):
        s, dev = MS.score_device(_dev("pc-master"), _task(privacy="S3"))
        self.assertIsNotNone(s)

    def test_s1_s2_allow_remote(self):
        for lv in ("S1", "S2"):
            s, _ = MS.score_device(_dev("orangepi-3b"), _task(privacy=lv))
            self.assertIsNotNone(s, f"{lv} 任务应允许远端")

    def test_default_is_conservative_s2(self):
        self.assertEqual(MS._privacy_gate({"cap": "x", "meta": {}}), "S2")
        self.assertEqual(MS._privacy_gate({"cap": "x", "meta": {"privacy": "S9"}}), "S2",
                         "非法等级必须回落 S2 不放宽")

    def test_gate_parses_declared_level(self):
        self.assertEqual(MS._privacy_gate({"cap": "x", "meta": {"privacy": "S3"}}), "S3")


class CostFactorTests(unittest.TestCase):
    """成本软项（本地优先）。"""

    def test_local_scores_higher_than_remote(self):
        t = _task(privacy="S1")
        s_local, _ = MS.score_device(_dev("pc-master"), t)
        s_remote, _ = MS.score_device(_dev("orangepi-3b"), t)
        self.assertGreater(s_local, s_remote, "同能力下本地执行应得分更高（成本软项）")

    def test_remote_discount_value(self):
        self.assertEqual(MS._cost_factor("orangepi-3b"), 0.85)
        self.assertEqual(MS._cost_factor("pc-master"), 1.0)


class DecisionAuditTests(unittest.TestCase):
    """决策依据入事件库（老板令：每笔算力消耗有据可查）。"""

    def test_pick_decision_written_to_events(self):
        log = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "_dev", "agent_events.jsonl")
        before = os.path.getsize(log) if os.path.exists(log) else 0
        view = {"devices": [_dev("pc-master"), _dev("orangepi-3b")]}
        dev = MS.pick_device(_task(privacy="S1"), view=view)
        self.assertIsNotNone(dev)
        after = os.path.getsize(log) if os.path.exists(log) else 0
        self.assertGreater(after, before, "派发决策必须落事件库")


if __name__ == "__main__":
    unittest.main()
