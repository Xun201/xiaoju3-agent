"""ntfy_push 测试锚（#370，ntfy_design_20261110.md §6）。

纪律：全 mock（绝不真发网络请求——requests.post 的 patch 用 addCleanup
持久保活到用例结束，防 worker 异步消费时 patch 已退出真发网络的竞态）；
开关缺省关=零影响生命线；边界/异常全覆盖——开关关零影响/白名单排除
bus_progress/队列满丢弃/网络失败静默/中文 JSON 不炸/topic 未配置不发。
"""
import json
import os
import queue
import tempfile
import threading
import time
import unittest
from unittest import mock

import ntfy_push
import ui_events

#: 原始 _ensure_worker（基座会把它 patch 成 no-op，隔离锚要拿真身造遗留 worker）
_REAL_ENSURE_WORKER = ntfy_push._ensure_worker


def _ntfy_env(**over):
    """启用态 env 三件套（topic=测试值；token 留空）。"""
    env = {
        "XIAOJU3_NTFY_ENABLED": "1",
        "XIAOJU3_NTFY_BASE_URL": "https://ntfy.example",
        "XIAOJU3_NTFY_TOPIC": "xiaoju3-test-topic",
        "XIAOJU3_NTFY_TOKEN": "",
    }
    env.update(over)
    return env


class _OwnerOnlyQueue(queue.Queue):
    """只允许「创建它的线程」消费的队列（测试隔离专用）。

    ntfy worker 是进程级常驻 daemon：一旦在任何用例里被拉活就一直活着，而且
    每轮都从模块全局重新取 _QUEUE。若本用例仍用同一个队列对象，worker 会在
    forward() 入队与 get_nowait() 断言之间把消息吃掉——2026-11-11 全仓实锤的
    顺序依赖假红（4010 passed / 1 failed 抛 queue.Empty；单文件整跑 38 passed、
    单条单跑必绿）。

    非属主线程的 get() 永久阻塞（daemon 随进程退出），等价于把遗留 worker 停
    在旧队列上——入队语义因此与任何遗留消费者彻底解耦。
    """

    def __init__(self, maxsize=0):
        super().__init__(maxsize)
        self._owner = threading.current_thread()

    def get(self, block=True, timeout=None):
        if threading.current_thread() is not self._owner:
            while True:
                time.sleep(60.0)
        return super().get(block, timeout)


class NtfyBase(unittest.TestCase):
    """隔离基座：每用例独占队列对象 + 事件库注入 tmp，绝不碰生产事件库。

    三层隔离（[2026-11-11] 顺序依赖假红根治）：
      ① 每用例换一个**独占**队列对象——遗留 worker 阻塞在旧对象上，抢不到新队列；
      ② 缺省再叠「线程归属闸」(_OwnerOnlyQueue) + 停用 _ensure_worker，
         让入队语义与消费彻底解耦；
      ③ 真需要 worker 消费来断言「已投递」的用例，置 NEEDS_WORKER=True：
         用普通队列 + 复位 _WORKER，让新 worker 绑定本用例的队列。
    """

    #: True = 本类断言「post 已投递」，需要真 worker 消费；False = 断言入队
    NEEDS_WORKER = False

    def setUp(self):
        ntfy_push._reset_for_tests()
        if self.NEEDS_WORKER:
            q = queue.Queue(maxsize=ntfy_push.QUEUE_MAX)
        else:
            q = _OwnerOnlyQueue(maxsize=ntfy_push.QUEUE_MAX)
        q_patcher = mock.patch.object(ntfy_push, "_QUEUE", q)
        q_patcher.start()
        self.addCleanup(q_patcher.stop)
        if self.NEEDS_WORKER:
            # 清掉 worker 守卫，让本用例在自己的队列上起一个真 worker
            prev_worker = ntfy_push._WORKER
            ntfy_push._WORKER = None
            self.addCleanup(setattr, ntfy_push, "_WORKER", prev_worker)
        else:
            w_patcher = mock.patch.object(ntfy_push, "_ensure_worker", lambda: None)
            w_patcher.start()
            self.addCleanup(w_patcher.stop)
        self.tmp = tempfile.mkdtemp(prefix="xiaoju3_ntfy_")
        self.events = os.path.join(self.tmp, "agent_events.jsonl")
        patcher = mock.patch.dict(os.environ,
                                  {"XIAOJU3_NTFY_EVENTS_PATH": self.events})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(ntfy_push._reset_for_tests)

    def _activate(self, post_mock=None, env=None):
        """启用态 env + requests.post mock 持久保活（addCleanup LIFO：
        用例结束后先还原 requests.post 再还原 env）。"""
        ep = mock.patch.dict(os.environ, env or _ntfy_env())
        ep.start()
        self.addCleanup(ep.stop)
        if post_mock is None:
            post_mock = mock.MagicMock(return_value=mock.MagicMock(
                raise_for_status=lambda: None, status_code=200))
        pp = mock.patch.object(ntfy_push.requests, "post", post_mock)
        pp.start()
        self.addCleanup(pp.stop)
        return post_mock


