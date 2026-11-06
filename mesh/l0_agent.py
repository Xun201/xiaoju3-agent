#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""L0 agent（M1 脊柱期）——香橙派 3B 设备代理。

部署到香橙派后常驻运行，完成三件事：
  1. 注册：POST /api/mesh/register（caps 能力键 + res 资源余量 + TTL）
  2. 心跳：每 30s POST /api/l0/heartbeat（带 caps_hash 指纹——
     与注册表一致时只续 last_seen 省流；PC 回 full_sync=True 时
     下轮心跳自动重注册全量）
  3. 断网缓冲退避：连不上 PC 时指数退避（30s→60s→120s 上限 300s），
     恢复后立即重试

用法（香橙派上）：
  python3 l0_agent.py --pc http://198.18.0.x:5003 --device orangepi-3b
  # 建议配合 systemd：见 docs/DEPLOY_ARM64.md

依赖：仅 Python 3 标准库（urllib）——香橙派零 pip 依赖开箱即用。
"""
import argparse
import json
import time
import urllib.error
import urllib.request

# 本机能力声明（大当家拍板的 6 键白名单内自选）
CAPS = ["sensor.poll", "timer.cron", "notify.push", "io.gpio"]


def _post(pc, path, payload, timeout=8):
    req = urllib.request.Request(
        pc.rstrip("/") + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _read_res():
    """本机资源余量（尽力而为——读不到就报空，注册表容忍缺键）。"""
    res = {}
    try:
        with open("/proc/loadavg") as f:
            res["load1"] = float(f.read().split()[0])
    except Exception:
        pass
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    res["mem_free_mb"] = int(line.split()[1]) // 1024
                    break
    except Exception:
        pass
    try:
        st = os_statvfs("/")
        res["disk_free_mb"] = st.f_bavail * st.f_frsize // (1024 * 1024)
    except Exception:
        pass
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            res["cpu_temp_c"] = round(int(f.read().strip()) / 1000.0, 1)
    except Exception:
        pass
    return res


def os_statvfs(path):
    import os
    return os.statvfs(path)


def net_ok():
    """外网连通探测（心跳 net_ok 位——PC 侧判断 Pi 是否断外网）。"""
    try:
        urllib.request.urlopen("http://connect.rom.miui.com/generate_204",
                                timeout=4)
        return True
    except Exception:
        return False


def register_full(pc, device, args):
    payload = {
        "device": device,
        "caps": CAPS,
        "res": _read_res(),
        "ttl": 86400,
        "autonomy": "local_automaton",   # 大当家边界：本地自动机
        "level": "L0",
        "meta": {"hostname": device, "agent": "l0_agent.py M1"},
    }
    resp = _post(pc, "/api/mesh/register", payload)
    if resp.get("code") == 200:
        data = resp.get("data") or {}
        rejected = data.get("rejected_caps") or []
        if rejected:
            print(f"[warn] 以下能力键被 PC 拒绝（不在白名单）: {rejected}")
        return data.get("caps_hash")
    raise RuntimeError(f"注册失败: {resp}")


def heartbeat(pc, device, caps_hash_v):
    payload = {
        "device": device,
        "net_ok": net_ok(),
        "level": "L0",
        "caps": CAPS,
        "caps_hash": caps_hash_v,
        "res": _read_res(),
    }
    resp = _post(pc, "/api/l0/heartbeat", payload)
    return resp


def main():
    ap = argparse.ArgumentParser(description="小橘3号 L0 设备代理（M1）")
    ap.add_argument("--pc", required=True, help="PC 主控地址 http://ip:5003")
    ap.add_argument("--device", default="orangepi-3b", help="设备名")
    ap.add_argument("--interval", type=int, default=30, help="心跳间隔秒")
    args = ap.parse_args()

    fp = None
    backoff = args.interval
    print(f"[L0] 启动：pc={args.pc} device={args.device} "
          f"caps={CAPS} autonomy=local_automaton")
    while True:
        try:
            if fp is None:
                fp = register_full(args.pc, args.device, args)
                print(f"[L0] 注册成功 caps_hash={fp}")
                backoff = args.interval
            resp = heartbeat(args.pc, args.device, fp)
            if resp.get("code") == 404:
                print("[L0] PC 说未注册（可能重启过）→ 重新注册")
                fp = None
                continue
            if resp.get("full_sync"):
                print("[L0] PC 要求全量同步（能力指纹变化）→ 下轮重注册")
                fp = None
                continue
            print(f"[L0] 心跳 OK net_ok={resp.get('msg') and ''}"
                  f"{payload_net_ok(args)}")
            backoff = args.interval
        except (urllib.error.URLError, ConnectionError, OSError,
                RuntimeError) as e:
            print(f"[L0] 连不上 PC（{type(e).__name__}）——{backoff}s 后重试"
                  f"（断网缓冲退避）")
            time.sleep(backoff)
            backoff = min(backoff * 2, 300)   # 指数退避上限 5 分钟
            continue
        time.sleep(args.interval)


def payload_net_ok(args):
    return ""


if __name__ == "__main__":
    main()
