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
from PySide6.QtWidgets import (QApplication, QDockWidget, QHBoxLayout, QLabel,
                               QListWidget, QMainWindow,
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
APP_VERSION = "0.0.10 · Qt 原生"   # 2026-12-12：0.0.10 = 检索质量三件套（置信度门槛＋实体硬闸＋4B 二判＋没找到三态＋去网上查按钮＋注入顺序重排＋重排日志）＋本机路径候选链（data_sources/tray 不写死用户名）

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
    QScrollBar:vertical {{ background: {t['bg_chat']}; width: 8px; margin: 2px 3px;
                           border-radius: 4px; }}
    QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 4px;
                                   min-height: 32px; }}
    QScrollBar::handle:vertical:hover {{ background: {t['primary']}; }}
    QScrollBar::handle:vertical:pressed {{ background: {t['primary']}; }}
    QScrollBar:horizontal {{ background: {t['bg_chat']}; height: 8px; margin: 3px 2px;
                             border-radius: 4px; }}
    QScrollBar::handle:horizontal {{ background: {t['border']}; border-radius: 4px;
                                     min-width: 32px; }}
    QScrollBar::handle:horizontal:hover {{ background: {t['primary']}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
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

        m_so = mb.addMenu("自主边界(&B)")
        act_so = QAction("小橘能自己干什么（自主边界）", self)
        act_so.triggered.connect(lambda: self._show_standing_orders())
        m_so.addAction(act_so)

        m_help = mb.addMenu("帮助(&H)")
        m_help.addAction("关于（占位）")

    # ---------- 自主边界（0.0.7：抄旧控制台 popover 口径，复用唯一解析口） ----------
    def _show_standing_orders(self, force_reload=False):
        """「小橘能自己干什么（自主边界）」弹窗，三态：
        正常=分节条目；降级=红色警告+原因（保守模式运行）；出错=人话+重试钮。
        数据直接 import proactive.load_standing_orders()（架构 3.3b 唯一解析口，
        零新依赖、不经任何服务；xiaoju3.py 为导入零副作用设计）。"""
        import os as _os
        import sys as _sys
        import so_defaults as _sd
        from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout
        if not getattr(_sys, "frozen", False):
            # 开发态：proactive.py/xiaoju3.py 在仓库根，补进 sys.path（幂等）
            _repo = _os.path.dirname(_os.path.dirname(
                _os.path.dirname(_os.path.abspath(__file__))))
            if _repo not in _sys.path:
                _sys.path.insert(0, _repo)
        import proactive
        from PySide6.QtWidgets import QDialog

        dlg = QDialog(self)
        dlg.setWindowTitle("小橘能自己干什么（自主边界）")
        # 0.0.7 返工（老板令）：宽度硬上限 560、高度上限 720——长条目折行、
        # 超高进滚动容器，弹窗任何情况下不超出屏幕；按钮固定在底部。
        dlg.setFixedWidth(560)
        dlg.setMaximumHeight(720)
        root = QVBoxLayout(dlg)
        body = QScrollArea()
        body.setWidgetResizable(True)
        body.setStyleSheet("QScrollArea { border:none; background:transparent; }")
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(12, 10, 16, 4)
        body.setWidget(inner)
        root.addWidget(body, 1)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(12, 6, 12, 10)
        d = None
        err = ""
        try:
            d = proactive.load_standing_orders(force_reload=force_reload)
        except Exception as e:
            err = repr(e)
        if err:
            lay.addWidget(QLabel("出错（%s）——点「重试」再读一次。" % err))
            btn_retry = QPushButton("重试")
            btn_retry.clicked.connect(
                lambda: (dlg.close(), self._show_standing_orders()))
            bottom.addWidget(btn_retry)
        else:
            if not d.get("valid"):
                warn = QLabel("自主边界文件未生效，已按保守模式运行（凡事先问）。")
                warn.setWordWrap(True)
                warn.setStyleSheet("color:#b3261e; font-weight:600;")
                lay.addWidget(warn)
                if d.get("reason"):
                    r = QLabel("原因：" + d["reason"])
                    r.setWordWrap(True)
                    r.setStyleSheet("color:#b3261e;")
                    lay.addWidget(r)
            elif d.get("format") == "v2":
                # 0.0.9 三档法条界面：可操作开关 + 统计 + 内置包诚实标注
                ok = QLabel("以下为当前生效的自主边界法条（三档：允许 / 必问 / 禁止）。"
                            "点「允许／必问」立即生效并写审计；禁止类锁死，"
                            "须老板手动改文件（元规 9）。")
                ok.setWordWrap(True)
                lay.addWidget(ok)
                tiers = d.get("tiers") or {}
                self._so_stats_label = QLabel(
                    "允许 %d 件 ｜ 必问 %d 件 ｜ 禁止 %d 件"
                    % (tiers.get("允许", 0), tiers.get("必问", 0),
                       tiers.get("禁止", 0)))
                self._so_stats_label.setStyleSheet(
                    "font-weight:700; font-size:15px;")
                lay.addWidget(self._so_stats_label)
                for r in d.get("rules") or []:
                    lay.addWidget(self._so_rule_row(r))
                bd = _sd.builtin_summary()
                pack = QLabel("内置默认规则包：命令级 %d 档 %d 条已启用（%s）"
                              % (bd["档数"], bd["条数"], bd["来源"]))
                pack.setWordWrap(True)
                pack.setStyleSheet("color:#6b7280; font-size:12px;")
                lay.addWidget(pack)
                meta = QLabel("元规则 9：老板当场口头令可放行「必问」，压不过禁止类；"
                              "元规则 10：未列入法条的动作一律必问"
                              "（无对应法条，按保守处理）。")
                meta.setWordWrap(True)
                meta.setStyleSheet("color:#6b7280; font-size:12px;")
                lay.addWidget(meta)
            else:
                ok = QLabel("以下为当前生效的自主边界（规则是老板写的整句）——超出"
                            "「必须先问」范围的小橘才自己动手。")
                ok.setWordWrap(True)
                lay.addWidget(ok)
            sections = d.get("sections") or {}
            for name, items in sections.items():
                h = QLabel(name)
                h.setStyleSheet("font-weight:700; margin-top:8px;")
                lay.addWidget(h)
                for it in items:
                    row = QLabel("· " + it)
                    row.setWordWrap(True)
                    lay.addWidget(row)
            if not sections and d.get("format") != "v2":
                lay.addWidget(QLabel("暂无条目"))
        foot = QLabel("来源：%s（唯一事实源，文件改完"
                      "下一次判定立即生效，无需重启）｜程序版本 %s"
                      % (proactive._standing_orders_path(), APP_VERSION))
        foot.setWordWrap(True)
        foot.setStyleSheet("color:#6b7280; font-size:12px;")
        lay.addWidget(foot)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(dlg.close)
        bottom.addWidget(btn_close)
        bottom.addStretch(1)
        root.addLayout(bottom)
        dlg.exec()

    def _so_rule_row(self, r):
        """0.0.9：单条法条的三档开关行。禁止类整行置灰（元规 9）；
        改档即时写文件＋审计＋刷新统计，不重开弹窗（防嵌套 exec）。"""
        import hitl as _hitl
        import proactive as _pro
        from PySide6.QtWidgets import QButtonGroup, QPushButton
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(8, 2, 8, 2)
        idl = QLabel(r["id"])
        idl.setStyleSheet("color:#6b7280; font-family:Consolas,monospace;")
        h.addWidget(idl)
        act = QLabel(r["action"])
        act.setWordWrap(True)
        h.addWidget(act, 1)
        group = QButtonGroup(row)
        group.setExclusive(True)
        locked = r["tier"] == "禁止"
        btns = {}
        for tier in ("允许", "必问", "禁止"):
            b = QPushButton(tier)
            b.setCheckable(True)
            b.setFixedWidth(52)
            group.addButton(b)
            h.addWidget(b)
            btns[tier] = b
            if r["tier"] == tier:
                b.setChecked(True)
            if locked:
                b.setEnabled(False)

        def _apply_checked():
            for t2, b2 in btns.items():
                b2.setChecked(t2 == r["tier"])

        def _on_tier(_checked=False, tier=None):
            ok, msg = _pro.set_rule_tier(r["id"], tier)
            audit = _hitl.get_audit()
            audit.record("改法条档位", r["id"],
                         "确认" if ok else "失败",
                         "%s（%s）" % (tier, msg), source="本机界面")
            if ok:
                r["tier"] = tier
                d = _pro.load_standing_orders(force_reload=True)
                t = d.get("tiers") or {}
                self._so_stats_label.setText(
                    "允许 %d 件 ｜ 必问 %d 件 ｜ 禁止 %d 件"
                    % (t.get("允许", 0), t.get("必问", 0), t.get("禁止", 0)))
            else:
                self.statusBar().showMessage("改档位没成功：%s" % msg, 6000)
            _apply_checked()

        if not locked:
            btns["允许"].clicked.connect(lambda _c=False: _on_tier(True, "允许"))
            btns["必问"].clicked.connect(lambda _c=False: _on_tier(True, "必问"))
        else:
            row.setToolTip("禁止类须老板手动改文件（元规 9）")
        return row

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
                                                   start_cb=self._start_memory,
                                                   delete_cb=self._delete_memory_item)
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

        # 0.0.6 安全骨架：手机配对服务（只听 127.0.0.1，端口顺延找空闲）
        # ＋Qt 版等级库（独立 level.db，与旧控制台鉴权门互不相通）。
        # 失败不炸主窗：面板走「出错+重试」三态（设置组内自检）。
        self._pairing = None
        self._pairing_err = ""
        try:
            import pairing_server as _psrv
            import level_store as _lsto
            self._pairing = _psrv.start_pairing_server()
            self._level_db = _lsto.get_store()
        except Exception as _e:
            self._pairing_err = repr(_e)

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
            self._mem_panel_status("没找到 F:\\Hindsight\\start.bat——记忆服务启动脚本缺失")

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
            hitl.show_result_card(self, "执行结果 · 清空记忆", False,
                                  "已取消——长期记忆一条未动。")
            return "canceled_first"
        if confirm_fn(2, n) is not True:
            audit_row("取消", "第二问选「否」·未执行")
            say_status("已取消——长期记忆一条未动（第二次提醒选了「否」）。")
            hitl.show_result_card(self, "执行结果 · 清空记忆", False,
                                  "已取消——长期记忆一条未动。")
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
                done_msg = ("长期记忆数据已删除（记忆服务已一并停止）。"
                            "此操作不可恢复；点「重试」将显示记忆服务未开。")
            else:
                audit_row("确认", "失败·%r（记忆服务与数据保持原样）"
                          % (r.get("error") or r))
                done_msg = "删除失败：%r（记忆服务与数据保持原样）" % (r.get("error") or r,)
            say_status(done_msg)
            hitl.show_result_card(self, "执行结果 · 清空记忆",
                                  bool(r.get("ok")),
                                  done_msg if r.get("ok") else
                                  "删除没成功——记忆服务与数据保持原样，可重试。")
        poll()

    def _delete_memory_item(self, item, confirm_fn=None):
        """删除单条记忆（老板 13:4x 规矩）：软熔断 → 高危卡（第一问）→ 第二次确认
        → 先把该条备份进 tombstone（备份失败必须拦住，不许没备份就删）
        → DELETE /memories/{id} 真删（坑 #44：只按 unit id，绝不用清库参数）
        → 审计留痕 → 三态人话（警告前置，不许被后续状态语盖掉）。"""
        import threading

        import data_sources as ds
        import hitl
        from PySide6.QtCore import QTimer

        mem_id = str((item or {}).get("id") or "")
        text = str((item or {}).get("text") or "")
        n_text = text[:60] + ("…" if len(text) > 60 else "")
        status_out = (lambda t: self._mem_panel.set_status(t)
                      if getattr(self, "_mem_panel", None) is not None
                      else (lambda t2: self.panes["memory"].set_status(t2)))
        audit = hitl.get_audit()
        op = "删除记忆（单条）"
        target = "memory_id=%s | text=%s" % (mem_id, text[:60])   # 审计库：技术字段
        disp = text[:40] + ("…" if len(text) > 40 else "")         # 界面：人话（老板 12-11 令：不露 id/代号）
        card_target = "记忆正文：%s\n记于：%s" % (disp, item.get("ts_str") or "时间未知")
        audit_failed = {"flag": False}

        def audit_row(decision, result):
            if not audit.record(op, target, decision, result):
                audit_failed["flag"] = True
                return False
            return True

        def say_status(base):
            if audit_failed["flag"]:
                status_out("审计记录没写成（%s）——审计缺失本身就是风险。｜%s"
                           % (audit.last_error, base))
                audit_failed["flag"] = False
            else:
                status_out(base)

        if not mem_id:
            status_out("这条记忆缺少定位信息（旧数据形态），暂时无法安全删除——未执行。")
            return "no_id"

        if hitl.get_fuse().check(op):
            if not hitl.ask_fuse_stop(self, op):
                audit_row("取消", "熔断停问·未执行")
                say_status("软熔断：短时间内多次「删除记忆」——已停下，未执行。")
                return "canceled_fuse"
            audit_row("确认", "熔断放行·用户确认继续")

        # 第二问默认实现（删除单条专用文案）；confirm_fn 可注入（离屏取证用）
        if confirm_fn is None:
            def confirm_fn(step, _n):
                return QMessageBox.question(
                    self, "删除记忆 · 第二次提醒",
                    "再确认一次：真的要删除这条记忆吗？\n\n「%s」\n\n删除前会先在本地"
                    "留一份备份，需要时能找回原文。\n确定删除吗？" % n_text,
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No) == QMessageBox.Yes

        # 0.0.7 返工定稿（2026-12-12）：确认卡用简单模式，第二问/备份/真删/
        # 结果卡全部在卡 exec 返回之后顺序执行——零嵌套 exec（嵌套是上轮
        # 第二轮交互冻结的根因）；成功/取消/失败全部出独立人话结果卡。
        if not hitl.ask_hitl(self, op, card_target,
                             "删除后这条记忆会从记忆里移除；本地会先留一份备份，需要时能找回原文",
                             runner=None):
            audit_row("取消", "第一问确认卡·未执行")
            say_status("已取消——这条记忆没有动（确认卡上选了「取消」）。")
            hitl.show_result_card(self, "执行结果 · 删除记忆", False,
                                  "已取消——这条记忆没有动。")
            return "canceled_first"

        if confirm_fn(2, None) is not True:
            audit_row("取消", "第二问选「否」·未执行")
            say_status("第二次提醒选了「否」——记忆一条未动。")
            hitl.show_result_card(self, "执行结果 · 删除记忆", False,
                                  "第二次提醒选了「否」——记忆一条未动。")
            return "canceled_second"

        # 先备份（tombstone），写失败必须拦住——没备份的记忆不许删
        tid = audit.tombstone(mem_id, text,
                              mentioned_at=item.get("ts_str") or "",
                              tags=item.get("tags") or "",
                              document_id=item.get("document_id") or "")
        if tid is None:
            audit_failed["flag"] = True
            say_status("本地备份暂时没写成——为保安全这次删除没有执行。")
            hitl.show_result_card(self, "执行结果 · 删除记忆", False,
                                  "本地备份暂时没写成——为保安全这次删除没有执行。")
            return "backup_failed"

        status_out("正在删除这条记忆：「%s」…（本地会留一份备份）" % disp[:20])
        holder = {"r": None}

        def work():
            holder["r"] = ds.delete_memory(
                mem_id, document_id=item.get("document_id") or None)

        threading.Thread(target=work, daemon=True).start()

        def poll():
            if holder["r"] is None:
                QTimer.singleShot(200, poll)
                return
            r = holder["r"]
            if r.get("ok"):
                audit_row("确认", "成功·mode=%s（tombstone#%s）"
                          % (r.get("mode"), tid))
                say_status("已删除这条记忆：「%s…」。本地留了一份备份。" % disp[:20])
                if getattr(self, "_mem_panel", None) is not None:
                    QTimer.singleShot(800, self._mem_panel.refresh_first_page)
                hitl.show_result_card(self, "执行结果 · 删除记忆", True,
                                      "已删除这条记忆：「%s…」。本地留了一份备份。" % disp[:20])
            else:
                audit_row("确认", "失败（记忆还在，可重试）")
                say_status("删除没成功——这条记忆还在，可重试。")
                hitl.show_result_card(self, "执行结果 · 删除记忆", False,
                                      "删除没成功——这条记忆还在，可重试。")

        poll()
        return "done"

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
