# -*- coding: utf-8 -*-
"""通知额度拆分（2026-11-28 老板批复④）契约锚：care / state 两桶。

静态契约 + 动态真值 + 负向实验（把分桶短路成单桶喂进去必须判红）——
坑库 #48 家族口径。跑测试用 tmp 库（XIAOJU3_PROACTIVE_DB_PATH env），
不碰生产库；ONEBOT_API_URL 置空 = QQ 发送走跳过分支，不发真消息。
"""
import inspect
import os
import tempfile
import unittest
from unittest import mock

_TMP = tempfile.mkdtemp(prefix="xj3_notify_buckets_")

import proactive


def _reset():
    proactive._NOTIFY_DEDUPE.clear()
    con = proactive._connect()
    con.execute("DELETE FROM proactive_log")
    con.execute("DELETE FROM proactive_meta")
    con.commit()
    con.close()


class TestNotifyBucketsAnchor(unittest.TestCase):
    def setUp(self):
        self._env = mock.patch.dict(os.environ, {
            "XIAOJU3_PROACTIVE_DB_PATH": os.path.join(_TMP, "proactive.db"),
            "ONEBOT_API_URL": "",
            "XIAOJU3_OWNER_QQ": "",
        })
        self._env.start()
        self.addCleanup(self._env.stop)
        _reset()
        proactive.set_daily_limit(proactive.DAILY_LIMIT_DEFAULT)

    # ---------- 静态契约 ----------
    def test_a_bucket_kinds_and_state_cap_declared(self):
        src = inspect.getsource(proactive)
        self.assertIn('_NOTIFY_STATE_KINDS = ("game_on", "game_off", "backup")',
                      src)
        self.assertIn("NOTIFY_STATE_DAILY_LIMIT = 20", src)
        # 计数标记必须真用在 notify_owner 里（不许只声明不消费）
        self.assertIn("bucket=state", inspect.getsource(proactive.notify_owner))

    # ---------- 动态真值：桶判定纯函数 ----------
    def test_notify_bucket_mapping(self):
        self.assertEqual(proactive._notify_bucket("game_on"), "state")
        self.assertEqual(proactive._notify_bucket("game_off"), "state")
        self.assertEqual(proactive._notify_bucket("backup"), "state")
        self.assertEqual(proactive._notify_bucket("sense"), "care")
        self.assertEqual(proactive._notify_bucket(""), "care")
        self.assertEqual(proactive._notify_bucket(None), "care")
        self.assertEqual(proactive._notify_bucket("whatever"), "care")

    # ---------- 动态真值：care 满了不拦 state ----------
    def test_care_full_game_on_still_sends(self):
        proactive.set_daily_limit(2)
        self.assertTrue(proactive.notify_owner("关怀1", kind="sense")["sent"])
        self.assertTrue(proactive.notify_owner("关怀2", kind="sense")["sent"])
        r3 = proactive.notify_owner("关怀3", kind="sense")
        self.assertFalse(r3["sent"])
        self.assertEqual(r3["why"], "daily_limit")     # care 桶自己封顶
        r4 = proactive.notify_owner("游戏开", kind="game_on")
        self.assertTrue(r4["sent"])                    # state 桶不受 care 上限拦

    def test_backup_not_blocked_by_care_limit(self):
        proactive.set_daily_limit(1)
        self.assertTrue(proactive.notify_owner("关怀1", kind="sense")["sent"])
        r = proactive.notify_owner("今天的记忆备份好了：应写 343 / 实写 343 / 差 0",
                                   kind="backup", dedupe_key="backup:2026-11-28")
        self.assertTrue(r["sent"])                     # 备份简报走 state 桶

    def test_state_cap_20_then_suppressed(self):
        for i in range(20):
            r = proactive.notify_owner(f"状态事件{i}", kind="game_on")
            self.assertTrue(r["sent"], f"第{i + 1}条不该被拦")
        r21 = proactive.notify_owner("状态事件21", kind="game_on")
        self.assertFalse(r21["sent"])
        self.assertEqual(r21["why"], "daily_limit")    # state 桶 20 条硬上限

    def test_legacy_unmarked_rows_count_as_care(self):
        # 历史旧行（reason 无 bucket 标记）必须按 care 计——防旧格式绕过关怀上限
        from proactive import _append_log, datetime
        proactive.set_daily_limit(3)
        now = datetime.now()
        for i in range(3):
            _append_log("notify_owner", "sent",
                        f"kind=sense qq=ok sse=ok(no-marker-{i})", now)
        r = proactive.notify_owner("关怀4", kind="sense")
        self.assertFalse(r["sent"])
        self.assertEqual(r["why"], "daily_limit")

    # ---------- 负向实验：分桶短路成单桶 → game_on 必须被 care 上限拦 ----------
    def test_negative_single_bucket_goes_red(self):
        proactive.set_daily_limit(1)
        self.assertTrue(proactive.notify_owner("关怀1", kind="sense")["sent"])
        with mock.patch.object(proactive, "_notify_bucket",
                               lambda kind: "care"):
            r = proactive.notify_owner("游戏开", kind="game_on")
        self.assertFalse(r["sent"])   # 单桶口径下 game_on 被关怀上限拦=正锚的对照红点
        self.assertEqual(r["why"], "daily_limit")


if __name__ == "__main__":
    unittest.main()
