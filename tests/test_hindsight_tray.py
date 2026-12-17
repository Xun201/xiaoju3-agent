# -*- coding: utf-8 -*-
"""Hindsight 托盘单测（老板 2026-11-30 拍板：状态灯 + 一键启停 + 退出即停服）。

一律 mock：不真起服务、不真发信号、不改注册表。
覆盖：三色状态判定、用户停止旗标、隐藏启动必带 UTF-8、CTRL_BREAK 失败降级、
"--hindsight-tray" 角色分流。
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import hindsight_tray as ht


class StatusTests(unittest.TestCase):

    def test_green_when_healthy(self):
        with mock.patch.object(ht, "health_ok", return_value=True), \
                mock.patch.object(ht, "process_running", return_value=True):
            self.assertEqual(ht.detect_status(), "green")

    def test_red_when_process_without_health(self):
        with mock.patch.object(ht, "health_ok", return_value=False), \
                mock.patch.object(ht, "process_running", return_value=True):
            self.assertEqual(ht.detect_status(), "red")

    def test_gray_when_nothing(self):
        with mock.patch.object(ht, "health_ok", return_value=False), \
                mock.patch.object(ht, "process_running", return_value=False):
            self.assertEqual(ht.detect_status(), "gray")

    def test_status_text_present_for_all(self):
        for key in ("green", "red", "gray"):
            # 锚演进（2026-12-17）：v2 已把 _STATUS_TEXT 改名 _OVERALL_TEXT，
            # 旧锚没跟上（与本窗口置顶改动无关的既有失败），修正到现行名
            self.assertIn(key, ht._OVERALL_TEXT)


class StopFlagTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.flag = os.path.join(self.tmp.name, "stopped.flag")
        self._patch = mock.patch.object(ht, "STOP_FLAG", self.flag)
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        self.tmp.cleanup()

    def test_default_not_stopped(self):
        self.assertFalse(ht.user_stopped())

    def test_set_and_clear(self):
        ht._set_user_stopped(True)
        self.assertTrue(ht.user_stopped())
        ht._set_user_stopped(False)
        self.assertFalse(ht.user_stopped())


class StartServiceTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bat = os.path.join(self.tmp.name, "start.bat")
        with open(self.bat, "w", encoding="utf-8") as f:
            f.write("echo hi\n")
        self._patches = [
            mock.patch.object(ht, "BAT_PATH", self.bat),
            mock.patch.object(ht, "health_ok", return_value=False),
            mock.patch.object(ht, "process_running", return_value=False),
            mock.patch.object(ht.time, "sleep", return_value=None),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.tmp.cleanup()

    def test_already_healthy_does_not_spawn(self):
        with mock.patch.object(ht, "health_ok", return_value=True), \
                mock.patch.object(ht.subprocess, "Popen") as m_popen:
            ok, msg = ht.start_service()
        self.assertTrue(ok)
        m_popen.assert_not_called()

    def test_red_state_refuses_start(self):
        with mock.patch.object(ht, "process_running", return_value=True), \
                mock.patch.object(ht.subprocess, "Popen") as m_popen:
            ok, msg = ht.start_service()
        self.assertFalse(ok)
        self.assertIn("先点停止", msg)
        m_popen.assert_not_called()

    def test_spawn_is_hidden_and_utf8(self):
        """两件事都得有：不弹黑框（CREATE_NO_WINDOW）、子进程 UTF-8。"""
        fake_proc = mock.Mock()
        fake_proc.poll.return_value = 0
        with mock.patch.object(ht.subprocess, "Popen",
                               return_value=fake_proc) as m_popen:
            ok, msg = ht.start_service(wait_seconds=0.1)
        kwargs = m_popen.call_args.kwargs
        flags = kwargs["creationflags"]
        self.assertTrue(flags & ht.CREATE_NO_WINDOW)
        self.assertTrue(flags & ht.CREATE_NEW_PROCESS_GROUP)
        self.assertEqual(kwargs["env"]["PYTHONIOENCODING"], "utf-8")
        self.assertFalse(ok)      # 进程退出且健康没起来 → 如实报失败
        self.assertIn("启动脚本退出了", msg)

    def test_missing_bat_reports_clearly(self):
        with mock.patch.object(ht, "BAT_PATH", self.bat + ".nope"):
            ok, msg = ht.start_service()
        self.assertFalse(ok)
        self.assertIn("启动脚本不存在", msg)


class StopServiceTests(unittest.TestCase):

    def test_nothing_running_is_ok(self):
        with mock.patch.object(ht, "health_ok", return_value=False), \
                mock.patch.object(ht, "process_running", return_value=False):
            ok, msg = ht.stop_service()
        self.assertTrue(ok)
        self.assertIn("本来就没在跑", msg)

    def test_ctrl_break_failure_returns_false(self):
        with mock.patch.object(ht.ctypes.windll.kernel32, "FreeConsole",
                               side_effect=Exception("no console"), create=True), \
                mock.patch.object(ht.ctypes.windll.kernel32, "AttachConsole",
                                  return_value=0, create=True) as m_attach:
            self.assertFalse(ht._send_ctrl_break(1234))
        m_attach.assert_called_once()


class LauncherRoleTests(unittest.TestCase):
    """--hindsight-tray 必须是同一个 exe 的另一个角色（机箱原则）。"""

    def test_flag_parsed(self):
        import xiaoju3_launcher as L
        args = L.parse_args(["--hindsight-tray"])
        self.assertTrue(args.hindsight_tray)

    def test_flag_dispatches_to_tray(self):
        import xiaoju3_launcher as L
        with mock.patch.object(ht, "main", return_value=0) as m_tray, \
                mock.patch.object(L, "build_launch_plan") as m_plan:
            rc = L.main(["--hindsight-tray"])
        self.assertEqual(rc, 0)
        m_tray.assert_called_once()
        m_plan.assert_not_called()      # 托盘角色不开主程序

    def test_installer_registers_tray_autostart(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        iss = open(os.path.join(root, "xiaoju3.iss"), encoding="utf-8").read()
        self.assertIn('ValueName: "Hindsight"', iss)
        self.assertIn("--hindsight-tray", iss)

    def test_spec_ships_tray_module(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec = open(os.path.join(root, "xiaoju3.spec"), encoding="utf-8").read()
        self.assertIn("'hindsight_tray'", spec)


if __name__ == "__main__":
    unittest.main()
