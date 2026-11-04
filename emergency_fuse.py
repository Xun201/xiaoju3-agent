# -*- coding: utf-8 -*-
"""🚨 emergency_fuse — 紧急熔断总闸（第一期 P2，2026-11-04 老板令）。

一键熔断语义（老板拍板）：
  - 断开云端连接（tunnel_client.stop_background，dashboard 路由侧执行）；
  - 停掉后台 WAKE / 一切主动发消息（express/waker 出站闸物理拦截）；
  - 切断所有带副作用的执行器（tools.execute_tool 对 ACTION_TOOLS 拒绝）；
  - 只留本地对话（查询类工具与纯聊天不受影响）。

状态持久化：agent_state/emergency_fuse.json —— 熔断**跨重启生效**
（紧急场景宁可静默，复位必须显式 reset，绝不自愈）。
调用方零成本：tripped() 内存缓存优先，未初始化时读落盘。
"""

import json
import os
import threading

_FUSE_FILENAME = "emergency_fuse.json"
_lock = threading.Lock()
_cache = None          # None=未初始化；True/False=已初始化
_cache_path = None     # 缓存对应的落盘路径（防 cwd 漂移错读）


def fuse_path():
    """落盘路径（env 注入优先=测试口；否则 frozen 路径铁律经
    xiaoju3.AGENT_STATE_DIR）。"""
    base = os.environ.get("XIAOJU3_AGENT_STATE_DIR")
    if not base:
        try:
            import xiaoju3
            base = xiaoju3.AGENT_STATE_DIR
        except Exception:
            base = "agent_state"
    return os.path.join(base, _FUSE_FILENAME)


def _read_disk(path):
    try:
        with open(path, encoding="utf-8") as f:
            return bool(json.load(f).get("tripped"))
    except Exception:
        return False


def tripped():
    """是否处于紧急熔断中（内存缓存 → 落盘兜底）。"""
    global _cache, _cache_path
    if _cache is not None and _cache_path == fuse_path():
        return _cache
    with _lock:
        # 双检：并发首调时另一线程可能已完成初始化
        if _cache is not None and _cache_path == fuse_path():
            return _cache
        path = fuse_path()
        _cache = _read_disk(path)
        _cache_path = path
        return _cache


def trip(reason=""):
    """按下熔断：落盘 + 刷内存。幂等。返回状态 dict。"""
    global _cache, _cache_path
    with _lock:
        path = fuse_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        from datetime import datetime
        payload = {"tripped": True, "reason": str(reason or "老板一键熔断"),
                   "ts": datetime.now().isoformat(timespec="seconds")}
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        _cache = True
        _cache_path = path
        return payload


def reset():
    """解除熔断（显式复位，绝不自愈）。返回状态 dict。"""
    global _cache, _cache_path
    with _lock:
        path = fuse_path()
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        except Exception:
            # 删不掉就写 false 兜底（Windows 文件占用等）
            try:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"tripped": False,
                               "ts": "reset-fallback"}, f,
                              ensure_ascii=False)
            except Exception:
                pass
        _cache = False
        _cache_path = path
        return {"tripped": False}


def status():
    """控制台展示用：完整状态（含 reason/ts）。"""
    path = fuse_path()
    if tripped():
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            return {"tripped": True, "reason": d.get("reason", ""),
                    "ts": d.get("ts", "")}
        except Exception:
            return {"tripped": True, "reason": "", "ts": ""}
    return {"tripped": False, "reason": "", "ts": ""}
