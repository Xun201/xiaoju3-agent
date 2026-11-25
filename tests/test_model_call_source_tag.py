# -*- coding: utf-8 -*-
"""2026-11-22 加的「模型调用来源标记」锚。

起因：生产上出现过「没人说话、本地模型自己加载」，只能靠外部进程表猜调用方。
现在 ask_local / ask_cloud 每次调用都打一行来源（模块.函数），日志里一眼可查。
"""
import io
import os
import unittest


class CallerTagTests(unittest.TestCase):
    def test_caller_tag_returns_module_and_function(self):
        import brain

        def _probe():
            return brain._caller_tag()

        tag = _probe()
        # 语义：标记的是「发起这次模型调用的那一层」，所以这里就是本测试方法
        self.assertIn("test_caller_tag", tag)
        self.assertIn(".", tag)

    def test_caller_tag_never_raises_with_deep_depth(self):
        """深度越界也不能抛（日志位不能反过来搞崩主链路）。"""
        import brain
        self.assertEqual(brain._caller_tag(depth=9999), "?")

    def test_both_channels_print_source(self):
        """静态锚：两条通道都要打来源，且字段名固定为「来源=」。"""
        src = io.open("brain.py", encoding="utf-8").read()
        self.assertIn("def _caller_tag(", src)
        local = src[src.index("def ask_local("):src.index("def ask_cloud(")]
        self.assertIn("来源={_caller_tag()}", local)
        cloud = src[src.index("def ask_cloud("):]
        cloud = cloud[:cloud.index("\ndef ", 10)]
        self.assertIn("来源={_caller_tag()}", cloud)

    def test_keep_alive_still_not_hardcoded(self):
        """回归锚：加日志不许把 keep_alive 改回写死的 -1。"""
        src = io.open("brain.py", encoding="utf-8").read()
        self.assertNotIn('"keep_alive": -1', src)


if __name__ == "__main__":
    unittest.main()
