"""qq_lifemate 切片 a 测试（2026-10-27）——契约+三闸纯逻辑+工具行为+落账。

覆盖：
- plugin_loader 目录包装载：rejected=0、tools 3 个 ext_ 前缀、setup 建表；
- 唤醒三闸纯逻辑（静默/quiet 跨午夜/日限帽/首次见面）；
- record_fact / scene_report / recall_fact 真库行为（UNIQUE 更新/场景最新）；
- wake_once 落账（chat_log+meta 计数+跨日重置，mock 生成与发送）。

mock 注意：知识库一律临时目录（patch external_dir/data_dir）；唤醒线程在
装载 setup 时真实启动（daemon，600s 间隔不打扰）——用例结束 teardown 冬眠。
"""
import importlib.util
import json
import os
from unittest import mock
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import plugin_loader  # noqa: E402

PLUGIN_SRC = os.path.join(PROJECT_ROOT, "agent_state", "plugins",
                          "qq_lifemate")


# waker 与插件内部 import 的是同一 sys.modules 实例（sys.path 先插插件
# 目录）——否则两个模块对象并存，set_data_dir 作用不到插件用的那一份
if PLUGIN_SRC not in sys.path:
    sys.path.insert(0, PLUGIN_SRC)
import waker  # noqa: E402
import main as main_mod  # noqa: E402
import prompts as prompts_mod  # noqa: E402


class WakeGateTests(unittest.TestCase):
    """唤醒三闸纯逻辑（W1/W2/硬帽——队长拍板契约）。"""

    def setUp(self):
        self.now = datetime(2026, 10, 27, 14, 0, 0)   # 周二 14:00 非 quiet

    def test_not_silent_blocks(self):
        """距上次发声 <4h：不唤醒。"""
        last = "2026-10-27 12:00:00"   # 2h 前
        wake, reason = waker.should_wake(last, self.now, 0)
        self.assertFalse(wake)
        self.assertEqual(reason, "not_silent")

    def test_silence_passed_wakes(self):
        """≥4h：唤醒（原因带静默时长）。"""
        last = "2026-10-27 09:00:00"   # 5h 前
        wake, reason = waker.should_wake(last, self.now, 0)
        self.assertTrue(wake)
        # 切片 c 双轨：低张力=想念轨 miss_，高张力=正事轨 tension_
        self.assertTrue(reason.startswith("miss_")
                        or reason.startswith("tension_"))

    def test_quiet_hours_block(self):
        """W2：23:00-08:00 绝不唤醒（跨午夜两端+午夜本体）。"""
        for h in (23, 0, 3, 7):
            now = self.now.replace(hour=h)
            wake, reason = waker.should_wake(None, now, 0)
            self.assertFalse(wake, f"hour={h} 应被 quiet 挡住")
            self.assertEqual(reason, "quiet")

    def test_quight_ends_at_8(self):
        """08:00 整起不再 quiet（白天可唤醒）。"""
        wake, _ = waker.should_wake(None, self.now.replace(hour=8), 0)
        self.assertTrue(wake)

    def test_daily_cap_blocks_even_if_silent(self):
        """硬帽：当日已 5 次即使静默足够也不唤醒（封号纪律）。"""
        last = "2026-10-26 08:00:00"   # 30h 前
        wake, reason = waker.should_wake(last, self.now, waker.DAILY_CAP)
        self.assertFalse(wake)
        self.assertEqual(reason, "daily_cap")

    def test_first_meet_wakes(self):
        """从未发声（库空）：first_meet 唤醒。"""
        wake, reason = waker.should_wake(None, self.now, 0)
        self.assertTrue(wake)
        self.assertEqual(reason, "first_meet")

    def test_bad_ts_treated_as_first_meet(self):
        """ts 损坏：保守按首次处理。"""
        wake, reason = waker.should_wake("垃圾数据", self.now, 0)
        self.assertTrue(wake)
        self.assertEqual(reason, "first_meet")