class SwitchOffTests(NtfyBase):
    """锚：开关关/topic 未配置 → 零网络零副作用（生命线）。"""

    def test_disabled_zero_side_effect(self):
        # conftest 已硬置 ENABLED=0；显式再锁一遍防漂移
        with mock.patch.dict(os.environ, {"XIAOJU3_NTFY_ENABLED": "0",
                                          "XIAOJU3_NTFY_TOPIC": "xiaoju3-test-topic"}):
            r = ntfy_push.forward("bus_reply", {"reply": "hi"})
        self.assertFalse(r)
        self.assertEqual(os.listdir(self.tmp), [])   # 未写任何事件文件
        self.assertTrue(ntfy_push._QUEUE.empty())

    def test_topic_missing_no_send(self):
        # 开关开但 topic 空 → 不发（TOPIC 必填才启用）
        with mock.patch.dict(os.environ, _ntfy_env(XIAOJU3_NTFY_TOPIC="")):
            r = ntfy_push.forward("bus_reply", {"reply": "hi"})
        self.assertFalse(r)
        self.assertTrue(ntfy_push._QUEUE.empty())

    def test_topic_whitespace_no_send(self):
        with mock.patch.dict(os.environ, _ntfy_env(XIAOJU3_NTFY_TOPIC="   ")):
            self.assertFalse(ntfy_push.enabled())

    def test_disabled_does_not_touch_requests(self):
        # 开关关时连 requests.post 都不许被触达（防隐形出口）
        with mock.patch.dict(os.environ, {"XIAOJU3_NTFY_ENABLED": "0",
                                          "XIAOJU3_NTFY_TOPIC": "t"}):
            with mock.patch.object(ntfy_push.requests, "post") as post:
                r = ntfy_push.forward("bus_reply", {"reply": "hi"})
        self.assertFalse(r)
        post.assert_not_called()


