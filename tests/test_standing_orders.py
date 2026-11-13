# -*- coding: utf-8 -*-
"""批111 锚：Standing Orders 单一事实源引擎（架构 3.3b，2026-11-11 拍板）。

锚四条铁律：
①四段结构缺任一段=文件无效→保守回落（凡事先问），绝不允许按「全部自主」运行；
②读不到/解析异常同样保守回落；
③mtime 缓存：老板改完下一次判定立即生效（不要求重启）；
④HITL 门禁消费「必须先问」段（tools._deny_high_risk 接线）——命中段内
  动作关键词的高危工具走 hitl_token 密码学票据（两阶段+非对称），其余维持协作台请示卡。
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import proactive  # noqa: E402
import tools  # noqa: E402
import hitl_token  # noqa: E402

FULL_SO = """# 小橘3号 · 自主边界

## 可以自己干

- 后台信息整理
- 传感器采样

## 必须先问

- 删除数据库、删除数据文件、清空历史（system_manage 删库类）
- 动钱：支付、转账、购买任何东西

## 什么时候不打扰

- 23:00 到早上 7:00 深夜时段

## 什么算例外

- 契约式提醒到时：最高优先级
"""

BROKEN_SO = "# 残缺\n## 可以自己干\n- 查天气\n"


class StandingOrdersEngineTests(unittest.TestCase):
    """引擎侧：解析/回落/缓存失效/判定矩阵。"""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="xj3_so_")
        self._orig_path_fn = proactive._standing_orders_path
        self.so_path = os.path.join(self._tmp, "standing_orders.md")
        proactive._standing_orders_path = lambda: self.so_path
        self.addCleanup(setattr, proactive, "_standing_orders_path",
                        self._orig_path_fn)
        self.addCleanup(proactive._SO_CACHE.update,
                        {"mtime": None, "parsed": None, "valid": False})

    def _write(self, text):
        with open(self.so_path, "w", encoding="utf-8") as f:
            f.write(text)
        # mtime 精度兜底：显式失效缓存
        proactive._SO_CACHE.update(
            {"mtime": None, "parsed": None, "valid": False})

    def test_full_file_parses_four_sections(self):
        """四段齐全→valid，条目行剥列表符；判定矩阵逐格验证。"""
        self._write(FULL_SO)
        so = proactive.load_standing_orders(force_reload=True)
        self.assertTrue(so["valid"])
        self.assertEqual(set(so["sections"]),
                         {"可以自己干", "必须先问", "什么时候不打扰",
                          "什么算例外"})
        self.assertEqual(len(so["sections"]["必须先问"]), 2)
        # 判定矩阵：高危命中/只读不命中/免审批命中
        self.assertTrue(proactive.standing_orders_require_ask(
            "system_manage 删除数据库"))
        self.assertTrue(proactive.standing_orders_require_ask(
            "pay 转账 100 元"))
        self.assertFalse(proactive.standing_orders_require_ask(
            "read_file 查天气"))
        self.assertTrue(proactive.standing_orders_allow("后台信息整理"))
        self.assertFalse(proactive.standing_orders_allow("删除数据库"))

    def test_missing_file_falls_back_conservative(self):
        """文件缺失→保守回落：require_ask 恒 True、allow 恒 False。"""
        so = proactive.load_standing_orders(force_reload=True)
        self.assertFalse(so["valid"])
        self.assertIn("凡事先问", so["reason"])
        self.assertTrue(proactive.standing_orders_require_ask("read_file 查天气"))
        self.assertFalse(proactive.standing_orders_allow("后台信息整理"))

    def test_broken_file_missing_section_falls_back(self):
        """段落不全→文件无效→保守回落（绝不允许按「全部自主」运行）。"""
        self._write(BROKEN_SO)
        so = proactive.load_standing_orders(force_reload=True)
        self.assertFalse(so["valid"])
        self.assertIn("缺段落", so["reason"])
        self.assertTrue(proactive.standing_orders_require_ask("查天气"),
                        msg="回落态连「可以自己干」里的动作也必须先问")

    def test_mtime_change_takes_effect_immediately(self):
        """老板改完文件下一次判定立即生效（不要求重启）——mtime 缓存失效。"""
        self._write(FULL_SO)
        so1 = proactive.load_standing_orders(force_reload=True)
        self.assertTrue(so1["valid"])
        # 改文件（内容变化→mtime 变）→ 不 force_reload 也要拿到新结果
        import time
        time.sleep(0.02)
        self._write(BROKEN_SO)
        so2 = proactive.load_standing_orders()   # 无 force——走 mtime 检测
        self.assertFalse(so2["valid"],
                         msg="文件改动后旧缓存继续生效=违反架构 3.3b 生效语义")


class StandingOrdersHitlWiringTests(unittest.TestCase):
    """HITL 门禁消费「必须先问」段（tools._deny_high_risk 接线实锚）。"""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="xj3_so_hitl_")
        self._orig_path_fn = proactive._standing_orders_path
        self.so_path = os.path.join(self._tmp, "standing_orders.md")
        proactive._standing_orders_path = lambda: self.so_path
        self.addCleanup(setattr, proactive, "_standing_orders_path",
                        self._orig_path_fn)
        with open(self.so_path, "w", encoding="utf-8") as f:
            f.write(FULL_SO)
        proactive._SO_CACHE.update(
            {"mtime": None, "parsed": None, "valid": False})
        self.addCleanup(proactive._SO_CACHE.update,
                        {"mtime": None, "parsed": None, "valid": False})
        # 隔离加固（批110-全仓红根治）：_HITL_PENDING/_HITL_MGR 是模块级
        # 单例，全仓时序中其它模块可能写入——快照恢复+用例内差量断言，
        # 绝不断言全局绝对值
        self._snap_pending = dict(tools._HITL_PENDING)
        self._snap_mgr = tools._HITL_MGR
        self.addCleanup(self._restore_hitl_state)

    def _restore_hitl_state(self):
        tools._HITL_PENDING.clear()
        tools._HITL_PENDING.update(self._snap_pending)
        tools._HITL_MGR = self._snap_mgr

    def _deny(self, tool="system_manage", args=None):
        pm = mock.Mock()
        pm.level_value.return_value = 4
        before = len(tools._HITL_PENDING)
        r = tools._deny_high_risk(tool, args or {"action": "purge"})
        self._delta = len(tools._HITL_PENDING) - before
        return r

    def test_so_valid_reserves_hitl_ticket(self):
        """standing_orders 命中「必须先问」→ 走 hitl_token 预留（密码学
        票据），非协作台请示卡——预留进 _HITL_PENDING，会话态 reserved。"""
        r = self._deny()
        self.assertIn("standing_orders", r)
        self.assertIn("等待老板在手机端确认", r)
        self.assertEqual(self._delta, 1,
                         msg="预留未入会话簿=确认后无法续链")
        sess = list(tools._HITL_PENDING.values())[-1]["sess"]
        self.assertEqual(sess.state, hitl_token.RESERVED,
                         msg="预留必须上锁不执行（两阶段①）")
        self.assertIsNotNone(sess.challenge)

    def test_so_broken_falls_back_to_collab_card(self):
        """文件无效→保守回落走协作台请示卡（旧链），不产票据。"""
        with open(self.so_path, "w", encoding="utf-8") as f:
            f.write(BROKEN_SO)
        proactive._SO_CACHE.update(
            {"mtime": None, "parsed": None, "valid": False})
        r = self._deny()
        self.assertIn("请示卡", r)
        self.assertEqual(self._delta, 0,
                         msg="回落旧卡链绝不能产新预留（差量断言抗全仓时序污染）")

    def test_ticket_is_not_executable_by_lease_or_text(self):
        """红线锚（架构 6.6）：确认权只认私钥签名——会话 reserved 态下
        execute 必拒；「同意」文本不是凭据。"""
        r = self._deny()
        self.assertEqual(self._delta, 1)
        nonce = list(tools._HITL_PENDING.keys())[-1]
        mgr = tools._hitl_manager()
        self.assertEqual(mgr.execute(nonce)[0], hitl_token.DENY,
                         msg="未确认的预留绝不能进执行态")


if __name__ == "__main__":
    unittest.main()


class TestSemanticMatrixAndConflict(unittest.TestCase):
    """批112 追问1：语义矩阵逐格 + 生产文件逐条 + 矛盾兜底（先问优先）。"""

    MATRIX_SO = """# 自主边界