class SliceCTests(unittest.TestCase):
    """切片 c：张力双轨/格式红线/facts 注入/每日回放。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lm_c_")
        waker.set_data_dir(self.tmp)

    def tearDown(self):
        waker.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_tension_fast_track_halves_silence(self):
        """张力≥0.6：静默阈值减半（正事轨）。"""
        now = datetime(2026, 10, 27, 14, 0, 0)
        last = "2026-10-27 11:30:00"   # 2.5h 前
        wake, _ = waker.should_wake(last, now, 0, tension=0.0)
        self.assertFalse(wake)
        wake, reason = waker.should_wake(last, now, 0, tension=0.7)
        self.assertTrue(wake)
        self.assertTrue(reason.startswith("tension_"))

    def test_tension_low_keeps_4h(self):
        """张力低：维持 4h（想念轨不变）。"""
        now = datetime(2026, 10, 27, 14, 0, 0)
        last = "2026-10-27 12:00:00"   # 2h 前（<4h）
        wake, _ = waker.should_wake(last, now, 0, tension=0.1)
        self.assertFalse(wake)

    def test_cap_and_quiet_still_win(self):
        """硬帽与 quiet 优先于张力（帽/quiet 不因张力放行）。"""
        now = datetime(2026, 10, 27, 23, 30, 0)
        wake, reason = waker.should_wake(None, now, 0, tension=0.9)
        self.assertFalse(wake)
        self.assertEqual(reason, "quiet")

    def test_arbitrate_veto_rewrite(self):
        """仲裁一票否决（2026-10-28 架构诊断）：Prompt 含 REWRITE 三态+
        剥夺润色权死命令；流程接云端重写分支。"""
        import inspect as _inspect
        from unittest import mock as _mock
        src = _inspect.getsource(waker)
        self.assertIn("REWRITE:", src)
        self.assertIn("质检员兼救场员", src)
        self.assertIn("强行塞入主人偏好", src)
        ok, info = waker.arbitrate_wake.__doc__ and (False, "") or (False, "")
        # 行为级：mock 云端返回 REWRITE 文案 → (False, 'REWRITE:...')
        with _mock.patch("brain.ask_cloud",
                                return_value="REWRITE:主人～小橘在呢喵"):
            ok, info = waker.arbitrate_wake("崩坏草稿", "facts")
        self.assertFalse(ok)
        self.assertTrue(info.startswith("REWRITE:"))
        self.assertIn("主人～小橘在呢喵", info)

    def test_strip_role_name_prefix(self):
        """角色名标签（2026-10-28 唤醒实锤）：waker 出口同样剥开头标签。"""
        self.assertEqual(waker.strip_prefix_noise("小橘： 主人最近好吗"),
                         "主人最近好吗")
        self.assertEqual(waker.strip_prefix_noise("Bot: 嗨"), "嗨")
        self.assertEqual(waker.strip_prefix_noise("正文说小橘：三个字"),
                         "正文说小橘：三个字")

    def test_qq_recent_digest_quote_format(self):
        """注入侧引述式（根治①）：行格式="X说过：「…」"而非轮次标签
        "X：…"——防 r1 复读"小橘："进正文。"""
        import inspect
        src = inspect.getsource(waker.qq_recent_digest)
        self.assertIn("说过：「", src)
        self.assertNotIn('f"{who}：{c', src)

    def test_strip_prefix_noise(self):
        self.assertEqual(waker.strip_prefix_noise("那句话：主人好"),
                         "主人好")
        self.assertEqual(waker.strip_prefix_noise("回复：在呢"), "在呢")
        self.assertEqual(waker.strip_prefix_noise("正常话"), "正常话")

    def test_facts_digest(self):
        db = waker._db()
        db.execute("INSERT INTO facts(key, value, ts) VALUES(?,?,?)",
                   ("喜欢的饮料", "热可可", "2026-10-27 10:00"))
        db.commit()
        d = waker.facts_digest(db)
        db.close()
        self.assertIn("喜欢的饮料=热可可", d)

    def test_facts_digest_empty(self):
        db = waker._db()
        d = waker.facts_digest(db)
        db.close()
        self.assertIn("还没有记住", d)

    def test_daily_replay_persists_facts(self):
        """回放：LLM 总结行→facts 落库+meta 防重。"""
        db = waker._db()
        db.execute("INSERT INTO chat_log(role, content, ts, kind) "
                   "VALUES('assistant','想你了','2026-10-27 10:00','w')")
        db.commit()
        db.close()
        with patch("brain.ask_local",
                   return_value="饮料=热可可\n心情=想主人\n无"):
            waker.try_daily_replay(datetime(2026, 10, 28, 3, 10, 0))
        db = waker._db()
        n = db.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
        replays = db.execute("SELECT v FROM meta WHERE k='replay_date'"
                             ).fetchall()
        db.close()
        self.assertEqual(n, 2)   # "无" 行不落
        self.assertEqual(replays[0][0], "2026-10-28")

    def test_daily_replay_once_per_day(self):
        """同日二次检查不重复回放（meta 防重）。"""
        with patch("brain.ask_local", return_value="a=b"):
            waker.try_daily_replay(datetime(2026, 10, 28, 3, 10, 0))
            with patch("brain.ask_local") as second:
                waker.try_daily_replay(datetime(2026, 10, 28, 4, 10, 0))
                second.assert_not_called()

    def test_replay_before_hour_skipped(self):
        """03:00 前不回放。"""
        with patch("brain.ask_local") as a:
            waker.try_daily_replay(datetime(2026, 10, 28, 2, 0, 0))
            a.assert_not_called()


class StickerParseHardeningTests(unittest.TestCase):
    """标注解析加固（真机 [可爱/开心] 漏网修复）+假承诺防线锚。"""

    def test_mid_slash_annotation_extracted(self):
        """中间 [可爱/开心]：提取首个词+剥除（真机漏网复现场景）。"""
        c, kw = waker.extract_sticker_keyword("太开心了[可爱/开心]，希望你也开心！")
        self.assertEqual(c, "太开心了，希望你也开心！")
        self.assertEqual(kw, "可爱")

    def test_plain_text_untouched(self):
        c, kw = waker.extract_sticker_keyword("没有标注的普通话")
        self.assertEqual(c, "没有标注的普通话")
        self.assertIsNone(kw)

    def test_strip_mid_emotion_annotation(self):
        """strip 兜底：含情绪词的中间短标注剥除。"""
        self.assertEqual(waker.strip_prefix_noise("太开心了[可爱/开心]，希望你也开心！"),
                         "太开心了，希望你也开心！")

    def test_record_fact_note_has_dead_order(self):
        """假承诺防线锚：ext_record_fact note 必须含死命令（2026-10-27
        真机实锤：模型口头'已存入'未调工具）。"""
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "lm_note_check",
            os.path.join(PROJECT_ROOT, "agent_state", "plugins",
                         "qq_lifemate", "__init__.py"),
            submodule_search_locations=[
                os.path.join(PROJECT_ROOT, "agent_state", "plugins",
                             "qq_lifemate")])
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        note = next(t["note"] for t in mod.PLUGIN()["tools"]
                    if t["name"] == "ext_record_fact")
        self.assertIn("必须", note)
        self.assertIn("不许", note)


class PersonConversionTests(unittest.TestCase):
    """人称转换（人格认知 Bug 修复）：主人第一人称落库前转第三人称。"""

    def test_to_third_person_basic(self):
        from agent_state.state_manager import to_third_person_memory as t3
        self.assertEqual(t3("我最喜欢玩明日方舟"), "主人最喜欢玩明日方舟")
        self.assertEqual(t3("我喜欢在周末打游戏"), "主人喜欢在周末打游戏")
        self.assertEqual(t3("我的账号是Lv60"), "主人的账号是Lv60")

    def test_to_third_person_sentence_mid(self):
        from agent_state.state_manager import to_third_person_memory as t3
        self.assertEqual(
            t3("周末打半天游戏，我的账号是Lv60"),
            "周末打半天游戏，主人的账号是Lv60")

    def test_to_third_person_non_first_person_untouched(self):
        from agent_state.state_manager import to_third_person_memory as t3
        self.assertEqual(t3("今天天气不错"), "今天天气不错")
        self.assertEqual(t3(""), "")

    def test_record_fact_converts_first_person(self):
        """record_fact 落库前转换：value 的"我"变"主人"。"""
        tmp = tempfile.mkdtemp(prefix="lm_person_")
        waker.set_data_dir(tmp)
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location(
                "agent_state_plugins_qq_lifemate",
                os.path.join(PLUGIN_SRC, "__init__.py"),
                submodule_search_locations=[PLUGIN_SRC])
            mod = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = mod
            spec.loader.exec_module(mod)
            mod.record_fact(key="喜欢的游戏", value="我最喜欢玩明日方舟")
            db = waker._db()
            v = db.execute("SELECT value FROM facts WHERE key='喜欢的游戏'"
                           ).fetchone()[0]
            db.close()
            self.assertEqual(v, "主人最喜欢玩明日方舟")
        finally:
            waker.stop()
            shutil.rmtree(tmp, ignore_errors=True)


class MultiBrainTests(unittest.TestCase):
    """多脑协作 MVP（design_multi_brain.md）：仲裁脑/降级模板/防脑回。"""

    def setUp(self):
        # M2.11.11 P0 事故锁：测真实发送路径时临时关 TEST_MODE（直接赋值，
        # 不用 patch.dict——conftest autouse fixture 恢复顺序会把 TEST_MODE
        # 弹回 '1' 导致物理断发拦住测试，实测实锤）
        os.environ["XIAOJU3_TEST_MODE"] = "0"
        self.addCleanup(os.environ.__setitem__, "XIAOJU3_TEST_MODE", "1")
        waker._TEXT_FINGERPRINTS.clear()
        self.tmp = tempfile.mkdtemp(prefix="lm_mb_")
        waker.set_data_dir(self.tmp)
        self.now = datetime(2026, 10, 27, 14, 0, 0)

    def tearDown(self):
        waker.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_arbitrate_pass(self):
        with patch("brain.ask_cloud", return_value="PASS"):
            ok, why = waker.arbitrate_wake("主人最喜欢玩明日方舟啦", "主人的游戏")
        self.assertTrue(ok)
        self.assertEqual(why, "PASS")

    def test_arbitrate_fail_on_leak(self):
        with patch("brain.ask_cloud",
                   return_value="FAIL:第一人称代入主人的记忆"):
            ok, why = waker.arbitrate_wake("我最喜欢玩明日方舟", "主人的游戏")
        self.assertFalse(ok)
        self.assertIn("FAIL", why)

    def test_arbitrate_cloud_down_is_fail(self):
        """云端挂=FAIL（宁降级模板不赌 r1）。"""
        with patch("brain.ask_cloud", side_effect=RuntimeError("断网")):
            ok, why = waker.arbitrate_wake("嗨", "")
        self.assertFalse(ok)
        self.assertIn("仲裁异常", why)

    def test_wake_once_fail_twice_falls_back_template(self):
        """表达脑两次渲染均被仲裁否决→模板降级（人称 100% 安全）且发送。"""
        with patch.object(waker, "generate_wake_text",
                          return_value=("我最喜欢玩明日方舟", None)),              patch.object(waker, "arbitrate_wake",
                          return_value=(False, "FAIL:抢戏")),              patch.object(waker, "send_qq", return_value=True) as sq:
            self.assertTrue(waker.wake_once(self.now))
        sent = sq.call_args[0][0]
        self.assertIn("主人", sent)          # 模板含主人
        self.assertNotIn("我最喜欢玩", sent)  # 绝不发抢戏文本
        self.assertNotIn("明日方舟", sent)    # 模板不带记忆细节

    def test_wake_once_pass_goes_through(self):
        """仲裁 PASS：原文发送。"""
        with patch.object(waker, "generate_wake_text",
                          return_value=("主人最喜欢玩明日方舟啦，陪你玩", None)),              patch.object(waker, "arbitrate_wake", return_value=(True, "PASS")),              patch.object(waker, "send_qq", return_value=True) as sq:
            self.assertTrue(waker.wake_once(self.now))
        self.assertIn("主人最喜欢玩明日方舟啦", sq.call_args[0][0])

    def test_send_qq_three_level_receipt(self):
        """防脑回三级回执：200+retcode==0+message_id 才算真发。
        2026-11-04：显式声明 TEST_MODE=0 + ALLOW_PROACTIVE=1——本锚测的是
        三级回执判定，不是灭绝令（.env.test 的 0 会物理拦截 send_qq，
        断言被环境短路；对齐 test_waker_extreme e2 先例）。
        requests.post 已 mock，无真发风险。"""
        import types
        def _resp(status, body):
            r = types.SimpleNamespace()
            r.status_code = status
            r.json = lambda: body
            r.headers = {"content-type": "application/json"}
            return r
        with patch.dict(os.environ, {"XIAOJU3_OWNER_QQ": "123",
                                     "ONEBOT_API_URL": "http://x",
                                     "ONEBOT_TOKEN": "",
                                     "XIAOJU3_TEST_MODE": "0",
                                     "XIAOJU3_ALLOW_PROACTIVE": "1"}),              patch("requests.post") as post:
            # 200 但 retcode!=0：假回执拒绝
            post.return_value = _resp(200, {"retcode": 1, "status": "failed"})
            self.assertFalse(waker.send_qq("hi"))
            # 200+retcode 0+message_id：真发
            post.return_value = _resp(200, {"retcode": 0,
                                            "data": {"message_id": 777}})
            # M2.11.11：失败后重试同文本=指纹 24h 去重语义不拦（指纹只在
            # 确认成功后落账——失败无痕，重试合法）
            self.assertTrue(waker.send_qq("hi"))
            # 重试恰好 1 次+token header 缺省（env token 空）
            self.assertEqual(post.call_count, 3)
            self.assertNotIn("Authorization", post.call_args[1]["headers"])


class HumanizedDelayAndEntityTests(unittest.TestCase):
    """拟人打字延迟 + 无实体设定约束（2026-10-27 队长验收补丁）。"""

    def test_typing_delay_in_range(self):
        """延迟按长度 1.5~4.5s（短回复≈2s 档，长回复≈4s 档）。"""
        captured = []
        with patch("time.sleep", side_effect=lambda s: captured.append(s)):
            main_mod._humanized_typing_delay("短")
            main_mod._humanized_typing_delay("长" * 200)
        self.assertEqual(len(captured), 2)
        for d in captured:
            self.assertGreaterEqual(d, 1.5)
            self.assertLessEqual(d, 4.5)
        self.assertLess(captured[0], captured[1])   # 长回复延迟更长

    def test_persona_play_reply_delayed(self):
        """人格问句回复带拟人延迟（秒回人机感修复）。"""
        captured = []
        with patch.object(main_mod, "_PERSONA_GRAMS_CACHE", set()),              patch.object(main_mod, "state_manager") as sm,              patch("time.sleep", side_effect=lambda s: captured.append(s)):
            sm.get_recent_memories = lambda limit=8: [("user", "主人最喜欢玩明日方舟")]
            main_mod._persona_play_reply("你最喜欢玩什么游戏")
        self.assertTrue(captured)
        self.assertGreaterEqual(captured[-1], 1.5)

    def test_system_prompt_has_entity_rule(self):
        """SYSTEM_PROMPT 含无实体设定（软化版：住在电脑里的 AI 狐狸）。"""
        content = prompts_mod.SYSTEM_PROMPT["content"]
        self.assertIn("住在主人的电脑里", content)
        self.assertIn("电子狐狸伴侣", content)

    def test_qq_persona_has_entity_rule(self):
        """生命体 PERSONA 含无实体句（软化版：住在电脑里+没有实体）。"""
        self.assertIn("住在主人的电脑里", waker.QQ_PERSONA)
        self.assertIn("没有实体", waker.QQ_PERSONA)
        self.assertIn("傲娇", waker.QQ_PERSONA)


class PersonaLeakGuardTests(unittest.TestCase):
    """人称泄露质检门（持久战第四保险）：回复含"我"+记忆 4-gram→纠正。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lm_leak_")
        waker.set_data_dir(self.tmp)

    def tearDown(self):
        waker.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_leak_converted(self):
        """回复"我最喜欢玩明日方舟"+记忆含该 4-gram→纠正为主人。"""
        db = waker._db()
        db.execute("INSERT INTO facts(key, value, ts) VALUES(?,?,?)",
                   ("喜欢的游戏", "主人最喜欢玩明日方舟", "2026-10-27"))
        db.commit()
        db.close()
        import main as main_mod
        with patch.object(main_mod.state_manager, "get_recent_memories",
                          return_value=[("user", "主人最喜欢玩明日方舟")]):
            out = main_mod._persona_leak_guard("我最喜欢玩明日方舟好玩！")
        self.assertEqual(out, "主人最喜欢玩明日方舟好玩！")

    def test_no_leak_untouched(self):
        """无记忆命中（"我最喜欢蓝色"vs 记忆"主人喜欢猫"）：零误伤。"""
        import main as main_mod
        with patch.object(main_mod.state_manager, "get_recent_memories",
                          return_value=[("user", "主人喜欢猫")]):
            out = main_mod._persona_leak_guard("我最喜欢蓝色")
        self.assertEqual(out, "我最喜欢蓝色")

    def test_no_wo_untouched(self):
        """回复不含"我"：直接放行。"""
        import main as main_mod
        with patch.object(main_mod.state_manager, "get_recent_memories",
                          return_value=[("user", "主人喜欢猫")]):
            out = main_mod._persona_leak_guard("主人喜欢猫呢")
        self.assertEqual(out, "主人喜欢猫呢")


