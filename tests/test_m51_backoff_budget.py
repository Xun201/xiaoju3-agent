# -*- coding: utf-8 -*-
"""M5-1 退避白名单+自适应退避+静默窗 测试锚（2026-11-10 t8，只增不减）。

架构 3.4/3.4a/3.6 落地锚：
  A. 响应率自适应退避（近 5 次回应率×系数；既有 1d→2d→4d 指数链封顶不变）
  B. 学习静默窗（todos.created_at 直方图；样本<3 天回落固定 23-8）
  C. 专注期禁推（proactive.user_busy 控制台近 15min 活跃）
  D. 预算人话回执（ntfy 侧锚在 test_ntfy_push.BudgetTests）
  E. 预砍降级（mobile 快捷指令撤股票/骰子 chips，语音可达锚）
全离线可跑：tmp 沙盒/env 注入/源码形态锚，零网络零真发。
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

PLUGIN_SRC = os.path.join(PROJECT_ROOT, "agent_state", "plugins", "qq_lifemate")
if PLUGIN_SRC not in sys.path:
    sys.path.insert(0, PLUGIN_SRC)

import waker            # noqa: E402
import proactive        # noqa: E402


# ---------------------------------------------------------------------------
# A. 响应率自适应退避
# ---------------------------------------------------------------------------
class ResponseRateBackoffTests(unittest.TestCase):
    """回应率动态降频：低响应×2/中响应×1.5/高响应×1；96h 指数封顶不变。"""

    def _db_with_log(self, bits):
        db = sqlite3.connect(":memory:")
        db.executescript("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);")
        db.execute("INSERT INTO meta(k, v) VALUES('wake_resp_log', ?)",
                   (",".join(bits),))
        return db

    def test_response_rate_window_math(self):
        db = self._db_with_log(["1", "1", "0", "1", "0"])
        self.assertAlmostEqual(waker.response_rate(db), 0.6)
        db2 = self._db_with_log(["0", "0", "0", "0", "0"])
        self.assertAlmostEqual(waker.response_rate(db2), 0.0)
        db3 = sqlite3.connect(":memory:")
        db3.executescript("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);")
        self.assertAlmostEqual(waker.response_rate(db3), 1.0)   # 无样本=不降频

    def test_adaptive_backoff_low_rate_doubles(self):
        """unanswered=1（基线 24h）×低响应率（全 0）→ 48h（×2）。"""
        db = self._db_with_log(["0"] * waker.RESP_WINDOW)
        self.assertEqual(waker.adaptive_backoff_hours(db, 1), 48.0)

    def test_adaptive_backoff_mid_rate_one_half(self):
        """40% 回应率（2/5）→ ×1.5：24h→36h。"""
        db = self._db_with_log(["1", "1", "0", "0", "0"])
        self.assertEqual(waker.adaptive_backoff_hours(db, 1), 36.0)

    def test_adaptive_backoff_high_rate_keeps_base(self):
        """回应率 ≥50% → 系数 1（行为与旧版一致）。"""
        db = self._db_with_log(["1", "1", "1", "0", "0"])
        self.assertEqual(waker.adaptive_backoff_hours(db, 1), 24.0)

    def test_adaptive_backoff_still_capped_96h(self):
        """既有指数链封顶不变：unanswered=3（96h）×2 系数仍被 96h 帽压住。"""
        db = self._db_with_log(["0"] * waker.RESP_WINDOW)
        self.assertEqual(waker.adaptive_backoff_hours(db, 3), 96.0)
        self.assertEqual(waker.adaptive_backoff_hours(db, 9), 96.0)

    def test_zero_unanswered_untouched(self):
        db = self._db_with_log(["0"] * waker.RESP_WINDOW)
        self.assertEqual(waker.adaptive_backoff_hours(db, 0), 0.0)

    def test_should_wake_uses_adaptive_when_db_given(self):
        """db 注入 → should_wake 消费 adaptive_backoff_hours（接线锚）。"""
        db = self._db_with_log(["0"] * waker.RESP_WINDOW)
        now = datetime(2026, 11, 10, 14, 0, 0)
        with mock.patch.object(waker, "in_learned_quiet_hour",
                               return_value=False), \
             mock.patch.object(waker, "learned_quiet_window",
                               return_value=(False, (23, 8))):
            # 静默 5h>4h 基线，但低响应 unanswered=1 → 需 48h → 拒
            wake, reason = waker.should_wake("2026-11-10 09:00:00", now, 0,
                                             unanswered=1, db=db)
        self.assertFalse(wake)
        self.assertEqual(reason, "no_reply_backoff")

    def test_should_wake_db_none_keeps_legacy(self):
        """db=None → 旧版 backoff_hours 语义逐字节一致（既有锚零回退）。"""
        now = datetime(2026, 10, 27, 14, 0, 0)
        wake, reason = waker.should_wake("2026-10-27 09:00:00", now, 0,
                                         unanswered=1)
        self.assertFalse(wake)
        self.assertEqual(reason, "no_reply_backoff")

    def test_wake_once_records_resp_log(self):
        """落账锚：wake_once 写 wake_resp_log 滚动窗（最新在前，截 RESP_WINDOW）。"""
        import shutil
        tmp = tempfile.mkdtemp(prefix="m51_resp_")
        waker.set_data_dir(tmp)
        try:
            os.environ["XIAOJU3_TEST_MODE"] = "0"
            self.addCleanup(os.environ.__setitem__, "XIAOJU3_TEST_MODE", "1")
            waker._TEXT_FINGERPRINTS.clear()
            with mock.patch.object(waker, "generate_wake_text",
                                   return_value=("嗨", None)), \
                 mock.patch.object(waker, "send_qq", return_value=True):
                waker.wake_once(datetime(2026, 11, 10, 14, 0, 0))
                waker.wake_once(datetime(2026, 11, 10, 18, 0, 0))
            db = waker._db()
            try:
                log = waker.meta_get(db, "wake_resp_log", "")
                bits = [b for b in log.split(",") if b in ("0", "1")]
                self.assertEqual(len(bits), 2)
                self.assertEqual(bits[0], "0")   # 最新在前（无回信证据=0）
            finally:
                db.close()
        finally:
            waker.stop()
            import shutil as _sh
            _sh.rmtree(tmp, ignore_errors=True)

    def test_response_rate_corrupt_log_fails_open(self):
        """账本损坏 → 1.0 不降频（宁多发不误判）。"""
        db = sqlite3.connect(":memory:")
        db.executescript("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);")
        db.execute("INSERT INTO meta(k, v) VALUES('wake_resp_log', 'garbage')")
        self.assertAlmostEqual(waker.response_rate(db), 1.0)


# ---------------------------------------------------------------------------
# B. 学习静默窗
# ---------------------------------------------------------------------------
class LearnedQuietWindowTests(unittest.TestCase):
    """作息学习：todos.created_at 直方图 → 低活跃区间；样本<3 天回落 23-8。"""

    def _seed_todos_db(self, path, rows):
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE todos (id INTEGER PRIMARY KEY, content TEXT,"
                    " status TEXT, created_at TEXT)")
        con.executemany("INSERT INTO todos(content, status, created_at)"
                        " VALUES(?,?,?)", rows)
        con.commit()
        con.close()

    def test_insufficient_sample_falls_back_to_fixed(self):
        tmp = tempfile.mkdtemp(prefix="m51_quiet_")
        dbp = os.path.join(tmp, "todos.db")
        self._seed_todos_db(dbp, [
            ("事1", "pending", "2026-11-10 14:00:00"),
            ("事2", "pending", "2026-11-10 15:00:00"),   # 同一天：<3 天样本
        ])
        try:
            with mock.patch.dict(os.environ,
                                 {"XIAOJU3_LIFEMATE_HIST_DB": dbp}):
                learned, window = waker.learned_quiet_window()
            self.assertFalse(learned)
            self.assertEqual(window, (23, 8))   # 回落固定窗
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_learned_window_from_active_histogram(self):
        """活跃=9:00-17:00（3+ 天）→ 静默窗=[(17+2)%24, 9-2]=[19, 7]。"""
        tmp = tempfile.mkdtemp(prefix="m51_quiet2_")
        dbp = os.path.join(tmp, "todos.db")
        rows = []
        for d in ("2026-11-08", "2026-11-09", "2026-11-10"):
            rows.append((f"事{d}-a", "pending", f"{d} 09:00:00"))
            rows.append((f"事{d}-b", "pending", f"{d} 17:00:00"))
        self._seed_todos_db(dbp, rows)
        try:
            with mock.patch.dict(os.environ,
                                 {"XIAOJU3_LIFEMATE_HIST_DB": dbp}):
                learned, window = waker.learned_quiet_window()
            self.assertTrue(learned)
            self.assertEqual(window, (19, 7))
            # 判定函数消费学习窗：19 点=quiet、10 点=不 quiet
            with mock.patch.dict(os.environ,
                                 {"XIAOJU3_LIFEMATE_HIST_DB": dbp}):
                self.assertTrue(waker.in_learned_quiet_hour(19))
                self.assertTrue(waker.in_learned_quiet_hour(2))
                self.assertFalse(waker.in_learned_quiet_hour(10))
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_missing_db_falls_back(self):
        with mock.patch.dict(os.environ,
                             {"XIAOJU3_LIFEMATE_HIST_DB":
                              os.path.join(tempfile.mkdtemp(), "nope.db")}):
            learned, window = waker.learned_quiet_window()
        self.assertFalse(learned)
        self.assertEqual(window, (23, 8))

    def test_corrupt_db_falls_back(self):
        tmp = tempfile.mkdtemp(prefix="m51_quiet3_")
        dbp = os.path.join(tmp, "todos.db")
        with open(dbp, "w") as f:
            f.write("not a db")
        try:
            with mock.patch.dict(os.environ,
                                 {"XIAOJU3_LIFEMATE_HIST_DB": dbp}):
                learned, window = waker.learned_quiet_window()
            self.assertFalse(learned)
            self.assertEqual(window, (23, 8))
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_whole_day_active_falls_back(self):
        """24 小时全活跃=无静默窗可学 → 回落固定（绝不产出空窗）。"""
        tmp = tempfile.mkdtemp(prefix="m51_quiet4_")
        dbp = os.path.join(tmp, "todos.db")
        rows = [(f"h{h}", "pending", "2026-11-08 %02d:30:00" % h)
                for h in range(24)]
        rows += [(f"h{h}b", "pending", "2026-11-09 %02d:30:00" % h)
                 for h in range(24)]
        rows += [(f"h{h}c", "pending", "2026-11-10 %02d:30:00" % h)
                 for h in range(24)]
        self._seed_todos_db(dbp, rows)
        try:
            with mock.patch.dict(os.environ,
                                 {"XIAOJU3_LIFEMATE_HIST_DB": dbp}):
                learned, window = waker.learned_quiet_window()
            self.assertFalse(learned)
            self.assertEqual(window, (23, 8))
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# C. 专注期禁推（proactive.user_busy）
# ---------------------------------------------------------------------------
class FocusWindowTests(unittest.TestCase):
    """user_busy=控制台近 FOCUS_WINDOW_MIN 活跃；文件缺失=不忙（fail-open）。
    桩路径结构=DATA_ROOT/xiaoju3_data/history_console.json（实现读取形态）。"""

    def _make_env(self, age_secs=None):
        import time as _t
        tmp = tempfile.mkdtemp(prefix="m51_focus_")
        xdir = os.path.join(tmp, "xiaoju3_data")
        os.makedirs(xdir, exist_ok=True)
        hist = os.path.join(xdir, "history_console.json")
        with open(hist, "w", encoding="utf-8") as f:
            f.write("[]")
        if age_secs is not None:
            old = _t.time() - age_secs
            os.utime(hist, (old, old))
        return tmp, hist

    def _cleanup(self, tmp):
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    def test_recent_activity_means_busy(self):
        tmp, _hist = self._make_env()
        try:
            with mock.patch.object(proactive, "FOCUS_WINDOW_MIN", 15), \
                 mock.patch.dict(sys.modules, {"paths": _FakePaths(tmp)}):
                self.assertTrue(proactive.user_busy())
        finally:
            self._cleanup(tmp)

    def test_stale_activity_not_busy(self):
        tmp, _hist = self._make_env(age_secs=3600)   # 1h 前
        try:
            with mock.patch.dict(sys.modules, {"paths": _FakePaths(tmp)}):
                self.assertFalse(proactive.user_busy())
        finally:
            self._cleanup(tmp)

    def test_missing_history_not_busy(self):
        tmp = tempfile.mkdtemp(prefix="m51_focus3_")
        try:
            with mock.patch.dict(sys.modules, {"paths": _FakePaths(tmp)}):
                self.assertFalse(proactive.user_busy())
        finally:
            self._cleanup(tmp)


class _FakePaths:
    """paths.DATA_ROOT 桩（user_busy 读 DATA_ROOT/xiaoju3_data/history_…）。"""

    def __init__(self, root):
        self.DATA_ROOT = root


# ---------------------------------------------------------------------------
# E. 预砍降级（mobile 快捷指令撤一级入口改语音可达）
# ---------------------------------------------------------------------------
class QuickChipPruneTests(unittest.TestCase):
    """快捷指令面板：股票/骰子 chips 撤一级入口；语音可达提示在位；
    记个待办/系统自检两个高频项保留。"""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(PROJECT_ROOT, "mobile_app.js"),
                  encoding="utf-8") as f:
            cls.js = f.read()
        i = cls.js.index("function renderQuickPanel(body) {")
        cls.panel = cls.js[i:cls.js.index("/* ---- M4 多端调度面板", i)]

    def test_stock_chip_removed(self):
        """chip 数组里不再有股票项（提示文案的可达示例不算一级入口）。"""
        self.assertNotIn("{ label: '帮我选股'", self.panel)
        self.assertNotIn("text: '帮我选股'", self.panel)

    def test_dice_chip_removed(self):
        self.assertNotIn("{ label: '掷骰子'", self.panel)
        self.assertNotIn("text: '掷骰子'", self.panel)

    def test_high_freq_chips_kept(self):
        self.assertIn("{ label: '记个待办', text: '帮我记个待办：' }",
                      self.panel)
        self.assertIn("{ label: '系统自检', text: '系统自检' }", self.panel)

    def test_voice_reach_hint_present(self):
        """语音可达锚：撤除处必须带人话指引（功能零损失——说一句话可达）。"""
        self.assertIn("语音", self.panel)
        self.assertIn("帮我选股", self.panel)   # 提示文案里保留可达路径示例

    def test_three_source_sync_after_prune(self):
        """mobile_app.js 三源同步纪律（改源件必同步副本——闸四依赖）。"""
        import hashlib
        hs = []
        for p in ("mobile_app.js",
                  os.path.join("android_app", "www", "mobile_app.js"),
                  os.path.join("android_app", "android", "app", "src", "main",
                               "assets", "public", "mobile_app.js")):
            with open(os.path.join(PROJECT_ROOT, p), "rb") as f:
                hs.append(hashlib.sha256(f.read()).hexdigest())
        self.assertEqual(len(set(hs)), 1, "mobile_app.js 三源 SHA 不一致")


if __name__ == "__main__":
    unittest.main()
