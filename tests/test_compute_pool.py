# -*- coding: utf-8 -*-
"""批154 算力池/检查点/脑暴 测试锚。"""
import base64
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

import brainstorm
import checkpoint
import compute_pool


class PickNodeTests(unittest.TestCase):
    def _nodes(self):
        return [
            {"node": "PC-main", "kind": "pc", "cpu_idle": 55,
             "mem_free_mb": 16000, "power": "AC", "online": True},
            {"node": "orangepi-3b", "kind": "mesh", "cpu_idle": 92,
             "mem_free_mb": 1800, "power": "AC", "online": True},
            {"node": "phone", "kind": "mesh", "cpu_idle": 70,
             "mem_free_mb": 3000, "power": "battery_20",
             "battery_pct": 20, "online": True},
        ]

    def test_long_task_avoids_battery(self):
        n = compute_pool.pick_node(need_mem_mb=500, long_task=True,
                                   nodes=self._nodes())
        self.assertIn(n, ("PC-main", "orangepi-3b"))   # 电池 20% 淘汰

    def test_low_battery_excluded(self):
        nodes = self._nodes()
        nodes[0].update(cpu_idle=10, mem_free_mb=100)   # PC 弱化
        n = compute_pool.pick_node(need_mem_mb=500, long_task=True,
                                   nodes=nodes)
        self.assertEqual(n, "orangepi-3b")   # 电池节点仍被淘汰

    def test_offline_excluded(self):
        nodes = self._nodes()
        for n in nodes:
            n["online"] = n["node"] == "PC-main"
        self.assertEqual(compute_pool.pick_node(nodes=nodes), "PC-main")

    def test_remembered_choice_respected(self):
        tmp = tempfile.mkdtemp(prefix="pool_kv_")
        with mock.patch.object(compute_pool, "_kv_path",
                               return_value=os.path.join(tmp, "kv.json")):
            compute_pool.kv_set("sensor.poll", "orangepi-3b")
            nodes = self._nodes()
            n = compute_pool.pick_node(cap="sensor.poll", nodes=nodes)
        self.assertEqual(n, "orangepi-3b")
        shutil.rmtree(tmp, ignore_errors=True)


class GraceDispatchTests(unittest.TestCase):
    def setUp(self):
        compute_pool.reset_pending_for_tests()

    def tearDown(self):
        compute_pool.reset_pending_for_tests()

    def test_grace_cancel_prevents_dispatch(self):
        fired = []
        with mock.patch.object(compute_pool, "pick_node",
                               return_value="orangepi-3b"):
            did = compute_pool.stage_dispatch(
                "sensor.poll", {}, dispatch_fn=lambda n, c, p: fired.append(n),
                grace=0.2)
            self.assertTrue(compute_pool.cancel_pending(did))
            time.sleep(0.5)
        self.assertEqual(fired, [])

    def test_grace_expires_dispatches(self):
        fired = []
        with mock.patch.object(compute_pool, "pick_node",
                               return_value="orangepi-3b"):
            did = compute_pool.stage_dispatch(
                "sensor.poll", {}, dispatch_fn=lambda n, c, p: fired.append(n),
                grace=0.2)
            time.sleep(0.5)
        self.assertEqual(fired, ["orangepi-3b"])
        self.assertIsNone(compute_pool.pending_list() and
                          [p for p in compute_pool.pending_list()
                           if p["id"] == did] or None)

    def test_high_risk_rejected_before_stage(self):
        """高危 cap 在编排层拦截（UI 侧调用前断言），不得进宽限通道。"""
        from agent_state import lease_manager
        self.assertTrue(lease_manager.is_high_risk_cap("file.delete"))
        self.assertFalse(lease_manager.is_high_risk_cap("sensor.poll"))


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp(prefix="ckpt_")

    def tearDown(self):
        shutil.rmtree(self.data, ignore_errors=True)

    def test_resume_midway_matches_uninterrupted(self):
        chunks = list(range(1, 11))

        def step(i, meta):
            meta["sum"] = meta.get("sum", 0) + chunks[i] * chunks[i]
            return meta

        # 进程 A：跑一半存档退出
        meta = {"sum": 0}
        for i in range(5):
            meta = step(i, meta)
            checkpoint.save("job-1", i + 1, 10, meta, data_dir=self.data)
        st = checkpoint.load("job-1", data_dir=self.data)
        self.assertEqual(st["done"], 5)
        # 进程 B：接管续跑至完成
        final = checkpoint.resume_or_start("job-1", 10, step,
                                           data_dir=self.data)
        self.assertEqual(final["sum"], sum(n * n for n in chunks))

    def test_corrupt_checkpoint_returns_none(self):
        p = checkpoint._path("bad", data_dir=self.data)
        open(p, "w", encoding="utf-8").write("{broken")
        self.assertIsNone(checkpoint.load("bad", data_dir=self.data))

    def test_whitelisted_task_id_sanitized(self):
        p = checkpoint._path("../evil", data_dir=self.data)
        self.assertTrue(p.endswith("evil.json"))
        self.assertNotIn("..", os.path.basename(p))


