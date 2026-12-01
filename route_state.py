# -*- coding: utf-8 -*-
"""端云路由状态灯 · 纯函数后端模块（演示点③）

只读 brain._cloud_probe_cache（{"at": float, "reachable": bool}）拿云端可达状态，
探测本地模型口 GET http://127.0.0.1:11434/api/tags 拿本地模型状态，
合成 mode 指示灯。不注册进 dashboard、不改任何既有文件、零第三方依赖。

判定口径（秘书工单 2026-12-01）：
- cloud_ok 真                          -> cloud
- cloud_ok 假 且 local_model_ok 真     -> local
- 两者都假                             -> offline
- 任一为 None 且不足以判定             -> unknown

changed_at：mode 上次变化的时间串（进程内记忆，线程安全）。
reason：一句人话。
"""
import json
import socket
import threading
import urllib.error
import urllib.request
from datetime import datetime

LOCAL_MODEL_TAGS_URL = "http://127.0.0.1:11434/api/tags"
LOCAL_PROBE_TIMEOUT = 2.0

_MODE_FORMAT = "%Y-%m-%d %H:%M:%S"
_AUTO = object()  # snapshot(cloud_ok=_AUTO) 才走真实缓存读取

_STATE_LOCK = threading.Lock()
_LAST_MODE = None
_CHANGED_AT = None


def read_cloud_ok(brain_module=_AUTO):
    """读 brain 的云端可达缓存；拿不到/从未真探测过返回 None，绝不瞎猜。

    - brain_module=_AUTO：延迟 import brain（导入失败返回 None）
    - brain_module=None：直接 None（模拟 brain 不可用）
    - brain 模块有 _cloud_probe_cache={"at":>0, "reachable":bool} 才采信；
      缺属性、缺键、reachable 非 bool、at<=0（从未探测，是默认占位值）一律 None
    """
    mod = brain_module
    if mod is _AUTO:
        try:
            import brain  # 延迟导入：本模块不强依赖 brain 也能独立工作
            mod = brain
        except Exception:
            return None
    if mod is None:
        return None
    cache = getattr(mod, "_cloud_probe_cache", None)
    if not isinstance(cache, dict):
        return None
    reachable = cache.get("reachable")
    if not isinstance(reachable, bool):
        return None
    at = cache.get("at")
    if not isinstance(at, (int, float)) or isinstance(at, bool) or at <= 0:
        return None
    return reachable


def probe_local_model(url=LOCAL_MODEL_TAGS_URL, timeout=LOCAL_PROBE_TIMEOUT):
    """探测本地模型口。

    200 且 tags 非空 -> True；连不上/超时 -> False；
    其他异常（非 200、返回体解析失败）-> None。
    """
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None) or 200
            if status != 200:
                return None
            payload = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError:
        return None
    except (urllib.error.URLError, socket.timeout, TimeoutError,
            ConnectionError, OSError):
        return False
    except ValueError:
        return None
    tags = payload.get("tags") if isinstance(payload, dict) else None
    return bool(tags)


def _decide_mode(cloud_ok, local_ok):
    if cloud_ok is True:
        return "cloud"
    if cloud_ok is False and local_ok is True:
        return "local"
    if cloud_ok is False and local_ok is False:
        return "offline"
    return "unknown"


def _reason_for(mode, cloud_ok, local_ok):
    if mode == "cloud":
        return "云端可用"
    if mode == "local":
        return "云端不通，本地模型在跑"
    if mode == "offline":
        return "都不可用"
    if cloud_ok is None and local_ok is False:
        return "云端状态未知，本地模型不可用"
    if cloud_ok is False and local_ok is None:
        return "云端不可用，本地模型状态未知"
    if cloud_ok is None and local_ok is True:
        return "云端状态未知，本地模型在跑"
    return "云端与本地模型状态都未知"


def snapshot(cloud_ok=_AUTO, local_probe=None, now_fn=None):
    """合成路由状态 dict；线程安全。

    - cloud_ok=_AUTO 时读真实缓存；也可显式传 True/False/None（测试注入）
    - local_probe：探测函数注入点（默认 probe_local_model）
    - now_fn：时间函数注入点（默认 datetime.now），供测试固定时间
    """
    probe = local_probe if local_probe is not None else probe_local_model
    cloud_value = read_cloud_ok() if cloud_ok is _AUTO else cloud_ok
    if cloud_value not in (True, False, None):
        cloud_value = None
    local_value = probe()
    if local_value not in (True, False, None):
        local_value = None
    mode = _decide_mode(cloud_value, local_value)
    stamp = (now_fn or datetime.now)().strftime(_MODE_FORMAT)
    with _STATE_LOCK:
        global _LAST_MODE, _CHANGED_AT
        if mode != _LAST_MODE:
            _LAST_MODE = mode
            _CHANGED_AT = stamp
        changed_at = _CHANGED_AT
    return {
        "mode": mode,
        "cloud_ok": cloud_value,
        "local_model_ok": local_value,
        "changed_at": changed_at,
        "reason": _reason_for(mode, cloud_value, local_value),
    }


def reset_state():
    """清空进程内 mode 记忆（测试或新一轮判定用）。"""
    with _STATE_LOCK:
        global _LAST_MODE, _CHANGED_AT
        _LAST_MODE = None
        _CHANGED_AT = None
