"""install_selfcheck.py 离线单元测试（批106）：纯函数 + monkeypatch，不碰真实机器。

锚点（批105 假功能事故的防回流）：
1. human_conclusion 人话口径（PASS 一句话 / FAIL 带编号+重装建议）；
2. report_text 结构：结论在前、原始明细附录在后，FAIL 原因逐条可读；
3. run() 走 monkeypatch 的 scan/judge——冻结语义下 expect 取 xiaoju3.XIAOJU3_VERSION，
   绝不允许 install_gate.repo_version()（读仓库磁盘文件 = 依赖开发环境复发）；
4. save_report 落盘 UTF-8 中文无损；
5. 打包链防断链锚：iss [Files] 不得再引用 install_selfcheck.bat/ps1（外挂已退役），
   desktop_launcher __main__ 必须在 route_argv 之前拦截 --install-check。
"""
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

import install_gate
import install_selfcheck


class TestHumanConclusion(unittest.TestCase):
    def test_pass_one_line(self):
        s = install_selfcheck.human_conclusion(True, "2.5.3.23", [])
        self.assertIn("✅", s)
        self.assertIn("2.5.3.23", s)
        self.assertNotIn("\n", s)

    def test_fail_numbered_with_reinstall_advice(self):
        s = install_selfcheck.human_conclusion(
            False, "2.5.3.23", ["存在非期望版本", "没有活动指向"])
        self.assertIn("⚠️", s)
        self.assertIn("1. 存在非期望版本", s)
        self.assertIn("2. 没有活动指向", s)
        self.assertIn("覆盖安装", s)


class TestRunUsesFrozenSafeExpect(unittest.TestCase):
    def test_expect_comes_from_xiaoju3_constant_not_repo_file(self):
        """expect 必须来自随包常量；repo_version()（读仓库磁盘）被禁用。"""
        calls = []

        def fake_scan():
            return ({}, set(), [], [], [], [])

        with mock.patch.object(install_gate, "repo_version",
                               side_effect=lambda: calls.append(1) or "9.9.9"):
            with mock.patch.object(install_gate, "scan", side_effect=fake_scan):
                with mock.patch.object(install_gate, "judge",
                                       return_value=(False, ["全机没找到任何已安装的 xiaoju3.exe（等于没装）"])):
                    r = install_selfcheck.run()
        self.assertEqual(calls, [])          # repo_version 未被调用
        self.assertFalse(r["ok"])
        self.assertRegex(r["version"], r"^\d+\.\d+\.\d+(?:\.\d+)?$")

    def test_run_structured_fields(self):
        pt = {"f:\\x\\xiaoju3.exe": {"path": r"F:\x\xiaoju3.exe",
                                     "sources": {"HKCU Run: X"},
                                     "version": "2.5.3.23",
                                     "quarantined": False}}
        with mock.patch.object(install_gate, "scan",
                               return_value=(pt, {r"f:\x"}, [(1, r"F:\x\xiaoju3.exe", "", 0)],
                                             [("Xiaoju3", r"F:\x\xiaoju3.exe", "HKCU Run")],
                                             [(r"F:\x\xiaoju3.exe.lnk", r"F:\x\xiaoju3.exe", "桌面")],
                                             [(r"F:\x", "HKCU 卸载记录")])):
            with mock.patch.object(install_gate, "judge",
                                   return_value=(True, [])):
                r = install_selfcheck.run("2.5.3.23")
        self.assertTrue(r["ok"])
        self.assertEqual(r["running_count"], 1)
        self.assertEqual(r["autostart"][0]["name"], "Xiaoju3")
        self.assertEqual(r["shortcuts"][0]["area"], "桌面")
        self.assertEqual(r["uninstalls"][0]["dir"], r"F:\x")