class BrainstormTests(unittest.TestCase):
    def _fake_post(self, ideas_text):
        def post(url, payload, timeout):
            return {"message": {"content": ideas_text}}
        return post

    def test_generate_parses_lines(self):
        text = "- 脑洞一：给猫戴VR\n- 脑洞二：反向日历\n2. 脑洞三：会飞的桌子"
        ideas = brainstorm.generate("X", post=self._fake_post(text))
        self.assertEqual(len(ideas), 3)
        self.assertIn("给猫戴VR", ideas[0])

    def test_relevance_filter_drops_real_offtopic(self):
        """批155 续4 锚：真实跑题样本必须被过滤，对题样本必须留下。"""
        ideas = ["用冰糖葫芦串起一群恐龙", "深海里种海洋植物",
                 "智能插座自动切断待机电器电源", "LED 灯自动调光省电"]
        kept = brainstorm._relevance_filter("让家里更省电", ideas)
        self.assertNotIn("用冰糖葫芦串起一群恐龙", kept)
        self.assertNotIn("深海里种海洋植物", kept)
        self.assertIn("智能插座自动切断待机电器电源", kept)
        self.assertIn("LED 灯自动调光省电", kept)

    def test_strip_item_removes_json_fragments(self):
        """批155 续4 锚：JSON 残片引号/逗号必须剥干净。"""
        self.assertEqual(brainstorm._strip_item('"…微型装置。",'), "…微型装置")
        self.assertEqual(brainstorm._strip_item('1. 智能插座省电'), "智能插座省电")
        self.assertEqual(brainstorm._strip_item('["嵌套数组残片"]'), "嵌套数组残片")

    def test_generate_filters_offtopic_and_retries_low_temp(self):
        """批155 续5 锚：首轮全跑题 → 降 temp 0.7 重试，返回对题条目。"""
        calls = []
        texts = ['["水陆两用车", "永动机飞行汽车", "水直接变汽油", "自愈可食用潜艇"]',
                 '["智能插座自动断电", "LED 灯自动调光", "空调感应调温省电", '
                 '"待机电器一键断电", "峰谷电时段自动洗衣", "光伏板供阳台照明"]']
        def post(url, payload, timeout):
            calls.append(payload["options"]["temperature"])
            return {"message": {"content": texts[len(calls) - 1]}}
        ideas = brainstorm.generate("让家里更省电", post=post)
        self.assertEqual(calls, [0.9, 0.7])
        self.assertGreaterEqual(len(ideas), 5)
        self.assertIn("智能插座自动断电", ideas)
        self.assertNotIn("永动机飞行汽车", ideas)

    def test_generate_merges_rounds_until_five(self):
        """批155 续5 锚：两轮各 4 条 → 合并去重凑足 ≥5，不满足继续降温。"""
        calls = []
        texts = ['["智能插座自动断电", "LED 灯自动调光", "空调感应调温省电", '
                 '"待机电器一键断电"]',
                 '["峰谷电时段自动洗衣", "智能插座自动断电", "光伏板供阳台照明", '
                 '"空调感应调温省电"]']
        def post(url, payload, timeout):
            calls.append(payload["options"]["temperature"])
            return {"message": {"content": texts[len(calls) - 1]}}
        ideas = brainstorm.generate("让家里更省电", post=post)
        self.assertEqual(calls, [0.9, 0.7])
        self.assertEqual(len(ideas), 6)
        self.assertEqual(len(set(ideas)), 6)

    def test_generate_no_retry_when_all_relevant(self):
        texts = ['["智能插座省电", "LED 灯调光", "空调调温", "待机断电", '
                 '"光伏照明"]']
        calls = []
        def post(url, payload, timeout):
            calls.append(1)
            return {"message": {"content": texts[0]}}
        ideas = brainstorm.generate("让家里更省电", post=post)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(ideas), 5)

    def test_options_are_local_divergence_profile(self):
        self.assertEqual(brainstorm.BRAINSTORM_OPTIONS["temperature"], 0.9)
        self.assertEqual(brainstorm.BRAINSTORM_OPTIONS["top_p"], 0.95)
        self.assertEqual(brainstorm.BRAINSTORM_OPTIONS["top_k"], 100)

    def test_keep_alive_zero_unloads_after_generate(self):
        """批156 锚：脑暴请求必须 keep_alive=0——生成完立即卸载模型释放显存。"""
        captured = {}
        def post(url, payload, timeout):
            captured.update(payload)
            return {"message": {"content": '["智能插座省电", "LED 灯调光", '
                                '"空调调温", "待机断电", "光伏照明"]'}}
        brainstorm.generate("让家里更省电", post=post)
        self.assertEqual(captured.get("keep_alive"), 0)

    def test_generate_uses_local_url_only(self):
        """零云端红线锚：没有专门配置时 base_url 必须取 brain.LOCAL_URL（本地）。

        2026-11-19：批170 起发散地址可独立指板端（XIAOJU3_BRAINSTORM_URL），
        本机 .env 里已配成 `http://198.18.31.0:11434/api/chat`——旧写法不隔离
        env，断言默认值会被真实配置打破（假红）。改为显式清空该 env 再测回退，
        另加一支测 env 优先级，两条分支都锁住。
        """
        import brain
        captured = {}
        def post(url, payload, timeout):
            captured["url"] = url
            return {"message": {"content": "- 测试用脑洞样例内容"}}
        with mock.patch.dict(os.environ, {"XIAOJU3_BRAINSTORM_URL": ""}), \
             mock.patch.object(brain, "LOCAL_URL", "http://127.0.0.1:11434/api/chat"), \
             mock.patch.object(brain, "LOCAL_MODEL", "qwen3:8b"), \
             mock.patch.object(brain, "LOCAL_MODEL_SMALL", None):
            ideas = brainstorm.generate("测试", post=post)
        self.assertTrue(captured["url"].startswith("http://127.0.0.1:11434"))
        self.assertEqual(ideas, ["测试用脑洞样例内容"])

    def test_brainstorm_url_env_takes_precedence(self):
        """批170 锚：配了 XIAOJU3_BRAINSTORM_URL 时以它为准（主脑档不被连带搬家）。"""
        import brain
        captured = {}
        def post(url, payload, timeout):
            captured["url"] = url
            return {"message": {"content": "样例"}}
        with mock.patch.dict(os.environ,
                             {"XIAOJU3_BRAINSTORM_URL": "http://192.0.2.9:11434/api/chat"}), \
             mock.patch.object(brain, "LOCAL_URL", "http://127.0.0.1:11434/api/chat"):
            brainstorm.generate("测试", post=post)
        self.assertEqual(captured["url"], "http://192.0.2.9:11434/api/chat")

    def test_evaluate_payload_trims_and_caps(self):
        sel = ["长" * 200, "短点子"]
        trimmed = brainstorm.evaluate_payload(sel)
        self.assertEqual(len(trimmed[0]), 100)
        self.assertEqual(trimmed[1], "短点子")

    def test_evaluate_messages_architect_prompt(self):
        msgs = brainstorm.evaluate_messages(["点子A", "点子B"])
        self.assertIn("严苛的技术架构师", msgs[0]["content"])
        self.assertIn("点子A", msgs[0]["content"])

    def test_divergence_tag_present(self):
        self.assertIn("未评估", brainstorm.DIVERGENCE_TAG)



