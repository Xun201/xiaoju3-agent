# -*- coding: utf-8 -*-
"""M2 肌肉期测试（批40，2026-11-06）。

覆盖：四因子仲裁（能力硬门槛/资源择优/声誉/亲和）、任务状态机
（queued→dispatched→done）、幂等键、deadline 惰性回收、重派上限、
死信队列、声誉升降 clamp、端到端（dispatch→心跳取任务→回报）。
"""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent_state.mesh_registry as MR
import agent_state.mesh_scheduler as MS


class MeshSchedulerTests(unittest.TestCase):
    """仲裁器+任务状态机（独立临时文件，不污染真实表）。"""

    def setUp(self):
        import tempfile
        self.tmp_dir = tempfile.mkdtemp(prefix="xj3_mesh_m2_")
        self._orig_reg = MR.MESH_REGISTRY_FILE
        self._orig_tasks = MS.MESH_TASKS_FILE
        MR.MESH_REGISTRY_FILE = os.path.join(self.tmp_dir, "device_mesh.json")
        MS.MESH_TASKS_FILE = os.path.join(self.tmp_dir, "mesh_tasks.json")

    def tearDown(self):
        from hard_delete import hard_rmtree
        MR.MESH_REGISTRY_FILE = self._orig_reg
        MS.MESH_TASKS_FILE = self._orig_tasks
        hard_rmtree(self.tmp_dir)

    def _register_pi(self, device="orangepi-3b", caps=None, cpu=80,
                     mem=1500):
        MR.register(device, caps or ["notify.push", "timer.cron"],
                    res={"cpu_idle": cpu, "mem_free_mb": mem, "load1": 0.5})

    def test_e2e_dispatch_report_done(self):
        """端到端：入队→即时仲裁派发→心跳取任务→回报 done→声誉+。"""
        self._register_pi()
        rep0 = MR.load_registry()["orangepi-3b"]["reputation"]
        ok, task, created = MS.submit(
            cap="notify.push", payload={"text": "喝水提醒"},
            idempotency_key="e2e-1")
        self.assertTrue(ok and created)
        self.assertEqual(task["status"], MS.T_DISPATCHED)
        self.assertEqual(task["assigned"], "orangepi-3b")
        # 心跳取任务
        pending = MS.pending_for("orangepi-3b")
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["payload"]["text"], "喝水提醒")
        # 回报成功
        ok2, msg = MS.report(task["task_id"], "orangepi-3b", True,
                             {"pushed": "喝水提醒"})
        self.assertTrue(ok2)
        tasks = MS.load_tasks()
        self.assertEqual(tasks[task["task_id"]]["status"], MS.T_DONE)
        # 声誉 +0.02
        rep1 = MR.load_registry()["orangepi-3b"]["reputation"]
        self.assertAlmostEqual(rep1, rep0 + 0.02, places=3)
        # 再心跳：无任务
        self.assertEqual(MS.pending_for("orangepi-3b"), [])

    def test_capability_hard_gate(self):
        """能力硬门槛：设备没声明 cap → 不派发（留 queued）。"""
        self._register_pi(caps=["timer.cron"])   # 无 notify.push
        ok, task, _ = MS.submit(cap="notify.push", payload={})
        self.assertEqual(task["status"], MS.T_QUEUED)
        self.assertIsNone(task["assigned"])

    def test_arbitration_picks_better_resource(self):
        """资源择优：双设备，空闲多的胜出。"""
        self._register_pi("pi-a", cpu=90, mem=1800)
        self._register_pi("pi-b", cpu=20, mem=300)
        ok, task, _ = MS.submit(cap="notify.push", payload={})
        self.assertEqual(task["assigned"], "pi-a")

    def test_affinity_bonus(self):
        """亲和性：成功跑过同类任务的设备 +10% 加成后胜出。"""
        self._register_pi("pi-a", cpu=80, mem=1500)
        self._register_pi("pi-b", cpu=80, mem=1500)
        # pi-b 先成功跑一个 notify.push（积累亲和+声誉）
        ok, t1, _ = MS.submit(cap="notify.push", payload={"text": "1"})
        self.assertEqual(t1["assigned"], "pi-a")   # 平分默认给先注册的 a
        # 强制派给 b：直接改 assigned 模拟（构造亲和数据）
        tasks = MS.load_tasks()
        tasks[t1["task_id"]]["assigned"] = "pi-b"
        MS.save_tasks(tasks)
        MS.report(t1["task_id"], "pi-b", True, {})
        # 再提交：pi-b 有亲和加成（1.10x）应胜出
        ok, t2, _ = MS.submit(cap="notify.push", payload={"text": "2"})
        self.assertEqual(t2["assigned"], "pi-b")

    def test_idempotency_key(self):
        """幂等：同 key 二次入队返回原任务（不重复）。"""
        self._register_pi()
        ok1, t1, c1 = MS.submit(cap="notify.push", payload={},
                                idempotency_key="idem-1")
        ok2, t2, c2 = MS.submit(cap="notify.push", payload={},
                                idempotency_key="idem-1")
        self.assertTrue(c1)
        self.assertFalse(c2)
        self.assertEqual(t1["task_id"], t2["task_id"])
        self.assertEqual(len(MS.load_tasks()
                             .get("_affinity", {})), 0)

    def test_deadline_requeue_and_dead_letter(self):
        """deadline 惰性回收：超时→重派（count+1）；2 次后→死信。"""
        self._register_pi()
        ok, task, _ = MS.submit(cap="notify.push", payload={},
                                deadline=0)   # 立即超时
        tid = task["task_id"]
        # 第一次超时回收：dispatch_count 1→2，重新 queued→dispatched
        MS._arbitrate_sweep()
        t = MS.load_tasks()[tid]
        self.assertEqual(t["dispatch_count"], 2)
        # 第二次超时：count 已达 MAX → 死信
        t["dispatched_at"] = int(time.time()) - 999   # 手动拨老
        tasks = MS.load_tasks()
        tasks[tid] = t
        MS.save_tasks(tasks)
        MS._arbitrate_sweep()
        t2 = MS.load_tasks()[tid]
        self.assertEqual(t2["status"], MS.T_DEAD)
        # 死信在全景视图可见
        view = MS.task_view()
        self.assertEqual(len(view["dead_letters"]), 1)
        self.assertEqual(view["dead_letters"][0]["task_id"], tid)

    def test_device_fail_report_lowers_reputation(self):
        """设备报失败：声誉 -0.1（clamp 下限 0.5）+ 重派。"""
        self._register_pi()
        ok, task, _ = MS.submit(cap="notify.push", payload={})
        rep0 = MR.load_registry()["orangepi-3b"]["reputation"]
        ok2, msg = MS.report(task["task_id"], "orangepi-3b", False,
                             {"error": "boom"})
        self.assertTrue(ok2)
        rep1 = MR.load_registry()["orangepi-3b"]["reputation"]
        self.assertAlmostEqual(rep1, rep0 - 0.10, places=3)
        # 失败后重派（queued→再仲裁）
        t = MS.load_tasks()[task["task_id"]]
        self.assertEqual(t["dispatch_count"], 2)
        self.assertEqual(t["status"], MS.T_DISPATCHED)

    def test_report_rejects_wrong_device(self):
        """非受派设备回报被拒（防冒领）。"""
        self._register_pi()
        ok, task, _ = MS.submit(cap="notify.push", payload={})
        ok2, msg = MS.report(task["task_id"], "stranger", True)
        self.assertFalse(ok2)

    def test_pending_for_sweep_keeps_healthy_task(self):
        """未超期任务不被误回收。"""
        self._register_pi()
        ok, task, _ = MS.submit(cap="notify.push", payload={},
                                deadline=300)
        pending = MS.pending_for("orangepi-3b")
        self.assertEqual(len(pending), 1)   # 还在，没被扫掉
        t = MS.load_tasks()[task["task_id"]]
        self.assertEqual(t["status"], MS.T_DISPATCHED)


