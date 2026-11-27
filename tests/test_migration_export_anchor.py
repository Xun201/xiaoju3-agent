# -*- coding: utf-8 -*-
"""换机迁移三件套回归锚（批193，2026-11-27）。

锚什么（每条都对应一次真演练抓到的东西）：
  1. REPO 必须是仓库根，不许指到 `_ops`（原来指错，软件清单被静默跳过 = 假绿）；
  2. Hindsight PG 数据目录三级兜底：环境变量优先，不许写死盘符；
  3. 目录条目必须有内容指纹，且内容一变指纹就变（条数相同换内容要能看出来）；
  4. 校验器与导出器两份 rollup 实现必须同口径（不许各自漂移）；
  5. 校验器对 missing / 哈希不符要判失败，不能默认放行；
  6. restore.bat 不许再出现 `git bundle unpack-head` 这种不存在的命令，
     且必须真的调用校验器。
"""
import hashlib
import importlib.util
import json
import os
import shutil
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WB = os.path.join(ROOT, "_ops", "migration_workbench")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestExporterRoot(unittest.TestCase):
    def test_repo_is_repo_root_not_ops(self):
        m = _load("ew_root", os.path.join(WB, "export_workbench.py"))
        self.assertEqual(os.path.realpath(m.REPO), os.path.realpath(ROOT))
        self.assertTrue(os.path.isfile(os.path.join(m.REPO, "tools.py")))
        self.assertTrue(os.path.isdir(os.path.join(m.REPO, "tests")))

    def test_pg0_env_override_wins(self):
        m = _load("ew_pg0", os.path.join(WB, "export_workbench.py"))
        tmp = tempfile.mkdtemp(prefix="pg0_")
        try:
            old = os.environ.get("XJ3_HINDSIGHT_PG0")
            os.environ["XJ3_HINDSIGHT_PG0"] = tmp
            try:
                self.assertEqual(os.path.realpath(m.resolve_hindsight_pg0()),
                                 os.path.realpath(tmp))
            finally:
                if old is None:
                    os.environ.pop("XJ3_HINDSIGHT_PG0", None)
                else:
                    os.environ["XJ3_HINDSIGHT_PG0"] = old
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_pg0_bogus_env_falls_through_not_crash(self):
        """环境变量指到不存在的路径：不许崩，也不许把假路径当结果返回。

        兜底顺序是 env → 家目录默认位 → 常见盘符探测，所以这里只断言
        「不抛异常、不返回那个假路径」，返回空串或真存在的目录都算对。
        """
        m = _load("ew_pg0b", os.path.join(WB, "export_workbench.py"))
        bogus = os.path.join(tempfile.gettempdir(), "no_such_pg0_dir_xj3")
        old = os.environ.get("XJ3_HINDSIGHT_PG0")
        os.environ["XJ3_HINDSIGHT_PG0"] = bogus
        try:
            got = m.resolve_hindsight_pg0()
            self.assertNotEqual(os.path.realpath(got) if got else "", bogus)
            self.assertTrue(got == "" or os.path.isdir(got))
        finally:
            if old is None:
                os.environ.pop("XJ3_HINDSIGHT_PG0", None)
            else:
                os.environ["XJ3_HINDSIGHT_PG0"] = old