class BrainstormModelKeyTests(unittest.TestCase):
    """批155：脑暴发散专用模型键（主脑 r1 发散会输出自辩语，独立选模）。"""

    def test_default_is_qwen_small(self):
        import importlib
        env = {k: v for k, v in os.environ.items() if k != 'BRAINSTORM_MODEL'}
        with mock.patch.dict(os.environ, env, clear=True):
            import importlib as _il
            import brainstorm as _bs
            _il.reload(_bs)
            self.assertEqual(_bs.BRAINSTORM_MODEL, 'qwen3:4b-instruct')

    def test_env_override(self):
        import importlib
        env = dict(os.environ)
        env['BRAINSTORM_MODEL'] = 'qwen2.5:7b'
        with mock.patch.dict(os.environ, env, clear=True):
            import brainstorm as _bs
            importlib.reload(_bs)
            self.assertEqual(_bs.BRAINSTORM_MODEL, 'qwen2.5:7b')
        import importlib as _il2
        import brainstorm as _bs2
        _il2.reload(_bs2)   # 还原，防污染后续测试


if __name__ == "__main__":
    unittest.main()


class BrainstormBaseUrlTests(unittest.TestCase):
    """批170续：发散地址独立 env（XIAOJU3_BRAINSTORM_URL）——脑暴可切板端
    而主脑档不被连带搬家；缺省回退 brain.LOCAL_URL。"""

    def test_env_base_url_override(self):
        import brain
        captured = {}
        def post(url, payload, timeout):
            captured["url"] = url
            return {"message": {"content":
                    '["智能插座省电", "LED 灯调光", "空调调温", "待机断电", '
                    '"光伏照明"]'}}
        with mock.patch.dict(os.environ, {
                "XIAOJU3_BRAINSTORM_URL": "http://198.18.31.0:11434",
                "BRAINSTORM_MODEL": "qwen2.5:3b"}), \
                mock.patch.object(brain, "LOCAL_URL", "http://127.0.0.1:1"):
            ideas = brainstorm.generate("让家里更省电", post=post)
        self.assertEqual(captured["url"], "http://198.18.31.0:11434")
        self.assertGreaterEqual(len(ideas), 5)

    def test_default_falls_back_to_local_url(self):
        import brain
        captured = {}
        def post(url, payload, timeout):
            captured["url"] = url
            return {"message": {"content":
                    '["智能插座省电", "LED 灯调光", "空调调温", "待机断电", '
                    '"光伏照明"]'}}
        env = {k: v for k, v in os.environ.items()
               if k not in ("XIAOJU3_BRAINSTORM_URL", "BRAINSTORM_MODEL")}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(brain, "LOCAL_URL",
                                  "http://127.0.0.1:11434"):
            brainstorm.generate("让家里更省电", post=post)
        self.assertEqual(captured["url"], "http://127.0.0.1:11434")


