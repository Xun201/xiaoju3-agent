"""S2 记忆异步缓冲池（2026-11-05 老板拍板）。

口径（老板原话）：废除「卡死 3 小时的自动逐条提取管线」；小橘的新记忆
先落盘到本地一个轻量 JSON 文件作为缓冲池，每天空闲或手动触发时用
「批量算向量直灌」脚本一口气处理，绝不让同步写库阻塞日常对话。

分工：
- 主链路 `state_manager.save_memory` 落 SQLite 之后，顺手 `enqueue()` 一条
  到本池。纯本地 JSON，毫秒级，绝不出网、绝不连 PG、绝不调 LLM。
- `brain.py` 的 Hindsight 侧**只读**（`/memories/recall`），零写入。
- `hindsight_batch_import.py` 是唯一的写库入口：批量算 512 维中文向量 →
  `execute_values` 一次直灌 PG；**灌库成功才 mark_done**，失败原样留池
  可重试（绝不丢记忆、绝不清表）。
- `daily_tick()` 每日一次（watermark 幂等），在 daemon 线程里异步拉起
  直灌脚本，不阻塞心跳；也可 `python hindsight_batch_import.py --run` 手动。

开关：`XIAOJU3_MEMORY_BUFFER` 缺省开；测试态由 tests/conftest.py 硬关
（零文件写、零真机数据污染）。路径可用 `XIAOJU3_MEMORY_BUFFER_PATH` 覆盖。
"""
import json
import os
import subprocess
import sys
import threading
import time
import uuid

ROOT = os.path.dirname(os.path.abspath(__file__))
DEFAULT_BUFFER = os.path.join(ROOT, "agent_state", "memory_buffer.json")
WATERMARK = os.path.join(ROOT, "agent_state", ".memory_import_watermark")
DEFAULT_VENV_PY = r"F:\Hindsight\venv\Scripts\python.exe"


def _resolve_hindsight_home():
    """批185 换机兜底：env 优先 → 常见盘自动探测 → 旧机缺省 F:\\Hindsight。
    找不到 Hindsight 安装时返回旧缺省（行为与改前完全一致）。"""
    env = os.environ.get("HINDSIGHT_HOME")
    if env and os.path.isdir(env):
        return env
    for drive in ("F", "D", "E", "C"):
        cand = f"{drive}:\\Hindsight"
        if os.path.isdir(cand):
            return cand
    return r"F:\Hindsight"


_HH = _resolve_hindsight_home()
if os.path.isdir(os.path.join(_HH, "venv", "Scripts")):
    DEFAULT_VENV_PY = os.path.join(_HH, "venv", "Scripts", "python.exe")
IMPORT_SCRIPT = os.path.join(ROOT, "hindsight_batch_import.py")

# 池子软上限：超过只告警不丢记忆（宁可文件大一点，也不丢老板的记忆）。
_SOFT_LIMIT = 5000
_LOCK = threading.RLock()   # 读-改-写必须原子，防并发 save_memory 丢条目


def enabled():
    return str(os.environ.get("XIAOJU3_MEMORY_BUFFER", "1")).strip().lower() \
        in ("1", "true", "on")


def buffer_path():
    return os.environ.get("XIAOJU3_MEMORY_BUFFER_PATH") or DEFAULT_BUFFER


def _empty_doc():
    return {"version": 1, "updated_at": "", "imported_total": 0, "items": []}


def _load():
    """容错读取：文件不存在/损坏 → 空池（损坏件另存 .corrupt 保命）。"""
    p = buffer_path()
    try:
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
        if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
            raise ValueError("bad shape")
        return doc
    except FileNotFoundError:
        return _empty_doc()
    except Exception as e:
        try:
            os.replace(p, p + ".corrupt-%d" % int(time.time()))
        except OSError:
            pass
        print(f"⚠️ [记忆池] 文件损坏已另存，重建空池: {e}")
        return _empty_doc()


def _save(doc):
    """原子落盘：同目录临时文件 + os.replace，断电/半途绝不写坏主文件。"""
    p = buffer_path()
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    doc["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    tmp = p + ".tmp-%d-%d" % (os.getpid(), threading.get_ident())
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
        return True
    except Exception as e:
        print(f"⚠️ [记忆池] 落盘失败（主链路不受影响）: {e}")
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def enqueue(text, category="", source="", meta=None):
    """追加一条待灌库记忆。返回 item id；关闭/空文本/重复 → None。

    绝不抛异常：记忆池是旁路，任何故障都不能影响 save_memory 主链。
    """
    if not enabled():
        return None
    s = str(text or "").strip()
    if not s:
        return None
    try:
        with _LOCK:
            doc = _load()
            for it in doc["items"]:
                if it.get("status") == "pending" and it.get("text") == s:
                    return None          # 幂等：同内容不重复入池
            if len(doc["items"]) >= _SOFT_LIMIT:
                print("⚠️ [记忆池] 已超软上限，请尽快手动跑批量直灌")
            item = {
                "id": uuid.uuid4().hex,
                "text": s,
                "category": str(category or ""),
                "source": str(source or ""),
                "meta": meta if isinstance(meta, dict) else {},
                "ts": time.time(),
                "status": "pending",
            }
            doc["items"].append(item)
            if not _save(doc):
                return None
            return item["id"]
    except Exception as e:
        print(f"⚠️ [记忆池] 入池异常（主链路不受影响）: {e}")
        return None


def pending(limit=None):
    """取待灌库条目（按入池顺序）。"""
    if not enabled():
        return []
    try:
        with _LOCK:
            items = [dict(it) for it in _load()["items"]
                     if it.get("status") == "pending"]
        return items[:limit] if limit else items
    except Exception:
        return []


def mark_done(ids):
    """灌库成功后移除条目。失败时**绝不调用**（留池可重试）。"""
    if not ids:
        return 0
    idset = set(ids)
    try:
        with _LOCK:
            doc = _load()
            before = len(doc["items"])
            doc["items"] = [it for it in doc["items"]
                            if it.get("id") not in idset]
            n = before - len(doc["items"])
            doc["imported_total"] = int(doc.get("imported_total", 0)) + n
            _save(doc)
            return n
    except Exception as e:
        print(f"⚠️ [记忆池] 出池异常: {e}")
        return 0


def stats():
    try:
        with _LOCK:
            doc = _load()
        items = doc.get("items", [])
        return {"pending": sum(1 for i in items if i.get("status") == "pending"),
                "total": len(items),
                "imported_total": int(doc.get("imported_total", 0)),
                "path": buffer_path(),
                "enabled": enabled()}
    except Exception:
        return {"pending": 0, "total": 0, "imported_total": 0,
                "path": buffer_path(), "enabled": enabled()}


def _watermark_read():
    try:
        with open(WATERMARK, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _watermark_write(date, note=""):
    try:
        os.makedirs(os.path.dirname(WATERMARK), exist_ok=True)
        tmp = WATERMARK + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"date": date, "note": note,
                       "ts": time.time()}, f, ensure_ascii=False)
        os.replace(tmp, WATERMARK)
    except Exception:
        pass


