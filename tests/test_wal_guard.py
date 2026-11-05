# -*- coding: utf-8 -*-
"""P0-4 SQLite WAL 模式（2026-11-05 老板批复，产品化加固批）。

契约：
- ensure_wal：单库开 WAL（幂等——已在 WAL 直接 True）；库缺失 False
  不抛异常；WAL 是库级**持久属性**（设一次重开连接仍生效）；
- ensure_wal_all：5 核心库批量（盲区报告清单冻结）；
- start_background_services 启动链挂载（main.py，失败不阻断）。
"""

import os
import sqlite3
import tempfile
import unittest

import wal_guard


class EnsureWalTests(unittest.TestCase):
    def test_wal_persists_across_connections(self):
        """WAL 持久性锚：设一次，新连接读回 wal。"""
        p = os.path.join(tempfile.mkdtemp(), "t.db")
        sqlite3.connect(p).execute("CREATE TABLE x(a)").connection.close()
        self.assertTrue(wal_guard.ensure_wal(p))
        mode = sqlite3.connect(p).execute(
            "PRAGMA journal_mode").fetchone()[0]
        self.assertEqual(str(mode).lower(), "wal")

    def test_idempotent_second_call(self):
        p = os.path.join(tempfile.mkdtemp(), "t.db")
        sqlite3.connect(p).execute("CREATE TABLE x(a)").connection.close()
        self.assertTrue(wal_guard.ensure_wal(p))
        self.assertTrue(wal_guard.ensure_wal(p))   # 二跑秒过

    def test_missing_db_returns_false_no_raise(self):
        r = wal_guard.ensure_wal(os.path.join(tempfile.mkdtemp(), "无.db"))
        self.assertFalse(r)

    def test_core_dbs_frozen(self):
        """5 核心库清单冻结锚（盲区报告侦察结论）。"""
        self.assertEqual(
            set(wal_guard.CORE_DBS),
            {"long_term.db", "mood.db", "proactive.db",
             "relationship.db", "trace.db"})

    def test_ensure_wal_all_shape(self):
        d = tempfile.mkdtemp()
        for n in wal_guard.CORE_DBS:
            p = os.path.join(d, n)
            conn = sqlite3.connect(p)
            conn.execute("CREATE TABLE x(a)")
            conn.close()
        r = wal_guard.ensure_wal_all(d)
        self.assertEqual(r["ok"], list(wal_guard.CORE_DBS))
        self.assertEqual(r["fail"], [])


if __name__ == "__main__":
    unittest.main()
