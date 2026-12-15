# -*- coding: utf-8 -*-
"""批T24：设备清单手机条目——配对/在线分离 + 中继会话真数据三场景。"""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import xiaoju3_dashboard as dash  # noqa: E402
import tunnel_client as tc  # noqa: E402


class BuildPhoneEntryTests(unittest.TestCase):
    def test_relay_online_paired_unknown(self):
        """中继在线（PHONE-9D0B）但本地 env 无配对键 → 仍算在线、net=relay。"""
        e = dash._build_phone_entry(
            False, {"device": "PHONE-9D0B", "since": time.time()})
        self.assertTrue(e["online"])
        self.assertEqual(e["net"], "relay")
        self.assertIn("经云端中继在线", e["detail"])
        self.assertEqual(e["stale"], 0)

    def test_paired_but_relay_offline(self):
        """env 已配对但中继无会话 → 在线=False、net=paired、非「未配对」。"""
        e = dash._build_phone_entry(True, None)
        self.assertFalse(e["online"])
        self.assertEqual(e["net"], "paired")
        self.assertEqual(e["detail"], "已配对（当前未连接）")

    def test_both_online(self):
        """配对键在 + 中继会话在 → 在线且经中继。"""
        e = dash._build_phone_entry(
            True, {"device": "PHONE-9D0B", "since": time.time() - 5})
        self.assertTrue(e["online"])
        self.assertEqual(e["net"], "relay")
        self.assertGreaterEqual(e["stale"], 5)

    def test_unpaired_offline(self):
        """两者皆无 → 未配对。"""
        e = dash._build_phone_entry(False, None)
        self.assertFalse(e["online"])
        self.assertEqual(e["net"], "unpaired")
        self.assertEqual(e["detail"], "未配对")


class TunnelPeerSnapshotTests(unittest.TestCase):
    def test_session_up_down_snapshot(self):
        """_session_up 记对端、connected_peer 可读、_session_down 清空。"""
        tc._session_down()
        self.assertIsNone(tc.connected_peer())
        tc._session_up("PHONE-9D0B")
        snap = tc.connected_peer()
        self.assertEqual(snap["device"], "PHONE-9D0B")
        self.assertGreater(snap["since"], 0)
        tc._session_down()
        self.assertIsNone(tc.connected_peer())


if __name__ == "__main__":
    unittest.main()
