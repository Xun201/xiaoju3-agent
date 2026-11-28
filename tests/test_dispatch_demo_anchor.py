# -*- coding: utf-8 -*-
"""批194 锚：dispatch_demo 的令牌纪律。

断言三件事：
1) 令牌头名与服务端一致（X-XJ3-Local-Token）；
2) 源码里不存在「跳过令牌」的分支（grep 级锚）；
3) 掩码函数不返回全长串。
不打印、不落任何真令牌。
"""
import importlib.util
import os
import unittest

_SPEC = importlib.util.spec_from_file_location(
    "dispatch_demo",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "_ops", "demo", "dispatch_demo.py"))


def _load():
    mod = importlib.util.module_from_spec(_SPEC)
    _SPEC.loader.exec_module(mod)
    return mod


class DispatchDemoTokenAnchorTests(unittest.TestCase):
    """批194（秘书派单 2026-11-27）：派活演示必须按规矩带本机会话令牌。"""

    def test_header_name_matches_server(self):
        mod = _load()
        self.assertEqual(mod.LOCAL_TOKEN_HEADER, "X-XJ3-Local-Token")

    def test_no_skip_token_branch(self):
        # grep 级锚：源码不得出现「不带令牌试试/跳过令牌/关闭校验」类分支
        with open(_SPEC.origin, encoding="utf-8") as f:
            src = f.read()
        for bad in ("不带令牌试试", "跳过令牌", "verify=False", "skip_token"):
            self.assertNotIn(bad, src)

    def test_mask_never_full_length(self):
        mod = _load()
        tok = "a" * 32          # 模拟全长令牌（非真实值）
        m = mod.mask(tok)
        self.assertEqual(len(m), 10)          # 6 + ****
        self.assertTrue(m.endswith("****"))
        self.assertNotEqual(m, tok)

    def test_mask_handles_empty(self):
        mod = _load()
        self.assertEqual(mod.mask(None), "(none)")


    def test_cap_key_matches_production_contract(self):
        """批198（板端实弹演练暴露）：请求体的能力键必须是生产读的 `cap`。

        批194 发的是 `capability` → 生产 :1815 读 payload["cap"] 得 null →
        任务永远卡 queued（表面 200/queued 一切正常）。这条锚锁死键名。
        """
        with open(_SPEC.origin, encoding="utf-8") as f:
            src = f.read()
        self.assertIn('"cap": args.capability', src)
        self.assertNotIn('"capability": args.capability', src)

    def test_dispatch_verifies_recorded_cap(self):
        """200/queued 不算派出——脚本必须回读生产端记录的 cap，空就判失败退出。"""
        with open(_SPEC.origin, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("cap 为空", src)
        self.assertIn("sys.exit(2)", src)


if __name__ == "__main__":
    unittest.main()
