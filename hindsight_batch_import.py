"""S2 记忆「批量算向量直灌」脚本（2026-11-05 老板拍板）。

这是全仓**唯一**允许写 Hindsight 库的入口，且只在「每日空闲 / 手动」触发，
绝不在对话链路里同步执行。与旧 restore_hindsight 的三个本质区别：

1. **算向量**：本地离线 `BAAI/bge-small-zh-v1.5`（512 维、模型自带
   Normalize 模块），与服务端 `LocalSTEmbeddings._encode_local` 完全同一
   空间——实测库内向量范数 1.0 / 本地 encode 范数 1.0。零 API、零按量扣费。
2. **不清表**：只做增量 INSERT（按 `document_id=xj3buf-*` 去重），
   绝不 DELETE、绝不重嵌 321 条存量记忆（11-05 卡死 3 小时的病根）。
3. **失败不清池**：只有 PG commit 成功后才 `memory_buffer.mark_done`；
   任何异常原样保留待办，可直接重跑。

运行方式（必须用 Hindsight venv，它才有 sentence_transformers + psycopg2）：
    F:\\Hindsight\\venv\\Scripts\\python.exe hindsight_batch_import.py --check
    F:\\Hindsight\\venv\\Scripts\\python.exe hindsight_batch_import.py --dry-run
    F:\\Hindsight\\venv\\Scripts\\python.exe hindsight_batch_import.py --run
或由 memory_buffer.daily_tick() 在 daemon 线程里自动拉起。

设计稿：_dev/docs/Hindsight整合设计稿_20261105.md（S2 只读复活口径补充）。
"""
import argparse
import datetime as _dt
import hashlib
import json
import math
import os
import sys
import uuid

# 控制台编码兜底：GBK 控制台编不了 emoji，print 直接 UnicodeEncodeError 崩掉
# （本脚本被生产进程当子进程拉起，stdout 是管道、走 locale 编码，必须显式改 UTF-8）。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# 离线优先：模型已缓存 <Hindsight>/models/hub，绝不联网拉权重。
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


def _hindsight_home():
    """批185 换机兜底：env 优先 → 常见盘探测 → 旧缺省 F:\\Hindsight。"""
    env = os.environ.get("HINDSIGHT_HOME")
    if env and os.path.isdir(env):
        return env
    for drive in ("F", "D", "E", "C"):
        cand = f"{drive}:\\Hindsight"
        if os.path.isdir(cand):
            return cand
    return r"F:\Hindsight"


os.environ.setdefault("HF_HOME", os.path.join(_hindsight_home(), "models"))
os.environ.setdefault("XIAOJU3_MEMORY_BUFFER", "1")

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import memory_buffer  # noqa: E402  （纯 stdlib，venv 3.14 可直接 import）
from agent_state import memory_scope  # noqa: E402  （库白名单闸，纯 stdlib）

MODEL_NAME = "BAAI/bge-small-zh-v1.5"
EXPECTED_DIM = 512
# 目标库名。真正放行哪些库由 agent_state/memory_scope.json 的白名单决定
# （2026-12-05：把「只动指定库」从人工纪律变成配置强制）；本常量只在
# 白名单里取默认值——不在名单里的库 run() 直接拒，绝不悄悄写到别处。
BANK_ID = memory_scope.primary_bank()
DOC_PREFIX = "xj3buf-"
BATCH_LIMIT = 500
EMBED_BATCH = 32

DSN = dict(
    host=os.environ.get("HINDSIGHT_PG_HOST", "127.0.0.1"),
    port=int(os.environ.get("HINDSIGHT_PG_PORT", "5432")),
    dbname=os.environ.get("HINDSIGHT_PG_DB", "hindsight"),
    user=os.environ.get("HINDSIGHT_PG_USER", "hindsight"),
    password=os.environ.get("HINDSIGHT_PG_PASSWORD", "hindsight"),
)


def dsn_redacted():
    d = dict(DSN)
    d["password"] = "***"
    return d


def load_model():
    from sentence_transformers import SentenceTransformer
    m = SentenceTransformer(MODEL_NAME)
    dim = m.get_sentence_embedding_dimension()
    if dim != EXPECTED_DIM:
        raise RuntimeError(
            f"向量维度 {dim} != 库内 {EXPECTED_DIM}——拒绝灌库（防污染）")
    return m


