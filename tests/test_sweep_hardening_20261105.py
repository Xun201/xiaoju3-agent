# -*- coding: utf-8 -*-
"""2026-11-05「清空历史挂账」四件套离线锚（老板令）。

① install_gate 隔离区（F:\\归档）扫描语义——只监控、不参与版本互斥，
   但活动指向落隔离区必须 FAIL；
② build_apk 跑 gradle 的子进程带 errors="replace"（中文控制台解码噪音）；
③ mobile_app.js 版本注释指向单一事实源、前端三源逐字节一致；
④ test_build_tools 快照钩子真接线：路径绝对化 / venv 兜底 / 每日节流 /
   dashboard serve() 测试版分支调用 / spec hiddenimports 收录。

全部离线：不连 9077、不碰注册表、不启动 GUI、不写生产数据目录。
"""
import hashlib
import inspect
import os
import re
import tempfile
import unittest
from unittest import mock

import install_gate
import test_build_tools

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
Q = r"F:\归档"
Q_EXE = os.path.join(Q, "小橘3号旧版", "小橘3号-v1.0.4", "xiaoju3.exe")
P_EXE = r"F:\XUNandxiaoju3\xiaoju3.exe"

JS_SOURCES = (
    "mobile_app.js",
    os.path.join("android_app", "www", "mobile_app.js"),
    os.path.join("android_app", "android", "app", "src", "main",
                 "assets", "public", "mobile_app.js"),
)
GHOST_TOOLS = ("get_weather", "get_todo_list",
               "search_local_memory", "get_system_status")


def _point(path, version, quarantined=False):
    return {"path": path, "version": version,
            "sources": {"隔离区副本"} if quarantined else {"候选安装点"},
            "quarantined": quarantined}


class TestGateQuarantine(unittest.TestCase):
    """① 两个方向的回归都锁死：不能误红，也不能瞎。"""

    def test_quarantine_root_and_nested(self):
        self.assertTrue(install_gate.is_quarantined(Q))
        self.assertTrue(install_gate.is_quarantined(Q_EXE))
        self.assertTrue(install_gate.is_quarantined(os.path.dirname(Q_EXE)))

    def test_prod_and_lookalike_not_quarantined(self):
        self.assertFalse(install_gate.is_quarantined(P_EXE))
        self.assertFalse(install_gate.is_quarantined(r"F:\XUNandxiaoju3"))
        self.assertFalse(install_gate.is_quarantined(r"F:\归档2\xiaoju3.exe"))

    def test_case_insensitive(self):
        self.assertTrue(install_gate.is_quarantined(Q_EXE.lower()))
        self.assertTrue(install_gate.is_quarantined(Q_EXE.upper()))

    def test_quarantined_old_version_does_not_fail(self):
        points = {P_EXE.lower(): _point(P_EXE, "2.3.4"),
                  Q_EXE.lower(): _point(Q_EXE, "1.0.4", quarantined=True)}
        ok, reasons = install_gate.judge(
            points, {r"F:\XUNandxiaoju3"}, "2.3.4", [P_EXE])
        self.assertTrue(ok, reasons)

    def test_active_root_inside_quarantine_fails(self):
        points = {Q_EXE.lower(): _point(Q_EXE, "1.0.4")}
        ok, reasons = install_gate.judge(
            points, {os.path.dirname(Q_EXE)}, "2.3.4", [Q_EXE])
        self.assertFalse(ok)
        self.assertTrue(any("隔离区" in r for r in reasons), reasons)

    def test_plain_old_version_still_fails(self):
        points = {P_EXE.lower(): _point(P_EXE, "2.3.3")}
        ok, reasons = install_gate.judge(
            points, {r"F:\XUNandxiaoju3"}, "2.3.4", [])
        self.assertFalse(ok)
        self.assertTrue(any("非期望版本" in r for r in reasons), reasons)

    def test_legacy_points_without_flag_compatible(self):
        points = {P_EXE.lower(): {"path": P_EXE, "version": "2.3.4",
                                  "sources": set()}}
        ok, reasons = install_gate.judge(
            points, {r"F:\XUNandxiaoju3"}, "2.3.4", [])
        self.assertTrue(ok, reasons)

    def test_candidate_dirs_contains_archive(self):
        self.assertIn(Q, install_gate.CANDIDATE_DIRS)
        self.assertIn(Q, install_gate.QUARANTINE_DIRS)

    def test_scan_real_archive_marks_copies(self):
        """真实机器只读集成锚：归档副本一律带 quarantined 标记。"""
        if not os.path.isdir(Q):
            self.skipTest("本机无 F:\\归档")
        points, _roots, _running, _r, _l, _u = install_gate.scan()
        copies = [e for e in points.values()
                  if install_gate.is_quarantined(e["path"])]
        self.assertTrue(copies, "归档里应有可扫到的退役副本")
        for e in copies:
            self.assertIn("隔离区副本", e["sources"])
            self.assertTrue(e["quarantined"], e["path"])


class TestBuildApkDecoding(unittest.TestCase):
    """② gradle 中文解码噪音不得回归。"""

    def test_gradle_subprocess_has_errors_replace(self):
        import build_apk
        src = inspect.getsource(build_apk.do_build)
        self.assertIn("errors=\"replace\"", src)
        # 必须挂在 GRADLEW 那次 run 上，不是只改了别处的 Chrome 调用
        seg = src[src.find("GRADLEW"):]
        seg = seg[:seg.find("if r.returncode")]
        self.assertIn("errors=\"replace\"", seg)


