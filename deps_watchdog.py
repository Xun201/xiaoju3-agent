# -*- coding: utf-8 -*-
"""P1 本地依赖看门狗（2026-11-05 老板批复，产品化加固批）。

教训实锚：2026-11-05 Hindsight 中文重嵌入期间 Ollama 过载掉线 20 分钟
无人知晓——重嵌卡死、无告警。产品化后用户更不可能盯日志。

方案：心跳周期（30s）顺带探活本地依赖（节流 5 分钟一轮）：
- Hindsight（127.0.0.1:9077/health）——记忆库；
- Ollama（127.0.0.1:11434/api/tags）——本地小脑。
状态落 agent_state/deps_watchdog.json（dashboard /api/status 或设备
全景可读）；状态翻转时打一行日志（升/降都打，恢复感知）。
超时 3s、任何异常=down，绝不抛出（看门狗自身故障不拖垮心跳）。
"""

import json
import os
import time

import requests

_STATE_FILE = os.path.join("agent_state", "deps_watchdog.json")
_PROBE_INTERVAL = 300          # 探活节流：5 分钟一轮（心跳 30s 顺带）
_PROBE_TIMEOUT = 3

# 依赖清单：名字 → 探活 URL（GET 200=up）
DEPS = {
    "hindsight": "http://127.0.0.1:9077/health",
    "ollama": "http://127.0.0.1:11434/api/tags",
}

_last_probe = 0.0
_last_state = {}


def _load_state():
    global _last_state
    try:
        with open(_STATE_FILE, encoding="utf-8") as f:
            _last_state = json.load(f)
    except Exception:
        _last_state = {}


def _save_state(state):
    try:
        os.makedirs(os.path.dirname(_STATE_FILE) or ".", exist_ok=True)
        with open(_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
    except Exception:
        pass


def probe_deps(force=False):
    """探活全部依赖（节流：距上轮 <5 分钟且非 force 直接返回缓存）。

    返回 {name: {"up": bool, "changed": bool, "checked_at": ts}}；
    changed=状态翻转（首次探测恒 True——建立基线不算翻转，见实现）。
    """
    global _last_probe, _last_state
    now = time.time()
    if not force and now - _last_probe < _PROBE_INTERVAL:
        return {k: dict(v, changed=False)
                for k, v in _last_state.items()}
    _last_probe = now
    if not _last_state:
        _load_state()
    first_probe = not _last_state
    result = {}
    for name, url in DEPS.items():
        up = False
        try:
            up = requests.get(url, timeout=_PROBE_TIMEOUT,
                              proxies={"http": None, "https": None}).status_code == 200
        except Exception:
            up = False
        prev = bool(_last_state.get(name, {}).get("up"))
        changed = (not first_probe) and (prev != up)
        result[name] = {"up": up, "changed": changed, "checked_at": now}
        if changed:
            arrow = "✅ 恢复" if up else "❌ 掉线"
            print(f"🐕 [看门狗] {name} {arrow}（{url}）")
    _last_state = {k: v for k, v in result.items()}
    _save_state(_last_state)
    return result


def get_status():
    """读当前状态（不触发探活）——dashboard 侧轻量读取用。"""
    if not _last_state:
        _load_state()
    return dict(_last_state)


def heartbeat_tick():
    """心跳挂载点：节流探活+翻转告警。返回告警串（有翻转时）或 None。"""
    try:
        r = probe_deps()
        downs = [k for k, v in r.items() if not v.get("up")]
        flips = [k for k, v in r.items() if v.get("changed")]
        if flips and downs:
            return f"⚠️ 本地依赖掉线: {','.join(downs)}"
        return None
    except Exception:
        return None   # 看门狗自身故障绝不拖垮心跳
