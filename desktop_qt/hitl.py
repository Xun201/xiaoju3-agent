# -*- coding: utf-8 -*-
"""高危操作统一闸（HITL 确认卡 + 审计表 + 软熔断）——老板 2026-12-11 拍板三件套。

- 弹卡范围（老板拍板，逐字执行）：删东西 / 覆盖文件 / 装卸载程序 / 动钱 /
  改系统设置才弹；看、查、翻页、算数据不弹只记日志；中危做完告知不拦。
- 审计表：独立 SQLite（默认 %LOCALAPPDATA%\\小橘3号\\audit.db；环境变量
  XJ3_QT_AUDIT_PATH 可注入测试路径），绝不写 long_term.db、绝不碰生产记忆库。
  写入失败绝不静默：record() 返回 False 并带 last_error，调用方必须上屏
  「审计记录没写成」——审计缺失本身就是风险。
- 软熔断：同类高危 10 分钟窗口内第 3 次尝试 → 先停一次问「你确定要一直这样吗？」；
  同一窗口内只停一次（问过即放行，不做每步无限弹卡——老板 12-11 弹窗轰炸教训）。
- 卡是软件窗口内的 Qt 原生 QDialog：危险等级 / 将动到 / 后果 三段说明，
  「确认执行」「取消」两钮，默认焦点在取消，Esc=取消。零系统气泡零命令行窗。
- 测试钩子（默认关，产品行为零变化）：XJ3_QT_OFFSCREEN=1 时弹卡不上屏。
"""
import os
import sqlite3
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout)

FUSE_WINDOW_S = 600     # 软熔断窗口：10 分钟
FUSE_THRESHOLD = 3      # 同类高危窗口内第 3 次尝试触发停问


def apply_offscreen(widget):
    """测试钩子：XJ3_QT_OFFSCREEN=1 时该窗口不上屏（离屏取证用）。"""
    if os.environ.get("XJ3_QT_OFFSCREEN") == "1":
        widget.setAttribute(Qt.WA_DontShowOnScreen, True)


def _default_audit_path():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "小橘3号")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "audit.db")


class AuditDb:
    """审计表（独立 SQLite）：时间 / 操作类型 / 目标摘要 / 决策 / 结果 / 来源。"""

    SCHEMA = ("CREATE TABLE IF NOT EXISTS hitl_audit ("
              "id INTEGER PRIMARY KEY AUTOINCREMENT,"
              "ts TEXT NOT NULL,"
              "op_type TEXT NOT NULL,"
              "target TEXT NOT NULL,"
              "decision TEXT NOT NULL,"
              "result TEXT NOT NULL,"
              "source TEXT NOT NULL)")

    def __init__(self, path=None):
        self.path = path or os.environ.get("XJ3_QT_AUDIT_PATH") or _default_audit_path()
        self.last_error = ""
        self._conn = None
        try:
            self._conn = sqlite3.connect(self.path, timeout=3)
            self._conn.execute(self.SCHEMA)
            self._conn.commit()
        except Exception as e:
            self._conn = None
            self.last_error = repr(e)

    def record(self, op_type, target, decision, result, source="本机"):
        """写一行审计。False=没写成（调用方必须上屏警告，不许静默）。"""
        if self._conn is None:
            return False
        try:
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            self._conn.execute(
                "INSERT INTO hitl_audit (ts,op_type,target,decision,result,source)"
                " VALUES (?,?,?,?,?,?)",
                (ts, op_type, target, decision, result, source))
            self._conn.commit()
            return True
        except Exception as e:
            self.last_error = repr(e)
            return False

    def rows(self, limit=50):
        """按时间倒序取审计行（对账/回执贴原文用）。"""
        if self._conn is None:
            return []
        try:
            cur = self._conn.execute(
                "SELECT ts,op_type,target,decision,result,source FROM hitl_audit"
                " ORDER BY id DESC LIMIT ?", (limit,))
            return cur.fetchall()
        except Exception as e:
            self.last_error = repr(e)
            return []


_SINGLETON = {}


def get_audit():
    """进程内单例审计库（同一次运行共用一个连接与路径）。"""
    if "audit" not in _SINGLETON:
        _SINGLETON["audit"] = AuditDb()
    return _SINGLETON["audit"]


def get_fuse():
    if "fuse" not in _SINGLETON:
        _SINGLETON["fuse"] = SoftFuse()
    return _SINGLETON["fuse"]


class SoftFuse:
    """同类高危 10 分钟窗口内第 3 次尝试 → 停一次；同窗口内只停一次。"""

    def __init__(self):
        self._hits = {}    # op_type -> [尝试时间戳]
        self._fired = {}   # op_type -> 上次停问时间

    def check(self, op_type, now=None):
        """True=本次该熔断停问（同时记下已停）；False=正常走确认卡。"""
        now = time.time() if now is None else now
        lst = [t for t in self._hits.get(op_type, []) if now - t < FUSE_WINDOW_S]
        lst.append(now)
        self._hits[op_type] = lst
        if len(lst) >= FUSE_THRESHOLD and now - self._fired.get(op_type, 0.0) >= FUSE_WINDOW_S:
            self._fired[op_type] = now
            return True
        return False


class HitlDialog(QDialog):
    """危险操作确认卡（软件窗口内）。_active 供离屏自测定位当前活动卡。"""

    _active = None

    def __init__(self, parent, title, level, target, consequence,
                 confirm_text="确认执行", cancel_text="取消"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        for label, value in (("危险等级：", level), ("将动到：", target),
                             ("后果：", consequence)):
            lbl = QLabel(label + value)
            lbl.setWordWrap(True)
            lay.addWidget(lbl)
        row = QHBoxLayout()
        self.btn_confirm = QPushButton(confirm_text)
        self.btn_cancel = QPushButton(cancel_text)
        row.addWidget(self.btn_confirm)
        row.addWidget(self.btn_cancel)
        lay.addLayout(row)
        self.btn_confirm.clicked.connect(self.accept)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_cancel.setDefault(True)
        apply_offscreen(self)
        HitlDialog._active = self

    def showEvent(self, ev):
        self.btn_cancel.setFocus()   # 默认焦点在取消：手滑回车/Esc 都不会执行
        super().showEvent(ev)

    def closeEvent(self, ev):
        if HitlDialog._active is self:
            HitlDialog._active = None
        super().closeEvent(ev)


def ask_hitl(parent, op_type, target, consequence, level="高"):
    """统一入口：弹卡等决策。True=确认执行；False=取消（含 Esc）。"""
    dlg = HitlDialog(parent, "危险操作确认 · %s" % op_type, level, target,
                     consequence)
    try:
        return dlg.exec() == QDialog.Accepted
    finally:
        if HitlDialog._active is dlg:
            HitlDialog._active = None


def ask_fuse_stop(parent, op_type):
    """软熔断停问卡：「你确定要一直这样吗？」True=用户确认继续。"""
    dlg = HitlDialog(
        parent, "软熔断 · %s" % op_type, "重复操作",
        "10 分钟内第 %d 次同类危险操作" % FUSE_THRESHOLD,
        "短时间内反复出现同类高危操作不正常——先停下来问一次；"
        "确认后本次放行，不再每步弹卡。",
        confirm_text="确定要一直这样（继续）", cancel_text="先不做了")
    return dlg.exec() == QDialog.Accepted
