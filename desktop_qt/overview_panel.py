# -*- coding: utf-8 -*-
"""小橘能自己干什么 · 总览（第 7 条页面 · 应用外壳结构，2026-12-13 老板拍「左窄右宽」）。

结构（老板拍板，同小橘电脑版 / DeepSeek 形态）：
  顶栏（跨全宽）：标题 + 三态状态灯 + 状态词
  左侧栏（窄 240 固定）：导航 概览/能力清单/人格情绪/派活租约，可点切换，
          选中=浅色底+左 3px 主色竖条，未选中灰字
  右侧主区（吃掉剩余全部宽度）：概览页=摘要行（关键数字）+ 能力卡网格（2 大 3 小横向铺满）；
          其余页先占位并说明施工范围（三态硬红线照守）
  底部状态栏（跨全宽）：租约灰字三态
数据=本地直读（同一人格源的 PC 权威侧，同 data_sources.py 模式）。
设计令牌集中在 TOKENS；字体族显式（空族名会回落位图字体→粗体描边=叠字，实测踩到）。
三态硬红线：有数据 / 没数据（说清为什么）/ 出错（说清怎么办+重试）——绝不空白。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QPushButton, QSizePolicy, QStackedWidget,
                               QVBoxLayout, QWidget)

# ==================== 设计令牌（唯一出处；改观感只改这里） ====================
TOKENS = {
    "font_family": "Microsoft YaHei UI",   # 空族名回落 MS Sans Serif 位图字体，
                                           # 粗体靠描边模拟=视觉叠字（实测踩到）
    "color_primary": "#1a7f4b",
    "color_bg": "#fafafa",
    "color_card": "rgba(255,255,255,196)",  # 毛玻璃降级：半透明卡底
    "color_nav_sel": "#e8f3ec",             # 导航选中浅色底
    "color_muted": "#6b7280",
    "color_warn": "#d97706",
    "color_line": "#e5e7eb",
    "nav_width": 240,
    "space_xs": 4,
    "space_s": 8,
    "space_m": 12,
    "space_l": 16,
    "space_xl": 24,
    "radius_s": 8,
    "radius_m": 12,
    "radius_l": 16,
    "font_xs": 12,
    "font_s": 14,
    "font_l": 20,
    "font_xl": 28,
}

STATE_OK = "ok"
STATE_PARTIAL = "partial"
STATE_ERROR = "error"

NAV_ITEMS = ["概览", "能力清单", "人格情绪", "派活租约"]
CAP_BIG = [("聊天问答", "本地/云端双路对话"),
           ("跨端派活", "板端认领执行回报")]
CAP_SMALL = [("联网查", "逐句回原文核对"),
             ("记忆检索", "召回门槛三态"),
             ("高危确认", "HITL 票据熔断")]


def _read_sources():
    """本地直读（同一人格源的 PC 权威侧）。失败以 {"error": 原因} 占位。
    数据路径指生产库：包内 AGENT_STATE_DIR 是 _internal 副本（空库），
    必须在 import 前把 DB 路径 env 指到生产 agent_state（同 data_sources 解析）。"""
    import data_sources as _ds
    prod = _ds.REPO_STATE_DIR
    os.environ.setdefault("XIAOJU3_RELATIONSHIP_DB_PATH",
                          os.path.join(prod, "relationship.db"))
    os.environ.setdefault("XIAOJU3_MOOD_DB_PATH",
                          os.path.join(prod, "mood.db"))
    out = {"mood": None, "persona": None, "rel": None, "lease": None,
           "so": None}
    try:
        import mood
        s = mood.load_mood()
        out["mood"] = {"line": mood.mood_line(s)}
    except Exception as e:
        out["mood"] = {"error": "mood 模块不可读：%s" % e}
    try:
        import personality
        st = personality.persona_state()
        out["persona"] = {"mode": str(st.get("mode_label", ""))}
    except Exception as e:
        out["persona"] = {"error": "人格模块不可读：%s" % e}
    try:
        import relationship
        st = relationship.get_context("owner")   # 公共读口（affinity/interaction_count）
        out["rel"] = {"affinity": str(st.get("affinity", "")),
                      "count": str(st.get("count", ""))}
    except Exception as e:
        out["rel"] = {"error": "关系库不可读：%s" % e}
    try:
        from agent_state import lease_manager
        st = lease_manager.lease_status()
        out["lease"] = {"active": bool(st),
                        "holder": str(st.get("holder", "")) if st else "",
                        "remain_s": int(st.get("remain_s", 0)) if st else 0}
    except Exception as e:
        out["lease"] = {"error": "租约不可读：%s" % e}
    try:
        import proactive
        so = proactive.load_standing_orders()
        tiers = so.get("tiers") or {}   # 真实结构：{"允许":N,"必问":N,"禁止":N}（main_window:323 同口径）
        out["so"] = {"tiers": tiers,
                     "allow": int(tiers.get("允许", 0)),
                     "require_ask": int(tiers.get("必问", 0)),
                     "forbid": int(tiers.get("禁止", 0))}
        if not so.get("valid"):
            out["so"] = {"error": "法条无效：%s" % so.get("reason", "未知")}
    except Exception as e:
        out["so"] = {"error": "法条读不到：%s" % e}
    return out


def _font(size, bold=False):
    """统一字体出处：显式族名 + 令牌字号。"""
    return QFont(TOKENS["font_family"], size,
                 QFont.Weight.Bold if bold else QFont.Weight.Normal)


def _qss():
    """全部观感出自 TOKENS（断言锚：控件样式值必须等于令牌值）。"""
    t = TOKENS
    return (
        "QWidget#ovRoot {{ background-color: {bg}; font-family: '{fam}'; }}"
        "QFrame#ovCard {{ background-color: {card}; border-radius: {rl}px; }}"
        "QFrame#ovNav {{ background-color: {card}; border-radius: {rm}px; }}"
        "QPushButton#ovNavItem {{ text-align: left; padding: 10px {sl}px;"
        "   border: none; border-left: 3px solid transparent;"
        "   border-radius: {rs}px; font-size: {fs}px; color: {muted}; }}"
        "QPushButton#ovNavItem:checked {{ background-color: {sel};"
        "   border-left: 3px solid {primary}; color: {ink}; font-weight: 600; }}"
        "QLabel#ovTitle {{ font-size: {fxl}px; font-weight: 800; }}"
        "QLabel#ovBig {{ font-size: {fl}px; font-weight: 700; }}"
        "QLabel#ovName {{ font-size: {fs}px; }}"
        "QLabel#ovMuted {{ font-size: {fxs}px; color: {muted}; }}"
        "QLabel#ovSummary {{ font-size: {fs}px; color: {ink}; }}"
        "QLabel#ovLease {{ font-size: {fxs}px; color: {muted}; }}"
        "QPushButton#ovRetry {{ font-size: {fxs}px; border: 1px solid {line};"
        " border-radius: {rs}px; padding: 2px 10px; }}"
    ).format(bg=t["color_bg"], fam=t["font_family"], card=t["color_card"],
             rm=t["radius_m"], rl=t["radius_l"], sel=t["color_nav_sel"],
             primary=t["color_primary"], ink="#111827", muted=t["color_muted"],
             line=t["color_line"], rs=t["radius_s"], sl=t["space_l"],
             fs=t["font_s"], fxs=t["font_xs"], fl=t["font_l"], fxl=t["font_xl"])


class _Dot(QFrame):
    """三态状态灯：绿/黄/红圆点。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(TOKENS["space_l"], TOKENS["space_l"])
        self._color = QColor(TOKENS["color_warn"])

    def set_state(self, state):
        if state == STATE_OK:
            self._color = QColor(TOKENS["color_primary"])
        elif state == STATE_PARTIAL:
            self._color = QColor(TOKENS["color_warn"])
        else:
            self._color = QColor("#dc2626")
        self.update()

    def paintEvent(self, event):  # noqa: N802（Qt 命名）
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(self._color)
        p.setPen(QPen(self._color.darker(120), 1))
        p.drawEllipse(self.rect().adjusted(1, 1, -1, -1))


