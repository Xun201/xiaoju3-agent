# -*- coding: utf-8 -*-
"""2026-11-22 灵魂回写生产实锤的两条修复锚（配套 soul_sync/migration 改动）。

实锤：
1. 每日全量打包失败时水位不前进 → 每 60 秒重打一次并刷一条失败日志，
   生产当天 34/34 全失败（HA 之外的另一条噪声源）；
2. 每日包固定名 backups/soul_daily.zip，反复入队让队列只增不减，
   生产堆了 20 条、单条 attempts 已到 269；
3. SQLite 侧车（-shm/-wal）会在清单扫描与真正写包之间消失，
   一个瞬时文件不许让整包失败。
"""
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import migration
import soul_manifest
import soul_sync


class SoulOutboxDedupeTests(unittest.TestCase):
    """同一包文件反复入队只保留一条。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_soulfix_")
        self.box = soul_sync.SoulOutbox(
            path=os.path.join(self.tmp, "soul_outbox.json"))

    def test_enqueue_dedupes_same_bundle_path(self):
        for _ in range(5):
            self.box.enqueue("same.zip", "http://core", now=1000.0)
        entries = self.box.all_entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["bundle_path"], "same.zip")

    def test_enqueue_keeps_different_bundle_paths(self):
        """负向锁：去重只按 bundle_path，不同包文件不能被误并。"""
        self.box.enqueue("a.zip", "http://core", now=1000.0)
        self.box.enqueue("b.zip", "http://core", now=1001.0)
        self.assertEqual(len(self.box.all_entries()), 2)


class SoulTickCooldownTests(unittest.TestCase):
    """打包失败冷却 + 积压提示节流（原本都是每 60 秒一条）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_soultick_")
        self.box = soul_sync.SoulOutbox(
            path=os.path.join(self.tmp, "soul_outbox.json"))
        self._old_fail = soul_sync._last_bundle_fail_ts
        self._old_alert = soul_sync._last_alert_ts
        self._old_core = os.environ.get("XIAOJU3_SOUL_CORE")
        os.environ["XIAOJU3_SOUL_CORE"] = "http://127.0.0.1:1"

    def tearDown(self):
        soul_sync._last_bundle_fail_ts = self._old_fail
        soul_sync._last_alert_ts = self._old_alert
        if self._old_core is None:
            os.environ.pop("XIAOJU3_SOUL_CORE", None)
        else:
            os.environ["XIAOJU3_SOUL_CORE"] = self._old_core

    def test_bundle_failure_respects_cooldown(self):
        soul_sync._last_bundle_fail_ts = 0.0
        with mock.patch.object(soul_sync, "AGENT_STATE_DIR", self.tmp), \
                mock.patch.object(soul_sync, "make_writeback_bundle",
                                  side_effect=RuntimeError("boom")), \
                mock.patch.object(soul_sync, "process_outbox", return_value=0):
            first = soul_sync.heartbeat_soul_tick(now=100000.0)
            self.assertIn("打包失败", first or "")
            second = soul_sync.heartbeat_soul_tick(now=100060.0)   # 60 秒后
            self.assertIsNone(second)                              # 冷却内不再刷
            later = soul_sync.heartbeat_soul_tick(
                now=100000.0 + soul_sync.BUNDLE_RETRY_COOLDOWN + 1)
            self.assertIn("打包失败", later or "")

    def test_backlog_alert_throttled(self):
        soul_sync._last_alert_ts = 0.0
        for i in range(soul_sync.BACKLOG_COUNT_THRESHOLD):
            self.box.enqueue("b%d.zip" % i, "http://core", now=1.0)
        with mock.patch.object(soul_sync, "AGENT_STATE_DIR", self.tmp), \
                mock.patch.object(soul_sync, "SoulOutbox",
                                  return_value=self.box), \
                mock.patch.object(soul_sync, "process_outbox", return_value=0):
            first = soul_sync.heartbeat_soul_tick(now=200000.0)
            self.assertIn("还没送出去", first or "")
            second = soul_sync.heartbeat_soul_tick(now=200060.0)
            self.assertIsNone(second)
            third = soul_sync.heartbeat_soul_tick(
                now=200000.0 + soul_sync.ALERT_COOLDOWN + 1)
            self.assertIn("还没送出去", third or "")


class TransientSidecarTests(unittest.TestCase):
    """清单扫到、写包时已消失的 SQLite 侧车文件 → 跳过，不让整包失败。"""

    def test_vanished_sidecar_is_skipped(self):
        tmp = tempfile.mkdtemp(prefix="xj3_pack_skip_")
        db = os.path.join(tmp, "relationship.db")
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE t (a INTEGER)")
        con.commit()
        con.close()
        out = os.path.join(tmp, "bundle.zip")
        phantom = ["relationship.db", "relationship.db-shm"]
        with mock.patch.object(soul_manifest, "soul_targets",
                               return_value=list(phantom)):
            r = migration.export_bundle(path=out, base_dir=tmp, v2=True,
                                        include_extensions=False)
        self.assertTrue(r["ok"], r.get("report"))
        self.assertIn("relationship.db", r["files"])
        self.assertNotIn("relationship.db-shm", r["files"])
        self.assertTrue(os.path.isfile(out))
        self.assertIn("跳过", r["report"])


if __name__ == "__main__":
    unittest.main()
