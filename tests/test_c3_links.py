# -*- coding: utf-8 -*-
"""批186/C3+C4 测试锚（甲-轻量版）。

①text2id 反查：id 缺失时给 None 不抛
②邻居：图谱接口拿不到 → []；纯函数 _pick_neighbors 的口径真被测到
  （排自环 / 双向取高权 / weight<0.8 丢 / 非 semantic 丢 / 限额 / 带 id）
③体量闸：单条 200 / 整块 1200 真截断
④重复 text 不重复注入

⚠️ 教训（2026-11-27 秘书实抓）：上一版锚把 psycopg2 整个 mock 掉，只测到
「connect 抛异常 → []」，而生产机上根本没有 psycopg2——真实路径一次都没跑过，
测试全绿等于假绿。现在改成「网络层 mock + 纯函数真测」：过滤/去重/排序这段
真逻辑必须有非 mock 的用例。

只跑定向：python -X utf8 -m pytest tests/test_c3_links.py -q
"""
import sys
import unittest
from unittest import mock

sys.path.insert(0, r"F:\Orangepi_number3")
import brain  # noqa: E402


class TestText2Id(unittest.TestCase):
    def test_id_missing_gives_none(self):
        """①recall 返回体缺 id 时，pair 的 id 位是 None，不抛。"""
        items = [
            {"text": "有id条", "id": "u-1", "scores": {"semantic": 0.9}},
            {"text": "没id条", "scores": {"semantic": 0.9}},   # 无 id
        ]
        fake_resp = mock.Mock(status_code=200,
                              **{"json.return_value": {"results": items}})
        with mock.patch.object(brain, "_hindsight_rag_enabled", return_value=True), \
             mock.patch.object(brain.requests, "post", return_value=fake_resp), \
             mock.patch.object(brain, "_relative_floor", return_value=(0.0, 0)), \
             mock.patch.object(brain, "_semantic_rerank_texts",
                               side_effect=lambda rows, lim: [r["text"] for r in rows]), \
             mock.patch.object(brain, "_fact_dedupe", side_effect=lambda rows: rows):
            pairs = brain._hindsight_recall("q", limit=3)
        m = dict(pairs)
        self.assertEqual(m.get("有id条"), "u-1")
        self.assertIsNone(m.get("没id条"))

    def test_grep_no_third_call_site(self):
        """①b：_hindsight_recall 全仓出现点可控：定义 1 + 注入链 1（带括号调用），
        并行召回以函数引用传 pool.submit（无括号），不得有其它带括号调用。"""
        import io
        src = io.open(brain.__file__, encoding="utf-8").read()
        paren_calls = src.count("_hindsight_recall(") - 1   # 扣掉 def 定义行
        self.assertEqual(paren_calls, 1, "带括号调用只允许注入链一处")
        self.assertIn("pool.submit(_hindsight_recall", src, "并行召回以引用传入")