def compute_embeddings(model, texts):
    """与服务端 LocalSTEmbeddings._encode_local 逐字同款调用。"""
    vecs = model.encode(texts, convert_to_numpy=True,
                        show_progress_bar=False, batch_size=EMBED_BATCH)
    out = []
    for v in vecs:
        vals = [float(x) for x in v]
        if len(vals) != EXPECTED_DIM or not all(math.isfinite(x) for x in vals):
            raise RuntimeError("向量含 NaN/Inf 或维度异常——整批拒绝")
        out.append("[" + ",".join("%.7g" % x for x in vals) + "]")
    return out


def connect():
    import psycopg2
    conn = psycopg2.connect(**DSN)
    conn.autocommit = False
    return conn


def existing_doc_ids(cur):
    cur.execute(
        "SELECT document_id FROM public.memory_units "
        "WHERE document_id LIKE %s", (DOC_PREFIX + "%",))
    return {r[0] for r in cur.fetchall() if r[0]}


def build_rows(items, vectors):
    rows = []
    for it, vec in zip(items, vectors):
        ts = float(it.get("ts") or 0)
        try:
            when = _dt.datetime.fromtimestamp(ts, _dt.timezone.utc)
        except (OSError, ValueError, OverflowError):
            when = _dt.datetime.now(_dt.timezone.utc)
        ctx = "小橘3号异步记忆缓冲池 | source=%s | category=%s" % (
            it.get("source", "") or "unknown", it.get("category", "") or "-")
        rows.append((
            str(uuid.uuid4()),          # id (uuid)
            BANK_ID,                    # bank_id NOT NULL
            DOC_PREFIX + it["id"],      # document_id 可追溯 + 去重键
            it["text"],
            "world",                    # fact_type（库默认 world）
            when,                       # mentioned_at
            ctx,
            vec,                        # embedding -> %s::vector
        ))
    return rows


INSERT_SQL = """
    INSERT INTO public.memory_units
      (id, bank_id, document_id, text, fact_type, mentioned_at,
       context, embedding)
    VALUES %s
"""
INSERT_TPL = "(%s, %s, %s, %s, %s, %s, %s, %s::vector)"

# 🔴 2026-11-05 真实端到端演练抓到的坑（必须保留）：
# memory_units 上有外键 (document_id, bank_id) REFERENCES documents(id,
# bank_id) ON DELETE CASCADE。只插 memory_units 会报
# ForeignKeyViolation: memory_units_document_fkey。故同一事务里**先建父行**
# document，再插记忆。documents 只有 id/bank_id 必填，其余可空/有默认。
# ON CONFLICT DO NOTHING 保证重跑幂等（孤儿 document 也能被补插记忆）。
DOC_INSERT_SQL = """
    INSERT INTO public.documents
      (id, bank_id, original_text, content_hash, tags)
    VALUES %s
    ON CONFLICT DO NOTHING
"""
DOC_INSERT_TPL = "(%s, %s, %s, %s, ARRAY['xj3-buffer'])"


def _content_hash(text):
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def import_batch(cur, items, rows):
    from psycopg2.extras import execute_values
    # ① 父行：每条缓冲记忆对应一个可追溯 document（外键前置）
    doc_rows = [(DOC_PREFIX + it["id"], BANK_ID, it["text"],
                 _content_hash(it["text"])) for it in items]
    execute_values(cur, DOC_INSERT_SQL, doc_rows,
                   template=DOC_INSERT_TPL, page_size=100)
    # ② 子行：批量直灌 512 维向量
    execute_values(cur, INSERT_SQL, rows, template=INSERT_TPL, page_size=100)
    doc_ids = [r[2] for r in rows]
    cur.execute(
        "UPDATE public.memory_units "
        "SET search_vector = to_tsvector('simple', text) "
        "WHERE document_id = ANY(%s) AND search_vector IS NULL", (doc_ids,))
    return len(rows)


