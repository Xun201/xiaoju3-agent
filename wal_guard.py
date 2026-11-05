# -*- coding: utf-8 -*-
"""P0-4 SQLite WAL 模式（2026-11-05 老板批复，产品化防御加固批）。

盲区报告实锤：5 个核心库（long_term/mood/proactive/relationship/trace）
实测 journal=delete 模式——断电时 -journal 恢复窗口大，写入中途断电有
损坏风险。

方案（最小防御）：WAL 是 SQLite **库级持久属性**——设一次永久生效，
不需要改任何连接点。本模块提供：
- ensure_wal(db_path)：单库开 WAL（幂等，已在 WAL 直接跳过）；
- ensure_wal_all(state_dir)：启动时对全部 *.db 批量开（main 启动链挂载）；
- 同步执行：soul_sync.make_writeback_bundle 打包时 WAL 侧车（-wal/-shm）
  已由 soul_manifest 核清单覆盖（_DB_SIDECAR_SUFFIXES）——P0-5 备份同样
  复用该口径。

注意：WAL 模式下数据库不能在 SMB/网络盘（本项目全本地盘，无此问题）。
"""

import os
import sqlite3

# P0-4+P0-5 共用的核心库清单（盲区报告侦察确认的 5 库）
CORE_DBS = ("long_term.db", "mood.db", "proactive.db",
            "relationship.db", "trace.db")


def ensure_wal(db_path):
    """单库开 WAL（幂等）。返回 True=已确认 WAL；False=库缺失或失败
    （绝不抛异常——启动加固失败不阻断主程序）。"""
    if not os.path.isfile(db_path):
        return False
    try:
        conn = sqlite3.connect(db_path, timeout=5)
        try:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            if str(mode).lower() == "wal":
                return True
            conn.execute("PRAGMA journal_mode=WAL")
            after = conn.execute("PRAGMA journal_mode").fetchone()[0]
            return str(after).lower() == "wal"
        finally:
            conn.close()
    except Exception:
        return False


def ensure_wal_all(state_dir):
    """对核心库清单批量开 WAL。返回 {"ok": [...], "fail": [...]}。"""
    ok, fail = [], []
    for name in CORE_DBS:
        path = os.path.join(state_dir, name)
        (ok if ensure_wal(path) else fail).append(name)
    return {"ok": ok, "fail": fail}


if __name__ == "__main__":
    # CLI：python wal_guard.py [state_dir] ——立即对现库执行
    import sys
    state = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "agent_state")
    r = ensure_wal_all(state)
    print(f"✅ WAL 已开: {r['ok']}")
    if r["fail"]:
        print(f"⚠️ 失败: {r['fail']}")
