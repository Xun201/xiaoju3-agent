# -*- coding: utf-8 -*-
"""[批49+++] trust 误覆盖防呆锚（秘书工单④-3）。

2026-11-07 18:0x 事故：手工修声誉时把 trust（per-cap dict）覆盖为
float 1.0 → capability_view `.get()` 崩 → /api/mesh/devices 500 十秒。
防呆=load_registry 类型矫正。本锚用临时注册表文件复现"改前崩/改后不崩"。
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agent_state import mesh_registry as mr  # noqa: E402


class TrustTypeGuardTests(unittest.TestCase):
    def _with_bad_registry(self, entry):
        tmp = tempfile.mktemp(suffix=".json")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({entry["device"]: entry}, f)   # 键名=device 名，对齐真实注册表
        orig = mr.MESH_REGISTRY_FILE
        mr.MESH_REGISTRY_FILE = tmp
        self.addCleanup(lambda: (mr.__setattr__("MESH_REGISTRY_FILE", orig),
                                 os.path.exists(tmp) and os.remove(tmp)))

    def test_trust_float_no_crash(self):
        """trust=1.0（float）——改前 AttributeError 500；改后能力视图恒出。"""
        now = mr._now()
        self._with_bad_registry({
            "device": "orangepi-3b", "caps": ["sensor.poll"],
            "trust": 1.0,  # 事故形态
            "last_seen": now, "caps_expire_at": now + 600,
            "reputation": 0.5})
        view = mr.capability_view()   # 改前此处抛 AttributeError
        d = view["devices"][0]
        self.assertEqual(d["device"], "orangepi-3b")
        self.assertIn("sensor.poll", d["caps_effective"])  # 矫正后 self 直通

    def test_reputation_bad_type_normalized(self):
        """reputation=字符串 —— 矫正回 1.0，接口不崩。"""
        now = mr._now()
        self._with_bad_registry({
            "device": "d2", "caps": ["notify.push"], "trust": {},
            "last_seen": now, "caps_expire_at": now + 600,
            "reputation": "bad"})
        reg = mr.load_registry()
        self.assertEqual(reg["d2"]["reputation"], 1.0)

    def test_trust_rebuilt_from_caps_semantics(self):
        """trust 矫正按 caps 重建 self/pending 语义（认证级键=pending）。"""
        now = mr._now()
        self._with_bad_registry({
            "device": "d3", "caps": ["sensor.poll", "tts.local"],
            "trust": None,   # None 也算坏类型（or {} 兜底会吞掉 pending 语义）
            "last_seen": now, "caps_expire_at": now + 600})
        reg = mr.load_registry()
        self.assertEqual(reg["d3"]["trust"]["sensor.poll"], "self")
        self.assertEqual(reg["d3"]["trust"]["tts.local"], "pending")

    def test_save_registry_rejects_bad_trust_type(self):
        """[批49+++ 双保险] 写入时校验：trust=float → TypeError 拒落盘。"""
        import tempfile, os
        tmp = tempfile.mktemp(suffix=".json")
        orig = mr.MESH_REGISTRY_FILE
        mr.MESH_REGISTRY_FILE = tmp
        self.addCleanup(lambda: (mr.__setattr__("MESH_REGISTRY_FILE", orig),
                                 os.path.exists(tmp) and os.remove(tmp)))
        bad = {"orangepi-3b": {"device": "orangepi-3b", "caps": ["sensor.poll"],
                               "trust": 1.0, "reputation": 0.5}}   # 事故形态
        with self.assertRaises(TypeError):
            mr.save_registry(bad)
        self.assertFalse(os.path.exists(tmp))   # 坏数据未落盘

    def test_save_registry_rejects_bad_reputation_type(self):
        """reputation=字符串 → TypeError 拒落盘（双保险第二锚）。"""
        import tempfile, os
        tmp = tempfile.mktemp(suffix=".json")
        orig = mr.MESH_REGISTRY_FILE
        mr.MESH_REGISTRY_FILE = tmp
        self.addCleanup(lambda: (mr.__setattr__("MESH_REGISTRY_FILE", orig),
                                 os.path.exists(tmp) and os.remove(tmp)))
        bad = {"orangepi-3b": {"device": "orangepi-3b", "caps": [],
                               "trust": {}, "reputation": "high"}}
        with self.assertRaises(TypeError):
            mr.save_registry(bad)

    def test_save_registry_accepts_valid(self):
        """合法数据照常落盘（防呆不误伤）。"""
        import tempfile, os
        tmp = tempfile.mktemp(suffix=".json")
        orig = mr.MESH_REGISTRY_FILE
        mr.MESH_REGISTRY_FILE = tmp
        self.addCleanup(lambda: (mr.__setattr__("MESH_REGISTRY_FILE", orig),
                                 os.path.exists(tmp) and os.remove(tmp)))
        good = {"orangepi-3b": {"device": "orangepi-3b",
                                "caps": ["sensor.poll"],
                                "trust": {"sensor.poll": "self"},
                                "reputation": 1.1}}
        mr.save_registry(good)
        self.assertTrue(os.path.exists(tmp))


if __name__ == "__main__":
    unittest.main()