class PluginLoadContractTests(unittest.TestCase):
    """目录包装载契约（plugin_loader 六步生命周期）。"""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="xj3_lifemate_")
        self._enter = patch.object(plugin_loader, "external_dir",
                                   lambda: self._tmp)
        self._enter.start()
        plugin_loader._loaded.clear()
        plugin_loader._rejected.clear()
        shutil.copytree(PLUGIN_SRC, os.path.join(self._tmp, "qq_lifemate"))
        plugin_loader.load_all()
        self.plugin = plugin_loader.loaded_plugins().get("qq_lifemate")
        self.mod = self.plugin["module"] if self.plugin else None

    def tearDown(self):
        plugin_loader.unload_all()
        plugin_loader._loaded.clear()
        plugin_loader._rejected.clear()
        self._enter.stop()
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_loaded_not_rejected(self):
        """目录包装载成功（rejected=0）——契约 v1.1 兼容目录包首例。"""
        self.assertIsNotNone(self.plugin, "qq_lifemate 应装载成功")
        self.assertEqual(plugin_loader.rejected_plugins(), [])

    def test_tools_three_with_ext_prefix(self):
        names = [t["name"] for t in self.plugin["plugin"]["tools"]]
        self.assertEqual(sorted(names),
                         ["ext_recall_fact", "ext_record_fact",
                          "ext_scene_report"])

    def test_setup_creates_four_tables(self):
        import sqlite3
        dbp = os.path.join(self.plugin["module"].waker.data_dir(),
                           "memory.db")
        self.assertTrue(os.path.isfile(dbp))
        db = sqlite3.connect(dbp)
        tabs = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        db.close()
        self.assertTrue({"chat_log", "facts", "scene", "rel", "meta"
                         } <= tabs)


