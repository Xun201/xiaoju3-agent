# -*- coding: utf-8 -*-
"""板端值班（_ops/standby/xj3_standby.py）批193 回归锚。

锚的是什么（每条都对应老板 2026-11-27 的拍板）：
  1. 四个判定常量原值不许被 --fast 改掉（60 / 2 / 3 / 5）；
  2. --fast 只压缩窗口：3 秒一轮、3 次失败进值班；
  3. 进值班后真接管「定时提醒」——到点落日志 + 写 QQ 排队回执；
  4. 交还摘要里带「触发 N 条提醒」；
  5. 生产目录判定（--fast 硬拒的依据）按目录名与安装标记认，不写死盘符。

全部离线：心跳与整网判定都用假函数替掉，不出网、不开端口、不碰生产。
"""
import importlib.util
import json
import os
import shutil
import tempfile
import unittest

_MOD_PATH = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "_ops", "standby", "xj3_standby.py")


def _load_module():
    spec = importlib.util.spec_from_file_location("xj3_standby_anchor", _MOD_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestJudgeConstantsFrozen(unittest.TestCase):
    """常量原值锚：--fast 只许覆盖运行期阈值，不许改模块常量。"""

    def test_real_mode_constants_unchanged(self):
        m = _load_module()
        self.assertEqual(m.PROBE_INTERVAL, 60)
        self.assertEqual(m.FAIL_SUSPECT, 2)
        self.assertEqual(m.FAIL_CONFIRM, 3)
        self.assertEqual(m.RECOVER_NEED, 5)

    def test_fast_preset_compress_only(self):
        m = _load_module()
        self.assertEqual(m.FAST_PRESET["interval"], 3)
        self.assertEqual(m.FAST_PRESET["confirm"], 3)
        self.assertLess(m.FAST_PRESET["interval"], m.PROBE_INTERVAL)
        # --fast 不许比真实模式更宽松：确认阈值不许大于真实值
        self.assertLessEqual(m.FAST_PRESET["confirm"], m.FAIL_CONFIRM)


class TestProductionGuard(unittest.TestCase):
    """--fast 硬拒依据：认生产目录不靠盘符。"""

    def test_segment_name_hits(self):
        m = _load_module()
        ok, why = m.is_production_dir(os.path.join("F:" + os.sep, "XUNandxiaoju3",
                                                   "agent_state"))
        self.assertTrue(ok, why)

    def test_repo_path_misses(self):
        m = _load_module()
        ok, why = m.is_production_dir(os.path.join(
            os.path.dirname(_MOD_PATH), ".."))
        self.assertFalse(ok, why)

    def test_env_override_hits(self):
        m = _load_module()
        tmp = tempfile.mkdtemp(prefix="xj3guard_")
        try:
            ok, _ = m.is_production_dir(os.path.join(tmp, "sub"), tmp)
            self.assertTrue(ok)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestFastStandbyTakesOverReminders(unittest.TestCase):
    """--fast 演练：9 秒进值班 → 提醒真触发 → 电脑回来交还并报数。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3standby_")
        self.m = _load_module()
        self.log = self.m.Logger(self.tmp)
        self.notifier = self.m.Notifier(self.log, self.tmp, "")
        rem_path = os.path.join(self.tmp, "reminders.json")
        with open(rem_path, "w", encoding="utf-8") as f:
            json.dump({"reminders": [{"at": "00:00", "text": "演练提醒"}]},
                      f, ensure_ascii=False)
        self.queue_dir = os.path.join(self.tmp, "qq")
        self.reminders = self.m.ReminderDesk(self.log, self.notifier,
                                             rem_path, self.queue_dir)
        th = dict(self.m.FAST_PRESET)
        th["fast"] = True
        self.engine = self.m.StandbyEngine(self.log, self.notifier,
                                           "192.0.2.1", 3,
                                           thresholds=th,
                                           reminders=self.reminders)
        # 替掉出网判定：先全失败，后全成功
        self.hb_ok = False
        self.m.network_ok = lambda: (True, "test-net")
        self.m.verify_heartbeat = lambda ip, timeout=8: (
            (True, "code=200 test") if self.hb_ok else (False, "test-fail"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_enter_standby_and_fire_reminder(self):
        for _ in range(self.m.FAST_PRESET["confirm"]):
            self.engine.tick()
        self.assertEqual(self.engine.state, self.m.STATE_STANDBY)
        self.assertEqual(self.reminders.fired, 1)
        qp = os.path.join(self.queue_dir, "qq-queue.jsonl")
        self.assertTrue(os.path.exists(qp), "值班提醒必须落 QQ 排队文件")
        with open(qp, "r", encoding="utf-8") as f:
            rec = json.loads(f.readline())
        self.assertEqual(rec["reply"], "电脑离线，稍后处理")
        self.assertEqual(rec["text"], "演练提醒")

    def test_reminder_not_repeated_same_day(self):
        for _ in range(self.m.FAST_PRESET["confirm"]):
            self.engine.tick()
        self.engine.tick()
        self.engine.tick()
        self.assertEqual(self.reminders.fired, 1, "同一天只许提醒一次")

    def test_leave_standby_reports_reminders(self):
        for _ in range(self.m.FAST_PRESET["confirm"]):
            self.engine.tick()
        self.hb_ok = True
        for _ in range(self.m.FAST_PRESET["recover"]):
            self.engine.tick()
        self.assertEqual(self.engine.state, self.m.STATE_ONLINE)
        events = os.path.join(self.tmp, "notify-events.jsonl")
        with open(events, "r", encoding="utf-8") as f:
            recs = [json.loads(x) for x in f if x.strip()]
        exits = [r for r in recs if r.get("kind") == "standby_exit"]
        self.assertEqual(len(exits), 1, "交还只许报一次")
        self.assertEqual(exits[0].get("reminders_fired"), 1)
        self.assertIn("触发 1 条提醒", exits[0]["text"])

    def test_snapshot_exposes_fast_and_reminders(self):
        snap = self.engine.snapshot()
        self.assertTrue(snap["fast"])
        self.assertEqual(snap["reminders_fired"], 0)


if __name__ == "__main__":
    unittest.main()
