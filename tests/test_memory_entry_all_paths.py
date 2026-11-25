# -*- coding: utf-8 -*-
"""长期记忆「全入口」锚（2026-11-21 实抓根因固化）。

根因：控制台闲聊走 /api/chat 的「云端直连」分支，在 brain._smart_ask_impl
之前就 return，那里的 _remember_user_facts 永远跑不到 —— 生产一个多月
long_term.memories 只落 1 条。修法：在 /api/chat 与 /api/chat/stream 的
入口、一切分流之前先记一次。

本文件锁三件事：①云端分支也记；②流式分支也记；③源码里记忆调用确实在
云端分流之前（防以后有人把调用挪到 return 后面又静默失效）。
"""
import json
import os
import re
import tempfile
from unittest import mock, TestCase

import xiaoju3_dashboard as dashboard


class MemoryEntryAllPathsTests(TestCase):

    def setUp(self):
        self.client = dashboard.app.test_client()
        tmp = tempfile.mkdtemp(prefix="xj3_mementry_")
        self.addCleanup(lambda: __import__("shutil").rmtree(
            tmp, ignore_errors=True))
        hist = mock.patch.object(
            dashboard, "HISTORY_FILE", os.path.join(tmp, "history_console.json"))
        hist.start()
        self.addCleanup(hist.stop)

    def test_cloud_branch_still_records_memory(self):
        """云端直连分支（默认开）也必须落记忆——这是根因修复的核心锚。"""
        with mock.patch.dict(os.environ, {"XIAOJU3_QQ_CLOUD_TAKEOVER": "1"}), \
                mock.patch.object(dashboard.main, "console_cloud_chat",
                                  return_value="云端回复"), \
                mock.patch.object(dashboard.brain, "_remember_user_facts") as rec:
            resp = self.client.post("/api/chat", json={"message": "我喜欢下雨天"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(json.loads(resp.get_data(as_text=True))["data"]["reply"],
                         "云端回复")
        rec.assert_called_once_with("我喜欢下雨天")

    def test_stream_branch_still_records_memory(self):
        """流式通道同样在入口先记一次。"""
        def fake_stream(msg, history=None, session_key="default",
                        on_event=None, user_id=None):
            return "流式回复", "🏠 本地"

        with mock.patch.object(dashboard.brain, "smart_ask_stream",
                               side_effect=fake_stream), \
                mock.patch.object(dashboard.brain, "_remember_user_facts") as rec:
            resp = self.client.post("/api/chat/stream", json={"message": "我住在杭州"})
        self.assertEqual(resp.status_code, 200)
        rec.assert_called_once_with("我住在杭州")

    def test_empty_message_never_records(self):
        """空消息直接 400，不该写记忆（防把空串当事实）。"""
        with mock.patch.object(dashboard.brain, "_remember_user_facts") as rec:
            resp = self.client.post("/api/chat", json={"message": ""})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(json.loads(resp.get_data(as_text=True))["code"], 400)
        rec.assert_not_called()

    def test_source_order_memory_before_cloud_branch(self):
        """静态锚：源码里记忆调用必须出现在云端分流之前。

        只锚语句形态（调用在 console_cloud_chat 之前），不锚普通文本。
        """
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "xiaoju3_dashboard.py")
        with open(path, encoding="utf-8") as f:
            src = f.read()
        start = src.index('def api_chat():')
        end = src.index('def api_chat_stream():')
        body = src[start:end]
        mem_at = body.index("_remember_user_facts(user_msg)")
        cloud_at = body.index("console_cloud_chat(user_msg")
        self.assertLess(mem_at, cloud_at,
                        "记忆调用必须早于云端分流，否则该路径永久失效")
        self.assertIsNotNone(
            re.search(r"try:\s*\n\s*brain\._remember_user_facts\(user_msg\)",
                      body),
            "调用须包在 try 里（记忆失败绝不影响对话）")
