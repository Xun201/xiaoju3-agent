# -*- coding: utf-8 -*-
"""遗忘权（2026-11-28 老板批 MVP）契约锚：六步门 + 墓碑过滤 + 哨兵 + 负向实验。

等级口径：Lv.4 主人级（门禁在 tool_registry level=4，秘书更正口径）；
流程六步：查→选→确认（60 秒/一次性/隔主人新消息）→冷备→SQL 单条删→墓碑+审计。
全程隔离：StateManager(base_dir=tmp) 注入，不碰真实库；哨兵锚死遗忘权路径
零 HTTP、绝不出现 Hindsight 删除接口。
"""
import inspect
import json
import os
import re
import sqlite3
import tempfile
import unittest
from unittest import mock

_TMP = tempfile.mkdtemp(prefix="xj3_forget_")

import tool_registry
import tools
from agent_state.state_manager import StateManager
from agent_state import memory_forget

OLD_TS = "2026-11-01 09:00:00"


class TestMemoryForgetAnchor(unittest.TestCase):
    def setUp(self):
        self.state_dir = os.path.join(_TMP, "state_%d" % id(self))
        self.mgr = StateManager(base_dir=self.state_dir)
        memory_forget.set_manager(self.mgr)
        self.addCleanup(memory_forget.set_manager, None)
        tools._user_turn_seq = 10
        conn = sqlite3.connect(self.mgr.memory_db)
        cur = conn.execute(
            "INSERT INTO memories (category, content, timestamp) "
            "VALUES (?, ?, ?)", ("preference", "老板讨厌吃香菜，点外卖别放", OLD_TS))
        self.old_id = cur.lastrowid
        cur = conn.execute(
            "INSERT INTO memories (category, content, timestamp) "
            "VALUES (?, ?, datetime('now'))",
            ("fact", "刚记下的一分钟内的条目（防呆用）"))
        self.fresh_id = cur.lastrowid
        conn.commit()
        conn.close()

    def _row_exists(self, mid):
        conn = sqlite3.connect(self.mgr.memory_db)
        row = conn.execute("SELECT id FROM memories WHERE id=?",
                           (mid,)).fetchone()
        conn.close()
        return row is not None

    # ---------- 第 1 步·查：只读候选（列清单不改库） ----------
    def test_search_lists_candidates_without_modifying(self):
        cands = memory_forget.search_candidates("香菜", mgr=self.mgr)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["id"], self.old_id)
        self.assertLessEqual(len(cands[0]["summary"]), 30)   # 摘要只出前 30 字
        self.assertTrue(self._row_exists(self.old_id))       # 查询零写副作用
        # tools 入口同口径（人话、不瞎删）
        out = tools.tool_forget_memory({"action": "search", "keyword": "不存在词xyz"})
        self.assertIn("没找到", out)

    # ---------- 第 2/3 步·防呆：刚写入的拒删 ----------
    def test_fresh_row_refused(self):
        ok, text = memory_forget.arm(self.fresh_id, issued_turn=10, mgr=self.mgr)
        self.assertFalse(ok)
        self.assertIn("1 小时", text)
        self.assertTrue(self._row_exists(self.fresh_id))

    # ---------- 第 3 步·确认门（一次性/隔主人新消息/确认语） ----------
    def test_confirm_gated_by_new_turn_and_phrase(self):
        ok, text = memory_forget.arm(self.old_id, issued_turn=10, mgr=self.mgr)
        self.assertTrue(ok)
        self.assertIn("确认删除", text)                       # 指令模板在场
        self.assertNotIn("码", text)                          # 2026-11-29 去码
        # 同轮自证（未隔主人新消息）→ 拒
        ok, text = memory_forget.confirm_and_forget(
            self.old_id, "确认删除", 10, mgr=self.mgr)
        self.assertFalse(ok)
        self.assertIn("新一条消息", text)
        self.assertTrue(self._row_exists(self.old_id))       # 没确认不删
        # 确认语缺「确认删除/确认忘掉」→ 拒（隔了新消息也不行）
        tools._user_turn_seq = 11
        ok, text = memory_forget.confirm_and_forget(
            self.old_id, "好的就删吧", 11, mgr=self.mgr)
        self.assertFalse(ok)
        self.assertIn("确认语不对", text)
        self.assertTrue(self._row_exists(self.old_id))

    def test_confirm_resolves_pending_slot_without_mid(self):
        """mid 可省：唯一待确认槽自动取。arm 后 pending_mid 有值，删完清零。"""
        ok, _ = memory_forget.arm(self.old_id, issued_turn=10, mgr=self.mgr)
        self.assertTrue(ok)
        self.assertEqual(memory_forget.pending_mid(), self.old_id)
        tools._user_turn_seq = 11
        ok, text = memory_forget.confirm_and_forget(
            0, "确认删除", 11, mgr=self.mgr)
        self.assertTrue(ok)
        self.assertFalse(self._row_exists(self.old_id))
        self.assertIsNone(memory_forget.pending_mid())       # 槽已清

    def test_expired_pending_rejected(self):
        ok, _ = memory_forget.arm(self.old_id, issued_turn=10, mgr=self.mgr)
        memory_forget._pending[self.old_id]["expires"] = \
            memory_forget.datetime.now() - memory_forget.timedelta(seconds=1)
        tools._user_turn_seq = 11
        ok, text = memory_forget.confirm_and_forget(
            self.old_id, "确认删除", 11, mgr=self.mgr)
        self.assertFalse(ok)
        self.assertIn("已过期", text)

    # ---------- 第 4-6 步·冷备→单条删→墓碑+审计 ----------
    def test_full_forget_backup_delete_tombstone_audit(self):
        ok, text = memory_forget.arm(self.old_id, issued_turn=10, mgr=self.mgr)
        tools._user_turn_seq = 11
        ok, text = memory_forget.confirm_and_forget(
            self.old_id, "确认删除", 11, mgr=self.mgr)
        self.assertTrue(ok)
        self.assertFalse(self._row_exists(self.old_id))      # ④删后 id 不存在
        self.assertIn("不再召回", text)                       # 如实说明 Hindsight 侧
        bdir = os.path.join(self.state_dir, "forget_backups")
        files = os.listdir(bdir)
        self.assertEqual(len(files), 1)                      # 冷备落盘
        with open(os.path.join(bdir, files[0]), "rb") as f:
            payload = json.loads(f.read().decode("utf-8"))
        self.assertEqual(payload["id"], self.old_id)
        self.assertEqual(payload["content"], "老板讨厌吃香菜，点外卖别放")
        conn = sqlite3.connect(self.mgr.memory_db)           # 墓碑入名单
        tom = conn.execute("SELECT memory_id, content FROM memory_tombstones"
                           ).fetchall()
        conn.close()
        self.assertEqual(len(tom), 1)
        self.assertEqual(tom[0][0], self.old_id)
        ev_path = os.path.join(self.state_dir, "agent_events.jsonl")
        with open(ev_path, encoding="utf-8") as f:           # ⑤审计有行
            ev = f.read()
        self.assertIn("memory_forget", ev)
        self.assertIn("forgotten", ev)
        # 召回三口不再出这条（get_recent 直接验）
        recent = self.mgr.get_recent_memories(limit=10)
        self.assertNotIn("老板讨厌吃香菜，点外卖别放",
                         [r[1] for r in recent])

    def test_vanished_row_aborts_cleanly(self):
        ok, text = memory_forget.arm(self.old_id, issued_turn=10, mgr=self.mgr)
        conn = sqlite3.connect(self.mgr.memory_db)
        conn.execute("DELETE FROM memories WHERE id=?", (self.old_id,))
        conn.commit()
        conn.close()
        tools._user_turn_seq = 11
        ok, text = memory_forget.confirm_and_forget(
            self.old_id, "确认删除", 11, mgr=self.mgr)
        self.assertFalse(ok)                                 # 行没了→拒绝不炸

    # ---------- 墓碑过滤（brain 注入口消费形态） ----------
    def test_filter_tombstoned_drops_only_marked(self):
        conn = sqlite3.connect(self.mgr.memory_db)
        conn.execute("INSERT INTO memory_tombstones (memory_id, content,"
                     " content_sha256, category, forgotten_at)"
                     " VALUES (?, ?, 'x', 'preference', 'now')",
                     (self.old_id, "老板讨厌吃香菜，点外卖别放"))
        conn.commit()
        conn.close()
        items = [("老板讨厌吃香菜，点外卖别放", 1), ("别的记忆", 2)]
        out = memory_forget.filter_tombstoned(items, mgr=self.mgr)
        self.assertEqual(out, [("别的记忆", 2)])             # 只丢被遗忘的

    # ---------- 等级门（秘书更正口径：Lv.4，Lv.3 拒） ----------
    def test_a_registry_entry_level4(self):
        entry = tool_registry.find_entry("forget_memory")
        self.assertEqual(entry["level"], 4)                  # 主人级
        self.assertNotEqual(entry.get("risk_class"), "high")
        self.assertTrue(entry.get("dangerous"))
        self.assertTrue(entry.get("is_action"))
        self.assertIn("forget_memory", tool_registry.whitelist_names())
        self.assertIn("forget_memory", tool_registry.level_set(4))
        self.assertNotIn("forget_memory", tool_registry.level_set(3))  # Lv.3 拒
        self.assertNotIn("forget_memory", tool_registry.risk_high_set())

    def test_lv3_deny_uses_dedicated_upgrade_message(self):
        # 秘书 2026-11-28 令：Lv.3 被拒必须看见专属人话（含「Lv.4」与「升」），
        # 不许只给 ADB 通用串；全局 _DENY_LV4_ADB 不许被波及。
        class _PM:
            def level_value(self):
                return 3

        out = tools.execute_tool("forget_memory",
                                 {"action": "search", "keyword": "香菜"}, _PM())
        self.assertIn("Lv.4", out)
        self.assertIn("升", out)
        self.assertNotIn("ADB", out)                     # 通用串没漏出来
        # 负向实验：文案被改回通用串 → 上面的锚条件必不成立（判红点）
        with mock.patch.object(tools, "_FORGET_DENY_LV3", tools._DENY_LV4_ADB):
            out2 = tools.execute_tool(
                "forget_memory", {"action": "search", "keyword": "香菜"}, _PM())
        self.assertNotIn("升", out2)
        self.assertIn("ADB", out2)                       # 此形态下锚必红
        # Lv.4 正常放行进 handler（不再吃拒绝文案）
        class _PM4:
            def level_value(self):
                return 4

        out4 = tools.execute_tool("forget_memory",
                                  {"action": "search", "keyword": "香菜"}, _PM4())
        self.assertIn("找到", out4)

    # ---------- 哨兵：遗忘权路径零 HTTP、无 Hindsight 删除接口 ----------
    def test_a_no_http_sentinel(self):
        src = inspect.getsource(memory_forget)
        self.assertNotIn("requests", src)
        self.assertNotIn("urllib", src)
        self.assertNotIn("http", src.lower().replace("https", ""))

    # ---------- 负向实验：短路「备份失败中止」→ 不备份也真删（红点） ----------
    def test_negative_strip_backup_abort_deletes(self):
        src = inspect.getsource(memory_forget.confirm_and_forget)
        stripped = re.sub(
            r"if not backup_ok:.*?请稍后再试。\"",
            "pass  # 冷备失败中止闸已被短路（负向实验）", src, flags=re.S)
        self.assertNotIn("已中止", stripped)                 # 闸剥干净
        ns = {name: getattr(memory_forget, name) for name in (
            "_pending", "_audit", "get_row", "_write_backup", "_connect",
            "ensure_schema", "_sha256", "datetime", "time", "json")}
        exec(compile(stripped, "<stripped_forget>", "exec"), ns)
        ok, text = memory_forget.arm(self.old_id, issued_turn=10, mgr=self.mgr)
        tools._user_turn_seq = 11
        ns["_write_backup"] = lambda *a, **k: (False, "")    # 冷备必失败
        ok, text = ns["confirm_and_forget"](
            self.old_id, "确认删除", 11)
        self.assertIn("✅", text)                            # 闸被剥=裸删真执行
        self.assertFalse(self._row_exists(self.old_id))      # → 正锚的红点


if __name__ == "__main__":
    unittest.main()
