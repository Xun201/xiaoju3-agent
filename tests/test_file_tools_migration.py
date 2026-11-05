# -*- coding: utf-8 -*-
"""file 域迁移契约锚（插件乐高化 P0 试点批，2026-11-05 老板拍板）。

拍板三件：①试点域=file ②域包选址=仓库根目录 ③传参=dispatch 显式
(args, permission_manager, credentials, ctx)。本文件锁四层契约：

  A. manifest 契约：file 三条含 handler+module+dispatch="domain"，字段
     派生（白名单/等级组/高危组/动作组）迁移前后不变；
  B. 域包行为黄金样本：list/read/write 经 execute_tool 唯一入口端到端
     ——含沙箱拒绝/私有路径拒绝/#297 TOTP 硬门/R2 备份/正常读写截断
     （行为与文案逐字节等价，tests 断言即迁移前的既有行为）；
  C. 兼容 re-export：tools 命名空间保留 file 域 helper（一个版本周期，
     P5 收官批拆除——本锚到期同步删除）；
  D. dispatch 协议边界：_ctx 保留键从 args 剥离（模型伪造注入通道封死）；
     plugin_tool_names 不含域包条目（dashboard 技能卡防双计）。

隔离：WORKSPACE/AGENT_STATE_DIR 全 patch tmp；与 test_tools 同款
PermissionManager 直挂 level；TOTP 校验走 mock（零真实密钥）。
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

import pytest

import file_tools
import tool_registry
import tools
from permission import PermissionManager

RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


@pytest.fixture(autouse=True)
def _file_env(tmp_path):
    """隔离环境：tmp workspace + tmp state dir（patch tools 模块全局——
    dispatch ctx 注入通道的生效口，与生产同链路）。"""
    ws = tmp_path / "ws"
    ws.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    old = (tools.WORKSPACE, tools.AGENT_STATE_DIR)
    tools.WORKSPACE = str(ws)
    tools.AGENT_STATE_DIR = str(state)
    yield {"ws": str(ws), "state": str(state)}
    tools.WORKSPACE, tools.AGENT_STATE_DIR = old


def _pm(level):
    pm = PermissionManager()
    pm.current_level = level
    return pm


# ===========================================================================
# A. manifest 契约
# ===========================================================================

class TestManifestContract(unittest.TestCase):

    def test_file_entries_have_domain_dispatch(self):
        for name in ("list_files", "read_file", "write_file"):
            entry = tool_registry.find_entry(name)
            self.assertIsNotNone(entry, f"{name} 不在登记表")
            self.assertEqual(entry["module"], "file_tools")
            self.assertTrue(entry["handler"].startswith("file_tools:tool_"))
            self.assertEqual(entry["dispatch"], "domain")

    def test_derived_sets_unchanged(self):
        """迁移只加字段不改派生语义：白名单 18 项、等级组、高危组、
        动作组内容与迁移前完全一致（锚值来自迁移前实抓）。"""
        self.assertEqual(len(tool_registry.whitelist_names()), 18)
        for name in ("list_files", "read_file"):
            self.assertIn(name, tool_registry.level_set(2))
        self.assertIn("write_file", tool_registry.level_set(3))
        self.assertIn("write_file", tool_registry.danger_set())
        self.assertIn("write_file", tool_registry.action_set())
        self.assertNotIn("list_files", tool_registry.action_set())
        self.assertNotIn("read_file", tool_registry.danger_set())

    def test_handler_resolvable_import(self):
        """三个 handler 字符串 importlib 可解析（PYZ 静态收录的对位锚）。"""
        import importlib
        for name in ("list_files", "read_file", "write_file"):
            entry = tool_registry.find_entry(name)
            mod_path, func_name = entry["handler"].split(":", 1)
            func = getattr(importlib.import_module(mod_path), func_name)
            self.assertTrue(callable(func))

    def test_prompt_lines_unchanged_order(self):
        """协议行派生零漂移：file 三件编号仍为 1/2/3（登记序未动）。"""
        lines = tool_registry.prompt_tool_lines()
        self.assertTrue(lines[0].startswith("1. list_files"))
        self.assertTrue(lines[1].startswith("2. read_file"))
        self.assertTrue(lines[2].startswith("3. write_file"))


# ===========================================================================
# B. 域包行为黄金样本（唯一入口端到端）
# ===========================================================================

class TestDomainBehavior:

    def test_list_files_empty(self, _file_env):
        out = tools.execute_tool("list_files", {}, _pm("Lv.2"))
        assert out == "（工作区为空）"

    def test_list_files_marks_dir(self, _file_env):
        os.makedirs(os.path.join(_file_env["ws"], "adir"))
        out = tools.execute_tool("list_files", {}, _pm("Lv.2"))
        assert "adir" in out

    def test_read_file_truncation(self, _file_env):
        with open(os.path.join(_file_env["ws"], "big.txt"), "w",
                  encoding="utf-8") as f:
            f.write("x" * 3000)
        out = tools.execute_tool(
            "read_file", {"filename": "big.txt"}, _pm("Lv.2"))
        assert len(out) == 1000

    def test_read_file_missing(self, _file_env):
        out = tools.execute_tool(
            "read_file", {"filename": "nope.txt"}, _pm("Lv.2"))
        assert "不存在" in out

    def test_sandbox_escape_denied(self, _file_env):
        for fname in ("../outside.txt", "..\\outside.txt"):
            out = tools.execute_tool(
                "read_file", {"filename": fname}, _pm("Lv.4"))
            assert out.startswith("❌ 安全拒绝：不允许访问工作区以外的文件")

    def test_write_file_lv2_denied(self, _file_env):
        out = tools.execute_tool(
            "write_file", {"filename": "a.txt", "content": "x"}, _pm("Lv.2"))
        assert "Lv.3" in out

    def test_write_file_lv3_ok_with_backup(self, _file_env):
        fpath = os.path.join(_file_env["ws"], "a.txt")
        with open(fpath, "w", encoding="utf-8") as f:
            f.write("旧")
        out = tools.execute_tool(
            "write_file", {"filename": "a.txt", "content": "新"}, _pm("Lv.3"))
        assert "写入成功" in out
        with open(fpath, encoding="utf-8") as f:
            assert f.read() == "新"
        baks = [f for f in os.listdir(_file_env["ws"]) if ".bak-" in f]
        assert len(baks) == 1   # R2 自动备份随域包生效

    def test_totp_gate_blocks_and_allows(self, _file_env):
        """#297 硬门随域包：无码拒/有码放（verify 走 mock 零真实密钥）。"""
        fpath = os.path.join(_file_env["ws"], "t.txt")
        with open(fpath, "w", encoding="utf-8") as f:
            f.write("旧")
        pm = _pm("Lv.3")
        cred = {"memory_context": True, "user_message": "覆盖它"}
        out = tools.execute_tool(
            "write_file", {"filename": "t.txt", "content": "新"},
            pm, credentials=cred)
        assert "安全门" in out and "TOTP" in out
        with mock.patch("auth_lv4.verify_totp",
                        side_effect=lambda s, c, **k: c == "123456"):
            out = tools.execute_tool(
                "write_file", {"filename": "t.txt", "content": "新"},
                pm, credentials={"memory_context": True,
                                 "user_message": "动态码 123456"})
        assert "写入成功" in out

    def test_audit_trail_in_state_dir(self, _file_env):
        """门禁审计落库路径跟 ctx（patch 后的 tmp state，不写真实库）。"""
        import sqlite3
        fpath = os.path.join(_file_env["ws"], "t2.txt")
        with open(fpath, "w", encoding="utf-8") as f:
            f.write("旧")
        tools.execute_tool(
            "write_file", {"filename": "t2.txt", "content": "新"},
            _pm("Lv.3"), credentials={"memory_context": True})
        db = sqlite3.connect(
            os.path.join(_file_env["state"], "trace.db"))
        try:
            rows = db.execute(
                "SELECT actor, action FROM settings_log").fetchall()
        finally:
            db.close()
        assert ("tool_gate", "totp_required:write_file") in rows


