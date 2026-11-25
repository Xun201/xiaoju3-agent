# -*- coding: utf-8 -*-
"""格力空调红外协议（ir_remote.Gree）测试锚。

锚点来自 IRremoteESP8266 的协议定义（ir_Gree.cpp/h、ir_Kelvinator.cpp）
——不是拍脑袋的数：位域位置、时序常量、校验算法均可逐项对上。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ir_remote as ir


def test_reset_state_matches_upstream():
    """上游 stateReset（Auto/25℃/Light on/unknown 位）应还原成这 8 字节。"""
    st = ir.build_state(power=False, mode=ir.MODE_AUTO, light=True)
    assert st == bytes([0x00, 0x09, 0x20, 0x50, 0x00, 0x20, 0x00, 0x50]), st.hex()
    assert ir.block_checksum(st) == (st[7] >> 4)


def test_checksum_always_valid():
    for temp in range(16, 31):
        for mode in (ir.MODE_COOL, ir.MODE_HEAT, ir.MODE_DRY, ir.MODE_FAN):
            st = ir.build_state(power=True, mode=mode, temp=temp)
            assert (st[7] >> 4) == ir.block_checksum(st), (mode, temp)


def test_power_on_sets_power_and_model_a_bits():
    on = ir.build_state(power=True, mode=ir.MODE_COOL, temp=26)
    off = ir.build_state(power=False, mode=ir.MODE_COOL, temp=26)
    assert (on[0] >> 3) & 1 == 1        # power 位
    assert (on[2] >> 6) & 1 == 1        # YAW1F 机型位随开机置位
    assert (off[0] >> 3) & 1 == 0
    assert (off[2] >> 6) & 1 == 0


def test_temperature_encoding():
    st = ir.build_state(power=True, mode=ir.MODE_COOL, temp=26)
    assert (st[1] & 0x0F) == 26 - 16    # 26℃ → 10
    st16 = ir.build_state(power=True, mode=ir.MODE_COOL, temp=16)
    assert (st16[1] & 0x0F) == 0


def test_temperature_clamped():
    assert (ir.build_state(power=True, mode=ir.MODE_COOL, temp=10)[1] & 0x0F) == 0
    assert (ir.build_state(power=True, mode=ir.MODE_COOL, temp=40)[1] & 0x0F) == 14


def test_auto_mode_locks_25():
    st = ir.build_state(power=True, mode=ir.MODE_AUTO, temp=30)
    assert (st[1] & 0x0F) == 25 - 16


def test_dry_mode_locks_fan_min():
    st = ir.build_state(power=True, mode=ir.MODE_DRY, temp=25, fan=ir.FAN_MAX)
    assert (st[0] >> 4) & 0x03 == ir.FAN_MIN


def test_mode_and_fan_bits():
    st = ir.build_state(power=True, mode=ir.MODE_HEAT, temp=20, fan=ir.FAN_MAX)
    assert (st[0] & 0x07) == ir.MODE_HEAT
    assert (st[0] >> 4) & 0x03 == ir.FAN_MAX


def test_pattern_shape():
    st, pat = ir.build_command(power=True, mode=ir.MODE_COOL, temp=26)
    # 头 2 + 数据 32*2*2 + 每块尾 (3*2+2) * 2
    assert len(pat) == 2 + 64 + 8 + 64 + 8
    assert pat[0] == ir.HDR_MARK and pat[1] == ir.HDR_SPACE
    assert all(isinstance(x, int) and x > 0 for x in pat)


def test_pattern_bit_timings():
    st = ir.build_state(power=True, mode=ir.MODE_COOL, temp=26)
    pat = ir.state_to_pattern(st)
    marks = pat[0::2]
    spaces = pat[1::2]
    assert all(m in (ir.BIT_MARK,) for m in marks[1:])   # 除头之外都是 620
    assert set(spaces) <= {ir.HDR_SPACE, ir.ONE_SPACE, ir.ZERO_SPACE, ir.MSG_SPACE}


def test_describe_roundtrip():
    st, _ = ir.build_command(power=True, mode=ir.MODE_COOL, temp=24, fan=ir.FAN_MED)
    d = ir.describe(st)
    assert d["power"] is True
    assert d["mode"] == "制冷"
    assert d["temp"] == 24
    assert d["fan"] == "中风"
    assert d["checksum_ok"] is True


def test_reject_wrong_state_length():
    try:
        ir.state_to_pattern(b"\x00" * 4)
    except ValueError:
        pass
    else:
        raise AssertionError("短状态必须拒绝")
