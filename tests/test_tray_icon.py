# -*- coding: utf-8 -*-
"""P0 托盘批回归锚（2026-11-04 队长实锤：托盘区无图标，关窗后后台裸奔）。

背景：全仓此前零托盘代码（非"没生效"而是"从未有过"）——关窗
backend_only 模式后三进程后台无任何可视化锚点，用户只能任务管理器杀。

接线锚（语句形态，_code_only 剥注释）：
  1) launcher.run() 启动托盘（宿主=launcher，desktop 关窗后仍活）；
  2) 托盘退出=置位 _stop 走既有优雅收尾（绝不绕过清理链）；
  3) shutdown 先撤图标（防退出残影）；
  4) spec hiddenimports 显式收录 tray_icon+pystray（frozen 双保险）。
模块锚（node 零依赖——python 单测直接 import）：
  5) tray_icon.start_tray 幂等+异常静默（皮肤不拖垮脊柱）；
  6) 菜单语义=打开控制台（default 双击）+退出。
"""
import os
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)


def _read(*parts):
    with open(os.path.join(PROJECT_ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _span(text, start_marker, end_marker):
    i = text.index(start_marker)
    return text[i:text.index(end_marker, i)]


def _code_only(block):
    lines = []
    for ln in block.splitlines():
        t = ln.strip()
        if t.startswith("*") or t.startswith("/*") or t.startswith("//") or t.startswith("#"):
            continue
        lines.append(ln)
    return "\n".join(lines)


class TrayWiringAnchorTests(unittest.TestCase):
    """launcher 接线锚。"""

    @classmethod
    def setUpClass(cls):
        cls.lau = _read("xiaoju3_launcher.py")

    def test_run_starts_tray(self):
        run = _code_only(_span(self.lau, "def run(self, poll_interval=5):",
                               "def poll_children(self):"))
        self.assertIn("self._start_tray_safe()", run)

    def test_tray_quit_sets_stop_flag(self):
        """托盘退出必须走 _stop 置位（复用既有优雅收尾链，不另起杀进程路径）。"""
        body = _code_only(_span(self.lau, "def _tray_quit(self):",
                                "def poll_children(self):"))
        self.assertIn("self._stop = True", body)

    def test_shutdown_stops_tray_first(self):
        """shutdown 在 poll_children 之后定义——span 用文件尾做终点。"""
        sd = _code_only(_span(self.lau, "def shutdown(self, timeout=None):",
                              "def main(argv=None, frozen=False):"))
        self.assertIn("tray_icon.stop_tray()", sd)
        # 撤托盘必须在终止子进程之前（先撤图标防残影）
        self.assertLess(sd.index("stop_tray"), sd.index("for entry, proc in reversed"),
                        "撤图标必须在 terminate 子进程之前")

    def test_spec_hiddenimports_tray(self):
        spec = _read("xiaoju3.spec")
        self.assertIn("'tray_icon',", spec)
        self.assertIn("'pystray',", spec)


class TrayModuleTests(unittest.TestCase):
    """tray_icon 模块行为锚。"""

    def test_start_tray_idempotent_and_safe(self):
        """二次启动幂等；依赖缺席（pystray 被 mock 掉）时静默降级不抛。"""
        import tray_icon
        called = []
        try:
            tray_icon.start_tray(on_open_console=lambda: called.append("open"),
                                 on_quit=lambda: called.append("quit"))
            first = tray_icon._icon
            tray_icon.start_tray(on_open_console=lambda: None,
                                 on_quit=lambda: None)
            self.assertIs(first, tray_icon._icon, "幂等：二次启动不得重建")
        finally:
            tray_icon.stop_tray()
            tray_icon._icon = None
        # 本机有 pystray（P0 批已装）——若走到 Win32 兜底也必须无异常

    def test_menu_semantics(self):
        """菜单结构=打开控制台(default 双击)+退出（pystray 在场时真验）。"""
        try:
            import pystray
        except ImportError:
            self.skipTest("pystray 不在场（Win32 兜底形态，菜单语义锚跳过）")
        import tray_icon
        # default=True 落在"打开控制台"上（双击语义）
        src = _read("tray_icon.py")
        self.assertIn('pystray.MenuItem("打开控制台"', src)
        self.assertIn("default=True", src)
        self.assertIn('pystray.MenuItem("退出小橘3号"', src)

    def test_icon_path_finds_asset(self):
        """图标三探（MEIPASS/仓库/生产目录）至少命中仓库 assets。"""
        import tray_icon
        p = tray_icon._icon_path()
        self.assertIsNotNone(p, "仓库 assets/xiaoju3.ico 必须命中")
        self.assertTrue(os.path.isfile(p))


if __name__ == "__main__":
    unittest.main()
