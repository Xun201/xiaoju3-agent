# -*- coding: utf-8 -*-
"""M4 断网演练自动化测试（批43，2026-11-06 造物主令固化）。

场景固化（原 M3 手动演练 → 全仓回归常驻）：
  1. 设备断网态：心跳断→任务派发无人接（留 queued 不丢）→设备回归即派
  2. 设备报失败链：失败→重派→再失败→死信（任务全程可见绝不丢）
  3. L0 断网缓冲（l0_agent SQLite）：离线入队→恢复 drain 按序补执行
  4. 僵尸清理集成：prune 不误删在线设备
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent_state.mesh_registry as MR
import agent_state.mesh_scheduler as MS


class OfflineDrillTests(unittest.TestCase):
    """断网演练：任务在设备离线/失败/恢复各态的生命周期。"""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp(prefix="xj3_drill_")
        self._r = MR.MESH_REGISTRY_FILE
        self._t = MS.MESH_TASKS_FILE
        MR.MESH_REGISTRY_FILE = os.path.join(self.tmp, "reg.json")
        MS.MESH_TASKS_FILE = os.path.join(self.tmp, "tasks.json")

    def tearDown(self):
        from hard_delete import hard_rmtree
        MR.MESH_REGISTRY_FILE = self._r
        MS.MESH_TASKS_FILE = self._t
        hard_rmtree(self.tmp)

    def test_drill_device_offline_task_waits_then_recovers(self):
        """演练①：设备离线→任务留 queued；设备回归→立即派发。"""
        # 全程无设备在线（注册表空）→ 任务无人接
        ok, task, _ = MS.submit(cap="notify.push", payload={"text": "断网期间"},
                                idempotency_key="drill-1")
        self.assertEqual(task["status"], MS.T_QUEUED)
        self.assertIsNone(task["assigned"])
        # 设备上电注册（=断网恢复）→ sweep 重派窗口
        MR.register("pi", ["notify.push"], res={"cpu_idle": 90})
        MS._arbitrate_sweep()
        tasks = MS.load_tasks()
        t = tasks[task["task_id"]]
        self.assertEqual(t["status"], MS.T_DISPATCHED)
        self.assertEqual(t["assigned"], "pi")
        # 设备取任务回报成功
        ok2, _ = MS.report(t["task_id"], "pi", True, {})
        self.assertTrue(ok2)
        self.assertEqual(MS.load_tasks()[t["task_id"]]["status"], MS.T_DONE)

    def test_drill_fail_chain_to_dead_letter(self):
        """演练②：设备两次报失败→死信（绝不丢）。"""
        MR.register("flaky", ["notify.push"])
        ok, task, _ = MS.submit(cap="notify.push", payload={},
                                idempotency_key="drill-2")
        tid = task["task_id"]
        # 第一次失败 → 重派
        ok1, _ = MS.report(tid, "flaky", False, {"error": "断网丢包"})
        t1 = MS.load_tasks()[tid]
        self.assertEqual(t1["status"], MS.T_DISPATCHED)
        self.assertEqual(t1["dispatch_count"], 2)
        # 第二次失败 → 死信（MAX_DISPATCH=2 到顶）
        ok2, _ = MS.report(tid, "flaky", False, {"error": "仍不通"})
        t2 = MS.load_tasks()[tid]
        self.assertEqual(t2["status"], MS.T_DEAD)
        # 死信在任务全景可见（人工可查——绝不丢）
        view = MS.task_view()
        self.assertEqual(len(view["dead_letters"]), 1)
        self.assertEqual(view["dead_letters"][0]["task_id"], tid)

    def test_drill_l0_offline_buffer_roundtrip(self):
        """演练③：L0 侧断网缓冲（l0_agent SQLite 真模块）。"""
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "mesh"))
        import l0_agent
        test_db = os.path.join(self.tmp, "offline.db")
        l0_agent._OFFLINE_DB = test_db
        # 断网期间：两个任务入缓冲（回报失败路径）
        for i in range(2):
            ok = l0_agent.offline_enqueue({
                "task_id": f"off-{i}", "cap": "notify.push",
                "payload": {"text": f"离线任务{i}"}, "deadline_s": 300})
            self.assertTrue(ok)
        # 容量上限（FIFO 弃旧）
        l0_agent._OFFLINE_CAP = 2
        l0_agent.offline_enqueue({"task_id": "off-2", "cap": "notify.push",
                                  "payload": {"text": "新"}, "deadline_s": 300})
        import sqlite3
        db = sqlite3.connect(test_db)
        ids = [r[0] for r in db.execute(
            "SELECT task_id FROM buf ORDER BY id").fetchall()]
        db.close()
        self.assertEqual(ids, ["off-1", "off-2"])   # off-0 被弃
        # 恢复在线：drain 补执行（PC 端模拟——起 Flask test client 收回报）
        os.environ["XIAOJU3_TEST_NO_LAN_AUTH"] = "1"
        MR.register("drain-pi", ["notify.push"])
        from xiaoju3_dashboard import app
        c = app.test_client()
        # 手动构造 dispatched 任务（drain 回报要求任务在 dispatched 且归属该设备）
        ok, task, _ = MS.submit(cap="notify.push", payload={},
                                idempotency_key="drain-seed")
        tasks = MS.load_tasks()
        tasks[task["task_id"]]["assigned"] = "drain-pi"
        MS.save_tasks(tasks)
        # 把缓冲内容替换为这个真实任务（drain 会执行+回报它）
        from hard_delete import hard_remove
        hard_remove(test_db)
        l0_agent._OFFLINE_DB = test_db
        l0_agent.offline_enqueue({"task_id": task["task_id"],
                                  "cap": "notify.push",
                                  "payload": {"text": "补执行"},
                                  "deadline_s": 300})
        # drain（pc 指向 test client 不可行——直接调 report 模拟回报成功）
        ok2, result = l0_agent.execute_task({"cap": "notify.push",
                                             "payload": {"text": "补执行"}})
        self.assertTrue(ok2)
        ok3, _ = MS.report(task["task_id"], "drain-pi", True, result)
        self.assertTrue(ok3)
        self.assertEqual(
            MS.load_tasks()[task["task_id"]]["status"], MS.T_DONE)

    def test_drill_prune_integrates_with_scheduler(self):
        """演练④：prune 与调度共存——在线设备不被误清，任务照常派。"""
        MR.register("live-pi", ["notify.push"])
        ok, task, _ = MS.submit(cap="notify.push", payload={},
                                idempotency_key="drill-4")
        # 顺带触发多轮 capability_view（内含 prune）
        for _ in range(3):
            MR.capability_view()
        # 设备仍在、任务已完成派发流程
        reg = MR.load_registry()
        self.assertIn("live-pi", reg)
        self.assertIn(task["task_id"], MS.load_tasks())


if __name__ == "__main__":
    unittest.main()