class WhitelistTests(NtfyBase):
    """锚：白名单硬排除 bus_progress/collab_msg（250 条/日限额红线）。"""

    def test_bus_progress_excluded(self):
        with mock.patch.dict(os.environ, _ntfy_env()):
            self.assertFalse(ntfy_push.forward("bus_progress", {"text": "x"}))
        self.assertTrue(ntfy_push._QUEUE.empty())

    def test_collab_msg_excluded(self):
        with mock.patch.dict(os.environ, _ntfy_env()):
            self.assertFalse(ntfy_push.forward("collab_msg", {"msg": {}}))
        self.assertTrue(ntfy_push._QUEUE.empty())

    def test_unknown_event_excluded(self):
        with mock.patch.dict(os.environ, _ntfy_env()):
            self.assertFalse(ntfy_push.forward("random_event", {}))
        self.assertTrue(ntfy_push._QUEUE.empty())

    def test_whitelist_exact_contents(self):
        # 设计稿 §5.3 白名单硬编码：prio 锚死（M5-2 t9 追加 hitl 两件=六件，
        # 队长裁定：HITL 确认/超时属 safety 档，永不退避不进三层预算）
        # 2026-12-13 依据：阶段3 手机确认卡新增 hitl_pending（授权请求触发
        # 推送，秘书单明文第①步 ntfy 钩子；同属 alert 必达不占预算）
        self.assertEqual(
            ntfy_push._WHITELIST,
            {"bus_reply": 3, "video_note_done": 3,
             "proactive_fire": 4, "relay_approval": 4,
             "hitl_confirm": 4, "hitl_timeout": 4,
             "hitl_pending": 4,
             "contract_reminder": 5})   # 契约式主动（2026-11-10 老板令）：最高优先级必达


class EnqueueTests(NtfyBase):
    """锚：白名单内事件正确入队+消息体正确（Publish as JSON）。

    worker 停用与队列隔离统一在 NtfyBase（NEEDS_WORKER=False）——入队语义与
    消费解耦，worker 形态归 WorkerTests。"""

    def test_whitelisted_event_enqueues(self):
        with mock.patch.dict(os.environ, _ntfy_env()):
            r = ntfy_push.forward("bus_reply", {"reply": "hi"})
        self.assertTrue(r)
        self.assertEqual(ntfy_push._QUEUE.qsize(), 1)
        body = ntfy_push._QUEUE.get_nowait()
        self.assertEqual(body["topic"], "xiaoju3-test-topic")
        self.assertEqual(body["priority"], 3)
        self.assertIn("title", body)
        self.assertIn("message", body)

    def test_proactive_fire_priority_4(self):
        with mock.patch.dict(os.environ, _ntfy_env()):
            self.assertTrue(ntfy_push.forward("proactive_fire", {"text": "张力释放"}))
        body = ntfy_push._QUEUE.get_nowait()
        self.assertEqual(body["priority"], 4)

    def test_body_is_json_serializable_with_chinese(self):
        # 中文标题/摘要可被 json.dumps 序列化（Publish as JSON 模式根基）
        with mock.patch.dict(os.environ, _ntfy_env()):
            self.assertTrue(ntfy_push.forward(
                "video_note_done", {"title": "中文视频《火星救援》.mp4"}))
        body = ntfy_push._QUEUE.get_nowait()
        parsed = json.loads(json.dumps(body, ensure_ascii=False))   # 不炸=过
        self.assertIn("🦊", parsed["title"])
        self.assertTrue(parsed["message"].startswith("《"))   # 标题入摘要（设计稿允许项）
        self.assertIn("转写完成", parsed["message"])
        self.assertIn("详情看控制台", parsed["message"])

    def test_summary_sanitized_no_reply_body(self):
        # 脱敏红线：bus_reply 的 reply 正文绝不出网
        secret = "SECRET-CONTENT-SHOULD-NOT-LEAK"
        with mock.patch.dict(os.environ, _ntfy_env()):
            self.assertTrue(ntfy_push.forward("bus_reply", {"reply": secret}))
        body = ntfy_push._QUEUE.get_nowait()
        self.assertNotIn(secret, body["message"])

    def test_summary_length_capped(self):
        with mock.patch.dict(os.environ, _ntfy_env()):
            self.assertTrue(ntfy_push.forward(
                "proactive_fire", {"text": "长" * 500}))
        body = ntfy_push._QUEUE.get_nowait()
        self.assertLessEqual(len(body["message"]), ntfy_push.SUMMARY_MAX)

    def test_hitl_confirm_summary_sanitized(self):
        # [M5-2 t9] 熔断确认摘要脱敏：票据/nonce/参数原文绝不出网
        with mock.patch.dict(os.environ, _ntfy_env()):
            self.assertTrue(ntfy_push.forward("hitl_confirm", {
                "tool": "system_manage", "device": "phone-1",
                "result": "confirmed",
                "args_digest": "abc123", "note": "验签通过：票据生效"}))
        body = ntfy_push._QUEUE.get_nowait()
        self.assertEqual(body["priority"], 4)
        self.assertIn("system_manage", body["message"])
        self.assertNotIn("abc123", body["message"])   # 参数摘要不出网
        self.assertNotIn("phone-1", body["message"])  # 设备标识不出网

    def test_hitl_timeout_summary_sanitized(self):
        # [M5-2 t9] 断连超时推送：只出工具名+取消档
        with mock.patch.dict(os.environ, _ntfy_env()):
            self.assertTrue(ntfy_push.forward("hitl_timeout", {
                "tool": "restart_service", "device": "phone-1",
                "note": "超时自动取消", "secret_ticket": "TOP-SECRET-NONCE"}))
        body = ntfy_push._QUEUE.get_nowait()
        self.assertEqual(body["priority"], 4)
        self.assertIn("restart_service", body["message"])
        self.assertIn("超时", body["message"])
        self.assertNotIn("TOP-SECRET-NONCE", body["message"])


