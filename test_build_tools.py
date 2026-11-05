# -*- coding: utf-8 -*-
"""#222-4 测试版后悔药三件（2026-11-05 老板补充令）。

老板令原文：测试版无论搞坏什么，必须能一键回档。

三件套：
① hindsight_snapshot()——Hindsight 记忆库快照（memory_units 全表导出
   JSON 到 backups/hindsight_snap/）；测试版启动时自动触发一次（懒快照
   ——每日首启一次，watermark 节流）。Hindsight 服务（9077）是独立进程，
   快照走只读 SELECT，零干扰。
② restore_hindsight(snapshot_path)——快照一键恢复：bge-small-zh 重算
   向量→清表重灌（与 2026-11-05 直灌同管线）。用于"测试版写垃圾记忆
   污染主库"场景的回滚。
③ reset_test_data()——测试数据目录一键重置：删 xiaoju3_data_test/ 整树
   →重新初始化（=回到全新安装状态）。dashboard 测试版专属"一键重置
   测试数据"按钮的后端。

设计取舍：快照存本地文件（非 Hindsight 内部机制）——保留"服务挂了也能
恢复"的独立性；恢复脚本独立于服务运行（直连 PG），Hindsight 服务不在线
也能执行。
"""

import json
import os
import time

try:
    import psycopg2
except ImportError:
    psycopg2 = None   # 恢复操作走 Hindsight venv 才有；快照侧只读可无

HINDSIGHT_DSN = dict(host="127.0.0.1", port=5432, dbname="hindsight",
                     user="hindsight", password="hindsight")
SNAP_DIR = os.path.join("backups", "hindsight_snap")
_WMARK = os.path.join("agent_state", ".hs_snap_watermark")


def hindsight_snapshot(snap_dir=None):
    """① 快照：memory_units 全表（text+元数据+原始向量）→ JSON 文件。

    返回 {"ok", "path", "count"}；Hindsight 不在线/psycopg2 缺席 →
    {"ok": False, "error"}（快照失败不阻断启动）。
    """
    if psycopg2 is None:
        return {"ok": False, "error": "psycopg2 不可用"}
    snap_dir = snap_dir or SNAP_DIR
    try:
        conn = psycopg2.connect(**HINDSIGHT_DSN)
        cur = conn.cursor()
        cur.execute("""SELECT id, text, fact_type, mentioned_at, document_id,
                              context, embedding::text, tags::text[]
                       FROM public.memory_units""")
        rows = cur.fetchall()
        conn.close()
        os.makedirs(snap_dir, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        path = os.path.join(snap_dir, f"hs_{stamp}.json")
        items = [{"id": str(r[0]), "text": r[1], "fact_type": r[2],
                  "mentioned_at": r[3].isoformat() if r[3] else None,
                  "document_id": r[4], "context": r[5] or "",
                  "embedding": json.loads(r[6]) if r[6] else None,
                  "tags": list(r[7] or [])} for r in rows]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False)
        # 只留最近 5 份快照（防堆积）
        snaps = sorted(x for x in os.listdir(snap_dir) if x.startswith("hs_"))
        for old in snaps[:-5]:
            try:
                os.remove(os.path.join(snap_dir, old))
            except OSError:
                pass
        return {"ok": True, "path": path, "count": len(items)}
    except Exception as e:
        return {"ok": False, "error": str(e)[:120]}


def lazy_daily_snapshot():
    """测试版启动钩子：每日首启快照一次（watermark 节流）。

    返回状态串（有动作时）或 None。快照失败静默告警不阻断。
    """
    today = time.strftime("%Y-%m-%d")
    try:
        with open(_WMARK, encoding="utf-8") as f:
            if f.read().strip() == today:
                return None
    except OSError:
        pass
    r = hindsight_snapshot()
    if not r.get("ok"):
        return f"⚠️ [后悔药] Hindsight 快照失败: {r.get('error')}"
    try:
        os.makedirs(os.path.dirname(_WMARK) or ".", exist_ok=True)
        with open(_WMARK, "w", encoding="utf-8") as f:
            f.write(today)
    except OSError:
        pass
    return f"📸 [后悔药] Hindsight 快照 {r['count']} 条 → {r['path']}"


