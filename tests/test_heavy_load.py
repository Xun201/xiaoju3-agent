# -*- coding: utf-8 -*-
"""四合一重负载闸单测（老板 2026-11-30 拍板：OR 逻辑，中其一即卸+禁拉）。

锚点口径：
- 四条判定各自独立钉死（内存>=80% / 显存<=2GB / 全屏 / 白名单）；
- 合并是 OR：任一命中即 blocked，原因按固定顺序拼接；
- fail-open：显存/全屏/白名单/内存读不到一律视为未触发；
- 边界：显存"等于 2GB"要触发（<=），内存"等于 80%"要触发（>=）；
- 最大化窗口必须排除（实测 -7px 坑）；白名单子串匹配。
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import heavy_load


class RamJudgeTests(unittest.TestCase):

    def test_at_or_above_ceiling_triggers(self):
        self.assertTrue(heavy_load.judge_ram(80, 80))
        self.assertTrue(heavy_load.judge_ram(95.5, 80))

    def test_below_ceiling_does_not(self):
        self.assertFalse(heavy_load.judge_ram(79.9, 80))
        self.assertFalse(heavy_load.judge_ram(10, 80))

    def test_unknown_is_fail_open(self):
        self.assertFalse(heavy_load.judge_ram(None, 80))


class VramJudgeTests(unittest.TestCase):

    def test_equal_to_floor_triggers(self):
        """老板口径是 <= 2GB 触发，等于也要算。"""
        self.assertTrue(heavy_load.judge_vram_free(2.0, 2.0))

    def test_below_floor_triggers(self):
        self.assertTrue(heavy_load.judge_vram_free(0.4, 2.0))

    def test_above_floor_does_not(self):
        self.assertFalse(heavy_load.judge_vram_free(2.01, 2.0))
        self.assertFalse(heavy_load.judge_vram_free(6.0, 2.0))

    def test_unknown_is_fail_open(self):
        self.assertFalse(heavy_load.judge_vram_free(None, 2.0))


class FullscreenJudgeTests(unittest.TestCase):
    MON = (0, 0, 1920, 1080)

    def test_exact_cover(self):
        self.assertTrue(heavy_load.judge_fullscreen_rect(self.MON, self.MON))

    def test_taskbar_visible_is_not(self):
        self.assertFalse(heavy_load.judge_fullscreen_rect(
            (0, 0, 1920, 1040), self.MON))

    def test_half_screen_is_not(self):
        self.assertFalse(heavy_load.judge_fullscreen_rect(
            (960, 0, 2880, 1080), self.MON))

    def test_empty_inputs_safe(self):
        self.assertFalse(heavy_load.judge_fullscreen_rect(None, self.MON))


class WhitelistJudgeTests(unittest.TestCase):

    def test_substring_match_case_insensitive(self):
        hits = heavy_load.judge_whitelist(
            ["dnplayer.exe", "chrome.exe"], ["DNPlayer"])
        self.assertEqual(hits, ["dnplayer.exe"])

    def test_empty_whitelist_no_hit(self):
        self.assertEqual(
            heavy_load.judge_whitelist(["dnplayer.exe"], []), [])

    def test_blank_entries_ignored(self):
        self.assertEqual(
            heavy_load.judge_whitelist(["a.exe"], ["", "  "]), [])


class CombineTests(unittest.TestCase):

    def test_all_clear(self):
        blocked, reasons, hard = heavy_load.judge(
            ram_pct=50, vram_free_gb=6.0, fullscreen=False, whitelist_hits=[])
        self.assertFalse(blocked)
        self.assertEqual(reasons, [])
        self.assertFalse(hard)

    def test_ram_alone_triggers_and_marks_hard(self):
        blocked, reasons, hard = heavy_load.judge(
            ram_pct=85, vram_free_gb=6.0)
        self.assertTrue(blocked)
        self.assertTrue(hard)
        self.assertTrue(reasons[0].startswith("内存"))

    def test_vram_alone_triggers_not_hard(self):
        blocked, reasons, hard = heavy_load.judge(
            ram_pct=40, vram_free_gb=1.0)
        self.assertTrue(blocked)
        self.assertFalse(hard)
        self.assertIn("可用显存", reasons[0])

    def test_fullscreen_alone_triggers(self):
        blocked, reasons, _ = heavy_load.judge(
            ram_pct=40, vram_free_gb=6.0, fullscreen=True)
        self.assertTrue(blocked)
        self.assertIn("前台全屏", reasons)

    def test_whitelist_alone_triggers(self):
        blocked, reasons, _ = heavy_load.judge(
            ram_pct=40, vram_free_gb=6.0, whitelist_hits=["dnplayer.exe"])
        self.assertTrue(blocked)
        self.assertIn("白名单", reasons[0])

    def test_all_four_join_in_fixed_order(self):
        blocked, reasons, _ = heavy_load.judge(
            ram_pct=90, vram_free_gb=0.5, fullscreen=True,
            whitelist_hits=["a.exe"])
        self.assertTrue(blocked)
        self.assertEqual(len(reasons), 4)
        self.assertTrue(reasons[0].startswith("内存"))
        self.assertIn("可用显存", reasons[1])
        self.assertIn("前台全屏", reasons[2])
        self.assertIn("白名单", reasons[3])

    def test_unknown_probes_are_fail_open(self):
        blocked, reasons, _ = heavy_load.judge(
            ram_pct=None, vram_free_gb=None, fullscreen=False, whitelist_hits=[])
        self.assertFalse(blocked)
        self.assertEqual(reasons, [])


class ForegroundFullscreenTests(unittest.TestCase):

    def test_maximized_window_excluded(self):
        """实测 -7px 坑：最大化窗口不许被判成全屏。"""
        fake_gui = mock.Mock()
        fake_gui.GetForegroundWindow.return_value = 1234
        fake_gui.GetWindowRect.side_effect = AssertionError("不该读矩形")
        with mock.patch.object(heavy_load, "_is_maximized", return_value=True), \
                mock.patch.object(heavy_load, "_is_minimized", return_value=False), \
                mock.patch.dict(sys.modules, {
                    "win32gui": fake_gui, "win32api": mock.Mock(),
                    "win32process": mock.Mock()}):
            self.assertFalse(heavy_load.foreground_is_fullscreen())

    def test_own_window_excluded(self):
        fake_gui = mock.Mock()
        fake_gui.GetForegroundWindow.return_value = 1234
        fake_proc = mock.Mock()
        fake_proc.GetWindowThreadProcessId.return_value = (0, os.getpid())
        with mock.patch.object(heavy_load, "_is_maximized", return_value=False), \
                mock.patch.object(heavy_load, "_is_minimized", return_value=False), \
                mock.patch.dict(sys.modules, {
                    "win32gui": fake_gui, "win32api": mock.Mock(),
                    "win32process": fake_proc}):
            self.assertFalse(heavy_load.foreground_is_fullscreen())

    def test_borderless_cover_is_fullscreen(self):
        fake_gui = mock.Mock()
        fake_gui.GetForegroundWindow.return_value = 1234
        fake_gui.GetWindowRect.return_value = (0, 0, 1920, 1080)
        fake_proc = mock.Mock()
        fake_proc.GetWindowThreadProcessId.return_value = (0, 999999)
        fake_api = mock.Mock()
        fake_api.MonitorFromWindow.return_value = 77
        fake_api.GetMonitorInfo.return_value = {"Monitor": (0, 0, 1920, 1080)}
        with mock.patch.object(heavy_load, "_is_maximized", return_value=False), \
                mock.patch.object(heavy_load, "_is_minimized", return_value=False), \
                mock.patch.dict(sys.modules, {
                    "win32gui": fake_gui, "win32api": fake_api,
                    "win32process": fake_proc}):
            self.assertTrue(heavy_load.foreground_is_fullscreen())


class MaxZoomedApiAnchorTests(unittest.TestCase):
    """反标记：win32gui 没有 IsZoomed（2026-11-30 实抓），必须走 ctypes。"""

    def test_uses_ctypes_user32_iszommed(self):
        src = open(heavy_load.__file__, encoding="utf-8").read()
        self.assertIn("user32.IsZoomed", src)
        self.assertNotIn("win32gui.IsZoomed", src)

    def test_exists_locally_and_no_silent_failure(self):
        """真实调用一次（本地窗口句柄），不许抛异常。"""
        import ctypes
        self.assertTrue(hasattr(ctypes.windll.user32, "IsZoomed"))
        hwnd = 0
        self.assertIn(heavy_load._is_maximized(hwnd), (True, False))


class WhitelistLoadTests(unittest.TestCase):

    def test_missing_file_returns_empty(self):
        self.assertEqual(heavy_load.load_whitelist("/nonexistent-dir"), [])

    def test_none_state_dir_returns_empty(self):
        self.assertEqual(heavy_load.load_whitelist(None), [])

    def test_reads_processes(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.join(tmp, "plugins", "qq_lifemate")
            os.makedirs(d)
            with open(os.path.join(d, "game_list.json"), "w",
                      encoding="utf-8") as f:
                json.dump({"processes": ["dnplayer.exe", "xx.exe"]}, f)
            self.assertEqual(heavy_load.load_whitelist(tmp),
                             ["dnplayer.exe", "xx.exe"])

    def test_bom_json_still_reads(self):
        """PowerShell 5.1 写出的带 BOM JSON 必须能读（否则静默 fail-open）。"""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.join(tmp, "plugins", "qq_lifemate")
            os.makedirs(d)
            with open(os.path.join(d, "game_list.json"), "wb") as f:
                f.write(b'\xef\xbb\xbf{"processes": ["dnplayer.exe"]}')
            self.assertEqual(heavy_load.load_whitelist(tmp), ["dnplayer.exe"])

    def test_duplicate_instances_reported_once(self):
        hits = heavy_load.judge_whitelist(
            ["dnplayer.exe", "dnplayer.exe", "chrome.exe"], ["dnplayer"])
        self.assertEqual(hits, ["dnplayer.exe"])


class WiringAnchorTests(unittest.TestCase):
    """接线锚：main.py 走四合一闸，卸载支持 hard，监控无条件启动。"""

    def _src(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return open(os.path.join(root, "main.py"), encoding="utf-8").read()

    def test_main_calls_guard(self):
        src = self._src()
        self.assertIn("heavy_load.guard(AGENT_STATE_DIR)", src)
        self.assertIn("def _ollama_unload(hard=False):", src)
        self.assertIn("_ollama_unload(hard=hard)", src)

    def test_monitor_has_no_whitelist_gate(self):
        src = self._src()
        idx = src.index("def _start_game_monitor():")
        self.assertNotIn("return   # 白名单空", src[idx:idx + 400])
        self.assertIn("_game_thread.start()", src[idx:idx + 400])

    def test_monitor_still_5s_and_180s_debounce(self):
        src = self._src()
        self.assertIn("while not _game_stop.wait(5):", src)
        self.assertIn(">= 180", src)


if __name__ == "__main__":
    unittest.main()
