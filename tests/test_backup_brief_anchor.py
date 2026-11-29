# -*- coding: utf-8 -*-
"""备份简报（2026-11-28 老板批复一）契约锚。

四态文案纯函数 + 台账只读 + 当天只发一次的本地标记 + 启动链挂载静态锚。
跑测试用 tmp 库（XIAOJU3_PROACTIVE_DB_PATH env），不碰生产库；台账用 tmp
目录，不发真 QQ（ONEBOT_API_URL 置空）；Hindsight 活数不真拉（末行无
base/target 或传 None 走回退分支）。
"""
import inspect
import io
import json
import os
import tempfile
import unittest
from unittest import mock

_TMP = tempfile.mkdtemp(prefix="xj3_backup_brief_")

import main
import proactive


def _reset():
    proactive._NOTIFY_DEDUPE.clear()
    con = proactive._connect()
    con.execute("DELETE FROM proactive_log")
    con.execute("DELETE FROM proactive_meta")
    con.commit()
    con.close()


ROW_OK = json.dumps({
    "ts": "2026-11-28T03:41:02+08:00", "source": "xiaoju3-project",
    "target": "xiaoju3-total", "base": "http://127.0.0.1:9077",
    "source_total": 356, "target_before": 348, "target_after": 363,
    "written": 15, "applied": True, "seconds": 11.09}, ensure_ascii=False)
ROW_SKIP = json.dumps({
    "ts": "2026-11-28T09:26:13+08:00", "skipped": True, "applied": False,
    "reason": "无新记忆，跳过（零消耗）", "source": "xiaoju3-project",
    "target": "xiaoju3-total"}, ensure_ascii=False)
ROW_FAIL = json.dumps({
    "ts": "2026-11-28T03:40:00", "applied": False,
    "reason": "pg 连接超时", "source_total": 5, "target_after": 3},
    ensure_ascii=False)
TODAY = "2026-11-28"
NO_LEDGER = "今天没有备份记录（台账空的或今天没跑），要去看看。"


class TestBackupBriefAnchor(unittest.TestCase):
    def setUp(self):
        self._env = mock.patch.dict(os.environ, {
            "XIAOJU3_PROACTIVE_DB_PATH": os.path.join(_TMP, "proactive.db"),
            "ONEBOT_API_URL": "",
            "XIAOJU3_OWNER_QQ": "",
        })
        self._env.start()
        self.addCleanup(self._env.stop)
        _reset()

    # ---------- 文案纯函数：四态 ----------
    def test_success_row_uses_live_counts(self):
        t = main._backup_brief_text(ROW_OK, 356, 363, today=TODAY)
        self.assertIn("今天的记忆备份好了", t)
        self.assertIn("应写 356 / 实写 363 / 差 -7", t)
        self.assertIn("03:41 成功", t)

    def test_success_row_falls_back_to_ledger_numbers(self):
        t = main._backup_brief_text(ROW_OK, None, None, today=TODAY)
        self.assertIn("应写 356 / 实写 363 / 差 -7", t)   # 行内 source_total/target_after

    def test_skip_row_zero_cost(self):
        t = main._backup_brief_text(ROW_SKIP, None, None, today=TODAY)
        self.assertIn("没活干", t)
        self.assertIn("无新记忆，跳过（零消耗）", t)

    def test_fail_row_carries_reason(self):
        t = main._backup_brief_text(ROW_FAIL, None, None, today=TODAY)
        self.assertIn("今天的记忆备份没成", t)
        self.assertIn("应写 5 / 实写 3 / 差 2", t)
        self.assertIn("原因：pg 连接超时", t)

    def test_missing_numbers_show_unknown(self):
        row = json.dumps({"ts": "2026-11-28T03:40:00+08:00", "applied": True})
        t = main._backup_brief_text(row, None, None, today=TODAY)
        self.assertIn("应写 未知 / 实写 未知 / 差 未知", t)

    def test_none_badjson_yesterday_all_no_ledger(self):
        self.assertEqual(main._backup_brief_text(None, today=TODAY), NO_LEDGER)
        self.assertEqual(main._backup_brief_text("not-json{", today=TODAY),
                         NO_LEDGER)
        y = ROW_OK.replace('"ts": "2026-11-28', '"ts": "2026-11-27')
        self.assertEqual(main._backup_brief_text(y, today=TODAY), NO_LEDGER)

    # ---------- 台账只读 ----------
    def test_ledger_last_reads_tail_and_missing_is_none(self):
        d = os.path.join(_TMP, "opsroot", "_ops")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "memory_sync_ledger.jsonl")
        with io.open(p, "w", encoding="utf-8") as f:
            f.write('{"ts": "2026-11-27T03:40:00"}\n' + ROW_OK + "\n")
        self.assertEqual(main._backup_ledger_last(
            data_root=os.path.join(_TMP, "opsroot")), ROW_OK.strip())
        self.assertIsNone(main._backup_ledger_last(
            data_root=os.path.join(_TMP, "no-such-root")))

    # ---------- 当天只发一次：本地标记 + 出口走 state 桶 ----------
    def test_meta_marker_roundtrip(self):
        self.assertIsNone(proactive.get_meta("backup_report_last_date"))
        self.assertTrue(proactive.set_meta("backup_report_last_date", TODAY))
        self.assertEqual(proactive.get_meta("backup_report_last_date"), TODAY)

    def test_run_backup_report_routes_notify_owner_backup(self):
        seen = {}

        def _fake_notify(text, kind="sense", dedupe_key=None, now=None):
            seen.update(text=text, kind=kind, dedupe_key=dedupe_key)
            return {"sent": True, "why": "qq=skip,sse=ok"}

        with mock.patch.object(main, "_backup_ledger_last", return_value=None), \
                mock.patch.object(proactive, "notify_owner",
                                  side_effect=_fake_notify):
            r = main._run_backup_report(TODAY)
        self.assertTrue(r["sent"])
        self.assertEqual(seen["kind"], "backup")          # state 桶，不占关怀额度
        self.assertEqual(seen["dedupe_key"], f"backup:{TODAY}")
        self.assertEqual(seen["text"], NO_LEDGER)         # 台账空 → 无台账文案

    # ---------- 静态锚：循环闸门与启动链挂载 ----------
    def test_a_loop_gates_on_time_and_marker(self):
        src = inspect.getsource(main._backup_report_loop)
        self.assertIn("_BACKUP_REPORT_AT", src)
        self.assertIn("_BACKUP_REPORT_META_KEY", src)
        self.assertIn("_BACKUP_REPORT_TICK_S", src)

    def test_a_background_services_mounts_briefing(self):
        src = inspect.getsource(main.start_background_services)
        self.assertIn("_start_backup_report()", src)


if __name__ == "__main__":
    unittest.main()
