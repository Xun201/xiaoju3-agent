# -*- coding: utf-8 -*-
"""批170：plugins.local 覆盖策略锚（追加进 test_doc_ingest.py 或新建）。
单文件新建 tests/test_plugin_local_override.py。"""
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

import plugin_loader  # noqa: E402


class PluginsLocalOverrideTests(unittest.TestCase):
    """批170：plugins.local/ 覆盖策略——同名 local 优先，独有收录。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = os.path.join(self.tmp.name, "plugins")
        local = os.path.join(self.tmp.name, "plugins.local")
        os.makedirs(base)
        os.makedirs(local)
        with io.open(os.path.join(base, "alpha.py"), "w",
                     encoding="utf-8") as f:
            f.write("FROM = 'base'\n")
        with io.open(os.path.join(local, "alpha.py"), "w",
                     encoding="utf-8") as f:
            f.write("FROM = 'local'\n")
        with io.open(os.path.join(local, "beta.py"), "w",
                     encoding="utf-8") as f:
            f.write("FROM = 'local-only'\n")
        self._patch = mock.patch.object(
            plugin_loader, "external_dir", return_value=base), \
            mock.patch.object(plugin_loader, "_local_dir",
                              return_value=local)
        for p in self._patch:
            p.start()
        self.addCleanup(self._stop)

    def _stop(self):
        for p in self._patch:
            p.stop()

    def test_local_same_name_wins(self):
        found = {name: (path, origin) for name, path, origin
                 in plugin_loader.scan()}
        self.assertIn("alpha", found)
        with io.open(found["alpha"][0], encoding="utf-8") as f:
            self.assertIn("FROM = 'local'", f.read())

    def test_local_only_plugin_collected(self):
        found = {name for name, _p, _o in plugin_loader.scan()}
        self.assertIn("beta", found)
        self.assertIn("alpha", found)


if __name__ == "__main__":
    unittest.main()
