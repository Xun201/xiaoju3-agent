# -*- coding: utf-8 -*-
"""批174 主线一：今日履职纯函数测试锚（不发真请求）。"""
import importlib.util
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load_dashboard():
    spec = importlib.util.spec_from_file_location(
        "xd", os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "xiaoju3_dashboard.py"))
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:
        pass   # 模块级依赖缺席时退化为只测可导入部分
    return mod


class DutyPureFnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = _load_dashboard()

    def test_events_to_items_hitl_and_lease(self):
        lines = [
            '{"timestamp":"2026-11-19T10:00:00","category":"hitl",'
            '"action":"confirm","result":"ok"}',
            '{"timestamp":"2026-11-19T11:00:00","category":"lease",'
            '"action":"claim_rejected","result":"refused"}',
            '{"timestamp":"2026-11-18T09:00:00","category":"lease",'
            '"action":"released","result":"ok"}',
            'not-json-garbage',
            '{"timestamp":"2026-11-19T12:00:00","category":"bug_fix",'
            '"action":"x","result":"ok"}',
        ]
        items = self.d._duty_items_from_events(lines, "2026-11-19")
        self.assertEqual(len(items), 2)   # 过滤：昨日 + 非法行 + 开发自用类
        self.assertEqual(items[0]["kind"], "hitl")
        self.assertIn("批准", items[0]["text"])
        self.assertEqual(items[1]["kind"], "lease")
        self.assertIn("拦下", items[1]["text"])
        # 按时间排序
        self.assertTrue(items[0]["ts"] <= items[1]["ts"])

    def test_dispatch_high_risk_label(self):
        lines = ['{"timestamp":"2026-11-19T10:00:00","category":"lease",'
                 '"action":"dispatch_rejected","result":"fail-closed"}']
        items = self.d._duty_items_from_events(lines, "2026-11-19")
        self.assertIn("熔断拦下", items[0]["text"])

    def test_summary_empty_day(self):
        s = self.d._duty_summary([], {"sense_count": 0, "fire_count": 0})
        self.assertIn("安静待命", s["summary"])

    def test_summary_full_counts(self):
        items = [{"ts": "t1", "kind": "hitl", "text": "a"},
                 {"ts": "t2", "kind": "lease", "text": "b"},
                 {"ts": "t3", "kind": "lease", "text": "c"}]
        s = self.d._duty_summary(items, {"sense_count": 2, "fire_count": 3})
        self.assertEqual(s["counts"], {"hitl": 1, "lease": 2,
                                       "privacy": 2, "care": 3})
        self.assertIn("2 次不该看的画面", s["summary"])
        self.assertIn("3 次", s["summary"])


    def test_memory_audit_aggregated_into_one_item(self):
        """批187/C4：记忆注入审计一天只出一行（逐条上屏会淹掉面板）。"""
        lines = [
            '{"timestamp":"2026-11-19T10:00:00","category":"memory",'
            '"action":"inject_with_links","result":"命中3条+邻居1条",'
            '"details":{"main_ids":["a","b","c"],"neighbor_ids":["n1"]}}',
            '{"timestamp":"2026-11-19T10:05:00","category":"memory",'
            '"action":"inject_with_links","result":"命中2条+邻居0条",'
            '"details":{"main_ids":["d","e"],"neighbor_ids":[]}}',
            '{"timestamp":"2026-11-19T10:06:00","category":"memory",'
            '"action":"something_else","details":{}}',
        ]
        items = self.d._duty_items_from_events(lines, "2026-11-19")
        mem = [i for i in items if i["kind"] == "memory"]
        self.assertEqual(len(mem), 1, "记忆审计一天只出一行")
        self.assertIn("2 次", mem[0]["text"])
        self.assertIn("5 条", mem[0]["text"])
        self.assertIn("关联 1 条", mem[0]["text"])

    def test_memory_shows_in_summary(self):
        items = [{"ts": "t1", "kind": "memory", "text": "x"}]
        s = self.d._duty_summary(items, {"sense_count": 0, "fire_count": 0})
        self.assertEqual(s["counts"].get("memory"), 1)
        self.assertIn("翻出记忆 1 次", s["summary"])


if __name__ == "__main__":
    unittest.main()