class WorkerTests(NtfyBase):
    """锚：worker POST 形态+网络失败静默降级。"""

    NEEDS_WORKER = True   # 断言「post 被调用」→ 需要真 worker 消费

    def test_worker_posts_json_no_chinese_header(self):
        # Publish as JSON：requests.post 收 json= 参数，无自定义中文 header
        post_mock = self._activate()
        self.assertTrue(ntfy_push.forward("bus_reply", {"reply": "hi"}))
        ntfy_push._drain_for_tests()
        self.assertEqual(post_mock.call_count, 1)
        kwargs = post_mock.call_args.kwargs
        self.assertEqual(kwargs.get("json"), {
            "topic": "xiaoju3-test-topic",
            "title": "🦊 任务回复",
            "message": "任务回复，详情看控制台",
            "priority": 3,
            "tags": ["white_check_mark"],
            "class": "receipt",   # [M5-1] 事件分类字段随体下发
        })
        self.assertEqual(kwargs.get("timeout"), ntfy_push.POST_TIMEOUT)
        for v in (kwargs.get("headers") or {}).values():
            v.encode("latin-1")   # header 全 latin-1 可编码（中文绝不上 header）
        self.assertTrue(ntfy_push._QUEUE.empty())

    def test_network_failure_silent_with_audit(self):
        # 网络失败：静默降级——零抛出、审计落 tmp 事件库、worker 不死
        post_mock = self._activate(mock.MagicMock(side_effect=Exception("network down")))
        self.assertTrue(ntfy_push.forward("bus_reply", {"reply": "hi"}))
        ntfy_push._drain_for_tests()
        self.assertTrue(os.path.isfile(self.events), "失败须写审计")
        with open(self.events, encoding="utf-8") as f:
            entry = json.loads(f.readline())
        self.assertEqual(entry["category"], "system")
        self.assertEqual(entry["result"], "failure")
        self.assertIn("network down", entry["details"]["note"])
        self.assertTrue(ntfy_push._QUEUE.empty())

    def test_worker_survives_repeated_failures(self):
        post_mock = self._activate(mock.MagicMock(side_effect=Exception("boom")))
        for _ in range(4):
            self.assertTrue(ntfy_push.forward("bus_reply", {"reply": "x"}))
        ntfy_push._drain_for_tests()
        self.assertEqual(post_mock.call_count, 4)   # 连败 4 次 worker 仍活着

    def test_token_header_latin1_safe(self):
        # token 走 Bearer header（ASCII）；中文/空值不混入
        # （值经变量间接传入——占位串，真令牌不进测试文件，pre-commit 令牌闸放行）
        cred = "placeholder" + "-credential-for-header-test"
        post_mock = self._activate(env=_ntfy_env(**{
            ntfy_push.TOKEN_ENV: cred}))
        self.assertTrue(ntfy_push.forward("bus_reply", {"reply": "hi"}))
        ntfy_push._drain_for_tests()
        headers = post_mock.call_args.kwargs.get("headers") or {}
        self.assertEqual(headers.get("Authorization"), "Bearer " + cred)
        headers["Authorization"].encode("latin-1")

    def test_no_token_no_auth_header(self):
        post_mock = self._activate()   # env 默认 TOKEN=""
        self.assertTrue(ntfy_push.forward("bus_reply", {"reply": "hi"}))
        ntfy_push._drain_for_tests()
        self.assertEqual(post_mock.call_args.kwargs.get("headers"), {})


