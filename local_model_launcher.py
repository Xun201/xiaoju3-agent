#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地小脑按需拉起器（老板 2026-11-30「书桌与书」口径）。

只在 heavy_load 四合一闸放行时才拉：内存 < 80%、可用显存 > 2GB、非全屏、
未命中游戏白名单。命中任一条就拒绝，并把原因原样回给人话。

拉起 = 起 ollama serve（若 11434 不在听）→ 等就绪（最多 8 秒）→
用 keep_alive=60s 把模型加载进显存（不生成内容）。闲置 60 秒 ollama 自己卸载。

注意：本模块当前**没有调用方**（brain 的本地链路还没接进来），所以只要没人
显式调用它，就不会起任何模型。CLI 仅供人工自测。
"""
import os
import subprocess
import sys
import time

import heavy_load

OLLAMA_EXE = os.environ.get("XIAOJU3_OLLAMA_EXE", r"D:\Programs\Ollama\ollama.exe")
LOCAL_BASE = os.environ.get("LOCAL_BASE", "http://127.0.0.1:11434")
LOCAL_MODEL = os.environ.get("LOCAL_MODEL", "qwen3:4b-instruct")
READY_TIMEOUT = float(os.environ.get("XIAOJU3_LAUNCH_READY_TIMEOUT", "20"))
# 坑（2026-12-01 实测）：ollama 冷启实测约 9 秒才监听 11434，原来默认 8 秒会把
# 「其实已经起来了」判成「起不来」（第一次真机实测就踩到）。默认放宽到 20 秒，
# 环境变量仍可覆盖（想更激进可调小）。
KEEP_ALIVE = os.environ.get("XIAOJU3_LAUNCH_KEEP_ALIVE", "60s")


def _port_open(base=None, timeout=0.5):
    """11434 是否在听（用 /api/tags 探活，比裸 TCP 更准）。"""
    base = base or LOCAL_BASE
    try:
        import requests
        return requests.get(base + "/api/tags", timeout=timeout).status_code == 200
    except Exception:
        return False


def _start_ollama():
    """起 ollama serve（隐藏窗口）。已在跑返回 True。"""
    if _port_open():
        return True
    if not os.path.exists(OLLAMA_EXE):
        return False
    try:
        flags = 0x08000000 | 0x00000008   # CREATE_NO_WINDOW | DETACHED_PROCESS
        subprocess.Popen([OLLAMA_EXE, "serve"], creationflags=flags,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, close_fds=True)
    except Exception:
        return False
    deadline = time.time() + READY_TIMEOUT
    while time.time() < deadline:
        if _port_open():
            return True
        time.sleep(0.3)
    return False


def warm_model(model=None, base=None):
    """把模型加载进显存并设 keep_alive（不生成内容）。成功 True。"""
    base = base or LOCAL_BASE
    model = model or LOCAL_MODEL
    try:
        import requests
        r = requests.post(base + "/api/generate", timeout=30, json={
            "model": model, "prompt": "", "keep_alive": KEEP_ALIVE,
            "stream": False})
        return r.status_code == 200
    except Exception:
        return False


def ensure_local_ready(state_dir=None, model=None):
    """按需拉起唯一入口。返回 (是否可用, 人话原因)。

    闸不放行 → (False, "内存占用 82% >= 80%；已禁止拉起" 之类)。
    闸放行但起不来 → (False, "拉不起来：..."）。
    """
    g = heavy_load.guard(state_dir)
    if g["blocked"]:
        return False, "当前电脑在忙，本地小脑已休眠（%s）" % "；".join(g["reasons"])
    if not _start_ollama():
        return False, "本地模型服务起不来（ollama.exe 缺席或端口占死）"
    if not warm_model(model):
        return False, "本地模型加载失败（显存/模型文件异常）"
    return True, "已拉起（闲置 %s 后自动放回）" % KEEP_ALIVE


if __name__ == "__main__":   # 人工自测：默认只做闸判定，不真拉
    if "--launch" not in sys.argv:
        g = heavy_load.guard(sys.argv[1] if len(sys.argv) > 1 else None)
        print("闸判定 = %s" % ("拦截：" + "；".join(g["reasons"]) if g["blocked"] else "放行"))
        print("（加 --launch 才真的拉起模型）")
        sys.exit(0)
    ok, msg = ensure_local_ready()
    print(("可用" if ok else "不可用") + "：" + msg)
    sys.exit(0 if ok else 1)
