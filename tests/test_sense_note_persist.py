# -*- coding: utf-8 -*-
"""察觉结论落盘锚（2026-11-25 装机实测：只存内存，重启后当天证据全消失）。

事故口径：装 2.5.3.45 前 `/api/duty/today` 报 privacy=9，重启进程后变 0，
「今日履职」首屏当天明细凭空消失——因为 sense_notes 只在内存里。
本锚锁：add_sense_note 必须同时落一条 proactive_log(action='sense_note')，
且这条不被当成「静默原因」混进出手/静默两态。
"""
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime
from unittest import mock

import proactive


class SenseNotePersistTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xiaoju3_sensenote_")
        self.db = os.path.join(self.tmp, "proactive.db")
        self.env = mock.patch.dict(os.environ, {
            "XIAOJU3_PROACTIVE_ENABLED": "1",
            "XIAOJU3_PROACTIVE_DB_PATH": self.db,
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        proactive.clear_sense_notes()

    def _rows(self):
        con = sqlite3.connect(self.db)
        try:
            try:
                return con.execute(
                    "SELECT ts, action, decision, reason FROM proactive_log"
                    " ORDER BY id").fetchall()
            except sqlite3.OperationalError:
                return []      # 还没建库/建表 = 一行都没落
        finally:
            con.close()

    def test_note_is_persisted(self):
        now = datetime(2026, 11, 25, 15, 0, 0)
        proactive.add_sense_note("有个程序长时间占着前台，我先没打扰", now=now)
        rows = self._rows()
        # 哇塞第一枪（2026-11-28）：add_sense_note 现在还会经唯一出口
        # notify_owner 追加一条 action='notify_owner' 台账行（老板批复）。
        # 本锚意图是「察觉行必须落盘」，故按 action 过滤断言，不锁总行数。
        sense_rows = [r for r in rows if r[1] == "sense_note"]
        self.assertEqual(len(sense_rows), 1, rows)
        ts, action, decision, reason = sense_rows[0]
        self.assertEqual(action, "sense_note", rows)
        self.assertEqual(decision, "note", "不许伪装成 fire/suppress 两态")
        self.assertIn("没打扰", reason)
        # 新增台账行也不许冒充出手两态（只能是 notify_owner 的 sent/suppressed）
        for r in [r for r in rows if r[1] != "sense_note"]:
            self.assertEqual(r[1], "notify_owner", rows)
            self.assertIn(r[2], ("sent", "suppressed"), rows)

    def test_survives_memory_clear(self):
        proactive.add_sense_note("察觉一", now=datetime(2026, 11, 25, 15, 1, 0))
        proactive.clear_sense_notes()          # 模拟进程重启后内存清空
        self.assertEqual(proactive.get_sense_notes(), [])
        rows = self._rows()
        # 同上（2026-11-28）：按 action 过滤锁察觉行，不锁总行数。
        sense_rows = [r for r in rows if r[1] == "sense_note"]
        self.assertEqual(len(sense_rows), 1,
                         "重启后库里必须还在，否则当天证据丢失")

    def test_empty_and_sensitive_rejected(self):
        proactive.add_sense_note("   ", now=datetime(2026, 11, 25, 15, 2, 0))
        self.assertEqual(self._rows(), [], "空串不许落库")

    def test_fire_count_ignores_note(self):
        now = datetime(2026, 11, 25, 15, 3, 0)
        proactive.add_sense_note("察觉二", now=now)
        con = sqlite3.connect(self.db)
        try:
            con.execute(
                "INSERT INTO proactive_log (ts, action, decision, reason, events)"
                " VALUES (?, 'tension_release', 'fire', 'ok', '')",
                (now.isoformat(timespec="seconds"),))
            con.commit()
            today = now.strftime("%Y-%m-%d")
            self.assertEqual(proactive._today_fire_count(con, today), 1,
                             "note 不能算进当日出手次数")
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
