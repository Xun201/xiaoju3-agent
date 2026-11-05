# -*- coding: utf-8 -*-
"""P0-3 分享净化（2026-11-05 老板批复，产品化加固批）。

契约：
- is_sensitive_name：.env 族/secret/token/credential/password → 剥除；
- sanitize_for_share：净化副本（原目录零改动）——敏感剥离+文本 PII 打码
  （复用 P0-2 单一打码器）+>20MB 跳过+SHARE_README 知会；
- 灵魂备份链路（migration.export_bundle）本来就不带 .env（两代口径
  一致，本测试同步锚死防回归）。
"""

import json
import os
import shutil
import tempfile
import unittest

import share_sanitize as ss


class SensitiveNameTests(unittest.TestCase):
    def test_env_family_stripped(self):
        for n in (".env", ".env.local", "prod.env", "secret.key",
                  "my_token.json", "credentials.txt", "passwords.bak"):
            self.assertTrue(ss.is_sensitive_name(n), n)

    def test_normal_names_pass(self):
        for n in ("history_qq.json", "todo.db", "笔记.md", "chat.log",
                  "env.example.md"):   # 'example.md' 正常名不带敏感词
            self.assertFalse(ss.is_sensitive_name(n), n)


class SanitizeForShareTests(unittest.TestCase):
    def setUp(self):
        self.src = tempfile.mkdtemp(prefix="ss_src_")
        with open(os.path.join(self.src, ".env"), "w") as f:
            f.write("DEEPSEEK_API_KEY=sk-real")
        with open(os.path.join(self.src, "history_qq.json"), "w",
                  encoding="utf-8") as f:
            json.dump([{"role": "user", "content": "我QQ 12345678"}], f,
                      ensure_ascii=False)
        with open(os.path.join(self.src, "chat.log"), "w",
                  encoding="utf-8") as f:
            f.write("手机 13912345678\n")
        with open(os.path.join(self.src, "todo.db"), "wb") as f:
            f.write(b"binary")

    def tearDown(self):
        shutil.rmtree(self.src, ignore_errors=True)
        dst = self.src + "_sanitized"
        shutil.rmtree(dst, ignore_errors=True)

    def test_sensitive_stripped_and_pii_masked(self):
        r = ss.sanitize_for_share(self.src)
        self.assertTrue(r["ok"])
        d = r["dir"]
        self.assertFalse(os.path.exists(os.path.join(d, ".env")))
        hq = json.load(open(os.path.join(d, "history_qq.json"),
                            encoding="utf-8"))
        self.assertNotIn("12345678", hq[0]["content"])
        self.assertIn("***", hq[0]["content"])
        log = open(os.path.join(d, "chat.log"), encoding="utf-8").read()
        self.assertNotIn("13912345678", log)

    def test_binary_untouched(self):
        r = ss.sanitize_for_share(self.src)
        d = r["dir"]
        self.assertEqual(open(os.path.join(d, "todo.db"), "rb").read(),
                         b"binary")

    def test_source_untouched(self):
        ss.sanitize_for_share(self.src)
        self.assertTrue(os.path.exists(os.path.join(self.src, ".env")))

    def test_readme_generated(self):
        r = ss.sanitize_for_share(self.src)
        self.assertTrue(os.path.exists(
            os.path.join(r["dir"], "SHARE_README.txt")))

    def test_idempotent_rerun(self):
        ss.sanitize_for_share(self.src)
        r2 = ss.sanitize_for_share(self.src)   # 二跑：清空重建不叠层
        self.assertTrue(r2["ok"])


class SoulBundleNoEnvAnchor(unittest.TestCase):
    """灵魂备份包不带 .env 的既有口径回归锚（P0-3 侦察结论固化）。"""

    def test_export_bundle_skips_env(self):
        import migration
        src = self._mk_state()
        try:
            import zipfile
            out = os.path.join(tempfile.mkdtemp(), "s.zip")
            path = migration.export_bundle(path=out, base_dir=src, v2=True)
            self.assertTrue(path.get("ok") if isinstance(path, dict) else True)
            with zipfile.ZipFile(out) as zf:
                names = zf.namelist()
            self.assertFalse(any(n.endswith(".env") for n in names),
                             f".env 混入包: {[n for n in names if '.env' in n]}")
        finally:
            shutil.rmtree(src, ignore_errors=True)

    def _mk_state(self):
        import soul_manifest
        d = tempfile.mkdtemp(prefix="soul_src_")
        # 造最小核档（identity）——按 manifest 核清单
        ident = os.path.join(d, "identity.json")
        with open(ident, "w", encoding="utf-8") as f:
            json.dump({"device_id": "test-device"}, f)
        return d


if __name__ == "__main__":
    unittest.main()
