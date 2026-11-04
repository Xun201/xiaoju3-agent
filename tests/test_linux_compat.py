# -*- coding: utf-8 -*-
"""T-03 Linux 适配层回归锚（Project: Everywhere 2026-11-04）。

在 Windows 开发机上验证 Linux 兼容逻辑的静态面（动态面待 Ubuntu 真机）：
  1) waker 领袖选举含 fcntl 分支（sys.platform 三态）；
  2) tray_icon 非 win32 跳过；
  3) screenshot_ask DPI/虚拟屏双守卫；
  4) requirements-linux.txt 剔除 wmi/pywebview、保留 edge-tts 主链；
  5) start_linux.sh 存在且三模式分流。
"""
import os
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(PROJECT_ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class LinuxCompatAnchorTests(unittest.TestCase):

    def test_waker_fcntl_branch(self):
        src = _read("agent_state", "plugins", "qq_lifemate", "waker.py")
        self.assertIn('sys.platform == "win32"', src)
        self.assertIn("import fcntl", src)
        self.assertIn("LOCK_EX | fcntl.LOCK_NB", src)

    def test_tray_linux_skip(self):
        src = _read("tray_icon.py")
        self.assertIn('sys.platform != "win32"', src)
        self.assertIn("托盘跳过", src)

    def test_screenshot_guards(self):
        src = _read("screenshot_ask.py")
        # DPI 守卫 + 虚拟屏守卫双点
        self.assertGreaterEqual(src.count('sys.platform != "win32"'), 2)

    def test_requirements_linux(self):
        req = _read("requirements-linux.txt")
        self.assertNotIn("\nwmi", req)
        self.assertNotIn("\npywebview", req)
        self.assertIn("edge-tts", req)      # 主链保留
        self.assertIn("aiohttp", req)       # 隧道
        self.assertIn("PyNaCl", req)

    def test_start_linux_sh(self):
        sh = _read("start_linux.sh")
        self.assertIn("--cli", sh)
        self.assertIn("--desktop", sh)
        self.assertIn("requirements-linux.txt", sh)
        self.assertIn("xiaoju3_dashboard.py", sh)


if __name__ == "__main__":
    unittest.main()
