# -*- coding: utf-8 -*-
"""v2.3.4 托盘退出「植物人」热修锚（2026-11-05 19:20 真机实锤）。

事故链（三份 live 日志 + 源码双证）：
  POST /api/desktop/quit → 202 成功、flag 落 agent_state/ 且至今残留
  → desktop 监督线程读到「launcher 已终止」打印全退
  → _request_window_close 取 state["window"] 恒 None（空转）
  → 主窗不关 / finally 不跑 / 12 个 WebView2 全留 → 植物人。

本文件锁死四件事：
  ① flag 路径与 dashboard 同源 + 60s 时效（防陈旧残留误杀下次启动）；
  ② state 里必须有 window 句柄、共享 quit_state、注入硬兜底；
  ③ 关窗失败/窗口仍在 → 必达强退（绝不静默 pass）；
  ④ launcher 看门狗强杀带三重防误杀校验（不误伤 explorer 等）。
"""
import os
import sys
import time
import types
import unittest
from unittest import mock

import desktop_launcher as dl
import xiaoju3_launcher as lau

SRC_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(SRC_ROOT, name), encoding="utf-8") as f:
        return f.read()


class QuitFlagPathTests(unittest.TestCase):
    """根因②：flag 路径漂移 + 陈旧残留。"""

    def test_paths_prefer_agent_state_dir_single_source(self):
        import xiaoju3
        paths = dl._quit_flag_paths()
        primary = os.path.join(xiaoju3.AGENT_STATE_DIR,
                               ".desktop_quit_requested")
        self.assertIn(primary, paths)
        self.assertEqual(paths[0], primary)
        self.assertIn(dl._DESKTOP_QUIT_FLAG, paths)   # 旧路径兼容兜底

    def test_fresh_flag_consumed_and_removed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, ".desktop_quit_requested")
            with open(p, "w", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S"))
            with mock.patch.object(dl, "_quit_flag_paths", return_value=[p]):
                self.assertTrue(dl._consume_quit_flag())
            self.assertFalse(os.path.isfile(p), "一次性信号必须被清掉")

    def test_stale_flag_ignored_but_cleaned(self):
        """60s 时效：上次退出残留的 flag 不能让下次启动立刻自杀。"""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, ".desktop_quit_requested")
            with open(p, "w", encoding="utf-8") as f:
                f.write("stale")
            old = time.time() - 300
            os.utime(p, (old, old))
            with mock.patch.object(dl, "_quit_flag_paths", return_value=[p]):
                self.assertFalse(dl._consume_quit_flag())
            self.assertFalse(os.path.isfile(p), "陈旧 flag 也要清理")

    def test_missing_flag_is_false(self):
        with mock.patch.object(dl, "_quit_flag_paths",
                               return_value=["/definitely/not/here"]):
            self.assertFalse(dl._consume_quit_flag())


class WindowCloseHardFallbackTests(unittest.TestCase):
    """根因①：空转 + 静默吞异常 + 无兜底。"""

    def test_destroy_called_when_window_present(self):
        calls = []

        class FakeWindow:
            def destroy(self):
                calls.append(1)

        state = {"window": FakeWindow()}
        with mock.patch.object(dl, "_window_still_alive", return_value=False):
            dl._request_window_close(state, grace=0)
        self.assertEqual(calls, [1])

    def test_no_window_forces_exit_when_still_alive(self):
        forced = []
        state = {"_force_exit": lambda: forced.append(1)}
        with mock.patch.object(dl, "_window_still_alive", return_value=True):
            dl._request_window_close(state, grace=0)
        self.assertEqual(forced, [1], "拿不到 window 也必须强退，不许空转")

    def test_destroy_exception_still_forces_exit(self):
        """destroy 抛异常（WinForms Invoke 失败）→ 绝不静默吞掉，仍必达强退。"""
        forced = []

        class BrokenWindow:
            def destroy(self):
                raise RuntimeError("WinForms Invoke failed")

        state = {"window": BrokenWindow(),
                 "_force_exit": lambda: forced.append(1)}
        with mock.patch.object(dl, "_window_still_alive", return_value=True):
            dl._request_window_close(state, grace=0)
        self.assertEqual(forced, [1])

    def test_no_force_injected_is_safe_for_tests(self):
        """测试/非托管态未注入回调：不得抛异常、更不得 os._exit 杀 pytest。"""
        with mock.patch.object(dl, "_window_still_alive", return_value=True):
            dl._request_window_close({"window": None}, grace=0)

    def test_window_already_closed_does_not_force(self):
        forced = []
        state = {"_force_exit": lambda: forced.append(1)}
        with mock.patch.object(dl, "_window_still_alive", return_value=False):
            dl._request_window_close(state, grace=0)
        self.assertEqual(forced, [], "软通道成功时不该强退，留给 finally 清理链")

    def test_full_exit_writes_shared_quit_state(self):
        """旧代码写 backend_state、finally 读另一个 quit_state → 全退永不生效。"""
        qs = {"quitting": None}
        state = {"quit_state": qs}
        with mock.patch.object(dl, "_request_window_close") as rc:
            dl._full_exit_from_supervisor(state, lambda m: None, "单测")
        self.assertEqual(state["quitting"], "full_exit")
        self.assertEqual(qs["quitting"], "full_exit")
        rc.assert_called_once()


