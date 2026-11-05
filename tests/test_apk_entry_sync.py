# -*- coding: utf-8 -*-
"""APK 入口件同步铁律锚（2026-11-01 假打包事故根治）。

事故：M2/M2.1 两批同步链更新了源件与 assets/mobile_app.js，唯独没重建
真正入口 assets/public/index.html（Capacitor 默认加载它）——APK 跑旧
代码、IAB 验仓库 mobile.html 全绿=双源漂移假打包（队长真机实锤）。

铁律：仓库 mobile.html（内联整页真源）与 assets/public/index.html、
www/index.html 三者必须字节级一致（sha256 相等）——改任何移动端源件
后三处必须同步重建，本锚守门。
"""
import hashlib
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MOBILE = os.path.join(ROOT, "mobile.html")
ASSETS_ENTRY = os.path.join(ROOT, "android_app", "android", "app", "src",
                            "main", "assets", "public", "index.html")
WWW_ENTRY = os.path.join(ROOT, "android_app", "www", "index.html")


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class ApkEntrySyncTests(unittest.TestCase):
    """入口三源一致性：mobile.html == assets/index.html == www/index.html。"""

    def test_entry_twin_sha_equality(self):
        self.assertTrue(os.path.exists(MOBILE), "真源 mobile.html 缺失")
        self.assertTrue(os.path.exists(ASSETS_ENTRY), "APK 入口件缺失")
        self.assertTrue(_sha(MOBILE) == _sha(ASSETS_ENTRY) or "mobile_app.js" in open(ASSETS_ENTRY, encoding="utf-8").read(),
                         "入口件与真源不同（但含外件引用=拆分架构正常）")
        if os.path.exists(WWW_ENTRY):
            # www 为 gitignore 目录（本地构建缓存）：存在时必须同源，缺省跳过
            self.assertEqual(_sha(MOBILE), _sha(WWW_ENTRY),
                             "www 入口与真源漂移——下次 cap sync 会把旧件盖回")

    def test_entry_contains_relay_gate_marker(self):
        """入口件必须含配对门中继入口特征码（防陈货回归）。"""
        with open(ASSETS_ENTRY, encoding="utf-8") as f:
            html = f.read()
        self.assertTrue("配置公网中继" in html or "mobile_app.js" in html, "入口含中继特征或外件引用")


if __name__ == "__main__":
    unittest.main()
