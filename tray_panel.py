#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""后台支撑件状态面板 v4（2026-12-13 按老板更正：右侧是滑动开关，不是按钮）。

老板原话：像 DSH 插件列表那种开关——圆角胶囊轨道＋白色圆点，开=轨道蓝滑块
靠右，关=轨道灰滑块靠左，点一下切换带约 0.14 秒动画。

规矩：
  开关状态只认真实服务（每 3 秒随 tray_state.json 重新同步，不自记假状态）；
  记忆库行拨「关」先弹一次确认（唯一行）；知识库/嵌入直接生效；
  定时任务行没有开关，只有文字；
  只有托盘拉起才出现（左键单击或菜单），不自弹不抢焦点；三态齐全；
  attached_to_xiaoju=False＝小橘3号那一行根本不画。
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hindsight_tray import (STATE_PATH, OPS_LOGS, CREATE_NO_WINDOW,  # noqa: E402
                            ATTACHED_TO_XIAOJU)
import window_pin  # noqa: E402

from PySide6.QtCore import (QPropertyAnimation, Property, Qt, QTimer)  # noqa: E402
from PySide6.QtGui import QColor, QPainter  # noqa: E402
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout,  # noqa: E402
                               QLabel, QMessageBox, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

DOT = {"green": "#22c55e", "yellow": "#eab308", "red": "#ef4444",
       "gray": "#9ca3af", "ok": "#22c55e", "bad": "#ef4444",
       "down": "#9ca3af", "pending": "#9ca3af"}
CLS_TEXT = {"ok": "正常", "bad": "异常", "down": "未启动", "pending": "探测中"}
ACTION_OF = {"kb": "--start-kb", "ollama": "--start-ollama", "mem": "--start-mem"}
STOP_OF = {"kb": "--stop-kb", "ollama": "--stop-ollama", "mem": "--stop-mem"}
TRACK_OFF = QColor("#C8CDD4")
TRACK_ON = QColor("#2563eb")
MARGIN = 14
BTN_W = 76                    # 刷新/关闭


def load_snap():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


class Dot(QLabel):
    def __init__(self, color, size=12):
        super().__init__()
        self._color = color
        self.setFixedSize(size, size)

    def set_color(self, color):
        self._color = color
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(DOT.get(self._color, DOT["gray"])))
        p.setPen(Qt.NoPen)
        p.drawEllipse(0, 0, self.width() - 1, self.height() - 1)


