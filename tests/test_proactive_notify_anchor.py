# -*- coding: utf-8 -*-
"""哇塞第一枪 · notify_owner 出口契约锚（2026-11-28）。

静态契约 + 动态真值 + 负向实验（删掉限流守卫喂进去必须判红）——坑库 #48
家族口径。只测 proactive.notify_owner 唯一出口；跑测试用 tmp 库
（XIAOJU3_PROACTIVE_DB_PATH env），不碰生产库；ONEBOT_API_URL 不配置
=QQ 发送自动跳过，测试不发真消息。"""
import inspect
import agent_state.escalation_tiers  # noqa: F401（新锚需要源码）
import os
import re
import tempfile
import unittest
from unittest import mock

_TMP = tempfile.mkdtemp(prefix="xj3_notify_anchor_")
# 环境卫生：本文件不许在模块导入期改 os.environ（2026-11-28 实锤：模块级
# pop 掉 conftest 的 ONEBOT_API_URL 黑洞值后，autouse 夹具 import 链里
# xiaoju3._load_env_file 会拿 .env.test 的 3999 回填，毒化 test_env_isolation）。
# 隔离全部走 setUp 的 patch.dict 生命周期（用例内生效、退出即还原）。

import proactive
import ui_events


def _reset():
    proactive._NOTIFY_DEDUPE.clear()
    con = proactive._connect()
    con.execute("DELETE FROM proactive_log")
    con.execute("DELETE FROM proactive_meta")
    con.commit()
    con.close()


class TestNotifyOwnerAnchor(unittest.TestCase):
    def setUp(self):
        self._env = mock.patch.dict(os.environ, {
            "XIAOJU3_PROACTIVE_DB_PATH": os.path.join(_TMP, "proactive.db"),
            # 动态测试不发真 QQ：ONEBOT 两键显式置空（不是 pop——pop 会把
            # 上一测试设过的值漏给后续测试；置空串=发送器走跳过分支）
            "ONEBOT_API_URL": "",
            "XIAOJU3_OWNER_QQ": "",
        })
        self._env.start()
        self.addCleanup(self._env.stop)
        _reset()
        proactive.set_daily_limit(proactive.DAILY_LIMIT_DEFAULT)

    # ---------- 静态契约 ----------
    def test_a_signature_has_kind_dedupe_now(self):
        sig = inspect.signature(proactive.notify_owner)
        self.assertIn("kind", sig.parameters)
        self.assertIn("dedupe_key", sig.parameters)
        self.assertIn("now", sig.parameters)

    def test_a_add_sense_note_routes_through_notify_owner(self):
        """察觉结论必须经唯一出口到老板（2026-12-10 接线后：add_sense_note
        走 escalation_tiers 攒批，攒批出口仍调 notify_owner(kind=sense)——
        语义不变，路径经队列）。"""
        src = inspect.getsource(proactive.add_sense_note)
        self.assertIn('_et.submit({"kind": "sense_note", "text": text[:120]}, now=now)', src)
        esc_src = inspect.getsource(agent_state.escalation_tiers)
        self.assertIn('kind="sense"', esc_src)   # 攒批出口仍是 care 桶语义

    def test_a_sse_event_name_is_owner_whisper(self):
        src = inspect.getsource(proactive.notify_owner)
        self.assertIn('"owner_whisper"', src)

    def test_a_qq_post_style_matches_main(self):
        src = inspect.getsource(proactive._qq_notify_owner)
        self.assertIn("/send_private_msg", src)
        self.assertIn("timeout=10", src)
        self.assertIn("Bearer", src)

    # ---------- 动态真值 ----------
    def test_daily_limit_suppresses_and_skips_publish(self):
        proactive.set_daily_limit(1)
        r1 = proactive.notify_owner("第一条", kind="sense")
        self.assertTrue(r1["sent"])
        calls = []
        orig = ui_events.publish
        ui_events.publish = lambda *a, **k: calls.append(a)
        try:
            r2 = proactive.notify_owner("第二条", kind="sense")
        finally:
            ui_events.publish = orig
        self.assertFalse(r2["sent"])
        self.assertEqual(r2["why"], "daily_limit")
        self.assertEqual(len(calls), 0)   # 抑制时不许 publish

    def test_dedupe_key_within_10min_suppressed(self):
        r1 = proactive.notify_owner("游戏开", kind="game_on",
                                    dedupe_key="game_on")
        self.assertTrue(r1["sent"])
        r2 = proactive.notify_owner("游戏开", kind="game_on",
                                    dedupe_key="game_on")
        self.assertFalse(r2["sent"])
        self.assertEqual(r2["why"], "dedupe")

    def test_qq_failure_does_not_raise(self):
        import requests
        orig = requests.post

        def _boom(*a, **k):
            raise RuntimeError("fake url dead")

        requests.post = _boom
        env = mock.patch.dict(os.environ, {
            "ONEBOT_API_URL": "http://127.0.0.1:1",
            "XIAOJU3_OWNER_QQ": "12345",
        })
        env.start()
        try:
            r = proactive.notify_owner("推送失败也不许炸", kind="sense")
        finally:
            env.stop()
            requests.post = orig
        self.assertTrue(r["sent"])
        self.assertIn("qq=fail", r["why"])

    # ---------- 负向实验：删掉限流守卫喂进去必须判红 ----------
    def test_negative_strip_limit_guard_goes_red(self):
        src = inspect.getsource(proactive.notify_owner)
        stripped = re.sub(
            r"if sent_today >= limit:.*?"
            r"return \{\"sent\": False, \"why\": \"daily_limit\"\}",
            "pass  # 限流守卫已被移除（负向实验）", src, flags=re.S)
        self.assertNotIn('"why": "daily_limit"', stripped)   # 确认守卫删干净
        ns = {name: getattr(proactive, name) for name in (
            "datetime", "_connect", "_daily_limit", "_append_log",
            "_NOTIFY_DEDUPE", "NOTIFY_DEDUPE_WINDOW_S",
            "_notify_bucket", "NOTIFY_STATE_DAILY_LIMIT",
            "_qq_notify_owner", "DAILY_LIMIT_DEFAULT")}
        exec(compile(stripped, "<stripped_notify_owner>", "exec"), ns)
        proactive.set_daily_limit(1)
        r = ns["notify_owner"]("超限也放行（守卫已被删）", kind="sense")
        self.assertTrue(r["sent"])   # 守卫被删=超限照样放行 → 本锚必红点


if __name__ == "__main__":
    unittest.main()
