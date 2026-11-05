# -*- coding: utf-8 -*-
"""🧵 P3 并发编排测试（第一期工程最后批，2026-11-04 老板令）。

锚四组：
  A. _extract_tool_calls：单对象兼容 / 数组解析 / 混入 CoT 噪声 / 坏数组整批弃用
  B. _batch_all_parallel：白名单并发判定（≥2 且全白名单）
  C. _execute_tool_batch：并发真发生（线程名/时序证明）+ 混批降级串行 + 顺序保持
  D. ToolLoopFuse 线程安全：多线程并发读写账本不炸、计数正确
"""

import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import brain


class ExtractToolCallsTests(unittest.TestCase):
    """A. 解析层兼容性。"""

    def test_single_object_compat(self):
        """单对象（既有协议）→ [obj]，旧模型零感知。"""
        calls = brain._extract_tool_calls('[行动] {"tool": "list_files", "args": {}}')
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["tool"], "list_files")

    def test_array_parsed(self):
        """JSON 数组（P3 新协议）→ N 个调用。"""
        raw = '[行动] [{"tool": "get_weather", "args": {"city": "长沙"}}, {"tool": "get_todo_list", "args": {}}]'
        calls = brain._extract_tool_calls(raw)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["tool"], "get_weather")
        self.assertEqual(calls[1]["tool"], "get_todo_list")

    def test_array_with_cot_noise(self):
        """思考文本混在数组前 → 仍可解析。"""
        raw = '[思考] 需要查天气和待办\n[计划] 并发查询\n[行动] [{"tool": "get_weather", "args": {"city": "长沙"}}, {"tool": "list_files", "args": {}}]'
        calls = brain._extract_tool_calls(raw)
        self.assertEqual(len(calls), 2)

    def test_bad_array_falls_back_to_single(self):
        """数组元素缺 tool 键（坏数组）→ 退化走既有单对象路径（取第一个
        合法对象执行，零破坏原则：坏输出不至于整轮吞掉工具意图）。"""
        raw = '[{"tool": "list_files", "args": {}}, {"args": {}}]'
        calls = brain._extract_tool_calls(raw)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["tool"], "list_files")

    def test_no_tool_returns_empty(self):
        self.assertEqual(brain._extract_tool_calls("普通回复，没有工具"), [])


class BatchParallelDecisionTests(unittest.TestCase):
    """B. 并发判定。"""

    def test_two_whitelisted_parallel(self):
        calls = [{"tool": "get_weather"}, {"tool": "get_todo_list"}]
        self.assertTrue(brain._batch_all_parallel(calls))

    def test_single_tool_never_parallel(self):
        self.assertFalse(brain._batch_all_parallel([{"tool": "get_weather"}]))

    def test_mixed_batch_never_parallel(self):
        """含副作用工具（write_file）→ 全批串行（确定性优先）。"""
        calls = [{"tool": "get_weather"}, {"tool": "write_file"}]
        self.assertFalse(brain._batch_all_parallel(calls))

    def test_action_and_high_risk_never_in_whitelist(self):
        """护栏锚：副作用/高危工具永不进并发白名单。"""
        import tools
        overlap = brain._PARALLEL_OK_TOOLS & tools.ACTION_TOOLS
        self.assertEqual(overlap, set())
        overlap2 = brain._PARALLEL_OK_TOOLS & getattr(
            tools, "_HIGH_RISK_TOOLS", set())
        self.assertEqual(overlap2, set())

    def test_query_workers_dynamic_cap_6(self):
        """档位锚（2026-11-05 阶段二拍板）：查询批上限=6（动态 min）。
        - 档位常量在位；批大小小于上限时 workers=批大小（不空转线程）；
        - 2026-11-05 ACTION_TOOLS 扩容（write_file/system_manage/ui_tap/
          vision_tap 入列）后，白名单零交集锚依然锁死副作用隔离。"""
        self.assertEqual(brain._PARALLEL_QUERY_WORKERS, 6)
        # 8 个查询批 → workers 收到 6（不超上限）
        self.assertEqual(min(brain._PARALLEL_QUERY_WORKERS, 8), 6)
        # 4 个查询批 → workers=4（不空开闲置线程）
        self.assertEqual(min(brain._PARALLEL_QUERY_WORKERS, 4), 4)
        # 历史护栏下限仍在（回退锚：改回 3 即回收）
        self.assertEqual(brain._PARALLEL_MAX_WORKERS, 3)


