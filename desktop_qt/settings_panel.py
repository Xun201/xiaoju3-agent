# -*- coding: utf-8 -*-
"""设置看板（0.0.1 新增·读多写少）：
主题切换（两套色值照老板定，不自创）／本机服务状态（5003/9077 三态人话）／
开机自启只读展示（HKCU Run 现状，写＝下一单）／安静时段口径（只读）／
版本信息＋单实例锁说明／数据位置。
红线自查：零写注册表、零 WebView；服务检测走后台线程，面板不卡。"""
import json
import socket
import threading
import urllib.request
import winreg

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout,
                               QWidget)

import level_store as _lsto
import main_window as _mw
import pairing_server as _psrv


class SettingsPanel(QWidget):

    serviceChecked = Signal(str)   # 人话结果 → 主线程刷新标签

    def __init__(self, window):
        super().__init__()
        self._win = window
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)
        self._lay = lay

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

        # ---- 自主边界（0.0.7：抄旧控制台 popover 口径，复用唯一解析口） ----
        so_btn = QPushButton("小橘能自己干什么（自主边界）")
        so_btn.setMinimumHeight(32)
        so_btn.clicked.connect(lambda: self._win._show_standing_orders())
        lay.addWidget(so_btn)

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

        # ---- 手机配对（0.0.6 安全骨架；只听 127.0.0.1，不出本机） ----
        group("手机配对（手机输这个码与电脑配对）")
        self._pair_code = QLabel("配对服务启动中…")
        big = QFont()
        big.setPixelSize(26)
        big.setBold(True)
        self._pair_code.setFont(big)
        lay.addWidget(self._pair_code)
        self._pair_hint = QLabel()
        self._pair_hint.setWordWrap(True)
        lay.addWidget(self._pair_hint)
        self._pair_devs_title = QLabel("已配对设备：")
        lay.addWidget(self._pair_devs_title)
        self._pair_devs = QListWidget()
        self._pair_devs.setMaximumHeight(64)
        lay.addWidget(self._pair_devs)
        self._pair_revoke = QPushButton("吊销选中的设备")
        self._pair_revoke.clicked.connect(self._revoke_selected)
        lay.addWidget(self._pair_revoke)
        self._pair_err = ""
        self._pair_wait = 0
        self._pair_dev_sig = ""
        self._pair_retry = QPushButton("重试")
        self._pair_retry.clicked.connect(self._retry_pairing)
        self._lay.addWidget(self._pair_retry)
        self._pair_retry.hide()

        # ---- 权限等级（Qt 版自己的等级，与旧控制台体系互不相通） ----
        group("权限等级（Qt 版）")
        self._level = QLabel("读取中…")
        self._level.setWordWrap(True)
        lay.addWidget(self._level)

        lay.addStretch(1)
        self.serviceChecked.connect(self._svc.setText)
        self.refresh_services()
        self.refresh_autorun()
        self._pair_timer = QTimer(self)
        self._pair_timer.setInterval(1000)
        self._pair_timer.timeout.connect(self._tick_pairing)
        self._pair_timer.start()
        self._tick_pairing()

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

    # ---- 手机配对 + 权限等级（每秒对账；警告前置，不被其他状态语覆盖）----
    def _tick_pairing(self):
        srv = _psrv.get_active()
        store = _lsto.get_store()
        # --- 配对组 ---
        if srv is None:
            if self._pair_err:
                self._pair_code.setText("配对服务启动失败")
                self._pair_hint.setText("原因：%s —— 处理后点「重试」。" % self._pair_err)
            elif self._pair_wait < 40:
                self._pair_wait += 1
                self._pair_code.setText("配对服务启动中…")
                self._pair_hint.setText("正在找空闲端口（9099 起）。40 秒仍没起来会显示原因。")
            else:
                self._pair_code.setText("配对服务启动失败")
                self._pair_hint.setText("9099~9118 端口全被占用——释放后点「重试」。")
                self._pair_retry.show()
            return
        self._pair_retry.hide()
        st = srv.status()
        if st.get("code"):
            self._pair_code.setText("配对码 %s（剩 %d 秒）" % (st["code"], st["expires_in"]))
            self._pair_hint.setText("手机与电脑连同一网络后，在手机端输入此码完成配对"
                                    "（只在本机 %s 端口通信，不上外网）。" % st["port"])
        else:
            self._pair_code.setText("本次配对码已使用或过期——3 秒后出新码…")
            self._pair_hint.setText("手机端输入此码完成配对（只在本机 %s 端口通信，不上外网）。"
                                    % st["port"])
        sig = json.dumps([d.get("device_id") for d in st.get("devices") or []])
        if sig != self._pair_dev_sig:
            self._pair_dev_sig = sig
            self._pair_devs.clear()
            for d in st.get("devices") or []:
                it = QListWidgetItem("%s（%s，%s 配对）"
                                     % (d.get("name"), d.get("device_id"),
                                        d.get("paired_at")))
                it.setData(Qt.UserRole, d.get("device_id"))
                self._pair_devs.addItem(it)
            if not (st.get("devices") or []):
                hint = QListWidgetItem("还没有配对的设备——输上面的码即可配对")
                hint.setFlags(hint.flags() & ~Qt.ItemIsSelectable)   # 提示行不可选
                self._pair_devs.addItem(hint)
        # --- 权限等级组（Qt 版） ---
        if store.broken:
            self._level.setText("出错：%s" % store.last_error)
            return
        row = store.get_level("qt-local")
        if row is None:
            self._level.setText("尚未设置等级（默认视为 Lv.1）——手机配对完成后可升级。")
        else:
            self._level.setText("当前等级：Lv.%d ｜ 保存时间：%s ｜ 绑定设备：%s"
                                % (row["level"], row["updated_at"],
                                   row["device_id"] or "未绑定"))

    def _retry_pairing(self):
        self._pair_err = ""
        self._pair_wait = 0
        self._pair_retry.hide()
        try:
            _psrv.start_pairing_server()
        except Exception as e:
            self._pair_err = repr(e)

    def _revoke_selected(self):
        srv = _psrv.get_active()
        it = self._pair_devs.currentItem()
        if srv is None or it is None:
            return
        dev = it.data(Qt.UserRole)
        if dev:
            srv.revoke(str(dev))