class ToolBehaviorTests(unittest.TestCase):
    """record_fact / scene_report / recall_fact 真库行为。"""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="xj3_lifemate_tool_")
        waker.set_data_dir(self._tmp)
        self.spec = importlib.util.spec_from_file_location(
            "agent_state_plugins_qq_lifemate",
            os.path.join(PLUGIN_SRC, "__init__.py"),
            submodule_search_locations=[PLUGIN_SRC])
        self.mod = importlib.util.module_from_spec(self.spec)
        sys.modules[self.spec.name] = self.mod
        self.spec.loader.exec_module(self.mod)

    def tearDown(self):
        waker.stop()
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_record_fact_and_recall(self):
        out = self.mod.record_fact(key="喜欢的饮料", value="冰可乐")
        self.assertIn("记住啦", out)
        back = self.mod.record_fact(key="喜欢的饮料", value="热可可")
        self.assertIn("热可可", back)   # UNIQUE(key) 更新语义
        got = self.mod.recall_fact(key="喜欢的饮料")
        self.assertIn("热可可", got)
        self.assertIn("还没记过", self.mod.recall_fact(key="没记过的"))

    def test_record_fact_requires_both(self):
        out = self.mod.record_fact(key="只有key")
        self.assertIn("❌", out)

    def test_scene_report_appends_and_counts(self):
        self.mod.scene_report(action="在整理待办")
        self.mod.scene_report(action="在陪主人聊天")
        db = waker._db()
        try:
            top = db.execute("SELECT action FROM scene ORDER BY id DESC "
                             "LIMIT 1").fetchone()[0]
            n = db.execute("SELECT COUNT(*) FROM scene").fetchone()[0]
            rel = db.execute("SELECT interactions FROM rel").fetchone()[0]
        finally:
            db.close()
        self.assertEqual(top, "在陪主人聊天")   # 最新在前
        self.assertEqual(n, 2)
        self.assertEqual(rel, 2)
        self.assertIn("状态已记录", self.mod.scene_report(action="x"))

    def test_scene_report_requires_action(self):
        self.assertIn("❌", self.mod.scene_report())


class WakeOnceAccountingTests(unittest.TestCase):
    def setUp(self):
        """测真实发送路径：临时关 TEST_MODE 哨兵（P0 事故锁）。"""
        # 直接赋值（不用 patch.dict——conftest autouse fixture 恢复顺序会
        # 把 TEST_MODE 弹回 '1' 导致物理断发拦住测试，实测实锤）
        os.environ["XIAOJU3_TEST_MODE"] = "0"
        self.addCleanup(os.environ.__setitem__, "XIAOJU3_TEST_MODE", "1")
        waker._TEXT_FINGERPRINTS.clear()
    """wake_once 落账：chat_log+meta 计数+跨日重置。"""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="xj3_lifemate_wake_")
        waker.set_data_dir(self._tmp)

    def tearDown(self):
        waker.stop()
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_wake_once_writes_log_and_counts(self):
        with patch.object(waker, "generate_wake_text",
                          return_value=("主人~想你了 (´･ω･`)", "害羞")), \
             patch.object(waker, "send_qq", return_value=True):
            now = datetime(2026, 10, 27, 14, 0, 0)
            self.assertTrue(waker.wake_once(now))
            self.assertTrue(waker.wake_once(now))
        db = waker._db()
        try:
            n = db.execute("SELECT COUNT(*) FROM chat_log WHERE "
                           "kind='proactive_wake'").fetchone()[0]
            cnt = waker.daily_count(db, now)
            ts = waker.last_speak_ts(db)
        finally:
            db.close()
        self.assertEqual(n, 2)
        self.assertEqual(cnt, 2)
        self.assertIsNotNone(ts)

    def test_daily_count_resets_next_day(self):
        with patch.object(waker, "generate_wake_text",
                          return_value=("嗨", None)), \
             patch.object(waker, "send_qq", return_value=True):
            waker.wake_once(datetime(2026, 10, 27, 14, 0, 0))
        db = waker._db()
        try:
            self.assertEqual(waker.daily_count(
                db, datetime(2026, 10, 28, 9, 0, 0)), 0)   # 次日重置
        finally:
            db.close()

    def test_wake_once_send_fail_no_count(self):
        """发送失败不计次不写账（下轮重试）。"""
        with patch.object(waker, "generate_wake_text",
                          return_value=("主人好呀今天天气不错呢", None)), \
             patch.object(waker, "send_qq", return_value=False):
            self.assertFalse(waker.wake_once(datetime(2026, 10, 27, 14, 0, 0)))
        db = waker._db()
        try:
            n = db.execute("SELECT COUNT(*) FROM chat_log").fetchone()[0]
            cnt = waker.daily_count(db, datetime(2026, 10, 27, 14, 0, 0))
        finally:
            db.close()
        self.assertEqual(n, 0)
        self.assertEqual(cnt, 0)

    def test_generate_wake_text_strips_think_and_quotes(self):
        """生成清洗：剥 <think>+剥引号包裹；返回 (话, 表情关键词|None)。"""
        with patch("brain.ask_local", return_value="<think>思考</think>“想你了”"):
            self.assertEqual(waker.generate_wake_text("在待命", self._now()),
                             ("想你了", None))

    @staticmethod
    def _now():
        return datetime(2026, 10, 27, 14, 0, 0)