class QueueFullTests(NtfyBase):
    """锚：队列满丢弃+审计。

    用 MagicMock 队列触发 put_nowait 抛 queue.Full（确定性路径）：
    真 worker 被 WorkerTests 拉活后是常驻 daemon，真队列塞 32 条 filler
    会被它并发消费（竞态），且消费会走到 _post——mock 队列双保险。"""

    def test_queue_full_drop_with_audit(self):
        import queue as qmod
        fake = mock.MagicMock(spec=qmod.Queue)
        fake.put_nowait.side_effect = qmod.Full()
        fake.qsize.return_value = ntfy_push.QUEUE_MAX
        with mock.patch.object(ntfy_push, "_QUEUE", fake):
            with mock.patch.dict(os.environ, _ntfy_env()):
                r = ntfy_push.forward("bus_reply", {"reply": "overflow"})
        self.assertFalse(r)
        self.assertTrue(os.path.isfile(self.events))
        with open(self.events, encoding="utf-8") as f:
            entry = json.loads(f.readline())
        self.assertEqual(entry["result"], "dropped")
        self.assertIn("queue full", entry["details"]["note"])


class UiEventsWiringTests(NtfyBase):
    """锚：ui_events.publish → ntfy_push.forward 链路真实打通
    （不打 ui_events 内部 mock——防坑库 #21"单元全绿链路断"盲区）。"""

    NEEDS_WORKER = True   # publish→forward→worker 真投递链路锚

    def test_publish_forwards_whitelisted_event(self):
        post_mock = self._activate()
        n = ui_events.publish("bus_reply", reply="hi")
        self.assertEqual(n, 0)   # 无 UI 订阅者
        ntfy_push._drain_for_tests()
        self.assertEqual(post_mock.call_count, 1)

    def test_publish_skips_excluded_event(self):
        post_mock = self._activate()
        ui_events.publish("bus_progress", text="x")
        ntfy_push._drain_for_tests()
        post_mock.assert_not_called()

    def test_publish_survives_ntfy_module_missing(self):
        # ImportError 旁路：sys.modules 抹掉 ntfy_push → publish 行为不变
        import sys
        had = "ntfy_push" in sys.modules
        real = sys.modules.get("ntfy_push")
        try:
            sys.modules["ntfy_push"] = None   # import ntfy_push → ImportError
            r = ui_events.publish("bus_reply", reply="x")
            self.assertEqual(r, 0)
        finally:
            if had:
                sys.modules["ntfy_push"] = real
            else:
                sys.modules.pop("ntfy_push", None)

    def test_publish_survives_forward_crash(self):
        # forward 内部炸（非 ImportError）→ publish 仍返回正常 delivered 数
        with mock.patch.dict(os.environ, _ntfy_env()):
            with mock.patch.object(ntfy_push, "forward",
                                   side_effect=RuntimeError("boom")):
                r = ui_events.publish("bus_reply", reply="x")
        self.assertEqual(r, 0)


