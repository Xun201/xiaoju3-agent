# -*- coding: utf-8 -*-
"""S2 记忆异步缓冲池（2026-11-05 老板拍板）测试锚。

契约：
- 新记忆入池是**纯本地 JSON 旁路**：零出网、零 PG、零 LLM；
- 测试态由 conftest 硬关（本文件内显式开 + tmp 路径，绝不碰真机池）；
- 原子写 + 线程锁：并发 save_memory 不丢条目；
- 灌库失败不清池（清池只允许在 hindsight_batch_import commit 之后）；
- daily_tick 每日 watermark 幂等、异步拉起不阻塞。
"""
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

import memory_buffer


class BufferTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "memory_buffer.json")
        self.wm = os.path.join(self.tmp.name, ".watermark")
        env = mock.patch.dict(os.environ, {
            "XIAOJU3_MEMORY_BUFFER": "1",
            "XIAOJU3_MEMORY_BUFFER_PATH": self.path,
        })
        env.start()
        self.addCleanup(env.stop)
        wmp = mock.patch.object(memory_buffer, "WATERMARK", self.wm)
        wmp.start()
        self.addCleanup(wmp.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_enqueue_pending_mark_done(self):
        ids = [memory_buffer.enqueue("记忆%d" % i, category="event",
                                     source="test") for i in range(3)]
        self.assertTrue(all(ids))
        self.assertEqual(len(memory_buffer.pending()), 3)
        self.assertEqual(memory_buffer.stats()["pending"], 3)
        self.assertEqual(memory_buffer.mark_done(ids[:2]), 2)
        self.assertEqual(len(memory_buffer.pending()), 1)
        self.assertEqual(memory_buffer.stats()["imported_total"], 2)

    def test_duplicate_text_is_idempotent(self):
        a = memory_buffer.enqueue("老板喜欢一键闭环", category="preference")
        b = memory_buffer.enqueue("老板喜欢一键闭环", category="preference")
        self.assertIsNotNone(a)
        self.assertIsNone(b, "同内容待办不应重复入池")
        self.assertEqual(len(memory_buffer.pending()), 1)

    def test_disabled_writes_zero_files(self):
        with mock.patch.dict(os.environ, {"XIAOJU3_MEMORY_BUFFER": "0"}):
            self.assertIsNone(memory_buffer.enqueue("不该落盘"))
        self.assertFalse(os.path.exists(self.path))

    def test_empty_text_rejected(self):
        self.assertIsNone(memory_buffer.enqueue("   "))
        self.assertEqual(memory_buffer.pending(), [])

    def test_concurrent_enqueue_no_loss(self):
        errors = []

        def worker(k):
            try:
                for i in range(20):
                    memory_buffer.enqueue("并发-%d-%d" % (k, i))
            except Exception as e:      # pragma: no cover
                errors.append(e)

        ts = [threading.Thread(target=worker, args=(k,)) for k in range(8)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(memory_buffer.pending()), 160, "并发不得丢条目")
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["items"]), 160)

    def test_corrupt_file_is_quarantined_not_lost(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{broken json")
        doc = memory_buffer._load()
        self.assertEqual(doc["items"], [])
        self.assertTrue(any(n.startswith("memory_buffer.json.corrupt-")
                            for n in os.listdir(self.tmp.name)))

    def test_mark_done_failure_keeps_pool(self):
        memory_buffer.enqueue("灌库失败时这条必须还在")
        with mock.patch.object(memory_buffer, "_save", return_value=False):
            self.assertEqual(memory_buffer.mark_done(["whatever"]), 0)
        self.assertEqual(len(memory_buffer.pending()), 1)

    def test_state_manager_bridge_enqueues_after_sqlite_write(self):
        """主链接线锚：save_memory 落 SQLite 后，旁路入池一条。"""
        from agent_state.state_manager import StateManager
        mgr = StateManager(base_dir=self.tmp.name)
        mgr.save_memory("preference", "老板喜欢一键闭环")
        items = memory_buffer.pending()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["text"], "老板喜欢一键闭环")
        self.assertEqual(items[0]["category"], "preference")
        self.assertEqual(items[0]["source"], "state_manager.save_memory")

    def test_daily_tick_watermark_idempotent_and_async(self):
        memory_buffer.enqueue("待灌库一条")
        with mock.patch.object(memory_buffer, "IMPORT_SCRIPT", __file__), \
                mock.patch.object(memory_buffer.threading, "Thread") as mt:
            first = memory_buffer.daily_tick()
            second = memory_buffer.daily_tick()
        self.assertIsNotNone(first, "首次应触发")
        self.assertIsNone(second, "同日 watermark 必须幂等")
        self.assertEqual(mt.call_count, 1)
        self.assertTrue(mt.call_args.kwargs.get("daemon"),
                        "必须 daemon 线程，绝不阻塞心跳/对话")

    def test_daily_tick_noop_when_pool_empty(self):
        with mock.patch.object(memory_buffer.threading, "Thread") as mt:
            self.assertIsNone(memory_buffer.daily_tick())
        mt.assert_not_called()

    def test_buffer_module_never_talks_to_network_or_pg(self):
        """静态锚：缓冲池是纯本地旁路，绝不出现同步写库/出网调用。"""
        src = open(memory_buffer.__file__, encoding="utf-8").read()
        # 只查代码级写路径/出网调用；不以文档里提到的端点路径为锚
        # （docstring 会说明主链路走 /memories/recall 只读，属正常说明）。
        for banned in ("psycopg2", "requests.post",
                       "INSERT INTO", "SentenceTransformer"):
            self.assertNotIn(banned, src, f"缓冲池不得出现 {banned}")


if __name__ == "__main__":
    unittest.main()