def _run_import_async():
    """daemon 线程里跑 venv 直灌脚本：绝不阻塞心跳/对话。"""
    venv_py = os.environ.get("XIAOJU3_HINDSIGHT_VENV_PY", DEFAULT_VENV_PY)
    env = dict(os.environ)
    env.setdefault("HF_HUB_OFFLINE", "1")
    env.setdefault("TRANSFORMERS_OFFLINE", "1")
    env.setdefault("HF_HOME", os.path.join(_HH, "models"))
    # 子进程 stdout 是管道、默认走 locale(GBK)，脚本里的 emoji 会 UnicodeEncodeError
    # 直接崩——这一层不设，脚本送进包里也照样灌不进去。
    env.setdefault("PYTHONIOENCODING", "utf-8")
    try:
        r = subprocess.run(
            [venv_py, IMPORT_SCRIPT, "--run"],
            capture_output=True, timeout=1800, env=env,
            encoding="utf-8", errors="replace",
            cwd=ROOT)
        out = (r.stdout or "").strip().splitlines()
        tail = out[-1] if out else (r.stderr or "").strip()[-200:]
        print(f"🧠 [记忆池] 批量直灌 {r.returncode == 0 and '完成' or '失败'}: {tail}")
    except Exception as e:
        print(f"⚠️ [记忆池] 批量直灌异常（池子原样保留，可手动重试）: {e}")


def _purge_tombstoned():
    """遗忘权消费点（2026-11-28 老板批 MVP）：把正文已进「不再召回」名单的
    待灌条目从池里摘除——防止被主人忘掉的内容次日又被批量直灌进 Hindsight。
    池文件原样保留其余条目；任何异常静默（绝不拖垮直灌主链）。"""
    try:
        from agent_state.memory_forget import active_tombstone_texts
        tom = active_tombstone_texts()
        if not tom:
            return
        with _LOCK:
            doc = _load()
            items = doc.get("items") or []
            kept = [it for it in items
                    if str(it.get("text") or "").strip() not in tom]
            dropped = len(items) - len(kept)
            if dropped:
                doc["items"] = kept
                _save(doc)
                print(f"🧠 [记忆池] 遗忘权墓碑摘除 {dropped} 条待灌条目")
    except Exception:
        pass


def daily_tick(base_dir=None, force=False):
    """每日空闲触发一次批量灌库（watermark 幂等）。

    返回人话提示（无事可做 → None）。调用点：main.py 启动链（保底，
    HA 未配置时心跳循环不启动）+ heartbeat.py 每轮 tick（空闲态）。
    """
    if not enabled():
        return None
    _purge_tombstoned()
    st = stats()
    if not st["pending"] and not force:
        return None
    today = time.strftime("%Y-%m-%d")
    wm = _watermark_read()
    if wm.get("date") == today and not force:
        return None
    if not os.path.exists(IMPORT_SCRIPT):
        return "⚠️ [记忆池] 直灌脚本缺失，跳过（池子保留）"
    _watermark_write(today, "daily_tick")
    threading.Thread(target=_run_import_async, daemon=True,
                     name="xj3-memory-import").start()
    return f"🧠 [记忆池] 已异步启动批量直灌（{st['pending']} 条待处理）"


def flush_now():
    """手动触发（不等 watermark），返回线程对象或 None。"""
    if not enabled():
        return None
    _purge_tombstoned()
    if not stats()["pending"]:
        return None
    t = threading.Thread(target=_run_import_async, daemon=True,
                         name="xj3-memory-import-manual")
    t.start()
    return t


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="S2 记忆缓冲池管理")
    ap.add_argument("action", choices=["stats", "pending", "flush"])
    ap.add_argument("--limit", type=int, default=20)
    a = ap.parse_args()
    if a.action == "stats":
        print(json.dumps(stats(), ensure_ascii=False, indent=2))
    elif a.action == "pending":
        for it in pending(a.limit):
            print("-", it["id"][:8], it["category"], it["text"][:80])
    else:
        print("手动触发批量直灌…")
        flush_now()
