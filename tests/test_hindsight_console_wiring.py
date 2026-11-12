"""批106-R4 接线锚（秘书点火实抓：控制台快路绕过注入链）。

锚①（接线防脱焊）：main.console_cloud_chat 源码必须在 _inject_long_term_memories
   之后调用 brain._inject_hindsight_block——控制台与流式共用单点，脱焊=开关白开。
锚②（功能双态）：开关开 + 假 recall 返回 3 条 → _inject_hindsight_block 产出的
   messages 必含【工程记忆】块且正文行数 ≤3；开关关 → 必不含（零副作用）。
"""
import re
import unittest
from unittest import mock

import brain


def _recall_items(n=3):
    return [{"text": "工程记忆条目%d：内容%d | When: 2026-11-12" % (i, i),
             "scores": {"semantic": 0.9 - i * 0.1}} for i in range(n)]


class TestConsoleWiringAnchor(unittest.TestCase):
    def test_console_cloud_chat_calls_hindsight_inject(self):
        """main.console_cloud_chat 必须调用 brain._inject_hindsight_block，
        且调用点必须在 user 消息入列之后（放在入列前=空 query 静默跳过，
        批106-R4 生产冒烟实锤）。"""
        import io
        src = io.open("main.py", encoding="utf-8").read()
        self.assertIn("brain._inject_hindsight_block(msgs)", src)
        i_ltm = src.index("_inject_long_term_memories(msgs)")
        i_user = src.index('msgs = msgs + [{"role": "user", "content": user_content}]')
        i_hb = src.index("brain._inject_hindsight_block(msgs)")
        self.assertLess(i_ltm, i_hb)    # 先个人记忆后工程记忆
        self.assertLess(i_user, i_hb)   # 必须在 user 入列之后（空 query 防回流锚）


class TestInjectBlockDualState(unittest.TestCase):
    def _run(self, enabled):
        msgs = [{"role": "system", "content": "sys"},
                {"role": "user", "content": "主人明天下午3点要开组会吗？"}]
        with mock.patch.object(brain, "_hindsight_rag_enabled",
                               return_value=enabled):
            with mock.patch.object(brain, "_hindsight_recall",
                                   return_value=[r["text"] for r in _recall_items(3)]):
                brain._inject_hindsight_block(msgs)
        return msgs

    def test_enabled_inserts_block_max3_lines(self):
        msgs = self._run(True)
        blocks = [m for m in msgs if m.get("role") == "system"
                  and str(m.get("content", "")).startswith("【工程记忆】")]
        self.assertEqual(len(blocks), 1)
        content = blocks[0]["content"]
        self.assertIn("<memory_data>", content)
        lines = [l for l in content.splitlines() if l.startswith("· ")]
        self.assertLessEqual(len(lines), 3)

    def test_disabled_no_block(self):
        msgs = self._run(False)
        self.assertFalse(any("【工程记忆】" in str(m.get("content", ""))
                             for m in msgs))

    def test_idempotent_second_call_no_dup(self):
        msgs = self._run(True)
        with mock.patch.object(brain, "_hindsight_rag_enabled",
                               return_value=True):
            with mock.patch.object(brain, "_hindsight_recall",
                                   return_value=[r["text"] for r in _recall_items(3)]):
                brain._inject_hindsight_block(msgs)
        n = sum(1 for m in msgs if "【工程记忆】" in str(m.get("content", "")))
        self.assertEqual(n, 1)


class TestAsciiLogAnchor(unittest.TestCase):
    def test_injection_log_is_gbk_safe(self):
        """注入证据日志不得含 emoji（GBK stdout 写不进=静默丢证据，秘书实抓教训）。"""
        src = open("brain.py", "rb").read().decode("utf-8")
        m = re.search(r'print\((.{0,120}?Hindsight\] 工程记忆注入.{0,60}?)\)', src, re.S)
        self.assertIsNotNone(m)
        frag = m.group(1)
        frag.encode("gbk")   # 能 GBK 编码=生产日志可观测；含 emoji 会抛 UnicodeEncodeError


if __name__ == "__main__":
    unittest.main()
