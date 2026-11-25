# -*- coding: utf-8 -*-
"""格力空调红外协议（Gree AC）—— 本地发码用，零云端依赖。

协议来源：IRremoteESP8266 `ir_Gree.cpp` / `ir_Gree.h`（Apache-2.0），
校验算法同 Kelvinator 块校验（`ir_Kelvinator.cpp::calcBlockChecksum`）。

用途：小橘手机端把「开机/关机 + 模式 + 温度 + 风速」编码成 8 字节状态，
再展开成红外波形（38kHz 载波），交给 Android 的 ConsumerIrManager 发射。

状态位（字节内 LSB-first）：
  byte0: mode:3 | power:1 | fan:2 | swing_auto:1 | sleep:1
  byte1: temp:4 | timer_half_hr:1 | timer_tens_hr:2 | timer_enabled:1
  byte2: timer_hours:4 | turbo:1 | light:1 | model_a:1 | xfan:1
  byte3: :2 | temp_extra_f:1 | use_fahrenheit:1 | unknown1:4(=0b0101)
  byte4: swing_v:4 | swing_h:3 | :1
  byte5: display_temp:2 | ifeel:1 | unknown2:3(=0b100) | wifi:1 | :1
  byte6: (未使用)
  byte7: :2 | econo:1 | :1 | checksum:4
"""

MODE_AUTO = 0
MODE_COOL = 1
MODE_DRY = 2
MODE_FAN = 3
MODE_HEAT = 4
MODE_ECONO = 5

FAN_AUTO = 0
FAN_MIN = 1
FAN_MED = 2
FAN_MAX = 3

MIN_TEMP_C = 16
MAX_TEMP_C = 30
AUTO_TEMP_C = 25

SWING_LAST = 0
SWING_AUTO = 1
SWING_UP = 2
SWING_MIDDLE_UP = 3
SWING_MIDDLE = 4
SWING_MIDDLE_DOWN = 5
SWING_DOWN = 6

CARRIER_HZ = 38000
HDR_MARK = 9000
HDR_SPACE = 4500
BIT_MARK = 620
ONE_SPACE = 1600
ZERO_SPACE = 540
MSG_SPACE = 19980
BLOCK_FOOTER_BITS = (0, 1, 0)   # 3 位，MSB 先发

CHECKSUM_START = 10

MODE_NAMES = {MODE_AUTO: "自动", MODE_COOL: "制冷", MODE_DRY: "除湿",
              MODE_FAN: "送风", MODE_HEAT: "制热", MODE_ECONO: "节能"}
FAN_NAMES = {FAN_AUTO: "自动", FAN_MIN: "小风", FAN_MED: "中风", FAN_MAX: "大风"}


def block_checksum(state):
    """Kelvinator/Gree 块校验：低半字节前 4 字节 + 高半字节第 5~7 字节，模 16。"""
    total = CHECKSUM_START
    for b in state[:4]:
        total += b & 0x0F
    for b in state[4:7]:
        total += (b >> 4) & 0x0F
    return total & 0x0F


def build_state(power=False, mode=MODE_COOL, temp=26, fan=FAN_AUTO,
                swing_v=SWING_LAST, swing_auto=False, light=True,
                sleep=False, turbo=False, econo=False, xfan=False,
                wifi=False, model_a=None, temp_extra_f=False,
                use_fahrenheit=False):
    """按格力协议拼 8 字节状态（含自动修正与校验）。

    model_a: True=YAW1F 机型特征位；None=按 power 自动（YAW1F 开机置位）。
    """
    if not (MIN_TEMP_C <= temp <= MAX_TEMP_C):
        temp = min(MAX_TEMP_C, max(MIN_TEMP_C, temp))
    if mode == MODE_AUTO:
        temp = AUTO_TEMP_C
    if mode == MODE_DRY:
        fan = FAN_MIN

    if model_a is None:
        model_a = bool(power)

    st = bytearray(8)
    st[0] = ((mode & 0x07) | ((1 if power else 0) << 3) |
             ((fan & 0x03) << 4) | ((1 if swing_auto else 0) << 6) |
             ((1 if sleep else 0) << 7))
    st[1] = (temp - MIN_TEMP_C) & 0x0F
    st[2] = ((1 if turbo else 0) << 4) | ((1 if light else 0) << 5) | \
            ((1 if model_a else 0) << 6) | ((1 if xfan else 0) << 7)
    st[3] = ((1 if temp_extra_f else 0) << 2) | \
            ((1 if use_fahrenheit else 0) << 3) | (0b0101 << 4)
    st[4] = (swing_v & 0x0F)
    st[5] = (0b100 << 3) | ((1 if wifi else 0) << 6)
    st[6] = 0
    st[7] = ((1 if econo else 0) << 2) | (block_checksum(st) << 4)
    return bytes(st)


def _bits_msb(value, nbits):
    return [(value >> (nbits - 1 - i)) & 1 for i in range(nbits)]


def state_to_pattern(state):
    """8 字节状态 → ConsumerIrManager 用的波形列表（微秒：亮、灭、亮、灭…）。

    结构：头 + 前 4 字节 + 块尾(010) + 620/19980 +
          后 4 字节 + 块尾 + 620/19980
    """
    if len(state) != 8:
        raise ValueError("格力状态必须是 8 字节")

    pattern = [HDR_MARK, HDR_SPACE]

    def emit_byte(b):
        for bit in _bits_msb(b, 8):
            pattern.append(BIT_MARK)
            pattern.append(ONE_SPACE if bit else ZERO_SPACE)

    def emit_footer():
        for bit in BLOCK_FOOTER_BITS:
            pattern.append(BIT_MARK)
            pattern.append(ONE_SPACE if bit else ZERO_SPACE)
        pattern.append(BIT_MARK)
        pattern.append(MSG_SPACE)

    for b in state[:4]:
        emit_byte(b)
    emit_footer()
    for b in state[4:]:
        emit_byte(b)
    emit_footer()
    return pattern


def build_command(power=None, mode=MODE_COOL, temp=26, fan=FAN_AUTO,
                  swing_v=SWING_LAST, **kw):
    """生成一条可发射的格力空调命令：返回 (state, pattern)。"""
    st = build_state(power=bool(power), mode=mode, temp=temp, fan=fan,
                     swing_v=swing_v, **kw)
    return st, state_to_pattern(st)


def describe(state):
    """人话描述（给回执/日志用）。"""
    b0, b1 = state[0], state[1]
    mode = b0 & 0x07
    power = (b0 >> 3) & 1
    fan = (b0 >> 4) & 0x03
    temp = (b1 & 0x0F) + MIN_TEMP_C
    return {
        "power": bool(power),
        "mode": MODE_NAMES.get(mode, str(mode)),
        "temp": temp,
        "fan": FAN_NAMES.get(fan, str(fan)),
        "checksum_ok": (state[7] >> 4) == block_checksum(state),
        "hex": state.hex(),
    }
