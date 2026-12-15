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

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

FUSE_WINDOW_S = 600     # 软熔断窗口：10 分钟
FUSE_THRESHOLD = 3      # 同类高危窗口内第 3 次尝试触发停问

# 0.0.54 Q12：确认卡倒计时（超时=自动取消，默认焦点在取消所以误触也安全）。
# env XJ3_QT_HITL_TIMEOUT 可注入秒数（离屏取证用；产品默认 60）。
HITL_TIMEOUT_S = int(os.environ.get("XJ3_QT_HITL_TIMEOUT") or 60)

# 删单条记忆前先把该条全文备份进这张表（老板 13:4x 规矩：先备份再删）。
# 备份写失败时调用方必须拦住删除——没备份的记忆不许删。
TOMBSTONE_SCHEMA = ("CREATE TABLE IF NOT EXISTS memory_tombstones ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                    "ts TEXT NOT NULL,"
                    "memory_id TEXT NOT NULL,"
                    "text TEXT NOT NULL,"
                    "mentioned_at TEXT,"
                    "tags TEXT,"
                    "document_id TEXT,"
                    "source TEXT NOT NULL)")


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
            self._conn.execute(TOMBSTONE_SCHEMA)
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

    def tombstone(self, memory_id, text, mentioned_at="", tags="",
                  document_id="", source="本机"):
        """删前备份该条记忆全部字段。返回 tombstone 行 id；
        None=没写成（调用方必须拦住删除，不许没备份就删）。"""
        if self._conn is None:
            self.last_error = self.last_error or "audit db unavailable"
            return None
        try:
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            cur = self._conn.execute(
                "INSERT INTO memory_tombstones (ts,memory_id,text,mentioned_at,"
                "tags,document_id,source) VALUES (?,?,?,?,?,?,?)",
                (ts, str(memory_id), str(text), str(mentioned_at or ""),
                 str(tags or ""), str(document_id or ""), str(source)))
            self._conn.commit()
            return cur.lastrowid
        except Exception as e:
            self.last_error = repr(e)
            return None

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
        # 0.0.7 返工（老板令）：宽度硬上限 520、高度上限 640——长文案折行、
        # 超高进滚动容器，卡任何情况下不超出屏幕；按钮固定在底部。
        self.setFixedWidth(520)
        self.setMaximumHeight(640)
        self.decision = None              # True=确认执行 False=取消（含第二问否）
        self._runner = None               # 确认后由调用方注入的执行回调
        root = QVBoxLayout(self)
        body = QScrollArea()
        body.setWidgetResizable(True)
        body.setStyleSheet("QScrollArea { border:none; background:transparent; }")
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(12, 10, 12, 4)
        # 0.0.54 Q12：三态展示——「状态：待确认（剩 N 秒）」→「已确认——执行中」
        # → 结果态；超时自动取消（纸面三态的第三态「超时已取消」落在状态行）
        self._state_lbl = QLabel("状态：待确认（剩 %d 秒，超时自动取消）"
                                 % HITL_TIMEOUT_S)
        self._state_lbl.setWordWrap(True)
        self._state_lbl.setStyleSheet(
            "color:#a9b1c1; font-size:11px; background:transparent;")
        lay.addWidget(self._state_lbl)
        self._remaining = HITL_TIMEOUT_S
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._on_countdown)
        self._tick.start()
        for label, value in (("危险等级：", level), ("将动到：", target),
                             ("后果：", consequence)):
            lbl = QLabel(label + value)
            lbl.setWordWrap(True)
            lay.addWidget(lbl)
        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.hide()
        lay.addWidget(self._status)
        body.setWidget(inner)
        root.addWidget(body, 1)
        row = QHBoxLayout()
        self.btn_confirm = QPushButton(confirm_text)
        self.btn_cancel = QPushButton(cancel_text)
        self.btn_close = QPushButton("关闭")
        self.btn_close.hide()
        row.addWidget(self.btn_confirm)
        row.addWidget(self.btn_cancel)
        row.addWidget(self.btn_close)
        root.addLayout(row)
        self.btn_confirm.clicked.connect(self._on_confirm)
        self.btn_cancel.clicked.connect(self._on_cancel)
        self.btn_close.clicked.connect(self.accept)
        self.btn_cancel.setDefault(True)
        apply_offscreen(self)
        HitlDialog._active = self

    def _on_confirm(self):
        self._tick.stop()
        self.decision = True
        self._state_lbl.setText("状态：已确认——执行中")
        self._state_lbl.setStyleSheet(
            "color:#b45309; font-size:11px; font-weight:600;"
            " background:transparent;")
        if self._runner:
            # 三态之「执行中→结果」：卡不关，等 runner 完成回调 _finish 出结果态
            self.btn_confirm.setEnabled(False)
            self.btn_cancel.setEnabled(False)
            self._status.setText("已确认——执行中…")
            self._status.setStyleSheet("color:#b45309; font-weight:600;")
            self._status.show()
            try:
                self._runner(self._finish)
            except Exception as e:
                self._finish(False, "执行异常：%r" % (e,))
        else:
            self.accept()   # 简单模式（无 runner）：确认即关

    def _on_cancel(self):
        self._tick.stop()
        self.decision = False
        if self._runner:
            self._finish(False, "已取消——未执行任何改动")
        else:
            self.reject()

    def _on_countdown(self):
        """0.0.54 Q12：每秒刷新倒计时；到 0＝超时自动取消（第三态）。"""
        self._remaining -= 1
        if self._remaining > 0:
            self._state_lbl.setText("状态：待确认（剩 %d 秒，超时自动取消）"
                                    % self._remaining)
            return
        self._tick.stop()
        self.decision = False
        self.btn_confirm.setEnabled(False)
        self.btn_cancel.setEnabled(False)
        self._state_lbl.setText("状态：超时已取消——未执行任何改动")
        self._state_lbl.setStyleSheet(
            "color:#e0433f; font-size:11px; font-weight:600;"
            " background:transparent;")
        self._status.setText("超时已取消——未执行任何改动")
        self._status.setStyleSheet("color:#e0433f; font-weight:600;")
        self._status.show()
        self.btn_confirm.hide()
        self.btn_cancel.hide()
        self.btn_close.show()
        self.btn_close.setDefault(True)
        QTimer.singleShot(2000, self.reject)   # 无人值守时不挂死窗口

    def _finish(self, ok, msg):
        """三态收口：结果态上卡（成功绿/取消失败红），只留「关闭」。"""
        self._tick.stop()
        color = "#16a34a" if ok else "#e0433f"
        word = "执行成功" if ok else "已取消或失败"
        self._status.setText("%s：%s" % (word, msg))
        self._status.setStyleSheet("color:%s; font-weight:600;" % color)
        self._status.show()
        self.btn_confirm.hide()
        self.btn_cancel.hide()
        self.btn_close.show()
        self.btn_close.setDefault(True)
        self.btn_close.setFocus()

    def showEvent(self, ev):
        self.btn_cancel.setFocus()   # 默认焦点在取消：手滑回车/Esc 都不会执行
        super().showEvent(ev)

    def closeEvent(self, ev):
        if HitlDialog._active is self:
            HitlDialog._active = None
        super().closeEvent(ev)