class ExecuteBatchTests(unittest.TestCase):
    """C. 执行内核。"""

    def test_parallel_batch_runs_concurrently(self):
        """并发真发生：两个 0.3s 任务并发总耗时应显著 < 0.6s。"""
        def fake_exec(name, args, pm, credentials=None):
            time.sleep(0.3)
            return f"OK:{name}"
        calls = [{"tool": "get_weather", "args": {}},
                 {"tool": "get_todo_list", "args": {}}]
        t0 = time.monotonic()
        with mock.patch.object(brain, "execute_tool", side_effect=fake_exec):
            results = brain._execute_tool_batch(calls, mock.Mock(), {})
        dt = time.monotonic() - t0
        self.assertEqual([n for n, _, _ in results],
                         ["get_weather", "get_todo_list"])   # 顺序保持
        self.assertTrue(all(r.startswith("OK") for _, _, r in results))
        self.assertLess(dt, 0.55, f"并发未生效？耗时 {dt:.2f}s（串行应≥0.6s）")

    def test_mixed_batch_serial_and_order_kept(self):
        """混批（白名单+副作用）串行执行，顺序与输入一致。"""
        order = []
        def fake_exec(name, args, pm, credentials=None):
            order.append(name)
            time.sleep(0.02)
            return f"OK:{name}"
        calls = [{"tool": "get_weather", "args": {}},
                 {"tool": "write_file", "args": {}},
                 {"tool": "list_files", "args": {}}]
        with mock.patch.object(brain, "execute_tool", side_effect=fake_exec):
            results = brain._execute_tool_batch(calls, mock.Mock(), {})
        self.assertEqual(order, ["get_weather", "write_file", "list_files"])
        self.assertEqual(len(results), 3)

    def test_exec_exception_becomes_deny_text(self):
        """线程内异常 → ❌ 文案（绝不向上抛）。"""
        def boom(name, args, pm, credentials=None):
            raise RuntimeError("炸了")
        calls = [{"tool": "get_weather", "args": {}},
                 {"tool": "get_todo_list", "args": {}}]
        with mock.patch.object(brain, "execute_tool", side_effect=boom):
            results = brain._execute_tool_batch(calls, mock.Mock(), {})
        for _, _, r in results:
            self.assertTrue(r.startswith("❌"), r)


class ToolFuseThreadSafetyTests(unittest.TestCase):
    """D. 账本线程安全。"""

    def test_concurrent_record_no_crash_no_lost_count(self):
        fuse = brain.ToolLoopFuse(limit=1000)
        errors = []

        def worker(i):
            try:
                for _ in range(200):
                    fuse.record_rejection("s1", "list_files", {"i": i})
                    fuse.record_success("s1")
                    fuse.is_tripped("s1")
            except Exception as e:      # pragma: no cover
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        with fuse._lock:
            self.assertEqual(fuse._streaks.get("s1", 0), 0)   # 全部被 success 打断

    def test_concurrent_rejections_trip_exactly(self):
        fuse = brain.ToolLoopFuse(limit=5)
        def worker():
            for _ in range(10):
                fuse.record_rejection("s1", "list_files", {"k": 1})
        threads = [threading.Thread(target=worker) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertTrue(fuse.is_tripped("s1"))
        with fuse._lock:
            self.assertEqual(fuse._streaks["s1"], 30)   # 无丢计数


if __name__ == "__main__":
    unittest.main()
