# -*- coding: utf-8 -*-
"""隧道客户端空闲重连锚（2026-11-25 事故：断链 12 小时无一次重连）。

事故实录：板端 relay 2026-11-25 03:27:47 报「心跳超时(16s 无PONG/无帧) →
移除路由表并广播 OFFLINE → WS 连接结束」，而 PC 端 ws.receive() 只在
asyncio.TimeoutError 上 continue，半开连接下永不判死——12 小时 devices 恒 0。

本锚锁三件事：①纯函数判定正确；②env 覆盖有护栏；③判定真的接进了接收循环
（不是只写个没人调的函数）。
"""
import importlib.util
import os
import re
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(PROJECT_ROOT, "tunnel_client.py")


def _load():
    spec = importlib.util.spec_from_file_location("tunnel_client_anchor", SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, PROJECT_ROOT)
    spec.loader.exec_module(mod)
    return mod


def test_idle_predicate():
    tc = _load()
    f = tc.should_reconnect_idle
    assert f(None, 100.0, 45.0) is False          # 没有起点不判
    assert f(0.0, 44.9, 45.0) is False            # 未到上限
    assert f(0.0, 45.0, 45.0) is True             # 正好到上限即判
    assert f(0.0, 60.0, 45.0) is True
    assert f(0.0, 10.0, None) is False            # 上限缺失不误伤
    print("[PASS] 空闲判定纯函数 5 条")


def test_idle_limit_env():
    tc = _load()
    assert tc.idle_limit_sec({}) == tc.IDLE_RECONNECT_SEC
    assert tc.idle_limit_sec({"XIAOJU3_TUNNEL_IDLE_SEC": "60"}) == 60.0
    assert tc.idle_limit_sec({"XIAOJU3_TUNNEL_IDLE_SEC": "abc"}) == tc.IDLE_RECONNECT_SEC
    assert tc.idle_limit_sec({"XIAOJU3_TUNNEL_IDLE_SEC": "5"}) == tc.IDLE_RECONNECT_SEC
    assert tc.IDLE_RECONNECT_SEC >= 30, "空闲上限不能小于服务端心跳量级"
    print("[PASS] env 覆盖护栏 5 条")


def test_loop_is_wired():
    with open(SRC, encoding="utf-8") as f:
        src = f.read()
    # TimeoutError 分支里必须既有空闲判定、又有断开重连的跳出
    m = re.search(r"except asyncio\.TimeoutError:\s*\n(.{0,600}?)continue",
                  src, re.S)
    assert m, "接收循环的 TimeoutError 分支取不到"
    frag = m.group(1)
    assert "should_reconnect_idle(" in frag, "空闲判定没有接进接收循环"
    assert "break" in frag, "判死后没有跳出内层循环（等于不重连）"
    assert "_log(" in frag, "断链重连没有留日志（下次又会静默 12 小时）"
    # 每收到一帧都要刷新计时，否则会把「一直在收帧」误判成空闲
    assert "last_rx = time.monotonic()" in src
    print("[PASS] 接线检查：判定->日志->break + 收帧刷新计时")


if __name__ == "__main__":
    test_idle_predicate()
    test_idle_limit_env()
    test_loop_is_wired()
    print("TUNNEL_IDLE_RECONNECT_ANCHOR_OK")
