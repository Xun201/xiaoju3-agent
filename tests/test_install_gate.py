# -*- coding: utf-8 -*-
"""install_gate.py 的离线单元测试：纯函数 + tmp 文件，不碰真实机器/注册表/进程。

对应锚：2026-11-05 老板令「测前必装 + 版本互斥」。门禁自己失灵比没有门禁更危险，
所以版本解析、lnk 解析、判定逻辑都要有离线锚。
"""
import os
import struct
import tempfile
import unittest

import install_gate


class TestVersionParsing(unittest.TestCase):
    def test_norm_version_strips_trailing_zero(self):
        self.assertEqual(install_gate.norm_version("2.3.0.0"), "2.3.0")
        self.assertEqual(install_gate.norm_version("2.3.3.0"), "2.3.3")
        self.assertEqual(install_gate.norm_version("2.3.3"), "2.3.3")

    def test_pe_file_version_reads_vs_fixedfileinfo(self):
        ms = (2 << 16) | 3
        ls = (0 << 16) | 0
        blob = (b"HEAD" + install_gate.VERSION_SIGNATURE + b"\x00\x00\x00\x00"
                + struct.pack("<II", ms, ls) + b"TAIL")
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(blob)
            p = f.name
        try:
            self.assertEqual(install_gate.pe_file_version(p), "2.3.0")
        finally:
            os.unlink(p)

    def test_pe_file_version_no_resource(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"plain bytes without version resource")
            p = f.name
        try:
            self.assertIsNone(install_gate.pe_file_version(p))
        finally:
            os.unlink(p)

    def test_repo_version_is_three_or_four_segments(self):
        # 2026-11-08 老板令：前三位谨慎动，第四位随便动（内部补丁如 2.5.3.1）
        v = install_gate.repo_version()
        self.assertRegex(v, r"^\d+\.\d+\.\d+(?:\.\d+)?$")


class TestLnkParsing(unittest.TestCase):
    def test_lnk_targets_utf16(self):
        target = r"F:\XUNandxiaoju3\xiaoju3.exe"
        blob = ("junk" + target + "junk").encode("utf-16-le")
        with tempfile.NamedTemporaryFile(suffix=".lnk", delete=False) as f:
            f.write(blob)
            p = f.name
        try:
            self.assertIn(target, install_gate.lnk_targets(p))
        finally:
            os.unlink(p)

    def test_lnk_targets_ignores_other_exe(self):
        blob = (r"C:\Other\SomeApp.exe").encode("utf-16-le")
        with tempfile.NamedTemporaryFile(suffix=".lnk", delete=False) as f:
            f.write(blob)
            p = f.name
        try:
            self.assertEqual(install_gate.lnk_targets(p), [])
        finally:
            os.unlink(p)


def _point(path, version):
    return {"path": path, "version": version, "sources": {"test"}}


class TestJudge(unittest.TestCase):
    """门禁判定是纯函数：给假数据即可断言，不读真实安装环境。"""

    def test_pass_single_version_single_root(self):
        root = os.path.normpath(r"C:\app")
        exe = os.path.join(root, "xiaoju3.exe")
        points = {exe.lower(): _point(exe, "2.3.3")}
        ok, reasons = install_gate.judge(points, {root.lower()}, "2.3.3", [exe])
        self.assertTrue(ok, reasons)
        self.assertEqual(reasons, [])

    def test_fail_old_version_coexists(self):
        """两个版本实体并存 = 违反互斥，即使活动指向只有一个。"""
        root = os.path.normpath(r"C:\app")
        old = os.path.normpath(r"C:\old")
        points = {
            os.path.join(root, "xiaoju3.exe").lower():
                _point(os.path.join(root, "xiaoju3.exe"), "2.3.3"),
            os.path.join(old, "xiaoju3.exe").lower():
                _point(os.path.join(old, "xiaoju3.exe"), "1.0.4"),
        }
        ok, reasons = install_gate.judge(points, {root.lower()}, "2.3.3", [])
        self.assertFalse(ok)
        self.assertTrue(any("违反版本互斥" in r for r in reasons), reasons)

    def test_fail_installed_not_expected(self):
        """装了但没更新：最常见的事故（2026-11-05 老板在 2.3.0 上测 v2.3.3）。"""
        root = os.path.normpath(r"C:\app")
        exe = os.path.join(root, "xiaoju3.exe")
        points = {exe.lower(): _point(exe, "2.3.0")}
        ok, reasons = install_gate.judge(points, {root.lower()}, "2.3.3", [])
        self.assertFalse(ok)
        self.assertTrue(any("2.3.0" in r for r in reasons), reasons)

    def test_fail_no_install(self):
        ok, reasons = install_gate.judge({}, set(), "2.3.3", [])
        self.assertFalse(ok)
        self.assertTrue(any("没找到任何已安装" in r for r in reasons), reasons)

    def test_fail_split_active_roots(self):
        a, b = os.path.normpath(r"C:\appA"), os.path.normpath(r"C:\appB")
        ea, eb = os.path.join(a, "xiaoju3.exe"), os.path.join(b, "xiaoju3.exe")
        points = {ea.lower(): _point(ea, "2.3.3"), eb.lower(): _point(eb, "2.3.3")}
        ok, reasons = install_gate.judge(points, {a.lower(), b.lower()}, "2.3.3", [])
        self.assertFalse(ok)
        self.assertTrue(any("分散到 2 个目录" in r for r in reasons), reasons)


if __name__ == "__main__":
    unittest.main()
