# -*- coding: utf-8 -*-
"""作息学习锚（批176 主线二）。

锁死四件事：
  ① 样本不足 → 保守回落「不打扰」（绝不在没数据时瞎主动）
  ② 只读时间戳，不读事件正文（隐私）
  ③ 静默小时能被正确识别（纯函数 + 临时文件，不碰真实数据）
  ④ 画像可落盘可回读，缺文件时 should_interrupt 保守返回 False
"""
import json
import os
import tempfile
import unittest

import rhythm_learn as R


class ReadHourCountsAnchors(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "events.jsonl")

    def _write(self, rows):
        with open(self.path, "w", encoding="utf-8", newline="\n") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    def test_counts_by_hour_and_days(self):
        self._write([
            {"timestamp": "2026-11-18T09:15:00", "category": "x"},
            {"timestamp": "2026-11-18T09:45:00", "category": "x"},
            {"timestamp": "2026-11-19T23:05:00", "category": "x"},
        ])
        counts, days = R.read_hour_counts(self.path)
        self.assertEqual(counts[9], 2)
        self.assertEqual(counts[23], 1)
        self.assertEqual(len(days), 2)

    def test_ignores_broken_lines_and_never_reads_body(self):
        self._write([{"timestamp": "2026-11-18T10:00:00",
                      "details": {"symptom": "不该被读到的正文"}}])
        with open(self.path, "a", encoding="utf-8", newline="\n") as f:
            f.write("这不是JSON\n")
        counts, _ = R.read_hour_counts(self.path)
        self.assertEqual(counts[10], 1, "坏行不应影响计数也不应抛错")

    def test_missing_file_returns_empty(self):
        counts, days = R.read_hour_counts(os.path.join(self.tmp, "nope.jsonl"))
        self.assertEqual(sum(counts), 0)
        self.assertEqual(days, set())


class BuildProfileAnchors(unittest.TestCase):
    def test_insufficient_sample_falls_back(self):
        counts = [0] * 24
        counts[9] = 5
        prof = R.build_profile(counts, day_count=1)
        self.assertFalse(prof["ok"], "样本不足必须判不成立")
        self.assertIn("保守", prof["reason"])
        ok, why = R.should_interrupt(prof, hour=9)
        self.assertFalse(ok, "没学到作息时绝不主动打扰")
        self.assertIn("还没学到", why)

    def test_quiet_hours_detected(self):
        counts = [0] * 24
        for h in range(11, 22):
            counts[h] = 100      # 白天活跃
        for h in (3, 4, 5):
            counts[h] = 1        # 深夜静默
        prof = R.build_profile(counts, day_count=10)
        self.assertTrue(prof["ok"])
        for h in (3, 4, 5):
            self.assertIn(h, prof["quiet_hours"], "%d 点应判静默" % h)
        self.assertIn(15, prof["active_hours"])

    def test_should_interrupt_reason_readable(self):
        counts = [0] * 24
        for h in range(11, 22):
            counts[h] = 100
        prof = R.build_profile(counts, day_count=10)
        ok, why = R.should_interrupt(prof, hour=15)
        self.assertTrue(ok)
        self.assertIn("15 点", why)
        ok2, why2 = R.should_interrupt(prof, hour=4)
        self.assertFalse(ok2)
        self.assertIn("休息", why2)


class PersistenceAnchors(unittest.TestCase):
    def test_save_and_load_roundtrip(self):
        tmp = tempfile.mkdtemp()
        prof = {"ok": True, "days": 5, "per_day": [1] * 24,
                "quiet_hours": [4], "active_hours": [15], "reason": "t"}
        p = R.save_profile(prof, state_dir=tmp)
        self.assertTrue(os.path.exists(p))
        back = R.load_profile(state_dir=tmp)
        self.assertEqual(back, prof)

    def test_load_missing_returns_none(self):
        tmp = tempfile.mkdtemp()
        self.assertIsNone(R.load_profile(state_dir=tmp))


if __name__ == "__main__":
    unittest.main()