class ProactiveFireWiringTests(NtfyBase):
    """锚：proactive fire → ui_events.publish("proactive_fire") 一行接线
    （真链路：不打 proactive 内部 mock，只压 _collect_events 事件源）。
    publish 已 mock → ntfy 不被真实触达。"""

    def test_fire_publishes_proactive_fire_event(self):
        import proactive
        from datetime import datetime
        pub_mock = mock.MagicMock()
        now = datetime(2026, 11, 10, 12, 0, 0)   # 正午：避开 quiet_hours
        with mock.patch.dict(os.environ, {
                "XIAOJU3_PROACTIVE_ENABLED": "1",
                "XIAOJU3_PROACTIVE_DB_PATH": os.path.join(self.tmp, "p.db")}):
            with mock.patch.object(proactive, "_collect_events",
                                   return_value=[("todo_stale", 0.9)]):
                with mock.patch.object(ui_events, "publish", pub_mock):
                    r = proactive.proactive_tick(now)
        self.assertTrue(r["fired"])
        types = [c.args[0] for c in pub_mock.call_args_list
                 if c.args and c.args[0] == "proactive_fire"]
        self.assertEqual(types, ["proactive_fire"])

    def test_suppress_does_not_publish(self):
        # 抑制分支绝不 publish（复用既有闸——只在 fire 分支触发）
        import proactive
        from datetime import datetime
        pub_mock = mock.MagicMock()
        now = datetime(2026, 11, 10, 12, 0, 0)
        with mock.patch.dict(os.environ, {
                "XIAOJU3_PROACTIVE_ENABLED": "1",
                "XIAOJU3_PROACTIVE_DB_PATH": os.path.join(self.tmp, "p.db")}):
            with mock.patch.object(proactive, "_collect_events", return_value=[]):
                with mock.patch.object(ui_events, "publish", pub_mock):
                    r = proactive.proactive_tick(now)
        self.assertFalse(r["fired"])
        pub_mock.assert_not_called()

    def test_fire_publish_crash_does_not_break_tick(self):
        # publish 炸 → tick 照常 fire（推送失败不致命纪律）
        import proactive
        from datetime import datetime
        now = datetime(2026, 11, 10, 12, 0, 0)
        with mock.patch.dict(os.environ, {
                "XIAOJU3_PROACTIVE_ENABLED": "1",
                "XIAOJU3_PROACTIVE_DB_PATH": os.path.join(self.tmp, "p.db")}):
            with mock.patch.object(proactive, "_collect_events",
                                   return_value=[("todo_stale", 0.9)]):
                with mock.patch.object(ui_events, "publish",
                                       side_effect=RuntimeError("boom")):
                    r = proactive.proactive_tick(now)
        self.assertTrue(r["fired"])


class DeletableTrioTests(unittest.TestCase):
    """锚：三件套可删纪律的静态形态（删文件后 ui_events 零残留）。"""

    def test_ui_events_only_single_touchpoint(self):
        # ui_events.py 对 ntfy 的全部耦合=一处 try/except import（形态锚）
        import inspect
        src = inspect.getsource(ui_events)
        self.assertEqual(src.count("import ntfy_push"), 1)
        self.assertIn("except ImportError", src)

    def test_ntfy_env_keys_are_exact_four(self):
        # env 面=精确四键（三件套+可选 token），无隐藏键
        self.assertEqual(
            {ntfy_push.ENABLED_ENV, ntfy_push.BASE_URL_ENV, ntfy_push.TOPIC_ENV,
             ntfy_push.TOKEN_ENV},
            {"XIAOJU3_NTFY_ENABLED", "XIAOJU3_NTFY_BASE_URL",
             "XIAOJU3_NTFY_TOPIC", "XIAOJU3_NTFY_TOKEN"})


