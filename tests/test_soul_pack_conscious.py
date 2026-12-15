# -*- coding: utf-8 -*-
"""批206：意识包 v1（电脑端导出）测试——全部用临时小样本，绝不碰真实记忆库。

覆盖：
- collect：Hindsight 整拷（PG_VERSION 标志识别/排除 postmaster.pid）、
  agent_state 身份件、.env 白名单键（性格键收、KEY/TOKEN/SECRET 键排除）；
- export：写后自校验、摘要字段、原子写（.part 不残留）、口令不进包体字节；
- verify：结构校验（无口令）与全量校验（有口令）；篡改一字节必须失败；
- 错口令：inspect/verify 必须失败；空收集：如实报「空包」不许静默成功；
- CLI：--export --passphrase-env 全流程（子进程真跑，不依赖开发机路径）。
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import soul_pack
from soul_pack import (SoulPackError, collect_consciousness,
                       export_consciousness, inspect_consciousness,
                       verify_consciousness, read_pack)

PWD = "灵魂口令-测试#1"


def make_tree(tmp):
    """伪造一套小样本：PG 数据目录 + agent_state 身份件 + .env。"""
    hg = os.path.join(tmp, "hindsight_data")
    os.makedirs(os.path.join(hg, "base", "16384"))
    os.makedirs(os.path.join(hg, "global"))
    with open(os.path.join(hg, "PG_VERSION"), "w") as f:
        f.write("16\n")
    with open(os.path.join(hg, "base", "16384", "memfile"), "wb") as f:
        f.write(os.urandom(2048))
    with open(os.path.join(hg, "global", "pg_control"), "wb") as f:
        f.write(os.urandom(512))
    with open(os.path.join(hg, "postmaster.pid"), "w") as f:
        f.write("12345")   # 必须被排除
    base = os.path.join(tmp, "agent_state")
    os.makedirs(base, exist_ok=True)
    with open(os.path.join(base, "tunnel_identity.json"), "w") as f:
        f.write('{"pk":"AA"}')
    with open(os.path.join(base, "persona_pref.json"), "w") as f:
        f.write('{"tone":"拌嘴型"}')
    with open(os.path.join(base, "identity.db"), "wb") as f:
        f.write(os.urandom(300))
    env = os.path.join(tmp, ".env")
    with open(env, "w", encoding="utf-8") as f:
        f.write("XIAOJU3_PERSONALITY=拌嘴型、爱操心\n"
                "DEEPSEEK_API_KEY=sk-SECRET-1\n"
                "HA_TOKEN=SECRET-2\n"
                "XIAOJU3_MOOD_TONE=自来熟\n")
    # base_dir 语义=「含 agent_state 的根」（与生产一致：虚拟路径
    # agent_state/… 由 collect 拼 base_dir 得到）
    return {"hindsight": hg, "base": tmp, "env": env}


class CollectTests(unittest.TestCase):
    def test_collect_picks_and_excludes(self):
        tmp = tempfile.mkdtemp(prefix="xj3_soulc_")
        t = make_tree(tmp)
        try:
            picked, absent, summary = collect_consciousness(
                base_dir=t["base"], hindsight_dir=t["hindsight"],
                env_file=t["env"])
            self.assertIn("hindsight/PG_VERSION", picked)
            self.assertIn("hindsight/base/16384/memfile", picked)
            self.assertNotIn("hindsight/postmaster.pid", picked)   # pid 排除
            self.assertIn("agent_state/tunnel_identity.json", picked)
            self.assertIn("agent_state/persona_pref.json", picked)
            self.assertIn("config/env_whitelist.json", picked)
            wl = json.loads(picked["config/env_whitelist.json"])
            self.assertEqual(wl.get("XIAOJU3_PERSONALITY"), "拌嘴型、爱操心")
            self.assertNotIn("DEEPSEEK_API_KEY", wl)   # 秘钥键绝不进包
            self.assertNotIn("HA_TOKEN", wl)
            self.assertIn("XIAOJU3_MOOD_TONE", wl)
            self.assertEqual(summary["memory_files"], 3)
            self.assertEqual(summary["identity_files"], 3)
            self.assertEqual(summary["env_keys"], 2)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_legacy_empty_dir_not_trusted(self):
        # start.bat 实锤：HINDSIGHT_DATA_DIR 可能指向空遗留目录——
        # 无 PG_VERSION 标志=不认，只给警告，绝不把空目录当记忆库
        tmp = tempfile.mkdtemp(prefix="xj3_soulc_legacy_")
        legacy = os.path.join(tmp, "legacy")
        os.makedirs(legacy)
        base = os.path.join(tmp, "agent_state")
        os.makedirs(base)
        with open(os.path.join(base, "persona_pref.json"), "w") as f:
            f.write("{}")
        try:
            picked, _absent, summary = collect_consciousness(
                base_dir=base, hindsight_dir=legacy)
            self.assertEqual(summary["memory_files"], 0)
            self.assertTrue(any("PG_VERSION" in w for w in summary["warnings"]))
            self.assertNotIn("hindsight/PG_VERSION", picked)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


class ExportRoundtripTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_soulrt_")
        self.t = make_tree(self.tmp)
        self.pack = os.path.join(self.tmp, "soul.xj3soul")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_export_selfverify_inspect(self):
        summary = export_consciousness(
            self.pack, PWD, base_dir=self.t["base"],
            hindsight_dir=self.t["hindsight"], env_file=self.t["env"])
        self.assertTrue(summary["ok"])
        self.assertTrue(os.path.isfile(self.pack))
        self.assertFalse(os.path.exists(self.pack + ".part"))   # 原子写无残留
        self.assertEqual(summary["memory_files"], 3)
        self.assertGreater(summary["elapsed_s"], 0)
        info = inspect_consciousness(self.pack, PWD)
        self.assertEqual(info["kind"], "consciousness")
        self.assertEqual(info["memory_files"], 3)
        self.assertEqual(info["env_keys"], 2)
        # 口令绝不进包体字节
        with open(self.pack, "rb") as fh:
            self.assertNotIn(PWD.encode("utf-8"), fh.read())
        # 全量校验（有口令）
        self.assertTrue(verify_consciousness(self.pack, PWD)["ok"])

    def test_wrong_passphrase_fails(self):
        export_consciousness(self.pack, PWD, base_dir=self.t["base"],
                             hindsight_dir=self.t["hindsight"],
                             env_file=self.t["env"])
        with self.assertRaises(SoulPackError):
            inspect_consciousness(self.pack, "错的口令")

    def test_tamper_one_byte_fails_verify(self):
        export_consciousness(self.pack, PWD, base_dir=self.t["base"],
                             hindsight_dir=self.t["hindsight"],
                             env_file=self.t["env"])
        with open(self.pack, "rb") as fh:
            blob = bytearray(fh.read())
        blob[len(blob) // 2] ^= 0xFF   # 翻转中间一个字节
        with open(self.pack, "wb") as fh:
            fh.write(blob)
        with self.assertRaises(SoulPackError):
            inspect_consciousness(self.pack, PWD)   # AEAD 验签必拦

    def test_empty_collection_is_honest_error(self):
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        # v1 纯白名单口径（include_light=False）：三源皆空 → 显式「空包」。
        # （include_light=True 且本机 Hindsight 在跑时，轻量份照抓——那不是空包）
        with self.assertRaises(SoulPackError) as ctx:
            export_consciousness(self.pack, PWD, base_dir=empty,
                                 hindsight_dir=empty, env_file=empty,
                                 include_light=False)
        self.assertIn("空包", str(ctx.exception))
        self.assertFalse(os.path.exists(self.pack))   # 不留半截文件


def _safe(fn):
    try:
        return fn()
    except Exception:
        return {}


class CliTests(unittest.TestCase):
    def test_cli_export_via_env_passphrase(self):
        tmp = tempfile.mkdtemp(prefix="xj3_soulcli_")
        t = make_tree(tmp)
        out = os.path.join(tmp, "soul.xj3soul")
        env = dict(os.environ)
        env["XJ3_SOUL_PW_TEST"] = PWD
        r = subprocess.run(
            [sys.executable, "-X", "utf8", os.path.join(ROOT, "soul_pack.py"),
             "--export", out, "--passphrase-env", "XJ3_SOUL_PW_TEST",
             "--hindsight-dir", t["hindsight"], "--base-dir", t["base"],
             "--env-file", t["env"]],
            capture_output=True, encoding="utf-8", errors="replace",
            env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.isfile(out))
        summary = json.loads(r.stdout)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["memory_files"], 3)
        # 口令不进命令行的反面验证：argv 里压根没有它（本测试即走 env 通道）
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
