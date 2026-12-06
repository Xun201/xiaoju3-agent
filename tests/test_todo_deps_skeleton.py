# test_todo_deps_skeleton.py - 依赖骨架四刀锚（2026-12-03 老板令「先立钢筋」）。
# 覆盖：迁移幂等/保值、环检测 400、view=next（abandoned 前置=解除）、
# 撤销最近批次、既有 /api/todos 零回归。
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, r"F:\Orangepi_number3")

_spec = importlib.util.spec_from_file_location(
    "pit2_dash", r"F:\Orangepi_number3\xiaoju3_dashboard.py")
dash = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dash)

from agent_state.state_manager import StateManager  # noqa: E402
from agent_state.todos_migration import migrate  # noqa: E402

OLD_DDL = '''CREATE TABLE todos (id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL, source_url TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','done')),
    priority TEXT NOT NULL DEFAULT 'P1', created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    done_at DATETIME, note TEXT DEFAULT '', effective_priority TEXT,
    category TEXT, pin INTEGER DEFAULT 0)'''


def _old_db(path, rows=3):
    conn = sqlite3.connect(path)
    conn.execute(OLD_DDL)
    for i in range(rows):
        conn.execute("INSERT INTO todos(content,status,priority,note,pin) "
                     "VALUES (?,?,?,?,?)",
                     ("任务%d" % (i + 1),
                      "done" if i == 1 else "pending", "P1", "注%d" % i,
                      i % 2))
    conn.execute("CREATE INDEX idx_todos_status ON todos(status)")
    conn.commit()
    conn.close()


class MigrationSkeletonTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="xj3_todo_mig_")
        self.db = os.path.join(tmp, "todos.db")
        _old_db(self.db)

    def test_migration_idempotent_and_value_safe(self):
        """跑两遍：第一遍提交（行数保值+索引重建），第二遍已迁移跳过。"""
        r1 = migrate(self.db)
        self.assertFalse(r1["already_migrated"])
        self.assertTrue(r1["values_match"])
        self.assertEqual(r1["rows_before"], r1["rows_after"])
        r2 = migrate(self.db)
        self.assertTrue(r2["already_migrated"])
        conn = sqlite3.connect(self.db)
        cols = [c[1] for c in conn.execute("PRAGMA table_info(todos)")]
        rows = conn.execute("SELECT id, content, note, pin, status "
                            "FROM todos ORDER BY id").fetchall()
        conn.close()
        self.assertIn("not_before", cols)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0][1], "任务1")
        self.assertEqual(rows[1][2], "注1")
        self.assertEqual(rows[1][4], "done")

    def test_new_status_check_accepts_abandoned_only(self):
        migrate(self.db)
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO todos(content,status) VALUES ('丁','abandoned')")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO todos(content,status) VALUES ('戊','flying')")
        conn.close()


class DepsEndpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_todo_deps_")
        self.sm = StateManager(base_dir=self.tmp)
        self.sm.save_todos([{"content": "甲"}, {"content": "乙"},
                            {"content": "丙"}])
        self.ids = [t["id"] for t in self.sm.get_todos(limit=10)]
        self.client = dash.app.test_client()
        self._patch = mock.patch.object(dash, "state_manager", self.sm)
        self._patch.start()
        self.addCleanup(self._patch.stop)

    def test_cycle_rejected_400_human_copy(self):
        """环检测：A→B 成功；B→A 必拒 400＋人话（不许出现代号）。"""
        r_ok = self.client.post("/api/todos/%d/deps" % self.ids[0],
                                json={"depends_on": self.ids[1]})
        self.assertEqual(r_ok.status_code, 200)
        r_cycle = self.client.post("/api/todos/%d/deps" % self.ids[1],
                                   json={"depends_on": self.ids[0]})
        self.assertEqual(r_cycle.status_code, 400)
        body = r_cycle.get_json()
        self.assertIn("循环依赖", body["error"])

    def test_view_next_filter_and_abandoned_release(self):
        """view=next：被阻塞的不出现；前置 abandoned=解除；done 不回池。"""
        a, b, c = self.ids
        self.client.post("/api/todos/%d/deps" % a, json={"depends_on": b})
        r1 = self.client.get("/api/todos?view=next")
        got1 = [t["id"] for t in r1.get_json()["data"]["todos"]]
        self.assertNotIn(a, got1, "A 被 pending 的 B 阻塞，不该出现")
        self.assertIn(c, got1)
        # B 完成 → A 解锁
        self.sm.complete_todo(b)
        r2 = self.client.get("/api/todos?view=next")
        got2 = [t["id"] for t in r2.get_json()["data"]["todos"]]
        self.assertIn(a, got2)
        # abandoned 前置同样视为已解除
        self.client.post("/api/todos/%d/deps" % c, json={"depends_on": a})
        self.sm.abandon_todo(a)
        r3 = self.client.get("/api/todos?view=next")
        got3 = [t["id"] for t in r3.get_json()["data"]["todos"]]
        self.assertIn(c, got3, "abandoned 前置必须视为已解除")
        # 行内标记字段随 next 视图下发
        item = next(t for t in r3.get_json()["data"]["todos"] if t["id"] == c)
        self.assertGreaterEqual(item["deps_total"], 1)
        self.assertIn("deps_blocked", item)

    def test_deps_get_step_marker(self):
        """第几步/共几步：链 A→B→C 里 A=3/3。"""
        a, b, c = self.ids
        self.client.post("/api/todos/%d/deps" % a, json={"depends_on": b})
        self.client.post("/api/todos/%d/deps" % b, json={"depends_on": c})
        info = self.client.get("/api/todos/%d/deps" % a).get_json()["data"]
        self.assertEqual(info["step_no"], 3)
        self.assertEqual(info["steps_total"], 3)
        # blocked 数的是「直接前置」（A 只直接依赖 B）；传递阻塞由可做判定管
        self.assertEqual(info["deps_blocked"], 1)


    def test_abandon_route_separate_from_delete(self):
        """批203：放弃≠删除——abandon 后行仍在（状态 abandoned）、
        view=next 排除、undo/last 可恢复。"""
        tid = self.ids[2]
        r = self.client.post("/api/todos/%d/abandon" % tid)
        self.assertEqual(r.status_code, 200)
        rows = self.sm.get_todos(limit=10)
        row = next(t for t in rows if t["id"] == tid)
        self.assertEqual(row["status"], "abandoned")   # 行还在，只是放弃
        r_next = self.client.get("/api/todos?view=next")
        got = [t["id"] for t in r_next.get_json()["data"]["todos"]]
        self.assertNotIn(tid, got, "abandoned 不该出现在可做视图")
        r_undo = self.client.post("/api/todos/undo/last")
        self.assertEqual(r_undo.status_code, 200)
        rows2 = self.sm.get_todos(limit=10)
        row2 = next(t for t in rows2 if t["id"] == tid)
        self.assertEqual(row2["status"], "pending")   # 撤销后恢复

    def test_undo_restores_previous_value(self):
        """撤销：改说明 → undo/last → 回到改前。"""
        tid = self.ids[0]
        before = next(t for t in self.sm.get_todos(limit=10)
                      if t["id"] == tid)
        self.sm.set_todo_note(tid, "改后的说明")
        after = next(t for t in self.sm.get_todos(limit=10)
                     if t["id"] == tid)
        self.assertEqual(after["note"], "改后的说明")
        r = self.client.post("/api/todos/undo/last")
        self.assertEqual(r.status_code, 200)
        restored = next(t for t in self.sm.get_todos(limit=10)
                        if t["id"] == tid)
        self.assertEqual(restored["note"], before["note"])

    def test_todos_full_list_dep_marks(self):
        """批203 新规格：不带 view 的普通列表也下发依赖标记
        （deps_total/deps_done/deps_blocked），核心键与旧一致；
        有前置的行带标记，无前置的行不带。旧前端只读已知键=零破坏。"""
        r = self.client.get("/api/todos")
        data = r.get_json()["data"]
        for key in ("todos", "pending_count", "done_count", "last_job",
                    "collapsed_groups"):
            self.assertIn(key, data)
        a = self.ids[0]
        self.client.post("/api/todos/%d/deps" % self.ids[1],
                         json={"depends_on": a})
        r2 = self.client.get("/api/todos")
        rows = {t["id"]: t for t in r2.get_json()["data"]["todos"]}
        b_id = self.ids[1]
        self.assertIn("deps_total", rows[b_id])   # 标记挂在「依赖持有者」乙上
        self.assertEqual(rows[b_id]["deps_blocked"], 1)
        self.assertNotIn("deps_total", rows[self.ids[2]])   # 无前置行不带标记


if __name__ == "__main__":
    unittest.main()
