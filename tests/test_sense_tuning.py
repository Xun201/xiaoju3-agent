# -*- coding: utf-8 -*-
"""批135 锚：主动感知调优（自定义黑名单/滑动累计判定/展示层脱敏）。

红线②不变量（全文件通用断言）：任何新增路径不得引入进程名/窗口标题
外泄——note 文本由 add_sense_note 源头校验（含自定义名单词=拒收）。
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import proactive  # noqa: E402
import xiaoju3_dashboard  # noqa: E402


class SenseCustomBlacklistTests(unittest.TestCase):
    """任务①：自定义不监控进程——配置读写+命中零痕迹。"""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="xj3_b135_bl_")
        self._orig_db = proactive._db_path
        proactive._db_path = lambda: os.path.join(self._tmp, "proactive.db")
        self.addCleanup(setattr, proactive, "_db_path", self._orig_db)
        proactive.reset_aw_state()
        proactive.reset_work_state()
        self._orig_fg = proactive._get_foreground_proc
        self.addCleanup(setattr, proactive, "_get_foreground_proc",
                        self._orig_fg)
        self._orig_bl = proactive.get_custom_blacklist
        self.addCleanup(setattr, proactive, "get_custom_blacklist",
                        self._orig_bl)
        self._so = mock.patch.object(proactive, "get_sense_enabled",
                                     return_value=True)
        self._so.start()
        self.addCleanup(self._so.stop)

    def tearDown(self):
        proactive.set_custom_blacklist("")
        proactive.clear_sense_notes()

    def test_set_get_roundtrip(self):
        """配置往返：串写入→清洗小写→读回一致；空段剔除。"""
        out = proactive.set_custom_blacklist(" Notepad.exe , 私密工具.EXE ,,")
        self.assertEqual(out, ("notepad.exe", "私密工具.exe"))
        self.assertEqual(proactive.get_custom_blacklist(),
                         ("notepad.exe", "私密工具.exe"))

    def test_user_blocked_proc_hits(self):
        """命中判定：子串匹配（code.exe 命中 'code'）；空串不命中。"""
        proactive.set_custom_blacklist("notepad.exe")
        self.assertTrue(proactive.is_user_blocked_proc("notepad.exe"))
        self.assertTrue(proactive.is_user_blocked_proc("Notepad.Exe"))
        self.assertFalse(proactive.is_user_blocked_proc("code.exe"))
        self.assertFalse(proactive.is_user_blocked_proc(""))

    def test_custom_blacklist_zero_trace(self):
        """命中自定义名单=空事件+该进程零记录（批135 长测修正语义：
        黑名单 tick 不进工作累计，但既有工作累计不清——写码中随手开
        notepad 不该把工作时长清光）。"""
        proactive.set_custom_blacklist("notepad.exe")
        proactive._get_foreground_proc = lambda: "code.exe"
        base = datetime(2026, 11, 15, 1, 0, 0)
        for i in range(10):
            proactive.collect_active_window_event(
                base + timedelta(minutes=i))
        self.assertTrue(proactive._work_log, msg="前置：工作态应已积累")
        logged_before = len(proactive._work_log)
        # 切到自定义黑名单进程：空事件+该进程零记录+驻留清零
        proactive._get_foreground_proc = lambda: "notepad.exe"
        ev = proactive.collect_active_window_event(
            base + timedelta(minutes=20))
        self.assertEqual(ev, [])
        self.assertEqual(len(proactive._work_log), logged_before,
                         msg="黑名单 tick 不得计入工作累计")
        self.assertFalse(any("notepad" in p for p, _t, _d
                             in proactive._work_log),
                         msg="黑名单进程名零痕迹")
        self.assertEqual(proactive._aw_state["proc"], "")

    def test_builtin_blacklist_still_enforced(self):
        """desktop_tools 内置黑名单与自定义名单并行生效（不互斥）。"""
        from desktop_tools import is_sensitive_proc
        self.assertTrue(is_sensitive_proc("keepass.exe"))  # 内置
        proactive.set_custom_blacklist("mysecret.exe")
        self.assertTrue(proactive.is_user_blocked_proc("mysecret.exe"))
        self.assertTrue(is_sensitive_proc("keepass.exe"))  # 未被覆盖


class WorkSessionSlidingWindowTests(unittest.TestCase):
    """任务②：滑动累计判定——频繁切换不重置，窗内累计工作触发。"""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="xj3_b135_ws_")
        self._orig_db = proactive._db_path
        proactive._db_path = lambda: os.path.join(self._tmp, "proactive.db")
        self.addCleanup(setattr, proactive, "_db_path", self._orig_db)
        self._orig_fg = proactive._get_foreground_proc
        self.addCleanup(setattr, proactive, "_get_foreground_proc",
                        self._orig_fg)
        self._orig_budget = proactive.get_work_budget_min
        self.addCleanup(setattr, proactive, "get_work_budget_min",
                        self._orig_budget)
        proactive.reset_aw_state()
        proactive.reset_work_state()
        proactive.clear_sense_notes()
        self._so = mock.patch.object(proactive, "get_sense_enabled",
                                     return_value=True)
        self._so.start()
        self.addCleanup(self._so.stop)

    def tearDown(self):
        proactive.reset_work_state()
        proactive.clear_sense_notes()

    def test_frequent_switch_still_triggers(self):
        """痛点复现：5 分钟切一次 IDE/Chrome（75% 工作），旧逻辑永不报——
        滑动累计在窗内工作时长够时必触发 work_session。"""
        counter = {"i": 0}
        pattern = ["code.exe", "code.exe", "code.exe", "chrome.exe"]

        def fg():
            p = pattern[counter["i"] % 4]
            counter["i"] += 1
            return p

        proactive._get_foreground_proc = fg
        base = datetime(2026, 11, 15, 3, 0, 0)
        events = []
        t = base
        # 120min 窗内：24 tick×5min，工作 18 tick×5min=90min → 达 85 预算
        for _ in range(24):
            with mock.patch.object(proactive, "get_work_budget_min",
                                   return_value=85.0):
                events.extend(proactive.collect_active_window_event(t))
            t += timedelta(minutes=5)
        names = [n for n, _d in events]
        self.assertIn("work_session", names,
                      msg="频繁切换场景滑动累计必触发（批135 任务②核心）")

    def test_work_session_note_has_no_proc_name(self):
        """红线②：触发记的 sense note 绝不含进程名/窗口词。"""
        proactive._get_foreground_proc = lambda: "code.exe"
        base = datetime(2026, 11, 15, 3, 0, 0)
        for i in range(100):
            with mock.patch.object(proactive, "get_work_budget_min",
                                   return_value=85.0):
                ev = proactive.collect_active_window_event(
                    base + timedelta(minutes=i))
        for n in proactive.get_sense_notes():
            self.assertNotIn("code", n["note"].lower())
            self.assertNotIn("chrome", n["note"].lower())

    def test_budget_config_clamped_and_persisted(self):
        """阈值本地配置：15-480 夹钳，越界 None；写入后读回一致。"""
        self.assertEqual(proactive.set_work_budget_min(60), 60.0)
        self.assertEqual(proactive.get_work_budget_min(), 60.0)
        self.assertIsNone(proactive.set_work_budget_min(10))    # 低于下限
        self.assertIsNone(proactive.set_work_budget_min(1000))  # 高于上限
        self.assertEqual(proactive.get_work_budget_min(), 60.0)  # 原值不动

    def test_note_rejects_proc_names_at_source(self):
        """add_sense_note 源头拦截：结论含自定义名单词=拒收（防泄漏）。"""
        proactive.set_custom_blacklist("code.exe")
        proactive.add_sense_note("注意到你在 code.exe 里工作很久")
        self.assertEqual(proactive.get_sense_notes(), [],
                         msg="含敏感词的结论文案必须被源头拒收")
        proactive.add_sense_note("注意到你连续工作很久了")
        self.assertEqual(len(proactive.get_sense_notes()), 1)


class SenseNotesDashboardTests(unittest.TestCase):
    """任务③：展示层数据口——/api/proactive/recent 带 notes，config 可写。"""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="xj3_b135_dash_")
        self._orig_db = proactive._db_path
        proactive._db_path = lambda: os.path.join(self._tmp, "proactive.db")
        self.addCleanup(setattr, proactive, "_db_path", self._orig_db)
        os.environ["XIAOJU3_TEST_NO_LAN_AUTH"] = "1"
        os.environ["XIAOJU3_PROACTIVE_ENABLED"] = "1"   # recent 端点引擎开关前置
        import xiaoju3_dashboard as dash
        dash._LOCAL_TOKEN_CACHE.update({"tried": True, "token": None})
        self.c = dash.app.test_client()
        proactive.clear_sense_notes()
        self.addCleanup(proactive.clear_sense_notes)
        self.addCleanup(os.environ.pop, "XIAOJU3_PROACTIVE_ENABLED", None)

    def test_recent_carries_sense_notes_only_conclusions(self):
        """recent 端点回显 sense_notes；字段只有 ts+note（无进程字段）。"""
        proactive.add_sense_note("小橘注意到你连续工作很久了")
        r = self.c.get("/api/proactive/recent?limit=10")
        j = r.get_json()
        self.assertEqual(j["code"], 200)
        notes = j["data"]["sense_notes"]
        self.assertEqual(len(notes), 1)
        self.assertEqual(set(notes[0]), {"ts", "note"})
        self.assertIn("连续工作", notes[0]["note"])

    def test_config_writes_budget_and_blacklist(self):
        """config 端点写阈值+自定义名单（Lv.3 门内 mock 同既有口径），
        读回一致。"""
        import main
        with mock.patch.object(main.permission_manager, "level_value",
                               return_value=3):
            r = self.c.post("/api/proactive/config", json={
                "daily_limit": 5, "work_budget_min": 75,
                "custom_blacklist": "notepad.exe, mytool.exe"})
        j = r.get_json()
        self.assertEqual(j["code"], 200)
        self.assertEqual(j["data"]["work_budget_min"], 75.0)
        self.assertIn("notepad.exe", j["data"]["custom_blacklist"])
        with mock.patch.object(main.permission_manager, "level_value",
                               return_value=3):
            r2 = self.c.post("/api/proactive/config", json={
                "daily_limit": 5, "work_budget_min": 5})
        self.assertEqual(r2.status_code, 400,
                         msg="越界阈值必须 400（夹钳语义）")


if __name__ == "__main__":
    unittest.main()