if __name__ == "__main__":
    unittest.main()


class LeakAndPersonaTests(unittest.TestCase):
    """2026-10-28 三堵+人称强制：裸 [表情] 纯文本泄漏真机实锤的回归网。"""

    def test_bare_sticker_extracted_clean(self):
        text, kw = waker.extract_sticker_keyword("主人~小橘想你了[表情]")
        self.assertNotIn("[表情]", text)
        self.assertIn("小橘想你了", text)
        self.assertIsNone(kw)   # 无关键词→交 maybe_express 概率路径

    def test_bare_sticker_midtext_stripped(self):
        out = waker.strip_prefix_noise("小橘想主人了[表情]喵～")
        self.assertNotIn("[表情]", out)
        self.assertIn("喵", out)

    def test_sticker_with_keyword_still_works(self):
        text, kw = waker.extract_sticker_keyword("在呢[表情:害羞]")
        self.assertEqual(text, "在呢")
        self.assertEqual(kw, "害羞")

    def test_strip_sticker_with_keyword_anywhere(self):
        out = waker.strip_prefix_noise("想你了[表情:猫猫]今天")
        self.assertNotIn("表情", out)
        self.assertIn("今天", out)

    def test_enforce_persona_wode_to_xiaoju(self):
        self.assertEqual(waker.enforce_persona("我想你了主人"),
                         "小橘想你了主人")

    def test_enforce_persona_prefix_missing_subject(self):
        self.assertEqual(waker.enforce_persona("主人~想你啦"),
                         "主人~小橘想你啦")

    def test_enforce_persona_keeps_existing_xiaoju(self):
        self.assertEqual(waker.enforce_persona("小橘想主人了"),
                         "小橘想主人了")

    def test_enforce_persona_no_forced_insert(self):
        # 无想念语义时不强插自称（口吻交给 prompt+仲裁脑）
        self.assertEqual(waker.enforce_persona("主人最近好吗"), "主人最近好吗")

    def test_ghost_followup_intercepted_to_neutral_greeting(self):
        """幽灵追问拦截：指代不存在上文的唤醒话（真机实锤"那句话呢？"）
        → 整条替换为中性寒暄（2026-10-30 队长拍板改版：主动推送里说
        "走神"=时空错乱，用户根本没在对话；旧走神话术退役；2026-10-31
        情绪对齐：替换件标注从[表情:疑问]改温情类——想念/寒暄语义文字
        配问号脸的图文对撞不许再焊进代码）。"""
        out, kw = waker.enforce_context_independence("那句话呢？")
        self.assertNotIn("那句话", out)
        self.assertNotIn("走神", out)                   # 主动推送禁走神表述
        import express
        self.assertIsNotNone(kw)                        # 替换件自带表情标注
        self.assertEqual(express.sticker_mood(kw), "miss")   # 且为温情类极性

    def test_ghost_blacklist_variants_intercepted(self):
        for ghost in ("刚才那个好好玩", "上次说的东西你还记得吗",
                      "你刚说想给我看什么呢", "上面说的算数吗"):
            out, _ = waker.enforce_context_independence(ghost)
            self.assertNotEqual(out, ghost)

    def test_clean_wake_passes_through_untouched(self):
        clean = "主人在干嘛呀，小橘想你了"
        out, kw = waker.enforce_context_independence(clean, "猫猫")
        self.assertEqual(out, clean)                    # 干净原文逐字不变
        self.assertEqual(kw, "猫猫")                    # 既有标注不丢

    def test_enforce_persona_empty(self):
        self.assertEqual(waker.enforce_persona(""), "")
        self.assertIsNone(waker.enforce_persona(None))


class WakeNaturalToneTests(unittest.TestCase):
    """唤醒语感自然化（2026-10-28 夜："小橘想主人了"+"在干嘛"表情割裂实锤）：
    死命令废除，prompt 改自然日常问候+文字与表情内容连贯。"""

    def _read_waker(self):
        with open(os.path.join(PLUGIN_SRC, "waker.py"), encoding="utf-8") as f:
            return f.read()

    def test_natural_greeting_prompt(self):
        src = self._read_waker()
        self.assertIn("像真人发消息", src)
        self.assertIn("主人在干嘛呀，小橘想你了", src)   # 自然例句
        self.assertIn("文字要和表情包内容连贯", src)     # 连贯性死命令

    def test_forced_missing_sentence_banned(self):
        src = self._read_waker()
        self.assertNotIn("人称铁律", src)  # 旧死命令段已废
        self.assertNotIn("人称铁律", src)


class StickerVariantAndTtsCleanTests(unittest.TestCase):
    """表情占位符全角变体+TTS 清洗（2026-10-30 实锤"（表情:玩玩）"
    直发 QQ 且 TTS 念出"表情玩玩"——双断点根治回归）。"""

    def test_extract_fullwidth_paren_variant(self):
        text, kw = waker.extract_sticker_keyword("主人在忙吗？（表情:玩玩）")
        self.assertEqual(kw, "玩玩")
        self.assertNotIn("表情", text)
        self.assertNotIn("（", text)
        self.assertEqual(text, "主人在忙吗？")

    def test_extract_halfwidth_round_variants(self):
        for mark in ("[表情:开心]", "（表情:开心）", "(表情:开心)",
                     "［表情：开心］"):
            text, kw = waker.extract_sticker_keyword("主人好吗" + mark)
            self.assertEqual(kw, "开心", mark)
            self.assertEqual(text, "主人好吗", mark)

    def test_strip_prefix_noise_fullwidth_sticker(self):
        out = waker.strip_prefix_noise("在忙吗（表情:玩玩）")
        self.assertNotIn("表情", out)
        self.assertNotIn("（", out)

    def test_clean_for_tts_strips_all_marks(self):
        import express
        out = express.clean_for_tts("主人在忙吗？（表情:玩玩）")
        self.assertEqual(out, "主人在忙吗？")
        out2 = express.clean_for_tts("想你了[表情:猫猫]（开心）[CQ:image,file=x]")
        self.assertEqual(out2, "想你了")

    def test_clean_for_tts_keeps_normal_parenthesis(self):
        import express
        out = express.clean_for_tts("主人明天下午3点（记得带伞）要出门")
        self.assertIn("记得带伞", out)   # 非表情/非情绪词括号不误伤


