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

2026-11-05 老板令「接通快照钩子」两处根治：
- 路径绝对化：SNAP_DIR / _WMARK 原为相对路径，冻结 exe 的 cwd 不是仓库根
  时会把快照和 watermark 写到别处（钩子形同虚设）→ 统一锚 paths.DATA_ROOT；
- 依赖兜底：主解释器与冻结 exe 都没有 psycopg2，但 Hindsight 服务端 venv
  有 → 缺席时复用本文件 CLI 借 venv 子进程跑同一段 SQL，不复制逻辑。
"""

import json
import os
import subprocess
import time

try:
    import psycopg2
except ImportError:
    psycopg2 = None   # 恢复操作走 Hindsight venv 才有；快照侧有 venv 兜底

import paths   # 双根路径锚：冻结态 DATA_ROOT = exe 所在目录

HINDSIGHT_DSN = dict(host="127.0.0.1", port=5432, dbname="hindsight",
                     user="hindsight", password="hindsight")
SNAP_DIR = os.path.join(paths.DATA_ROOT, "backups", "hindsight_snap")
_WMARK = os.path.join(paths.DATA_ROOT, "agent_state", ".hs_snap_watermark")
HINDSIGHT_VENV_PY = os.environ.get(
    "HINDSIGHT_VENV_PY", r"F:\Hindsight\venv\Scripts\python.exe")


def _snapshot_via_hindsight_venv(snap_dir):
    """主解释器（含冻结 exe）缺 psycopg2 时，借 Hindsight 自带 venv 跑快照。

    venv 是 Hindsight 服务端环境，必带 psycopg2；子进程复用本文件 CLI
    （snap --dir），不复制 SQL 逻辑，输出 JSON 供主进程解析。
    任何失败都返回 {"ok": False}，由 lazy_daily_snapshot 静默告警、不阻断启动。
    """
    if not os.path.isfile(HINDSIGHT_VENV_PY):
        return {"ok": False,
                "error": "psycopg2 不可用且 Hindsight venv 不存在: %s"
                         % HINDSIGHT_VENV_PY}
    try:
        r = subprocess.run(
            [HINDSIGHT_VENV_PY, os.path.abspath(__file__),
             "snap", "--dir", snap_dir],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=180)
    except Exception as e:
        return {"ok": False, "error": "venv 快照子进程异常: %s" % str(e)[:80]}
    out = (r.stdout or "").strip().splitlines()
    if r.returncode != 0 or not out:
        return {"ok": False,
                "error": "venv 快照失败 rc=%s %s"
                         % (r.returncode, (r.stderr or "")[-80:])}
    try:
        return json.loads(out[-1])
    except Exception:
        return {"ok": False, "error": "venv 快照输出无法解析"}


def hindsight_snapshot(snap_dir=None):
    """① 快照：memory_units 全表（text+元数据+原始向量）→ JSON 文件。

    返回 {"ok", "path", "count"}；psycopg2 缺席自动借 Hindsight venv；
    全通道失败 → {"ok": False, "error"}（快照失败不阻断启动）。
    """
    snap_dir = snap_dir or SNAP_DIR
    if psycopg2 is None:
        return _snapshot_via_hindsight_venv(snap_dir)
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
    # CLI：python test_build_tools.py snap|restore|reset [--dir <快照目录>]
    # 输出统一 JSON（末行），供 _snapshot_via_hindsight_venv 解析。
    import sys
    argv = sys.argv[1:]
    cmd = argv[0] if argv else ""
    snap_dir = None
    if "--dir" in argv:
        i = argv.index("--dir")
        if i + 1 < len(argv):
            snap_dir = argv[i + 1]
    if cmd == "snap":
        print(json.dumps(hindsight_snapshot(snap_dir), ensure_ascii=False))
    elif cmd == "restore":
        print(json.dumps(restore_from_latest(snap_dir), ensure_ascii=False))
    elif cmd == "reset":
        print(json.dumps(reset_test_data(), ensure_ascii=False))
    else:
        print("用法: snap（快照）/ restore（恢复最新快照）/ reset（重置测试数据）"
              " [--dir <快照目录>]")