def restore_hindsight(snapshot_path):
    """② 快照恢复：清表→重灌（含原向量，无需重算——快照存了 embedding）。

    返回 {"ok", "restored"}；路径无效/库不可达 → {"ok": False, "error"}。
    ⚠️ 破坏性操作：恢复=当前库内容被快照覆盖（这正是"后悔药"语义）。
    """
    if psycopg2 is None:
        return {"ok": False, "error": "psycopg2 不可用"}
    try:
        with open(snapshot_path, encoding="utf-8") as f:
            items = json.load(f)
        if not isinstance(items, list) or not items:
            return {"ok": False, "error": "快照文件无效"}
        conn = psycopg2.connect(**HINDSIGHT_DSN)
        conn.autocommit = False
        cur = conn.cursor()
        from psycopg2.extras import execute_values
        cur.execute("DELETE FROM public.memory_units")
        rows = []
        from datetime import datetime
        for m in items:
            ma = m.get("mentioned_at")
            ma_dt = datetime.fromisoformat(ma) if ma else None
            emb = m.get("embedding")
            emb_str = "[" + ",".join(str(x) for x in emb) + "]" if emb else None
            rows.append((m.get("id"), m.get("text"), m.get("fact_type") or "world",
                         ma_dt, m.get("document_id"), m.get("context") or "",
                         emb_str))
        execute_values(cur, """
            INSERT INTO public.memory_units
              (id, text, fact_type, mentioned_at, document_id, context, embedding)
            VALUES %s
        """, rows, template="(%s, %s, %s, %s, %s, %s, %s::vector)")
        cur.execute("""UPDATE public.memory_units
                       SET search_vector = to_tsvector('simple', text)
                       WHERE search_vector IS NULL""")
        conn.commit()
        conn.close()
        return {"ok": True, "restored": len(rows)}
    except Exception as e:
        return {"ok": False, "error": str(e)[:120]}


def restore_from_latest(snap_dir=None):
    """一键恢复入口：取最新快照恢复（CLI/按钮共用）。"""
    snap_dir = snap_dir or SNAP_DIR
    try:
        snaps = sorted(x for x in os.listdir(snap_dir) if x.startswith("hs_"))
        if not snaps:
            return {"ok": False, "error": "无可用快照"}
        return restore_hindsight(os.path.join(snap_dir, snaps[-1]))
    except OSError as e:
        return {"ok": False, "error": str(e)[:120]}


def reset_test_data():
    """③ 测试数据一键重置：删 xiaoju3_data_test/ 整树→重建空骨架。

    仅测试版语境可用（正式版目录绝不碰——保险断言）。返回
    {"ok", "note"}。⚠️ 破坏性：测试数据全清（这正是按钮语义）。
    """
    import shutil
    import paths
    if not paths.is_test_build():
        return {"ok": False, "error": "仅测试版可重置（正式版数据拒绝触碰）"}
    tdir = paths.test_data_dir()
    try:
        if os.path.isdir(tdir):
            shutil.rmtree(tdir)
        paths.apply_test_build()   # 重建目录骨架+env.test
        return {"ok": True,
                "note": f"已重置测试数据目录: {tdir}（回到全新状态）"}
    except Exception as e:
        return {"ok": False, "error": str(e)[:120]}


if __name__ == "__main__":
    # CLI：python test_build_tools.py snap|restore|reset
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "snap":
        r = hindsight_snapshot()
        print(r)
    elif cmd == "restore":
        print(restore_from_latest())
    elif cmd == "reset":
        print(reset_test_data())
    else:
        print("用法: snap（快照）/ restore（恢复最新快照）/ reset（重置测试数据）")