def ask_hitl(parent, op_type, target, consequence, level="高", runner=None):
    """统一入口。
    runner=None（简单模式）：确认即关，返回 True/False（行为同 0.0.5 之前）。
    runner=回调（三态模式）：确认后卡保持打开进入「执行中」，runner(finish) 启动
    实际动作，动作完成调 finish(ok, 人话消息) → 卡切结果态（成功绿/取消失败红），
    用户点「关闭」才返回。返回值=是否点了确认执行。"""
    dlg = HitlDialog(parent, "危险操作确认 · %s" % op_type, level, target,
                     consequence)
    try:
        if runner is not None:
            dlg._runner = runner
        dlg.exec()
        return dlg.decision is True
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


def show_result_card(parent, title, ok, message):
    """执行结果卡（三态之「成功/取消失败」）：成功绿、取消失败红。
    独立模态卡，点「关闭」收口——不与确认卡嵌套（0.0.7 返工：同进程内
    确认卡保持打开的嵌套 exec 有冻结风险，结果改为独立卡规避）。"""
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setFixedWidth(520)
    dlg.setMaximumHeight(400)
    lay = QVBoxLayout(dlg)
    head = QLabel("执行成功" if ok else "已取消或失败")
    head.setStyleSheet("font-weight:700; font-size:15px; color:%s;"
                       % ("#16a34a" if ok else "#e0433f"))
    lay.addWidget(head)
    msg = QLabel(message)
    msg.setWordWrap(True)
    lay.addWidget(msg)
    btn = QPushButton("关闭")
    btn.clicked.connect(dlg.close)
    lay.addWidget(btn)
    apply_offscreen(dlg)
    dlg.exec()
