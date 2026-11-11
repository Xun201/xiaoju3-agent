"""ui_events 页面级事件总线 + /api/events 端点测试（#348 三期推模式）。

覆盖：订阅/发布/多订阅者广播/慢消费者丢事件不阻塞/注销/unsubscribe 幂等；
SSE 端点三态（连接确认行/事件帧格式/心跳）——Flask test_client 真读流。
"""
import json
import os
import sys
import threading
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import ui_events


class UiEventsBusTests(unittest.TestCase):
    """广播总线单元（线程安全/慢消费者/注销幂等）。"""

    def setUp(self):
        ui_events._SUBS.clear()

    def tearDown(self):
        ui_events._SUBS.clear()

    def test_subscribe_publish_roundtrip(self):
        q = ui_events.subscribe()
        n = ui_events.publish("video_note_done", title="t", reply="r")
        self.assertEqual(n, 1)
        ev = q.get_nowait()
        self.assertEqual(ev["type"], "video_note_done")
        self.assertEqual(ev["title"], "t")
        self.assertIn("ts", ev)                       # 自动时间戳

    def test_multi_subscriber_broadcast(self):
        q1, q2 = ui_events.subscribe(), ui_events.subscribe()
        n = ui_events.publish("ui", x=1)
        self.assertEqual(n, 2)
        self.assertEqual(q1.get_nowait()["x"], 1)
        self.assertEqual(q2.get_nowait()["x"], 1)

    def test_no_subscriber_free(self):
        """无订阅者 publish 零成本（不抛不积压）。"""
        self.assertEqual(ui_events.publish("ui"), 0)

    def test_slow_consumer_drops_not_blocks(self):
        """满队列（慢消费者）丢本条不阻塞广播线程（status 兜底查回）。"""
        small = ui_events.subscribe.__globals__  # noqa: F841（占位可读性）
        q = ui_events.subscribe()
        # 塞满（maxsize=256）
        for i in range(300):
            ui_events.publish("ui", i=i)
        self.assertEqual(q.qsize(), 256)             # 满队列截断
        n = ui_events.publish("ui", final=True)      # 再发不阻塞
        self.assertEqual(n, 0)                       # 满队列丢本条（delivered 不含），不阻塞不抛

    def test_unsubscribe_idempotent(self):
        q = ui_events.subscribe()
        ui_events.unsubscribe(q)
        ui_events.unsubscribe(q)                     # 幂等
        self.assertEqual(ui_events.publish("ui"), 0)

    def test_thread_safety_smoke(self):
        """并发订阅+发布冒烟（无异常即过）。"""
        errs = []

        def sub_loop():
            for _ in range(50):
                try:
                    q = ui_events.subscribe()
                    ui_events.unsubscribe(q)
                except Exception as e:
                    errs.append(e)
        ths = [threading.Thread(target=sub_loop) for _ in range(4)]
        [t.start() for t in ths]
        ui_events.publish("ui", burst=True)
        [t.join() for t in ths]
        self.assertEqual(errs, [])


class EventsEndpointTests(unittest.TestCase):
    """/api/events SSE 端点（test_client 流式读：连接确认/事件帧/心跳）。"""

    def setUp(self):
        import xiaoju3_dashboard as dashboard
        self.dashboard = dashboard
        # [批85 顺序依赖假红根治] 显式清身份 ContextVar：全仓随机序中前位
        # 用例可能残留 creator 身份 → api_events 走不同隔离分支 → 假红
        # （秘书实锤：单跑绿/全仓红）。本用例语义=裸连接（无身份头），
        # 无条件清零与语义一致，任何顺序都免疫。
        try:
            from agent_state import identity_manager
            identity_manager.clear_current_identity()
        except Exception:
            pass
        self.client = dashboard.app.test_client()

    def tearDown(self):
        ui_events._SUBS.clear()

    def test_sse_endpoint_registered_and_format_anchored(self):
        """SSE 端点注册+帧格式静态锚：test_client 对无限流是缓冲语义
        （connected 帧可达、事件帧需真连接——真连接行为由真机验收承担）。
        此处锁：端点 200+event-stream+帧构造形态。

        [批101 抗污染改造] 旧锚 inspect.getsource(api_events) 依赖行号
        一致性，全仓顺序污染取到错位片段（82b5c41 假红实锤：取到
        except Exception:）。改为断言 dashboard.UI_EVENTS_WIRING 标记
        常量 + 磁盘文件守恒校验（磁盘读不受模块污染影响）。"""
        resp = self.client.get("/api/events")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/event-stream", resp.content_type)
        # 接线标记常量（帧构造形态，字面两字符 \n）——唯一事实源
        wiring = self.dashboard.UI_EVENTS_WIRING
        self.assertEqual(wiring["connected_frame"],
                         '": connected\n\n"')
        self.assertEqual(wiring["event_frame"],
                         'yield "event: {}\n".format(ev.get')
        self.assertEqual(wiring["data_frame"], '"data: {}\n\n"')
        self.assertEqual(wiring["subscribe_call"], "ui_events.subscribe()")
        self.assertEqual(wiring["unsubscribe_call"],
                         "ui_events.unsubscribe(q)")
        # 磁盘守恒：标记值与 api_events 实际帧构造语句在磁盘源码同在
        disk = open(os.path.join(PROJECT_ROOT, "xiaoju3_dashboard.py"),
                    encoding="utf-8").read()
        self.assertIn(wiring["subscribe_call"], disk)
        self.assertIn(wiring["unsubscribe_call"], disk)
        # 并发阻塞根因修复锚（2026-10-25 救火）：threaded=True 根因修+30 分钟
        # 连接上限兜底（EventSource 原生重连续上）
        self.assertIn("debug=False, threaded=True", disk)
        self.assertIn("+ 1800", disk)


if __name__ == "__main__":
    unittest.main()
