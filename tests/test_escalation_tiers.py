# -*- coding: utf-8 -*-
"""例外升级三级 · 七场景正式测试锚（2026-12-10 老板拍板「做」）。

锁死七件事：
  ① 自愈：healed 路由不入队不通知
  ② 攒批条数：同类 5 条 → 只发 1 条摘要「X 类问题出现 5 次」
  ③ 攒批时间窗：只 2 条但超 30 分钟 → 也发
  ④ 静默窗：窗内 0 发（只攒），窗结束合并成 1 条
  ⑤ 升级：urgent → 立刻弹，不入队
  ⑥ 持久化：模块重载（模拟重启）后队列不丢
  ⑦ 总开关关 → 回旧行为（每条立刻通知，不入队）

全部桩化：notify_owner / in_quiet_hours 挂在 proactive 模块属性上，
队列落 tempfile——不发真 QQ、不写真实 agent_state。
"""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_SPEC = importlib.util.spec_from_file_location(
    "escalation_tiers_under_test",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "agent_state", "escalation_tiers.py"))


def _fresh_module():
    """新载一份引擎（模拟进程重启，验证持久化）。"""
    mod = importlib.util.module_from_spec(_SPEC)
    _SPEC.loader.exec_module(mod)
    return mod


class EscalationTiersTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.sent = []
        self.ET = _fresh_module()
        self.ET._queue_path = lambda: os.path.join(self.tmp, "escalation_queue.json")
        import proactive as P
        self._P = P
        self._orig_notify = P.notify_owner
        self._orig_quiet = P.in_quiet_hours
        P.notify_owner = lambda text, kind="sense", dedupe_key=None, now=None: (
            self.sent.append(text), {"sent": True, "why": "stub"})[1]
        P.in_quiet_hours = lambda now: False
        self.now = datetime.now()

    def tearDown(self):
        self._P.notify_owner = self._orig_notify
        self._P.in_quiet_hours = self._orig_quiet
        import rhythm_learn as R
        R.USE_LEARNED_QUIET_WINDOW = True

    def test_01_healed_route(self):
        r = self.ET.submit({"kind": "net_reconnect", "text": "网络重连成功"},
                           now=self.now, healed=True)
        q = self.ET.load_queue()
        self.assertEqual(r, {"route": "healed"})
        self.assertEqual(len(q["items"]), 0)
        self.assertEqual(len(self.sent), 0)

    def test_05_escalate_immediate(self):
        r = self.ET.submit({"kind": "db_delete", "text": "要删生产库，请确认",
                            "urgent": True}, now=self.now)
        q = self.ET.load_queue()
        self.assertEqual(r["route"], "escalate")
        self.assertTrue(r["sent"])
        self.assertEqual(len(q["items"]), 0)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("需你处理", self.sent[0])

    def test_02_batch_count_flush_merges_same_class(self):
        for i in range(5):
            self.ET.submit({"kind": "sync_fail", "text": "记忆同步失败 #%d" % i},
                           now=self.now)
        q = self.ET.load_queue()
        self.assertEqual(len(self.sent), 1, "5 条同类必须合并成一条")
        self.assertIn("「sync_fail」类问题出现 5 次", self.sent[0])
        self.assertEqual(len(q["items"]), 0, "发出后队列清空")

    def test_03_batch_time_window_flush(self):
        self.ET.submit({"kind": "slow_api", "text": "接口慢 #1"}, now=self.now)
        q = self.ET.load_queue()
        q["opened_at"] = (self.now - timedelta(minutes=31)).isoformat(timespec="seconds")
        self.ET.save_queue(q)
        r = self.ET.flush(self.now + timedelta(minutes=31))
        self.assertTrue(r["flushed"])
        self.assertEqual(r["items"], 1)
        self.assertIn("接口慢 #1", self.sent[-1])

    def test_04_quiet_window_holds_then_releases(self):
        P = self._P
        P.in_quiet_hours = lambda now: True
        night = self.now.replace(hour=23, minute=30)
        for i in range(10):
            self.ET.submit({"kind": "night_noise", "text": "夜间小问题 %d" % i},
                           now=night)
        held = len(self.sent)
        nf = self.ET.flush(night + timedelta(minutes=5))
        self.assertEqual(nf.get("why"), "quiet_hours", "窗内只攒不发")
        self.assertEqual(len(self.sent), held, "静默窗内零发送")
        P.in_quiet_hours = lambda now: False
        r = self.ET.flush(self.now + timedelta(minutes=1))
        self.assertTrue(r["flushed"])
        self.assertIn("「night_noise」类问题出现 10 次", self.sent[-1])

    def test_06_persistence_survives_reload(self):
        self.ET.submit({"kind": "persist_a", "text": "A"}, now=self.now)
        self.ET.submit({"kind": "persist_b", "text": "B"}, now=self.now)
        ET2 = _fresh_module()   # 模拟进程重启：全新模块实例读同一队列文件
        ET2._queue_path = lambda: os.path.join(self.tmp, "escalation_queue.json")
        q = ET2.load_queue()
        self.assertEqual(len(q["items"]), 2)
        self.assertEqual(sorted({i["kind"] for i in q["items"]}),
                         ["persist_a", "persist_b"])

    def test_07_switch_off_reverts_to_old_behavior(self):
        self.ET.ESCALATION_TIERS_ENABLED = False
        try:
            r = self.ET.submit({"kind": "batchy", "text": "普通问题"},
                               now=self.now)
            q = self.ET.load_queue()
            self.assertEqual(r["route"], "off")
            self.assertTrue(r["sent"])
            self.assertEqual(len(q["items"]), 0, "关开关=不入队")
            self.assertEqual(len(self.sent), 1)
        finally:
            self.ET.ESCALATION_TIERS_ENABLED = True


if __name__ == "__main__":
    unittest.main()