class SocialOwnerNotConfiguredTests(unittest.TestCase):
    """P2 锚（秘书回执）：Owner 未配置分支——send_qq 必须显式跳过不假发。"""

    def test_send_qq_without_owner_skips(self):
        with patch.dict(os.environ, {"XIAOJU3_OWNER_QQ": ""}):
            self.assertFalse(waker.send_qq("测试"))   # 未配置=跳过不发送


class BareTagLeakFixTests(unittest.TestCase):
    def setUp(self):
        """测真实发送路径：临时关 TEST_MODE 哨兵（P0 事故锁）。"""
        # 直接赋值（不用 patch.dict——conftest autouse fixture 恢复顺序会
        # 把 TEST_MODE 弹回 '1' 导致物理断发拦住测试，实测实锤）
        os.environ["XIAOJU3_TEST_MODE"] = "0"
        self.addCleanup(os.environ.__setitem__, "XIAOJU3_TEST_MODE", "1")
        waker._TEXT_FINGERPRINTS.clear()
    """2026-10-31 P0 泄漏根治（20:17 裸『表情:忙』直发主人实锤）回归网：
    无括号裸形态『表情:X/表情：X』提取/剥除/QQ 出口三门全锚 + 全角方括号
    ［表情:X］补锚。根因：全链防御正则历史全部成对括号锚定——裸形态在
    每道门都不可见，send_qq 出口零消毒即原文直发。"""

    def test_bare_halfwidth_colon_extracted(self):
        """裸『表情:忙』（半角冒号，20:17 事故形态）：提取 kw+剥除。"""
        c, kw = waker.extract_sticker_keyword("小橘想你呀表情:忙")
        self.assertEqual(kw, "忙")
        self.assertEqual(c, "小橘想你呀")
        c2, kw2 = waker.extract_sticker_keyword("表情:忙")
        self.assertEqual(kw2, "忙")
        self.assertEqual(c2, "")

    def test_bare_fullwidth_colon_extracted(self):
        """裸『表情：开心』（全角冒号）：同口径提取+剥除。"""
        c, kw = waker.extract_sticker_keyword("主人好吗表情：开心")
        self.assertEqual(kw, "开心")
        self.assertEqual(c, "主人好吗")

    def test_bracket_forms_still_extract_matrix(self):
        """括号形态矩阵不回退：半角[]/全角圆（）/圆()/全角方［］×冒号全半角。"""
        for mark in ("[表情:忙]", "（表情:忙）", "(表情：忙)", "［表情：忙］"):
            c, kw = waker.extract_sticker_keyword("主人吃饭了吗" + mark)
            self.assertEqual(kw, "忙", mark)
            self.assertNotIn("表情", c, mark)

    def test_strip_fullwidth_square_bracket(self):
        """全角方括号［表情：忙］：strip_prefix_noise 剥除（审查实测旧字符
        类不含 ＝ miss 形态）。"""
        out = waker.strip_prefix_noise("在忙吗［表情：忙］")
        self.assertNotIn("表情", out)
        self.assertNotIn("［", out)

    def test_strip_bare_anywhere(self):
        """裸形态中段/末段均剥（B 场景『…小橘想你呀表情:忙』带出实测）。"""
        self.assertEqual(waker.strip_prefix_noise("小橘想你呀表情:忙"),
                         "小橘想你呀")

    def test_clean_for_qq_text_single_gate_matrix(self):
        """QQ 出口单一消毒门：括号四形态+裸形态全剥；干净文本逐字不变。"""
        for dirty in ("[表情:忙]", "（表情：忙）", "表情:忙", "［表情：忙］"):
            out = waker.clean_for_qq_text("主人吃饭了吗" + dirty)
            self.assertNotIn("表情", out, dirty)
            self.assertNotIn("［", out, dirty)
            self.assertIn("主人吃饭了吗", out, dirty)
        self.assertEqual(waker.clean_for_qq_text("干净的话"), "干净的话")

    def test_clean_for_qq_text_bare_midtext(self):
        out = waker.clean_for_qq_text("小橘想你呀表情:忙，主人在忙吗")
        self.assertNotIn("表情", out)
        self.assertIn("小橘想你呀", out)

    def test_send_qq_sanitizes_at_exit(self):
        """send_qq 出口门实锚：裸标注绝不出网（POST payload 无『表情』）。
        2026-11-04：显式声明 TEST_MODE=0 + ALLOW_PROACTIVE=1——本锚测的是
        出口消毒，不是灭绝令（.env.test 的 0 会物理拦截 send_qq；
        对齐 test_waker_extreme e2 先例）。requests.post 已 mock，无真发风险。"""
        import types

        def _resp():
            r = types.SimpleNamespace()
            r.status_code = 200
            r.json = lambda: {"retcode": 0, "data": {"message_id": 1}}
            return r

        with patch.dict(os.environ, {"XIAOJU3_OWNER_QQ": "123",
                                     "ONEBOT_API_URL": "http://x",
                                     "ONEBOT_TOKEN": "",
                                     "XIAOJU3_TEST_MODE": "0",
                                     "XIAOJU3_ALLOW_PROACTIVE": "1"}), \
             patch("requests.post", return_value=_resp()) as post:
            self.assertTrue(waker.send_qq("小橘想你呀表情:忙"))
        self.assertNotIn("表情", post.call_args[1]["json"]["message"])

    def test_social_send_sanitizes_at_exit(self):
        """社交线出口同门：问候原文曾零格式门直发（审查实锤）补上。"""
        import types
        r = types.SimpleNamespace()
        r.status_code = 200
        r.json = lambda: {"retcode": 0, "data": {"message_id": 9}}
        with patch("requests.post", return_value=r) as post:
            self.assertTrue(waker._social_send("group", "1", "在吗表情：开心"))
        self.assertNotIn("表情", post.call_args[1]["json"]["message"])

    def test_wake_prompt_sticker_semantics_dead_order(self):
        """修④锚：_WAKE_PROMPT 表情语义死命令原文（严格一致+不确定不带+
        严禁裸形态）。"""
        p = waker._WAKE_PROMPT
        self.assertIn("表情情绪必须与", p)
        self.assertIn("文字语义严格一致", p)
        self.assertIn("不确定就不带表情", p)
        self.assertIn("严禁不带括号", p)


