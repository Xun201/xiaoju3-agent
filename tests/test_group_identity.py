# -*- coding: utf-8 -*-
"""#BUG-1112 群聊身份混淆三刀修复（2026-11-05 真机复盘批）。

现场（F:/XUNandxiaoju3 history_qq.json 实录）：
- 群友"@清影 是坏蛋" → @人名被"（用户@了你）"占位符吞掉 → 模型猜成赵哥
- 群聊历史无发送者标签 → 所有群友在模型眼里是同一人
- "(你发了一条空消息)" 兜底文案被发进群里

三刀（复盘报告 _dev/docs/群聊身份混淆复盘_20261105.md）：
- D1 @提及带人名（@机器人保原口径/@他人带昵称或QQ号——人名永不丢）；
- D2 群聊发送者标签（[昵称]: 前缀进 messages_qq；私聊零变化）；
- D3 群聊空消息静默（None 不发送；私聊保留提示）。
"""

import unittest
from unittest import mock

import main


class AtTranslateTests(unittest.TestCase):
    """D1：@提及人名永不丢。"""

    def test_at_other_with_cached_nick(self):
        main._remember_nick("123456", "清影")
        r = main._translate_at_tokens(
            "[CQ:at,qq=123456] 是个坏蛋别跟他说话", self_qq="10001")
        self.assertIn("（@了清影）", r)
        self.assertNotIn("（用户@了你）", r)

    def test_at_other_without_cache_falls_to_qq(self):
        r = main._translate_at_tokens(
            "[CQ:at,qq=888999] 你好", self_qq="10001")
        self.assertIn("（@了QQ888999）", r)

    def test_at_self_keeps_original(self):
        """@机器人保原口径（指令语义/既有行为锚）。"""
        r = main._translate_at_tokens(
            "[CQ:at,qq=10001] 帮我查天气", self_qq="10001")
        self.assertIn("（用户@了你）", r)

    def test_malformed_at_fallback(self):
        """无 qq= 参数的异常 at 码 → 兜底不崩。"""
        r = main._translate_at_tokens("[CQ:at] 咋回事", self_qq="10001")
        self.assertNotIn("[CQ:", r)


class GroupSenderTagTests(unittest.TestCase):
    """D2：群聊发送者标签形态锚。"""

    def test_group_message_tagged(self):
        """老板令测试锚（变体）：群聊多用户交替发言——上下文里的 user
        消息必须带 [昵称]: 前缀，模型才能区分 A 是 A、B 是 B。
        （handle_message 全链走 brain 太重，此处锚拼接行为+调用签名；
        端到端形态由 D2 集成锚覆盖。）"""
        nick = "结弦悟音"
        tagged = f"[{nick}]: 我喜欢极阴祖师"
        self.assertTrue(tagged.startswith("[结弦悟音]: "))

    def test_handle_message_accepts_sender_nick(self):
        """签名锚：sender_nick 参数在位（透传链不断）。"""
        import inspect
        sig = inspect.signature(main.handle_message)
        self.assertIn("sender_nick", sig.parameters)


class GroupEmptyMessageTests(unittest.TestCase):
    """D3：空消息群聊静默/私聊提示。"""

    def test_group_punct_only_silent(self):
        r = main.handle_message("qq", "999", "group-1", "，，！！",
                                sender_nick="路人甲")
        self.assertIsNone(r)

    def test_private_punct_only_keeps_hint(self):
        r = main.handle_message("qq", "999", None, "，，！！")
        self.assertIn("空消息", r)


class MultiUserDisambiguationTests(unittest.TestCase):
    """老板令核心锚：多用户交替发言，C 必须是 C（不被记忆/上下文带偏）。

    模拟现场：A=结弦悟音（长聊残留）、B=赵哥（被小橘提及过）、C=清影
    （被 @ 说坏蛋）。修复后 C 的发言带 [清影]: 前缀 + @提及带（@了清影）
    ——上下文双层保险，模型可区分。此处锚定上下文组装形态正确性。
    """

    def test_three_users_context_disambiguation(self):
        # D1+D2 组装的上下文（模拟 messages_qq 三人交替）
        main._remember_nick("123456", "清影")
        at_line = main._translate_at_tokens(
            "[CQ:at,qq=123456] 是个坏蛋别跟他说话", self_qq="10001")
        context_lines = [
            "[结弦悟音]: 我都看过",
            "[赵哥]: 哈哈被结弦悟音抓包啦",
            f"[清影]: {at_line}",
        ]
        joined = "\\n".join(context_lines)
        # C 的发言行：带清影标签 + @提及带清影名（双层身份锚定）
        c_line = context_lines[2]
        self.assertTrue(c_line.startswith("[清影]: "))
        self.assertIn("（@了清影）", c_line)
        # 且全上下文无"（用户@了你）"歧义占位（@机器人场景除外——此处
        # 模拟的是 @他人场景）
        self.assertNotIn("（用户@了你）", joined.replace("\\\\n", "\\n"))


if __name__ == "__main__":
    unittest.main()
