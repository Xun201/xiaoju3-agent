#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mock L0 节点（M2 批40）——香橙派没上电也能端到端测试。

模拟真实 l0_agent 全链：注册 → 心跳（拉任务）→ 执行 → 回报。
与 mesh/l0_agent.py 共用执行器逻辑（import 其 execute_task），
区别仅在：mock 支持单轮模式（--once：注册+心跳+执行+回报一轮回退），
供 CI/自动化测试消费。

用法：
  python mesh/mock_l0.py --pc http://127.0.0.1:5003 --once
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, __file__.rsplit("\\", 1)[0]
                if "\\" in __file__ else __file__.rsplit("/", 1)[0])
from l0_agent import (CAPS, _post, _read_res, execute_task,
                      heartbeat, net_ok, register_full)


def one_cycle(pc, device):
    """单轮：注册（如需）→ 心跳拉任务 → 执行 → 回报。返回执行数。"""
    # 先试探心跳（已注册则零注册开销）
    try:
        resp = heartbeat(pc, device, None)
        if resp.get("code") == 404:
            raise RuntimeError("register_first")
    except (urllib.error.URLError, RuntimeError):
        fp = register_full(pc, device, None)
        print(f"[mock] 注册成功 caps_hash={fp}")
        resp = heartbeat(pc, device, fp)
    tasks = resp.get("pending_tasks") or []
    n = 0
    for t in tasks:
        print(f"[mock] 收到任务 {t['task_id']} cap={t['cap']}")
        ok, result = execute_task(t)
        rr = _post(pc, "/api/mesh/task/report", {
            "task_id": t["task_id"], "device": device, "ok": ok,
            "result": result or {}})
        print(f"[mock] 回报 {'✓' if ok else '✗'} → {rr.get('msg')}")
        n += 1
    return n


def main():
    ap = argparse.ArgumentParser(description="mock L0 节点（M2 测试）")
    ap.add_argument("--pc", default="http://127.0.0.1:5003")
    ap.add_argument("--device", default="mock-l0-node")
    ap.add_argument("--once", action="store_true", help="单轮模式（测试用）")
    ap.add_argument("--interval", type=int, default=30)
    args = ap.parse_args()
    if args.once:
        n = one_cycle(args.pc, args.device)
        print(f"[mock] 单轮完成：执行 {n} 个任务")
        return
    print(f"[mock] 常驻模式：pc={args.pc} device={args.device}")
    backoff = args.interval
    while True:
        try:
            n = one_cycle(args.pc, args.device)
            if n == 0:
                print(f"[mock] 心跳 OK（无任务）")
            backoff = args.interval
        except (urllib.error.URLError, ConnectionError, OSError) as e:
            print(f"[mock] 连不上 PC（{type(e).__name__}）——{backoff}s 后重试")
            time.sleep(backoff)
            backoff = min(backoff * 2, 300)
            continue
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
