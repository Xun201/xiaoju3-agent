# -*- coding: utf-8 -*-
"""批206d：JS 端意识包卡改 SAF 选文件锚（旧文件名输入框绝迹）。"""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(p):
    with open(os.path.join(ROOT, p), encoding="utf-8") as fh:
        return fh.read()


class JsSafAnchors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = read("mobile_app.js")

    def test_pick_button_and_uri_flow(self):
        self.assertIn("'选择意识包文件'", self.js)
        self.assertIn("sp.pickPack({})", self.js)
        self.assertIn("pickedUri = ret.uri", self.js)
        self.assertIn("sp.importPack({ uri: pickedUri", self.js)

    def test_old_filename_input_eradicated(self):
        self.assertNotIn("soulFile.value.trim()", self.js)
        self.assertNotIn("文件名（.xj3soul，已传到 App 数据目录）", self.js)
        self.assertNotIn("Android/data/com.xun.xiaoju3/files/", self.js)

    def test_hint_says_pick_then_passphrase(self):
        self.assertIn("点「选择意识包文件」→ 系统选择器里选", self.js)


if __name__ == "__main__":
    unittest.main()
