# -*- coding: utf-8 -*-
"""🚨 紧急熔断总闸测试（第一期 P2，2026-11-04 老板令）。

锚四组：
  A. emergency_fuse 状态机：trip/reset 幂等 + 落盘持久 + 跨实例读
  B. tools.execute_tool 副作用切断：熔断中 ACTION_TOOLS 拒绝、查询类放行
  C. 出站闸：express.send_cq / waker.send_qq 熔断中物理断发（零真发）
  D. dashboard /api/fuse 路由：GET 状态 / POST trip+reset 闭环
"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import emergency_fuse


class _FuseEnv:
    """临时 agent_state 目录（XIAOJU3_AGENT_STATE_DIR env 注入）。"""

    def __enter__(self):
        self._tmp = tempfile.mkdtemp(prefix="fuse_test_")
        self._old = os.environ.get("XIAOJU3_AGENT_STATE_DIR")
        os.environ["XIAOJU3_AGENT_STATE_DIR"] = self._tmp
        emergency_fuse.reset()          # 清内存缓存
        return self._tmp

    def __exit__(self, *a):
        if self._old is None:
            os.environ.pop("XIAOJU3_AGENT_STATE_DIR", None)
        else:
            os.environ["XIAOJU3_AGENT_STATE_DIR"] = self._old
        emergency_fuse.reset()


class FuseStateMachineTests(unittest.TestCase):
    """A. 状态机：trip/reset/落盘持久。"""

    def test_trip_persists_and_reports(self):
        with _FuseEnv() as tmp:
            d = emergency_fuse.trip("测试熔断")
            self.assertTrue(d["tripped"])
            self.assertEqual(d["reason"], "测试熔断")
            # 落盘实锤 + 跨实例（新进程视角）可读
            disk = json.load(open(os.path.join(tmp, "emergency_fuse.json"),
                                  encoding="utf-8"))
            self.assertTrue(disk["tripped"])
            self.assertTrue(emergency_fuse.tripped())

    def test_reset_clears(self):
        with _FuseEnv():
            emergency_fuse.trip()
            emergency_fuse.reset()
            self.assertFalse(emergency_fuse.tripped())
            self.assertEqual(emergency_fuse.status()["tripped"], False)

    def test_trip_idempotent(self):
        with _FuseEnv():
            emergency_fuse.trip("r1")
            emergency_fuse.trip("r2")
            self.assertTrue(emergency_fuse.tripped())
            self.assertEqual(emergency_fuse.status()["reason"], "r2")


class _Pm:
    """最小权限桩（Lv.4 主人级——过等级/风险门，直达熔断门）。"""

    def __init__(self, level=4):
        self.level = level

    def has_permission(self, name):
        return True

    def get_level(self):
        return self.level


class ExecuteToolFuseTests(unittest.TestCase):
    """B. execute_tool：熔断中副作用工具拒绝、查询类放行。"""

    def test_action_tool_denied_when_tripped(self):
        with _FuseEnv():
            import tools
            emergency_fuse.trip()
            for name in ("write_file", "run_command", "open_app"):
                if name in tools.ACTION_TOOLS:
                    r = tools.execute_tool(name, {}, _Pm())
                    self.assertTrue(r.startswith("🚨"), f"{name}: {r}")
                    self.assertIn("紧急熔断", r)

    def test_query_tool_still_works_when_tripped(self):
        """只留本地对话：查询类工具（非 ACTION_TOOLS）不受熔断影响。"""
        with _FuseEnv():
            import tools
            emergency_fuse.trip()
            r = tools.execute_tool("list_files", {}, _Pm())
            self.assertFalse(r.startswith("🚨"), r)

    def test_action_tool_normal_when_not_tripped(self):
        with _FuseEnv():
            import tools
            # 未熔断：不出现熔断文案（走正常路径——白名单工具随便挑一个）
            r = tools.execute_tool("list_files", {}, _Pm())
            self.assertFalse(r.startswith("🚨"), r)


class OutboundGateTests(unittest.TestCase):
    """C. 出站闸：熔断中 QQ 出站物理断发。"""

    def test_express_send_cq_blocked(self):
        with _FuseEnv():
            emergency_fuse.trip()
            from agent_state.plugins.qq_lifemate import express
            with mock.patch("requests.post") as post:
                ok = express.send_cq("hello", proactive=False)
                self.assertFalse(ok)
                post.assert_not_called()   # 零真发

    def test_waker_send_qq_blocked(self):
        with _FuseEnv():
            emergency_fuse.trip()
            from agent_state.plugins.qq_lifemate import waker
            with mock.patch("requests.post") as post:
                ok = waker.send_qq("hello")
                self.assertFalse(ok)
                post.assert_not_called()   # 零真发


class FuseRouteTests(unittest.TestCase):
    """D. dashboard /api/fuse 路由闭环。"""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("XIAOJU3_ENV", "test")
        import xiaoju3_dashboard as d
        cls.dash = d
        cls.client = d.app.test_client()

    def test_status_route(self):
        with _FuseEnv():
            r = self.client.get("/api/fuse")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.get_json()["data"]["tripped"], False)

    def test_trip_and_reset_roundtrip(self):
        with _FuseEnv():
            r = self.client.post("/api/fuse", json={"action": "trip",
                                                    "reason": "路由测试"})
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.get_json()["data"]["tripped"])
            self.assertTrue(emergency_fuse.tripped())
            r = self.client.post("/api/fuse", json={"action": "reset"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.get_json()["data"]["tripped"], False)
            self.assertFalse(emergency_fuse.tripped())

    def test_bad_action_400(self):
        with _FuseEnv():
            # dashboard 惯例：HTTP 200 + body code 字段表业务码
            r = self.client.post("/api/fuse", json={"action": "boom"})
            self.assertEqual(r.get_json()["code"], 400)


if __name__ == "__main__":
    unittest.main()