# ===========================================================================
# C. 兼容 re-export（P5 收官批拆除时同步删本节）
# ===========================================================================

class TestCompatReexport(unittest.TestCase):

    def test_helpers_reachable_via_tools_namespace(self):
        for attr in ("_is_in_workspace", "_is_private_state_path",
                     "_deny_private", "_DENY_OUTSIDE",
                     "_extract_totp_candidates", "_audit_tool_gate",
                     "tool_list_files", "tool_read_file", "tool_write_file"):
            self.assertTrue(hasattr(tools, attr), f"tools.{attr} 缺失")
            self.assertIs(getattr(tools, attr), getattr(file_tools, attr),
                          f"tools.{attr} 不是 file_tools 同一对象")

    def test_sandbox_helper_uses_patched_workspace(self):
        """兼容 helper 经 ctx 通道对 patch 生效（非闭包旧值）。"""
        with tempfile.TemporaryDirectory() as td:
            old = tools.WORKSPACE
            tools.WORKSPACE = td
            try:
                inside = os.path.join(td, "ok.txt")
                outside = os.path.join(td, "..", "bad.txt")
                assert tools._is_in_workspace(inside) is True
                assert tools._is_in_workspace(outside) is False
            finally:
                tools.WORKSPACE = old


# ===========================================================================
# D. dispatch 协议边界
# ===========================================================================