class HardKillGuardTests(unittest.TestCase):
    """老板方向 4：强杀进程树，但三重校验防误杀。"""

    class FakeProc:
        def __init__(self, pid, name, exe, parent=None, children=None):
            self.pid = pid
            self._name = name
            self._exe = exe
            self._parent = parent
            self._children = children or []
            self.killed = False

        def parent(self):
            return self._parent

        def name(self):
            return self._name

        def exe(self):
            return self._exe

        def children(self, recursive=True):
            return self._children

        def is_running(self):
            return True

        def kill(self):
            self.killed = True

    def _run_kill(self, parent, me):
        fake = types.SimpleNamespace(Process=lambda: me)
        with mock.patch.dict(sys.modules, {"psutil": fake}):
            return lau._hard_kill_desktop_tree(lambda m: None)

    def test_rejects_foreign_parent(self):
        exe = r"F:\XUNandxiaoju3\xiaoju3.exe"
        parent = self.FakeProc(1, "explorer.exe", r"C:\Windows\explorer.exe")
        me = self.FakeProc(2, "xiaoju3.exe", exe, parent=parent)
        self.assertFalse(self._run_kill(parent, me))
        self.assertFalse(parent.killed, "绝不能误杀 explorer")

    def test_rejects_exe_mismatch(self):
        parent = self.FakeProc(1, "xiaoju3.exe", r"D:\other\xiaoju3.exe")
        me = self.FakeProc(2, "xiaoju3.exe", r"F:\XUNandxiaoju3\xiaoju3.exe",
                           parent=parent)
        self.assertFalse(self._run_kill(parent, me))
        self.assertFalse(parent.killed)

    def test_kills_matching_desktop_tree_excluding_self(self):
        exe = r"F:\XUNandxiaoju3\xiaoju3.exe"
        webview = self.FakeProc(3, "msedgewebview2.exe", "")
        me = self.FakeProc(2, "xiaoju3.exe", exe)
        parent = self.FakeProc(1, "xiaoju3.exe", exe,
                               children=[me, webview])
        me._parent = parent
        self.assertTrue(self._run_kill(parent, me))
        self.assertTrue(parent.killed)
        self.assertTrue(webview.killed, "12 个 WebView2 必须随树清掉")
        self.assertFalse(me.killed, "排除自身 PID")


class WiringSourceAnchors(unittest.TestCase):
    """接线锚：防有人把关键注入又删回去。"""

    def test_main_injects_window_and_force_exit(self):
        src = _read("desktop_launcher.py")
        self.assertIn('"quit_state": quit_state', src)
        self.assertIn('"_force_exit": _hard_exit', src)
        self.assertIn('backend_state["window"] = window', src)

    def test_supervisor_uses_shared_full_exit_both_branches(self):
        src = _read("desktop_launcher.py")
        self.assertEqual(src.count("_full_exit_from_supervisor("), 3)
        self.assertIn("if _consume_quit_flag(out):", src)
        self.assertNotIn("os.path.isfile(_DESKTOP_QUIT_FLAG)", src)

    def test_no_silent_pass_in_close(self):
        src = _read("desktop_launcher.py")
        body = src[src.index("def _request_window_close("):
                   src.index("def _full_exit_from_supervisor(")]
        self.assertNotIn("except Exception:\n            pass", body)
        self.assertIn("t.join(timeout=1.5)", body)

    def test_tray_quit_keeps_stop_and_starts_watchdog(self):
        src = _read("xiaoju3_launcher.py")
        start = src.index("def _tray_quit(self):")
        end = src.index("def poll_children(self):")
        body = src[start:end]
        self.assertIn("self._stop = True", body)
        self.assertIn("self._start_exit_watchdog()", body)

    def test_watchdog_is_non_daemon(self):
        """daemon 线程会随解释器退出被砍 = 没有兜底。"""
        src = _read("xiaoju3_launcher.py")
        start = src.index("def _start_exit_watchdog(self")
        end = src.index("# ==================== 终止", start)
        self.assertIn("daemon=False", src[start:end])


if __name__ == "__main__":
    unittest.main()
