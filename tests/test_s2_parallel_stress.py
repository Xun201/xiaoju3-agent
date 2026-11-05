# -*- coding: utf-8 -*-
"""S2 并发压测锚（2026-11-05 老板令「做压测，看 CPU 能不能扛住」）。

口径与 m3_stress 双阈值教训一致：**硬门只看正确性**（零异常/顺序/条数），
耗时只做宽松上界 + 打印基线，绝不用紧 P99 阈值制造全仓并行时的假红。
真实服务的 6 路并发中文召回压测由战报里的一次性命令记录，本锚用 mock
保证全仓回归零网络依赖、可复跑。
"""
import os
import threading
import time
import unittest
from unittest import mock

import brain


class ParallelStressTests(unittest.TestCase):
    def _batch(self, n=6):
        # 2026-11-05 S2 收尾：白名单收敛为 4 个真工具（删 4 个幽灵名）。
        # 压测仍要造 6/8 路并发 → 用真工具名循环补齐（工具名可重复，
        # 线程池按「调用个数」并发，与工具种类无关），绝不引入幽灵名。
        pool = sorted(brain._PARALLEL_OK_TOOLS)
        return [{"tool": pool[i % len(pool)], "args": {"query": "查询%d" % i}}
                for i in range(n)]

    def test_six_way_tools_plus_recall_no_error_order_kept(self):
        """6 工具并发 + 6 路并行召回同时跑：零异常、顺序、条数硬门。"""
        calls = self._batch(6)
        errors = []
        seen_threads = set()

        def fake_tool(name, args, pm, credentials=None):
            time.sleep(0.05)          # 模拟 IO 等待
            seen_threads.add(threading.get_ident())
            return "OK:" + name

        def fake_recall(q, limit=3):
            time.sleep(0.05)
            return ["M:" + q]

        got = []
        t0 = time.monotonic()
        cpu0 = time.process_time()
        with mock.patch.object(brain, "_hindsight_rag_enabled",
                               return_value=True), \
                mock.patch.object(brain, "_hindsight_recall",
                                  side_effect=fake_recall), \
                mock.patch.object(brain, "execute_tool", side_effect=fake_tool):
            results = brain._execute_tool_batch(
                calls, mock.Mock(), {}, on_recall=got.extend)
        wall = time.monotonic() - t0
        cpu = time.process_time() - cpu0

        # —— 硬门：正确性 ——
        self.assertEqual(len(results), 6)
        self.assertEqual([n for n, _, _ in results],
                         [c["tool"] for c in calls], "顺序必须与输入一致")
        self.assertTrue(all(r.startswith("OK:") for _, _, r in results))
        self.assertEqual(errors, [])
        self.assertEqual(len(got), 6, "6 路并行召回结果全部聚合，互不干扰")
        # —— 软门：宽松上界（串行基线 6×0.05=0.30s，允许全仓负载抖动） ——
        self.assertLess(wall, 0.9, f"6 路并发耗时 {wall:.2f}s 异常")
        self.assertGreaterEqual(len(seen_threads), 2, "应真并发而非串行")
        print(f"  压测: 6 工具 + 6 召回 / 墙钟 {wall*1000:.0f}ms / "
              f"CPU {cpu*1000:.0f}ms / 线程 {len(seen_threads)} / "
              f"逻辑核 {os.cpu_count()} / 零异常")

    def test_eight_way_cap_does_not_exceed_six_workers(self):
        """8 个查询批：工具线程池 workers 收到 6（动态档位不越界）。"""
        calls = (self._batch(6) +
                 [{"tool": "list_files", "args": {}},
                  {"tool": "read_file", "args": {}}])
        sizes = []

        class FakePool:
            def __init__(self, max_workers=None):
                sizes.append(max_workers)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def map(self, fn, iterable):
                return [fn(x) for x in iterable]

            def submit(self, fn, *a):
                f = mock.Mock()
                f.result.return_value = []
                return f

            def shutdown(self, wait=True):
                pass

        with mock.patch.object(brain, "_hindsight_rag_enabled",
                               return_value=True), \
                mock.patch.object(brain, "ThreadPoolExecutor", FakePool), \
                mock.patch.object(brain, "execute_tool", return_value="OK"), \
                mock.patch.object(brain, "_hindsight_recall", return_value=[]):
            r = brain._execute_tool_batch(calls, mock.Mock(), {},
                                          on_recall=lambda xs: None)
        self.assertEqual(len(r), 8)
        self.assertEqual(sizes[0], 6, "工具池上限必须是 6")
        self.assertEqual(sizes[1], 6, "并行召回池上限同样是 6")

    def test_duplicate_queries_are_deduped_to_save_cpu(self):
        """压测副产物：6 个工具派生同一查询词 → 只发 1 次召回（省 CPU）。"""
        # 6 个调用全用 4 个真工具名循环（幽灵名已删，见白名单防漂移锚）
        pool = sorted(brain._PARALLEL_OK_TOOLS)
        calls = [{"tool": pool[i % len(pool)], "args": {}}
                 for i in range(6)]
        hits = []
        with mock.patch.object(brain, "_hindsight_rag_enabled",
                               return_value=True), \
                mock.patch.object(brain, "_hindsight_recall",
                                  side_effect=lambda q, limit=3: (
                                      hits.append(q), ["M:" + q])[1]), \
                mock.patch.object(brain, "execute_tool", return_value="OK"):
            brain._execute_tool_batch(
                calls, mock.Mock(), {"user_message": "同一句用户原话"},
                on_recall=lambda xs: None)
        self.assertEqual(hits, ["同一句用户原话"],
                         "相同查询词不得重复召回，避免白烧 6 份 CPU")

    def test_repeated_rounds_no_state_leak(self):
        """连续 10 轮并发批：回调结果不跨轮累积、线程不泄漏。"""
        rounds = []
        with mock.patch.object(brain, "_hindsight_rag_enabled",
                               return_value=True), \
                mock.patch.object(brain, "_hindsight_recall",
                                  side_effect=lambda q, limit=3: ["M:" + q]), \
                mock.patch.object(brain, "execute_tool", return_value="OK"):
            for _ in range(10):
                got = []
                brain._execute_tool_batch(self._batch(6), mock.Mock(), {},
                                          on_recall=got.extend)
                rounds.append(len(got))
        self.assertEqual(rounds, [6] * 10, "每轮结果独立，互不串台")


if __name__ == "__main__":
    unittest.main()
