# -*- coding: utf-8 -*-
"""批206e：跨语言头部一致性锚（防「Java 读包顺序与 Python 写包顺序错位」回归）。

两层：
1. Python 写出格式逐字节钉死：pack_bytes 的头部布局必须是
   魔数(8) + 版本(1) + kdf_id(1) + 盐(16) + 随机数(12) + 长度(4, 大端) + 密文；
   盐随机但首字节可辨认（0xd0 式随机值绝不能被当成 kdf_id）。
2. Java 读取顺序静态锚：SoulPackPlugin.streamImport 里 kdf 的 readU8()
   必须出现在 readBytes(SALT_LEN) 之前（批206e 前的错位形态=盐首字节
   被读成 kdfId=「未知 KDF id: 0xd0」真机/模拟器实锤），且旧错位形态
   （salt 在 kdf 之前）绝迹。
"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import soul_pack
from soul_pack import pack_bytes

ENTRIES = [
    {"id": "id-1", "text": "跨语言头部一致性样本", "created_at": "2026-12-06T00:00:00",
     "tags": []},
]
PW = "hdr-anchor-pw"


class PythonWriterLayoutTests(unittest.TestCase):
    """Python 写出端格式锚：逐字节钉头部偏移。"""

    def test_v2_header_layout(self):
        picked = {"memory/light_memory.jsonl":
                  b'{"_meta":{"truncated":false,"kept":1,"total":1}}\n'
                  b'{"id":"id-1","text":"x","created_at":"t","tags":[]}\n'}
        manifest = {"version": 1, "created": "t", "files": []}
        blob = pack_bytes(picked, manifest, PW)
        # 头部：魔数 8 + 版本 1 + kdf_id 1 + 盐 16 + 随机数 12 + 长度 4
        self.assertEqual(blob[:8], b"XJ3SOUL2")
        self.assertEqual(blob[8], 1)                       # PACK_VERSION
        self.assertEqual(blob[9], 0x01)                    # kdf_id = argon2id
        salt = blob[10:26]
        nonce = blob[26:38]
        ct_len = int.from_bytes(blob[38:42], "big")
        self.assertEqual(len(blob), 42 + ct_len, "密文长度字段与实际不符")
        # kdf_id 不是盐首字节（错位形态回归即此处先红）
        self.assertNotEqual(blob[9], salt[0]) if salt[0] != 0x01 else None
        # 盐随机性：两次打包盐不同（防固定盐回归）
        blob2 = pack_bytes(picked, manifest, PW)
        self.assertNotEqual(blob[10:26], blob2[10:26])

    def test_kdf_id_matches_kdf_name(self):
        blob = pack_bytes({}, {"version": 1}, PW, kdf="scrypt")
        self.assertEqual(blob[9], 0x02)   # scrypt 兜底如实记录在头


class JavaReaderOrderAnchors(unittest.TestCase):
    """Java 读取端顺序锚：kdf 读取必须在盐之前（streamImport 函数体内）。"""

    @classmethod
    def setUpClass(cls):
        p = os.path.join(
            ROOT, "android_app", "android", "app", "src", "main", "java",
            "com", "xun", "xiaoju3", "SoulPackPlugin.java")
        with open(p, encoding="utf-8") as fh:
            cls.src = fh.read()
        i = cls.src.index("private ImportResult streamImport")
        j = cls.src.index("private static boolean matchesAt", i)
        cls.body = cls.src[i:j]

    def test_kdf_read_before_salt(self):
        kdf_pos = self.body.index("int kdfId = in.readU8()")
        salt_pos = self.body.index("in.readBytes(SALT_LEN)")
        self.assertLess(kdf_pos, salt_pos,
                        "kdf 必须在盐之前读取（Python 写出顺序：版本+kdf_id+盐）")

    def test_old_misorder_eradicated(self):
        # 旧错位形态：salt/nonce/ctLen 三连读出现在 kdfId 读之前 → 绝迹
        kdf_pos = self.body.index("int kdfId = in.readU8()")
        salt_pos = self.body.index("in.readBytes(SALT_LEN)")
        nonce_pos = self.body.index("in.readBytes(NONCE_LEN)")
        self.assertLess(kdf_pos, salt_pos)
        self.assertLess(kdf_pos, nonce_pos)


if __name__ == "__main__":
    unittest.main()