class NoReplyBackoffTests(unittest.TestCase):
    """2026-10-31 P1 频率冷却：无回复指数退避（1d→2d→4d 封顶）+回信复位。
    根因：静默钟只测小橘自己上次发声（proactive_wake 落账即重置）——主人
    零回复与秒回待遇相同，4h+quiet 在零回复日精确产出 8/12/16/20 四连
    （审查仿真复现），DAILY_CAP=5 永远打不满。"""

    def setUp(self):
        self.now = datetime(2026, 10, 27, 14, 0, 0)   # 14:00 非 quiet

    def test_backoff_hours_ladder(self):
        """退避阶梯：0→0h，1→24h，2→48h，3→96h，再大封顶 96h。"""
        self.assertEqual(waker.backoff_hours(0), 0.0)
        self.assertEqual(waker.backoff_hours(1), 24.0)
        self.assertEqual(waker.backoff_hours(2), 48.0)
        self.assertEqual(waker.backoff_hours(3), 96.0)
        self.assertEqual(waker.backoff_hours(9), 96.0)   # 封顶=自动闭嘴

    def test_unanswered_doubles_interval_timeline(self):
        """退避时间线主锚：静默 5h（>4h 基线）但 unanswered=1 → 拒（需
        24h）；25h → 放行；unanswered=2 需 48h；unanswered=3/4 同 96h 封顶。"""
        wake, reason = waker.should_wake("2026-10-27 09:00:00",  # 5h 前>4h 基线
                                         self.now, 0, unanswered=1)
        self.assertFalse(wake)
        self.assertEqual(reason, "no_reply_backoff")
        self.assertTrue(waker.should_wake("2026-10-26 13:00:00",  # 25h≥24h
                                          self.now, 0, unanswered=1)[0])
        self.assertFalse(waker.should_wake("2026-10-26 09:00:00",  # 29h<48h
                                           self.now, 0, unanswered=2)[0])
        self.assertTrue(waker.should_wake("2026-10-23 09:00:00",  # 101h≥96h
                                          self.now, 0, unanswered=3)[0])
        self.assertFalse(waker.should_wake("2026-10-26 09:00:00",  # 29h<96h
                                           self.now, 0, unanswered=4)[0])
        self.assertTrue(waker.should_wake("2026-10-23 09:00:00",  # 101h≥96h 封顶同放
                                          self.now, 0, unanswered=4)[0])

    def test_zero_unanswered_keeps_legacy_gate(self):
        """unanswered 缺省 0：4h 基线原样（既有张力双轨锚不回退）。"""
        self.assertFalse(waker.should_wake("2026-10-27 12:00:00",
                                           self.now, 0)[0])   # 2h<4h
        self.assertTrue(waker.should_wake("2026-10-27 09:00:00",
                                          self.now, 0)[0])    # 5h≥4h
        # 张力快轨仍生效（退避=0 不压张力）
        self.assertTrue(waker.should_wake("2026-10-27 11:30:00",
                                          self.now, 0, tension=0.7)[0])

    def test_backoff_overrides_tension_fast_track(self):
        """主人不理时正事轨也不加速轰炸：静默 5h（张力轨 2h 早已够）+
        unanswered=1 → 仍被退避压住拒发。"""
        self.assertFalse(waker.should_wake("2026-10-27 09:00:00",
                                           self.now, 0, tension=0.9,
                                           unanswered=1)[0])

    def test_owner_reply_detection_via_history_mtime(self):
        """回信判据（审查员指认变量）：history_qq.json mtime 晚于上次唤醒
        落账=回过信→可复位；早于/文件缺失=未回信（保守不复位）。"""
        import time as _t
        tmp = tempfile.mkdtemp(prefix="lm_bo_")
        waker.set_data_dir(tmp)
        try:
            db = waker._db()
            hist = os.path.join(tmp, "history_qq.json")
            with open(hist, "w", encoding="utf-8") as f:
                f.write("[]")
            old = _t.time() - 7200   # 2h 前唤醒；history mtime=刚刚 → 回过信
            waker.meta_set(db, "wake_last_ts", datetime.fromtimestamp(
                old).strftime("%Y-%m-%d %H:%M:%S"))
            self.assertTrue(waker._owner_replied_since_last_wake(
                db, history_path=hist))
            future = _t.time() + 7200   # 唤醒时刻在未来 → mtime 必然早于它
            waker.meta_set(db, "wake_last_ts", datetime.fromtimestamp(
                future).strftime("%Y-%m-%d %H:%M:%S"))
            self.assertFalse(waker._owner_replied_since_last_wake(
                db, history_path=hist))
            self.assertFalse(waker._owner_replied_since_last_wake(
                db, history_path=os.path.join(tmp, "nope.json")))
            db.close()
        finally:
            waker.stop()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_wake_once_counts_unanswered(self):
        """落账：每次唤醒 unanswered+1+记 wake_last_ts（回信复位的对照锚）。"""
        tmp = tempfile.mkdtemp(prefix="lm_bo2_")
        waker.set_data_dir(tmp)
        try:
            with patch.object(waker, "generate_wake_text",
                              return_value=("嗨", None)), \
                 patch.object(waker, "send_qq", return_value=True):
                waker.wake_once(datetime(2026, 10, 27, 14, 0, 0))
                waker.wake_once(datetime(2026, 10, 27, 18, 0, 0))
            db = waker._db()
            try:
                self.assertEqual(waker.meta_get(db, "wake_unanswered"), "2")
                self.assertEqual(waker.meta_get(db, "wake_last_ts"),
                                 "2026-10-27 18:00:00")
            finally:
                db.close()
        finally:
            waker.stop()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_wake_loop_wires_backoff(self):
        """接线锚（语句形态，防 docstring 误触）：_wake_loop 消费
        wake_unanswered+调用回信复位。"""
        import inspect
        src = inspect.getsource(waker._wake_loop)
        self.assertIn("_owner_replied_since_last_wake", src)
        self.assertIn("wake_unanswered", src)


