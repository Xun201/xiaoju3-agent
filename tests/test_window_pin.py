# -*- coding: utf-8 -*-
"""窗口置顶（window_pin）探针：纯逻辑（筛选/单选切换）＋真 API 往返
（测试窗【永不显示】——创建即藏于屏幕外 -32000 且无 WS_VISIBLE，置顶/取消
只动 WS_EX_TOPMOST 位；全程零可见窗、零抢前台、零焦点动作）。
登记表用环境变量指向临时文件，不碰真实 _ops\\logs\\pinned_windows.json。"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["XJ3_PIN_REG"] = os.path.join(
    tempfile.gettempdir(), "seal_pin_probe_reg.json")
if os.path.isfile(os.environ["XJ3_PIN_REG"]):
    os.remove(os.environ["XJ3_PIN_REG"])

ASSERTS = []


def check(name, cond, detail=""):
    ASSERTS.append(bool(cond))
    print("ASSERT %s %s %s" % ("PASS" if cond else "FAIL", name, detail),
          flush=True)


import window_pin as wp  # noqa: E402

# ---- W1 行筛选（纯函数） ----
rows = [
    {"hwnd": 1, "title": "DS Bot", "pid": 100},
    {"hwnd": 2, "title": "", "pid": 101},                 # 无标题 → 滤
    {"hwnd": 3, "title": "设置", "pid": 102},
    {"hwnd": 4, "title": "我的探针", "pid": 999},          # 自己 → 滤
    {"hwnd": 5, "title": "Program Manager", "pid": 103},  # 精确排除 → 滤
]
kept = wp.filter_rows(rows, own_pid=999,
                      exclude_titles_exact=("Program Manager",))
check("W1.filter_rows", [r["hwnd"] for r in kept] == [1, 3],
      "kept=%s" % [r["hwnd"] for r in kept])

# ---- W2 单选切换决策（纯函数） ----
check("W2a.first_pin", wp.select_single_pin(None, 5) == (None, 5))
check("W2b.same_cancels", wp.select_single_pin(5, 5) == (5, None))
check("W2c.switch_moves", wp.select_single_pin(5, 7) == (5, 7))

# ---- W3-W6 真 API 往返（永不显示的隐藏窗口） ----
u32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x8

u32.SetWindowPos.argtypes = (wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                             ctypes.c_int, ctypes.c_int, wt.UINT)
u32.SetWindowPos.restype = wt.BOOL
u32.GetWindowLongW.argtypes = (wt.HWND, ctypes.c_int)
u32.GetWindowLongW.restype = ctypes.c_long


def make_hidden_window(title):
    """创建即隐藏（无 WS_VISIBLE）＋坐标 -32000：真实句柄但零可见。"""
    WS_OVERLAPPEDWINDOW = 0x00CF0000
    hwnd = u32.CreateWindowExW(
        0, "STATIC", title, WS_OVERLAPPEDWINDOW,
        -32000, -32000, 260, 160, None, None,
        k32.GetModuleHandleW(None), None)
    assert hwnd, "CreateWindowExW failed"
    return int(hwnd)


def topmost(hwnd):
    return bool(u32.GetWindowLongW(wt.HWND(hwnd), GWL_EXSTYLE) & WS_EX_TOPMOST)


h1 = make_hidden_window("seal_pin_probe_A")
h2 = make_hidden_window("seal_pin_probe_B")
try:
    check("W3a.hidden_not_visible", not u32.IsWindowVisible(wt.HWND(h1))
          and not u32.IsWindowVisible(wt.HWND(h2)))
    check("W3b.pre_state_clear", not topmost(h1) and not topmost(h2))

    ok, _m = wp.pin_window(h1, "探针窗A", 424242)
    reg = wp.load_reg() or {}
    check("W4.pin_sets_topmost", ok is True and topmost(h1)
          and int(reg.get("hwnd") or 0) == h1)

    ok, _m = wp.pin_window(h2, "探针窗B", 424243)
    reg = wp.load_reg() or {}
    check("W5.single_switch", (not topmost(h1)) and topmost(h2)
          and int(reg.get("hwnd") or 0) == h2,
          "换选自动放开旧窗")

    ok, _m = wp.unpin_window(h2)
    reg = wp.load_reg()
    check("W6.unpin_clears", ok is True and not topmost(h2) and reg is None)

    ok, _m = wp.pin_window(h2, "探针窗B", 424243)
    n = wp.unpin_all()
    check("W7.unpin_all", n == 1 and (not topmost(h2))
          and wp.load_reg() is None,
          "托盘退出路径：全部取消＋登记清空")

    # W8 枚举只读烟测：返回列表、字段齐全（不依赖老板屏幕上有什么）
    lst = wp.enumerate_windows()
    keys_ok = all(set(("hwnd", "title", "pid", "exe", "topmost"))
                  <= set(x) for x in lst)
    check("W8.enumerate_readonly", isinstance(lst, list) and keys_ok,
          "count=%d" % len(lst))
finally:
    for h in (h1, h2):
        try:
            u32.DestroyWindow(wt.HWND(h))
        except Exception:
            pass
    try:
        os.remove(os.environ["XJ3_PIN_REG"])
    except Exception:
        pass

n_pass = sum(1 for v in ASSERTS if v)
print("SUMMARY %d/%d PASS %s" % (n_pass, len(ASSERTS),
                                 "ALL_PASS" if n_pass == len(ASSERTS)
                                 else "HAS_FAIL"), flush=True)
sys.exit(0 if n_pass == len(ASSERTS) else 1)
