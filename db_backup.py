# -*- coding: utf-8 -*-
"""P0-5 数据库每日自动备份（2026-11-05 老板批复，产品化加固批）。

盲区报告实锤：5 个核心库无任何自动备份（损坏即永久丢记忆）；soul_daily.zip
机制（soul_sync.heartbeat_soul_tick）只覆盖 soul/identity 族且依赖
XIAOJU3_SOUL_CORE 配置（未配置=永不触发）。

方案（最小防御）：db_backup.backup_databases()——
- backups/db_daily/db_YYYYMMDD.zip：5 库 + WAL 侧车（-wal/-shm，与
  soul_manifest._DB_SIDECAR_SUFFIXES 同口径——整组拷贝才保 SQLite 恢复语义）；
- 打包前逐库 integrity_check（带伤库照样打包但报告标注——灾难恢复时
  用户至少拿到文件）；
- 保留最近 7 天（db_*.zip 超期自动清，防磁盘堆积）；
- 独立 watermark（.db_daily_watermark）与 soul 备份互不干扰；
- 挂 heartbeat 周期调用（main.start_heartbeat 已有 tick 链）——零新线程。

备份内容绝不外发（纯本地落盘，与 soul_sync 的 outbox 上云是两回事）。
"""

import os
import shutil
import sqlite3
import time
import zipfile

from wal_guard import CORE_DBS   # 5 核心库单一事实源（P0-4 同清单）

_SIDECARS = ("-wal", "-shm", "-journal")   # soul_manifest._DB_SIDECAR_SUFFIXES 同口径
_KEEP_DAYS = 7


def _integrity_ok(db_path):
    """SQLite integrity_check（迁移 export_bundle 同款前检口径）。"""
    try:
        conn = sqlite3.connect(db_path, timeout=5)
        try:
            return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            conn.close()
    except Exception:
        return False


def backup_databases(state_dir, backups_dir=None, now=None):
    """打包 5 库+侧车到 backups/db_daily/db_YYYYMMDD.zip。

    返回 {"ok", "path", "files", "damaged"}：damaged=带伤库清单（照样
    打包但标注）；任何异常返回 {"ok": False, "error"}——备份失败绝不
    影响主程序。
    """
    now = now or time.time()
    backups_dir = backups_dir or os.path.join(
        os.path.dirname(os.path.abspath(state_dir)), "backups", "db_daily")
    try:
        os.makedirs(backups_dir, exist_ok=True)
        stamp = time.strftime("%Y%m%d", time.localtime(now))
        path = os.path.join(backups_dir, f"db_{stamp}.zip")
        files, damaged = [], []
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in CORE_DBS:
                db_path = os.path.join(state_dir, name)
                if not os.path.isfile(db_path):
                    continue
                # 先打包（含侧车）后检查——integrity 打开连接会触发 WAL
                # checkpoint 消费掉侧车文件（SQLite 干净关闭行为），先查
                # 后打包=侧车永远进不了包（时序实锤）。
                zf.write(db_path, arcname=name)
                files.append(name)
                for suf in _SIDECARS:   # WAL 侧车跟随主库
                    side = db_path + suf
                    if os.path.isfile(side):
                        zf.write(side, arcname=name + suf)
                        files.append(name + suf)
                if not _integrity_ok(db_path):
                    damaged.append(name)
        _prune_old(backups_dir, now)
        return {"ok": True, "path": path, "files": files,
                "damaged": damaged}
    except Exception as e:
        return {"ok": False, "error": str(e)[:120]}


def _prune_old(backups_dir, now, keep_days=_KEEP_DAYS):
    """保留最近 N 天的 db_*.zip（每日一档，超期清理防堆积）。"""
    cutoff = now - keep_days * 86400
    try:
        for name in os.listdir(backups_dir):
            if not (name.startswith("db_") and name.endswith(".zip")):
                continue
            full = os.path.join(backups_dir, name)
            try:
                if os.path.getmtime(full) < cutoff:
                    os.remove(full)
            except OSError:
                continue
    except OSError:
        pass


def due_today(state_dir, now=None):
    """今日是否已备份（watermark 口径——与 soul_daily 同款，独立文件）。"""
    now = now or time.time()
    wm = os.path.join(state_dir, ".db_daily_watermark")
    today = time.strftime("%Y-%m-%d", time.localtime(now))
    try:
        with open(wm, encoding="utf-8") as f:
            return f.read().strip() == today   # True=今日已备，无需再跑
    except OSError:
        return False


def mark_done(state_dir, now=None):
    now = now or time.time()
    wm = os.path.join(state_dir, ".db_daily_watermark")
    try:
        with open(wm, "w", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d", time.localtime(now)))
    except OSError:
        pass


def daily_tick(state_dir, now=None):
    """心跳挂载点：今日未备 → 备份+标记。返回状态串（有动作/告警）或 None。"""
    if due_today(state_dir, now):
        return None
    r = backup_databases(state_dir, now=now)
    if not r.get("ok"):
        return f"⚠️ [P0-5] 数据库备份失败: {r.get('error')}"
    mark_done(state_dir, now)
    note = f"🗄️ [P0-5] 数据库每日备份: {len(r['files'])} 文件 → {r['path']}"
    if r.get("damaged"):
        note += f"（⚠️ 带伤库: {r['damaged']}）"
    return note
