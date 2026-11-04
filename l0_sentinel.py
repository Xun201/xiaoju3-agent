#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""香橙派 L0 哨兵（T-05，多端架构 L0 边缘存在）。

定位（_dev/docs/多端功能文档.md §2.5 / 多端架构设计文档 §能力分级）：
不跑大脑，只做哨兵——设备心跳 + 网络探活 + 云隧道中继（可选）。

明确不做（算力红线 RK3566 4GB）：本地 LLM、本地 OCR、QQ 宿主、桌宠、
语音唤醒；不起 5003。

依赖：仅 stdlib + tunnel_client/relay_crypto（Py3.8 兼容）。
配置（env）：
  XJ3_MASTER_URL   主控地址（默认 http://127.0.0.1:5003）
  XJ3_L0_INTERVAL  心跳间隔秒（默认 30）
  XJ3_PROBE_HOST/PORT  外网探活目标（默认 223.5.5.5:443）
  XJ3_RELAY_URL 等隧道 env —— 配齐才起隧道线程（缺省=纯心跳模式）

运行：python l0_sentinel.py   （或 bash start_linux.sh --l0）
"""
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request

import tunnel_client

_MASTER_URL = os.environ.get("XJ3_MASTER_URL", "http://127.0.0.1:5003").rstrip("/")
_INTERVAL = int(os.environ.get("XJ3_L0_INTERVAL", "30"))
_PROBE_HOST = os.environ.get("XJ3_PROBE_HOST", "223.5.5.5")
_PROBE_PORT = int(os.environ.get("XJ3_PROBE_PORT", "443"))

_CAPS = {
    "device": "orangepi-3b",
    "level": "L0",
    "caps": ["heartbeat", "net_probe", "tunnel_relay"],
}


def probe_net(timeout=4):
    """外网探活：TCP 握手成功=True。不做 DNS/HTTP 花活（L0 极简）。"""
    try:
        s = socket.create_connection((_PROBE_HOST, _PROBE_PORT), timeout=timeout)
        s.close()
        return True
    except OSError:
        return False


def send_heartbeat(net_ok):
    """POST 心跳到主控 /api/l0/heartbeat。失败原样抛出（绝不伪造成功）。"""
    payload = dict(_CAPS)
    payload["net_ok"] = net_ok
    payload["ts"] = int(time.time())
    req = urllib.request.Request(
        _MASTER_URL + "/api/l0/heartbeat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    print(f"🍊 L0 哨兵上线：主控={_MASTER_URL} 间隔={_INTERVAL}s "
          f"探活={_PROBE_HOST}:{_PROBE_PORT}")
    tunnel_ok = tunnel_client.start_background()
    print("🛰️ 隧道：" + ("已启动" if tunnel_ok
                        else "未配置/未启动（纯心跳模式，非错误）"))

    fail_streak = 0
    backoff = _INTERVAL           # S1-3（2026-11-04 老板令）：失败退避实际间隔
    _MAX_BACKOFF = int(os.environ.get("XJ3_L0_MAX_BACKOFF", "600"))
    while True:
        net_ok = probe_net()
        if not net_ok:
            print(f"⚠️ 外网探活失败（{_PROBE_HOST}:{_PROBE_PORT} 不通）")
        try:
            resp = send_heartbeat(net_ok)
            if fail_streak:
                print(f"✅ 心跳恢复（此前连败 {fail_streak} 次，已按基础间隔恢复）")
            fail_streak = 0
            backoff = _INTERVAL
            print(f"💓 心跳 OK net={'up' if net_ok else 'down'} "
                  f"主控应答={resp if resp else '(空)'}")
        except urllib.error.HTTPError as e:
            fail_streak += 1
            print(f"❌ 主控拒绝心跳：HTTP {e.code}（{e.reason}）。"
                  f"若 404=主控未实现 /api/l0/heartbeat 接收端，需主控侧补齐")
        except (urllib.error.URLError, OSError, ValueError) as e:
            fail_streak += 1
            print(f"❌ 心跳失败（第{fail_streak}连败）：{e!r}")
        # S1-3 退避（2026-11-04 老板令）：连败时间隔翻倍递增，封顶
        # XJ3_L0_MAX_BACKOFF（默认 600s）——PC 关机/主控离线时哨兵
        # 绝不疯发包；一旦成功立即回基础间隔 _INTERVAL。
        if fail_streak:
            backoff = min(backoff * 2, _MAX_BACKOFF)
            print(f"⏳ 下次心跳 {backoff}s 后（连败退避中，封顶 {_MAX_BACKOFF}s）")
            time.sleep(backoff)
        else:
            time.sleep(_INTERVAL)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n🍊 L0 哨兵下线")
        sys.exit(0)