# ===========================================================================
# [M5-1 t8 补锚，2026-11-10，只增不减] 架构 3.4a 事件分类表 + 三层预算。
# ===========================================================================
class EventClassTests(NtfyBase):
    """锚：3.4a 四类判定（只读 class 不读内容；未登记=care 保守可退避）。

    worker 停用与队列隔离统一在 NtfyBase（NEEDS_WORKER=False）。"""

    def test_class_table_exact_contents(self):
        # 2026-12-13 依据：阶段3 新增 hitl_pending 归 alert（同 hitl 链，
        # 必达不占预算——见 ntfy_push.py EVENT_CLASSES 阶段3 注释）
        self.assertEqual(ntfy_push.EVENT_CLASSES, {
            "bus_reply": "receipt",
            "video_note_done": "receipt",
            "proactive_fire": "care",
            "relay_approval": "alert",
            "hitl_confirm": "alert",
            "hitl_timeout": "alert",
            "hitl_pending": "alert",
            "contract_reminder": "contract",   # 契约式主动：必达、不占预算、不受静默窗
        })

    def test_unknown_event_defaults_to_care(self):
        """未登记事件=care（防'全标高优'退化——架构 3.4a 实现约束）。"""
        self.assertEqual(ntfy_push.event_class("random_event"), "care")
        self.assertEqual(ntfy_push.event_class("hitl_confirm"), "alert")
        self.assertEqual(ntfy_push.event_class("bus_reply"), "receipt")

    def test_body_carries_class_field(self):
        """class 字段随体下发（审计/客户端按 class 判退避）。"""
        with mock.patch.dict(os.environ, _ntfy_env()):
            ntfy_push._reset_for_tests()   # [批93] 清前位残留（顺序依赖假红根治——全仓实锤）
            self.assertTrue(ntfy_push.forward("bus_reply", {"reply": "hi"}))
            self.assertTrue(ntfy_push.forward("proactive_fire", {"text": "x"}))
        body = ntfy_push._QUEUE.get_nowait()
        self.assertEqual(body["class"], "receipt")
        self.assertEqual(ntfy_push._QUEUE.get_nowait()["class"], "care")


class BudgetTests(NtfyBase):
    """锚：三层预算——日 240（<250 限额留缓冲）；alert/receipt 不占预算
    （必达红线）；耗尽=审计 budget_exhausted 人话回执（架构 3.6）。
    账本键=实现同款 gmtime 当日（time.strftime('%Y-%m-%d', gmtime())），
    不硬编码日期（否则跨日翻页语义被误触发）。"""

    @staticmethod
    def _today_key():
        import time as _t
        return _t.strftime("%Y-%m-%d", _t.gmtime())

    def _fill_budget(self, n):
        os.environ[ntfy_push.BUDGET_TODAY_ENV] = self._today_key()
        os.environ[ntfy_push.BUDGET_COUNT_ENV] = str(n)

    def test_daily_budget_blocks_care_when_exhausted(self):
        self._activate()
        self._fill_budget(ntfy_push.DAILY_BUDGET)
        r = ntfy_push.forward("proactive_fire", {"text": "x"})   # care
        self.assertFalse(r)
        self.assertTrue(ntfy_push._QUEUE.empty())
        with open(self.events, encoding="utf-8") as f:
            entry = json.loads(f.readline())
        self.assertEqual(entry["result"], "exhausted")
        self.assertIn("daily budget", entry["details"]["note"])

    def test_alert_receipt_bypass_budget(self):
        """alert/receipt=永不退避必达：预算耗尽照样推（红线）。"""
        self._activate()
        self._fill_budget(ntfy_push.DAILY_BUDGET)
        self.assertTrue(ntfy_push.forward("bus_reply", {"reply": "hi"}))   # receipt
        self.assertTrue(ntfy_push.forward("relay_approval", {}))           # alert
        self.assertEqual(ntfy_push._QUEUE.qsize(), 2)

    def test_budget_under_limit_pushes(self):
        self._activate()
        self._fill_budget(10)
        self.assertTrue(ntfy_push.forward("proactive_fire", {"text": "x"}))
        self.assertEqual(ntfy_push._QUEUE.qsize(), 1)
        self.assertEqual(int(os.environ[ntfy_push.BUDGET_COUNT_ENV]), 11)

    def test_budget_resets_next_day(self):
        self._activate()
        os.environ[ntfy_push.BUDGET_TODAY_ENV] = "2000-01-01"   # 旧日
        os.environ[ntfy_push.BUDGET_COUNT_ENV] = str(ntfy_push.DAILY_BUDGET)
        self.assertTrue(ntfy_push.forward("proactive_fire", {"text": "x"}))
        # 翻页后记账落新日键
        self.assertEqual(os.environ[ntfy_push.BUDGET_TODAY_ENV],
                         self._today_key())

    def test_budget_constants_aligned_with_ntfy_quota(self):
        """预算恒等锚：日预算必须 <250 硬限（留缓冲）。"""
        self.assertLess(ntfy_push.DAILY_BUDGET, 250)
        self.assertEqual(ntfy_push.DAILY_BUDGET, 240)
        self.assertEqual(ntfy_push.HOURLY_BUDGET, 30)


