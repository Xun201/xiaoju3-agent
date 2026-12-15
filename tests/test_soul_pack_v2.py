# -*- coding: utf-8 -*-
"""批206 v2：轻量记忆 JSONL＋读取/检索/导入 测试（小样本注入，不真连主库写）。

覆盖：
- build_light_jsonl：正常/meta 行/超体积截断（只留最近 N 条并如实写 meta）；
- fetch_light_entries 真读（Hindsight 在跑时，只读 GET；未起则 skipTest）；
- 导出带轻量份 → read_light_memory 条数/最早最晚 → 检索命中与未命中
  （标点归一：关键词带句号也能命中）；
- import_consciousness：全新目录落位、pg0 件只进暂存区不直写、按时间合并
  （本地较新保留+记冲突）、轻量份回读条数、坏包不碰目标目录。"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import soul_pack
from soul_pack import (LIGHT_MEMORY_PATH, SoulPackError, build_light_jsonl,
                       export_consciousness, import_consciousness,
                       read_light_memory, search_light_memory)

PWD = "意识口令-v2#1"


def _make_tree(tmp):
    hg = os.path.join(tmp, "hindsight_data")
    os.makedirs(os.path.join(hg, "base", "16384"))
    os.makedirs(os.path.join(hg, "global"))
    with open(os.path.join(hg, "PG_VERSION"), "w") as f:
        f.write("16\n")
    with open(os.path.join(hg, "base", "16384", "memfile"), "wb") as f:
        f.write(os.urandom(2048))
    base = os.path.join(tmp, "agent_state")
    os.makedirs(base)
    with open(os.path.join(base, "persona_pref.json"), "w") as f:
        f.write('{"tone":"拌嘴型"}')
    env = os.path.join(tmp, ".env")
    with open(env, "w", encoding="utf-8") as f:
        f.write("XIAOJU3_PERSONALITY=拌嘴型\nXIAOJU3_MOOD_TONE=自来熟\n")
    return {"hindsight": hg, "base": tmp, "env": env}


ENTRIES = [
    {"id": "id-1", "text": "最近脑袋有点疼，总是低头看手机。",
     "created_at": "2026-12-01T08:00:00+00:00", "tags": []},
    {"id": "id-2", "text": "老板喜欢拌嘴型的相处方式，别太客气。",
     "created_at": "2026-12-03T09:30:00+00:00", "tags": ["preference"]},
    {"id": "id-3", "text": "每周五记得给绿萝浇水。",
     "created_at": "2026-12-05T18:00:00+00:00", "tags": []},
]


class BuildJsonlTests(unittest.TestCase):
    def test_normal_meta_and_lines(self):
        blob, kept, meta = build_light_jsonl(ENTRIES)
        lines = blob.decode("utf-8").splitlines()
        self.assertEqual(len(lines), len(ENTRIES) + 1)   # meta 行 + 3 条
        self.assertFalse(meta["truncated"])
        self.assertEqual(meta["kept"], 3)
        first = json.loads(lines[1])
        self.assertEqual(first["id"], "id-1")
        self.assertIn("低头看手机", first["text"])

    def test_truncation_keeps_recent_and_honest_meta(self):
        many = [dict(ENTRIES[0], id="id-%d" % i,
                     text="x" * 500,
                     created_at="2026-12-%02dT00:00:00" % (i % 28 + 1))
                for i in range(60)]
        blob, kept, meta = build_light_jsonl(many, max_bytes=3000)
        self.assertTrue(meta["truncated"])
        self.assertLess(meta["kept"], meta["total"])
        self.assertEqual(meta["total"], 60)
        lines = blob.decode("utf-8").splitlines()
        first = json.loads(lines[0])
        self.assertTrue(first["_meta"]["truncated"])
        # 行数 = meta + kept
        self.assertEqual(len(lines) - 1, meta["kept"])
        # 保留的是最近（created_at 最大）
        self.assertEqual(max(e["created_at"] for e in kept),
                         max(e["created_at"] for e in many))


class FetchRealTests(unittest.TestCase):
    def test_fetch_real_readonly(self):
        """真读 Hindsight（只读 GET）：在跑→条目有正文；未起→skip（如实）。"""
        import urllib.request
        try:
            with urllib.request.urlopen(
                    "http://127.0.0.1:9077/health", timeout=3) as resp:
                health = json.loads(resp.read().decode("utf-8"))
            if health.get("status") != "healthy":
                self.skipTest("Hindsight 非 healthy，跳过真读")
        except Exception:
            self.skipTest("Hindsight 未在跑，跳过真读（只读探活也算访问）")
        entries = soul_pack.fetch_light_entries()
        self.assertGreater(len(entries), 0)
        sample = entries[0]
        self.assertIn("id", sample)
        self.assertIn("text", sample)
        self.assertIn("created_at", sample)


class ExportReadSearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_soulv2_")
        self.t = _make_tree(self.tmp)
        self.pack = os.path.join(self.tmp, "soul.xj3soul")
        export_consciousness(self.pack, PWD, base_dir=self.t["base"],
                             hindsight_dir=self.t["hindsight"],
                             env_file=self.t["env"],
                             light_entries=ENTRIES)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_light_roundtrip_count_and_times(self):
        light = read_light_memory(self.pack, PWD)
        self.assertEqual(light["count"], 3)
        self.assertEqual(light["earliest"], "2026-12-01T08:00:00+00:00")
        self.assertEqual(light["latest"], "2026-12-05T18:00:00+00:00")
        self.assertFalse(light["meta"]["truncated"])

    def test_search_hit_and_miss(self):
        hit = search_light_memory(self.pack, PWD, "低头看手机。")
        self.assertEqual(hit["count"], 1)
        self.assertEqual(hit["hits"][0]["id"], "id-1")
        # 标点归一：关键词带标点同样命中
        hit2 = search_light_memory(self.pack, PWD, "喜欢拌嘴型的相处方式。")
        self.assertEqual(hit2["count"], 1)
        miss = search_light_memory(self.pack, PWD, "不存在的记忆内容")
        self.assertEqual(miss["count"], 0)

    def test_light_in_pack_not_missing(self):
        light = read_light_memory(self.pack, PWD)
        self.assertTrue(light["entries"])


class ImportMergeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="xj3_soulimp_")
        self.t = _make_tree(self.tmp)
        self.pack = os.path.join(self.tmp, "soul.xj3soul")
        export_consciousness(self.pack, PWD, base_dir=self.t["base"],
                             hindsight_dir=self.t["hindsight"],
                             env_file=self.t["env"],
                             light_entries=ENTRIES)
        self.target = os.path.join(self.tmp, "target")
        os.makedirs(self.target)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_import_fresh_and_pg_staged(self):
        report = import_consciousness(self.pack, PWD, self.target)
        # pg0 件只进暂存区
        self.assertIsNotNone(report["staging_dir"])
        self.assertTrue(os.path.isfile(os.path.join(
            report["staging_dir"], "PG_VERSION")))
        self.assertFalse(os.path.exists(os.path.join(
            self.target, "hindsight", "PG_VERSION")))
        # 身份/性格就地落位
        self.assertTrue(os.path.isfile(os.path.join(
            self.target, "agent_state", "persona_pref.json")))
        # 轻量份回读条数 = meta + 3 条
        self.assertEqual(report["light_memory"]["lines"], 4)
        self.assertTrue(os.path.isfile(report["light_memory"]["path"]))
        self.assertEqual(report["errors"], [])   # 全新导入无错误
        self.assertIn("暂存区", report["staging_note"])

    def test_import_merge_keeps_local_newer(self):
        import time as _t
        newer = os.path.join(self.target, "agent_state", "persona_pref.json")
        os.makedirs(os.path.dirname(newer))
        with open(newer, "w", encoding="utf-8") as f:
            f.write('{"tone":"本地改过的新版"}')
        future = _t.time() + 86400 * 30   # 本地 mtime 设为未来=比包内快照新
        os.utime(newer, (future, future))
        report = import_consciousness(self.pack, PWD, self.target)
        kept_paths = [k["path"] for k in report["kept_local"]]
        self.assertIn("agent_state/persona_pref.json", kept_paths)
        with open(newer, encoding="utf-8") as f:
            self.assertIn("本地改过的新版", f.read())
        self.assertTrue(any("persona_pref.json" in c
                            for c in report["conflicts"]))

    def test_import_makes_backups_for_overwrites(self):
        # 先造一个「本地较旧」的目标文件（mtime 早于包 created）
        older = os.path.join(self.target, "agent_state", "persona_pref.json")
        os.makedirs(os.path.dirname(older))
        with open(older, "w", encoding="utf-8") as f:
            f.write('{"tone":"旧版"}')
        old_ts = 1000000000   # 2001 年（远早于包 created）
        os.utime(older, (old_ts, old_ts))
        report = import_consciousness(self.pack, PWD, self.target)
        self.assertNotIn("agent_state/persona_pref.json",
                         report["kept_local"])
        baks = [b for b in report["backups"]
                if "persona_pref.json" in b]
        self.assertTrue(baks, "被覆盖文件必须有 .bak-soulrestore 备份")
        with open(baks[0], encoding="utf-8") as f:
            self.assertIn("旧版", f.read())

    def test_corrupt_pack_leaves_target_untouched(self):
        with open(self.pack, "rb") as fh:
            blob = bytearray(fh.read())
        blob[len(blob) // 2] ^= 0xFF
        with open(self.pack, "wb") as fh:
            fh.write(blob)
        with self.assertRaises(SoulPackError):
            import_consciousness(self.pack, PWD, self.target)
        self.assertFalse(os.path.exists(
            os.path.join(self.target, "agent_state")),
            "坏包导入必须零写入（目标目录不得被创建）")


if __name__ == "__main__":
    unittest.main()
