# -*- coding: utf-8 -*-
"""Qt 版权限等级持久化（0.0.6 安全骨架）：
独立 SQLite %LOCALAPPDATA%\\小橘3号\\level.db，表 levels
(identity TEXT PRIMARY KEY, level INT, device_id TEXT, updated_at TEXT)。
启动读回（__init__ 即全量载入缓存）；LV3+ 写入必须绑设备（无 device_id 拒写）。
如实口径：这是 Qt 版自己的等级，与旧控制台的 identity.json 权限体系互不相通、
互不感知——界面上按「Qt 版等级」标注，不冒充旧体系。
库文件损坏/缺失走三态：缺失=按空库建表；损坏=报人话+重试建议，不静默。"""
import os
import sqlite3
import time


def default_db_path():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "小橘3号")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "level.db")


class LevelStore:

    def __init__(self, db_path=None):
        self.path = db_path or default_db_path()
        self.last_error = ""
        self.broken = False        # True=库文件损坏（三态之「出错」）
        try:
            self._conn = sqlite3.connect(self.path, timeout=3)
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS levels ("
                "identity TEXT PRIMARY KEY, level INTEGER NOT NULL,"
                "device_id TEXT, updated_at TEXT NOT NULL)")
            self._conn.commit()
        except sqlite3.DatabaseError as e:
            self._conn = None
            self.broken = True
            self.last_error = "等级库损坏（%s）——请关闭程序后重命名 %s 再重试" % (
                repr(e), self.path)

    def set_level(self, identity, level, device_id=""):
        """写入等级。LV3+ 必须绑设备（无 device_id 拒写）。返回 (ok, err)。"""
        if self.broken:
            return False, self.last_error
        try:
            level = int(level)
        except (TypeError, ValueError):
            return False, "等级必须是数字"
        if not (1 <= level <= 4):
            return False, "等级只能在 1~4"
        if level >= 3 and not str(device_id or "").strip():
            return False, "LV3+ 必须绑定设备——先完成手机配对再升级"
        try:
            self._conn.execute(
                "INSERT INTO levels (identity,level,device_id,updated_at)"
                " VALUES (?,?,?,?) ON CONFLICT(identity) DO UPDATE SET"
                " level=excluded.level, device_id=excluded.device_id,"
                " updated_at=excluded.updated_at",
                (str(identity), level, str(device_id or ""),
                 time.strftime("%Y-%m-%d %H:%M:%S")))
            self._conn.commit()
            return True, ""
        except Exception as e:
            self.last_error = repr(e)
            return False, repr(e)

    def get_level(self, identity):
        """读单条；无记录返回 None（三态之「没数据」，调用方说人话）。"""
        if self.broken:
            return None
        try:
            cur = self._conn.execute(
                "SELECT identity,level,device_id,updated_at FROM levels"
                " WHERE identity=?", (str(identity),))
            row = cur.fetchone()
            if row is None:
                return None
            return {"identity": row[0], "level": row[1],
                    "device_id": row[2], "updated_at": row[3]}
        except Exception as e:
            self.last_error = repr(e)
            return None


_STORE = None


def get_store():
    """进程内单例（同一次运行共用一个连接）。"""
    global _STORE
    if _STORE is None:
        _STORE = LevelStore()
    return _STORE