class TestFrontVersionSource(unittest.TestCase):
    """③ 注释单一事实源 + 三源一致（APK 闸二/闸四依赖）。"""

    def test_three_sources_byte_identical(self):
        digests = []
        for rel in JS_SOURCES:
            with open(os.path.join(ROOT, rel), "rb") as f:
                digests.append(hashlib.sha256(f.read()).hexdigest())
        self.assertEqual(len(set(digests)), 1, dict(zip(JS_SOURCES, digests)))

    def test_comment_points_to_single_source_of_truth(self):
        # [批22 遗留修正 2026-11-05] 版本串写死 v2.3.4 在发版后即过时——
        # 改为动态对齐 xiaoju3.py 的 XIAOJU3_VERSION（PC/手机同版本口径），
        # 锚语义不变：三源版本字面量与单一事实源一致。
        with open(os.path.join(ROOT, "xiaoju3.py"), encoding="utf-8") as f:
            m = re.search(r'XIAOJU3_VERSION\s*=\s*"([^"]+)"', f.read())
        expected = "var APP_VERSION = 'Mobile v%s';" % m.group(1)
        for rel in JS_SOURCES:
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                src = f.read()
            self.assertIn("版本由 xiaoju3.py", src, rel)
            self.assertIn("单一事实源", src, rel)
            self.assertNotIn("v1.2.2.7", src, rel)
            self.assertIn(expected, src, rel)


class TestSnapshotHook(unittest.TestCase):
    """④ 接通 ≠ 摆设：路径、依赖兜底、节流、接线四层都要真生效。"""

    def test_paths_are_absolute(self):
        self.assertTrue(os.path.isabs(test_build_tools.SNAP_DIR))
        self.assertTrue(os.path.isabs(test_build_tools._WMARK))

    def test_missing_psycopg2_uses_venv_fallback(self):
        with mock.patch.object(test_build_tools, "psycopg2", None), \
             mock.patch.object(test_build_tools, "_snapshot_via_hindsight_venv",
                               return_value={"ok": True, "count": 7}) as m:
            r = test_build_tools.hindsight_snapshot("D:\\tmp_snap")
        self.assertEqual(r, {"ok": True, "count": 7})
        m.assert_called_once_with("D:\\tmp_snap")

    def test_venv_absent_reports_error_instead_of_crash(self):
        with mock.patch.object(test_build_tools, "HINDSIGHT_VENV_PY",
                               r"Z:\not-exist\python.exe"):
            r = test_build_tools._snapshot_via_hindsight_venv("D:\\tmp_snap")
        self.assertFalse(r["ok"])
        self.assertIn("venv", r["error"])

    def test_daily_watermark_throttles(self):
        with tempfile.TemporaryDirectory() as td:
            wmark = os.path.join(td, "agent_state", ".hs_snap_watermark")
            with mock.patch.object(test_build_tools, "_WMARK", wmark), \
                 mock.patch.object(test_build_tools, "hindsight_snapshot",
                                   return_value={"ok": True, "count": 3,
                                                 "path": "hs_x.json"}) as m:
                first = test_build_tools.lazy_daily_snapshot()
                second = test_build_tools.lazy_daily_snapshot()
            self.assertIsNotNone(first)
            self.assertIn("快照", first)
            self.assertIsNone(second, "同日第二次必须节流，不重复打快照")
            self.assertEqual(m.call_count, 1)
            with open(wmark, encoding="utf-8") as f:
                self.assertEqual(len(f.read().strip()), 10)

    def test_failed_snapshot_does_not_write_watermark(self):
        with tempfile.TemporaryDirectory() as td:
            wmark = os.path.join(td, ".hs_snap_watermark")
            with mock.patch.object(test_build_tools, "_WMARK", wmark), \
                 mock.patch.object(test_build_tools, "hindsight_snapshot",
                                   return_value={"ok": False, "error": "x"}):
                msg = test_build_tools.lazy_daily_snapshot()
            self.assertIsNotNone(msg)
            self.assertFalse(os.path.isfile(wmark),
                             "失败时不能写 watermark，否则当天再也不重试")

    def test_cli_snap_emits_json(self):
        """venv 子进程复用 CLI，输出必须是可解析的单行 JSON。"""
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(test_build_tools, "psycopg2", None), \
             mock.patch.object(test_build_tools, "_snapshot_via_hindsight_venv",
                               return_value={"ok": True, "count": 1}):
            src = inspect.getsource(test_build_tools)
            self.assertIn("json.dumps(hindsight_snapshot(snap_dir)", src)
            self.assertIn('"--dir"', src)

    def test_serve_wires_hook_under_test_build_guard(self):
        with open(os.path.join(ROOT, "xiaoju3_dashboard.py"),
                  encoding="utf-8") as f:
            src = f.read()
        self.assertIn("test_build_tools.lazy_daily_snapshot()", src)
        i = src.find("test_build_tools.lazy_daily_snapshot()")
        window = src[max(0, i - 700):i]
        self.assertIn("if paths.is_test_build():", window,
                      "快照钩子必须在测试版守卫内，正式版零行为变化")

    def test_spec_collects_module(self):
        with open(os.path.join(ROOT, "xiaoju3.spec"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("'test_build_tools'", src,
                      "冻结态延迟 import 未被静态分析收录会 ModuleNotFoundError")


if __name__ == "__main__":
    unittest.main()