class MeshM2EndpointTests(unittest.TestCase):
    """M2 端点（Flask test client 端到端）。"""

    @classmethod
    def setUpClass(cls):
        os.environ["XIAOJU3_TEST_NO_LAN_AUTH"] = "1"
        import tempfile
        cls.tmp_dir = tempfile.mkdtemp(prefix="xj3_mesh_m2ep_")
        cls._orig_reg = MR.MESH_REGISTRY_FILE
        cls._orig_tasks = MS.MESH_TASKS_FILE
        MR.MESH_REGISTRY_FILE = os.path.join(cls.tmp_dir, "device_mesh.json")
        MS.MESH_TASKS_FILE = os.path.join(cls.tmp_dir, "mesh_tasks.json")
        from xiaoju3_dashboard import app
        cls.c = app.test_client()
        # 注册一个 mock 设备
        cls.c.post("/api/mesh/register", json={
            "device": "mock-l0-node",
            "caps": ["notify.push", "timer.cron"],
            "res": {"cpu_idle": 75, "mem_free_mb": 1000}})

    @classmethod
    def tearDownClass(cls):
        from hard_delete import hard_rmtree
        MR.MESH_REGISTRY_FILE = cls._orig_reg
        MS.MESH_TASKS_FILE = cls._orig_tasks
        hard_rmtree(cls.tmp_dir)

    def test_dispatch_via_endpoint(self):
        r = self.c.post("/api/mesh/dispatch", json={
            "cap": "notify.push", "payload": {"text": "端点测试"},
            "idempotency_key": "ep-1"})
        j = r.get_json()
        self.assertEqual(j["code"], 200)
        self.assertTrue(j["created"])
        self.assertEqual(j["data"]["status"], "dispatched")

    def test_heartbeat_carries_pending_tasks(self):
        self.c.post("/api/mesh/dispatch", json={
            "cap": "notify.push", "payload": {"text": "心跳通道"},
            "idempotency_key": "ep-2"})
        hb = self.c.post("/api/l0/heartbeat", json={
            "device": "mock-l0-node", "net_ok": True}).get_json()
        tasks = hb.get("pending_tasks") or []
        self.assertEqual(len(tasks) >= 1, True)
        # 回报闭环
        tid = tasks[0]["task_id"]
        rr = self.c.post("/api/mesh/task/report", json={
            "task_id": tid, "device": "mock-l0-node", "ok": True,
            "result": {"pushed": "心跳通道"}}).get_json()
        self.assertEqual(rr["code"], 200)
        # 再心跳：已回报的 ep-2 任务不在 pending（ep-1 属用例间独立任务，
        # 不在本用例断言范围——见 test_dispatch_via_endpoint）
        hb2 = self.c.post("/api/l0/heartbeat", json={
            "device": "mock-l0-node"}).get_json()
        remain = [t for t in (hb2.get("pending_tasks") or [])
                  if t["task_id"] == tid]
        self.assertEqual(remain, [])

    def test_tasks_view_endpoint(self):
        r = self.c.get("/api/mesh/tasks")
        j = r.get_json()
        self.assertEqual(j["code"], 200)
        self.assertIn("tasks", j["data"])
        self.assertIn("dead_letters", j["data"])

    def test_m2_source_anchors(self):
        """M2 源码锚：端点存在+调度器四因子（防漂移）。"""
        dash = open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "xiaoju3_dashboard.py"),
            encoding="utf-8").read()
        for anchor in ("@app.route('/api/mesh/dispatch'",
                       "@app.route('/api/mesh/task/report'",
                       "@app.route('/api/mesh/tasks'",
                       "pending_for"):
            self.assertIn(anchor, dash)
        sched = open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "agent_state",
            "mesh_scheduler.py"), encoding="utf-8").read()
        self.assertIn("_res_score", sched)          # 资源因子
        self.assertIn("reputation", sched)           # 声誉因子
        self.assertIn("1.10", sched)                 # 亲和加成
        self.assertIn("MAX_DISPATCH = 2", sched)     # 死信上限


if __name__ == "__main__":
    unittest.main()
