# -*- coding: utf-8 -*-
"""任务检查点协议（批154 固化：批152 PoC2 产品化）。

任何长任务实现 save(done, partial_meta) 即可在任意进度被打包；
load 后从 done 游标续跑；损坏/缺失=诚实返回 None 由任务从头跑。
存 agent_state/checkpoints/<task_id>.json（用户数据区，不入 git）。
"""
import json
import os
import re


def _path(task_id, data_dir=None):
    if data_dir is None:
        try:
            from paths import DATA_ROOT as data_dir
        except Exception:
            data_dir = "."
    d = os.path.join(data_dir, "checkpoints")
    os.makedirs(d, exist_ok=True)
    safe = "".join(c for c in str(task_id) if c.isalnum() or c in "-_.")
    safe = re.sub(r"\.{2,}", "_", safe)   # 防路径穿越（.. 折叠为 _）
    safe = safe.strip(".") or "task"
    return os.path.join(d, safe + ".json")


def save(task_id, done, total, partial_meta, data_dir=None):
    """打包任务状态。partial_meta 必须是 JSON 可序列化的业务状态。"""
    p = _path(task_id, data_dir)
    json.dump({"task_id": str(task_id), "done": done, "total": total,
               "partial_meta": partial_meta,
               "progress_pct": round(100.0 * done / max(1, total), 1)},
              open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p


def load(task_id, data_dir=None):
    """读检查点；缺失/损坏返回 None（任务从头跑，绝不半套恢复）。"""
    p = _path(task_id, data_dir)
    if not os.path.isfile(p):
        return None
    try:
        st = json.load(open(p, encoding="utf-8"))
        if not isinstance(st.get("done"), int) or "partial_meta" not in st:
            return None
        return st
    except Exception:
        return None


def clear(task_id, data_dir=None):
    """任务完成后清理检查点。"""
    p = _path(task_id, data_dir)
    try:
        os.remove(p)
    except OSError:
        pass


def resume_or_start(task_id, total, process_chunk, initial_meta=None,
                    data_dir=None):
    """通用续跑器：process_chunk(chunk_index, meta)->meta。
    有检查点则从 done 游标续跑，否则从 0 开始（initial_meta 起步）。"""
    st = load(task_id, data_dir) or {
        "done": 0, "partial_meta": initial_meta if initial_meta is not None
        else {}}
    meta = st["partial_meta"]
    for i in range(st["done"], total):
        meta = process_chunk(i, meta)
        save(task_id, i + 1, total, meta, data_dir)
    clear(task_id, data_dir)
    return meta
