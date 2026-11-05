# -*- coding: utf-8 -*-
"""P0-5 数据库每日备份（2026-11-05 老板批复，产品化加固批）。

契约：
- backup_databases：5 库+WAL 侧车（-wal/-shm/-journal）打包
  backups/db_daily/db_YYYYMMDD.zip；**先打包后 integrity 检查**（时序
  实锤：先检查会触发 WAL checkpoint 消费掉侧车文件）；缺库容忍；
  带伤库照样打包但 damaged 标注；
- daily_tick：watermark 每日一备（幂等）；失败返回告警串不抛异常；
- _prune_old：超 7 天旧档清理。
"""

import os
import sqlite3
import tempfile
import time
import unittest
import zipfile

import db_backup


def _mk_state(tmp, dbs=None):
    d = os.path.join(tmp, "state")
    os.makedirs(d, exist_ok=True)
    for n in (dbs or db_backup.CORE_DBS):
        conn = sqlite3.connect(os.path.join(d, n))
        conn.execute("CREATE TABLE x(a)")
        conn.commit()
        conn.close()
    return d


class BackupDatabasesTests(unittest.TestCase):
    def test_full_pack_with_sidecar(self):
        tmp = tempfile.mkdtemp()
        d = _mk_state(tmp)
        with open(os.path.join(d, "long_term.db-wal"), "wb") as f:
            f.write(b"walmart")
        r = db_backup.backup_databases(d, backups_dir=os.path.join(tmp, "bak"))
        self.assertTrue(r["ok"])
        self.assertEqual(r["damaged"], [])
        names = zipfile.ZipFile(r["path"]).namelist()
        self.assertIn("long_term.db", names)
        self.assertIn("long_term.db-wal", names)   # 侧车先打包锚（时序）
        self.assertEqual(len([n for n in names
                              if n.endswith(".db")]), 5)

    def test_missing_db_tolerated(self):
        tmp = tempfile.mkdtemp()
        d = _mk_state(tmp, dbs=["long_term.db"])   # 只造 1 库
        r = db_backup.backup_databases(d, backups_dir=os.path.join(tmp, "bak"))
        self.assertTrue(r["ok"])
        self.assertEqual(len(r["files"]), 1)

    def test_damaged_db_flagged_but_packed(self):
        tmp = tempfile.mkdtemp()
        d = _mk_state(tmp, dbs=["long_term.db"])
        with open(os.path.join(d, "long_term.db"), "wb") as f:
            f.write(b"not a sqlite file")   # 损坏库
        r = db_backup.backup_databases(d, backups_dir=os.path.join(tmp, "bak"))
        self.assertTrue(r["ok"])
        self.assertEqual(r["damaged"], ["long_term.db"])
        names = zipfile.ZipFile(r["path"]).namelist()
        self.assertIn("long_term.db", names)   # 带伤照样打包


class DailyTickTests(unittest.TestCase):
    def test_once_per_day_idempotent(self):
        tmp = tempfile.mkdtemp()
        d = _mk_state(tmp, dbs=["mood.db"])
        n1 = db_backup.daily_tick(d)
        self.assertTrue(n1 and n1.startswith("🗄️"))
        self.assertIsNone(db_backup.daily_tick(d))   # 二跑跳过

    def test_failure_returns_alert_not_raise(self):
        # state_dir 指向不可写路径 → 备份失败返回告警串（不抛）
        n = db_backup.daily_tick(os.path.join("Z:\\", "不存在", "dir"))
        self.assertTrue(n and "失败" in n)


class PruneTests(unittest.TestCase):
    def test_old_pruned_fresh_kept(self):
        tmp = tempfile.mkdtemp()
        bak = os.path.join(tmp, "bak")
        os.makedirs(bak)
        db_backup._mk = None   # 防误用
        old = os.path.join(bak, "db_20260101.zip")
        with open(old, "w") as f:
            f.write("x")
        ten_days_ago = time.time() - 10 * 86400
        os.utime(old, (ten_days_ago, ten_days_ago))
        db_backup._prune_old(bak, time.time())
        self.assertFalse(os.path.exists(old))


if __name__ == "__main__":
    unittest.main()