class BraceBlobTests(unittest.TestCase):
    """批171 生产实锚：3b 把多条以 {"…"},{"…" 连成一行时必须正确拆分。"""

    BLOB = ('{"智能饮食系统，根据宠物年龄和健康状况调整食物量"},'
            '{"宠物远程健康监测装置，通过无线信号监控宠物健康"},'
            '{"宠物自适应运动游戏机，结合AI调节运动强度"},'
            '{"宠物智能睡眠监控系统，监测睡眠质量调整作息时间"},'
            '{"宠物情绪识别眼镜，通过宠物眼底判断情绪健康状态"},'
            '{"宠物自动运动轨迹规划设备，结合GPS和AI设计最佳运动路线"}')

    def test_brace_blob_splits_into_independent_items(self):
        ideas = brainstorm._parse_ideas(self.BLOB)
        self.assertEqual(len(ideas), 6)
        for it in ideas:
            self.assertNotIn("{", it)
            self.assertNotIn("}", it)
            self.assertNotIn('"', it)

    def test_brace_blob_via_generate_topic_relevant(self):
        def post(url, payload, timeout):
            return {"message": {"content": self.BLOB}}
        ideas = brainstorm.generate("帮宠物更健康", post=post)
        self.assertGreaterEqual(len(ideas), 5)
        for it in ideas:
            self.assertIn("宠物", it)


