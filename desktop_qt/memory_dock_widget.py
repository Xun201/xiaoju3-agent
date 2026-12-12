# -*- coding: utf-8 -*-
"""记忆 dock 面板（第三根柱子·翻页版）：
三态（9077 在跑有条目／在跑没条目／没跑→【启动记忆服务】）＋分页翻全部
（增长式 limit 重拉：50→100→…，到底人话「到头了，共 N 条」）＋
「清空记忆」按钮（两次确认走 main_window._clear_memory）。零 WebView。"""
import threading

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMenu, QPushButton, QVBoxLayout, QWidget)

import data_sources as ds


class MemoryDockWidget(QWidget):

    statusChanged = Signal(str)
    totalKnown = Signal(int)          # 9077 报告的总条数（清空确认弹窗用）
    pageReady = Signal(dict)          # 取数线程 → 主线程（渲染唯一入口，跨线程安全）

    def __init__(self, sim=False, clear_cb=None, start_cb=None, delete_cb=None,
                 parent=None):
        super().__init__(parent)
        self._sim = sim
        self._clear_cb = clear_cb
        self._start_cb = start_cb
        self._delete_cb = delete_cb
        self._limit = 50
        self._items = []
        self._complete = False
        self._fetching = False
        self._total9077 = None
        self.pageReady.connect(self._render)   # 跨线程：自动排队回主线程渲染

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        # 0.0.8（老板真机验收实锤）：删除入口常驻顶部（不滚动就可见）；
        # 列表每行行尾带「删」小按钮；右键菜单兜底。三个入口同一条确认链路。
        srow = QHBoxLayout()
        self.status = QLabel("读取中…")
        self.status.setWordWrap(True)
        srow.addWidget(self.status, 1)
        self.del_btn = QPushButton("删除选中")
        self.del_btn.clicked.connect(self._on_delete)
        self.del_btn.setToolTip("先在列表里点选一条，再点这里；走高危确认卡，删前自动备份")
        srow.addWidget(self.del_btn)
        lay.addLayout(srow)

        self.listw = QListWidget()
        self.listw.setContextMenuPolicy(Qt.CustomContextMenu)
        self.listw.customContextMenuRequested.connect(self._row_menu)
        lay.addWidget(self.listw, 1)

        brow = QHBoxLayout()
        self.more_btn = QPushButton("加载更多")
        self.more_btn.clicked.connect(self.load_more)
        brow.addWidget(self.more_btn)
        self.clear_btn = QPushButton("清空记忆")
        self.clear_btn.clicked.connect(self._on_clear)
        brow.addWidget(self.clear_btn)
        lay.addLayout(brow)

        self.end_label = QLabel("")
        self.end_label.setStyleSheet("color:#6b7280;font-size:12px;")
        lay.addWidget(self.end_label)
        self.end_label.hide()

        self.start_btn = QPushButton("【启动记忆服务】")
        self.start_btn.clicked.connect(self._on_start)
        self.start_btn.hide()
        lay.addWidget(self.start_btn)

    # ---- 状态渲染 ----
    def set_status(self, text):
        self.status.setText(text)

    def total_count(self):
        return self._total9077

    # ---- 数据拉取（后台线程；渲染回主线程） ----
    def refresh_first_page(self):
        self._limit = 50
        self._complete = False
        self._fetch()

    def load_more(self):
        if self._complete or self._fetching:
            return
        self._limit += 50
        self._fetch()

    def _fetch(self):
        if self._fetching:
            return
        self._fetching = True
        self.more_btn.setEnabled(False)
        self.status.setText("正在加载记忆（前 %d 条）…" % self._limit)

        def work():
            r = ds.memory_page_source(limit=self._limit,
                                      force_down_sim=self._sim)
            self.pageReady.emit(r)   # 经信号回主线程渲染（不许工作线程碰控件）

        threading.Thread(target=work, daemon=True).start()

    def _render(self, r):
        self._fetching = False   # 渲染收尾＝本次取数结束（成功/失败都放行下一次）——缺失曾吞掉全部「加载更多」（实抓）
        if r.get("down"):
            self.status.setText(r.get("error") or "记忆服务没开（9077 无响应）")
            self.listw.clear()
            self.more_btn.hide()
            self.end_label.hide()
            self.start_btn.show()
            return
        self.start_btn.hide()
        self._items = r.get("items") or []
        self._complete = r.get("complete", False)
        self.listw.clear()
        if not self._items:
            self.status.setText("服务健康｜还没有记忆——跟我说说话，记忆会自动攒起来。")
            self.more_btn.hide()
            self.end_label.hide()
            return
        for it in self._items:
            meta = it["ts_str"] + (" · " + it["tags"] if it["tags"] else "")
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(8, 4, 4, 4)
            lbl = QLabel("· %s\n   %s" % (it["text"][:80], meta))
            lbl.setWordWrap(True)
            rl.addWidget(lbl, 1)
            btn = QPushButton("删")
            btn.setFixedWidth(36)
            btn.setToolTip("删除这条记忆（走高危确认卡，删前自动备份）")
            btn.clicked.connect(lambda _checked=False, item=it: self._delete_row(item))
            rl.addWidget(btn)
            item = QListWidgetItem()
            item.setData(Qt.UserRole, it)   # 整条数据（含 id）挂在行上，删除时取用
            item.setSizeHint(QSize(0, 64))
            self.listw.addItem(item)
            self.listw.setItemWidget(item, row)
        tail = ("到头了，共 %d 条" % len(self._items)) if self._complete \
            else "已显示 %d 条——点「加载更多」继续翻" % len(self._items)
        self.end_label.show()
        self.end_label.setText(tail)
        self.more_btn.setVisible(not self._complete)
        self.more_btn.setEnabled(not self._complete)
        self.status.setText("服务健康｜已加载 %d 条%s"
                            % (len(self._items), "（到头了）" if self._complete else ""))

    def _current_item(self):
        """当前选中的记忆条数据（含 id）；没选中返回 None。"""
        w = self.listw.currentItem()
        return w.data(Qt.UserRole) if w is not None else None

    def _on_delete(self):
        it = self._current_item()
        if it is None:
            self.status.setText("先在列表里点选一条记忆，再点「删除选中」。")
            return
        self._delete_row(it)

    def _delete_row(self, it):
        """行尾「删」按钮 / 右键菜单 / 顶部按钮共用同一删除入口（同一确认链路）。"""
        if it is None:
            self.status.setText("这条记忆缺少定位信息，暂时无法删除——未执行。")
            return
        if self._delete_cb:
            self._delete_cb(it)
        else:
            self.status.setText("删除功能未接线（内部错误）——未执行。")

    def _row_menu(self, pos):
        it = self.listw.itemAt(pos)
        if it is None:
            return
        menu = QMenu(self)
        act = menu.addAction("删除这条记忆")
        act.triggered.connect(lambda: self._delete_row(it.data(Qt.UserRole)))
        menu.exec(self.listw.viewport().mapToGlobal(pos))

    def _on_clear(self):
        if self._clear_cb:
            self._clear_cb()

    def _on_start(self):
        if self._start_cb:
            self._start_cb()
            QTimer.singleShot(8000, self.refresh_first_page)   # 启动约 8s 就绪后自动重取