def run(dry_run=False, limit=BATCH_LIMIT, verbose=True):
    try:
        memory_scope.require_bank(BANK_ID)
    except memory_scope.MemoryScopeRefused as e:
        return {"ok": False, "error": str(e),
                "note": "目标库不在白名单，未写库、未清池"}
    st = memory_buffer.stats()
    if not st["enabled"]:
        return {"ok": False, "error": "缓冲池开关关闭（XIAOJU3_MEMORY_BUFFER=0）"}
    items = memory_buffer.pending(limit)
    if not items:
        return {"ok": True, "imported": 0, "skipped": 0,
                "note": "缓冲池为空，无事可做"}
    if verbose:
        print(f"🧠 [直灌] 待处理 {len(items)} 条 / 池内共 {st['pending']} 条")
    model = load_model()
    vectors = compute_embeddings(model, [it["text"] for it in items])
    if verbose:
        print(f"🧠 [直灌] 向量完成 {len(vectors)} 条 / {EXPECTED_DIM} 维（离线本地模型）")
    if dry_run:
        for it in items[:3]:
            print("   ·", it["text"][:70])
        return {"ok": True, "dry_run": True, "would_import": len(items),
                "note": "仅预演：未写库、未清池"}

    # 注意：psycopg2 只在 connect() 内部 import（该函数跑在 Hindsight venv
    # 里）。此处不要重复 import，否则 mock/非 venv 环境下会假性 ModuleNotFound。
    conn = None
    locked = False
    try:
        conn = connect()
        cur = conn.cursor()
        # 跨进程互斥：同一时刻只允许一个直灌脚本跑（防重复插入）。
        cur.execute("SELECT pg_advisory_lock(hashtext('xj3_memory_import'))")
        locked = True
        already = existing_doc_ids(cur)
        fresh = [(it, vec) for it, vec in zip(items, vectors)
                 if (DOC_PREFIX + it["id"]) not in already]
        skipped = len(items) - len(fresh)
        if not fresh:
            # 全是重复项：直接出池（说明上次已成功但未 mark_done）
            memory_buffer.mark_done([it["id"] for it in items])
            conn.rollback()
            return {"ok": True, "imported": 0, "skipped": skipped,
                    "note": "全部已在库（幂等），已出池"}
        rows = build_rows([it for it, _ in fresh], [v for _, v in fresh])
        n = import_batch(cur, [it for it, _ in fresh], rows)
        conn.commit()
        # 🔴 唯一允许清池的位置：commit 成功之后
        done = memory_buffer.mark_done([it["id"] for it, _ in fresh])
        return {"ok": True, "imported": n, "mark_done": done,
                "skipped": skipped, "note": "灌库成功"}
    except Exception as e:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200]),
                "note": "失败不清池，条数原样保留可重试"}
    finally:
        if conn is not None:
            try:
                if locked:
                    cur2 = conn.cursor()
                    cur2.execute("SELECT pg_advisory_unlock(hashtext('xj3_memory_import'))")
                conn.close()
            except Exception:
                pass


def check():
    print("DSN:", json.dumps(dsn_redacted(), ensure_ascii=False))
    st = memory_buffer.stats()
    print("缓冲池:", json.dumps(st, ensure_ascii=False))
    m = load_model()
    print("模型: %s / %d 维（离线加载成功）" % (MODEL_NAME, EXPECTED_DIM))
    del m
    conn = connect()
    conn.set_session(readonly=True, autocommit=True)
    cur = conn.cursor()
    cur.execute("SELECT count(*), min(vector_dims(embedding)), "
                "max(vector_dims(embedding)) FROM public.memory_units "
                "WHERE embedding IS NOT NULL")
    print("库内:", cur.fetchone(), "(条数/最小维度/最大维度)")
    conn.close()
    return {"ok": True}


def main():
    ap = argparse.ArgumentParser(description="S2 记忆批量算向量直灌")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--run", action="store_true", help="真跑：算向量+灌库+成功后清池")
    g.add_argument("--dry-run", action="store_true", help="只算向量不写库不清池")
    g.add_argument("--check", action="store_true", help="只体检（模型/DB/池子）")
    ap.add_argument("--limit", type=int, default=BATCH_LIMIT)
    a = ap.parse_args()
    if a.check:
        r = check()
    else:
        r = run(dry_run=a.dry_run, limit=a.limit)
    # 最后一行固定是人话结论，供 memory_buffer._run_import_async 取用
    print("RESULT " + json.dumps(r, ensure_ascii=False))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