class BrainstormV2QualityTests(unittest.TestCase):
    """批181 脑暴质量改造：多视角分桶、语义筛、近重复去除、提示词反面示例。

    老板令（2026-11-22）：质量优先，慢无所谓——分桶后每轮可能要跑几分钟。
    """

    _FIVE_RELEVANT = ('["智能插座省电", "LED 灯调光", "空调调温省电", '
                      '"待机断电", "光伏发电照明"]')

    def test_default_persona_is_single_call(self):
        """未设 BRAINSTORM_PERSONAS 时必须仍只发一次（向后兼容离线/导出）。"""
        calls = []

        def post(url, payload, timeout):
            calls.append(payload)
            return {"message": {"content": self._FIVE_RELEVANT}}

        brainstorm.generate("让家里更省电", post=post)
        self.assertEqual(len(calls), 1)

    def test_multi_persona_one_call_each_and_distinct_systems(self):
        """personas=4 → 四个视角各发一次，且系统提示各不相同（防假分桶）。"""
        calls = []

        def post(url, payload, timeout):
            calls.append(payload)
            return {"message": {"content": self._FIVE_RELEVANT}}

        brainstorm.generate("让家里更省电", post=post, personas=4)
        self.assertEqual(len(calls), 4)
        systems = {c["messages"][0]["content"] for c in calls}
        self.assertEqual(len(systems), 4)

    def test_prompt_bans_commons_and_requires_mechanism(self):
        """提示词必须点名反面示例，并要求写触发条件与机制。"""
        p = brainstorm._user_prompt("让家里更省电")
        self.assertIn("禁止出现", p)
        self.assertIn("触发", p)
        self.assertIn("机制", p)
        self.assertIn("节能电器", p)

    def test_semantic_filter_drops_offtopic_keeps_related(self):
        topic_vec = [1.0, 0.0, 0.0, 0.0]
        ideas = ["同题点子", "正交跑题"]
        vecs = [[0.9, 0.1, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]]
        kept, kept_vecs = brainstorm._semantic_keep(topic_vec, ideas, vecs)
        self.assertIn("同题点子", kept)
        self.assertNotIn("正交跑题", kept)
        self.assertEqual(len(kept), len(kept_vecs))

    def test_near_duplicate_removed(self):
        ideas = ["冰箱门开太久就提醒并降频", "冰箱门开太久就提醒并降频改",
                 "热水器按需加热"]
        vecs = [[1.0, 0.0, 0.0], [0.999, 0.001, 0.0], [0.0, 1.0, 0.0]]
        kept, _ = brainstorm._dedupe_near(ideas, vecs)
        self.assertEqual(len(kept), 2)
        self.assertIn("热水器按需加热", kept)

    def test_embed_url_normalizes_chat_suffix(self):
        self.assertEqual(
            brainstorm._embed_url("http://198.18.31.0:11434/api/chat"),
            "http://198.18.31.0:11434/api/embed")
        self.assertEqual(brainstorm._embed_url("http://127.0.0.1:11434"),
                         "http://127.0.0.1:11434/api/embed")

    def test_embed_failure_falls_back_to_keyword_filter(self):
        """向量服务不可用时不许抛错、不许编造：退回关键词筛。"""
        def post(url, payload, timeout):
            return {"message": {"content":
                    '["智能插座自动断电", "永动机飞行汽车"]'}}

        def bad_embed(texts):
            return None

        ideas = brainstorm.generate("让家里更省电", post=post,
                                    embed=bad_embed, personas=2)
        self.assertIn("智能插座自动断电", ideas)
        self.assertNotIn("永动机飞行汽车", ideas)

    def test_diverse_pick_prefers_relevance_then_spreads(self):
        ideas = ["甲", "乙", "丙"]
        vecs = [[1.0, 0.0], [0.99, 0.01], [0.0, 1.0]]
        picked = brainstorm._diverse_pick(ideas, vecs, 2, [1.0, 0.0])
        self.assertEqual(len(picked), 2)
        self.assertEqual(picked[0], "甲")
        spread = brainstorm._diverse_pick(ideas, vecs, 2, None)
        self.assertIn("丙", spread)

    def test_default_timeout_covers_slow_multi_persona_round(self):
        """批182 锚：4 视角在板端 3b 实测 422s，默认超时必须大于它，否则必被掐断。"""
        import inspect

        default = inspect.signature(
            brainstorm.generate).parameters["timeout"].default
        self.assertGreater(default, 422)

    def test_refine_pass_adds_critique_and_rewrite_calls(self):
        """BRAINSTORM_REFINE=1：挑刺 + 重写各一次，产出取改写版。"""
        calls = []

        def post(url, payload, timeout):
            calls.append(payload["messages"][0]["content"])
            if len(calls) == 1:
                return {"message": {"content": self._FIVE_RELEVANT}}
            if len(calls) == 2:
                return {"message": {"content": "第1条因果不成立"}}
            return {"message": {"content":
                    '["智能插座自动断电，待机功耗降到0.5瓦", '
                    '"空调按室内人数调风速，省压机启停损耗", '
                    '"热水器只在洗澡前40分钟加热"]'}}

        with mock.patch.dict(os.environ, {"BRAINSTORM_REFINE": "1"}):
            ideas = brainstorm.generate("让家里更省电", post=post)
        self.assertEqual(len(calls), 3)
        self.assertIn("热水器只在洗澡前40分钟加热", ideas)

    def test_refine_failure_keeps_original_ideas(self):
        """挑刺那一步炸了：必须原样返回原点子，绝不丢条、绝不抛异常。"""
        state = {"n": 0}

        def post(url, payload, timeout):
            state["n"] += 1
            if state["n"] >= 2:
                raise RuntimeError("board down")
            return {"message": {"content": self._FIVE_RELEVANT}}

        with mock.patch.dict(os.environ, {"BRAINSTORM_REFINE": "1"}):
            ideas = brainstorm.generate("让家里更省电", post=post)
        self.assertGreaterEqual(len(ideas), 5)

    def test_refine_off_by_default(self):
        """默认不开挑刺：只发一轮，不许多花板子算力。"""
        calls = []

        def post(url, payload, timeout):
            calls.append(1)
            return {"message": {"content": self._FIVE_RELEVANT}}

        env = {k: v for k, v in os.environ.items() if k != "BRAINSTORM_REFINE"}
        with mock.patch.dict(os.environ, env, clear=True):
            brainstorm.generate("让家里更省电", post=post)
        self.assertEqual(len(calls), 1)
