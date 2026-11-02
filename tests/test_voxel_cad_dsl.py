# -*- coding: utf-8 -*-
"""Voxel-CAD DSL 校验器测试（预研产出件——批 1 动工时直接复用的契约锁）。

三关验证：①坐标夹紧 ②方块白名单 ③物料清单（诚实导出的数据基础）。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "_dev"))

from voxel_cad_dsl import BLOCK_WHITELIST, MAX_SIZE, parse_dsl


class DslClampTests(unittest.TestCase):
    """锚①：坐标超界夹紧（防幻觉坐标）。"""

    def test_clamp_positive_overflow(self):
        r = parse_dsl("L0: (99,99,99){stone}")
        self.assertEqual(r.blocks[(MAX_SIZE - 1, MAX_SIZE - 1, MAX_SIZE - 1)],
                         "stone")
        self.assertEqual(r.clamped, 3)

    def test_clamp_negative(self):
        r = parse_dsl("L0: (-5,0,0){stone}")
        self.assertEqual(r.blocks[(0, 0, 0)], "stone")
        self.assertEqual(r.clamped, 1)

    def test_in_bounds_no_clamp(self):
        r = parse_dsl("L0: (1,2,3){stone}")
        self.assertEqual(r.clamped, 0)
        self.assertEqual(r.blocks[(1, 2, 3)], "stone")


class DslWhitelistTests(unittest.TestCase):
    """锚②：方块白名单（防幻觉方块）。"""

    def test_known_block_accepted(self):
        r = parse_dsl("L0: (0,0,0){redstone_block}")
        self.assertEqual(r.blocks[(0, 0, 0)], "redstone_block")
        self.assertEqual(r.rejected, 0)

    def test_hallucinated_block_rejected(self):
        r = parse_dsl("L0: (0,0,0){unobtainium_magic_block}")
        self.assertEqual(r.blocks, {})
        self.assertEqual(r.rejected, 1, "幻觉方块必须拒绝")

    def test_case_insensitive(self):
        r = parse_dsl("L0: (0,0,0){STONE}")
        self.assertEqual(r.blocks[(0, 0, 0)], "stone")


class DslMaterialListTests(unittest.TestCase):
    """锚③：物料清单（虚实映射的诚实数据基础）。"""

    def test_material_count(self):
        r = parse_dsl(
            "L0: (0,0,0){stone} (1,0,0){stone} (2,0,0){glass}\n"
            "L1: (0,1,0){redstone_wire}")
        ml = r.material_list
        self.assertEqual(ml["stone"], 2)
        self.assertEqual(ml["glass"], 1)
        self.assertEqual(ml["redstone_wire"], 1)

    def test_multiline_parse(self):
        r = parse_dsl(
            "L0: (0,0,0){stone} (1,0,0){stone}\n"
            "L1: (0,1,0){glass}\n"
            "\n"   # 空行跳过
            "这不是有效行")   # 坏行进 errors 不崩
        self.assertEqual(len(r.blocks), 3)
        self.assertEqual(len(r.errors), 1)


class DslEdgeTests(unittest.TestCase):
    """边界：空输入/None/纯坏行=零崩溃（模型输出不可信原则）。"""

    def test_empty(self):
        for bad in ("", None, "完全不是 DSL 的文本！！！", "L0: (){}"):
            r = parse_dsl(bad)
            self.assertIsInstance(r.blocks, dict)

    def test_none_query_no_crash(self):
        r = parse_dsl(None)
        self.assertEqual(r.blocks, {})


if __name__ == "__main__":
    unittest.main()