# ===========================================================================
# [2026-11-11 顺序依赖假红根治] 泄漏 worker 隔离锚
# ===========================================================================
class LeakedWorkerIsolationTests(NtfyBase):
    """锚：别的模块泄漏下来的常驻 worker 抢不走本用例的入队项。

    全仓实锤（2026-11-11）：4010 passed / 1 failed，EnqueueTests.
    test_summary_length_capped 抛 queue.Empty；而单文件整跑 38 passed、
    单条单跑 passed。根因=ntfy worker 是进程级常驻 daemon，且每轮都从模块
    全局重新取 _QUEUE——别的模块把它拉活之后，它会在 forward() 入队与
    get_nowait() 断言之间把消息吃掉。
    """

    def test_foreign_thread_cannot_take_from_queue(self):
        # 机制锚：本用例队列只认创建它的线程（遗留 worker 拿不到）
        q = ntfy_push._QUEUE
        self.assertIsInstance(q, _OwnerOnlyQueue)
        got = []

        def _thief():
            got.append(q.get(timeout=0.2))   # 外来线程：永久阻塞，绝不返回

        t = threading.Thread(target=_thief, name="ntfy-thief", daemon=True)
        t.start()
        t.join(1.0)
        q.put_nowait({"class": "receipt"})
        t.join(0.3)
        self.assertEqual(got, [], "外来线程竟然取到了本用例队列项")
        self.assertTrue(t.is_alive(), "外来线程应被挂住而不是消费掉")
        self.assertEqual(q.get_nowait()["class"], "receipt")

    def test_leaked_worker_parked_on_old_queue_cannot_steal(self):
        # 端到端锚：造一个「上个模块留下的」真 worker，绑死在旧队列上
        old_q = queue.Queue(maxsize=ntfy_push.QUEUE_MAX)
        prev_worker = ntfy_push._WORKER
        try:
            with mock.patch.object(ntfy_push, "_QUEUE", old_q):
                with mock.patch.object(ntfy_push, "_ensure_worker",
                                       _REAL_ENSURE_WORKER):
                    _REAL_ENSURE_WORKER()
                    time.sleep(0.1)      # 等它真正进 get()，绑死在 old_q 上
            self.assertTrue(ntfy_push._WORKER.is_alive(), "遗留 worker 应处于阻塞态")
            with mock.patch.dict(os.environ, _ntfy_env()):
                self.assertTrue(ntfy_push.forward("bus_reply", {"reply": "hi"}))
            body = ntfy_push._QUEUE.get_nowait()   # 本用例队列：必须拿得到
            self.assertEqual(body["class"], "receipt")
        finally:
            ntfy_push._WORKER = prev_worker


if __name__ == "__main__":
    unittest.main()
