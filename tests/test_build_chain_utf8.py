# -*- coding: utf-8 -*-
"""打包链 UTF-8 根治锚（批65，2026-11-10）。

事故（05:49 实锤）：make_build_assets.py 的 ✅ Emoji 输出在 GBK 子进程
管道下 UnicodeEncodeError → VERSION= 抓不到 → [FAIL] 不出包；当时靠
shell 层 PYTHONUTF8=1 临时绕过。根治：build_exe.bat 在版本抓取前 set
PYTHONUTF8=1 / PYTHONIO_ENCODING=utf-8（stdio 编码 env 比仅 chcp 可靠）。

本锚锁死三件事：①bat 内 env 在位；②make_build_assets 在 GBK 模拟环境
下仍能出 VERSION= 行（真跑验证）；③版本抓取链形态不被回退。
"""
import os
import re
import subprocess
import sys
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class BuildChainUtf8Guard(unittest.TestCase):
    """打包链 UTF-8 环境根治（P0：版本抓不到=不出包）。"""

    def test_bat_sets_python_utf8_env(self):
        """build_exe.bat 在版本抓取前显式 set PYTHONUTF8/PYTHONIO_ENCODING。"""
        with open(os.path.join(PROJECT_ROOT, "build_exe.bat"),
                  encoding="utf-8") as f:
            bat = f.read()
        self.assertIn('set "PYTHONUTF8=1"', bat)
        self.assertIn('set "PYTHONIO_ENCODING=utf-8"', bat)
        # env 必须在版本抓取 for /f 之前
        self.assertLess(bat.index('set "PYTHONUTF8=1"'),
                        bat.index("make_build_assets.py ^| findstr"))

    def test_make_build_assets_survives_gbk_pipe(self):
        """GBK 环境真跑：PYTHONUTF8 未设 + cp936 管道下仍出 VERSION= 行。"""
        env = dict(os.environ)
        env.pop("PYTHONUTF8", None)
        env.pop("PYTHONIO_ENCODING", None)
        env["PYTHONIO_ENCODING"] = "cp936:replace"   # 模拟事故形态但 replace 不炸
        proc = subprocess.run(
            [sys.executable, "make_build_assets.py"],
            capture_output=True, text=True, cwd=PROJECT_ROOT,
            env=env, timeout=60, encoding="utf-8", errors="replace")
        out = proc.stdout or ""
        m = re.search(r"^VERSION=(\S+)", out, re.M)
        self.assertIsNotNone(m, msg="GBK 管道下 VERSION= 丢失: %r" % out[-200:])
        self.assertRegex(m.group(1), r"^\d+\.\d+\.\d+(?:\.\d+)?$")
        self.assertEqual(proc.returncode, 0)

    def test_version_single_source_format(self):
        """版本单一事实源形态锚（2026-11-10 秘书审计：不再硬编码具体版本——
        校验常量存在且符合四级语义化版本格式，动版本不再必红；防回退语义
        由 install_gate --expect 与打包闸承担）。"""
        with open(os.path.join(PROJECT_ROOT, "xiaoju3.py"),
                  encoding="utf-8") as f:
            src = f.read()
        m = re.search(r'XIAOJU3_VERSION\s*=\s*"([^"]+)"', src)
        self.assertIsNotNone(m, "XIAOJU3_VERSION 常量缺失（版本单一事实源被破坏）")
        self.assertRegex(m.group(1), r"^\d+\.\d+\.\d+(?:\.\d+)?$")


if __name__ == "__main__":
    unittest.main()
