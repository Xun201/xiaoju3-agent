# -*- coding: utf-8 -*-
"""P1-b 主窗口：QDockWidget 停靠体系 + 双主题（抄现有色值）+ 布局持久化。

老板指示（2026-12-10）：
  「学学那些专业软件，可以把下面那些拖出来，拖上拖下，还可以单独拖出个页面」
  → 每张卡 = 一个 QDockWidget（可拖/可浮出成独立窗/可关/可停靠四边）
  「颜色一个蓝白，一个黑，就按现在的颜色」→ 色值逐字抄 index.html CSS 变量
     （来源见 交付中心\汇报资料\界面一致性基线_20261210.md：index.html:74-85 等）

默认排布复刻现状控制台：左栏竖排五块（今日履职→待办→状态→记忆→算力池），
高度贴合内容，左栏宽 375；右主区 = 对话页占满剩余。

硬要求延续（P1-a 四条）：show ≤0.5s 不依赖后端 / StatePane 三态 / 布局持久化
（saveState/restoreState 进 ui_cache.json）/ 本地缓存先渲染。
"""
import json
import os
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QApplication, QDockWidget, QLabel, QListWidget, QMainWindow,
                               QMessageBox, QScrollArea, QStackedWidget, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

from chat_page import ChatPage
from memory_dock_widget import MemoryDockWidget
from settings_panel import SettingsPanel
from state_pane import StatePane
from tray import TrayIcon

CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui_cache.json")
# 偏好挪用户目录（阶段5 追加）：卸载重装不丢布局主题；旧位置文件自动迁过去
_USER_DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "小橘3号")
try:
    os.makedirs(_USER_DATA_DIR, exist_ok=True)
    _old_cache = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui_cache.json")
    if not os.path.isfile(CACHE_PATH) and os.path.isfile(_old_cache):
        import shutil
        shutil.copyfile(_old_cache, CACHE_PATH)   # 迁移只拷不删，旧文件随程序目录自然处理
    CACHE_PATH = os.path.join(_USER_DATA_DIR, "ui_cache.json")
except Exception:
    pass   # 用户目录不可写时回退程序目录（极端环境保命，正常路径走不到）
APP_VERSION = "0.0.4 · Qt 原生"   # 2026-12-11 老板定版本口径：Qt 电脑原生版全新产物，从 0.0.1 起（界面不再出现 2.5.x）；0.0.4 = 聊天接记忆 L1 自动浮现

# 色值逐字抄 index.html CSS 变量（基线文档：界面一致性基线_20261210.md）
# 另含 hint / danger 两键（StatePane 空态/出错态用，随主题切换——workBoddy
# 差异清单「必须改」第 1 条：不能写死在控件里）
THEMES = {
    "dark": {
        "bg": "#16181d", "bg_chat": "#1b1e24", "card": "#22262e",
        "border": "#2f3540", "text": "#e6e9ef", "text_secondary": "#9aa7bd",
        "text_hint": "#6b7688", "primary": "#4f7cff", "primary_hover": "#6b90ff",
        "danger": "#ef5f5b", "radius": "12px", "body_size": "15px",
    },
    "light": {
        "bg": "#f4f6f9", "bg_chat": "#f9fbfe", "card": "#ffffff",
        "border": "#e0e4ec", "text": "#1f2937", "text_secondary": "#536ba9",
        "text_hint": "#9fb0d9", "primary": "#203170", "primary_hover": "#2f4488",
        "danger": "#e0433f", "radius": "12px", "body_size": "15px",
    },
}

DOCKS = [
    ("duty",   "今日履职", "今天还没有履职记录——它替你挡了什么、避让了什么，都会出现在这里"),
    ("todo",   "待办",     "今天还没有待办——说「加个待办：买牛奶」就会出现在这里（P1-c 接本地库）"),
    ("status", "状态",     "还没有状态摘要——上次运行的数据会先从缓存渲染"),
    ("memory", "记忆",     "还没有记忆摘要——在对话里说的话会沉淀成记忆（接记忆服务）"),
    ("pool",   "算力池",   "没有在跑的算力节点——板子上线后会显示在这里"),
    ("settings", "设置",   "主题切换／服务状态／开机自启／数据位置（读多写少）"),
]

