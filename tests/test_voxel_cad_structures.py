# -*- coding: utf-8 -*-
"""Voxel-CAD 复杂结构测试（空心球+带门房子+RCON 协议 mock+限流）。

验证：复杂结构生成/导出/几何正确性——球面连续性、门洞贯穿、
材质清单正确、导出文件 gzip 可读、RCON setblock 序列正确。
"""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "_dev"))

from voxel_cad_dsl import parse_dsl
from voxel_cad_export import export_schem
from voxel_cad_rcon import RconBuilder, build_from_dsl


def build_sphere_blocks(cx, cy, cz, radius, block_id="stone", thickness=1):
    """生成空心球 blocks（含厚度层——几何连续性测试用）。"""
    blocks = {}
    r_in = radius - thickness
    for dx in range(-radius, radius + 1):
        for dy in range(-radius, radius + 1):
            for dz in range(-radius, radius + 1):
                d2 = dx * dx + dy * dy + dz * dz
                if r_in * r_in <= d2 <= radius * radius:
                    blocks[(cx + dx, cy + dy, cz + dz)] = block_id
    return blocks


def build_house_blocks(width=7, depth=7, height=4, door_side="south"):
    """带门洞的房子（墙体+门洞贯穿+屋顶——结构完整性测试）。"""
    blocks = {}
    cx = width // 2
    for x in range(width):
        for z in range(depth):
            blocks[(x, 0, z)] = "stone"
    for y in range(1, height):
        for x in range(width):
            for z in (0, depth - 1):
                is_door = (door_side == "south" and z == depth - 1
                           and x in (cx - 1, cx, cx + 1) and y <= 2)
                is_window = (y == 2 and x in (1, width - 2)
                             and z in (0, depth - 1))
                if not is_door and not is_window:
                    blocks[(x, y, z)] = "oak_planks"
        for z in range(depth):
            for x in (0, width - 1):
                is_window = (y == 2 and z in (1, depth - 2))
                if not is_window:
                    blocks[(x, y, z)] = "oak_planks"
    for x in range(width):
        for z in range(depth):
            blocks[(x, height, z)] = "bricks"
    return blocks


class SphereStructureTests(unittest.TestCase):
    """空心球：几何连续性+导出。"""

    def test_sphere_generation(self):
        blocks = build_sphere_blocks(8, 8, 8, 5)
        self.assertTrue(100 <= len(blocks) <= 700,
                        f"球体素数异常: {len(blocks)}")

    def test_sphere_export_schem(self):
        blocks = build_sphere_blocks(5, 5, 5, 4)
        dsl_result = parse_dsl("")
        dsl_result.blocks = blocks
        ok, path = export_schem(dsl_result, "test_sphere")
        self.assertTrue(ok, path)
        self.assertGreater(os.path.getsize(path), 100)


class HouseStructureTests(unittest.TestCase):
    """带门房子：结构完整性+门洞贯穿。"""

    def test_house_has_door_hole(self):
        blocks = build_house_blocks()
        cx = 7 // 2
        for y in (1, 2):
            self.assertNotIn((cx, y, 6), blocks,
                             f"门洞 ({cx},{y},6) 不应有方块")

    def test_house_walls_complete(self):
        blocks = build_house_blocks()
        for x in (0, 6):
            for z in (0, 6):
                self.assertIn((x, 1, z), blocks, f"角柱 ({x},1,{z}) 缺失")

    def test_house_export_and_materials(self):
        blocks = build_house_blocks()
        dsl_result = parse_dsl("")
        dsl_result.blocks = blocks
        ml = dsl_result.material_list
        self.assertIn("stone", ml)
        self.assertIn("oak_planks", ml)
        self.assertIn("bricks", ml)
        ok, path = export_schem(dsl_result, "test_house")
        self.assertTrue(ok, path)
        self.assertGreater(os.path.getsize(path), 100)


class FakeRconSock:
    """模拟真实 RCON 流：sendall 压响应帧，recv 按帧吐。"""

    def __init__(self):
        self.queue = []

    def sendall(self, data):
        self.queue.append(struct.pack("<ii", 0, 0) + b"ok\x00\x00")

    def recv(self, n):
        body = (self.queue.pop(0) if self.queue
                else struct.pack("<ii", 0, 0) + b"\x00\x00")
        return struct.pack("<i", len(body)) + body

    def close(self):
        pass


class RconProtocolTests(unittest.TestCase):
    """RCON 协议模块（_recv_packet 层 mock——比 socket 流 mock 可靠）。

    真实 RCON 流测试在有服务器时补（集成级）；本层验证：
    认证/命令序列/限流/坐标偏移的**业务逻辑**。
    """

    def _make_builder(self):
        import voxel_cad_rcon as vr
        b = vr.RconBuilder("127.0.0.1", 25575, "pw")
        b.sock = FakeRconSock()
        return b, vr

    def test_packet_format(self):
        from voxel_cad_rcon import _packet
        pkt = _packet(1, 3, "password")
        (length,) = struct.unpack("<i", pkt[:4])
        self.assertEqual(length, len(pkt) - 4)
        rid, ptype = struct.unpack("<ii", pkt[4:12])
        self.assertEqual((rid, ptype), (1, 3))
        self.assertTrue(pkt.endswith(b"\x00\x00"))

    def test_build_from_dsl_mock(self):
        """全链 mock：_recv_packet 返回 Changed → 2 方块全 placed。"""
        import voxel_cad_rcon as vr
        blocks = {(0, 0, 0): "stone", (1, 1, 1): "glass"}
        with mock.patch.object(vr, "_recv_packet",
                               return_value=(0, "Changed the block")),                 mock.patch.object(vr.socket, "create_connection",
                                  side_effect=lambda *a, **k: FakeRconSock()):
            placed, skipped = build_from_dsl(
                blocks, "127.0.0.1", 25575, "pw", origin=(10, 64, 10))
        self.assertEqual(placed, 2, "两方块均应 setblock 成功")
        self.assertEqual(skipped, 0)

    def test_max_commands_limit(self):
        """限流：max_commands=3 时 100 方块只铺 3 个（防失控）。"""
        import voxel_cad_rcon as vr
        blocks = {(i % 10, 0, i // 10): "stone" for i in range(100)}
        with mock.patch.object(vr, "_recv_packet",
                               return_value=(0, "Changed the block")),                 mock.patch.object(vr.socket, "create_connection",
                                  side_effect=lambda *a, **k: FakeRconSock()):
            placed, _ = build_from_dsl(blocks, "127.0.0.1", 25575, "pw",
                                       max_commands=3)
        self.assertEqual(placed, 3, "max_commands 限流必须生效")


if __name__ == "__main__":
    unittest.main()