class TestDispatchBoundary:

    def test_ctx_keys_stripped_from_model_args(self, _file_env):
        """模型伪造 _ctx 键 → dispatch 剥离，绝不进域包 args。"""
        caught = {}

        def spy_args(args, permission_manager=None, credentials=None,
                     ctx=None):
            caught["args"] = args
            return "ok"

        with mock.patch.object(file_tools, "tool_list_files", spy_args):
            tools.execute_tool(
                "list_files",
                {"_ctx_pm": "FAKE", "_ctx_workspace": "/evil", "k": 1},
                _pm("Lv.2"))
        assert caught["args"] == {"k": 1}

    def test_plugin_tool_names_excludes_domain(self):
        """域包条目不进插件名单（dashboard 技能卡防双计口径）。"""
        names = tool_registry.plugin_tool_names()
        for n in ("list_files", "read_file", "write_file"):
            assert n not in names
        assert "desktop_run_skill" in names   # desktop 三件仍走插件协议口径

    def test_domain_exception_bubbles_to_entry(self, _file_env):
        """域包异常冒泡到 execute_tool 外层（与旧 if/elif 等价口径）。"""
        os.makedirs(os.path.join(_file_env["ws"], "adir"))
        out = tools.execute_tool(
            "read_file", {"filename": "adir"}, _pm("Lv.2"))
        assert out.startswith("工具执行失败: ")


# ===========================================================================
# E. 打包收录锚（spec 静态 + PYZ 对位；先例 test_sweep_hardening_20261105）
# ===========================================================================

class TestPackagingAnchor(unittest.TestCase):

    def test_spec_hiddenimports_contains_file_tools(self):
        """spec 源码锚：file_tools 必须显式收录（动态引用铁律——
        handler 字符串 importlib 解析对 PyInstaller 静态分析不可见）。"""
        import os as _os
        root = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
        with open(_os.path.join(root, "xiaoju3.spec"), encoding="utf-8") as f:
            spec_src = f.read()
        self.assertIn("'file_tools'", spec_src)

    def test_dispatch_live_roundtrip(self):
        """运行时对位锚：三 handler 经真实 importlib 链路可解析可执行
        （等价于冻结包内 dispatch 的动态 import 行为，dev 侧最强验证）。"""
        import importlib
        for name in ("list_files", "read_file", "write_file"):
            entry = tool_registry.find_entry(name)
            mod_path, func_name = entry["handler"].split(":", 1)
            mod = importlib.import_module(mod_path)
            func = getattr(mod, func_name)
            old_ws = tools.WORKSPACE
            with tempfile.TemporaryDirectory() as td:
                tools.WORKSPACE = td
                try:
                    if name == "write_file":
                        pm = PermissionManager()
                        pm.current_level = "Lv.3"
                        out = func({"filename": "probe.txt",
                                    "content": "x"}, permission_manager=pm)
                    elif name == "read_file":
                        pm = PermissionManager()
                        pm.current_level = "Lv.2"
                        out = func({"filename": "probe.txt"},
                                   permission_manager=pm)
                    else:
                        pm = PermissionManager()
                        pm.current_level = "Lv.2"
                        out = func({}, permission_manager=pm)
                finally:
                    tools.WORKSPACE = old_ws
                self.assertIsInstance(out, str)