class TimeSegmentSanityTests(unittest.TestCase):
    """时间错乱根治锚（2026-10-31 真机实锤：20:37 社交串门发"大家早上好呀"）。

    根因：_SOCIAL_MODE_PROMPT 硬编码早上示例+ _social_greeting 零时间注入
    （主人线 L97 一直有 now= 传参）。修：时段纯函数+示例动态化+双线
    时段铁律死命令。晚上只会引导说晚上好。
    """

    def test_time_segment_mapping_boundaries(self):
        """时段映射与边界：20:37=晚上（事发时刻回归位）。"""
        seg = lambda h, m=0: waker._time_segment(datetime(2026, 10, 31, h, m))
        self.assertEqual(seg(20, 37)[0], "晚上")   # 事发实锤时刻
        self.assertEqual(seg(8)[0], "早上")
        self.assertEqual(seg(5)[0], "早上")         # 下边界含 5 点
        self.assertEqual(seg(4, 59)[0], "深夜")     # 上边界不含
        self.assertEqual(seg(12)[0], "中午")
        self.assertEqual(seg(15)[0], "下午")
        self.assertEqual(seg(22, 59)[0], "晚上")
        self.assertEqual(seg(23)[0], "深夜")        # 下边界不含
        self.assertIn("晚上好", seg(20, 37)[1])     # 晚上示例不带"早上"

    def test_social_mode_prompt_no_hardcoded_morning(self):
        """社交 prompt 不再硬编码早上示例（示例只在 _time_segment 动态产出）。"""
        self.assertNotIn("大家早上好", waker._SOCIAL_MODE_PROMPT)

    def test_social_mode_prompt_segment_iron_rule(self):
        """社交 prompt 含时段铁律死命令（语句形态锚）。"""
        self.assertIn("时段铁律", waker._SOCIAL_MODE_PROMPT)
        self.assertIn("宁可沉默", waker._SOCIAL_MODE_PROMPT)

    def test_social_greeting_injects_time_and_segment_evening(self):
        """晚上 20:37 生成的 prompt：含时间+晚上时段+晚上示例，零早上字样。"""
        captured = []

        def fake_chat(prompt):
            captured.append(prompt)
            return "大家晚上好呀"

        out = waker._social_greeting("测试群", chat_fn=fake_chat,
                                     now=datetime(2026, 10, 31, 20, 37))
        user_msg = captured[0][1]["content"]
        self.assertIn("20:37", user_msg)
        self.assertIn("晚上", user_msg)
        self.assertIn("大家晚上好呀", user_msg)
        self.assertNotIn("早上好", user_msg)
        self.assertEqual(out, "大家晚上好呀")

    def test_social_greeting_morning_dynamic_example(self):
        """早上 8:00：动态示例正确给早上（白天黑夜不再搞反）。"""
        captured = []

        def fake_chat(prompt):
            captured.append(prompt)
            return "大家早上好呀"

        waker._social_greeting("测试群", chat_fn=fake_chat,
                               now=datetime(2026, 10, 31, 8, 0))
        self.assertIn("大家早上好呀", captured[0][1]["content"])
        self.assertNotIn("晚上好", captured[0][1]["content"])

    def test_wake_prompt_segment_iron_order(self):
        """主人线 _WAKE_PROMPT 补时段铁律死命令+{now} 占位符完好。"""
        self.assertIn("时段铁律", waker._WAKE_PROMPT)
        self.assertIn("宁可沉默不发", waker._WAKE_PROMPT)
        self.assertIn("{now}", waker._WAKE_PROMPT)

    def test_social_greeting_default_now_compat(self):
        """向后兼容：不传 now 照常工作（用真实当前时间）。"""
        captured = []

        def fake_chat(prompt):
            captured.append(prompt)
            return "在忙吗"

        out = waker._social_greeting("测试群", chat_fn=fake_chat)
        self.assertEqual(out, "在忙吗")
        self.assertTrue(captured, "prompt 应已构建")


class AnchorBriefTests(unittest.TestCase):
    """#364 节奏锚点（批91）：晨间/晚间窗+meta 闸+异常回落。"""

    def _waker(self):
        path = os.path.join(PLUGIN_SRC, "waker.py")
        spec = importlib.util.spec_from_file_location("waker_test_anchor",
                                                      path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_morning_and_evening_windows(self):
        """7-10=晨间简报 / 20-23=晚间收尾 / 其余 None。"""
        import datetime
        w = self._waker()
        cases = {
            datetime.datetime(2026, 11, 11, 7, 30): "morning",
            datetime.datetime(2026, 11, 11, 9, 59): "morning",
            datetime.datetime(2026, 11, 11, 20, 0): "evening",
            datetime.datetime(2026, 11, 11, 22, 59): "evening",
            datetime.datetime(2026, 11, 11, 12, 0): None,
            datetime.datetime(2026, 11, 11, 23, 30): None,
            datetime.datetime(2026, 11, 11, 5, 0): None,
        }
        for dt, want in cases.items():
            window, hint = w.anchor_brief(dt)
            self.assertEqual(window, want, msg=str(dt))
            if want:
                self.assertTrue(hint)

    def test_anchor_gate_once_per_window_per_day(self):
        """meta 闸：本窗本日首次放行，之后零放行（每天每窗一次）。"""
        import datetime
        import sqlite3
        w = self._waker()
        db = sqlite3.connect(":memory:")
        w._init_db(db) if hasattr(w, "_init_db") else None
        # meta 表兜底（waker._db 建表形态）
        db.execute("CREATE TABLE IF NOT EXISTS meta ("
                   "k TEXT PRIMARY KEY, v TEXT)")
        dt = datetime.datetime(2026, 11, 11, 8, 0)
        w1, h1 = w.anchor_gate(db, dt)
        w2, _h2 = w.anchor_gate(db, dt)
        w3, _h3 = w.anchor_gate(db, dt)
        self.assertEqual(w1, "morning")
        self.assertIsNone(w2)
        self.assertIsNone(w3)
        # 窗切换（晚间）独立计
        dt_eve = datetime.datetime(2026, 11, 11, 21, 0)
        w4, _ = w.anchor_gate(db, dt_eve)
        self.assertEqual(w4, "evening")

    def test_anchor_exception_falls_back(self):
        """meta 异常：回落 (None, None)，锚点绝不阻断唤醒链。"""
        import datetime
        w = self._waker()

        class Boom:
            def __getattr__(self, name):
                raise RuntimeError("boom")

        w1, h1 = w.anchor_gate(Boom(), datetime.datetime(2026, 11, 11, 8, 0))
        self.assertIsNone(w1)
        self.assertIsNone(h1)

    def test_generate_accepts_anchor_hint(self):
        """generate_wake_text 接 anchor_hint：mock ask_local 捕获 prompt。"""
        import datetime
        w = self._waker()
        captured = {}

        def fake_ask_local(messages, **kw):
            captured["prompt"] = messages[-1]["content"]
            return "普通句"

        import brain
        with mock.patch.object(brain, "ask_local",
                               side_effect=fake_ask_local):
            out, _kw = w.generate_wake_text(
                "（未知）", datetime.datetime(2026, 11, 11, 8, 0),
                anchor_hint="晨间简报场景测试")
        self.assertIn("【节奏锚点】晨间简报场景测试", captured["prompt"])
        self.assertEqual(out, "普通句")

    def test_generate_no_hint_zero_change(self):
        """anchor_hint=None：prompt 无锚点段（普通唤醒零变化）。"""
        import datetime
        w = self._waker()
        captured = {}

        def fake_ask_local(messages, **kw):
            captured["prompt"] = messages[-1]["content"]
            return "普通句"

        import brain
        with mock.patch.object(brain, "ask_local",
                               side_effect=fake_ask_local):
            w.generate_wake_text("（未知）",
                                 datetime.datetime(2026, 11, 11, 12, 0))
        self.assertNotIn("【节奏锚点】", captured["prompt"])
