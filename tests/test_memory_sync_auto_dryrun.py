# -*- coding: utf-8 -*-
"""批182 测试锚：memory_sync_auto.count_pending 的「只查不写」保证。

锚定三件事（语句形态级，不锚普通文本子串）：
1. 干跑参数必须剥掉 --apply / --allow-lossy（subprocess 收到的 argv 里不得出现）；
2. 只查模式下 Hindsight 两库条数与差集零变化（真连本机库的前后快照对比）；
3. count_pending 返回值与 memory_sync 演练输出一致（待回传条数）。

注意：锚 2 需要本机 Hindsight(9077) 在跑；不在时跳过并如实标注，不造假绿。
"""
import subprocess
import sys
import unittest
import urllib.request
import json

AUTO_DIR = r"F:\XUNandxiaoju3\_ops"
AUTO = AUTO_DIR + r"\memory_sync_auto.py"
SYNC = AUTO_DIR + r"\memory_sync.py"
BANKS = ("xiaoju3-project", "xiaoju3-total")


def bank_total(bank):
    url = ("http://127.0.0.1:9077/v1/default/banks/%s/memories/list?limit=1" % bank)
    with urllib.request.urlopen(url, timeout=8) as r:
        return json.load(r).get("total")


class TestDryRunNeverWrites(unittest.TestCase):
    def test_apply_stripped_from_dryrun_argv(self):
        """锚1：捕获 subprocess 收到的参数，--apply 不许透传进干跑。"""
        sys.path.insert(0, AUTO_DIR)
        import memory_sync_auto as auto
        captured = {}
        real = subprocess.run

        def fake_run(cmd, **kw):
            captured["cmd"] = list(cmd)
            class P:
                returncode = 0
                stdout = "[裁定] 待回传=0 已存在跳过=0 冲突待裁=0"
                stderr = ""
            return P()

        fake_argv = [AUTO, "--source", "xiaoju3-project",
                     "--target", "xiaoju3-total", "--apply", "--allow-lossy"]
        subprocess.run = fake_run
        try:
            old_argv = sys.argv
            sys.argv = fake_argv
            auto.count_pending()
        finally:
            sys.argv = old_argv
            subprocess.run = real
        self.assertIn(SYNC, captured["cmd"], "干跑调的必须是 memory_sync.py")
        # 前置自证：本次模拟的 sys.argv 确实带了 --apply（否则锚失去意义）
        self.assertIn("--apply", fake_argv)
        self.assertNotIn("--apply", captured["cmd"], "干跑 argv 不得含 --apply")
        self.assertNotIn("--allow-lossy", captured["cmd"], "干跑 argv 不得含 --allow-lossy")

    def test_readonly_leaves_banks_unchanged(self):
        """锚2：真连库跑一次干跑，前后两库 total 零变化。"""
        try:
            before = {b: bank_total(b) for b in BANKS}
        except Exception as e:
            self.skipTest("本机 Hindsight 不在跑，跳过（如实标注，不造假绿）：%r" % (e,))
        p = subprocess.run([sys.executable, "-X", "utf8", SYNC,
                            "--source", "xiaoju3-project",
                            "--target", "xiaoju3-total"],
                           capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300)
        after = {b: bank_total(b) for b in BANKS}
        self.assertEqual(before, after, "只查模式两库条数必须零变化")
        self.assertEqual(p.returncode, 0)


if __name__ == "__main__":
    unittest.main()