## 可以自己干

- read_file 查资料
- system_manage 后台整理

## 必须先问

- system_manage 删除数据库、清空历史（删库类）
- pay 支付转账（动钱）
- file_write 覆盖生产文件
- uninstall 卸载程序
- registry_write 注册表写入
- adb_tap ADB 操作手机
- contract_push 推送通知
- tts 朗读消息

## 什么时候不打扰

- 23:00 到早上 7:00 深夜时段

## 什么算例外

- 契约式提醒到时：最高优先级
"""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="xj3_so_mx_")
        self._orig = proactive._standing_orders_path
        self.so_path = os.path.join(self._tmp, "standing_orders.md")
        proactive._standing_orders_path = lambda: self.so_path
        self.addCleanup(setattr, proactive, "_standing_orders_path",
                        self._orig)
        self.addCleanup(proactive._SO_CACHE.update,
                        {"mtime": None, "parsed": None, "valid": False})
        with open(self.so_path, "w", encoding="utf-8") as f:
            f.write(self.MATRIX_SO)
        proactive.load_standing_orders(force_reload=True)

    def test_matrix_require_ask_hits_all(self):
        """「必须先问」8 条逐格 require_ask=True（工具名直配+关键词双形态）。"""
        for item in ["system_manage 删除数据库", "pay 支付 100 元",
                     "file_write 覆盖生产配置", "uninstall 卸载某软件",
                     "registry_write 改注册表", "adb_tap 点手机屏幕",
                     "contract_push 推送通知", "tts 朗读消息"]:
            self.assertTrue(proactive.standing_orders_require_ask(item),
                            "必须先问漏判: %s" % item)

    def test_matrix_readonly_not_hit(self):
        """只读查询不命中「必须先问」。"""
        self.assertFalse(proactive.standing_orders_require_ask(
            "read_file 查资料"))

    def test_production_standing_orders_all_require_ask(self):
        """生产 agent_state/standing_orders.md 的「必须先问」段逐条
        require_ask=True（文件是活真源，老板可改——本锚防改坏）。"""
        import proactive as p2
        real = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "agent_state",
            "standing_orders.md")
        if not os.path.isfile(real):
            self.skipTest("生产 standing_orders.md 缺席")
        orig = proactive._standing_orders_path
        proactive._standing_orders_path = lambda: real
        try:
            so = proactive.load_standing_orders(force_reload=True)
            self.assertTrue(so["valid"])
            for item in so["sections"].get("必须先问", []):
                self.assertTrue(
                    p2.standing_orders_require_ask(item),
                    "生产条目 require_ask 漏判: %s" % item)
        finally:
            proactive._standing_orders_path = orig
            proactive.load_standing_orders(force_reload=True)

    def test_conflict_require_ask_wins(self):
        """矛盾兜底：同一工具同写两段 → 先问优先，allow=False。"""
        so = proactive.load_standing_orders()
        so["sections"]["可以自己干"].append(
            "system_manage 删除数据库、清空历史（删库类）")
        self.assertTrue(proactive.standing_orders_require_ask(
            "system_manage 删除数据库"))
        self.assertFalse(proactive.standing_orders_allow(
            "system_manage 删除数据库"))