# 默认高度贴合内容（竖排总和 ≈ 主区可用高度；老板拍板「每块贴合自己的内容，
# 不许一块独占半屏空白」——基线：左栏宽 375，index.html:2177-2280）
DOCK_HEIGHTS = {"duty": 155, "todo": 140, "status": 140, "memory": 135, "pool": 125,
                "settings": 300}
DOCK_DEFAULT_WIDTH = 375


def load_cache():
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_cache(data):
    tmp = CACHE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CACHE_PATH)


def theme_stylesheet(t):
    """按现有 CSS 变量生成的 Qt 全局样式（色值逐字抄，不自配色）。"""
    return f"""
    QMainWindow, QWidget {{ background: {t['bg']}; color: {t['text']};
                            font-size: 15px; }}   /* 基线正文 15px（index.html:2003-2004）；QSS 无 line-height，行距由字号与控件 padding 近似 */
    QLabel {{ color: {t['text']}; background: transparent; }}
    QDockWidget {{ color: {t['text']}; }}
    QDockWidget::title {{ background: {t['card']}; padding: 4px 10px;
                          border-bottom: 2px solid {t['primary']}; }}
    QFrame {{ background: {t['card']}; border: 1px solid {t['border']};
              border-radius: 12px; }}   /* 基线 --radius-card: 12px（index.html:43） */
    QPushButton {{ background: {t['card']}; color: {t['text']};
                   border: 1px solid {t['border']}; border-radius: 6px;
                   padding: 4px 12px; }}
    QPushButton:hover {{ border-color: {t['primary']}; }}
    QMenuBar {{ background: {t['bg']}; color: {t['text']}; }}
    QMenuBar::item:selected {{ background: {t['primary']}; }}
    QMenu {{ background: {t['card']}; color: {t['text']};
             border: 1px solid {t['border']}; }}
    QMenu::item:selected {{ background: {t['primary']}; }}
    QToolBar {{ background: {t['card']}; border-bottom: 1px solid {t['border']}; }}
    QStatusBar {{ background: {t['bg_chat']}; color: {t['text_secondary']}; }}
    QScrollArea {{ background: {t['bg_chat']}; border: none; }}
    """


