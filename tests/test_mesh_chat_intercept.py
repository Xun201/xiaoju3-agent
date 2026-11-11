"""批60 聊天链·一句话派活前置拦截单测（2026-11-08 老板真机实锤修复）。

事故：手机聊天框「看下香橙派温度」落 LLM 工具链选了 HA（超时 10s 原始
报错直吐老板）。修法：聊天文本先过 mesh_intent 规则层，命中直达调度器。

验证口径（老板 P0-1/P0-2）：
1. 「看下香橙派温度」→ 真实 submit sensor.poll（source=chat_intercept）
   + done 结果拼人话（温度/负载/内存），绝不进 LLM/不碰 HA；
2. 未命中 → None 透传（绝不吞消息）；
3. 提醒族（timer.cron 到点才回报）→ 即时回执不等结果；
4. 设备死了/超时 → ⚠️ 人话（绝不吐原始报错串）。
"""
import sys
import os
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import xiaoju3_dashboard  # noqa: E402
from agent_state import mesh_scheduler  # noqa: E402


def _mk_task(cap, desc="查香橙派体温/负载/内存"):
    return {"task_id": "t-%s-x" % cap.replace(".", ""),
            "cap": cap, "meta": {"desc": desc}}


class MeshChatInterceptTests(unittest.TestCase):
    """聊天链派活拦截——指鹿为马根治 + 3 秒人话兜底。

    本类默认 LV4 creator 身份（门禁放行）；访客行为在 AuthTests 类单测。"""

    def setUp(self):
        import agent_state.identity_manager as idm
        p = mock.patch.object(idm, "is_creator", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def test_sensor_hit_submits_poll_and_returns_human_reply(self):
        """温度命中 → 真实 submit sensor.poll + done 结果拼人话。"""
        task = _mk_task("sensor.poll")
        result = {"temps_c": [46.2], "load1": 1.04,
                  "mem_total_mb": 8164, "mem_available_mb": 6027}
        with mock.patch.object(mesh_scheduler, "submit",
                               return_value=(True, task, True)) as ms, \
             mock.patch.object(mesh_scheduler, "load_tasks",
                               return_value={task["task_id"]: {
                                   "status": "done", "result": result}}):
            reply = xiaoju3_dashboard._mesh_intent_intercept("看下香橙派温度")
        self.assertIsNotNone(reply)
        # 真实派发了 sensor.poll
        self.assertEqual(ms.call_args.kwargs.get("cap"), "sensor.poll")
        self.assertEqual(ms.call_args.kwargs.get("meta", {}).get("source"),
                         "chat_intercept")
        # 人话含真实读数，绝不吐 HTTP 报错串
        self.assertIn("46.2", reply)
        self.assertIn("1.04", reply)
        self.assertIn("6027/8164", reply)
        self.assertNotIn("HTTPConnectionPool", reply)

    def test_miss_returns_none_never_swallows(self):
        """未命中规则 → None 透传 LLM 链（绝不吞消息）。"""
        with mock.patch.object(mesh_scheduler, "submit") as ms:
            reply = xiaoju3_dashboard._mesh_intent_intercept("给我讲个笑话")
        self.assertIsNone(reply)
        ms.assert_not_called()

    def test_reminder_returns_immediate_ack_no_waiting(self):
        """提醒族 timer.cron 到点才回报 → 即时回执（不轮询等结果）。"""
        task = _mk_task("timer.cron", "30 分钟 后提醒：喝水")
        with mock.patch.object(mesh_scheduler, "submit",
                               return_value=(True, task, True)), \
             mock.patch.object(mesh_scheduler, "load_tasks") as lt, \
             mock.patch("time.sleep") as sl:
            reply = xiaoju3_dashboard._mesh_intent_intercept(
                "30分钟后提醒我喝水", wait_secs=3.0)
        self.assertIsNotNone(reply)
        self.assertIn("提醒", reply)
        self.assertIn("喝水", reply)
        # 不等待：既不轮询也不 sleep
        lt.assert_not_called()
        sl.assert_not_called()

    def test_dead_task_returns_soft_human_reply(self):
        """任务死信（设备挂了）→ ⚠️ 人话，绝不吐报错串。"""
        task = _mk_task("sensor.poll")
        with mock.patch.object(mesh_scheduler, "submit",
                               return_value=(True, task, True)), \
             mock.patch.object(mesh_scheduler, "load_tasks",
                               return_value={task["task_id"]: {
                                   "status": "dead"}}):
            reply = xiaoju3_dashboard._mesh_intent_intercept("看下香橙派温度")
        self.assertIsNotNone(reply)
        self.assertIn("没干成", reply)
        self.assertNotIn("HTTPConnectionPool", reply)

    def test_timeout_returns_dispatched_ack(self):
        """3 秒没回报 → 「活已派给香橙派」人话（前端绝不卡死）。"""
        task = _mk_task("sensor.poll")
        with mock.patch.object(xiaoju3_dashboard,
                               "_mesh_recent_done_result",
                               return_value=None), \
             mock.patch.object(xiaoju3_dashboard, "_mesh_inflight_task",
                               return_value=None), \
             mock.patch.object(mesh_scheduler, "submit",
                               return_value=(True, task, True)), \
             mock.patch.object(mesh_scheduler, "load_tasks",
                               return_value={task["task_id"]: {
                                   "status": "dispatched"}}), \
             mock.patch("time.time",
                        side_effect=[0, 0, 10]):   # 立刻耗尽等待窗口
            reply = xiaoju3_dashboard._mesh_intent_intercept(
                "看下香橙派温度", wait_secs=3.0)
        self.assertIsNotNone(reply)
        self.assertIn("正在干", reply)

    def test_submit_all_fail_returns_none(self):
        """submit 全部失败（调度器异常态）→ None 透传，不拦。"""
        with mock.patch.object(mesh_scheduler, "submit",
                               return_value=(False, None, False)):
            reply = xiaoju3_dashboard._mesh_intent_intercept("看下香橙派温度")
        self.assertIsNone(reply)


if __name__ == "__main__":
    unittest.main()


class MeshChatInterceptAuthTests(unittest.TestCase):
    """批60 安全口径：派活=LV4 专属（与 auto_dispatch 端点同门禁）。"""

    def test_non_creator_hit_gets_polite_refusal_not_dispatch(self):
        """访客命中规则 → 人话拒绝，绝不真派发。"""
        import agent_state.identity_manager as idm
        task = _mk_task("sensor.poll")
        with mock.patch.object(idm, "is_creator", return_value=False), \
             mock.patch.object(mesh_scheduler, "submit") as ms:
            reply = xiaoju3_dashboard._mesh_intent_intercept("看下香橙派温度")
        self.assertIsNotNone(reply)
        self.assertIn("主人的专属权限", reply)
        ms.assert_not_called()

    def test_creator_dispatches_normally(self):
        """LV4 正常派发（门禁放行）。"""
        import agent_state.identity_manager as idm
        task = _mk_task("sensor.poll")
        result = {"temps_c": [45.0], "load1": 0.5,
                  "mem_total_mb": 8164, "mem_available_mb": 6000}
        with mock.patch.object(idm, "is_creator", return_value=True), \
             mock.patch.object(mesh_scheduler, "submit",
                               return_value=(True, task, True)), \
             mock.patch.object(mesh_scheduler, "load_tasks",
                               return_value={task["task_id"]: {
                                   "status": "done", "result": result}}):
            reply = xiaoju3_dashboard._mesh_intent_intercept("看下香橙派温度")
        self.assertIsNotNone(reply)
        self.assertIn("45.0", reply)

    def test_non_creator_miss_still_passthrough(self):
        """访客未命中 → 依然 None 透传（不影响正常聊天）。"""
        import agent_state.identity_manager as idm
        with mock.patch.object(idm, "is_creator", return_value=False):
            reply = xiaoju3_dashboard._mesh_intent_intercept("给我讲个笑话")
        self.assertIsNone(reply)


class MeshChatCacheTests(unittest.TestCase):
    """批60 60秒结果缓存：sensor.poll 链路超窗后二次问秒回真实读数。"""

    def setUp(self):
        import agent_state.identity_manager as idm
        p = mock.patch.object(idm, "is_creator", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def test_recent_done_result_served_without_redispatch(self):
        """60秒内有 done 结果 → 秒回缓存，不重复派发。"""
        with mock.patch.object(
                xiaoju3_dashboard, "_mesh_recent_done_result",
                return_value={"temps_c": [31.5], "load1": 0.8,
                              "mem_total_mb": 7689,
                              "mem_available_mb": 6000}) as cache, \
             mock.patch.object(mesh_scheduler, "submit") as ms:
            reply = xiaoju3_dashboard._mesh_intent_intercept("看下香橙派温度")
        self.assertIsNotNone(reply)
        self.assertIn("31.5", reply)
        self.assertIn("刚查过的实时读数", reply)
        cache.assert_called_once_with("sensor.poll")
        ms.assert_not_called()

    def test_no_cache_falls_through_to_dispatch(self):
        """无缓存 → 照常派发路径。"""
        with mock.patch.object(xiaoju3_dashboard,
                               "_mesh_recent_done_result",
                               return_value=None), \
             mock.patch.object(mesh_scheduler, "submit",
                               return_value=(False, None, False)):
            reply = xiaoju3_dashboard._mesh_intent_intercept("看下香橙派温度")
        self.assertIsNone(reply)   # submit 全败 → 透传


class MeshChatInflightTests(unittest.TestCase):
    """批60 在途去重：链路 5-9 秒常态下连问不重复派发。"""

    def setUp(self):
        import agent_state.identity_manager as idm
        p = mock.patch.object(idm, "is_creator", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def test_inflight_returns_expected_mgmt_no_redispatch(self):
        """有在途任务 → 预期管理人话，不重复派发。"""
        with mock.patch.object(xiaoju3_dashboard,
                               "_mesh_recent_done_result",
                               return_value=None), \
             mock.patch.object(xiaoju3_dashboard, "_mesh_inflight_task",
                               return_value={"task_id": "flying"}), \
             mock.patch.object(mesh_scheduler, "submit") as ms:
            reply = xiaoju3_dashboard._mesh_intent_intercept("看下香橙派温度")
        self.assertIsNotNone(reply)
        self.assertIn("正在查", reply)
        self.assertIn("再问一句", reply)
        ms.assert_not_called()


# ==================== 批61 P0-1：流式一次发问自动出结果 ====================

def _drain(gen):
    """消费帧生成器 → [(etype, data), ...]"""
    return list(gen)


class MeshStreamFramesTests(unittest.TestCase):
    """批61 P0-1（老板死命令「发一次过一会直接出结果」）：
    _mesh_stream_frames 流式挂起等真实回报，用户全程只发一次消息。"""

    def setUp(self):
        import agent_state.identity_manager as idm
        p = mock.patch.object(idm, "is_creator", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def test_miss_returns_none(self):
        """未命中 → None 透传 LLM 链。"""
        self.assertIsNone(
            xiaoju3_dashboard._mesh_stream_frames("给我讲个笑话"))

    def test_cache_hit_single_done_frame(self):
        """60 秒缓存命中 → 单帧 done 秒回真实读数（零派发零等待）。"""
        with mock.patch.object(xiaoju3_dashboard,
                               "_mesh_recent_done_result",
                               return_value={"temps_c": [31.5], "load1": 0.8,
                                             "mem_total_mb": 7689,
                                             "mem_available_mb": 6000}), \
             mock.patch.object(mesh_scheduler, "submit") as ms:
            frames = xiaoju3_dashboard._mesh_stream_frames("看下香橙派温度")
            fs = _drain(frames)   # 生成器惰性：必须在 with 内消费
        self.assertEqual([e for e, _ in fs], ["done"])
        self.assertIn("31.5", fs[0][1]["reply"])
        ms.assert_not_called()

    def test_inflight_adopt_wait_and_result(self):
        """在途任务收养 → answer 状态行 + 挂起等同一条任务落地 + done 读数。"""
        with mock.patch.object(xiaoju3_dashboard,
                               "_mesh_recent_done_result", return_value=None), \
             mock.patch.object(xiaoju3_dashboard, "_mesh_inflight_task",
                               return_value={"task_id": "flying",
                                             "cap": "sensor.poll",
                                             "meta": {"desc": "查体温"}}), \
             mock.patch.object(mesh_scheduler, "submit") as ms, \
             mock.patch.object(mesh_scheduler, "load_tasks",
                               return_value={"flying": {
                                   "status": "done",
                                   "result": {"temps_c": [45.6],
                                              "load1": 1.1,
                                              "mem_total_mb": 7689,
                                              "mem_available_mb": 5100}}}):
            frames = xiaoju3_dashboard._mesh_stream_frames("看下香橙派温度")
            fs = _drain(frames)   # 生成器惰性：必须在 with 内消费
        self.assertEqual([e for e, _ in fs], ["answer", "done"])
        self.assertIn("正在让香橙派", fs[0][1]["delta"])
        self.assertIn("45.6", fs[1][1]["reply"])
        ms.assert_not_called()   # 收养不重复派发

    def test_fresh_dispatch_waits_real_result(self):
        """新派发 → answer 状态行 + 等到 done → done 帧真实读数。"""
        task = _mk_task("sensor.poll")
        result = {"temps_c": [46.2], "load1": 1.04,
                  "mem_total_mb": 8164, "mem_available_mb": 6027}
        with mock.patch.object(xiaoju3_dashboard,
                               "_mesh_recent_done_result", return_value=None), \
             mock.patch.object(xiaoju3_dashboard, "_mesh_inflight_task",
                               return_value=None), \
             mock.patch.object(mesh_scheduler, "submit",
                               return_value=(True, task, True)) as ms, \
             mock.patch.object(mesh_scheduler, "load_tasks",
                               return_value={task["task_id"]: {
                                   "status": "done", "result": result}}):
            frames = xiaoju3_dashboard._mesh_stream_frames("看下香橙派温度")
            fs = _drain(frames)   # 生成器惰性：必须在 with 内消费
        self.assertEqual([e for e, _ in fs], ["answer", "done"])
        self.assertIn("正在让香橙派", fs[0][1]["delta"])
        self.assertIn("46.2", fs[1][1]["reply"])
        self.assertIn("刚出炉的实时读数", fs[1][1]["reply"])
        self.assertEqual(ms.call_args.kwargs.get("meta", {}).get("source"),
                         "chat_intercept")

    def test_timeout_done_frame_never_hangs(self):
        """20 秒超时仍没回报 → done 人话收口（前端绝不卡死）。"""
        task = _mk_task("sensor.poll")

        class _Clock:
            t = 0.0

        with mock.patch.object(xiaoju3_dashboard,
                               "_mesh_recent_done_result", return_value=None), \
             mock.patch.object(xiaoju3_dashboard, "_mesh_inflight_task",
                               return_value=None), \
             mock.patch.object(mesh_scheduler, "submit",
                               return_value=(True, task, True)), \
             mock.patch.object(mesh_scheduler, "load_tasks",
                               return_value={task["task_id"]: {
                                   "status": "dispatched"}}), \
             mock.patch("time.time", side_effect=lambda: _Clock.t), \
             mock.patch("time.sleep",
                        side_effect=lambda s: setattr(_Clock, "t",
                                                      _Clock.t + s)):
            frames = xiaoju3_dashboard._mesh_stream_frames(
                "看下香橙派温度", max_wait=2.0)
            fs = _drain(frames)   # 生成器惰性：必须在 with 内消费
        self.assertEqual([e for e, _ in fs], ["answer", "done"])
        self.assertIn("正在干", fs[1][1]["reply"])

    def test_timer_cron_instant_done_no_wait(self):
        """提醒族 → 单帧 done 即时回执（不等待不 sleep）。"""
        task = _mk_task("timer.cron", "30 分钟 后提醒：喝水")
        with mock.patch.object(mesh_scheduler, "submit",
                               return_value=(True, task, True)), \
             mock.patch.object(mesh_scheduler, "load_tasks") as lt, \
             mock.patch("time.sleep") as sl:
            frames = xiaoju3_dashboard._mesh_stream_frames("30分钟后提醒我喝水")
        fs = _drain(frames)
        self.assertEqual([e for e, _ in fs], ["done"])
        self.assertIn("提醒", fs[0][1]["reply"])
        lt.assert_not_called()
        sl.assert_not_called()

    def test_submit_all_fail_done_frame_not_llm(self):
        """submit 全败 → done ⚠️ 人话（绝不透传 LLM 再犯指鹿为马）。"""
        with mock.patch.object(xiaoju3_dashboard,
                               "_mesh_recent_done_result", return_value=None), \
             mock.patch.object(xiaoju3_dashboard, "_mesh_inflight_task",
                               return_value=None), \
             mock.patch.object(mesh_scheduler, "submit",
                               return_value=(False, None, False)):
            frames = xiaoju3_dashboard._mesh_stream_frames("看下香橙派温度")
            fs = _drain(frames)   # 生成器惰性：必须在 with 内消费
        self.assertEqual([e for e, _ in fs], ["done"])
        self.assertIn("联系不上", fs[0][1]["reply"])

    def test_non_creator_refusal_done_frame(self):
        """访客命中 → done 拒绝帧，绝不派发。"""
        import agent_state.identity_manager as idm
        with mock.patch.object(idm, "is_creator", return_value=False), \
             mock.patch.object(mesh_scheduler, "submit") as ms:
            frames = xiaoju3_dashboard._mesh_stream_frames("看下香橙派温度")
            fs = _drain(frames)   # 生成器惰性：必须在 with 内消费
        self.assertEqual([e for e, _ in fs], ["done"])
        self.assertIn("主人的专属权限", fs[0][1]["reply"])
        ms.assert_not_called()


class MeshStreamWiringTests(unittest.TestCase):
    """批61：流式端点接线——_mesh_stream_frames 在生成器内被消费。

    [批101 抗污染改造] 旧锚 inspect.getsource(api_chat_stream) 依赖
    linecache 与模块 code object 行号一致，全仓顺序污染会取到错位片段
    （82b5c41 全仓假红实锤：取到 _sse_frame 的 docstring）。改为：
    ①断言 dashboard.STREAM_WIRING 标记常量（接线在位的唯一事实源，
    函数改接/拆除必须同步改常量）；②用磁盘文件直读守恒校验——
    常量声明与实际接线点在磁盘源码中同在（磁盘读不受模块污染影响）。"""

    def test_stream_intercept_uses_new_generator(self):
        """接线标记常量在位 + 磁盘守恒：新接线在/旧拦截不在。"""
        wiring = xiaoju3_dashboard.STREAM_WIRING
        self.assertEqual(
            wiring["chat_stream_mesh_intercept"],
            "_mesh_stream_frames(user_msg)")
        # 磁盘守恒：磁盘源码（非 getsource，不受运行时模块污染影响）
        # 中标记值与实际接线语句同在
        disk = open(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "xiaoju3_dashboard.py"), encoding="utf-8").read()
        self.assertIn(wiring["chat_stream_mesh_intercept"], disk)
        # 旧同步拦截形态必须不在流式路径（防回退：常量声明禁用值+
        # 磁盘流式段不含旧调用——以接线点所在行为锚取上下文窗口）
        self.assertIn(wiring["chat_stream_legacy_intercept"], disk)   # 常量本身在
        lines = disk.splitlines()
        hits = [i for i, l in enumerate(lines)
                if wiring["chat_stream_mesh_intercept"] in l
                and not l.strip().startswith("#")
                and "STREAM_WIRING" not in l]
        self.assertTrue(hits, msg="磁盘上找不到活接线语句")
        window = "\n".join(lines[hits[0]-40:hits[0]+2])
        self.assertNotIn("_mesh_intent_intercept(user_msg)", window,
                         msg="流式路径回退到同步拦截")