class TestReportTextAndSave(unittest.TestCase):
    def test_text_conclusion_first_details_after(self):
        r = {"ok": False, "version": "2.5.3.23",
             "checked_at": "2026-11-12T12:00:00",
             "reasons": ["存在非期望版本"],
             "conclusion": "⚠️ 体检发现 1 个问题：\n1. 存在非期望版本",
             "points": [{"path": "P", "version": "1.0", "sources": ["s"],
                         "quarantined": True}],
             "running_count": 0, "independent_instances": 0,
             "autostart": [], "shortcuts": [], "uninstalls": []}
        t = install_selfcheck.report_text(r)
        self.assertLess(t.index("【结论】"), t.index("【原始明细"))
        self.assertIn("1. 存在非期望版本", t)
        self.assertIn("[隔离区退役副本]", t)
        self.assertIn("xiaoju3.exe：0 个", t)

    def test_save_report_utf8_no_mojibake(self):
        r = install_selfcheck.human_conclusion(True, "2.5.3.23", [])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "rep.txt")
            out = install_selfcheck.save_report(
                {"checked_at": "t", "version": "2.5.3.23",
                 "conclusion": r, "reasons": [], "points": [],
                 "running_count": 0, "independent_instances": 0,
                 "autostart": [], "shortcuts": [], "uninstalls": []}, path=p)
            self.assertEqual(out, p)
            data = io.open(p, encoding="utf-8").read()
            self.assertIn("体检通过", data)
            self.assertNotIn("ï¿½", data)


class TestPackagingChainAnchors(unittest.TestCase):
    def test_iss_no_longer_references_retired_scripts(self):
        """iss 不得再引用已退役的 bat/ps1（批105 假功能防回流锚）。"""
        iss = io.open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "xiaoju3.iss"),
            encoding="utf-8", errors="strict").read()
        self.assertNotIn("install_selfcheck.bat", iss)
        self.assertNotIn("install_selfcheck.ps1", iss)
        self.assertIn("--install-check", iss)   # 完成页复选改调本体

    def test_launcher_intercepts_before_gui(self):
        """--install-check 拦截必须在 route_argv/main() 之前（先 __main__ 后 GUI）。"""
        src = io.open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "desktop_launcher.py"),
            encoding="utf-8").read()
        i_chk = src.index('"--install-check" in sys.argv[1:]')
        i_route = src.index("role = route_argv(sys.argv[1:])")
        self.assertLess(i_chk, i_route)
        self.assertIn("sys.exit(install_selfcheck.main", src)

    def test_run_excludes_self_process(self):
        """体检进程自身不得计成运行实例（clean-sim 假多开防回流锚）。"""
        me = os.path.normcase(os.path.normpath(sys.executable or "python"))
        pt = {"me": {"path": me, "sources": {"运行中进程"},
                     "version": "2.5.3.23", "quarantined": False},
              "prod": {"path": r"F:\x\xiaoju3.exe", "sources": {"HKCU Run: X"},
                       "version": "2.5.3.23", "quarantined": False}}
        running = [(1, me, "", 0), (2, r"F:\x\xiaoju3.exe", "", 0)]
        with mock.patch.object(install_gate, "scan",
                               return_value=(pt, set(), running, [], [], [])):
            with mock.patch.object(install_gate, "judge",
                                   return_value=(True, [])) as j:
                r = install_selfcheck.run("2.5.3.23")
        passed_running = j.call_args[0][3]
        self.assertEqual(len(passed_running), 1)   # 自身已剔除
        self.assertEqual(r["running_count"], 1)

    def test_dashboard_has_selfcheck_endpoint(self):
        dash = io.open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "xiaoju3_dashboard.py"),
            encoding="utf-8").read()
        self.assertIn('"/api/selfcheck"', dash)
        self.assertIn("install_selfcheck.run()", dash)

    def test_spec_carries_new_modules(self):
        spec = io.open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "xiaoju3.spec"),
            encoding="utf-8").read()
        self.assertIn("'install_selfcheck'", spec)
        self.assertIn("'install_gate'", spec)


if __name__ == "__main__":
    unittest.main()
