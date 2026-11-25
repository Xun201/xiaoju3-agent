# -*- coding: utf-8 -*-
"""A3「备份健康一屏」锚（2026-11-22）。

覆盖：健康块三数（应写/实写/差集）、超 24 小时判黄、空台账/坏台账、
本地备份包字段；前端卡片必须用主题变量（深色主题不许出白卡）并展示三个数。
"""
import io
import json
import os
import unittest

import xiaoju3_dashboard as dash


def _line(**kw):
    base = {"ts": "2026-11-22T07:49:09", "source": "xiaoju3-project",
            "target": "xiaoju3-total", "source_total": 342,
            "target_before": 347, "target_after": 347, "written": 0}
    base.update(kw)
    return json.dumps(base)


def _now_for(ts):
    import datetime
    dt = datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S")
    return dt.timestamp() + 3600.0   # 一小时后


class SyncHealthTests(unittest.TestCase):
    def test_fresh_run_is_ok_and_diff_computed(self):
        ts = "2026-11-22T07:49:09"
        d = dash._memory_sync_payload(_line(ts=ts), 342, 340,
                                      backup=None, now_ts=_now_for(ts))
        h = d["health"]
        self.assertEqual(h["status"], "ok")
        self.assertFalse(h["stale"])
        self.assertEqual(h["expected"], 342)
        self.assertEqual(h["written"], 340)
        self.assertEqual(h["diff"], 2)
        self.assertAlmostEqual(h["age_hours"], 1.0, places=1)

    def test_stale_after_24_hours_turns_warn(self):
        ts = "2026-11-20T07:00:00"
        d = dash._memory_sync_payload(_line(ts=ts), 342, 342,
                                      now_ts=_now_for("2026-11-22T07:00:00"))
        h = d["health"]
        self.assertTrue(h["stale"])
        self.assertEqual(h["status"], "warn")
        self.assertGreater(h["age_hours"], dash.BACKUP_STALE_HOURS)

    def test_diff_zero_when_counts_match(self):
        ts = "2026-11-22T07:49:09"
        d = dash._memory_sync_payload(_line(ts=ts), 342, 342,
                                      now_ts=_now_for(ts))
        self.assertEqual(d["health"]["diff"], 0)

    def test_empty_ledger_marks_unknown_not_crash(self):
        d = dash._memory_sync_payload(None, None, None)
        self.assertFalse(d["ok"])
        self.assertEqual(d["health"]["status"], "unknown")
        self.assertIsNone(d["health"]["age_hours"])
        self.assertIn("还没有回传记录", d["reason"])

    def test_broken_ledger_marks_unknown_and_keeps_reason(self):
        d = dash._memory_sync_payload("not json{", 342, 500)
        self.assertFalse(d["ok"])
        self.assertEqual(d["health"]["status"], "unknown")
        self.assertIn("损坏", d["reason"])

    def test_falls_back_to_ledger_numbers_when_live_totals_missing(self):
        """Hindsight 拉不到实时条数时，用台账记的历史数字，不许显示成 0/None。"""
        ts = "2026-11-22T07:49:09"
        d = dash._memory_sync_payload(_line(ts=ts, source_total=342,
                                            target_after=347),
                                      None, None, now_ts=_now_for(ts))
        h = d["health"]
        self.assertEqual(h["expected"], 342)
        self.assertEqual(h["written"], 347)
        self.assertEqual(h["diff"], -5)

    def test_backup_info_passed_through(self):
        ts = "2026-11-22T07:49:09"
        bk = {"name": "soul_daily.zip", "ts": ts, "size": 7474, "age_hours": 1.0}
        d = dash._memory_sync_payload(_line(ts=ts), 342, 342, backup=bk,
                                      now_ts=_now_for(ts))
        self.assertEqual(d["health"]["backup"]["name"], "soul_daily.zip")

    def test_latest_local_backup_helper_is_safe_without_dir(self):
        """目录不存在也不能抛（只读兜底）。"""
        self.assertIsNone(dash._latest_local_backup(
            base_dir=os.path.join("Z:\\", "no_such_dir_xj3")))

    def test_latest_local_backup_finds_newest_zip(self):
        """给定目录里最新的备份包要能被扫到（生产曾因只看 _internal 扫空）。"""
        import tempfile
        d = tempfile.mkdtemp(prefix="xj3_bk_")
        old = os.path.join(d, "old.zip")
        new = os.path.join(d, "new.zip")
        for p, ts in ((old, 1000000), (new, 2000000)):
            with open(p, "wb") as f:
                f.write(b"x")
            os.utime(p, (ts, ts))
        info = dash._latest_local_backup(base_dir=d)
        self.assertIsNotNone(info)
        self.assertEqual(info["name"], "new.zip")
        self.assertIn("age_hours", info)


class BackupHealthCardUIAnchors(unittest.TestCase):
    """前端卡片形态锚：三个数都在、走主题变量、不再有白底兜底。"""

    @classmethod
    def setUpClass(cls):
        cls.js = io.open("console.js", encoding="utf-8").read()
        start = cls.js.index("function renderMemorySyncInto")
        end = cls.js.index("function renderProactiveInto")
        cls.fn = cls.js[start:end]

    def test_three_numbers_present(self):
        for word in ("应写", "实写", "差"):
            self.assertIn(word, self.fn)

    def test_uses_theme_variables_not_white(self):
        self.assertIn("var(--color-card", self.fn)
        self.assertIn("var(--color-border", self.fn)
        self.assertIn("var(--color-text", self.fn)
        # 深色主题纪律：卡片底色不许写死白/旧变量兜底
        self.assertNotIn("var(--v0-n50,#fff)", self.fn)

    def test_stale_uses_amber_and_healthy_uses_success(self):
        self.assertIn("c98a1b", self.fn)          # 黄：超期
        self.assertIn("--color-success", self.fn)  # 绿：健康

    def test_keeps_readonly_notice(self):
        self.assertIn("只读台账", self.fn)

    def test_endpoint_feeds_backup_info(self):
        py = io.open("xiaoju3_dashboard.py", encoding="utf-8").read()
        i = py.index("def api_memory_sync_status")
        body = py[i:i + 3000]
        self.assertIn("_latest_local_backup()", body)


if __name__ == "__main__":
    unittest.main()