class OverviewPanel(QWidget):
    """应用外壳：顶栏 + 左导航（240 固定）+ 右主区（吃满）+ 底部租约栏。"""

    def __init__(self, parent=None, reader=_read_sources):
        super().__init__(parent)
        self.setObjectName("ovRoot")
        self._reader = reader
        self.setWindowTitle("小橘能自己干什么 · 总览")
        self.resize(1100, 680)
        self.setStyleSheet(_qss())
        root = QVBoxLayout(self)
        root.setContentsMargins(TOKENS["space_s"], TOKENS["space_s"],
                                TOKENS["space_s"], TOKENS["space_s"])
        root.setSpacing(TOKENS["space_m"])

        # ---- 顶栏（跨全宽）----
        top = QHBoxLayout()
        title = QLabel("小橘能自己干什么")
        title.setObjectName("ovTitle")
        title.setFont(_font(TOKENS["font_xl"], True))
        top.addWidget(title)
        top.addStretch(1)
        self.dot = _Dot()
        top.addWidget(self.dot)
        self.state_text = QLabel("")
        self.state_text.setObjectName("ovMuted")
        top.addWidget(self.state_text)
        root.addLayout(top)

        # ---- 中段：左导航（240 固定）+ 右主区（吃满）----
        mid = QHBoxLayout()
        mid.setSpacing(TOKENS["space_m"])
        root.addLayout(mid, 1)

        nav = QFrame()
        nav.setObjectName("ovNav")
        nav.setFixedWidth(TOKENS["nav_width"])
        nv = QVBoxLayout(nav)
        nv.setContentsMargins(TOKENS["space_s"], TOKENS["space_m"],
                              TOKENS["space_s"], TOKENS["space_m"])
        nv.setSpacing(TOKENS["space_xs"])
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons = []
        for i, name in enumerate(NAV_ITEMS):
            b = QPushButton(name)
            b.setObjectName("ovNavItem")
            b.setFont(_font(TOKENS["font_s"]))
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, idx=i: self._switch(idx))
            self.nav_group.addButton(b, i)
            self.nav_buttons.append(b)
            nv.addWidget(b)
        nv.addStretch(1)
        mid.addWidget(nav)

        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Expanding)
        mid.addWidget(self.stack, 1)
        self._build_overview_page()
        for name in NAV_ITEMS[1:]:
            self._build_placeholder_page(name)
        self.nav_buttons[0].setChecked(True)
        self.stack.setCurrentIndex(0)

        # ---- 底部状态栏（跨全宽）----
        self.lbl_lease = QLabel("租约：…")
        self.lbl_lease.setObjectName("ovLease")
        root.addWidget(self.lbl_lease)

        self.btn_retry = QPushButton("重试")
        self.btn_retry.setObjectName("ovRetry")
        self.btn_retry.clicked.connect(self.refresh)
        self.btn_retry.hide()
        self._retry_host = QHBoxLayout()
        self._retry_host.addStretch(1)
        self._retry_host.addWidget(self.btn_retry)
        root.addLayout(self._retry_host)

        self._timer = QTimer(self)
        self._timer.setInterval(60000)
        self._timer.timeout.connect(self.refresh)
        self.refresh()
        # 高度自适应内容、宽度保持（宽度自适应链在 WA_DontShowOnScreen 下
        # 布局不同步，实测反复踩坑——只收高度是确定性行为）
        self.resize(self.width(), max(560, self.sizeHint().height()))

    # ---- 概览页（默认页）----
    def _build_overview_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(TOKENS["space_m"], TOKENS["space_m"],
                             TOKENS["space_m"], TOKENS["space_m"])
        v.setSpacing(TOKENS["space_m"])
        self.lbl_summary = QLabel("能力 5 项 · 法条统计取不到")
        self.lbl_summary.setObjectName("ovSummary")
        self.lbl_summary.setFont(_font(TOKENS["font_s"]))
        v.addWidget(self.lbl_summary)
        self.ov_mood = QLabel("情绪：…")
        self.ov_mood.setObjectName("ovName")
        self.ov_mood.setWordWrap(True)
        self.ov_mode = QLabel("表现模式：…")
        self.ov_mode.setObjectName("ovMuted")
        self.ov_rel = QLabel("关系：…")
        self.ov_rel.setObjectName("ovName")
        self.ov_rel.setWordWrap(True)
        for w in (self.ov_mood, self.ov_mode, self.ov_rel):
            v.addWidget(w)
        v.addSpacing(TOKENS["space_s"])
        grid_widget = QWidget()
        grid = QGridLayout(grid_widget)
        grid.setSpacing(TOKENS["space_m"])
        for c in range(6):
            grid.setColumnStretch(c, 1)   # 列全 stretch：卡横向铺满右区
        self._cards = []
        for i, (name, desc) in enumerate(CAP_BIG):
            self._cards.append(self._make_card(grid, 0, i * 3, 3, 1,
                                               name, desc, big=True))
        for i, (name, desc) in enumerate(CAP_SMALL):
            self._cards.append(self._make_card(grid, 1, i * 2, 2, 1,
                                               name, desc, big=False))
        v.addWidget(grid_widget)
        v.addStretch(1)
        self.stack.addWidget(page)

    def _build_placeholder_page(self, name):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(TOKENS["space_m"], TOKENS["space_m"],
                             TOKENS["space_m"], TOKENS["space_m"])
        head = QLabel("%s（施工中）" % name)
        head.setObjectName("ovBig")
        head.setFont(_font(TOKENS["font_l"], True))
        v.addWidget(head)
        note = QLabel("这一页属于第二屏施工范围，本迭代只交付「概览」页；"
                      "数据接口与三态样式与概览页共用，先回「概览」看数据。")
        note.setObjectName("ovMuted")
        note.setWordWrap(True)
        v.addWidget(note)
        v.addStretch(1)
        self.stack.addWidget(page)

    def _switch(self, idx):
        self.stack.setCurrentIndex(idx)

    def _make_card(self, grid, row, col, span_c, span_r, name, desc, big):
        card = QFrame()
        card.setObjectName("ovCard")
        card.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Maximum)
        v = QVBoxLayout(card)
        v.setContentsMargins(TOKENS["space_l"], TOKENS["space_m"],
                             TOKENS["space_l"], TOKENS["space_m"])
        nm = QLabel(name)
        nm.setObjectName("ovBig" if big else "ovName")
        nm.setFont(_font(TOKENS["font_l"] if big else TOKENS["font_s"], True))
        ds = QLabel(desc)
        ds.setObjectName("ovMuted")
        ds.setWordWrap(True)
        st = QLabel("…")
        st.setObjectName("ovMuted")
        v.addWidget(nm)
        v.addWidget(ds)
        v.addWidget(st)
        v.addStretch(1)
        card._ov_state_label = st
        grid.addWidget(card, row, col, span_r, span_c)
        return card

    # ---- 三态判定与渲染 ----
    def refresh(self):
        try:
            data = self._reader()
        except Exception as e:
            data = {"fatal": str(e)}
        if "fatal" in data:
            self._render_error(data["fatal"])
            return
        errs = sum(1 for k in ("mood", "persona", "rel", "lease")
                   if isinstance(data.get(k), dict) and "error" in data[k])
        if isinstance(data.get("mood"), dict) and "line" in data["mood"]:
            self.ov_mood.setText("情绪：" + data["mood"]["line"])
        else:
            self.ov_mood.setText("情绪：没读到（%s）"
                                 % data["mood"].get("error", "未知"))
        if isinstance(data.get("persona"), dict) and "mode" in data["persona"]:
            self.ov_mode.setText("表现模式：" + data["persona"]["mode"])
        else:
            self.ov_mode.setText("表现模式：没读到（%s）"
                                 % data["persona"].get("error", "未知"))
        if isinstance(data.get("rel"), dict) and "affinity" in data["rel"]:
            self.ov_rel.setText("关系：好感 %s · 互动 %s 次"
                                % (data["rel"]["affinity"],
                                   data["rel"]["count"]))
        else:
            self.ov_rel.setText("关系：没读到（%s）"
                                % data["rel"].get("error", "未知"))
        # 摘要行
        so = data.get("so")
        if isinstance(so, dict) and "tiers" in so:
            self.lbl_summary.setText(
                "能力 5 项 · 法条：允许 %d / 必问 %d / 禁止 %d"
                % (so.get("allow", 0), so.get("require_ask", 0),
                   so.get("forbid", 0)))
        else:
            why = so.get("error", "未知") if isinstance(so, dict) else "未知"
            self.lbl_summary.setText("能力 5 项 · 法条统计取不到（%s）" % why)
        for card, _nd in zip(self._cards, CAP_BIG + CAP_SMALL):
            card._ov_state_label.setText(
                "可用（数据源本机）" if errs < 4
                else "暂不可用（部分数据源没读到）")
        lease = data.get("lease")
        if isinstance(lease, dict) and "error" in lease:
            self.lbl_lease.setText("租约：取不到（%s）——点重试再读一次"
                                   % lease["error"])
        elif isinstance(lease, dict) and lease.get("active"):
            self.lbl_lease.setText("当前派活租约：%s（%d 分钟后到期）"
                                   % (lease["holder"],
                                      max(0, lease["remain_s"] // 60)))
        else:
            self.lbl_lease.setText("当前无跨端任务租约（任务自由派发）")
        if errs >= 4:
            self.dot.set_state(STATE_ERROR)
            self.state_text.setText("数据源出错")
            self.btn_retry.show()
        elif errs:
            self.dot.set_state(STATE_PARTIAL)
            self.state_text.setText("部分数据缺失（%d/4）" % errs)
            self.btn_retry.show()
        else:
            self.dot.set_state(STATE_OK)
            self.state_text.setText("数据正常")
            self.btn_retry.hide()
        self.resize(self.width(), max(560, self.sizeHint().height()))

    def _render_error(self, why):
        self.dot.set_state(STATE_ERROR)
        self.state_text.setText("数据源出错")
        self.lbl_lease.setText("租约：取不到（%s）——点重试再读一次" % why)
        self.ov_mood.setText("情绪：读不到（%s）" % why)
        self.ov_mode.setText("表现模式：读不到")
        self.ov_rel.setText("关系：读不到")
        self.lbl_summary.setText("能力 5 项 · 法条统计取不到（%s）" % why)
        for card in self._cards:
            card._ov_state_label.setText("暂不可用（数据源读不到）——点重试")
        self.btn_retry.show()


if __name__ == "__main__":   # 独立跑（老板要看时单独起，不动主界面）
    from PySide6.QtWidgets import QApplication
    if os.environ.get("XJ3_QT_OFFSCREEN") == "1":
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication(sys.argv)
    panel = OverviewPanel()
    panel.show()
    sys.exit(app.exec())
