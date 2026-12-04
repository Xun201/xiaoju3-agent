# -*- coding: utf-8 -*-
"""记忆管理面板 · 只读汇总接口与前端页签锚（2026-12-01 主线）。

设计稿：_dev/specs/spec_20261201_1240_记忆管理面板设计.md
老板拍板：独立页签 / 必须显示拒绝记录 / 演示重点=最近召回+遗忘痕迹。

铁律（本文件守的就是这条）：**取不到数据不许显示 0**——四块各自成败，
失败块回 ok=False，前端必须显示「暂时取不到」。
"""
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import xiaoju3_dashboard as dash  # noqa: E402


def _make_db(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE memories (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                 " category TEXT, content TEXT,"
                 " timestamp DATETIME DEFAULT CURRENT_TIMESTAMP)")
    conn.execute("CREATE TABLE memory_tombstones (memory_id INTEGER,"
                 " content TEXT NOT NULL, content_sha256 TEXT NOT NULL,"
                 " category TEXT, deleted_at TEXT)")
    conn.execute("INSERT INTO memories (category, content, timestamp)"
                 " VALUES ('user','一条测试记忆','2026-12-01 10:00:00')")
    conn.execute("INSERT INTO memory_tombstones (memory_id, content,"
                 " content_sha256, category, deleted_at)"
                 " VALUES (7,'被删的记忆','abc123','user','2026-12-01 09:00:00')")
    conn.commit()
    conn.close()


def _make_events(path):
    # 2026-12-04 修「日期过期假红」：reject_count_today 按"今天"过滤，
    # 种子日期曾写死 2026-12-01，跨天必红——改为动态今天，语义不变。
    import time as _t
    today = _t.strftime("%Y-%m-%d")
    rows = [
        {"timestamp": today + "T10:00:00", "level": "INFO", "category": "memory",
         "action": "inject_with_links", "result": "命中3条+邻居1条",
         "details": {"main_ids": ["a", "b", "c"], "neighbor_ids": ["n1"]}},
        {"timestamp": today + "T10:05:00", "level": "WARN", "category": "memory",
         "action": "reject", "result": "同轮自证拒绝", "details": {"detail": "同轮自证"}},
        {"timestamp": today + "T10:06:00", "level": "WARN", "category": "memory",
         "action": "armed", "result": "进入待确认", "details": {"detail": "编号 7"}},
        {"timestamp": today + "T10:07:00", "level": "INFO", "category": "todo",
         "action": "add", "result": "非记忆类事件"},
    ]
    with io.open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


class MemoryOverviewTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_mempanel_")
        self.db = os.path.join(self.tmp, "long_term.db")
        self.ev = os.path.join(self.tmp, "agent_events.jsonl")
        _make_db(self.db)
        _make_events(self.ev)

    def _data(self, health_ok=True):
        def health():
            if not health_ok:
                raise OSError("9077 不通")
            return {"status": "healthy", "database": "connected"}
        return dash.memory_overview_data(
            db_path=self.db, events_path=self.ev,
            pending_fn=lambda: 7, health_fn=health)

    # ① 四块都在
    def test_four_blocks_present(self):
        d = self._data()
        for key in ("home", "events", "pending", "health", "generated_at"):
            self.assertIn(key, d)

    # ② 家底：条数 / 墓碑数 / 最近一条
    def test_home_counts(self):
        home = self._data()["home"]
        self.assertTrue(home["ok"])
        self.assertEqual(home["data"]["total"], 1)
        self.assertEqual(home["data"]["tomb_total"], 1)
        self.assertEqual(home["data"]["tomb_recent"][0]["id"], 7)

    # ③ 召回：主条数/邻居条数解析正确
    def test_recall_parsed(self):
        ev = self._data()["events"]
        self.assertTrue(ev["ok"])
        self.assertEqual(ev["data"]["recall_recent"][0]["main"], 3)
        self.assertEqual(ev["data"]["recall_recent"][0]["neighbor"], 1)

    # ④ 拒绝记录必须能取到（老板拍板要显示）
    def test_reject_records_visible(self):
        ev = self._data()["events"]["data"]
        self.assertEqual(ev["reject_count_today"], 1)
        self.assertIn("reject", [x["action"] for x in ev["forget_recent"]])

    # ⑤ 非记忆类事件不得混进遗忘痕迹
    def test_non_memory_events_excluded(self):
        ev = self._data()["events"]["data"]
        self.assertNotIn("add", [x["action"] for x in ev["forget_recent"]])

    # ⑥ 待确认槽透出
    def test_pending_slot(self):
        pend = self._data()["pending"]
        self.assertTrue(pend["ok"])
        self.assertEqual(pend["data"]["mid"], 7)

    # ⑦ 健康灯正常
    def test_health_ok(self):
        h = self._data()["health"]
        self.assertTrue(h["ok"])
        self.assertEqual(h["data"]["status"], "healthy")

    # ⑧【负向】健康检查失败：块必须 ok=False，不许伪装正常
    def test_health_failure_is_explicit(self):
        h = self._data(health_ok=False)["health"]
        self.assertFalse(h["ok"])
        self.assertIn("error", h)

    # ⑨【负向】事件文件缺失：不许回 0 冒充正常
    def test_missing_events_file_is_explicit(self):
        d = dash.memory_overview_data(db_path=self.db,
                                      events_path=os.path.join(self.tmp, "nope.jsonl"),
                                      pending_fn=lambda: None,
                                      health_fn=lambda: {"status": "healthy"})
        self.assertFalse(d["events"]["ok"])
        self.assertNotIn("recall_recent", d["events"].get("data") or {})

    # ⑩ 接口是只读的：源码里不得出现写库语句
    def test_endpoint_is_read_only(self):
        src = io.open(os.path.join(ROOT, "xiaoju3_dashboard.py"),
                      encoding="utf-8").read()
        start = src.index("def memory_overview_data(")
        end = src.index("@app.route", start) if "@app.route" in src[start:] else len(src)
        block = src[start:end]
        for bad in ("INSERT", "DELETE", "UPDATE", "DROP"):
            self.assertNotIn(bad, block)

    # ⑪ 路由存在
    def test_route_registered(self):
        rules = [str(r) for r in dash.app.url_map.iter_rules()]
        self.assertIn("/api/memory/overview", rules)


class MemoryPanelFrontendTests(unittest.TestCase):
    """前端页签锚：四块容器 + 拒绝记录 + 「暂时取不到」文案 + 无直删按钮。"""

    def setUp(self):
        self.html = io.open(os.path.join(ROOT, "index.html"),
                            encoding="utf-8").read()
        self.js = io.open(os.path.join(ROOT, "console.js"),
                          encoding="utf-8").read()

    def test_pane_and_entry_exist(self):
        self.assertIn('id="memory-pane"', self.html)
        self.assertIn('id="memory-entry"', self.html)

    def test_four_blocks_exist(self):
        for anchor in ("mem-readout-home", "mem-readout-recall",
                       "mem-readout-forget", "mem-readout-health"):
            self.assertIn('id="%s"' % anchor, self.html)

    def test_reject_block_marked(self):
        # 老板拍板：必须显示拒绝记录
        self.assertIn("mem-forget-reject", self.html)

    def test_unavailable_wording(self):
        # 取不到数据时的人话（不许显示 0 冒充）
        self.assertIn("暂时取不到", self.js)

    def test_no_direct_delete_in_panel(self):
        self.assertIn("/api/memory/overview", self.js)
        # 记忆面板这一段（文件末尾）不得出现直删接口——删除只走遗忘权流程
        tail = self.js[self.js.rindex("/api/memory/overview"):]
        self.assertNotIn("/api/memory/delete", tail)


if __name__ == "__main__":
    unittest.main()