class MainWindow(QMainWindow):
    def __init__(self, cache=None, mode="normal", theme=None, silent=False):
        self._t_ui0 = time.perf_counter()
        super().__init__()
        self._cache = dict(cache or {})
        self._dock_layout_applied = False
        self.panes = {}
        self._refreshers = {}
        self.theme_name = theme or self._cache.get("theme") or "dark"
        self.setWindowTitle("小橘3号（原生）")
        self.resize(1200, 800)
        self.setMinimumSize(900, 560)   # 主流桌面软件口径：缩到 900x560 仍可用，内容区滚动
        self.setObjectName("MainWindow")

        self._apply_theme(self.theme_name)
        self._build_docks(mode)     # 先建停靠面板（菜单要引用它们的开关）
        self._build_menu()

        sb = self.statusBar()
        sb.showMessage("本机服务：开发模式按需起停（对话走本地 Ollama 11434，不经桌面 HTTP） ｜ 版本 " + APP_VERSION)

        # 托盘常驻（阶段3，老板 12-10 改判要做）：图标用仓库现成素材；缺素材如实降级不装假
        self._tray_exiting = False
        self._tray = None
        self._tray_error = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._tray_error = "系统托盘不可用（isSystemTrayAvailable=False）"
        elif os.environ.get("XJ3_QT_OFFSCREEN") == "1":
            # 测试钩子：离屏启动验证不往老板托盘塞图标（避免 3 秒测试留下幽灵托盘）
            self._tray_error = "测试钩子（XJ3_QT_OFFSCREEN=1）：托盘未启用"
        else:
            try:
                # silent：测试路径（run_p1 全部取证）绝不弹真气泡；真机默认 False，
                # 产品行为「首次关窗提示一次」原样保留
                self._tray = TrayIcon(self, silent=silent)
                self._tray.show()
            except Exception as _te:
                self._tray_error = "托盘未启用：%s" % _te
                self._tray = None

        # 本地缓存先渲染：窗口几何 / 停靠布局 / 主题，全部在 show 之前恢复
        geo = self._cache.get("win_geometry_hex")
        if geo:
            try:
                self.restoreGeometry(bytes.fromhex(geo))
            except Exception:
                pass
        dock_hex = self._cache.get("dock_state_hex")
        if dock_hex:
            try:
                self.restoreState(bytes.fromhex(dock_hex))   # 停靠位置/浮动/显隐
            except Exception:
                pass
        self.show_elapsed_ms = (time.perf_counter() - self._t_ui0) * 1000.0

    # ---------- 主题 ----------
    def _apply_theme(self, name):
        t = THEMES.get(name, THEMES["dark"])
        self.theme_name = "light" if name == "light" else "dark"
        QApplication.instance().setStyleSheet(theme_stylesheet(t))
        for pane in getattr(self, "panes", {}).values():
            pane.apply_theme(t)   # StatePane 空态/出错色随主题切换（差异清单第 1 条）

    def _switch_theme(self, name):
        self._apply_theme(name)
        self._cache["theme"] = self.theme_name
        save_cache(self._cache)

    # ---------- 菜单 ----------
    def _build_menu(self):
        mb = self.menuBar()
        m_file = mb.addMenu("文件(&F)")
        act_quit = QAction("退出(&Q)", self)
        act_quit.setShortcut("Ctrl+Q")
        act_quit.triggered.connect(self.close)
        m_file.addAction(act_quit)

        m_view = mb.addMenu("视图(&V)")
        for key, title, _why in DOCKS:
            dock = self._docks[key]
            act = dock.toggleViewAction()   # 勾选=显示/隐藏（关掉的能找回来）
            act.setText(title)
            m_view.addAction(act)
        m_theme = m_view.addMenu("主题")
        for name, label in (("dark", "深色（现在用）"), ("light", "蓝白")):
            act = QAction(label, self)
            act.triggered.connect(lambda _checked=False, n=name: self._switch_theme(n))
            m_theme.addAction(act)
        act_reset = QAction("恢复默认布局", self)
        act_reset.triggered.connect(self._reset_default_layout)
        m_view.addAction(act_reset)

        m_help = mb.addMenu("帮助(&H)")
        m_help.addAction("关于（占位）")

    # ---------- 停靠面板 ----------
    def _build_docks(self, mode):
        """默认排布复刻现状控制台（老板原话「最终效果一模一样」）：
        左栏五块**竖着排**（splitDockWidget 逐个往下叠，不叠页），
        每块高度贴合内容（setMinimumHeight 兜底）；右主区 = 对话页。"""
        self._docks = {}
        self._dock_order = []
        self.panes = {}
        self._refreshers = {}
        self._mem_sim = os.environ.get("XJ3_QT_MEM_DOWN") == "1"
        self._mem_action_added = False
        prev = None
        for key, title, why in DOCKS:
            if key == "settings":
                # 设置：独立 SettingsPanel（读多写少），不进 StatePane 三态体系
                inner = QWidget()
                lay = QVBoxLayout(inner)
                lay.setContentsMargins(2, 2, 2, 2)
                panel = SettingsPanel(self)
                lay.addWidget(panel)
                inner_scroll = QScrollArea()
                inner_scroll.setWidgetResizable(True)
                inner_scroll.setStyleSheet("QScrollArea { background:transparent; border:none; }")
                inner_scroll.setWidget(inner)
                inner.setMinimumWidth(160)
                dock = QDockWidget(title, self)
                dock.setObjectName("dock_" + key)
                dock.setFeatures(QDockWidget.DockWidgetMovable
                                 | QDockWidget.DockWidgetFloatable
                                 | QDockWidget.DockWidgetClosable)
                dock.setAllowedAreas(Qt.AllDockWidgetAreas)
                dock.setMinimumHeight(200)
                dock.setWidget(inner_scroll)
                self._settings_panel = panel
                if prev is None:
                    self.addDockWidget(Qt.LeftDockWidgetArea, dock)
                else:
                    self.splitDockWidget(prev, dock, Qt.Vertical)
                prev = dock
                self._docks[key] = dock
                self._dock_order.append(key)
                continue
            if key == "memory":
                # 第三根柱子：记忆 dock 换成翻页面板（自管理取数/三态/清空）
                inner = QWidget()
                lay = QVBoxLayout(inner)
                lay.setContentsMargins(2, 2, 2, 2)
                self._mem_panel = MemoryDockWidget(sim=self._mem_sim,
                                                   clear_cb=self._clear_memory,
                                                   start_cb=self._start_memory)
                lay.addWidget(self._mem_panel)
                inner_scroll = QScrollArea()
                inner_scroll.setWidgetResizable(True)
                inner_scroll.setStyleSheet("QScrollArea { background:transparent; border:none; }")
                inner_scroll.setWidget(inner)
                inner.setMinimumWidth(160)
                dock = QDockWidget(title, self)
                dock.setObjectName("dock_" + key)
                dock.setFeatures(QDockWidget.DockWidgetMovable
                                 | QDockWidget.DockWidgetFloatable
                                 | QDockWidget.DockWidgetClosable)
                dock.setAllowedAreas(Qt.AllDockWidgetAreas)
                dock.setMinimumHeight(56)
                dock.setWidget(inner_scroll)
                from PySide6.QtCore import QTimer as _QT
                _QT.singleShot(120, self._mem_panel.refresh_first_page)
                if prev is None:
                    self.addDockWidget(Qt.LeftDockWidgetArea, dock)
                else:
                    self.splitDockWidget(prev, dock, Qt.Vertical)
                prev = dock
                self._docks[key] = dock
                self._dock_order.append(key)
                continue
            inner = QWidget()
            lay = QVBoxLayout(inner)
            lay.setContentsMargins(2, 2, 2, 2)
            pane = StatePane(title, empty_reason="正在读取本地数据…（无网络参与）")
            pane.apply_theme(THEMES[self.theme_name])
            lay.addWidget(pane)
            self.panes[key] = pane
            pane.retryClicked.connect(lambda k=key: self.refresh_dock(k))
            if key == "todo":
                # 待办：可滚列表（115 条不可能全塞——差异清单「内容超出要能滚」）
                host = QWidget()
                host_lay = QVBoxLayout(host)
                host_lay.setContentsMargins(0, 0, 0, 0)
                self._todo_header = QLabel("读取中…")
                self._todo_header.setStyleSheet(
                    "font-size:13px; background:transparent;")
                host_lay.addWidget(self._todo_header)
                self._todo_list = QListWidget()
                self._todo_list.setWordWrap(True)   # 条目自动换行，不横向硬切（老板 12-10）
                self._todo_list.setStyleSheet(
                    "QListWidget { font-size:12px; background:transparent; border:none; }"
                    "QListWidget::item { padding:3px 4px; }   /* 基线 12px/1.5/3px 4px */")
                host_lay.addWidget(self._todo_list)
                pane.set_data_widget(host)
            # 阶段5 追加：面板整体套滚动容器——窗口缩小后 dock 变矮，
            # 内容走内部滚动而不是把主窗口撑死（老板 12-11 上下缩不了反馈）
            inner_scroll = QScrollArea()
            inner_scroll.setWidgetResizable(True)
            inner_scroll.setStyleSheet("QScrollArea { background:transparent; border:none; }")
            inner_scroll.setWidget(inner)
            inner.setMinimumWidth(160)
            dock = QDockWidget(title, self)
            dock.setObjectName("dock_" + key)     # saveState 必需唯一 objectName
            dock.setFeatures(QDockWidget.DockWidgetMovable
                             | QDockWidget.DockWidgetFloatable
                             | QDockWidget.DockWidgetClosable)
            dock.setAllowedAreas(Qt.AllDockWidgetAreas)
            dock.setMinimumHeight(56)   # 只兜标题条高度：主窗口上下可自由缩（12-11 修正）
            dock.setWidget(inner_scroll)
            if prev is None:
                self.addDockWidget(Qt.LeftDockWidgetArea, dock)
            else:
                self.splitDockWidget(prev, dock, Qt.Vertical)   # 竖着排，不叠页
            prev = dock
            self._docks[key] = dock
            self._dock_order.append(key)

        # 中心区 = 对话页（阶段2：本地 Ollama 直连 11434，不经桌面 HTTP、不走云端）
        self._chat_page = ChatPage(theme_name=self.theme_name)
        if mode == "empty":
            self._chat_page.set_empty("还没聊过（空态演示）——在下面输入框说一句话试试")
        elif mode == "error":
            self._chat_page.set_error_state("出错（演示）：示例错误——点「重试」再试一次")
        self.setCentralWidget(self._chat_page)

        self.show_elapsed_ms = (time.perf_counter() - self._t_ui0) * 1000.0

    # ---------- 面板高度贴合内容 ----------
    def _fit_dock_height(self, key, target):
        """把某块 dock 的当前高度调成 target（标题＋内容行数×26）。
        阶段5 修正（老板 12-11「上下缩不了」反馈）：不再 setMinimumHeight——
        五块最小值累加曾把主窗口撑死；最小高度统一 56（标题条），
        这里只 resizeDocks，窗口缩小时被可用空间自动钳制，内容走面板内滚动。"""
        d = self._docks.get(key)
        if d is None:
            return
        target = int(max(64, target))
        if not d.isFloating():
            self.resizeDocks([d], [target], Qt.Vertical)

    # ---------- 五块面板真数据（本地直读，不走桌面 HTTP 服务） ----------
    def refresh_all(self):
        for key in ("todo", "duty", "status", "pool"):
            try:
                self.refresh_dock(key)
            except Exception:
                pass   # 单块失败不拖累其他面板（错态由各块自己呈现）
        # CPU 后台线程首采样约 0.3s 完成——补一次延迟重刷，别让面板停在「采样中」
        from PySide6.QtCore import QTimer
        QTimer.singleShot(1500, lambda: self.refresh_dock("status"))

    def refresh_dock(self, key):
        import data_sources as ds   # 纯标准库模块，import 快（保 0.5s 出窗）
        pane = self.panes.get(key)
        if pane is None:
            return
        if key == "todo":
            r = ds.todos_source()
            if r.get("ok"):
                self._todo_header.setText("未完成 %d / 总 %d" % (r["pending"], r["total"]))
                self._todo_list.clear()
                for tid, pri, content in r["rows"]:
                    self._todo_list.addItem(
                        "·#%d [%s] %s" % (tid, pri or "-", str(content)[:44]))
                self._fit_dock_height(key, 235)   # 固定滚动视口，内部可滚
            else:
                self._todo_header.setText("待办库读取失败")
                self._todo_list.clear()
                self._todo_list.addItem(r.get("error", "待办库读取失败"))
                self._fit_dock_height(key, 120)
        elif key == "status":
            r = ds.status_source()
            if r.get("ok"):
                pane.set_data_text(r["text"])
                self._fit_dock_height(key, 115)
            else:
                pane.set_error(r.get("error", "本机采集失败"))
                self._fit_dock_height(key, 110)
        elif key == "duty":
            r = ds.duty_source()
            if r.get("ok"):
                pane.set_data_text(r.get("text") or "今天还没有需要你知晓的事件")
                # 空态只给一行字的高度（遗留修复：原来空态也按 95px 起跳，留大空白）
                n_lines = min(len(r.get("recent") or []), 4)
                self._fit_dock_height(key, 64 + n_lines * 26)
            else:
                pane.set_error(r.get("error", "事件库读取失败"))
                self._fit_dock_height(key, 110)
        elif key == "pool":
            r = ds.pool_source()
            if r.get("ok"):
                pane.set_data_text(r.get("text"))
                n = r.get("text", "").count(chr(10)) + 1
                self._fit_dock_height(key, max(105, 70 + n * 26))
            else:
                pane.set_error(r.get("error", "算力池读取失败"))
                self._fit_dock_height(key, 110)
        elif key == "memory":
            if getattr(self, "_mem_panel", None) is not None:
                return   # 记忆 dock 由 MemoryDockWidget 自管理（第三根柱子）
            if not self._mem_action_added:
                self._mem_action_added = True
                pane.add_error_action("【启动记忆服务】", self._start_memory)
            r = ds.memory_source(force_down_sim=self._mem_sim)
            if r.get("ok"):
                self._mem_total = r.get("total")
                if not getattr(self, "_mem_clear_btn", None):
                    self._mem_clear_btn = pane.add_data_action("清空记忆",
                                                               self._clear_memory)
                pane.set_data_scroll_text(r.get("text") or "服务健康｜暂无记忆条目可显示")
                self._fit_dock_height(key, 240)   # 固定滚动视口，内部可滚
            else:
                pane.set_error(r.get("error", "记忆服务没开（9077 无响应）"))
                self._fit_dock_height(key, 130)

    def _mem_panel_status(self, text):
        """面板式记忆 dock 的状态文案出口（面板存在用面板，否则退回旧 StatePane）。"""
        panel = getattr(self, "_mem_panel", None)
        if panel is not None:
            panel.set_status(text)
        else:
            pane = self.panes.get("memory")
            if pane is not None:
                pane.set_status(text)

    def _start_memory(self):
        import data_sources as ds
        if ds.start_memory_service():
            self._mem_panel_status("已发起启动记忆服务（约 8 秒就绪）——稍等后自动重取")
            from PySide6.QtCore import QTimer
            if getattr(self, "_mem_panel", None) is not None:
                QTimer.singleShot(8000, self._mem_panel.refresh_first_page)
            else:
                QTimer.singleShot(6000, lambda: self.refresh_dock("memory"))
        else:
            self._mem_panel_status("没找到记忆服务的启动脚本——请把它装好或在设置里指定位置"
                                   "（环境变量 XJ3_HINDSIGHT_BAT）")

    def _clear_memory(self, confirm_fn=None):
        """清空长期记忆：软熔断 → 统一 HITL 卡（第一问）→ 第二次确认 → 执行＋审计。
        confirm_fn(step, n) -> bool 可注入（离屏测试用；HITL 卡/软熔断卡不可注入，
        离屏测试经 hitl.HitlDialog._active 驱动真卡）。
        审计行写入失败会上屏警告——审计缺失本身就是风险，不许静默。"""
        import threading

        import data_sources as ds
        import hitl
        from PySide6.QtCore import QTimer

        if confirm_fn is None:
            confirm_fn = self._memory_confirm_dialogs
        n = getattr(self, "_mem_total", None)
        if self._mem_panel is not None and self._mem_panel.total_count() is not None:
            n = self._mem_panel.total_count()
        n_text = ("%d 条" % n) if n else "全部"
        status_out = (lambda t: self._mem_panel.set_status(t)
                      if getattr(self, "_mem_panel", None) is not None
                      else (lambda t2: self.panes["memory"].set_status(t2)))
        audit = hitl.get_audit()
        op = "清空记忆"
        target = "长期记忆库全部数据（%s；与旧版 2.5.4.15 共用同一份）" % n_text
        audit_failed = {"flag": False}

        def audit_row(decision, result):
            """写一行审计；False=没写成（置标记，状态语前置警告，不许静默）。"""
            if audit.record(op, target, decision, result):
                return True
            audit_failed["flag"] = True
            return False

        def say_status(base):
            """状态出口：审计没写成时警告前置——审计缺失本身就是风险。"""
            if audit_failed["flag"]:
                status_out("审计记录没写成（%s）——审计缺失本身就是风险，"
                           "请检查 %s 是否可写。｜%s"
                           % (audit.last_error, audit.path, base))
                audit_failed["flag"] = False
            else:
                status_out(base)

        if hitl.get_fuse().check(op):
            if not hitl.ask_fuse_stop(self, op):
                audit_row("取消", "熔断停问·未执行")
                say_status("软熔断：短时间内第 %d 次「清空记忆」——已停下，记忆一条未动。"
                           % hitl.FUSE_THRESHOLD)
                return "canceled_fuse"
            audit_row("确认", "熔断放行·用户确认继续")

        if not hitl.ask_hitl(self, op, target,
                             "记忆永久消失、无法恢复；旧版小橘3号一并失去这些记忆"):
            audit_row("取消", "第一问 HITL 卡·未执行")
            say_status("已取消——长期记忆一条未动（HITL 卡选了「取消」）。")
            return "canceled_first"
        if confirm_fn(2, n) is not True:
            audit_row("取消", "第二问选「否」·未执行")
            say_status("已取消——长期记忆一条未动（第二次提醒选了「否」）。")
            return "canceled_second"
        say_status("正在清空长期记忆：先停记忆服务（9077，按 PID 核名），再删除数据目录…")
        holder = {"r": None}

        def work():
            holder["r"] = ds.clear_memory_data()

        threading.Thread(target=work, daemon=True).start()

        def poll():
            if holder["r"] is None:
                QTimer.singleShot(300, poll)
                return
            r = holder["r"]
            if r.get("ok"):
                audit_row("确认", "成功·已删除")
                done_msg = ("长期记忆数据已删除（stop9077=%s）。此操作不可恢复；"
                            "点「重试」将显示记忆服务未开。" % r.get("stop9077"))
            else:
                audit_row("确认", "失败·%r（记忆服务与数据保持原样）"
                          % (r.get("error") or r))
                done_msg = "删除失败：%r（记忆服务与数据保持原样）" % (r.get("error") or r,)
            say_status(done_msg)
        poll()

    def _memory_confirm_dialogs(self, step, n):
        n_text = ("%d 条" % n) if n else "全部"
        if step == 1:
            t = ("删除后，小橘的全部长期记忆将永久消失，"
                 "旧版小橘3号（2.5.4.15）也会一并失去这些记忆，无法恢复。\n\n确定要删除吗？")
        else:
            t = ("再确认一次：真的要删除全部 %s 记忆？此操作不可撤销。\n\n"
                 "（小橘的长期记忆与旧版共用同一份记忆库，删除影响两个版本。）" % n_text)
        return QMessageBox.question(self, "清空长期记忆 · 第 %d 次提醒" % step, t,
                                    QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    # ---------- 持久化 ----------
    def save_state_now(self):
        """显式落盘：停靠布局（saveState 含位置/浮动/显隐）＋窗口几何＋主题。
        离屏窗口 close() 不触发 closeEvent（2026-12-10 实抓），显式入口必需。"""
        c = self._cache
        c["dock_state_hex"] = bytes(self.saveState()).hex()
        c["win_geometry_hex"] = bytes(self.saveGeometry()).hex()
        c["theme"] = self.theme_name
        c["saved_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        save_cache(c)
        return c

    def closeEvent(self, e):
        if not self._tray_exiting and self._tray is not None:
            # 关主窗 × = 最小化到托盘（只有托盘【退出】才真退）——气泡只提示一次
            self.save_state_now()
            if not self._cache.get("tray_note_shown"):
                self._tray.note_minimized()
                self._cache["tray_note_shown"] = True
                save_cache(self._cache)
            e.ignore()
            self.hide()
            return
        self.save_state_now()
        super().closeEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        if self._dock_layout_applied:
            return
        self._dock_layout_applied = True
        from PySide6.QtCore import QTimer
        # 150ms：等首轮布局落定再套高度/宽度（提前套会被重排吃掉，P1-a 实抓）
        QTimer.singleShot(150, self._apply_dock_layout_once)

    def _apply_dock_layout_once(self):
        """布局落定后：有持久化布局 → 恢复用户拖过的排布；
        没有 → 套默认（竖排五块＋左栏 375，复刻现状控制台）。
        读**当下最新**的 ui_cache（不是构造时快照）——用户在启动后
        又拖过/存过的意图不许被旧快照覆盖（2026-12-10 实抓竞态）。"""
        cache = load_cache()
        saved = cache.get("dock_state_hex")
        if saved:
            try:
                self.restoreState(bytes.fromhex(saved))
                # 恢复的布局里 dock 高度是存的旧值，内容要按当前数据重新收高度——
                # 否则恢复后出现「标题在、内容空白」的塌缩态（19 图实锤）。
                # 布局落定 250ms 后重拉一遍五块（_fit_dock_height 按内容收）。
                from PySide6.QtCore import QTimer
                QTimer.singleShot(250, self.refresh_all)
                return
            except Exception:
                pass
        self._reset_default_layout()

    def _reset_default_layout(self):
        """恢复默认布局（视图菜单）：竖排五块（今日履职→待办→状态→记忆→
        算力池），高度贴合内容，左栏宽 375（基线 index.html:2177-2280）。
        实现注意（2026-12-10 实抓）：先 removeDockWidget 全删再重建会让
        五块全部消失（splitDockWidget 以已删除面板为锚会失败）——改为
        不删除、逐个插回前一块下面（addDockWidget/splitDockWidget 对
        已停靠面板等效于挪动）。"""
        prev = None
        heights = []
        for key, _title, _why in DOCKS:
            d = self._docks[key]
            d.setFloating(False)
            d.setVisible(True)
            d.setMinimumHeight(56)   # 与 _fit_dock_height 同口径：只兜标题条
            if prev is None:
                self.addDockWidget(Qt.LeftDockWidgetArea, d)
            else:
                self.splitDockWidget(prev, d, Qt.Vertical)   # 插到前一块下面
            prev = d
            heights.append(DOCK_HEIGHTS[key])
        docks_in_order = [self._docks[k] for k, _t, _w in DOCKS]
        self.resizeDocks(docks_in_order, heights, Qt.Vertical)
        self.resizeDocks([docks_in_order[0]], [DOCK_DEFAULT_WIDTH], Qt.Horizontal)
        docks_in_order[0].raise_()
