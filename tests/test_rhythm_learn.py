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
        ok, why = R.should_interrupt(prof, hour=9, log=False)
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
        ok, why = R.should_interrupt(prof, hour=15, log=False)
        self.assertTrue(ok)
        self.assertIn("15 点", why)
        ok2, why2 = R.should_interrupt(prof, hour=10, log=False)   # 10 点不在硬静默窗，靠学习判静默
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


class QuietWindowAnchors(unittest.TestCase):
    """静默窗语义。2026-11-19 硬规则「23:00-8:00 别发东西」原为最高优先；
    **2026-12-10 老板拍板改判**：样本充足时学习窗覆盖固定 23-8（真接上），
    样本不足/总开关关仍回落固定窗——见 test_learned_window_overrides_fixed。"""

    def test_parse_and_default(self):
        self.assertEqual(R.parse_quiet_window("23-8"), (23, 8))
        self.assertEqual(R.parse_quiet_window(None), (23, 8))
        self.assertEqual(R.parse_quiet_window("垃圾"), (23, 8), "非法值必须回落默认")

    def test_window_crosses_midnight(self):
        self.assertTrue(R.in_quiet_window(23, "23-8"))
        self.assertTrue(R.in_quiet_window(0, "23-8"))
        self.assertTrue(R.in_quiet_window(7, "23-8"))
        self.assertFalse(R.in_quiet_window(8, "23-8"), "8 点整必须恢复")
        self.assertFalse(R.in_quiet_window(15, "23-8"))

    def test_learned_window_overrides_fixed_when_confident(self):
        """2026-12-10 老板拍板：样本充足时学习窗覆盖固定 23-8（原锚
        test_quiet_window_overrides_learned_profile 锁的是旧语义，随拍板更新）。
        ① 样本充足且学窗判「午夜活跃」→ 凌晨 1 点允许（覆盖固定窗）
        ② 总开关关 → 回落固定窗，凌晨 1 点仍不许发（11-19 红线验证保留）"""
        counts = [0] * 24
        counts[0], counts[1], counts[23] = 50, 30, 50   # 学出「午夜活跃」（1 点日均 3 条 >静默阈值 2）
        for h in range(11, 22):
            counts[h] = 100
        prof = R.build_profile(counts, day_count=10)
        self.assertIn(1, prof["active_hours"], "fixture 前置：1 点应学成活跃")
        ok, why = R.should_interrupt(prof, hour=1, log=False)
        self.assertTrue(ok, "样本充足时学窗判活跃=允许（覆盖固定 23-8）")
        R.USE_LEARNED_QUIET_WINDOW = False
        try:
            ok2, why2 = R.should_interrupt(prof, hour=1, log=False)
            self.assertFalse(ok2, "总开关关闭必须回落固定窗")
            self.assertIn("静默时段", why2)
        finally:
            R.USE_LEARNED_QUIET_WINDOW = True


class ProactiveQuietHoursAligned(unittest.TestCase):
    """主动关怀的静默窗必须与老板令一致（23:00–8:00），防被改回 7 点。"""

    def test_proactive_quiet_hours_is_23_to_8(self):
        import proactive
        self.assertEqual(proactive.QUIET_HOURS, (23, 8),
                         "主动关怀静默窗被改动：老板令是 23:00–8:00")

    def test_in_quiet_hours_boundaries(self):
        import datetime as _dt
        import proactive
        yes = [_dt.datetime(2026, 11, 19, h, 0) for h in (23, 0, 3, 7)]
        no = [_dt.datetime(2026, 11, 19, h, 0) for h in (8, 12, 22)]
        for d in yes:
            self.assertTrue(proactive.in_quiet_hours(d), "%d 点应在静默窗内" % d.hour)
        for d in no:
            self.assertFalse(proactive.in_quiet_hours(d), "%d 点不应静默" % d.hour)


if __name__ == "__main__":
    unittest.main()
