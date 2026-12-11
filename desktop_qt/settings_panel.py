# -*- coding: utf-8 -*-
"""设置看板（0.0.1 新增·读多写少）：
主题切换（两套色值照老板定，不自创）／本机服务状态（5003/9077 三态人话）／
开机自启只读展示（HKCU Run 现状，写＝下一单）／安静时段口径（只读）／
版本信息＋单实例锁说明／数据位置。
红线自查：零写注册表、零 WebView；服务检测走后台线程，面板不卡。"""
import socket
import threading
import urllib.request
import winreg

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
                               QWidget)

import main_window as _mw


class SettingsPanel(QWidget):

    serviceChecked = Signal(str)   # 人话结果 → 主线程刷新标签

    def __init__(self, window):
        super().__init__()
        self._win = window
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        def group(title):
            g = QLabel(title)
            g.setStyleSheet("color:#203170;font-weight:600;")
            lay.addWidget(g)

        # ---- 主题 ----
        group("主题（老板定：默认蓝白，深色可选）")
        row = QHBoxLayout()
        for label, name in (("蓝白", "light"), ("深色", "dark")):
            b = QPushButton(label)
            b.setMinimumHeight(32)
            b.clicked.connect(lambda _c=False, n=name: self._win._switch_theme(n))
            row.addWidget(b)
        lay.addLayout(row)

        # ---- 本机服务状态 ----
        group("本机服务状态")
        self._svc = QLabel("检测中：5003 控制台服务 / 9077 记忆服务…")
        lay.addWidget(self._svc)
        re = QPushButton("重新检测")
        re.setMinimumHeight(30)
        re.clicked.connect(self.refresh_services)
        lay.addWidget(re)

        # ---- 开机自启（只读） ----
        group("开机自启（只读展示，改＝下一单）")
        self._autorun = QLabel("检测中…")
        lay.addWidget(self._autorun)

        # ---- 安静时段（口径只读） ----
        group("安静时段")
        quiet = QLabel("晚 11 点～早 8 点不打扰（口径来源 proactive.py:34 QUIET_HOURS，只读展示）")
        quiet.setWordWrap(True)
        lay.addWidget(quiet)

        # ---- 版本与锁 ----
        group("版本与锁")
        ver = QLabel("程序版本：" + _mw.APP_VERSION
                     + " ｜ 单实例锁：已启用（重复双击自动让位）")
        ver.setWordWrap(True)
        lay.addWidget(ver)

        # ---- 数据位置 ----
        group("数据位置")
        pos = QLabel("偏好数据：%LOCALAPPDATA%\\小橘3号\\ui_cache.json"
                     "（卸载重装不丢布局）")
        pos.setWordWrap(True)
        lay.addWidget(pos)

        lay.addStretch(1)
        self.serviceChecked.connect(self._svc.setText)
        self.refresh_services()
        self.refresh_autorun()

    # ---- 服务检测（后台线程 → 信号回主线程） ----
    def refresh_services(self):
        self._svc.setText("检测中：5003 控制台服务 / 9077 记忆服务…")

        def work():
            s5003 = self._port_open("127.0.0.1", 5003)
            s9077 = self._http_ok("http://127.0.0.1:9077/health")
            msg = ("5003 控制台服务：" + ("在跑" if s5003 else "没跑（按需起停）")
                   + " ｜ 9077 记忆服务：" + ("在跑（health 200）" if s9077 else "没跑"))
            self.serviceChecked.emit(msg)

        threading.Thread(target=work, daemon=True).start()

    def apply_service_text(self, msg):
        self._svc.setText(msg)

    @staticmethod
    def _port_open(host, port):
        try:
            socket.create_connection((host, port), timeout=1).close()
            return True
        except OSError:
            return False

    @staticmethod
    def _http_ok(url):
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                return r.status == 200
        except Exception:
            return False

    # ---- 开机自启只读盘点 ----
    def refresh_autorun(self):
        hits = []
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                               r"Software\Microsoft\Windows\CurrentVersion\Run")
            i = 0
            while True:
                try:
                    name, val, _t = winreg.EnumValue(k, i)
                    i += 1
                except OSError:
                    break
                low = (str(name) + " " + str(val)).lower()
                if "xiaoju" in low or "小橘" in name:
                    hits.append(str(name))
        except Exception:
            pass
        if hits:
            self._autorun.setText("开机自启：已登记（" + "、".join(hits) + "）")
        else:
            self._autorun.setText("开机自启：未检测到小橘相关登记项")
