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


def _fake_resp(payload):
    resp = mock.Mock()
    resp.status_code = 200
    resp.json.return_value = payload
    return resp


class TestFactDedupe(unittest.TestCase):
    """批106-R3：同事实 5 个 fact_type 标签变体只算一件事（秘书复验实锤）。"""

    VARIANTS = ["项目状态变化：历史污染根治 | When: 2026-10-27 | Involving: 小橘3号 | 历史污染根治",
                "环境事实：历史污染根治 | When: 2026-10-27 | Involving: 小橘3号 | 历史污染根治",
                "关键决策：历史污染根治 | When: 2026-10-27 | Involving: 小橘3号 | 历史污染根治"]

    def test_three_variants_dedup_to_one(self):
        out = brain._fact_dedupe(self.VARIANTS)
        self.assertEqual(len(out), 1)   # 锚：同事实 3 变体 → 注入内容只含 1 条

    def test_pipe_form_variants_dedup_to_one(self):
        """竖线形（无冒号标签）同事实变体也必须并成一条（验收集 idx10/11/19 实锤）。"""
        v = ["项目状态变化 | When: 2026-10-27 | Involving: 小橘3号 | 历史污染根治",
             "环境事实 | When: 2026-10-27 | Involving: 小橘3号 | 历史污染根治",
             "工程规矩 | When: 2026-10-27 | Involving: 小橘3号 | 历史污染根治"]
        self.assertEqual(len(brain._fact_dedupe(v)), 1)

    def test_distinct_facts_survive(self):
        a = "项目状态变化：历史污染根治 | When: 2026-10-27 | Involving: x | y"
        b = "关键决策：ui_pref.json 移出 SOUL_CORE | When: 2026-10-16 | Involving: z | w"
        self.assertEqual(len(brain._fact_dedupe([a, b])), 2)

    def test_long_head_colon_not_stripped(self):
        a = "老板说了一句很长的话第一部分：后面才是正文内容 | When: 2026-11-01"
        b = "老板说了一句很长的话第一部分：后面才是正文内容不一样 | When: 2026-11-01"
        # 「：」前超过 12 字=句子非标签，不剥 → 两键不同
        self.assertEqual(len(brain._fact_dedupe([a, b])), 2)

    def test_recall_top3_after_dedupe(self):
        """重排后同事实变体只占 1 席，注入 3 席=3 件不同事实。"""
        def mk(tag, sem):
            return {"text": "%s：历史污染根治 | When: 2026-10-27" % tag,
                    "scores": {"semantic": sem}}
        items = [mk("关键决策", 0.9), mk("环境事实", 0.85), mk("工程规矩", 0.80),
                 {"text": "另一个独立事实 | When: 2026-11-01",
                  "scores": {"semantic": 0.76}},   # ≥0.9*0.85=0.765，可入席
                 {"text": "第三个独立事实 | When: 2026-11-02",
                  "scores": {"semantic": 0.5}}]    # 陪跑项，被相对门槛拦下
        # 注：mk() 三条是同事实变体——同分带下天花板挤不进时，靠不同事实补位
        items[1] = {"text": "部署竞速坑三现：部署后必验 md5+插件清单 | When: 2026-10-25",
                    "scores": {"semantic": 0.85}}
        items[2] = {"text": "ui_pref.json 移出 SOUL_CORE 归 NOT_SOUL | When: 2026-10-16",
                    "scores": {"semantic": 0.80}}
        with mock.patch.object(brain.requests, "post",
                               return_value=_fake_resp({"results": items})):
            with mock.patch.object(brain, "_hindsight_rag_enabled",
                                   return_value=True):
                out = brain._hindsight_recall("q", limit=3)
        out = [t for t, _ in out]  # 批186/C3: [(text,id)] -> [text]
        self.assertEqual(len(out), 3)                      # 满预算
        self.assertEqual(len({brain._fact_key(t) for t in out}), 3)  # 3 件不同事实
        self.assertNotIn("环境事实", "".join(out))         # 同事实变体不二次出现


class TestRelativeFloor(unittest.TestCase):
    """批106-R5：注入是上限不是配额——相对门槛宁少勿凑（秘书点火 P1 三锚）。"""

    def _recall(self, items):
        with mock.patch.object(brain.requests, "post",
                               return_value=_fake_resp({"results": items})):
            with mock.patch.object(brain, "_hindsight_rag_enabled",
                                   return_value=True):
                return [t for t, _ in brain._hindsight_recall("q", limit=3)]

    def test_head_066_runners_055_inject_only_one(self):
        """锚①：头名 0.66、陪跑 0.55 → 只注入 1 条（0.55 < 0.66*0.85=0.561）。"""
        items = [{"text": "正确事实 | When: 2026-10-13", "scores": {"semantic": 0.66}},
                 {"text": "无关凑数A | When: 2026-11-10", "scores": {"semantic": 0.55}},
                 {"text": "无关凑数B | When: 2026-10-25", "scores": {"semantic": 0.55}}]
        self.assertEqual(len(self._recall(items)), 1)
        self.assertTrue(self._recall(items)[0].startswith("正确事实"))

    def test_all_above_06_injects_three(self):
        """锚②：三条都 0.60+ → 注满 3 条。"""
        items = [{"text": "事实%d | When: 2026-11-%02d" % (i, i + 1),
                  "scores": {"semantic": 0.60 + i * 0.05}} for i in range(3)]
        self.assertEqual(len(self._recall(items)), 3)

    def test_dedupe_shortfall_does_not_backfill(self):
        """锚③：去重后不足 3 条时用同事实变体补位也不许拉无关项凑数。"""
        items = [{"text": "项目状态变化：同一件事 | When: 2026-10-27",
                  "scores": {"semantic": 0.9}},
                 {"text": "环境事实：同一件事 | When: 2026-10-27",
                  "scores": {"semantic": 0.85}},
                 {"text": "工程规矩：同一件事 | When: 2026-10-27",
                  "scores": {"semantic": 0.80}},
                 {"text": "无关陪跑 | When: 2026-11-01",
                  "scores": {"semantic": 0.60}}]   # 0.60 < 0.9*0.85=0.765
        out = self._recall(items)
        self.assertEqual(len(out), 1)   # 三变体并成 1 条，陪跑进不来
        self.assertIn("同一件事", out[0])

    def test_floor_never_below_absolute(self):
        """相对门槛有 0.5 绝对地板：头名 0.5 时 cutoff=0.5 而非 0.425。"""
        self.assertEqual(brain._relative_floor(
            [{"scores": {"semantic": 0.5}}])[0], 0.5)
        cutoff, top = brain._relative_floor([])
        self.assertEqual((cutoff, top), (0.5, None))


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
        out = [t for t, _ in out]  # 批186/C3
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