class ToggleSwitch(QWidget):
    """DSH 插件开关同款：胶囊轨道＋白圆点，点击切换，140ms 滑动动画。"""

    def __init__(self, on_toggle=None):
        super().__init__()
        self.setFixedSize(36, 20)
        self.setCursor(Qt.PointingHandCursor)
        self._checked = False
        self._pos = 0.0
        self._on_toggle = on_toggle      # callable(target: bool) -> bool（可否决）
        self._anim = QPropertyAnimation(self, b"knobPos", self)
        self._anim.setDuration(140)

    # 对外状态（真实同步口）
    def setChecked(self, v):
        v = bool(v)
        self._anim.stop()
        self._checked = v
        self._pos = 1.0 if v else 0.0
        self.update()

    def isChecked(self):
        return self._checked

    def toggle(self):
        target = not self._checked
        if self._on_toggle is not None and not self._on_toggle(target):
            return                        # 被否决（如记忆行确认点了「先不停」）
        self._animate_to(target)

    def _animate_to(self, v):
        self._checked = v
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if v else 0.0)
        self._anim.start()

    def mousePressEvent(self, e):
        self._press_inside = self.rect().contains(e.position().toPoint())

    def mouseReleaseEvent(self, e):
        if getattr(self, "_press_inside", False) and \
                self.rect().contains(e.position().toPoint()):
            self.toggle()

    # 动画属性
    def getKnobPos(self):
        return self._pos

    def setKnobPos(self, v):
        self._pos = float(v)
        self.update()

    knobPos = Property(float, getKnobPos, setKnobPos)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        t = self._pos
        track = QColor()
        track.setRedF(TRACK_OFF.redF() + (TRACK_ON.redF() - TRACK_OFF.redF()) * t)
        track.setGreenF(TRACK_OFF.greenF() + (TRACK_ON.greenF() - TRACK_OFF.greenF()) * t)
        track.setBlueF(TRACK_OFF.blueF() + (TRACK_ON.blueF() - TRACK_OFF.blueF()) * t)
        p.setPen(Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(0, 0, 36, 20, 10, 10)
        x = 2 + t * (36 - 4 - 16)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(int(round(x)), 2, 16, 16)


def _hline():
    f = QFrame()
    f.setFrameShape(QFrame.HLine)
    f.setFrameShadow(QFrame.Sunken)
    return f


class Panel(QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("后台支撑件状态")
        self.setFixedSize(500, 620)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(MARGIN, 12, MARGIN, 10)
        self.root.setSpacing(8)

        head = QHBoxLayout()
        self.dot_overall = Dot("gray", 14)
        self.lbl_overall = QLabel("读取中…")
        self.lbl_overall.setStyleSheet("font-weight:600;")
        head.addWidget(self.dot_overall)
        head.addWidget(self.lbl_overall)
        head.addStretch(1)
        self.lbl_ts = QLabel("")
        self.lbl_ts.setStyleSheet("color:#6b7280;font-size:11px;")
        head.addWidget(self.lbl_ts)
        self.root.addLayout(head)

        self.lbl_fresh = QLabel("")
        self.lbl_fresh.setStyleSheet("color:#6b7280;font-size:11px;")
        self.root.addWidget(self.lbl_fresh)
        self.root.addWidget(_hline())

        # ── 服务行（老板草图：左文字 + 右滑动开关）
        self.svc_rows = {}
        for key, name, port in (("mem", "记忆服务", 9077),
                                ("kb", "知识库", 8090),
                                ("ollama", "嵌入 Ollama", 11434)):
            row = QHBoxLayout()
            row.setSpacing(10)
            d = Dot("gray")
            lbl = QLabel("%s · %d" % (name, port))
            lbl.setFixedWidth(130)
            det = QLabel("…")
            det.setStyleSheet("color:#374151;")
            sw = ToggleSwitch(lambda target, k=key: self._on_switch(k, target))
            for w in (d, lbl):
                row.addWidget(w)
            row.addWidget(det, 1)
            row.addWidget(sw)
            self.root.addLayout(row)
            self.svc_rows[key] = {"dot": d, "det": det, "sw": sw, "lbl": lbl}
        self.root.addWidget(_hline())

        # ── 定时任务区（没有开关，只有文字）
        self.lbl_tasks_head = QLabel("定时任务（上次运行 · 结果）")
        self.lbl_tasks_head.setStyleSheet("color:#6b7280;font-size:11px;")
        self.root.addWidget(self.lbl_tasks_head)
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(3)
        self.task_lbls = []
        for i in range(6):
            lab = QLabel("")
            lab.setStyleSheet("font-size:11px;color:#374151;")
            grid.addWidget(lab, i, 0)
            self.task_lbls.append(lab)
        self.root.addLayout(grid)

        # ── 窗口置顶区（2026-12-17 老板定：集成在红绿灯，能选哪个窗口在最上面）──
        self.lbl_pin_head = QLabel("窗口置顶（选一个窗口保持最上层；换选自动放开旧的）")
        self.lbl_pin_head.setStyleSheet("color:#6b7280;font-size:11px;")
        self.root.addWidget(self.lbl_pin_head)
        self.pin_scroll = QScrollArea()
        self.pin_scroll.setWidgetResizable(True)
        self.pin_scroll.setMinimumHeight(96)
        self.pin_scroll.setMaximumHeight(150)
        self.pin_host = QWidget()
        self.pin_lay = QVBoxLayout(self.pin_host)
        self.pin_lay.setContentsMargins(0, 0, 0, 0)
        self.pin_lay.setSpacing(3)
        self.pin_scroll.setWidget(self.pin_host)
        self.root.addWidget(self.pin_scroll, 1)
        self.lbl_pin_hint = QLabel(
            "点「置顶」不改大小/位置/焦点、不抢前台；同一时刻只置顶一个；"
            "托盘退出时自动全部取消。")
        self.lbl_pin_hint.setWordWrap(True)
        self.lbl_pin_hint.setStyleSheet("color:#6b7280;font-size:11px;")
        self.root.addWidget(self.lbl_pin_hint)
        self.root.addStretch(1)

        if ATTACHED_TO_XIAOJU:
            self.lbl_xiaoju = QLabel("小橘3号：（已接线，状态待接）")
            self.root.addWidget(self.lbl_xiaoju)
        else:
            self.lbl_xiaoju = None

        foot = QHBoxLayout()
        foot.addStretch(1)
        b_refresh = QPushButton("刷新")
        b_refresh.setFixedWidth(BTN_W)
        b_refresh.clicked.connect(self.reload)
        b_close = QPushButton("关闭")
        b_close.setFixedWidth(BTN_W)
        b_close.clicked.connect(self.close)
        foot.addWidget(b_refresh)
        foot.addWidget(b_close)
        self.root.addLayout(foot)

        self._poll = {"n": 0, "key": None, "mode": None}
        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._poll_action)
        self.reload()

    # ---------- 渲染（状态只认真实文件） ----------
    def reload(self):
        self.refresh_pins()
        snap = load_snap()
        if snap is None:
            self.lbl_overall.setText("还没有数据")
            self.lbl_overall.setStyleSheet("font-weight:600;color:#6b7280;")
            self.dot_overall.set_color("gray")
            self.lbl_ts.setText("")
            self.lbl_fresh.setText(
                "托盘没在跑或刚装好，还没有任何一次探测——点【刷新】重试。")
            for k in self.svc_rows:
                self.svc_rows[k]["det"].setText("…")
                self.svc_rows[k]["sw"].setChecked(False)
            for lab in self.task_lbls:
                lab.setText("")
            return
        age = 9999
        try:
            t = time.strptime(snap.get("ts", ""), "%Y-%m-%d %H:%M:%S")
            age = max(0, int(time.time() - time.mktime(t)))
        except Exception:
            pass
        overall = snap.get("overall", "gray")
        self.dot_overall.set_color(overall)
        text = {"green": "后台全部正常", "yellow": "有支撑件异常",
                "red": "记忆服务异常", "gray": "记忆服务没在跑"}.get(
                    overall, overall)
        self.lbl_overall.setText(text)
        self.lbl_overall.setStyleSheet("font-weight:600;")
        self.lbl_ts.setText("数据时间 %s" % snap.get("ts", "?"))
        if age <= 30:
            self.lbl_fresh.setText("托盘在跑（数据 %d 秒前）" % age)
            self.lbl_fresh.setStyleSheet("color:#16a34a;font-size:11px;")
        elif age <= 120:
            self.lbl_fresh.setText("托盘可能没在跑（数据 %d 秒前）" % age)
            self.lbl_fresh.setStyleSheet("color:#d97706;font-size:11px;")
        else:
            self.lbl_fresh.setText(
                "托盘没在跑（数据停于 %s）——灯与数据不会再更新" % snap.get("ts", "?"))
            self.lbl_fresh.setStyleSheet("color:#dc2626;font-size:11px;")

        by_key = {x.get("key"): x for x in snap.get("services") or []}
        for key, row in self.svc_rows.items():
            x = by_key.get(key)
            if not x:
                row["det"].setText("…")
                row["sw"].setChecked(False)
                continue
            cls = x.get("cls", "pending")
            row["dot"].set_color(cls)
            row["det"].setText("%s · %s" % (CLS_TEXT.get(cls, cls),
                                            x.get("detail", "")))
            if self._poll["key"] == key:
                continue                      # 动作进行中：开关别被中间态掰回去
            row["sw"].setChecked(cls == "ok")  # 在跑=开，停了=关（真实同步）

        tasks = snap.get("tasks") or []
        if snap.get("task_error"):
            for i, lab in enumerate(self.task_lbls):
                lab.setText("定时任务查不到（%s）" % snap["task_error"] if i == 0 else "")
                lab.setStyleSheet("font-size:11px;color:#d97706;")
        elif not tasks:
            for i, lab in enumerate(self.task_lbls):
                lab.setText("定时任务还没查过（托盘每约 1 分钟查一次）" if i == 0 else "")
                lab.setStyleSheet("font-size:11px;color:#6b7280;")
        else:
            for i, lab in enumerate(self.task_lbls):
                if i < len(tasks):
                    t = tasks[i]
                    lab.setText("%s · %s" % (t.get("label", "?"), t.get("text", "")))
                    bad = bool(t.get("colorable_bad")) or not t.get("ok")
                    lab.setStyleSheet("font-size:11px;color:%s;"
                                      % ("#dc2626" if bad else "#374151"))
                else:
                    lab.setText("")

    # ---------- 窗口置顶（2026-12-17 新区） ----------
    def refresh_pins(self):
        """枚举可见窗口 → 行列表（程序名+标题+置顶/取消按钮；单选已置顶芯片）。"""
        reg = window_pin.load_reg() or {}
        reg_hwnd = int(reg.get("hwnd") or 0)
        while self.pin_lay.count():
            it = self.pin_lay.takeAt(0)
            w = it.widget()
            if w:
                w.deleteLater()
        rows = window_pin.filter_rows(window_pin.enumerate_windows())
        if not rows:
            empty = QLabel("没发现可置顶的窗口（有标题的可见窗口才列出）——点「刷新」重试。")
            empty.setWordWrap(True)
            empty.setStyleSheet("font-size:11px;color:#6b7280;")
            self.pin_lay.addWidget(empty)
            return
        for r in rows:
            roww = QWidget()
            rl = QHBoxLayout(roww)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(6)
            exe_lab = QLabel((r.get("exe") or "?")[:16])
            exe_lab.setFixedWidth(110)
            exe_lab.setStyleSheet("font-size:11px;color:#6b7280;")
            title = r.get("title") or ""
            tit_lab = QLabel(title[:28] + ("…" if len(title) > 28 else ""))
            tit_lab.setToolTip(title)
            tit_lab.setStyleSheet("font-size:11px;color:#374151;")
            rl.addWidget(exe_lab)
            rl.addWidget(tit_lab, 1)
            pinned = int(r["hwnd"]) == reg_hwnd
            if pinned:
                chip = QLabel("已置顶")
                chip.setStyleSheet(
                    "QLabel { color:#2563eb; background:rgba(37,99,235,.12);"
                    " border-radius:8px; padding:1px 8px; font-size:11px; }")
                rl.addWidget(chip)
            btn = QPushButton("取消置顶" if pinned else "置顶")
            btn.setFixedHeight(20)
            btn.setMinimumWidth(72)
            btn.setStyleSheet(
                "QPushButton { background:#2a2f39; color:#374151;"
                " border:1px solid #343a46; border-radius:6px;"
                " padding:1px 10px; font-size:11px; }"
                "QPushButton:hover { background:#323845; }")
            btn.clicked.connect(lambda _c=False, h=int(r["hwnd"]),
                                t=r.get("title") or "", p=int(r["pid"]),
                                is_pin=pinned: self._pin_action(h, t, p, is_pin))
            rl.addWidget(btn)
            self.pin_lay.addWidget(roww)
        self.pin_lay.addStretch(1)

    def _pin_action(self, hwnd, title, pid, is_pinned):
        if is_pinned:
            ok, msg = window_pin.unpin_window(hwnd)
        else:
            ok, msg = window_pin.pin_window(hwnd, title, pid)
        self.lbl_pin_hint.setText(
            "点「置顶」不改大小/位置/焦点、不抢前台；同一时刻只置顶一个；"
            "托盘退出时自动全部取消。（%s）" % msg)
        self.refresh_pins()

    # ---------- 开关动作 ----------
    def _on_switch(self, key, target):
        """点开关→确认（仅记忆行拨关）→回调托盘 CLI。返回 False=否决不动画。"""
        if key == "mem" and not target:
            if not self._confirm_stop_mem():
                return False
        arg = ACTION_OF[key] if target else STOP_OF[key]
        snap = load_snap() or {}
        tray_py = snap.get("tray_py") or sys.executable
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "hindsight_tray.py")
        try:
            subprocess.Popen([tray_py, script, arg],
                             creationflags=CREATE_NO_WINDOW, close_fds=True)
        except Exception as e:
            self.svc_rows[key]["det"].setText("操作失败：%s" % e)
            return False
        self._poll = {"n": 0, "key": key,
                      "mode": "start" if target else "stop"}
        self.svc_rows[key]["sw"]._animate_to(target)   # 先给手感，真实态随后跟
        self._timer.start()
        return True

    def _confirm_stop_mem(self):
        box = QMessageBox(self)
        box.setWindowTitle("停止记忆服务？")
        box.setText("记忆服务存着你全部的记忆。\n确定要停止吗？停止期间，对话查不到记忆。")
        yes = box.addButton("停止", QMessageBox.YesRole)
        no = box.addButton("先不停", QMessageBox.NoRole)
        box.setDefaultButton(no)
        if os.environ.get("XJ3_QT_OFFSCREEN") == "1":
            box.setAttribute(Qt.WA_DontShowOnScreen, True)   # 离屏纪律
        box.exec()
        return box.clickedButton() is yes

    def _poll_action(self):
        key = self._poll["key"]
        mode = self._poll["mode"]
        if key is None:
            self._timer.stop()
            return
        self._poll["n"] += 1
        snap = load_snap()
        x = {}
        if snap:
            for it in snap.get("services") or []:
                if it.get("key") == key:
                    x = it
                    break
        done = ((mode == "start" and x.get("cls") == "ok")
                or (mode == "stop" and x.get("cls") in ("down", "bad"))
                or self._poll["n"] >= 23)
        if done:
            self._poll = {"n": 0, "key": None, "mode": None}
            self._timer.stop()
            self.reload()
        else:
            self.reload()


def main():
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv)
    panel = Panel()
    # 测试模式（旗标文件存在才启用）：窗口挪到屏幕外 32000 处——窗口真实存在
    # （IsWindowVisible=True、可被 EnumWindows 枚举），老板屏幕上不可见、无任务栏项。
    test = os.path.exists(os.path.join(OPS_LOGS, "panel_test_mode.flag"))
    if test:
        panel.setWindowFlags(panel.windowFlags() | Qt.Tool)
        panel.move(-32000, -32000)
    panel.show()
    if test:
        def _mark():
            with open(r"F:\Orangepi_number3\.scratch\panel_spawn_ok.json", "w",
                      encoding="utf-8") as f:
                json.dump({"pid": os.getpid(),
                           "winid": int(panel.winId()),
                           "visible": panel.isVisible(),
                           "ts": time.strftime("%Y-%m-%d %H:%M:%S")}, f)
            quit_ms = int(os.environ.get(
                "XJ3_TRAY_PANEL_TEST_QUIT_MS", "2500"))
            QTimer.singleShot(quit_ms, app.quit)
        QTimer.singleShot(1200, _mark)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
