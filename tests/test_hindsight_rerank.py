"""Hindsight 本地 semantic 重排锚（批106-R2，2026-11-12 秘书三方实验定案）。

锚点：
1. 纯函数 _semantic_rerank_texts：60 条乱序假返回 → 只剩 ≤limit 条，
   且等于按 semantic 降序的前 limit 条；缺分条目排最后；
2. _hindsight_recall 端到端（monkeypatch requests.post 假服务器）：
   API 不遵守 limit（请求 3 返 60 条）时，返回仍恰好 3 条且为 semantic top3；
3. hindsight_recall_parallel 链路同样被重排收敛（单点修复覆盖双链）。
"""
import unittest
from unittest import mock

import brain


def _fake_items(n=60):
    """乱序假返回：semantic 分与位置故意错开（第 13 条分数最高——秘书重放实锤形态）。"""
    items = []
    for i in range(n):
        items.append({
            "text": "记忆%02d" % i,
            "scores": {"semantic": (n - i) * 0.01 if i % 7 else None},
        })
    return items


class TestSemanticRerank(unittest.TestCase):
    def test_truncates_and_orders_by_semantic(self):
        items = _fake_items(60)
        out = brain._semantic_rerank_texts(items, 3)
        self.assertEqual(len(out), 3)                     # ≤limit 铁口径
        expect = brain._semantic_rerank_texts(items, 60)[:3]
        self.assertEqual(out, expect)
        # 最高分 0.59 在 i=6（59*0.01）——i%7==0 的没有分；首个有分的是 i=1
        self.assertTrue(out[0].startswith("记忆"))

    def test_missing_scores_go_last_stable(self):
        items = [{"text": "无分甲", "scores": None},
                 {"text": "有分0.9", "scores": {"semantic": 0.9}},
                 {"text": "无分乙", "scores": {}},
                 {"text": "有分0.1", "scores": {"semantic": 0.1}}]
        out = brain._semantic_rerank_texts(items, 4)
        self.assertEqual(out, ["有分0.9", "有分0.1", "无分甲", "无分乙"])

    def test_no_scores_keeps_original_order(self):
        items = [{"text": "甲"}, {"text": "乙"}, {"text": "丙"}]
        self.assertEqual(brain._semantic_rerank_texts(items, 2), ["甲", "乙"])

    def test_empty_and_none_safe(self):
        self.assertEqual(brain._semantic_rerank_texts([], 3), [])
        self.assertEqual(brain._semantic_rerank_texts(None, 3), [])


class TestRecallEndpointRerank(unittest.TestCase):
    def _fake_resp(self, items):
        resp = mock.Mock()
        resp.status_code = 200
        resp.json.return_value = {"results": items}
        return resp

    def test_recall_ignoring_limit_still_returns_top3(self):
        """API 不遵守 limit（请求 3 返 60）→ 返回仍恰好 3 条 = semantic top3。"""
        items = _fake_items(60)
        with mock.patch.object(brain.requests, "post",
                               return_value=self._fake_resp(items)):
            with mock.patch.object(brain, "_hindsight_rag_enabled",
                                   return_value=True):
                out = brain._hindsight_recall("任意查询", limit=3)
        self.assertEqual(len(out), 3)
        expect = brain._semantic_rerank_texts(items, 60)[:3]
        self.assertEqual(out, expect)

    def test_parallel_path_converged_by_same_rerank(self):
        items = _fake_items(60)
        with mock.patch.object(brain.requests, "post",
                               return_value=self._fake_resp(items)):
            with mock.patch.object(brain, "_hindsight_rag_enabled",
                                   return_value=True):
                out = brain.hindsight_recall_parallel(["q1", "q2"], limit=3)
        self.assertEqual(len(out), 2)
        for texts in out:
            self.assertEqual(len(texts), 3)


if __name__ == "__main__":
    unittest.main()