class TestRollupFingerprint(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="roll_")
        os.makedirs(os.path.join(self.tmp, "sub"))
        self._write("a.txt", "hello")
        self._write("sub/b.txt", "world")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, rel, text):
        with open(os.path.join(self.tmp, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def test_deterministic(self):
        m = _load("ew_r1", os.path.join(WB, "export_workbench.py"))
        self.assertEqual(m.dir_rollup(self.tmp), m.dir_rollup(self.tmp))

    def test_content_change_changes_hash(self):
        m = _load("ew_r2", os.path.join(WB, "export_workbench.py"))
        before = m.dir_rollup(self.tmp)
        self._write("a.txt", "hello2")
        self.assertNotEqual(before, m.dir_rollup(self.tmp))

    def test_same_count_different_content_differs(self):
        """条数、字节数都不变，只换内容——必须能看出来（原来只有 files/bytes 就看不出来）。"""
        m = _load("ew_r3", os.path.join(WB, "export_workbench.py"))
        before = m.dir_rollup(self.tmp)
        self._write("a.txt", "HELLO")   # 同长度、不同内容
        self.assertNotEqual(before, m.dir_rollup(self.tmp))

    def test_excluded_ext_ignored(self):
        m = _load("ew_r4", os.path.join(WB, "export_workbench.py"))
        before = m.dir_rollup(self.tmp)
        self._write("noise.log", "whatever")
        self.assertEqual(before, m.dir_rollup(self.tmp))

    def test_two_implementations_agree(self):
        """导出器与校验器的 rollup 必须同口径，否则校验永远红或永远绿。"""
        exp = _load("ew_agree", os.path.join(WB, "export_workbench.py"))
        ver = _load("vr_agree", os.path.join(WB, "verify_restore.py"))
        self.assertEqual(exp.dir_rollup(self.tmp), ver.dir_rollup(self.tmp))


class TestVerifierFailsClosed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ver_")
        self.file = os.path.join(self.tmp, "config", "env.production")
        os.makedirs(os.path.dirname(self.file))
        with open(self.file, "w", encoding="utf-8") as f:
            f.write("KEY=1\n")
        self.dir = os.path.join(self.tmp, "data", "tiny")
        os.makedirs(self.dir)
        with open(os.path.join(self.dir, "x.txt"), "w", encoding="utf-8") as f:
            f.write("x")
        self.vm = _load("vr", os.path.join(WB, "verify_restore.py"))
        self.em = _load("ew_v", os.path.join(WB, "export_workbench.py"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_file_sha_match_passes(self):
        # 用文件真实字节算期望值：Windows 文本模式会把 \n 写成 \r\n，
        # 按字面量算哈希会自己骗自己（这条就是这么发现的）
        with open(self.file, "rb") as f:
            real = f.read()
        entry = {"rel": "config/env.production",
                 "sha256": hashlib.sha256(real).hexdigest()}
        ok, why = self.vm.verify_entry(self.tmp, entry)
        self.assertTrue(ok, why)

    def test_file_sha_mismatch_fails(self):
        entry = {"rel": "config/env.production", "sha256": "0" * 64}
        ok, why = self.vm.verify_entry(self.tmp, entry)
        self.assertFalse(ok)
        self.assertIn("SHA256", why)

    def test_dir_rollup_match_passes(self):
        entry = {"rel": "data/tiny",
                 "sha256_rollup": self.em.dir_rollup(self.dir)}
        ok, why = self.vm.verify_entry(self.tmp, entry)
        self.assertTrue(ok, why)

    def test_missing_entry_always_fails(self):
        ok, why = self.vm.verify_entry(self.tmp, {"rel": "software/none.txt",
                                                  "missing": True})
        self.assertFalse(ok)
        self.assertIn("缺", why)

    def test_absent_file_fails(self):
        ok, _ = self.vm.verify_entry(self.tmp, {"rel": "nope/x.txt",
                                                "sha256": "0" * 64})
        self.assertFalse(ok)


class TestRestoreScriptSanity(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(WB, "restore.bat"), "r", encoding="utf-8",
                  errors="replace") as f:
            self.text = f.read()

    def test_no_fake_git_subcommand(self):
        self.assertNotIn("unpack-head", self.text,
                         "git 没有 unpack-head 子命令，写了必失败还要被 2>nul 吞掉")

    def test_calls_verifier(self):
        self.assertIn("verify_restore.py", self.text,
                      "恢复脚本必须真的跑逐项校验，不能只在提示语里写「核对」")

    def test_no_hardcoded_drive_for_new_root(self):
        self.assertIn("set /p NEWROOT=", self.text)
        self.assertNotIn("%NEWROOT%Xiaoju3", self.text.replace(
            "数据将放 %NEWROOT%Xiaoju3", ""))


class TestExporterManifestShape(unittest.TestCase):
    def test_mcp_and_software_keys_declared(self):
        m = _load("ew_shape", os.path.join(WB, "export_workbench.py"))
        rels = {rel for _src, rel, _k in m.INCLUDE_PRODUCTION}
        self.assertIn("config/mcp.json", rels,
                      "restore 第 5 步要用 config\\mcp.json，导出器必须真产出")
        self.assertIn("data/hindsight_pg0", rels)

    def test_no_duplicate_rels_and_single_models_entry(self):
        """大件清单必须合成一条，否则 manifest 里 models/README.txt 会重复。"""
        import sys
        m = _load("ew_shape2", os.path.join(WB, "export_workbench.py"))
        tmp = tempfile.mkdtemp(prefix="exp_")
        try:
            f = os.path.join(tmp, "one.txt")
            with open(f, "w", encoding="utf-8") as fh:
                fh.write("x")
            d = os.path.join(tmp, "dir1")
            os.makedirs(d)
            with open(os.path.join(d, "y.txt"), "w", encoding="utf-8") as fh:
                fh.write("y")
            m.INCLUDE_PRODUCTION = [(f, "config/one.txt", "file"),
                                    (d, "data/dir1", "dir")]
            m.DOWNLOAD_LATER = [("假模型甲", os.path.join(tmp, "nope1"), "重下"),
                                ("假模型乙", os.path.join(tmp, "nope2"), "重下")]
            out = os.path.join(tmp, "pkg")
            old_argv = sys.argv
            sys.argv = ["export_workbench.py", "--quick", "--out", out]
            try:
                self.assertEqual(m.main(), None)
            finally:
                sys.argv = old_argv
            with open(os.path.join(out, "export_manifest.json"), "r",
                      encoding="utf-8") as fh:
                man = json.load(fh)
            rels = [e["rel"] for e in man["entries"]]
            self.assertEqual(len(rels), len(set(rels)), "manifest rel 不许重复")
            self.assertEqual(rels.count("models/README.txt"), 1)
            note = [e for e in man["entries"]
                    if e["rel"] == "models/README.txt"][0]["note"]
            self.assertIn("假模型甲", note)
            self.assertIn("假模型乙", note)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestQuickPackageGuard(unittest.TestCase):
    def test_verifier_refuses_quick_manifest(self):
        """预演包（quick=true）里没有数据，不能被当成可恢复的包校验。"""
        vm = _load("vr_quick", os.path.join(WB, "verify_restore.py"))
        tmp = tempfile.mkdtemp(prefix="quick_")
        try:
            with open(os.path.join(tmp, "export_manifest.json"), "w",
                      encoding="utf-8") as f:
                json.dump({"quick": True, "entries": [{"rel": "a"}]}, f)
            import sys
            old_argv = sys.argv
            sys.argv = ["verify_restore.py", "--package", tmp]
            try:
                self.assertEqual(vm.main(), 2)
            finally:
                sys.argv = old_argv
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
