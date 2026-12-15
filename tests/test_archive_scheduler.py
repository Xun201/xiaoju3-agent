# -*- coding: utf-8 -*-
"""批T18：归档调度器测试——默认值/自定义时间/补跑只一次/开关/状态可读。"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import archive_scheduler as arch  # noqa: E402


class T18ArchiveSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="xj3_arch_t18_")
        self.cfg = os.path.join(self.dir, "archive_schedule.json")
        self.st = os.path.join(self.dir, "archive_state.json")

    def test_1_default_time_is_0300(self):
        """缺配置 → 引导默认：enabled=True、time=03:00。"""
        cfg = arch.load_config(self.cfg)
        self.assertTrue(cfg["enabled"])
        self.assertEqual(cfg["time"], "03:00")
        with open(self.cfg, encoding="utf-8") as f:
            on_disk = json.load(f)
        self.assertEqual(on_disk["time"], "03:00")

    def test_2_custom_time_and_catchup_once(self):
        """自定义时间生效；错过补跑只补一次（两次启动模拟）。"""
        job = {"name": "j1", "enabled": True, "time": "04:30",
               "command": ["cmd"]}
        cfg = {"enabled": True, "time": "04:30", "jobs": [job]}
        with open(self.cfg, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        state = {"jobs": {"j1": {"last_success_date": "2026-12-06"}}}
        with open(self.st, "w", encoding="utf-8") as f:
            json.dump(state, f)
        now = datetime(2026, 12, 7, 9, 0)   # 已过 04:30、机器刚开机场景
        due, why = arch.compute_due(job, state["jobs"]["j1"], now)
        self.assertTrue(due)
        self.assertEqual(why, "due-catchup")
        # 第一次滴答跑完（成功）→ 今日已成功
        arch.tick(now_dt=now, config_path=self.cfg, state_path=self.st,
                  do_run=True)
        st = arch.load_state(self.st)
        self.assertEqual(st["jobs"]["j1"]["last_success_date"], "2026-12-07")
        # 第二次「启动」：同状态再判 → 不再补
        due2, why2 = arch.compute_due(
            job, arch.load_state(self.st)["jobs"]["j1"], now)
        self.assertFalse(due2)
        self.assertEqual(why2, "already-ran-today")

    def test_3_disabled_never_due(self):
        """总开关关闭 → 永不触发。"""
        job = {"name": "j1", "enabled": True, "time": "03:00",
               "command": ["cmd"]}
        cfg = {"enabled": False, "time": "03:00", "jobs": [job]}
        with open(self.cfg, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        now = datetime(2026, 12, 7, 23, 0)
        s = arch.tick(now_dt=now, config_path=self.cfg, state_path=self.st,
                      do_run=True)
        self.assertEqual(s["jobs"][0]["reason"], "disabled")
        self.assertFalse(s["jobs"][0]["due"])

    def test_4_failure_reason_and_backoff(self):
        """失败原因可读（不静默吞）；退避期内不重试。"""
        job = {"name": "bad", "enabled": True, "time": "03:00",
               "command": ["this-cmd-does-not-exist-xyz"]}
        cfg = {"enabled": True, "time": "03:00", "jobs": [job]}
        with open(self.cfg, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        now = datetime(2026, 12, 7, 23, 0)
        s = arch.tick(now_dt=now, config_path=self.cfg, state_path=self.st,
                      do_run=True)
        row = s["jobs"][0]
        self.assertIn("ran-failed", row["reason"])
        st = arch.load_state(self.st)
        self.assertIn("failed", st["jobs"]["bad"]["last_result"])
        due, why = arch.compute_due(job, st["jobs"]["bad"], now)
        self.assertFalse(due)
        self.assertEqual(why, "retry-backoff")

    def test_5_state_readable_and_success_recorded(self):
        """上次运行时间/成败能读出来（状态文件 round-trip）。"""
        job = {"name": "okj", "enabled": True, "time": "03:00",
               "command": ["cmd"]}
        cfg = {"enabled": True, "time": "03:00", "jobs": [job]}
        with open(self.cfg, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        now = datetime(2026, 12, 7, 23, 0)
        with mock.patch.object(arch, "run_job", return_value=(True, "exit=0")):
            s = arch.tick(now_dt=now, config_path=self.cfg,
                          state_path=self.st, do_run=True)
        st = arch.load_state(self.st)
        self.assertEqual(st["jobs"]["okj"]["last_result"], "success")
        self.assertEqual(st["jobs"]["okj"]["last_success_date"], "2026-12-07")
        self.assertTrue(s["jobs"][0]["last_success_ts"])

    def test_6_tailscale_ip_classifier(self):
        """100.64.0.0/10 判定：段内真、段外假、坏值假。"""
        self.assertTrue(arch._is_tailscale_ip("100.101.1.20"))
        self.assertTrue(arch._is_tailscale_ip("100.64.0.1"))
        self.assertTrue(arch._is_tailscale_ip("100.127.255.255"))
        self.assertFalse(arch._is_tailscale_ip("100.63.255.255"))
        self.assertFalse(arch._is_tailscale_ip("100.128.0.1"))
        self.assertFalse(arch._is_tailscale_ip("192.168.31.50"))
        self.assertFalse(arch._is_tailscale_ip("not-an-ip"))


if __name__ == "__main__":
    unittest.main()