class TestLinkNeighbors(unittest.TestCase):
    def setUp(self):
        # 每个用例前清缓存，避免 300 秒缓存串味
        brain._LINK_GRAPH_CACHE["data"] = None
        brain._LINK_GRAPH_CACHE["ts"] = 0.0

    def test_service_down_returns_empty(self):
        """②Hindsight 图谱接口不通 → [] 且不抛（不阻塞主回答）。"""
        with mock.patch.object(brain.requests, "get",
                               side_effect=Exception("boom")):
            self.assertEqual(brain._link_neighbors(["u-1"], max_n=2), [])
        self.assertEqual(brain._link_neighbors([], max_n=2), [])   # 空 id 直接 []

    def test_non_200_returns_empty(self):
        """②b 接口 500 → []。"""
        with mock.patch.object(brain.requests, "get",
                               return_value=mock.Mock(status_code=500)):
            self.assertEqual(brain._link_neighbors(["u-1"], max_n=2), [])

    def test_graph_parsing_and_pick(self):
        """②c 真解析：图谱原始形状（edges 包一层 data）→ 挑出邻居并带 id。"""
        payload = {
            "nodes": [
                {"data": {"id": "a", "text": "主命中A", "label": "主命中A"}},
                {"data": {"id": "b", "text": "邻居B", "label": "邻居B"}},
                {"data": {"id": "c", "text": "邻居C", "label": "邻居C"}},
            ],
            "edges": [
                # 正常单向语义边
                {"data": {"source": "a", "target": "b",
                          "linkType": "semantic", "weight": 0.9}},
                # 双向对：a->c 0.85，c->a 0.95，只该留高的一边（c）
                {"data": {"source": "a", "target": "c",
                          "linkType": "semantic", "weight": 0.85}},
                {"data": {"source": "c", "target": "a",
                          "linkType": "semantic", "weight": 0.95}},
                # 自环，必须丢
                {"data": {"source": "a", "target": "a",
                          "linkType": "semantic", "weight": 1.0}},
                # 权重不够，必须丢
                {"data": {"source": "a", "target": "b",
                          "linkType": "semantic", "weight": 0.5}},
                # 非语义类型，必须丢
                {"data": {"source": "a", "target": "b",
                          "linkType": "temporal", "weight": 1.0}},
            ],
        }
        resp = mock.Mock(status_code=200, **{"json.return_value": payload})
        with mock.patch.object(brain.requests, "get", return_value=resp):
            got = brain._link_neighbors(["a"], max_n=2)
        texts = [t for t, _w, _i in got]
        ids = [i for _t, _w, i in got]
        self.assertEqual(texts, ["邻居B", "邻居C"], "按权重降序，且双向只留一边")
        self.assertEqual(ids, ["b", "c"], "邻居必须带真 id（审计要用）")
        self.assertEqual(len(got), 2)

    def test_pick_neighbors_pure_rules(self):
        """②d 纯函数口径（完全不碰网络）：限额 / 缺节点 / 排自环。"""
        nodes = {"n1": "主", "n2": "甲", "n3": "乙", "n4": "丙"}
        edges = [
            {"source": "n1", "target": "n2", "linkType": "semantic", "weight": 0.99},
            {"source": "n1", "target": "n3", "linkType": "semantic", "weight": 0.90},
            {"source": "n1", "target": "n4", "linkType": "semantic", "weight": 0.85},
        ]
        self.assertEqual(len(brain._pick_neighbors(nodes, edges, ["n1"], 2)), 2)
        # 目标不在节点表里 → 丢（拿不到 text 就不注入）
        self.assertEqual(
            brain._pick_neighbors(nodes, [{"source": "n1", "target": "ghost",
                                           "linkType": "semantic", "weight": 1.0}],
                                  ["n1"], 2), [])
        # 空入参
        self.assertEqual(brain._pick_neighbors({}, [], ["n1"], 2), [])
        self.assertEqual(brain._pick_neighbors(nodes, edges, [], 2), [])


class TestVolumeGates(unittest.TestCase):
    def _msgs(self):
        return [{"role": "user", "content": "问点什么"}]

    def test_single_and_block_truncation(self):
        """③单条 >200 截断；整块 >1200 截断。"""
        long_text = "长" * 500
        pairs = [(long_text, "u-%d" % i) for i in range(10)]
        with mock.patch.object(brain, "_hindsight_rag_enabled", return_value=True), \
             mock.patch.object(brain, "_hindsight_recall", return_value=pairs), \
             mock.patch.object(brain, "_link_neighbors", return_value=[]), \
             mock.patch.object(brain.time, "time", return_value=0.0):
            msgs = self._msgs()
            brain._inject_hindsight_block(msgs)
        blocks = [m for m in msgs if m.get("role") == "system"
                  and str(m.get("content", "")).startswith("【工程记忆】")]
        self.assertEqual(len(blocks), 1)
        content = blocks[0]["content"]
        # 单条截断：不含 500 连长的完整长串
        self.assertNotIn("长" * 300, content)
        # 整块闸：memory_data 段不超过 1200 字符
        seg = content.split("<memory_data>\n", 1)[1].split("\n</memory_data>", 1)[0]
        self.assertLessEqual(len(seg), 1200)

    def test_duplicate_text_not_injected_twice(self):
        """④主命中与邻居 text 重复时只注入一次。"""
        same = "同一件事"
        pairs = [(same, "u-1")]
        with mock.patch.object(brain, "_hindsight_rag_enabled", return_value=True), \
             mock.patch.object(brain, "_hindsight_recall", return_value=pairs), \
             mock.patch.object(brain, "_link_neighbors",
                               return_value=[(same, 0.9, "u-1")]), \
             mock.patch.object(brain.time, "time", return_value=0.0):
            msgs = self._msgs()
            brain._inject_hindsight_block(msgs)
        content = [m for m in msgs if m.get("role") == "system"][0]["content"]
        self.assertEqual(content.count(same), 1)
        self.assertNotIn("（关联）" + same, content)


if __name__ == "__main__":
    unittest.main()
