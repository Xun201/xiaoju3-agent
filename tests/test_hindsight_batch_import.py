# -*- coding: utf-8 -*-
"""S2「批量算向量直灌」脚本测试锚（2026-11-05）。

契约（针对 11-05 卡死 3 小时事故的反向护栏）：
- 只增量 INSERT，绝不清表 / 不重嵌存量 321 条；
- 向量必须 512 维、有限值，与库内 bge-small-zh-v1.5 同空间；
- dry-run 只算向量，不连 PG、不清池；
- **只有 commit 成功之后才 mark_done**；任何失败原样留池可重试；
- document_id 带 xj3buf- 前缀做幂等去重。
"""
import os
import tempfile
import unittest
from unittest import mock

import hindsight_batch_import as hbi
import memory_buffer


class SqlContractTests(unittest.TestCase):
    def test_insert_sql_never_deletes_or_updates_existing_rows(self):
        sql = hbi.INSERT_SQL.upper()
        for banned in ("DELETE", "TRUNCATE", "DROP", "UPDATE"):
            self.assertNotIn(banned, sql, f"直灌 SQL 不得含 {banned}")
        self.assertIn("INSERT INTO PUBLIC.MEMORY_UNITS", sql)

    def test_template_casts_vector_and_has_eight_columns(self):
        self.assertIn("%s::vector", hbi.INSERT_TPL)
        self.assertEqual(hbi.INSERT_TPL.count("%s"), 8)
        self.assertEqual(hbi.EXPECTED_DIM, 512)
        self.assertEqual(hbi.MODEL_NAME, "BAAI/bge-small-zh-v1.5")

    def test_build_rows_contract(self):
        items = [{"id": "abc123", "text": "老板喜欢一键闭环",
                  "category": "preference", "source": "test", "ts": 1762300000}]
        vec = "[" + ",".join("0.01" for _ in range(512)) + "]"
        rows = hbi.build_rows(items, [vec])
        r = rows[0]
        self.assertEqual(len(r), 8)
        self.assertEqual(r[1], "xiaoju3-project", "bank_id 非空必须显式给")
        self.assertEqual(r[2], "xj3buf-abc123", "document_id 必须可追溯")
        self.assertEqual(r[3], "老板喜欢一键闭环")
        self.assertEqual(r[7], vec)

    def test_foreign_key_parent_row_is_inserted_first(self):
        """2026-11-05 真实端到端演练实锤的回归锚。

        只插 memory_units 会撞 (document_id,bank_id) → documents(id,bank_id)
        外键（ForeignKeyViolation: memory_units_document_fkey）。必须同一事务
        先建 document 父行，再插记忆子行。
        """
        import sys
        calls = []

        def fake_execute_values(_cur, sql, rows, template=None, page_size=None):
            calls.append(" ".join(sql.split()))
            return len(rows)

        extras = mock.Mock()
        extras.execute_values = fake_execute_values
        pg2 = mock.Mock()
        pg2.extras = extras
        cur = mock.Mock()
        items = [{"id": "abc", "text": "中文记忆", "category": "event", "ts": 0}]
        rows = [("i", "b", "xj3buf-abc", "中文记忆", "world", None,
                 "ctx", "[0.1]")]
        with mock.patch.dict(sys.modules,
                             {"psycopg2": pg2, "psycopg2.extras": extras}):
            n = hbi.import_batch(cur, items, rows)
        self.assertEqual(n, 1)
        self.assertEqual(len(calls), 2)
        self.assertIn("INSERT INTO public.documents", calls[0],
                      "外键父行必须先于记忆插入")
        self.assertIn("ON CONFLICT DO NOTHING", calls[0], "重跑必须幂等")
        self.assertIn("INSERT INTO public.memory_units", calls[1])
        self.assertIn("search_vector", cur.execute.call_args[0][0])

    def test_document_insert_never_deletes(self):
        sql = hbi.DOC_INSERT_SQL.upper()
        for banned in ("DELETE", "TRUNCATE", "DROP", "UPDATE"):
            self.assertNotIn(banned, sql)

    def test_search_vector_backfill_is_scoped_to_new_rows(self):
        """回填全文索引只能作用于本次插入的 document_id。"""
        src = open(hbi.__file__, encoding="utf-8").read()
        self.assertIn("WHERE document_id = ANY(%s) AND search_vector IS NULL", src)
        self.assertIn("to_tsvector('simple', text)", src)

    def test_dimension_guard(self):
        import sys
        fake = mock.Mock()
        fake.get_sentence_embedding_dimension.return_value = 384
        mod = mock.Mock()
        mod.SentenceTransformer = mock.Mock(return_value=fake)
        with mock.patch.dict(sys.modules, {"sentence_transformers": mod}):
            with self.assertRaises(RuntimeError) as ctx:
                hbi.load_model()
        self.assertIn("拒绝灌库", str(ctx.exception))

    def test_compute_embeddings_rejects_nan(self):
        import math
        fake = mock.Mock()
        fake.encode.return_value = [[0.1] * 511 + [float("nan")]]
        with self.assertRaises(RuntimeError):
            hbi.compute_embeddings(fake, ["坏向量"])
        self.assertTrue(math.isfinite(0.1))  # 锚存在性占位，避免空断言


class RunFlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "buf.json")
        env = mock.patch.dict(os.environ, {
            "XIAOJU3_MEMORY_BUFFER": "1",
            "XIAOJU3_MEMORY_BUFFER_PATH": self.path,
        })
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.tmp.cleanup)
        memory_buffer.enqueue("待灌库中文记忆：S2 只读复活", category="event")

    def test_dry_run_never_connects_pg_and_keeps_pool(self):
        with mock.patch.object(hbi, "load_model", return_value=mock.Mock()), \
                mock.patch.object(hbi, "compute_embeddings",
                                  return_value=["[0.1]"]), \
                mock.patch.object(hbi, "connect",
                                  side_effect=AssertionError("dry-run 不得连库")):
            r = hbi.run(dry_run=True)
        self.assertTrue(r["ok"])
        self.assertTrue(r["dry_run"])
        self.assertEqual(r["would_import"], 1)
        self.assertEqual(len(memory_buffer.pending()), 1, "dry-run 绝不清池")

    def test_db_failure_keeps_pool_for_retry(self):
        with mock.patch.object(hbi, "load_model", return_value=mock.Mock()), \
                mock.patch.object(hbi, "compute_embeddings",
                                  return_value=["[0.1]"]), \
                mock.patch.object(hbi, "connect",
                                  side_effect=RuntimeError("PG 掉线")):
            r = hbi.run(dry_run=False)
        self.assertFalse(r["ok"])
        self.assertIn("不清池", r["note"])
        self.assertEqual(len(memory_buffer.pending()), 1, "失败必须原样留池")

    def test_mark_done_only_after_commit(self):
        order = []
        cur = mock.Mock()
        cur.fetchall.return_value = []
        conn = mock.Mock()
        conn.cursor.return_value = cur
        conn.commit.side_effect = lambda: order.append("commit")
        with mock.patch.object(hbi, "load_model", return_value=mock.Mock()), \
                mock.patch.object(hbi, "compute_embeddings",
                                  return_value=["[0.1]"]), \
                mock.patch.object(hbi, "connect", return_value=conn), \
                mock.patch.object(hbi, "import_batch", return_value=1), \
                mock.patch.object(memory_buffer, "mark_done",
                                  side_effect=lambda ids: (
                                      order.append("mark_done"), 1)[1]):
            r = hbi.run(dry_run=False)
        self.assertTrue(r["ok"], r)
        self.assertEqual(order, ["commit", "mark_done"],
                         "清池必须严格晚于 commit")

    def test_commit_failure_never_marks_done(self):
        cur = mock.Mock()
        cur.fetchall.return_value = []
        conn = mock.Mock()
        conn.cursor.return_value = cur
        conn.commit.side_effect = RuntimeError("commit 炸了")
        with mock.patch.object(hbi, "load_model", return_value=mock.Mock()), \
                mock.patch.object(hbi, "compute_embeddings",
                                  return_value=["[0.1]"]), \
                mock.patch.object(hbi, "connect", return_value=conn), \
                mock.patch.object(hbi, "import_batch", return_value=1), \
                mock.patch.object(memory_buffer, "mark_done") as md:
            r = hbi.run(dry_run=False)
        self.assertFalse(r["ok"])
        md.assert_not_called()
        self.assertEqual(len(memory_buffer.pending()), 1)

    def test_existing_document_ids_are_skipped(self):
        cur = mock.Mock()
        cur.fetchall.return_value = []
        conn = mock.Mock()
        conn.cursor.return_value = cur
        with mock.patch.object(hbi, "load_model", return_value=mock.Mock()), \
                mock.patch.object(hbi, "compute_embeddings",
                                  return_value=["[0.1]"]), \
                mock.patch.object(hbi, "connect", return_value=conn), \
                mock.patch.object(hbi, "existing_doc_ids",
                                  return_value={"xj3buf-" +
                                                memory_buffer.pending()[0]["id"]}), \
                mock.patch.object(memory_buffer, "mark_done",
                                  return_value=1) as md:
            r = hbi.run(dry_run=False)
        self.assertTrue(r["ok"])
        self.assertEqual(r["imported"], 0, "已入库的不得重复插")
        self.assertEqual(r["skipped"], 1)
        md.assert_called_once()

    def test_empty_pool_is_noop(self):
        memory_buffer.mark_done([i["id"] for i in memory_buffer.pending()])
        with mock.patch.object(hbi, "load_model",
                               side_effect=AssertionError("池空不该加载模型")):
            r = hbi.run(dry_run=False)
        self.assertTrue(r["ok"])
        self.assertEqual(r["imported"], 0)


if __name__ == "__main__":
    unittest.main()
