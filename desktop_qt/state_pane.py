# -*- coding: utf-8 -*-
"""StatePane：三态容器（有数据 / 没数据 / 出错），空白=事故。

主题色从外部注入（apply_theme），不写死——切主题时由 MainWindow 遍历
所有 StatePane 统一刷新。基线色值（index.html）：
正文 15px；hint 深 #6b7688 / 蓝白 #9fb0d9；danger 深 #ef5f5b / 蓝白 #e0433f。
"""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget


class StatePane(QWidget):
    retryClicked = Signal()

    def __init__(self, name="", empty_reason="还没有数据", parent=None):
        super().__init__(parent)
        self._name = name
        self._extras = []
        self._data_actions = []
        self._theme = {"text": "#e6e9ef", "text_hint": "#6b7688", "danger": "#ef5f5b"}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)

        # 数据宿主：默认放文字标签；面板可换装自定义控件（如待办列表）
        self._data_host = QWidget()
        self._data_lay = QVBoxLayout(self._data_host)
        self._data_lay.setContentsMargins(0, 0, 0, 0)
        self._data_label = QLabel()
        self._data_label.setWordWrap(True)
        self._data_lay.addWidget(self._data_label)

        self._empty = QLabel(empty_reason)
        self._empty.setWordWrap(True)
        self._err = QLabel()
        self._err.setWordWrap(True)
        self._retry = QPushButton("重试")
        self._retry.clicked.connect(self.retryClicked.emit)

        lay.addWidget(self._data_host)
        lay.addWidget(self._empty)
        lay.addWidget(self._err)
        lay.addWidget(self._retry)
        self._retry.hide()
        self._apply_pane_style()
        self._show_data()

    # ---------- 主题 ----------
    def apply_theme(self, t):
        self._theme = dict(t)
        self._apply_pane_style()
        if self._data_host.isVisible() and self._data_label.text():
            self.set_data_text(self._data_label.text())
        elif self._empty.isVisible():
            self.set_empty(self._empty.text())
        elif self._err.isVisible():
            self.set_error(self._err.text().replace("出错：", "").split("（点")[0])

    def _apply_pane_style(self):
        t = self._theme
        self._data_label.setStyleSheet(
            "color:%s; font-size:15px; background:transparent;" % t["text"])
        self._empty.setStyleSheet(
            "color:%s; font-size:13px; background:transparent; padding:10px;"
            % t["text_hint"])
        self._err.setStyleSheet(
            "color:%s; font-size:13px; background:transparent; padding:10px;"
            % t["danger"])
        self._retry.setStyleSheet(
            "color:%s; background:transparent; border:1px solid %s; padding:3px 14px;"
            % (t["text"], t["danger"]))

    # ---------- 三态 ----------
    def set_data_text(self, text):
        text = str(text or "").strip()
        if not text:
            self.set_empty("（内容为空——已按「没数据」处理，空白算事故）")
            return
        self._data_label.setText(text)
        self._show_data()

    def set_data_widget(self, w):
        """把数据宿主里的内容换成自定义控件（如待办列表）。"""
        while self._data_lay.count():
            item = self._data_lay.takeAt(0)
            if item.widget():
                item.widget().setParent(None)
        self._data_lay.addWidget(w)
        self._data_label.setParent(None)
        self._show_data()

    def set_data_scroll_text(self, text):
        """多行长文本：放进可滚容器（底边不裁字——秘书复核第 2 条）。"""
        text = str(text or "").strip()
        from PySide6.QtWidgets import QScrollArea
        if not hasattr(self, "_scroll_area"):
            self._scroll_label = QLabel()
            self._scroll_label.setWordWrap(True)
            self._scroll_label.setStyleSheet(
                "color:%s; font-size:15px; background:transparent;" % self._theme["text"])
            self._scroll_area = QScrollArea()
            self._scroll_area.setWidgetResizable(True)
            self._scroll_area.setWidget(self._scroll_label)
            self._scroll_area.setStyleSheet(
                "QScrollArea { background:transparent; border:none; }")
            self._data_lay.addWidget(self._scroll_area)
            self._data_label.setParent(None)
            self._data_label.hide()
        self._scroll_label.setText(text)
        self._show_data()

    def add_data_action(self, label, cb):
        """数据态附按钮（如记忆面板「清空记忆」）：随数据宿主显隐。"""
        b = QPushButton(label)
        b.clicked.connect(cb)
        self._data_actions.append(b)
        self._data_lay.addWidget(b)
        return b

    def set_empty(self, why):
        self._empty.setText(str(why or "还没有数据"))
        self._show_empty()

    def set_error(self, what):
        self._err.setText("出错：%s（点「重试」再试一次）" % str(what or "未知原因"))
        self._show_err()

    def add_error_action(self, label, cb):
        b = QPushButton(label)
        b.clicked.connect(cb)
        b.setStyleSheet(
            "color:%s; background:transparent; border:1px solid %s; padding:3px 12px;"
            % (self._theme["danger"], self._theme["danger"]))
        self._extras.append(b)
        self._err_lay_add(b)
        b.hide()
        return b

    def _err_lay_add(self, b):
        lay = self.layout()
        idx = lay.indexOf(self._retry)
        lay.insertWidget(idx + 1 if idx >= 0 else lay.count(), b)

    # ---------- 显隐 ----------
    def _show_data(self):
        self._data_host.setVisible(True)
        self._empty.hide()
        self._err.hide()
        for b in self._extras:
            b.hide()
        self._retry.hide()

    def _show_empty(self):
        self._data_host.hide()
        self._err.hide()
        for b in self._extras:
            b.hide()
        self._empty.show()

    def _show_err(self):
        self._data_host.hide()
        self._empty.hide()
        for b in self._extras:
            b.show()
        self._err.show()

    def is_blank(self):
        return (not self._data_host.isVisible() and not self._empty.isVisible()
                and not self._err.isVisible())

    def state_summary(self):
        """（态, 首行文本）——离线验收取证用。空白返回（'空白(事故)', ''）。"""
        if self._data_host.isVisible():
            sl = getattr(self, "_scroll_label", None)
            if sl is not None and sl.text():
                return ("数据", sl.text().split("\n")[0][:40])
            if self._data_label.text():
                return ("数据", self._data_label.text().split("\n")[0][:40])
            return ("数据(自定义控件)", "")
        if self._empty.isVisible():
            return ("没数据", self._empty.text()[:40])
        if self._err.isVisible():
            return ("出错", self._err.text()[:40])
        return ("空白(事故)", "")
