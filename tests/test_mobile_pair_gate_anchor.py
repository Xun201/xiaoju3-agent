# -*- coding: utf-8 -*-
"""批195 锚：手机端「连接小橘」门的新契约。

1) 关门判据不再含 historyLoaded（门绑连接、不绑渲染）；
2) 存在统一钩子 relaySetState（state 赋值走唯一出口，grep 级锚）；
3) 重连 Toast 文案存在；
4) 多副本 SHA256 一致（仓库根 + android_app 三处）。
"""
import hashlib
import io
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "mobile_app.js")
COPIES = [
    SRC,
    os.path.join(ROOT, "android_app", "android", "app", "build",
                 "intermediates", "assets", "debug", "public", "mobile_app.js"),
    os.path.join(ROOT, "android_app", "android", "app", "src", "main",
                 "assets", "public", "mobile_app.js"),
    os.path.join(ROOT, "android_app", "www", "mobile_app.js"),
]


def _gate_src():
    src = io.open(SRC, encoding="utf-8").read()
    i = src.find("function pairGateCloseOnRelayUp")
    j = src.find("\n    }", i)
    return src[i:j]


class MobilePairGateAnchorTests(unittest.TestCase):
    """批195（队长令 2026-11-27）：连上即关门，历史渲染改走骨架占位。"""

    def test_gate_criterion_has_no_history_loaded(self):
        gate = _gate_src()
        self.assertNotIn("historyLoaded", gate)
        self.assertIn("LINK.lanAlive", gate)          # LAN 成功也算连接可用
        self.assertIn("relayUsable()", gate)

    def test_unified_hook_exists(self):
        src = io.open(SRC, encoding="utf-8").read()
        self.assertIn("function relaySetState(", src)
        # 裸赋值只允许 'off'（中继整体关闭，不涉及门与提示）
        import re
        bare = [m.group(1) for m in re.finditer(
            r"RELAY\.state\s*=\s*['\"]([a-z_]+)['\"]", src)]
        self.assertEqual([b for b in bare if b != "off"], [])

    def test_reconnect_toast_text_exists(self):
        src = io.open(SRC, encoding="utf-8").read()
        self.assertIn("连接波动，正在重连…", src)
        self.assertIn("正在加载聊天记录…", src)
        self.assertIn("聊天记录加载失败，重试中", src)

    def test_all_copies_identical(self):
        hashes = set()
        for p in COPIES:
            with open(p, "rb") as f:
                hashes.add(hashlib.sha256(f.read()).hexdigest())
        self.assertEqual(len(hashes), 1)


if __name__ == "__main__":
    unittest.main()
