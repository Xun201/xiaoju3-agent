# -*- coding: utf-8 -*-
"""P1-b 主窗口：QDockWidget 停靠体系 + 双主题（抄现有色值）+ 布局持久化。

老板指示（2026-12-10）：
  「学学那些专业软件，可以把下面那些拖出来，拖上拖下，还可以单独拖出个页面」
  → 每张卡 = 一个 QDockWidget（可拖/可浮出成独立窗/可关/可停靠四边）
  「颜色一个蓝白，一个黑，就按现在的颜色」→ 色值逐字抄 index.html CSS 变量
     （来源见 交付中心\汇报资料\界面一致性基线_20261210.md：index.html:74-85 等）

默认排布复刻现状控制台：左栏竖排五块（今日履职→待办→状态→记忆→算力池），
高度贴合内容，左栏宽 375；右主区 = 对话页占满剩余。

硬要求延续（P1-a 四条）：show ≤0.5s 不依赖后端 / 卡片三态（0.0.55 起由
左栏各卡承担，旧三态容器已随 dock 退役删除）/ 布局持久化
（saveState/restoreState 进 ui_cache.json）/ 本地缓存先渲染。
"""
import asyncio
import json
import math
import os
import time

from PySide6.QtCore import (QAbstractAnimation, QByteArray, QEvent, QMimeData,
                            QPropertyAnimation, QPoint, QRectF, QSize, Qt,
                            QTimer, QVariantAnimation, QThread, QUrl, Signal)
from PySide6.QtGui import (QAction, QColor, QDrag, QFont, QFontMetrics,
                           QGuiApplication, QIcon, QKeySequence, QPainter,
                           QPainterPath, QPen, QPixmap, QShortcut)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QButtonGroup, QDialog, QDockWidget,
                               QFrame, QGridLayout, QGraphicsOpacityEffect,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QPushButton, QScrollArea,
                               QSplitter, QSplitterHandle, QSizePolicy,
                               QStackedWidget, QSystemTrayIcon, QVBoxLayout,
                               QWidget)

from chat_page import ChatPage
from fx.accordion import FxAccordionSection
import proactive_kernel
import service_kernel
from fx.auto_hide_scroll import AutoHideScroll
from fx.command_palette import CommandPalette
from fx.fill_tristate import FillCheck
from fx.motion import spring_curve
from fx.firefly_dots import FireflyDot
from fx.gooey_tabs import GooeyTabBar
from fx.safe_menu import SafeTriangleWatcher
from fx.strike_label import StrikeLabel
from fx.swipe_check import SwipeCheckController
from fx.toast_stack import ToastStack
from fx.undo_strip import UndoStrip
from settings_panel import SettingsPanel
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
APP_VERSION = "0.0.85 · Qt 原生"   # 0.0.85 = 甲方案落地：隐藏封话题约束——封话题清单（说了就算数的记忆 memory_control.json）并入 system prompt 尾部（词只进 system 层、界面/消息零显示）；紧急旗标 inject_OFF.flag 秒关；XIAOJU3_SEAL_CONTROL_PATH 可测   # 0.0.84 = Chatbox 行为学习三内核（只学思路零搬运）：C1 上下文压缩——未摘要历史≥16 条（≈8 轮）滚动摘要一次（本地 4B 生成、零云端）＋最近 2 轮原文，摘要失败保底全量直发绝不丢上下文（XJ3_QT_CTX_OFF 可关）；C2 消息排队＋打断——busy 不再锁输入（进队列回复完自动续发）、打断按钮真断本地流（半轮不进上下文不进记忆池）、云端轮尽力边界如实标注；C3 本地模型自动发现——Ollama /api/tags 下拉切换（默认 qwen3:4b-instruct 不变），选择落 ui_cache 新键 qt_chat_model   # 0.0.83 = EvoFlow 三条收尾：①cloud_fn/local_fn 多工具请求出 type='plan'（tool_kernel.plan_steps 人话步骤；plan_cb 确认/取消/超时如实回）②工具结果卡可展开（目标/成败/改动摘要，内联 SVG，悬停只提底色不出圈）③启动就绪按 check_all() 的 v['ok'] 判断、仅 kb 未起提示去托盘红绿灯；顺删 0.0.78 每日直灌定时器的整段重复   # 0.0.82 = 删桌面「启动知识库.lnk」＋删桌宠右键「启动知识库」入口（老板改令：桌面不搞这个，启动交给托盘红绿灯）；KB 8090 仍只报不可用不自动拉起（甲）   # 0.0.81 = 知识库联动启动入口：桌宠右键加「启动知识库」（无窗口拉起 WeKnora-lite＋等健康 ≤40 秒＋Ollama 没跑如实提示）；桌面快捷方式「启动知识库.lnk」→ hindsight_tray --start-kb；service_kernel 补进 PYZ（前版假绿修复）   # 0.0.80 = 内核④稳定性第一期：新增 service_kernel.py（探测 Hindsight 9077/Ollama 11434/KB 8090 健康状态；挂了无窗口自动拉起指数退避≤3 次；状态变化落日志；降级可感知可查）＋fx100 时钟边界修复＋fx101 探针；内核②③④三件全部完成   # 0.0.79 = 内核③主动感知第一期：新增 proactive_kernel.py（事件提交→抗打扰→桌宠出口→JSONL 日志；静默 23-08/紧急绕行、普通日预算 3/紧急 2、同类去抖 1h、重复事件去重、sys 持续高负载连续 3 采样才发、连续用电脑 3h 提醒歇 10 分钟 GetLastInputInfo 零云端）；billing 余额/预算/到期提醒改走总线不再直发（消除双发）；fx100 探针（假时钟）   # 0.0.78 = 内核②记忆/知识库第一期：①8090 知识库接进对话召回——kb_client.py（本地账号登录只读 env/从 .env WEKNORA_*，绝不打印；hybrid-search top3；3.5s 短超时＋60s 失败冷却；不可用不影响回答），<knowledge> 围栏随轮注入系统提示（明示参考非指令），与 <memory> 分标签 ②记忆写入走既有缓冲池链路（同格式 agent_state\memory_buffer.json，规则抽取老板原话、过滤寒暄/工具原文/密钥串；每日空闲拉起 hindsight_batch_import --run 批量直灌，水位幂等＋失败重试上限，绝不直接写 PG）③凭据缺→装机补 .env 两行 WEKNORA_*（.bak，不入 git）；fx99 探针（假注入/无命中/超时/401/长度上限/记忆过滤/去重/隔离）   # 0.0.77 = 老板拍板「本地也接工具＋统一格式」：侦查实证（Ollama 0.40.16＋qwen3:4b-instruct 本机 /api/chat 原生 tool_calls 实测通过；DeepSeek 官方 Chat Completions tools/tool_calls 同构——报告 Tool调用格式统一侦查_20261216.md）→ 云端与本地两条路径统一走 OpenAI 兼容原生 tools/tool_calls（spec_openai 注册表直出）；本地原生失败自动降级文本 JSON 协议并标记 _local_tools_mode（如实降级）；tool_kernel 循环支持原生 assistant_msg＋role:"tool" 回填；fx98 探针（云端/本地原生、本地降级、payload 含 tools、role:tool 回填）   # 0.0.76 = 内核①工具执行第一期：desktop_qt 新增 tool_kernel.py（6 工具白名单：待办查/增、文件列/读/写、系统状态＋记忆召回；只读自动放行、写类 HITL 确认卡（Event 握手 worker 问主线程弹）、路径防穿越、单工具 20s 超时）；对话统一工具循环（云端/本地同一条循环、文本 JSON 协议、上限 4 次、进度上状态行＋桌宠敲键盘态）；fx97 探针（只读自动/写批准/拒绝/白名单外/缺参/穿越/上限/超时/异常/解析）   # 0.0.75 = 漏洞审查拍板修复（只修 2 条 medium，别的不扩）：①chat_page usage/本地轮记录失败不再静默——计数＋billing_errors.log 错误日志（无 Key 无内容）②Ledger._save/rounds 追加失败同样计数＋日志；账本损坏先另存 .bak-损坏-时间戳再重置不静默丢；fx96 探针（只读目录写失败被记/损坏留 .bak/正常路径不变/金额逻辑不变）   # 0.0.74 = 小鲸鱼记账批（官方价目 api-docs.deepseek.com/zh-cn/quick_start/pricing/ 2026-12-16 抓取；学 MeteorNOX accounting 思路代码零搬运）：①天气卡数据源标识中文化（qweather→和风天气、open-meteo→开放气象源，只动展示层）②cloud_chat 逐轮 usage 落本地账（usage_rounds.jsonl）＋本地轮只记轮次不算钱 ③系统状态卡余额行（官方 /user/balance，60 秒自动＋⟳ 手动，1e-8 整数单元）④今日已用＝观测差（北京日界/缺口>10 分记不完整/上升记充值不冲销）⑤云端回复桌宠气泡「本轮消耗 ¥…」 ⑥余额预警＋今日预算阈值（桌宠右键设置，存 ui_cache ds_warn_cfg）⑦桌宠泡泡队列加 余额/今日已用/峰谷 三行；fx95 探针   # 0.0.73 = 老板实拍两显示 bug：①径向菜单「传文件」3 字被 52px 圆钮裁字——按钮尺寸改按最长文字 QFontMetrics 实量（全钮统一、padding:0）②今天页天气行去掉括号里英文数据源名（open-meteo），数据源标识只在左栏天气卡右上角保留；fx93 探针（六钮文字 bounding 全量＋互不重叠＋出屏检查＋今天页行无英文数据源＋离屏截图）   # 0.0.72 = 老板实拍「缩小窗口后又放大回去」修复：侦查实锤唯一会动窗口的程序点＝run_qt 3 秒 boot_guard（见 minimized 就 showNormal+raise 反手弹回）；守门语义收紧——用户 3 秒内主动最小化＝尊重不弹回、已显示只夹持不抢焦点、仅「根本没显示」才救；fx92 探针（尺寸五档保持＋页签切换保持＋守门三动作）；离屏侦查 fx91 实证五档/页签/最小化全稳   # 0.0.71 = 小鲸鱼交互批（学 MIT 的 MeteorNOX 小鲸鱼挂件做法，代码素材零搬运按行为 Qt 重写）：①删「抖动」（老板令）——出错反馈改气泡＋轻按压 Q 弹 ②按压 Q 弹：按下缩 0.94 脚底锚点、点击松手 Q 弹回 1.0 ③点按推进泡泡队列：真实数据（今日到期数/简报状态）＋随机语句，走完收起下次从头 ④拖拽四边吸附（顶=关）＋贴左水平镜像带动画；fx89 探针＋fx85 出错语义随改   # 0.0.70 = 老板实拍「直接点桌宠没反应」修复：①点击判拖动改位移²阈值 4 逻辑像素（1px 抖动曾吞掉点击）＋真点击桌宠轻弹一下作可见反馈 ②单实例唤前台加固：第二实例发 show 前先 AllowSetForegroundWindow 转前台授权，收到 show 最小化先还原＋QApplication.alert 任务栏闪烁兜底；fx87 真实事件序列探针（QTest press/move/release）   # 0.0.69 = 桌宠状态联动第一批（老板认可的 5 张姿势图 v2）：老板发消息=思考、云端干活=敲键盘、回复到=招手、出错=跳图＋横向抖动、到期/提醒=开心跳＋≤50字气泡（4 秒自消、鼠标事件全穿透不抢焦点）；动画 QVariantAnimation（呼吸/弹跳/抖动，保引用防 GC）；素材 assets\pet_poses\ 五张 RGBA；fx85 探针＋六态预览   # 0.0.68 = 老板实拍回归修复（「刚修好一行字，bug 又回去了」）：0.0.67 把内存数值行改折行＝推翻 0.0.59 单行口径——数值行全部回到单行（xj3_single_line），文案压缩成「已用/总量GB 百分比」短写法适配 300 宽；磁盘/GPU 同口径；fx82 加三档宽单行＋零越界断言（折行即 FAIL）   # 0.0.66 = 打包路径真 bug 修复（秘书抓屏实证：今天页简报块明明 ok 却显示「还没生成」）：briefing/chat_page 的仓库根解析在冻结态 __file__ 落包内 _internal → 改走 data_sources 同款解析（env XJ3_REPO_ROOT→常见盘探测→兜底）；简报状态读不到/损坏显原因不静默；chat_page 同根修复＝打包版云端大脑恢复读 .env Key   # 0.0.65 = 工作台第一批（老板拍板 1B/2A/5）：右区「今天」页（日期天气/今日到期/简报 Top3/系统摘要，开机默认落这页）；待办「今天到期」置顶标红（截止日旁车 todo_due.json，schema 零改动，行内设/清截止日不弹模态）；轻桌宠甲案（官方立绘小人+无边框透明窗+待机/招手/睡觉+红点提醒，托盘可开关）   # 0.0.64 = 天气卡「H/L」改中文（老板实测看不懂缩写）：今日高低改「最高 3° ／ 最低 1°」；全屏扫过无其他露屏英文缩写（km/h、° 为计量单位保留）   # 0.0.63 = 天气卡乙案重排＋c9 每日简报卡（老板「均按推荐」）：天气卡头部并一行/大温度/今日H-L/体感湿度风指标条/五天高低温两行堆叠（取整不再换行，低温 #9aa7bd≈6.0:1）；简报=量子位/HN/TechCrunch 实测源→判重→预筛→双评分→摘要→聚簇 Top8，每日 60 次调用上限+预算熔断，开机/跨天补跑，素材 inbox 可投喂   # 0.0.62 = 悬停提示（QToolTip）深色修复（老板实测「黑字看不清」）：tooltip/确认框深底浅字＋输入框占位字随主题；24 处 setToolTip 一起生效   # 0.0.61 = 对比度补全（老板实测「没改上」）：深色下所有文字类暗色硬编码提亮（#6b7280→#98a2b3 提示/组头计数/回收站/空态、#8b93a1→#a9b1c1 HITL 卡/页签/阵型切换文字），图形笔画与 unknown 语义点保留暗色（注释在案）   # 0.0.60 = 深色对比度修复（老板实测「字太黑看不清」）：提示/次要/标签/来源灰字/状态栏/图标全部提亮（#6b7688→#98a2b3、#8b93a1→#a9b1c1），QMenuBar/QMenu 显式浅色字＋item 规则；对比度数字见 fx71   # 0.0.59 = 老板「甲」落地：全局命令面板 Ctrl+P（跳卡/切页签/设置/回顶/音色/朗读/工作区）＋多套工作区切换（workspaces_v1：左栏宽/卡序/页签，含自动「当前」）；数值行（内存/磁盘/电池/GPU）一律单行   # 0.0.56 = 云端大脑接入（本地 Ollama 优先，不通自动切 DeepSeek 云＝旧版同 Key 同口径；回复标「大脑来源：本地/云端」灰字）   # 0.0.55 = 删死代码三件

# 色值逐字抄 index.html CSS 变量（基线文档：界面一致性基线_20261210.md）
# 另含 hint / danger 两键（原三态容器的空态/出错色用，随主题切换——workBoddy
# 差异清单「必须改」第 1 条：不能写死在控件里）
def _startup_readiness_text(sr):
    """0.0.83 EvoFlow③：check_all() 的 {name:{'ok','detail'}} → 就绪文案。
    按 v['ok'] 判断；kb 未起才追加「去托盘红绿灯启动」（KB 不自动拉起，甲）。"""
    parts = []
    for name, v in (sr or {}).items():
        ok = bool(v.get("ok")) if isinstance(v, dict) else bool(v)
        cn = {"hindsight": "记忆", "ollama": "本地模型",
              "kb": "知识库"}.get(name, name)
        parts.append("%s %s" % (cn, "✓" if ok else "✗"))
        if name == "kb" and not ok:
            parts.append("知识库 未起（去托盘红绿灯启动）")
    return "服务就绪：" + " · ".join(parts)


THEMES = {
    "dark": {
        "bg": "#16181d", "bg_chat": "#1b1e24", "card": "#22262e",
        "border": "#2f3540", "text": "#e6e9ef", "text_secondary": "#9aa7bd",
        "text_hint": "#98a2b3", "primary": "#2f6fed", "primary_hover": "#4d86ff",
        "danger": "#ef5f5b", "radius": "12px", "body_size": "15px",
        "input_bg": "#262b34", "statusbar_bg": "#1b1e24",
    },
    "light": {
        # 2026-12-13 老板发自家网页控制台深色截图红框全抄：light 档整体换深色
        # 控制台配色（左 #22262e / 右 #1b1e24 / 卡 #2a2f39）——theme 机制不动，
        # ChatPage 走已验证的 light 链，只换色值（浅色值见 git 历史 .bak）。
        "bg": "#1b1e24", "bg_chat": "#1b1e24", "card": "#2a2f39",
        "border": "#343a46", "text": "#e5e7eb", "text_secondary": "#c9ced8",
        "text_hint": "#a9b1c1", "primary": "#2f6fed", "primary_hover": "#4d86ff",
        "danger": "#ef5f5b", "radius": "12px", "body_size": "15px",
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

# 2026-12-13 外壳令牌（左窄右宽）：族名必须显式（空族名回落位图字体=粗体叠字）
UI_FONT = "Microsoft YaHei UI"
NAV_WIDTH = 264


def _ui_font(size, bold=False):
    return QFont(UI_FONT, size, QFont.Weight.Bold if bold else QFont.Weight.Normal)


# ==================== 苹果风视觉（2026-12-13 老板发视频参考：磨砂小卡片+超椭圆圆角） ====================
SQUIRCLE_N = 4.5          # 超椭圆指数：|x/a|^n+|y/b|^n=1，n=4.5 ≈ 苹果连续曲率观感
CARD_INSET = 3            # 描边内缩像素


def squircle_path(w, h, inset=CARD_INSET, n=SQUIRCLE_N, samples=64):
    """连续曲率超椭圆路径（QSS border-radius 画不出「方中带圆」，必须自绘）。"""
    path = QPainterPath()
    a = max(4.0, w / 2.0 - inset)
    b = max(4.0, h / 2.0 - inset)
    cx, cy = w / 2.0, h / 2.0
    pts = []
    for i in range(samples):
        t = 2.0 * math.pi * i / samples
        c, s = math.cos(t), math.sin(t)
        pts.append((cx + a * (abs(c) ** (2.0 / n)) * (1 if c >= 0 else -1),
                    cy + b * (abs(s) ** (2.0 / n)) * (1 if s >= 0 else -1)))
    path.moveTo(pts[0][0], pts[0][1])
    for x, y in pts[1:]:
        path.lineTo(x, y)
    path.closeSubpath()
    return path


# 线性矢量图标（Lucide 风格 24 viewBox；禁 emoji——界面图标纪律）
NAV_ICONS = {
    "今日履职": '<rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><path d="m9 13 2 2 4-4"/>',
    "待办": '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="m9 12 2 2 4-4"/>',
    "状态": '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
    "记忆": '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5"/><path d="M3 12a9 3 0 0 0 18 0"/>',
    "算力池": '<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M1 9h3M1 15h3M20 9h3M20 15h3"/>',
    "设置": '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3"/><circle cx="4" cy="12" r="2"/><circle cx="12" cy="10" r="2"/><circle cx="20" cy="14" r="2"/>',
}


def _icon_svg(name, color="#1f7a4d", size=18):
    """18px 线性图标（填进左导航圆框）。"""
    body = NAV_ICONS.get(name, "")
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
            'width="%d" height="%d" fill="none" stroke="%s" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round">%s</svg>'
            % (size, size, color, body))


def _svg_icon_pm(path_d, color="#c9ced8", size=16):
    """SVG path → QIcon（QPixmap 中转；QIcon 不收 renderer）。"""
    from PySide6.QtGui import QPixmap
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    r = QSvgRenderer(
        ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
         'width="%d" height="%d" fill="none" stroke="%s" stroke-width="2" '
         'stroke-linecap="round" stroke-linejoin="round">%s</svg>'
         % (size, size, color, path_d)).encode())
    p = QPainter(pm)
    r.render(p, QRectF(0, 0, size, size))
    p.end()
    return QIcon(pm)


class _NavCard(QPushButton):
    """毛玻璃导航小卡片（深色配色，明日方舟参考）：超椭圆+圆框图标+选中绿。
    未选中底 rgba(42,47,57,0.72) 描边 #343a46；选中 rgba(31,122,77,0.25)+绿字。"""

    def __init__(self, name, icon_key, page_idx, parent=None):
        super().__init__(name, parent)
        self._name = name
        self._icon_key = icon_key
        self._page_idx = page_idx
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(48)
        self.setMinimumWidth(232)
        self._renderer = QSvgRenderer(
            _icon_svg(icon_key, "#1f7a4d", 16).encode())

    def paintEvent(self, e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        path = squircle_path(w, h, inset=3)
        if self.isChecked():
            base = QColor(31, 122, 77, 64)
            border = QColor(31, 122, 77, 89)
            ink = QColor("#1f7a4d")
            icon_col = "#1f7a4d"
        else:
            base = QColor(42, 47, 57, 184)
            border = QColor(52, 58, 70, 160)
            ink = QColor("#c9ced8")
            icon_col = "#a9b1c1"
        p.fillPath(path, base)
        p.setPen(QPen(border, 1))
        p.drawPath(path)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.drawLine(10, 3, w - 10, 3)
        cx, cy = 8 + 14, h / 2.0
        p.setBrush(QColor(27, 30, 36, 200))
        p.setPen(QPen(QColor(52, 58, 70, 160), 1))
        p.drawEllipse(QRectF(cx - 14, cy - 14, 28, 28))
        self._renderer.render(p, QRectF(cx - 8, cy - 8, 16, 16))
        p.setPen(ink)
        p.setFont(_ui_font(14, self.isChecked()))
        p.drawText(QRectF(cx + 22, 0, w - cx - 30, h),
                   Qt.AlignmentFlag.AlignVCenter, self._name)


# ---------------- 天气图标（0.0.40 照旧网页控制台 WX_ICON_MAP：线性六件＋兜底云朵，
# stroke=currentColor 语义在 Qt 里换成传入色；几何学旧卡外观，Qt 内嵌常量非搬 js） ----------------
_WX_ICON_BODY = {
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/>'
           '<path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/>'
           '<path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/>'
           '<path d="m19.07 4.93-1.41 1.41"/>',
    "partly": '<path d="M12 2v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="M20 12h2"/>'
              '<path d="m19.07 4.93-1.41 1.41"/><path d="M15.947 12.65a4 4 0 0 0-5.925-4.128"/>'
              '<path d="M13 22H7a5 5 0 1 1 4.9-6H13a3 3 0 0 1 0 6Z"/>',
    "cloud": '<path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z"/>',
    "rain": '<path d="M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242"/>'
            '<path d="M16 14v6"/><path d="M8 14v6"/><path d="M12 16v6"/>',
    "snow": '<path d="M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242"/>'
            '<path d="M8 15h.01"/><path d="M8 19h.01"/><path d="M12 17h.01"/>'
            '<path d="M12 21h.01"/><path d="M16 15h.01"/><path d="M16 19h.01"/>',
    "fog": '<path d="M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242"/>'
           '<path d="M16 20H2"/><path d="M20 16H4"/>',
    "droplet": '<path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"/>',
    "wind": '<path d="M9.59 4.59A2 2 0 1 1 11 8H2m10.59 11.41A2 2 0 1 0 14 16H2'
            'm15.73-8.27A2.5 2.5 0 1 1 19.5 12H2"/>',
}


def _wx_icon_key(desc):
    """照旧控制台 weatherIconKey 的文字兜底链：雨|雷→rain / 雪→snow /
    雾|霾→fog / 多云|少云→partly / 阴→cloud / 晴→sun / 未知→云朵（老板令）。"""
    t = str(desc or "")
    if ("雨" in t) or ("雷" in t):
        return "rain"
    if "雪" in t:
        return "snow"
    if ("雾" in t) or ("霾" in t):
        return "fog"
    if ("多云" in t) or ("少云" in t):
        return "partly"
    if "阴" in t:
        return "cloud"
    if "晴" in t:
        return "sun"
    return "cloud"


def _icon_pm(key, size, color="#a9b1c1", dim=False):
    body = _WX_ICON_BODY.get(key, _WX_ICON_BODY["cloud"])
    svg = ('<svg viewBox="0 0 24 24" width="%d" height="%d" fill="none" '
           'stroke="%s" stroke-width="2" stroke-linecap="round" '
           'stroke-linejoin="round" stroke-opacity="%s">%s</svg>'
           % (size, size, color, "0.75" if dim else "1.0", body))
    r = QSvgRenderer(QByteArray(svg.encode()))
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    r.render(p, QRectF(0, 0, size, size))
    p.end()
    return pm


def _wx_icon_pm(desc, size, color="#a9b1c1", dim=False):
    """天气图标转 QPixmap（stroke 线性，dim=True 时 0.75 透明＝旧卡五天图标观感）。"""
    return _icon_pm(_wx_icon_key(desc), size, color, dim)


class _GlassCard(QFrame):
    """毛玻璃圆角卡片（左栏六块）：超椭圆+半透明白 0.72+1px 描边+顶高光+柔阴影。
    头部=正圆图标框(28)+标题+右侧三色状态点；卡高随内容自长（不压缩不硬切）。"""

    def __init__(self, title, icon_name, parent=None):
        super().__init__(parent)
        self._title = title
        self._icon_name = icon_name
        self._dot_color = QColor("#1a7f4b")   # 0.0.40：默认正常=绿（老板令：红色不能随便用，全橙也不许）
        self._renderer = QSvgRenderer(
            _icon_svg(icon_name, "#1f7a4d", 16).encode())
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Preferred)   # 2026-12-13 老板口径：卡高贴内容，列尾留白统一吃
        self.setMinimumHeight(120)   # 兜底：任何压缩下至少「完整标题+一行内容」，滚动列兜超出
        self._acc = None   # FxAccordionSection（折叠面板），_glass_card 里挂
        # 2026-12-13 老板口径：卡外无描边/亮线/光晕，悬停不整体提亮——阴影与 hover 已移除

    def set_dot(self, state):
        """头部右侧状态点（0.0.40 老板令）：正常=绿 / 缺失=琥珀 / 出错=红 / 未知=灰。"""
        self._dot_color = {"ok": QColor("#1a7f4b"),
                           "warn": QColor("#d97706"),
                           "error": QColor("#dc2626"),
                           "unknown": QColor("#6b7280")}.get(state,
                                                            QColor("#1a7f4b"))
        self.update()

    def mousePressEvent(self, e):
        """表头按下=拖动排序候选（0.0.37）；位移 <8px 松手仍按折叠切换处理；
        点内容区不拦截。"""
        if (self._acc is not None and e.position().y() <= self._acc.header_h
                and e.button() == Qt.MouseButton.LeftButton
                and getattr(self, "_drag_cb", None) is not None):
            self._drag_cb(self, e)
            e.accept()
            return
        if self._acc is not None and e.position().y() <= self._acc.header_h:
            self._acc.toggle()
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if (getattr(self, "_drag_active", False)
                and getattr(self, "_drag_move_cb", None) is not None):
            self._drag_move_cb(self, e)
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if (getattr(self, "_drag_active", False)
                and getattr(self, "_drag_end_cb", None) is not None):
            self._drag_end_cb(self, e)
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def _place_hdr_btns(self):
        """卡头 ↑/↓ 按钮（0.0.37）贴右缘：随卡宽重排，不碰圆框/标题/点/箭头。"""
        for i, b in enumerate(getattr(self, "_hdr_btns", [])):
            b.move(self.width() - 118 + i * 24, 13)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_hdr_btns()

    def paintEvent(self, e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        path = squircle_path(w, h, inset=3)
        # 2026-12-13 老板口径（0.0.24）：左栏彻底去面——卡片不再有底色块，
        # 整片 #1b1e24，只留标题/圆框图标/状态点/文字/勾选框浮在上面
        p.fillPath(path, QColor("#1b1e24"))
        # 头部：正圆图标框 28 + 标题 + 右侧状态点
        cx, cy = 14 + 14, 14 + 14
        p.setBrush(QColor("#1b1e24"))   # 圆框内底=深一档（深色卡上清晰）
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.drawEllipse(QRectF(cx - 14, cy - 14, 28, 28))
        self._renderer.render(p, QRectF(cx - 8, cy - 8, 16, 16))
        p.setPen(QColor("#e5e7eb"))   # 深卡上标题浅字
        p.setFont(_ui_font(15, True))
        p.drawText(QRectF(cx + 22, 6, w - cx - 60, 20),
                   Qt.AlignmentFlag.AlignVCenter, self._title)
        p.setBrush(self._dot_color)
        p.setPen(QPen(self._dot_color.darker(120), 1))
        p.drawEllipse(QRectF(w - 30, 14, 10, 10))
        # 折叠箭头（0.0.25）：随折叠进度旋转（展开朝上/折叠朝下）
        if self._acc is not None:
            p.save()
            p.translate(w - 52, 18)
            p.rotate(self._acc.frac * 180.0)
            p.setPen(QPen(QColor("#a9b1c1"), 1.8))
            p.drawLine(-5, -2, 0, 3)
            p.drawLine(0, 3, 5, -2)
            p.restore()


class _SquircleCard(QFrame):
    """卡片容器：超椭圆+磨砂底（2026-12-13 老板口径：无描边无阴影无高光）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)

    def paintEvent(self, e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = squircle_path(self.width(), self.height(), inset=3)
        p.fillPath(path, QColor(255, 255, 255, 166))


class _SidebarHandle(QSplitterHandle):
    """左栏宽度把手：平时透明，悬停/拖动才出一条淡竖线；双击复位默认宽。
    记忆只在「真拖动松手」时落盘（初始化期的 splitterMoved 不写脏值）。"""

    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._pressed = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)   # 0.0.26 键盘可调
        self.setCursor(Qt.CursorShape.SizeHorCursor)   # 悬停不出线=没开它

    def mousePressEvent(self, e):
        self._pressed = True
        self.splitter()._dragging = True
        self.update()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self._pressed = False
        self.update()
        sp = self.splitter()
        sp._dragging = False
        if hasattr(sp, "persist_sidebar"):
            sp.persist_sidebar()

    def mouseDoubleClickEvent(self, e):
        """双击把手复位默认宽 320（0.0.26 口径：320 不是 300）。"""
        sp = self.splitter()
        sp.setSizes([320, max(100, sp.width() - 320 - sp.handleWidth())])
        if hasattr(sp, "persist_sidebar"):
            sp.persist_sidebar()
        e.accept()

    def keyPressEvent(self, e):
        """键盘调宽（规范标配）：←/→ ±8、Shift ±64、Home/End 两端、Enter/Space 复位。"""
        sp = self.splitter()
        step = 64 if (e.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 8
        mx = max(300, int(sp.width() - sp.handleWidth() - 560))
        cur = sp.sizes()[0] if sp.sizes() else 320
        k = e.key()
        if k == Qt.Key_Left:
            cur = max(300, cur - step)
        elif k == Qt.Key_Right:
            cur = min(mx, cur + step)
        elif k == Qt.Key_Home:
            cur = 300
        elif k == Qt.Key_End:
            cur = mx
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            cur = 320
        else:
            e.ignore()
            return
        sp.setSizes([cur, max(100, sp.width() - cur - sp.handleWidth())])
        if hasattr(sp, "persist_sidebar"):
            sp.persist_sidebar()
        e.accept()

    def paintEvent(self, e):
        if self.underMouse() or self._pressed:
            p = QPainter(self)
            p.fillRect(self.width() // 2 - 1, 0, 2, self.height(),
                       QColor(255, 255, 255, 89 if self._pressed else 46))


class _FxSplitter(QSplitter):
    """左栏/右区分栏：把手双击复位、窗口变宽时限左栏 ≤55%。"""

    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self._dragging = False

    def createHandle(self):
        return _SidebarHandle(self.orientation(), self)

    def persist_sidebar(self):
        sizes = self.sizes()
        if sizes and hasattr(self, "_cache_cb"):
            self._cache_cb(int(sizes[0]))

    def update_max(self, win_w):
        # 0.0.26 规范：最大=窗口宽−分隔条 6−右区最小可读 560（窗口变大自动放宽）
        max_w = max(300, int(win_w - self.handleWidth() - 560))
        # 0.0.53：左栏下限＝内容最小宽（不切字），但窗口窄于「内容下限＋右区
        # 最小」时按 0.0.27 老口径让位（老板设计最小窗 1200×800，此时下限
        # 恒成立；更窄属兼容模式，切字由省略号兜底，不堵死窗口）
        content_min = getattr(self, "_content_min", 300)
        floor = max(300, min(content_min, max_w))
        w0 = self.widget(0)
        w0.setMinimumWidth(floor)
        w0.setMaximumWidth(max_w)
        sizes = self.sizes()
        if sizes and sizes[0] > max_w:
            self.setSizes([max_w, max(100, self.width() - max_w
                                      - self.handleWidth())])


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
    QLabel {{ border: none; background: transparent; }}   /* 0.0.40：QLabel 是 QFrame 子类，会被上一条画出输入框式细边框——文字一律无边框（老板红线） */
    QPushButton {{ background: {t['card']}; color: {t['text']};
                   border: 1px solid {t['border']}; border-radius: 6px;
                   padding: 4px 12px; }}
    QPushButton:hover {{ background-color: rgba(255,255,255,0.06); }}
    QMenuBar {{ background: {t['bg']}; color: {t['text']}; }}
    QMenuBar::item {{ background: transparent; color: {t['text']}; padding: 4px 10px; }}
    QMenuBar::item:selected {{ background: {t['primary']}; }}
    QMenu {{ background: {t['card']}; color: {t['text']};
            border: 1px solid {t['border']}; }}
    QMenu::item:selected {{ background: {t['primary']}; color: #ffffff; }}
    QToolTip {{ background: {t['card']}; color: {t['text']};
               border: 1px solid {t['border']}; padding: 6px 8px;
               font-size: 12px; }}
    QMessageBox {{ background: {t['bg']}; color: {t['text']}; }}
    QMessageBox QLabel {{ color: {t['text']}; background: transparent; }}
    QMessageBox QPushButton {{ min-width: 88px; padding: 5px 14px; }}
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


class _BriefGenThread(QThread):
    """每日简报管线后台线程（0.0.63 形态 A）：跑完发 done(dict)，绝不抛出。"""
    done = Signal(dict)

    def __init__(self, mod, parent=None):
        super().__init__(parent)
        self._mod = mod

    def run(self):
        try:
            self.done.emit(self._mod.run())
        except Exception as e:
            self.done.emit({"status": "failed",
                            "error": "%s: %s" % (type(e).__name__,
                                                 str(e)[:120])})


class _TodayView(QWidget):
    """右区「今天」页（0.0.65 老板 1B）：打开/切到这页时经 _refresh_cb 拉新。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._refresh_cb = None
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(8)

        def _lb(txt="", color="#c9ced8", size=12, wrap=True):
            lb = QLabel(txt)
            lb.setWordWrap(wrap)
            lb.setStyleSheet("color:%s; font-size:%dpx; background:transparent;"
                             "border:none;" % (color, size))
            return lb

        self.date_lb = _lb("", "#e6e9ef", 20, wrap=False)
        v.addWidget(self.date_lb)
        self.wx_lb = _lb("", "#9aa7bd", 12)
        v.addWidget(self.wx_lb)

        def _head(txt):
            h = QLabel(txt)
            h.setProperty("xj3_single_line", True)
            h.setStyleSheet("color:#8f99a9; font-size:10px; letter-spacing:2px;"
                            "background:transparent;")
            return h

        v.addSpacing(6)
        v.addWidget(_head("今天到期"))
        self.due_body = _lb()
        v.addWidget(self.due_body)
        v.addSpacing(4)
        v.addWidget(_head("每日简报"))
        self.brief_body = _lb()
        v.addWidget(self.brief_body)
        v.addSpacing(4)
        v.addWidget(_head("系统状态"))
        self.sys_body = _lb(wrap=False)
        v.addWidget(self.sys_body)
        self.note_lb = QLabel("")
        self.note_lb.setWordWrap(True)
        self.note_lb.setStyleSheet("color:#d97706; font-size:10px;"
                                   "background:transparent;")
        self.note_lb.setVisible(False)
        v.addWidget(self.note_lb)
        v.addStretch(1)

    def showEvent(self, e):
        super().showEvent(e)
        if self._refresh_cb:
            self._refresh_cb(self)


from PySide6.QtWidgets import QTextBrowser


class _BriefView(QTextBrowser):
    """右区「简报」页（0.0.67 修：切到本页自动加载今日简报，
    不再只认左栏卡的「看全文」——老板实拍页签点进去是空白）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._load_cb = None

    def showEvent(self, e):
        super().showEvent(e)
        if self._load_cb:
            self._load_cb(self)


class _TtsGenThread(QThread):
    """0.0.51 edge-tts 在线生成 mp3（子线程跑 asyncio，20 秒超时不挂窗）。
    失败把原因原样上抛——上层弹「联网语音用不了（原因）」，不静默。"""
    done = Signal(int, bool, str)

    def __init__(self, text, voice, seq, parent=None):
        super().__init__(parent)
        self._text = text
        self._voice = voice
        self._seq = seq

    def run(self):
        out = os.path.join(os.path.dirname(CACHE_PATH), "tts_last.mp3")
        try:
            if os.environ.get("XJ3_QT_TTS_DOWN") == "1":   # 探针模拟断网钩子
                raise RuntimeError("模拟断网（XJ3_QT_TTS_DOWN=1）")
            import edge_tts

            async def _gen():
                await asyncio.wait_for(
                    edge_tts.Communicate(self._text, self._voice).save(out),
                    timeout=20)
            asyncio.run(_gen())
            size = os.path.getsize(out) if os.path.exists(out) else 0
            if size <= 0:
                raise RuntimeError("生成的音频文件为空")
            self.done.emit(self._seq, True, "%s|%d" % (out, size))
        except Exception as e:
            self.done.emit(self._seq, False,
                           "%s: %s" % (type(e).__name__, e))


class _MemCardPanel:
    """0.0.52 Q20 记忆卡适配器：给记忆三件套流程（清空/删除/启动）提供
    set_status / total_count / refresh_first_page 出口。
    0.0.57（老板实测反馈）：流程文案改走 toast——记忆卡标签只由
    _mem_card_refresh 写正常三态（条数/状态/最近条），取消/成功等
    过程与结果文案不再顶掉三态内容。"""

    def __init__(self, win):
        self._win = win

    def set_status(self, text):
        self._win._toasts.push(str(text))

    def total_count(self):
        return getattr(self._win, "_mem_total", None)

    def refresh_first_page(self):
        self._win._mem_card_refresh()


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
        self.setMinimumSize(980, 680)   # 0.0.26：老板令放宽缩放范围（原 1150×820 太紧）
        _box = self._cache.get("win_box_v2")
        # 0.0.42：最小化时 x()/y() 会读到 (-32000,-32000)（Windows 最小化停靠
        # 位），存进去后下次启动 move 到屏幕外＝「看不见窗口」。坐标离谱
        # （<-10000）一律按坏值丢弃走默认位（fx50 毒值复现实验钉死）。
        if isinstance(_box, list) and len(_box) == 4 \
                and int(_box[2]) >= 980 and int(_box[3]) >= 680 \
                and int(_box[0]) > -10000 and int(_box[1]) > -10000:
            self.move(int(_box[0]), int(_box[1]))
            self.resize(QSize(int(_box[2]), int(_box[3])))
        else:
            self.resize(QSize(1200, 860))   # 0.0.43：默认高 860（912 可用高－标题栏余量才放得下底栏）
        # 0.0.45 根因修复（实抓数字钉死）：客户区 866 落在可用区内，但
        # frameGeometry（含标题栏 30+边框）底缘 940 超出可用底 911 共 29px
        # ——move() 定位的是框架，客户区夹住了框架底照样超。夹持一律按
        # frameGeometry 的溢出量反向移动；高度上限也按框架扣标题栏。
        try:
            _av = QGuiApplication.primaryScreen().availableGeometry()
            _max_h = _av.height() - 50   # 标题栏 ~30 + 下边框，框架含在内
            if self.height() > _max_h:
                self.resize(QSize(self.width(), int(_max_h)))
            _fg = self.frameGeometry()
            _over_b = _fg.bottom() - _av.bottom()
            _over_r = _fg.right() - _av.right()
            _over_t = _av.top() - _fg.top()
            if _over_b > 0 or _over_r > 0 or _over_t > 0:
                self.move(_fg.x() - max(0, _over_r),
                          _fg.y() - max(0, _over_b))
        except Exception:
            pass   # 屏幕探测失败不拦启动
        self.setObjectName("MainWindow")

        self._apply_theme(self.theme_name)
        try:   # 临时诊断（0.0.16 查左栏/ChatPage 状态异常），收口后删
            self._build_pages(mode)     # 2026-12-13 老板令「左窄右宽」：左导航+右整页（dock 体系退役）
        except Exception:
            import traceback
            traceback.print_exc()
            raise
        self._build_menu()
        self.refresh_all()   # 2026-12-13 重排时丢失的调用恢复：面板真数据+窗口最小高收紧
        # ---- 0.0.59（老板拍板「甲」）：全局命令面板 Ctrl+P ＋ 多套工作区 ----
        self._palette = CommandPalette(self, self._palette_commands)
        self._palette_sc = QShortcut(QKeySequence("Ctrl+P"), self,
                                     activated=self._palette.open)
        self._ws_ensure_current()
        # （版本行已改自定义底栏进 central 布局——QStatusBar 在窗口小于中央最小高时
        #   会被挤出窗外恒差 23px，自定义底行由布局保证可见；见 _build_pages 尾部）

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

        # 0.0.65：轻桌宠（甲案）——默认显示右下角；托盘可开关；数据回调解耦
        self._pet = None
        if not os.environ.get("XJ3_QT_OFFSCREEN") == "1":
            try:
                import desk_pet
                self._pet = desk_pet.DeskPet(
                    on_open=self._pet_open_main,
                    get_status=self._pet_status,
                    on_move=self._pet_save_pos,
                    get_billing=self._pet_billing,
                    on_warn_settings=self._pet_warn_settings,
                    cache=self._cache)
                self._pet.show()
            except Exception as _pe:
                self._pet = None
                print("[desk_pet] 初始化失败：%r" % (_pe,))

        # ---- 0.0.74 DeepSeek 余额 60 秒自动刷新（离屏不拉网）----
        if not os.environ.get("XJ3_QT_OFFSCREEN") == "1":
            self._billing_timer = QTimer(self)
            self._billing_timer.timeout.connect(self._billing_refresh_async)
            self._billing_timer.start(60000)
            QTimer.singleShot(2500, self._billing_refresh_async)

        # ---- 0.0.79 主动感知内核（离屏跳过；cfg 从 ui_cache proactive_cfg）----
        if not os.environ.get("XJ3_QT_OFFSCREEN") == "1":
            self._pk = proactive_kernel.ProactiveKernel(
                cfg=self._cache.get("proactive_cfg"),
                notify_fn=lambda imp, txt: self._pet_notify(
                    "celebrate" if imp != "紧急" else "error", txt),
                log_path=os.path.join(
                    os.environ.get("LOCALAPPDATA") or "",
                    "小橘3号", "proactive_events.jsonl"))
            self._sys_check_count = 0

        # ---- 0.0.80 稳定性内核（离屏跳过）----
        if not os.environ.get("XJ3_QT_OFFSCREEN") == "1":
            self._svc = service_kernel.ServiceKernel(
                auto_start=bool(self._cache.get("svc_auto_start", True)),
                log_path=os.path.join(
                    os.environ.get("LOCALAPPDATA") or "",
                    "小橘3号", "service_health.log"))
            self._svc_timer = QTimer(self)
            self._svc_timer.timeout.connect(lambda: self._svc.ensure_all())
            self._svc_timer.start(60 * 1000)

            # ---- 0.0.81 EvoFlow③：启动 3 秒后检查服务就绪 → toast 提示 ----
            # 0.0.83：check_all() 返回 {name:{'ok','detail'}}，按 v['ok'] 判断
            # （前版把 dict 当 bool 恒真全显 ✓）；仅 kb 未起才追加托盘提示
            def _startup_readiness():
                try:
                    self._toasts.push(
                        _startup_readiness_text(self._svc.check_all()))
                except Exception:
                    pass
            QTimer.singleShot(3000, _startup_readiness)

        # ---- 0.0.78 记忆批量直灌：每 30 分钟检查一次（水位幂等，一天一次）----
        # 0.0.83：删掉半成品会话留下的整段重复（同一 30 分钟定时器建了两个）
        if not os.environ.get("XJ3_QT_OFFSCREEN") == "1":
            try:
                self._chat_page._mem_daily_tick()   # 开机即查一次
            except Exception:
                pass
            self._mem_daily_timer = QTimer(self)
            self._mem_daily_timer.timeout.connect(
                lambda: self._chat_page._mem_daily_tick())
            self._mem_daily_timer.start(30 * 60 * 1000)

        # 2026-12-13 老板令根治「窗口被布局记忆压小」：不再恢复/保存 win_geometry_hex
        # （ui_cache 里旧几何 837 高曾被还原导致内容被裁——0.0.17 起窗口几何=固定设计值）
        self.show_elapsed_ms = (time.perf_counter() - self._t_ui0) * 1000.0

    # ---------- 主题 ----------
    def _apply_theme(self, name):
        t = THEMES.get(name, THEMES["dark"])
        self.theme_name = "light" if name == "light" else "dark"
        QApplication.instance().setStyleSheet(theme_stylesheet(t))
        # 0.0.62：输入框占位字（placeholder）的颜色走 palette 的
        # PlaceholderText 角色（QSS 管不到它）——随主题的 text_hint 提亮
        from PySide6.QtGui import QPalette
        pal = QApplication.instance().palette()
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(t["text_hint"]))
        QApplication.instance().setPalette(pal)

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
        # 2026-12-13 老板令「左窄右宽」：视图菜单=左栏滚到对应卡片（dock 开关退役）
        page_map = [("duty", 1), ("todo", 1), ("status", 3),
                    ("memory", 2), ("pool", 4), ("settings", 5)]
        for (key, _t, _w), _pg in zip(DOCKS, page_map):
            act = QAction({"duty": "今日履职（在待办卡）"}.get(key, _t), self)
            act.triggered.connect(lambda _c=False, k=key: self._scroll_to_card(k))
            m_view.addAction(act)
        m_theme = m_view.addMenu("主题")
        for name, label in (("dark", "深色（现在用）"), ("light", "蓝白")):
            act = QAction(label, self)
            act.triggered.connect(lambda _checked=False, n=name: self._switch_theme(n))
            m_theme.addAction(act)
        act_reset = QAction("回到顶部", self)
        # 0.0.52 Q19：真回顶（原先接 _scroll_to_card("duty") 只到待办卡，
        # 名实不符——菜单写「回到顶部」就滚到 0）
        act_reset.triggered.connect(
            lambda: self._left_scroll.verticalScrollBar().setValue(0))
        m_view.addAction(act_reset)
        # 0.0.59（老板「甲」之二）：多套工作区——保存/切换/回到当前
        m_ws = m_view.addMenu("工作区")
        act_ws_save = QAction("保存当前布局为…", self)
        act_ws_save.triggered.connect(self._ws_save_dialog)
        m_ws.addAction(act_ws_save)
        m_ws.addSeparator()
        act_ws_back = QAction("切回「当前」", self)
        act_ws_back.triggered.connect(lambda: self._ws_switch("当前"))
        m_ws.addAction(act_ws_back)
        m_ws.aboutToShow.connect(lambda: self._ws_menu_refresh(m_ws))
        self._ws_menu = m_ws
        self._ws_menu_refresh(m_ws)   # 首次打开前也填充已存方案

        m_so = mb.addMenu("自主边界(&B)")
        act_so = QAction("小橘能自己干什么（自主边界）", self)
        act_so.triggered.connect(lambda: self._show_standing_orders())
        m_so.addAction(act_so)
        # 0.0.28：总览收进子菜单（安全三角保护场景）；入口仍一键可达
        m_panels = m_so.addMenu("总览面板")
        act_ov = QAction("小橘能自己干什么 · 总览", self)
        act_ov.triggered.connect(lambda: self._show_overview())
        m_panels.addAction(act_ov)

        m_help = mb.addMenu("帮助(&H)")
        m_help.addAction("关于（占位）")

        # 0.0.28 安全三角：两组「父菜单→子菜单」挂保护区（防斜移手抖误关）
        self._menu_view = m_view
        self._menu_theme = m_theme
        self._menu_so = m_so
        self._menu_panels = m_panels
        self._safe_watchers = [
            SafeTriangleWatcher(m_view, m_theme, m_theme.menuAction(), self),
            SafeTriangleWatcher(m_so, m_panels, m_panels.menuAction(), self),
        ]

    def _ws_menu_refresh(self, m_ws):
        """0.0.59：打开「工作区」菜单时重建已存方案列表（保存/切回两固定项保留）。"""
        saved = [a for a in m_ws.actions()
                 if a.text() and a.text().startswith("切换到「")]
        for a in saved:
            m_ws.removeAction(a)
        for name in sorted(self._ws_names()):
            if name == "当前":
                continue
            a = QAction("切换到「%s」" % name, self)
            a.triggered.connect(lambda _c=False, n=name: self._ws_switch(n))
            m_ws.addAction(a)

    # ---------- 总览面板（2026-12-13：非模态独立窗口，懒 import 保 0.5s 出窗） ----------
    def _show_overview(self):
        """打开「小橘能自己干什么 · 总览」面板（非模态；重复点=把已有窗口提到前台）。"""
        try:
            import overview_panel as _ov
        except Exception as e:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "总览面板",
                                "面板加载失败：%s" % e)
            return
        win = getattr(self, "_overview_win", None)
        if win is None:
            win = _ov.OverviewPanel()
            self._overview_win = win   # 挂在 self 上防垃圾回收
        win.show()
        win.raise_()
        win.activateWindow()

    def _show_settings(self):
        """0.0.52 Q19：视图菜单「设置」目标——设置面板装进非模态窗
        （面板自带主题切换/服务自检/手机配对码/等级，dock 退役后首次重新可达）。"""
        win = getattr(self, "_settings_win", None)
        if win is None:
            from PySide6.QtWidgets import QDialog, QVBoxLayout
            import settings_panel as _sp
            dlg = QDialog(self)
            dlg.setWindowTitle("设置")
            dlg.setMinimumWidth(420)
            v = QVBoxLayout(dlg)
            v.setContentsMargins(8, 8, 8, 8)
            panel = _sp.SettingsPanel(self)
            v.addWidget(panel)
            win = dlg
            self._settings_win = win   # 保活＋重复点=提到前台
        win.show()
        win.raise_()
        win.activateWindow()

    # ---------- 0.0.52 Q19：视图菜单滚到对应卡片（dock 退役后方法缺失补回） ----------
    _MENU_CARD_MAP = {"duty": "c2", "todo": "c2", "status": "c4",
                      "memory": "c8", "pool": "c3"}

    def _scroll_to_card(self, key):
        """视图菜单 → 左栏滚到对应卡片（duty/todo→待办、status→系统状态、
        memory→记忆、pool→设备全景含算力池哨兵、settings→设置窗）。"""
        if key == "settings":
            self._show_settings()
            return
        ckey = self._MENU_CARD_MAP.get(key)
        card = self._cards.get(ckey) if ckey else None
        scroll = getattr(self, "_left_scroll", None)
        if card is None or scroll is None:
            return
        wrap = scroll.widget()
        y = card.mapTo(wrap, QPoint(0, 0)).y()   # 已含拖拽排序后的真实位置
        scroll.verticalScrollBar().setValue(max(0, y - 12))
        card.update()   # 0.0.39 同款：滚动后强制重绘防残影

    def _scroll_to_card_key(self, ckey):
        """0.0.59 命令面板用：直接按卡片键（c1..c8）滚到对应卡。"""
        card = self._cards.get(ckey)
        scroll = getattr(self, "_left_scroll", None)
        if card is None or scroll is None:
            return
        wrap = scroll.widget()
        y = card.mapTo(wrap, QPoint(0, 0)).y()
        scroll.verticalScrollBar().setValue(max(0, y - 12))
        card.update()

    # ---------- 0.0.59 命令面板命令源（每次打开重建，拿最新状态） ----------
    def _palette_commands(self):
        cmds = []
        card_names = {"c1": "快捷指令", "c2": "待办", "c3": "设备全景",
                      "c4": "系统状态", "c5": "MESH 调度", "c6": "天气",
                      "c7": "回收站", "c8": "记忆", "c9": "每日简报"}
        for ck, cn in card_names.items():
            cmds.append(("跳转到卡片：%s" % cn,
                         lambda ck=ck: self._scroll_to_card_key(ck)))
        for i, tname in enumerate(("对话", "待办", "状态", "简报", "今天")):
            cmds.append(("切换右区页签：%s" % tname,
                         lambda i=i: self._gooey.setCurrent(i)))
        cmds.append(("打开设置", self._show_settings))
        cmds.append(("回到顶部", lambda: self._left_scroll.verticalScrollBar()
                     .setValue(0)))
        cmds.append(("切换音色（打开音色菜单）", self._tts_open_menu))
        cmds.append(("朗读最后一条 AI 回复", self._tts_speak_last))
        cmds.append(("工作区：保存当前布局为…", self._ws_save_dialog))
        for name in self._ws_names():
            cmds.append(("工作区：切换到「%s」" % name,
                         lambda name=name: self._ws_switch(name)))
        return cmds

    # ---------- 0.0.59 多套工作区切换（老板「甲」之二） ----------
    def _ws_store(self):
        return self._cache.setdefault("workspaces_v1", {})

    def _ws_names(self):
        return sorted(self._ws_store().keys())

    def _ws_snapshot(self):
        """当前布局快照：左栏宽 / 卡片顺序（读真实控件顺序，非缓存——
        拖拽/程序化重排都以布局为准）/ 右区页签。"""
        order = []
        if getattr(self, "_cards", None):
            any_card = next(iter(self._cards.values()))
            lay = (any_card.parentWidget().layout()
                   if any_card.parentWidget() else None)
            if lay is not None:
                for i in range(lay.count()):
                    w = lay.itemAt(i).widget()
                    k = getattr(w, "_card_key", None)
                    if k:
                        order.append(k)
        base = self._merged_card_order()
        order += [k for k in base if k not in order]
        return {"sidebar_w_v2": int(self._left_split.sizes()[0]),
                "card_order_v2": order,
                "right_tab": int(self._right_stack.currentIndex())}

    def _ws_ensure_current(self):
        """启动时保证有「当前」一套（首次创建＝老板现有布局；已有则不动，
        避免开机覆盖）。只在用户主动切换时才刷新「当前」内容。"""
        ws = self._ws_store()
        if "当前" not in ws:
            ws["当前"] = self._ws_snapshot()
            save_cache(self._cache)

    def _ws_save(self, name):
        name = (str(name or "").strip()
                or ("方案 %d" % (len(self._ws_store()) + 1)))
        self._ws_store()[name] = self._ws_snapshot()
        save_cache(self._cache)
        self._toasts.push("工作区「%s」已保存（左栏宽/卡片顺序/右区页签）"
                          % name)
        return name

    def _ws_save_dialog(self):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "保存工作区",
                                        "给当前布局起个名字：", text="专注")
        if not ok:
            return
        self._ws_save(name)

    def _ws_switch(self, name):
        ws = self._ws_store()
        data = ws.get(str(name))
        if not isinstance(data, dict):
            self._toasts.push("工作区「%s」不存在" % name)
            return
        ws["当前"] = self._ws_snapshot()   # 切走前，把现有布局存回「当前」
        save_cache(self._cache)
        sw = int(data.get("sidebar_w_v2") or 300)
        sw = max(300, min(sw, max(300, int(self.width() * 0.55))))
        self._left_split.setSizes(
            [sw, max(100, self.width() - sw - self._left_split.handleWidth())])
        order = data.get("card_order_v2")
        if isinstance(order, list) and order:
            self._cache["card_order_v2"] = list(order)
            self._apply_card_order(list(order))
        tab = data.get("right_tab")
        if isinstance(tab, int) and 0 <= tab <= 4:
            self._gooey.setCurrent(tab)
        self._cache["sidebar_w_v2"] = sw
        save_cache(self._cache)
        self._toasts.push("已切换到工作区「%s」（左栏 %dpx）" % (name, sw))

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
                pack.setStyleSheet("color:#98a2b3; font-size:12px;")
                lay.addWidget(pack)
                meta = QLabel("元规则 9：老板当场口头令可放行「必问」，压不过禁止类；"
                              "元规则 10：未列入法条的动作一律必问"
                              "（无对应法条，按保守处理）。")
                meta.setWordWrap(True)
                meta.setStyleSheet("color:#98a2b3; font-size:12px;")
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
        foot.setStyleSheet("color:#98a2b3; font-size:12px;")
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
        idl.setStyleSheet("color:#98a2b3; font-family:Consolas,monospace;")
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
                self._bottom_msg("改档位没成功：%s" % msg)
            _apply_checked()

        if not locked:
            btns["允许"].clicked.connect(lambda _c=False: _on_tier(True, "允许"))
            btns["必问"].clicked.connect(lambda _c=False: _on_tier(True, "必问"))
        else:
            row.setToolTip("禁止类须老板手动改文件（元规 9）")
        return row

    # ---------- 主界面外壳（2026-12-13 老板令「左窄右宽」） ----------
    # 深色毛玻璃导航卡（2026-12-13 明日方舟参考+老板拍「乙」）——类定义放在
    # _build_pages 前由本脚本插入到 _GlassCard 类之前，见第二段替换。
    # ---------------- 0.0.39 左栏行删除 / 拖到右侧开详情 ----------------
    def _on_left_row_delete(self, tid):
        """左栏行删除：走回收站流程；确认成功才把行从卡里摘掉＋刷新标题计数。"""
        import data_sources as ds
        self._handle_todo_delete(int(tid))
        lst, _t = ds.todo_recycle_list(8)
        if not any(x["id"] == int(tid) for x in lst):
            return   # 弹窗里点了取消：行留在原处
        card = self._cards.get("c2")
        for w in card.findChildren(QWidget):
            if getattr(w, "_todo_tid", None) == int(tid) \
                    and not isinstance(w, type(None)):
                w.setVisible(False)
                lay = w.parentWidget().layout() if w.parentWidget() else None
                if lay is not None:
                    lay.removeWidget(w)
                break
        try:
            pending = ds.todos_source().get("pending")
            if card is not None and pending is not None:
                card._title = "待办 (%d)" % pending
                card.update()
        except Exception:
            pass
        self._recycle_refresh()

    def _start_row_drag(self, rw, tid):
        """按住左栏待办行拖动：半透明影像跟随，落到右面板＝打开详情。"""
        pm = rw.grab()
        ghost = QPixmap(pm.size())
        ghost.fill(Qt.transparent)
        pt = QPainter(ghost)
        pt.setOpacity(0.55)
        pt.drawPixmap(0, 0, pm)
        pt.end()
        drag = QDrag(rw)
        mime = QMimeData()
        mime.setData("application/x-xj3-todo", str(int(tid)).encode())
        drag.setMimeData(mime)
        drag.setPixmap(ghost)
        drag.setHotSpot(QPoint(pm.width() // 2, 10))
        drag.exec(Qt.MoveAction)

    def _drop_hint(self, on):
        """右面板拖放提示区（1px 细边框浅底，不发光）。"""
        hint = getattr(self, "_drop_hint_w", None)
        if hint is None and on:
            panel = self._right_panel
            hint = QLabel("松手查看详情", panel)
            hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hint.setStyleSheet(
                "color:#c9ced8; font-size:14px;"
                "background:rgba(255,255,255,0.05);"
                "border:1px solid rgba(255,255,255,0.22);"
                "border-radius:12px;")
            self._drop_hint_w = hint
        if hint is None:
            return
        if on:
            panel = self._right_panel
            hint.setGeometry(20, 20, max(120, panel.width() - 40),
                             max(80, panel.height() - 40))
            hint.show()
            hint.raise_()
        else:
            hint.hide()

    def _build_todo_detail(self):
        """待办详情页：全字段人话展示＋返回列表＋删除（走回收站）。"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(10)
        back = QPushButton("← 返回列表")
        back.setFixedHeight(30)
        back.setFixedWidth(120)
        back.setCursor(Qt.CursorShape.PointingHandCursor)
        back.setStyleSheet(
            "QPushButton { background:rgba(255,255,255,0.08); border:none;"
            " border-radius:8px; color:#c9ced8; font-size:12px; }"
            "QPushButton:hover { background:rgba(255,255,255,0.14); }")
        back.clicked.connect(lambda: self._right_stack.setCurrentIndex(1))
        v.addWidget(back, 0, Qt.AlignmentFlag.AlignLeft)
        self._td_title = QLabel("")
        self._td_title.setWordWrap(True)
        self._td_title.setStyleSheet(
            "color:#e5e7eb; font-size:16px; font-weight:bold;"
            "background:transparent;")
        v.addWidget(self._td_title)
        self._td_meta = QLabel("")
        self._td_meta.setStyleSheet("color:#a9b1c1; font-size:11px;"
                                    "background:transparent;")
        v.addWidget(self._td_meta)
        self._td_note = QLabel("")
        self._td_note.setWordWrap(True)
        self._td_note.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self._td_note.setStyleSheet("color:#c9ced8; font-size:13px;"
                                    "background:transparent;")
        v.addWidget(self._td_note)
        self._td_src = QLabel("")
        self._td_src.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self._td_src.setStyleSheet("color:#98a2b3; font-size:11px;"
                                   "background:transparent;")
        v.addWidget(self._td_src)
        v.addStretch(1)
        delb = QPushButton("移入回收站")
        delb.setFixedHeight(30)
        delb.setFixedWidth(120)
        delb.setCursor(Qt.CursorShape.PointingHandCursor)
        delb.setStyleSheet(
            "QPushButton { background:rgba(255,255,255,0.08); border:none;"
            " border-radius:8px; color:#c9ced8; font-size:12px; }"
            "QPushButton:hover { background:rgba(255,255,255,0.16); }")
        delb.clicked.connect(lambda: self._handle_todo_delete(
            getattr(self, "_td_tid", 0)))
        v.addWidget(delb, 0, Qt.AlignmentFlag.AlignLeft)
        return w

    def _todo_show_detail(self, tid):
        """打开某条待办详情：真查库全字段，切到待办页签上的详情视图。"""
        import data_sources as ds
        try:
            conn = ds._todos_rw()
            r = conn.execute(
                "SELECT id, content, priority, status, created_at, note,"
                " source_url FROM todos WHERE id=?", (int(tid),)).fetchone()
            conn.close()
        except Exception as e:
            self._toasts.push("详情拿不到：%r" % e)
            return
        if r is None:
            self._toasts.push("找不到 #%s" % tid)
            return
        tid_i, content, pri, status, created, note, src_url = r
        self._td_tid = int(tid_i)
        grp = pri if pri in ("P0", "P1", "P2", "P3") else "其他"
        self._td_title.setText(str(content) or "（空）")
        self._td_meta.setText("#%d · 优先级 %s · 状态 %s · 创建 %s · 分组 %s"
                              % (tid_i, pri or "-", status or "-",
                                 created or "-", grp))
        self._td_note.setText(str(note) if note else "（无备注）")
        self._td_note.setVisible(bool(note))
        self._td_src.setText("来源：%s" % src_url if src_url else "")
        self._td_src.setVisible(bool(src_url))
        self._gooey.setCurrent(1, animate=False)   # 自动切到「待办」页签
        self._right_stack.setCurrentWidget(self._todo_detail)

    def eventFilter(self, obj, ev):
        """0.0.39：左栏待办行（悬停显删除／按住拖到右侧）＋右面板拖放接收。
        0.0.67：行宽变化时按可用宽动态省略（300 窄栏不裁字）。"""
        t = ev.type()
        if getattr(obj, "_todo_tid", None) is not None:
            if t == QEvent.Type.Resize and getattr(obj, "_full", None):
                lb2 = getattr(obj, "_lb", None)
                if lb2 is not None:
                    from PySide6.QtGui import QFontMetrics
                    fm = QFontMetrics(lb2.font())
                    avail = max(60, obj.width() - 150)
                    lb2.setText(fm.elidedText(obj._full,
                                              Qt.TextElideMode.ElideRight,
                                              avail))
            if t == QEvent.Type.Enter and getattr(obj, "_del_btn", None) \
                    is not None:
                obj._del_btn.setVisible(True)
            elif t == QEvent.Type.Leave and getattr(obj, "_del_btn", None) \
                    is not None:
                obj._del_btn.setVisible(False)
            elif t == QEvent.Type.MouseButtonPress \
                    and ev.button() == Qt.MouseButton.LeftButton:
                self._row_press = {"tid": obj._todo_tid,
                                   "g": ev.globalPosition().toPoint()}
            elif t == QEvent.Type.MouseMove:
                p = getattr(self, "_row_press", None)
                if p and p.get("tid") == obj._todo_tid:
                    if (ev.globalPosition().toPoint()
                            - p["g"]).manhattanLength() > 12:
                        self._row_press = None
                        self._start_row_drag(obj, p["tid"])
            elif t == QEvent.Type.MouseButtonRelease:
                self._row_press = None
        if obj is getattr(self, "_right_panel", None):
            if t == QEvent.Type.DragEnter:
                if ev.mimeData().hasFormat("application/x-xj3-todo"):
                    ev.acceptProposedAction()
                    self._drop_hint(True)
                    return True
            elif t == QEvent.Type.DragMove:
                if ev.mimeData().hasFormat("application/x-xj3-todo"):
                    ev.acceptProposedAction()
                    return True
            elif t == QEvent.Type.DragLeave:
                self._drop_hint(False)
            elif t == QEvent.Type.Drop:
                self._drop_hint(False)
                if ev.mimeData().hasFormat("application/x-xj3-todo"):
                    try:
                        tid = int(bytes(
                            ev.mimeData().data(
                                "application/x-xj3-todo")).decode() or 0)
                    except Exception:
                        tid = 0
                    ev.acceptProposedAction()
                    if tid:
                        self._todo_show_detail(tid)
                    return True
        return super().eventFilter(obj, ev)

    # ---------------- 0.0.37 卡片拖拽排序 + 回收站卡刷新 ----------------
    def _merged_card_order(self):
        """缓存顺序 ∪ 当前卡集合：缓存里没有的新卡（如 c7）并入队尾。"""
        base = ["c1", "c2", "c3", "c4", "c5", "c6", "c7", "c8", "c9"]
        o = [k for k in (self._cache.get("card_order_v2") or []) if k in base]
        o += [k for k in base if k not in o]
        return o

    def _apply_card_order(self, order):
        """按顺序重排左栏（复用卡自身的父布局，_build_pages 内外都能调）。"""
        if not getattr(self, "_cards", None):
            return
        any_card = next(iter(self._cards.values()))
        lay = (any_card.parentWidget().layout()
               if any_card.parentWidget() else None)
        if lay is None:
            return
        ws = {k: self._cards[k] for k in order if k in self._cards}
        for k in order:
            if k in ws:
                lay.removeWidget(ws[k])
        for k in order:
            if k in ws:
                lay.addWidget(ws[k])

    def _card_drag_press(self, card, e):
        self._drag = {"card": card, "start": e.globalPosition().toPoint(),
                      "started": False, "target": None, "line": None}
        card._drag_active = True
        card.setCursor(Qt.CursorShape.ClosedHandCursor)

    def _card_drag_move(self, card, e):
        d = getattr(self, "_drag", None)
        if not d or d.get("card") is not card:
            return
        g = e.globalPosition().toPoint()
        if not d["started"]:
            if (g - d["start"]).manhattanLength() < 8:
                return
            d["started"] = True
            if os.environ.get("XJ3_FX_QUIET") != "1":
                eff = QGraphicsOpacityEffect(card)   # 被拖卡半透明跟随
                eff.setOpacity(0.45)
                card.setGraphicsEffect(eff)
                line = QWidget(card.parentWidget())   # 1px 插入提示线（不发光）
                line.setFixedHeight(1)
                line.setStyleSheet("background:rgba(200,206,216,120);"
                                   "border:none;")
                line.raise_()
                line.show()
                d["line"] = line
        order = self._merged_card_order()
        others = [k for k in order if k != card._card_key
                  and k in self._cards]
        if not others:
            d["target"] = None
            return
        yy = card.parentWidget().mapFromGlobal(g).y()
        idx = 0
        for k in others:
            r = self._cards[k].geometry()
            if yy > r.y() + r.height() / 2:
                idx += 1
        d["target"] = idx
        line = d.get("line")
        if line is None:
            return
        if idx == 0:
            line_y = self._cards[others[0]].geometry().y()
        elif idx >= len(others):
            last = self._cards[others[-1]].geometry()
            line_y = last.y() + last.height()
        else:
            prev = self._cards[others[idx - 1]].geometry()
            line_y = prev.y() + prev.height()
        line.setGeometry(6, line_y,
                         max(40, card.parentWidget().width() - 12), 1)
        line.raise_()
        line.show()

    def _card_drag_end(self, card, e):
        d = getattr(self, "_drag", None)
        if not d or d.get("card") is not card:
            return
        card._drag_active = False
        card.setCursor(Qt.CursorShape.ArrowCursor)
        card.setGraphicsEffect(None)
        line = d.get("line")
        if line is not None:
            line.hide()
            line.deleteLater()
        started, target = d["started"], d["target"]
        self._drag = None
        if not started:
            card._acc.toggle()   # 位移 <8px＝当点击折叠处理（0.0.25 手感不变）
            return
        if target is None:
            return
        order = self._merged_card_order()
        others = [k for k in order if k != card._card_key]
        new_order = others[:target] + [card._card_key] + others[target:]
        if new_order != order:
            self._cache["card_order_v2"] = new_order
            save_cache(self._cache)
            self._apply_card_order(new_order)
            self._toasts.push("卡片「%s」已移到第 %d 位（重启保持）"
                              % (card._title, target + 1))

    def _recycle_refresh(self):
        """回收站卡就地刷新（8 行槽位复用，不重排布局）。"""
        import data_sources as ds
        rows, total = ds.todo_recycle_list(8)
        for i, (w, lb, _btn) in enumerate(getattr(self, "_recycle_slots", [])):
            if i < len(rows):
                it = rows[i]
                lb.setText("#%d %s · 还剩 %d 天"
                           % (it["id"], it["title"], it["remain_days"]))
                w.setVisible(True)
            else:
                w.setVisible(False)
        empty = getattr(self, "_recycle_empty", None)
        if empty is not None:
            empty.setVisible(len(rows) == 0)
        head = getattr(self, "_recycle_total_lbl", None)
        if head is not None:
            head.setText("已软删 %d 条（每条各 30 天倒计时，到期真删）" % total)

    def _on_recycle_slot(self, idx):
        import data_sources as ds
        rows, _total = ds.todo_recycle_list(8)
        if idx >= len(rows):
            return
        self._on_recycle_restore(rows[idx]["id"])

    def _on_recycle_restore(self, tid):
        import data_sources as ds
        r = ds.todo_restore_from_recycle(int(tid))
        if r.get("ok"):
            row = self._todo_rows_by_id.get(int(tid))
            if row is not None and row._view_idx is not None:
                self._todo_grouped.insert_row(row, row._view_idx)
            self._toasts.push("已从回收站恢复 #%d（倒计时取消）" % int(tid))
            self._recycle_refresh()
        else:
            self._toasts.push("恢复失败：" + r.get("error", "未知"))

    # ---------------- 0.0.36 天气城市切换 + MESH 真派发 ----------------
    def _wx_apply(self, city, result=None):
        """天气卡就地刷新（0.0.63 乙案：大温度＋今日H/L → 体感/湿度/风指标条
        → 五天高低温两行堆叠；头部城市＋来源并一行）。"""
        w = getattr(self, "_wx_w", None)
        if not w:
            return result
        if result is None:
            import data_sources as ds
            result = ds.weather_source(city)
        r = result
        city = r.get("city") or city
        _mode = getattr(self, "_wx_mode", "") or \
            self._cache.get("weather_mode", "")
        mode_txt = "自动定位" if _mode == "auto" else "手动"
        w["note"].setVisible(False)
        ok = bool(r.get("ok"))
        for k in ("temp_row", "desc", "stats_row", "sep", "fc"):
            w[k].setVisible(ok)
        w["err"].setVisible(not ok)
        w["retry"].setVisible(not ok)
        if ok:
            # 0.0.65 乙案：城市在按钮、来源+模式在右——同一行一眼见城市（45a8 不破）
            city = r.get("city") or city
            w["city"].setText("📍 %s ▾" % city)
            # 0.0.74：数据源标识中文化（只动展示层；映射未列出的原样）
            _src_cn = {"qweather": "和风天气", "open-meteo": "开放气象源",
                       "wttr": "备用气象源"}.get(str(r.get("source", "?")),
                                                 str(r.get("source", "?")))
            w["src"].setText("%s · %s" % (_src_cn, mode_txt))
            self._wx_last = r   # 0.0.65：今天页复用最近一次天气结果（不额外联网）
            # 0.0.49 老板令取证：实际渲染的数据源行原文落盘（每次覆盖，
            # 无窗口纯文件写；老板肉眼所见＝这行原文）
            try:
                _scratch = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    ".scratch")
                os.makedirs(_scratch, exist_ok=True)
                with open(os.path.join(_scratch, "wx_src_line.txt"),
                          "w", encoding="utf-8") as _f:
                    _f.write("%s | 城市=%s | 模式=%s | 行=%s\n"
                             % (time.strftime("%H:%M:%S"), city,
                                _mode or "默认", w["src"].text()))
            except Exception:
                pass
            try:
                big_t = "%d°" % int(round(float(r.get("temp"))))
            except Exception:
                big_t = "%s°" % r.get("temp", "?")
            w["big"].setText(big_t)
            w["big_icon"].setPixmap(_wx_icon_pm(r.get("desc", ""), 44))
            # 今日 H/L（days[0]）并入天气词行；全取整——窄列不再被换行
            days = r.get("days") or []
            d0 = days[0] if days else {}
            try:
                h0 = "%d°" % int(round(float(d0.get("max"))))
            except Exception:
                h0 = "--"
            try:
                l0 = "%d°" % int(round(float(d0.get("min"))))
            except Exception:
                l0 = "--"
            w["desc"].setText(
                '<span>%s</span> · <span style="color:#9aa7bd;">最高 %s ／ 最低 %s</span>'
                % (str(r.get("desc", "")).strip() or "--", h0, l0))
            # 指标条：体感（无该字段的源回落实时温）/湿度/风
            try:
                feels_t = "%d°" % int(round(float(r.get("feels",
                                                         r.get("temp")))))
            except Exception:
                feels_t = "--"
            hum = "".join(ch for ch in str(r.get("humidity", ""))
                          if ch.isdigit()) or "--"
            w["vals"][0].setText(feels_t)
            w["vals"][1].setText("%s%%" % hum)
            w["vals"][2].setText(str(r.get("wind", "--")))
            for i in range(5):
                vis = i < len(days)
                w["rows"][i].setVisible(vis)
                if vis:
                    d = days[i]
                    w["days"][i].setText(str(d.get("day", "")))
                    w["icons"][i].setPixmap(
                        _wx_icon_pm(d.get("desc", ""), 16, "#a9b1c1",
                                    dim=True))
                    try:
                        w["his"][i].setText(
                            "%d°" % int(round(float(d.get("max")))))
                    except Exception:
                        w["his"][i].setText("--")
                    try:
                        w["los"][i].setText(
                            "%d°" % int(round(float(d.get("min")))))
                    except Exception:
                        w["los"][i].setText("--")
        else:
            w["err"].setText(r.get("error", "联网功能，现在拿不到"))
        return r

    # ================= 0.0.63 每日简报（形态 A，左栏 c9 卡） =================

    def _brief_apply_state(self):
        """按 briefing 状态文件刷 c9 卡三态（已生成/生成中/失败原因＋重试）。"""
        mod = getattr(self, "_brief", None)
        card = self._cards.get("c9")
        if mod is None or card is None:
            return
        st = mod.load_state()
        for rl in self._brief_rows:
            rl.setVisible(False)
        if getattr(self, "_brief_thread_running", False):
            self._brief_status.setText("生成中…（每日上限 %d 次模型调用）"
                                       % mod.DAILY_CALL_CAP)
            card.set_dot("warn")
            self._brief_go_btn.setText("生成中…")
            self._brief_go_btn.setEnabled(False)
            return
        self._brief_go_btn.setEnabled(True)
        s = st.get("status")
        if s == "ok":
            self._brief_status.setText("今日简报已生成 %s ｜ 今日调用 %d/%d 次"
                                       % (st.get("generated_at", ""),
                                          st.get("calls", 0),
                                          mod.DAILY_CALL_CAP))
            for i, t in enumerate(st.get("top", [])[:3]):
                self._brief_rows[i].setText(
                    "· %s（%s）" % (t.get("title", ""), t.get("source", "")))
                self._brief_rows[i].setToolTip(t.get("title", ""))
                self._brief_rows[i].setVisible(True)
            card.set_dot("ok")
            self._brief_go_btn.setText("重新生成")
        elif s == "quota":
            self._brief_status.setText("今日额度已用完——明天自动再生成"
                                       "（%s）" % st.get("error", ""))
            card.set_dot("warn")
            self._brief_go_btn.setText("额度已用完")
            self._brief_go_btn.setEnabled(False)
        elif s == "failed":
            self._brief_status.setText("生成失败（%s）——可点重试"
                                       % str(st.get("error", ""))[:80])
            card.set_dot("error")
            self._brief_go_btn.setText("重试")
        elif s == "empty":
            self._brief_status.setText("今日没有值得报的条目（%s）"
                                       % st.get("generated_at", ""))
            card.set_dot("ok")
            self._brief_go_btn.setText("重新生成")
        else:
            self._brief_status.setText("今日简报还没生成（每天早上自动出，"
                                       "也可点「立即生成」）")
            card.set_dot("unknown")
            self._brief_go_btn.setText("立即生成")

    def _brief_open_full(self):
        """右区「简报」页签渲染今日全文；没有就给引导文案，不空白。"""
        self._brief_load_into(self._brief_view)
        self._gooey.setCurrent(3)

    def _brief_load_into(self, view):
        """把今日简报全文装进指定视图；没有就给引导文案，不空白。
        0.0.67 起页签 showEvent 也走这里（自动加载）。看过＝记今日已读
        （桌宠红点的简报未读依据）。"""
        mod = getattr(self, "_brief", None)
        if mod is None:
            return
        st = mod.load_state()
        path = st.get("md_path") or ""
        txt = ""
        if path and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    txt = f.read(60000)
            except Exception:
                txt = ""
        if not txt:
            txt = ("# 每日 AI 简报\n\n今天的简报还没生成。\n\n"
                   "点左栏「每日简报」卡的「立即生成」，或等每天早上自动生成。")
        view.setPlainText(txt)
        self._cache["brief_read_date"] = time.strftime("%Y-%m-%d")
        save_cache(self._cache)

    def _brief_run_async(self, manual=True):
        """后台跑管线（QThread）；期间卡上显示生成中，完成回主线程刷新。"""
        mod = getattr(self, "_brief", None)
        if mod is None:
            return
        if getattr(self, "_brief_thread_running", False):
            if manual:
                self._toasts.push("简报正在生成中，别急")
            return
        self._brief_thread_running = True
        self._brief_apply_state()
        self._brief_thread = _BriefGenThread(mod, self)
        self._brief_thread.done.connect(self._brief_on_done)
        self._brief_thread.start()

    def _brief_on_done(self, st):
        self._brief_thread_running = False
        self._brief_apply_state()
        s = st.get("status")
        if s == "ok":
            self._toasts.push("今日简报已生成（%d 条，调用 %s 次）"
                              % (len(st.get("top", [])),
                                 st.get("calls", "?")))
        elif s == "empty":
            self._toasts.push("今日没有值得报的条目")
        elif s == "quota":
            self._toasts.push("简报：%s" % st.get("error", "额度用完"))
        else:
            self._toasts.push("简报生成失败：%s"
                              % str(st.get("error", ""))[:60])

    def _brief_maybe_autorun(self):
        """开机补跑：今日没成功生成 → 静默后台跑（离屏/探针/演示模式不跑）。"""
        if os.environ.get("XJ3_QT_OFFSCREEN") == "1" \
                or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return   # 探针环境不起真管线（要测走 _brief_run_async 显式调）
        if getattr(self, "_startup_mode", "") not in ("", "normal"):
            return   # 演示模式（empty/error）不花预算
        mod = getattr(self, "_brief", None)
        if mod is None:
            return
        if mod.should_autorun(mod.load_state()):
            self._brief_run_async(manual=False)

    def _brief_rollover_check(self):
        """每 10 分钟：跨天自动重置状态并补跑今日未生成的简报。"""
        mod = getattr(self, "_brief", None)
        if mod is None:
            return
        st = mod.load_state()
        self._brief_apply_state()
        if mod.should_autorun(st):
            self._brief_maybe_autorun()

    def _todo_due_change(self, tid, act):
        """行内设/清截止日（0.0.65 旁车）：写旁车→置顶/回位＋红标切换。"""
        import data_sources as _ds
        due = act.data()
        r = _ds.todo_due_set(tid, due)
        if not r.get("ok"):
            self._toasts.push("截止日没写上：%s" % r.get("error", "未知"))
            return
        _today = time.strftime("%Y-%m-%d")
        w = None
        for rw in self._cards["c2"].findChildren(QWidget):
            if getattr(rw, "_todo_tid", None) == int(tid) \
                    and hasattr(rw, "_due_chip"):
                w = rw
                break
        if w is None:
            return
        chip = w._due_chip
        btn = w._due_btn
        lay = w.parentWidget().layout() if w.parentWidget() else None
        if due:
            chip.setText("已过期" if due < _today else "今天到期")
            chip.setVisible(True)
            btn.setText(due[5:] if len(due) >= 5 else due)
            anchor = getattr(w, "_top_anchor", None)
            if lay is not None and anchor is not None:
                lay.removeWidget(w)
                lay.insertWidget(max(0, lay.indexOf(anchor)), w)
            w.setVisible(True)
            self._toasts.push("#%d 已设截止日 %s（到期会置顶标红）" % (tid, due))
        else:
            chip.setVisible(False)
            btn.setText("截止")
            anchor = getattr(w, "_reinsert_after", None)
            if lay is not None and anchor is not None:
                idx_a = lay.indexOf(anchor)
                lay.removeWidget(w)
                lay.insertWidget(idx_a + 1, w)
            self._toasts.push("#%d 已清除截止日" % tid)

    def _pet_status(self):
        """桌宠红点数据源：今日到期未完成数＋今日简报已生成未读。"""
        import data_sources as _dsx
        today = time.strftime("%Y-%m-%d")
        n_due = 0
        try:
            due_map = _dsx.todo_due_all()
            rows = (_dsx.todos_source() or {}).get("rows") or []
            ids = {int(t[0]) for t in rows}
            n_due = sum(1 for k, d in due_map.items()
                        if d <= today and int(k) in ids)
        except Exception:
            n_due = 0
        unread = False
        st = getattr(self, "_brief", None)
        if st is not None:
            unread = (st.load_state().get("status") == "ok"
                      and self._cache.get("brief_read_date")
                      != time.strftime("%Y-%m-%d"))
        tab = 4 if n_due else (3 if unread else 4)
        return {"due": n_due, "brief_unread": unread, "tab": tab}

    def _pet_notify(self, kind, text=None):
        """0.0.69 桌宠状态联动入口：kind=think/typing/done/error/celebrate。
        离屏（XJ3_QT_OFFSCREEN=1）或初始化失败时 _pet=None，静默空操作。"""
        p = getattr(self, "_pet", None)
        if p is None:
            return None
        try:
            return p.notify(kind, text=text)
        except Exception:
            return None

    def _pet_phase(self, phase):
        self._pet_notify("typing" if phase == "typing" else "think")

    def _chat_model_changed(self, name):
        """0.0.84 C3：模型选择落 ui_cache 新键 qt_chat_model（装机链整文件
        快照→还原覆盖该键；不碰其余偏好）。"""
        try:
            self._cache["qt_chat_model"] = str(name)
            save_cache(self._cache)
        except Exception:
            pass

    def _pet_chat_result(self, r):
        kind = (r or {}).get("kind")
        if kind == "reply":
            self._pet_notify("done")
            # 0.0.74：云端轮桌宠气泡报本轮消耗（本地轮不算钱不显示 0）
            try:
                import chat_page as _cp
                import deepseek_billing as _bl
                u = dict(getattr(_bl, "LAST_CLOUD_USAGE", {}) or {})
                if (r.get("source") or "") == "cloud" and u:
                    cu = _bl.round_cost_units(u, r.get("model") or "")
                    if cu:
                        self._pet_notify("done", "本轮消耗 %s 元"
                                         % _bl.yuan_str(cu))
                today = _bl.ledger().today()
                cfg = self._cache.get("ds_warn_cfg") or {}
                for w in _bl.warn_checks(cfg, self._bl_total_safe(),
                                         today.get("consumed", 0)):
                    day = time.strftime("%Y-%m-%d")
                    if getattr(self, "_budget_warned_day", "") != day:
                        self._budget_warned_day = day
                        self._pet_notify("celebrate", w)
            except Exception:
                pass
        elif kind == "error":
            self._pet_notify("error", "出错了，点重试再发一次")

    def _bl_total_safe(self):
        """最近一次余额观测（单元）；没观测过返回 None＝余额预警不误触。"""
        import deepseek_billing as _bl
        st = getattr(self, "_billing_state", None)
        if st and st.get("balance") not in (None, "", "没配置云端 Key"):
            try:
                return _bl.to_units(st["balance"].lstrip("¥"))
            except Exception:
                return None
        return None

    def _pet_billing(self):
        """桌宠泡泡队列取余额/今日已用/峰谷（真实数据；没拉到返回 None）。"""
        st = getattr(self, "_billing_state", None)
        if not st:
            return None
        import deepseek_billing as _bl
        return {"balance": "¥" + st.get("balance", "暂无"),
                "used": "¥" + st.get("used", "暂无"),
                "peak": _bl.peak_of()}

    def _billing_refresh_async(self, force=False):
        """官方 /user/balance 刷新（后台线程网络，主线程 QTimer 轮询收果）。"""
        if getattr(self, "_billing_running", False):
            return
        try:
            import chat_page as _cp
            key = _cp.cloud_key()
        except Exception:
            key = None
        if not key:
            self._bal_val.setText("没配置云端 Key")
            return
        self._billing_running = True
        self._bal_val.setText("刷新中…")
        import threading

        def _work():
            import deepseek_billing as _bl
            self._billing_result = _bl.fetch_balance(key)

        threading.Thread(target=_work, daemon=True).start()
        self._billing_poll = QTimer(self)
        self._billing_poll.timeout.connect(self._billing_poll_tick)
        self._billing_poll.start(200)

    def _billing_poll_tick(self):
        r = getattr(self, "_billing_result", None)
        if r is None:
            return
        poll = getattr(self, "_billing_poll", None)
        if poll is not None:
            poll.stop()
        self._billing_running = False
        self._billing_result = None
        self._billing_apply(r)

    def _billing_apply(self, r):
        """余额落地：账本观测差→今日已用；行文本；预警/预算/待核对提醒。"""
        import deepseek_billing as _bl
        if not r.get("ok"):
            self._bal_val.setText("读不到：%s" % str(r.get("error"))[:28])
            return
        try:
            ev = _bl.ledger().observe_balance(r["total"])
        except Exception as e:
            ev = {"event": "none", "delta": 0, "error": str(e)[:30]}
        today = _bl.ledger().today()
        peak = _bl.peak_of()
        self._billing_state = {"balance": _bl.yuan_str(r["total"]),
                               "used": _bl.yuan_str(today.get("consumed", 0)),
                               "peak": peak}
        self._bal_val.setText("¥%s · 今日 ¥%s · %s"
                              % (self._billing_state["balance"],
                                 self._billing_state["used"], peak))
        if ev.get("event") == "topup":
            self._pet_notify("celebrate",
                             "待核对余额调整（充值/赠金 %s 元）"
                             % _bl.yuan_str(ev.get("delta", 0)))
        cfg = self._cache.get("ds_warn_cfg") or {}
        for w in _bl.warn_checks(cfg, r["total"],
                                 today.get("consumed", 0)):
            if getattr(self, "_pk", None):
                self._pk.submit("balance", "提醒", w,
                                dedup_key="balance:" + w[:20])
            else:
                self._pet_notify("celebrate", w)

    def _pet_warn_settings(self):
        """余额预警/预算阈值（桌宠右键进入；存 ui_cache ds_warn_cfg）。"""
        from PySide6.QtWidgets import (QCheckBox, QDialog, QFormLayout,
                                       QHBoxLayout, QLineEdit, QPushButton)
        cfg = dict(self._cache.get("ds_warn_cfg") or {})
        dlg = QDialog(self)
        dlg.setWindowTitle("余额提醒设置")
        ed_bal = QLineEdit(str(cfg.get("balance_yuan") or ""))
        ed_bud = QLineEdit(str(cfg.get("budget_yuan") or ""))
        ed_bal.setPlaceholderText("如 5（余额低于此值提醒；留空=不提醒）")
        ed_bud.setPlaceholderText("如 1（今日已用超此值提醒；留空=不提醒）")
        ck = QCheckBox("启用提醒")
        ck.setChecked(bool(cfg.get("enabled")))
        form = QFormLayout(dlg)
        form.addRow("余额阈值（元）", ed_bal)
        form.addRow("今日预算（元）", ed_bud)
        form.addRow(ck)
        bb = QHBoxLayout()
        okb = QPushButton("保存")
        okb.setStyleSheet("QPushButton { background:#2f6fed; border:none;"
                          " border-radius:6px; color:#fff; padding:6px 14px; }")
        cancelb = QPushButton("取消")
        bb.addStretch(1)
        bb.addWidget(cancelb)
        bb.addWidget(okb)
        form.addRow(bb)

        def _save():
            self._cache["ds_warn_cfg"] = {
                "balance_yuan": ed_bal.text().strip(),
                "budget_yuan": ed_bud.text().strip(),
                "enabled": ck.isChecked()}
            save_cache(self._cache)
            self._toasts.push("余额提醒设置已保存")
            dlg.accept()

        okb.clicked.connect(_save)
        cancelb.clicked.connect(dlg.reject)
        dlg.exec()

    def _chat_hitl_ask(self, req):
        """0.0.76 工具高危确认：worker 问 → 主线程弹 HITL 卡（简单模式
        True/False），结果经 _chat_page._hitl_resolve 回写（信号参数可能
        被拷贝，不能依赖槽改原 dict）。"""
        try:
            import hitl as _hitl
            ok = _hitl.ask_hitl(self, req.get("op_type", "写操作"),
                                req.get("target", ""),
                                req.get("consequence", ""), level="高")
        except Exception:
            ok = False
        page = getattr(self, "_chat_page", None)
        if page is not None and hasattr(page, "_hitl_resolve"):
            page._hitl_resolve(ok)
        else:
            req["approved"] = bool(ok)
            ev = req.get("event")
            if ev is not None:
                ev.set()

    def _kb_toggle_from_pet(self):
        """0.0.81 桌宠右键「启动知识库」：无窗口拉起 WeKnora-lite，等健康
        ≤40 秒。已在跑则提示不重复起；Ollama 没跑也照起（检索不可用另报）。
        后台线程执行（主线程不卡 40 秒）。"""
        import threading as _th
        import urllib.request as _ur

        kb_dir = r"F:\Orangepi_number3\_tools\weknora"
        kb_exe = os.path.join(kb_dir, "WeKnora-lite.exe")
        kb_url = "http://127.0.0.1:8090/health"

        def _work():
            # 已在跑？
            try:
                _ur.urlopen(kb_url, timeout=3)
                self._pet_notify("celebrate", "知识库已经在跑")
                return
            except Exception:
                pass
            if not os.path.isfile(kb_exe):
                self._pet_notify("error", "知识库程序不存在")
                return
            # 无窗口拉起
            logp = os.path.join(kb_dir, "pet_kb_start.log")
            try:
                lf = open(logp, "ab")
            except Exception:
                lf = subprocess.DEVNULL
            try:
                subprocess.Popen([kb_exe], cwd=kb_dir,
                                 creationflags=0x08000000,
                                 stdin=subprocess.DEVNULL,
                                 stdout=lf, stderr=lf, close_fds=True)
            except Exception as e:
                self._pet_notify("error", "拉起失败：%s" % str(e)[:40])
                return
            finally:
                try:
                    if lf is not subprocess.DEVNULL:
                        lf.close()
                except Exception:
                    pass
            # 等健康 ≤40 秒
            deadline = time.time() + 40.0
            while time.time() < deadline:
                try:
                    _ur.urlopen(kb_url, timeout=2)
                    self._pet_notify("celebrate", "知识库已启动")
                    # Ollama 没跑提醒
                    try:
                        _ur.urlopen("http://127.0.0.1:11434/api/version",
                                    timeout=3)
                    except Exception:
                        self._pet_notify("celebrate",
                                         "知识库已启动但 Ollama 没跑，检索不可用")
                    return
                except Exception:
                    time.sleep(0.5)
            self._pet_notify("error", "等了 40 秒还没健康")

        _th.Thread(target=_work, daemon=True).start()

    def _chat_plan_confirm(self, steps, tools):
        """0.0.81 EvoFlow①：Plan 确认（worker 问→主线程弹 QMessageBox）。
        Yes=确认执行（调 page._plan_resolve(True)），No=取消。"""
        from PySide6.QtWidgets import QMessageBox
        step_text = "\n".join("  %d. %s" % (i + 1, s)
                              for i, s in enumerate(steps or []))
        reply = QMessageBox.question(
            self, "执行计划确认",
            "小橘要执行以下步骤：\n%s\n\n确认执行？" % (step_text or "(无步骤)"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        page = getattr(self, "_chat_page", None)
        if page is not None and hasattr(page, "_plan_resolve"):
            page._plan_resolve(reply == QMessageBox.StandardButton.Yes)

    def _pet_open_main(self, tab):
        """点桌宠＝呼出主窗并落到对应页（用户主动点击，允许激活）。"""
        self.show()
        self.raise_()
        self.activateWindow()
        if getattr(self, "_gooey", None) is not None:
            self._gooey.setCurrent(int(tab))

    def _pet_save_pos(self, x, y):
        self._cache["desk_pet_pos_v1"] = [int(x), int(y)]
        save_cache(self._cache)

    def _pet_toggle_view(self):
        p = getattr(self, "_pet", None)
        if p is None:
            self._toasts.push("轻桌宠没起来（初始化失败）")
            return
        p.setVisible(not p.isVisible())
        tr = getattr(self, "_tray", None)
        if tr is not None and getattr(tr, "_act_pet", None) is not None:
            tr._act_pet.setText("轻桌宠：隐藏" if p.isVisible()
                                else "轻桌宠：显示")

    @staticmethod
    def _int_deg(v):
        try:
            return "%d" % int(round(float(v)))
        except Exception:
            return "?"

    def _today_refresh(self, view):
        """今天页拉新（切页/开页触发）：全部本地只读；天气复用天气卡最近结果（不联网）。"""
        import data_sources as _dsx
        wk = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
        t = time.localtime()
        view.date_lb.setText("%d 年 %d 月 %d 日 · %s"
                             % (t.tm_year, t.tm_mon, t.tm_mday, wk[t.tm_wday]))
        w = getattr(self, "_wx_last", None)
        if w and w.get("ok"):
            d0 = (w.get("days") or [{}])[0]
            # 0.0.73：去掉括号里的数据源名（老板「莫名其妙的英文」）——
            # 数据源标识只在左栏天气卡右上角保留
            view.wx_lb.setText("%s° %s · %s ｜ 最高 %s° 最低 %s°"
                               % (w.get("temp", "?"), w.get("desc", ""),
                                  w.get("city", ""),
                                  self._int_deg(d0.get("max")),
                                  self._int_deg(d0.get("min"))))
        else:
            view.wx_lb.setText("天气拿不到（可在左栏天气卡点「重试」）")
        today = time.strftime("%Y-%m-%d")
        due_map = _dsx.todo_due_all()
        lines = []
        todo = _dsx.todos_source()
        if todo.get("ok"):
            for tid, pri, content in todo.get("rows") or []:
                d = due_map.get(str(tid))
                if d and d <= today:
                    tag = "今天到期" if d == today else "已过期(%s)" % d[5:]
                    lines.append('<span style="color:#ef5f5b;">%s</span>'
                                 ' · #%d [%s] %s'
                                 % (tag, tid, pri or "-", str(content)[:30]))
        if lines:
            view.due_body.setText("<br>".join(lines[:8]))
        else:
            view.due_body.setText("今天没有到期事项（可在左栏待办卡给条目设截止日）")
        err = _dsx.todo_due_last_error()
        if err:
            view.note_lb.setText(err)
            view.note_lb.setVisible(True)
        else:
            view.note_lb.setVisible(False)
        st = getattr(self, "_brief", None)
        s = st.load_state() if st else {"status": "none"}
        sname = s.get("status")
        if sname == "ok":
            tops = s.get("top") or []
            bl = ["%s（%s）" % (x.get("title", "")[:26], x.get("source", ""))
                  for x in tops[:3]] or ["（Top3 为空）"]
            view.brief_body.setText("已生成 %s\n· " % s.get("generated_at", "")
                                    + "\n· ".join(bl))
        elif sname == "running":
            view.brief_body.setText("生成中…")
        elif sname == "failed":
            view.brief_body.setText("生成失败：%s（可点左栏简报卡重试）"
                                    % str(s.get("error", ""))[:40])
        elif sname == "quota":
            view.brief_body.setText("今日额度已用完，明天自动再生成")
        else:
            view.brief_body.setText("今日简报还没生成（左栏卡可立即生成）")
            _bf = getattr(self, "_brief", None)
            brief_err = _bf.state_last_error() if _bf else None
            if brief_err:
                view.brief_body.setText("今日简报还没生成（%s）"
                                        % brief_err[:60])
        try:
            sr = _dsx.system_status_detailed()
            if sr.get("ok"):
                d0 = (sr.get("disks") or [{}])[0]
                view.sys_body.setText(
                    "CPU %d%% ｜ 内存 %d%% ｜ 磁盘 %s %d%%"
                    % (sr.get("cpu_pct", 0), sr.get("mem_pct", 0),
                       (d0.get("label", "C") if isinstance(d0, dict) else "C"),
                       (d0.get("pct", 0) if isinstance(d0, dict) else 0)))
            else:
                view.sys_body.setText("系统状态拿不到：%s"
                                      % str(sr.get("error", ""))[:40])
        except Exception as e:
            view.sys_body.setText("系统状态拿不到：%s" % type(e).__name__)

    # ================= 0.0.51 语音：edge-tts 三音色（老板点名） =================
    _TTS_VOICES = (("晓晓", "zh-CN-XiaoxiaoNeural"),
                   ("云希", "zh-CN-YunxiNeural"),
                   ("云扬", "zh-CN-YunyangNeural"))
    _TTS_DEFAULT = "zh-CN-XiaoxiaoNeural"

    def _tts_voice_name(self, vid):
        for name, v in self._TTS_VOICES:
            if v == vid:
                return name
        return "晓晓"

    def _tts_apply_voice(self, vid):
        """按钮文字换成当前音色；非法值回落默认晓晓。返回生效 voice id。"""
        if vid not in [v for _, v in self._TTS_VOICES]:
            vid = self._TTS_DEFAULT
        self._tts_voice_id = vid
        self._tts_btn.setText("音色：%s ▾" % self._tts_voice_name(vid))
        return vid

    def _tts_open_menu(self):
        self._tts_menu.popup(self._tts_btn.mapToGlobal(
            QPoint(0, self._tts_btn.height())))

    def _tts_pick_voice(self, act):
        vid = act.data()
        if not vid:
            return
        got = self._tts_apply_voice(vid)
        self._cache["tts_voice"] = got
        save_cache(self._cache)
        self._toasts.push("音色已切换：%s（已记住，重启不变）"
                          % self._tts_voice_name(got))

    def _tts_speak_last(self):
        """朗读最后一条 AI 回复（老板令：不许自动朗读，只按钮触发；连点=停旧再播）。"""
        if getattr(self, "_tts_busy", False):
            self._tts_stop_all()
        cp = getattr(self, "_chat_page", None)
        msgs = [m for m in getattr(cp, "messages", [])
                if m.get("role") == "assistant"
                and (m.get("content") or "").strip()]
        if not msgs:
            self._toasts.push("没有可朗读的 AI 回复")
            return
        text = msgs[-1]["content"].strip()[:600]
        self._tts_busy = True
        self._tts_gen_seq = getattr(self, "_tts_gen_seq", 0) + 1
        self._toasts.push("正在生成语音（音色：%s）…"
                          % self._tts_voice_name(self._tts_voice_id))
        self._tts_thread = _TtsGenThread(text, self._tts_voice_id,
                                         self._tts_gen_seq, self)
        self._tts_thread.done.connect(self._tts_gen_done)
        self._tts_thread.start()

    def _tts_gen_done(self, seq, ok, payload):
        if seq != getattr(self, "_tts_gen_seq", -1):
            return   # 过期代次（已被停止/新一次作废）——丢弃
        self._tts_busy = False
        if not ok:
            self._toasts.push("联网语音用不了（%s）" % payload)
            return
        path, size = payload.rsplit("|", 1)
        self._tts_play(path)

    def _tts_play(self, path):
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        except Exception as e:
            self._toasts.push("联网语音用不了（播放器加载失败 %s）" % e)
            return
        if getattr(self, "_tts_player", None) is None:
            self._tts_player = QMediaPlayer(self)
            self._tts_audio = QAudioOutput(self)
            self._tts_player.setAudioOutput(self._tts_audio)
        self._tts_player.stop()
        self._tts_player.setSource(QUrl.fromLocalFile(path))
        self._tts_audio.setVolume(1.0)
        self._tts_player.play()
        self._toasts.push("正在朗读（音色：%s）"
                          % self._tts_voice_name(self._tts_voice_id))

    def _tts_stop_all(self):
        """连点防叠音：停播放＋作废在途生成。"""
        p = getattr(self, "_tts_player", None)
        if p is not None:
            p.stop()
        self._tts_gen_seq = getattr(self, "_tts_gen_seq", 0) + 1
        self._tts_busy = False

    def _wx_set_city(self, city, auto=False):
        """切城市：真取一次天气，成功才写缓存并刷新卡；失败返回错误文本。"""
        import data_sources as ds
        r = ds.weather_source(city)
        if not r.get("ok"):
            return r.get("error", "没拿到")
        self._cache["weather_city"] = r.get("city") or city
        self._wx_auto = bool(auto)
        # 0.0.48 老板令：卡上必须看得到定到了哪个城市——自动定位/手动分开标记，
        # 且随 cache 持久化（默认启动路径与手动路径都覆盖）
        self._wx_mode = "auto" if auto else "manual"
        self._cache["weather_mode"] = self._wx_mode
        save_cache(self._cache)   # 0.0.48：save 挪到 mode 写入后（原先 mode 只进内存，重启即丢）
        self._wx_apply(city, result=r)
        return None

    def _wx_auto_done(self, city):
        """启动期 IP 定位回调（主线程）：成功换城标「自动定位」，失败如实标注
        ＋显式「手动选城市」按钮（0.0.47 老板令：不能只藏在城市按钮里）。"""
        if city:
            self._wx_set_city(city, auto=True)
        else:
            w = getattr(self, "_wx_w", None)
            if w:
                w["note"].setText("定位失败（五个接口都没通，已用默认城市 长沙）")
                w["note"].setVisible(True)
                mb = w.get("manual")
                if mb is not None:
                    mb.setVisible(True)

    def _wx_city_dialog(self):
        """城市切换弹层：中文城市名输入 + 查询 / IP 自动定位。"""
        dlg = QDialog(self)
        dlg.setWindowTitle("切换城市")
        dlg.setFixedWidth(300)
        v = QVBoxLayout(dlg)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)
        ed = QLineEdit()
        ed.setPlaceholderText("输入城市名，如：北京 / 上海 / 长沙")
        v.addWidget(ed)
        hint = QLabel("")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#d97706; font-size:11px;"
                           "background:transparent;")
        v.addWidget(hint)
        row = QHBoxLayout()
        row.setSpacing(8)
        btn_q = QPushButton("查询")
        btn_q.setFixedHeight(30)
        btn_q.setStyleSheet(
            "QPushButton { background:#2f6fed; border:none; border-radius:8px;"
            " color:#ffffff; font-size:12px; }"
            "QPushButton:hover { background:#4d86ff; }")
        btn_loc = QPushButton("自动定位")
        btn_loc.setFixedHeight(30)
        btn_loc.setStyleSheet(
            "QPushButton { background:rgba(255,255,255,0.08); border:none;"
            " border-radius:8px; color:#c9ced8; font-size:12px; }"
            "QPushButton:hover { background:rgba(255,255,255,0.14); }")
        row.addWidget(btn_q, 1)
        row.addWidget(btn_loc, 1)
        v.addLayout(row)

        def _apply(city, auto=False):
            err = self._wx_set_city(city, auto=auto)
            if err:
                hint.setText(err)
                return
            self._toasts.push("城市已切换：%s（已记住，重启不变）"
                              % (self._cache.get("weather_city") or city))
            dlg.accept()

        def _do_query():
            c = (ed.text() or "").strip()
            if not c:
                hint.setText("输入城市名，如：北京 / 上海 / 长沙")
                return
            hint.setText("查询中…")
            QApplication.processEvents()
            _apply(c)

        def _do_locate():
            hint.setText("定位中…（五个接口逐个试，最多 ~15 秒）")
            QApplication.processEvents()
            import data_sources as ds
            r = ds.ip_locate_city()
            if r.get("ok"):
                self._wx_auto = True
                _apply(r["city"], auto=True)
                return
            hint.setText("定位失败（" + "；".join(
                x.split("：")[-1] for x in r.get("log", [])[-3:]) + "）")
            self._wx_auto_done(None)   # 卡上「定位失败」＋显式「手动选城市」按钮

        btn_q.clicked.connect(_do_query)
        ed.returnPressed.connect(_do_query)
        btn_loc.clicked.connect(_do_locate)

        # 0.0.47 老板令：常用城市 10 枚，点一下直接切（比打字快）
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        quick = ["长沙", "北京", "上海", "广州", "深圳",
                 "杭州", "成都", "武汉", "西安", "南京"]
        for i, qcity in enumerate(quick):
            b = QPushButton(qcity)
            b.setFixedHeight(26)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton { background:rgba(255,255,255,0.08); border:none;"
                " border-radius:8px; color:#c9ced8; font-size:12px; }"
                "QPushButton:hover { background:rgba(255,255,255,0.16);"
                " color:#ffffff; }")
            b.clicked.connect(lambda _c=False, qc=qcity: _apply(qc))
            grid.addWidget(b, i // 5, i % 5)
        v.addLayout(grid)
        dlg.exec()

    def _mesh_dispatch(self):
        """真派发一条测试任务（mesh_scheduler 真接口）：就地刷新计数＋toast 回执。"""
        import data_sources as ds
        r = ds.mesh_dispatch_test()
        if r.get("ok"):
            self._mesh_refresh(r.get("after") or {})
            b, a = r.get("before") or {}, r.get("after") or {}
            self._toasts.push(
                "MESH 已派发[%s]：任务 %s %s（排队 %d→%d / 已派发 %d→%d）"
                % (r.get("route", "?"), r.get("task_id", "?"),
                   r.get("status", "?"), b.get("queued", 0),
                   a.get("queued", 0), b.get("dispatched", 0),
                   a.get("dispatched", 0)))
        else:
            self._mesh_refresh(ds.mesh_dispatch_source())
            self._toasts.push("派发失败：%s" % r.get("error", "未知"))

    def _mesh_refresh(self, r):
        """MESH 卡四计数与流水就地刷新（真读数，读不到不动）。"""
        w = getattr(self, "_mesh_w", None)
        if not w or not r.get("ok"):
            return
        tags = {"queued": "排队", "dispatched": "已派发",
                "done": "完成", "dead": "死信"}
        for key, tag in tags.items():
            if key in w:
                w[key].setText("%s %d" % (tag, r.get(key, 0)))
        rec = r.get("recent") or []
        for i, lb in enumerate(getattr(self, "_mesh_recent", [])):
            if i < len(rec):
                t = rec[i]
                lb.setText("%s · %s → %s" % (t.get("action", "?"),
                            t.get("status", "?"), t.get("target", "?")))
                lb.setVisible(True)
            else:
                lb.setVisible(False)

    def _build_pages(self, mode):
        """深色控制台版（2026-12-13 老板发自家网页控制台截图红框全抄）：
        左栏 300 深 #22262e 整列可滚三块（快捷指令/待办(N)/设备全景）；
        右区 深 #1b1e24 = 顶部工具条+消息流(ChatPage 真链路)+底部输入卡常驻；
        底部状态栏跨全宽含版本。真数据=todos_source/pool_source，拿不到走三态。"""
        self._docks = {}          # 兼容旧引用：值=该卡片
        self._dock_order = []
        self._cards = {}          # key → _GlassCard（状态点/几何断言用）
        self.panes = {}
        self._refreshers = {}
        self._mem_sim = os.environ.get("XJ3_QT_MEM_DOWN") == "1"
        self._mem_action_added = False
        # 0.0.52 Q20：记忆三件套文案/条数出口接左栏「记忆」卡（dock 退役后
        # _mem_panel 断供导致 _clear_memory 直接 AttributeError——先接上）
        self._mem_panel = _MemCardPanel(self)
        self._mem_total = None

        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 8)
        outer.setSpacing(12)
        lay = QHBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        outer.addLayout(lay, 1)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # ================= 左栏（240~320 弹性，#22262e，整列可滚）=================
        left_wrap = QWidget()
        left_wrap.setStyleSheet("background:#1b1e24;")
        # 0.0.27：宽度跟随滚动区视口（拖宽后卡片一起变宽，不再露视口底）
        left_wrap.setSizePolicy(QSizePolicy.Policy.Expanding,
                                QSizePolicy.Policy.Preferred)
        lw = QVBoxLayout(left_wrap)
        lw.setContentsMargins(12, 12, 12, 12)
        lw.setSpacing(20)

        def _sec_title(text):
            t = QLabel(text)
            t.setStyleSheet("color:#a9b1c1; font-size:12px; background:transparent;")
            return t

        def _elide(text, px):
            """长文字以「…」结尾，不许切半句（2026-12-13 老板口径）。"""
            fm = QFontMetrics(_ui_font(12))
            return fm.elidedText(text, Qt.TextElideMode.ElideRight, px)

        def _tool_btn(text, icon, tip):
            b = QPushButton("  " + text)
            b.setIcon(_svg_icon_pm(icon, "#c9ced8", 16))
            b.setFixedHeight(40)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(tip)
            b.setStyleSheet(
                "QPushButton { background:#2a2f39; border:1px solid #343a46;"
                " border-radius:10px; color:#c9ced8; font-size:13px;"
                " text-align:left; padding:0 10px; }"
                "QPushButton:hover { background:#323845; }"
                "QPushButton:pressed { background:#3a4150; }")
            b.clicked.connect(
                lambda: self._toasts.push(
                    "%s：动作下一段接线（本段只做入口）" % tip))
            return b

        # ---- 三张独立毛玻璃卡（2026-12-13 老板拍：一张一张独立卡片，非连体面板）----
        def _glass_card(key, title, icon_key, body_widgets):
            card = _GlassCard(title, icon_key)
            card._card_key = key
            card._drag_cb = self._card_drag_press
            card._drag_move_cb = self._card_drag_move
            card._drag_end_cb = self._card_drag_end
            body = QVBoxLayout()
            body.setContentsMargins(14, 46, 14, 14)   # 顶部让位给头部行（圆框+标题+状态点）
            body.setSpacing(8)
            for w in body_widgets:
                w._fx_body = True
                body.addWidget(w)
            card.setLayout(body)
            card._acc = FxAccordionSection(card, 46, key)
            card._acc.restore()
            self._cards[key] = card
            lw.addWidget(card)
            # 0.0.37：卡头 ↑/↓ 排序按钮（备选；主路径=按住卡头拖动）
            btns = []
            for sym, delta in (("↑", -1), ("↓", 1)):
                b = QPushButton(sym, card)
                b.setFixedSize(22, 22)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setToolTip(("上移" if delta < 0 else "下移")
                             + "这张卡（也可按住卡头拖动）")
                b.setStyleSheet(
                    "QPushButton { background:transparent; border:none;"
                    " color:#a9b1c1; font-size:13px; }"
                    "QPushButton:hover { color:#c9ced8;"
                    " background:rgba(255,255,255,0.06); border-radius:6px; }")
                b.clicked.connect(lambda _c=False, k=key, dd=delta:
                                  _card_move(k, dd))
                btns.append(b)
            card._hdr_btns = btns
            card._place_hdr_btns()
            return card

        def _card_move(key, delta):
            """上移/下移卡片并持久化顺序（0.0.36 起存；0.0.37 接真按钮＋拖拽）。"""
            order = self._merged_card_order()
            i = order.index(key)
            j = i + delta
            if j < 0 or j >= len(order):
                return
            order[i], order[j] = order[j], order[i]
            self._cache["card_order_v2"] = order
            save_cache(self._cache)
            self._apply_card_order(order)
            self._toasts.push("卡片「%s」已%s（重启保持）" % (
                self._cards[key]._title, "上移" if delta < 0 else "下移"))

        import data_sources as _ds
        todo = _ds.todos_source()
        pool = _ds.pool_source()
        pool_text = pool.get("text", "") if pool.get("ok") else ""
        pi_online = bool(pool.get("ok")) and ("pi" in pool_text)

        # 卡 1 快捷指令（三按钮）
        btn_todo = _tool_btn("记待办", NAV_ICONS["待办"], "记待办")
        btn_check = _tool_btn("系统自检", NAV_ICONS["状态"], "系统自检")
        btn_fuse = _tool_btn("紧急熔断", NAV_ICONS["设置"], "紧急熔断")
        c1 = _glass_card("c1", "快捷指令", "待办",
                         [btn_todo, btn_check, btn_fuse])

        # 卡 2 待办 (N)（真数据 todos_source；行=可勾选行〔只选不写库〕，
        # 父框=fx FillCheck 三态比例填充〔0.0.20 第一批动效件〕）
        n_pending = todo.get("pending") if todo.get("ok") else None
        todo_rows = todo.get("rows") or []
        if todo.get("ok") and todo_rows:
            head = QLabel("未完成 %d / 总 %d" % (todo["pending"], todo["total"]))
            head.setStyleSheet("color:#a9b1c1; font-size:12px; background:transparent;")
            pick_all = FillCheck(20, external=True)
            pick_all.setObjectName("todoPickAll")
            pick_all.setToolTip("全选/清空（只选不写库）")
            all_lb = QLabel("全选")
            all_lb.setStyleSheet("color:#a9b1c1; font-size:12px; background:transparent;")
            head_row = QHBoxLayout()
            head_row.setContentsMargins(0, 0, 0, 0)
            head_row.setSpacing(6)
            head_row.addWidget(head, 1)
            head_row.addWidget(pick_all)
            head_row.addWidget(all_lb)
            host_row = QWidget()
            host_row.setLayout(head_row)
            host_row.setStyleSheet("background:transparent;")

            checks = []
            row_fx = []   # (box, lb, rw, eff) —— 划线/淡出联动
            # 0.0.33：按优先级分组（P0→P3→其他），GroupHeader 可点展开/收起
            # 0.0.65：截止日旁车——未完成且截止日 ≤ 今天 → 「今天到期」组置顶标红
            from fx.grouped_todo import GroupHeader
            grp_state = self._cache.get("todo_groups_v2") or {}
            prio_order = ["P0", "P1", "P2", "P3"]
            _today = time.strftime("%Y-%m-%d")
            due_map = _ds.todo_due_all()
            due_err = _ds.todo_due_last_error()

            def _due_of(tid):
                d = due_map.get(str(tid))
                if not d:
                    return None
                if d < _today:
                    return "已过期"
                if d == _today:
                    return "今天到期"
                return "未到期"

            c2_body = [host_row]
            if due_err:
                due_err_lb = QLabel(due_err)
                due_err_lb.setWordWrap(True)
                due_err_lb.setStyleSheet("color:#d97706; font-size:10px;"
                                         "background:transparent;")
                c2_body.append(due_err_lb)
            groups_by = {}
            row_due = {}
            for i, (tid, pri, content) in enumerate(todo_rows):
                d = _due_of(tid)
                row_due[i] = d
                if d in ("今天到期", "已过期"):
                    groups_by.setdefault("今天到期", []).append(i)
                else:
                    p = pri if pri in prio_order else "其他"
                    groups_by.setdefault(p, []).append(i)
            group_order = []
            if "今天到期" in groups_by:
                group_order.append("今天到期")
            group_order += [p for p in prio_order if p in groups_by]
            if "其他" in groups_by:
                group_order.append("其他")
            for gp in group_order:
                idx_list = groups_by[gp]
                expanded = grp_state.get(gp, 1 if gp == "今天到期" else 0) == 1
                hdr = GroupHeader(gp, len(idx_list), expanded)
                hdr._group_prio = gp
                hdr.toggled.connect(
                    lambda p, body=c2_body: _toggle_group(p, body))
                c2_body.append(hdr)
                _prev_w = hdr   # 0.0.65：清除截止日回位锚点（组内前一件）
                for idx in idx_list:
                    tid, pri, content = todo_rows[idx]
                    box = FillCheck(16)
                    box.set_counts(0, 1, animate=False)
                    full = "#%d [%s] %s" % (tid, pri or "-", str(content)[:40])
                    lb = StrikeLabel(_elide(full, 130))
                    lb.setMinimumWidth(1)   # 0.0.68：允许布局把标签压窄（窄栏动态省略的前提，否则 min 锁死 230 永远撑破 300）
                    lb.setToolTip(full)
                    lb.setStyleSheet("color:#c9ced8; font-size:12px; background:transparent;")
                    # 0.0.65：截止日红标（今天到期/已过期；红 #ef5f5b 深底可读）
                    _d = row_due[idx]
                    chip = QLabel(_d or "")
                    chip.setProperty("xj3_single_line", True)
                    chip.setStyleSheet("color:#ef5f5b; font-size:10px;"
                                       "background:rgba(239,95,91,0.12);"
                                       "border-radius:7px; padding:1px 7px;")
                    chip.setVisible(_d in ("今天到期", "已过期"))
                    row = QHBoxLayout()
                    row.setContentsMargins(0, 0, 0, 0)
                    row.setSpacing(6)
                    row.addWidget(box)
                    row.addWidget(lb, 1)
                    row.addWidget(chip)
                    # 0.0.65：行内设/清截止日（菜单直选，不弹模态）
                    due_btn = QPushButton("截止")
                    due_btn.setFixedHeight(20)
                    due_btn.setFixedWidth(44)
                    due_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    due_btn.setToolTip("设/清截止日：到期未完成会置顶标红")
                    due_btn.setStyleSheet(
                        "QPushButton { background:rgba(255,255,255,0.08);"
                        " border:none; border-radius:6px; color:#c9ced8;"
                        " font-size:10px; }"
                        "QPushButton:hover { background:rgba(255,255,255,0.16); }")
                    due_menu = QMenu(due_btn)
                    due_menu.setStyleSheet(
                        "QMenu { background:#22262e; border:1px solid #2f3540; }"
                        "QMenu::item { padding:5px 14px; color:#c9ced8; }"
                        "QMenu::item:selected { background:#2f6fed; color:#ffffff; }")
                    _tmr = time.strftime("%Y-%m-%d",
                                         time.localtime(time.time() + 86400))
                    for _mtxt, _mval in (("设为今天", _today),
                                         ("设为明天", _tmr),
                                         ("清除截止日", None)):
                        _ma = due_menu.addAction(_mtxt)
                        _ma.setData(_mval)
                    due_menu.triggered.connect(
                        lambda act, t=int(tid): self._todo_due_change(t, act))
                    due_btn.setMenu(due_menu)
                    row.addWidget(due_btn)
                    # 0.0.39：行尾删除入口（悬停显形，走回收站流程）
                    del_btn = QPushButton("删除")
                    del_btn.setFixedHeight(20)
                    del_btn.setFixedWidth(44)
                    del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    del_btn.setToolTip("移入回收站（30 天后自动删除）")
                    del_btn.setStyleSheet(
                        "QPushButton { background:rgba(255,255,255,0.08);"
                        " border:none; border-radius:6px; color:#c9ced8;"
                        " font-size:10px; }"
                        "QPushButton:hover { background:rgba(255,255,255,0.16); }")
                    del_btn.setVisible(False)
                    del_btn.clicked.connect(
                        lambda _c=False, t=int(tid), _rw=None:
                        self._on_left_row_delete(t))
                    row.addWidget(del_btn)
                    rw = QWidget()
                    rw.setLayout(row)
                    rw.setStyleSheet("background:transparent;")
                    rw._group_prio = gp
                    rw._todo_tid = int(tid)
                    rw._del_btn = del_btn
                    rw._due_chip = chip
                    rw._due_btn = due_btn
                    rw._lb = lb
                    rw._full = full
                    rw._top_anchor = hdr          # 置顶＝插到自己组头之前（今天到期组在最前）
                    rw._reinsert_after = _prev_w  # 清除后回到组内原位（前一件之后）
                    rw.installEventFilter(self)
                    eff = QGraphicsOpacityEffect(rw)
                    eff.setOpacity(1.0)
                    rw.setGraphicsEffect(eff)
                    c2_body.append(rw)
                    checks.append(box)
                    row_fx.append((box, lb, rw, eff))
                    if not expanded:
                        rw.setVisible(False)
                    _prev_w = rw   # 0.0.65：组内回位锚点推进

            def _sync(_c=False):
                sel = 0
                for b, lb, rw, eff in row_fx:
                    if not rw.isVisible():
                        continue
                    on = b.counts()[0] >= 1 and b.counts()[1] > 0
                    lb.strike_to(on)
                    tgt = 0.55 if on else 1.0
                    if getattr(rw, "_fx_last_on", None) != on:
                        rw._fx_last_on = on
                        a = QVariantAnimation(rw)   # 父=rw 保活（fx01 教训）
                        a.setDuration(220)
                        a.setEasingCurve(spring_curve())
                        a.setStartValue(eff.opacity())
                        a.setEndValue(tgt)
                        a.valueChanged.connect(eff.setOpacity)
                        a.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)
                        rw._fx_fade = a
                    if on:
                        sel += 1
                pick_all.set_counts(sel, sum(1 for b, _l, rw2, _e in row_fx if rw2.isVisible()))

            def _toggle_group(prio, body):
                """组头点击：切换该组行可见性＋更新箭头＋持久化。"""
                any_vis = False
                for w in body:
                    if getattr(w, "_group_prio", None) == prio and not isinstance(w, GroupHeader):
                        w.setVisible(not w.isVisible())
                        if w.isVisible():
                            any_vis = True
                for w in body:
                    if isinstance(w, GroupHeader) and getattr(w, "_group_prio", None) == prio:
                        w.set_expanded(any_vis)
                st = self._cache.setdefault("todo_groups_v2", {})
                st[prio] = 1 if any_vis else 0
                save_cache(self._cache)
                _sync()
                self._cards["c2"].update()   # 0.0.39：组头重绘加固（防冻结帧残影）

            def _on_all(_c=False):
                target = (1, 1) if pick_all.counts()[0] < pick_all.counts()[1] else (0, 1)
                vis = [b for i, b in enumerate(checks)
                       if row_fx[i][2].isVisible()]
                for i, b in enumerate(vis):
                    QTimer.singleShot(i * 70,
                                      lambda b=b, t=target: b.set_counts(*t))
                QTimer.singleShot(len(vis) * 70 + 60, _sync)

            for b in checks:
                b.clicked.connect(_sync)
            pick_all.clicked.connect(_on_all)
            _sync()
        else:
            todo_card = QLabel()
            todo_card.setWordWrap(True)
            todo_card.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            if todo.get("ok"):
                todo_card.setText("还没有待办行（生产待办库返回空）")
            else:
                todo_card.setText("待办库读不到：%s\n（生产待办库随主程序数据目录，"
                                  "打包目录不含——没数据如实说）" % todo.get("error", "未知"))
            todo_card.setStyleSheet(
                "color:#c9ced8; font-size:13px; background:transparent;"
                "border:none; padding:10px;")
            c2_body = [todo_card]
        c2 = _glass_card("c2", "待办 (%s)" % (todo.get("pending") if todo.get("ok") else "—"), "待办", c2_body)
        # 0.0.28 划选勾选：按住行上下拖统一取反（回描还原；单击勾选不受影响）
        self._swipe = SwipeCheckController(row_fx, c2, self)
        self._swipe.finished.connect(_sync)

        # 卡 3 设备全景（真数据：本机进程 + 算力池哨兵；拿不到走三态）
        dev_rows = []
        devices = [("PC 主控", True, "本机进程在跑"),
                   ("云中端隧道", None, "状态未知（无数据源，下段接线）"),
                   ("手机端", None, "已配对（在线状态待接线）"),
                   ("香橙派哨兵", pi_online if pool.get("ok") else None,
                    "哨兵节点上报" if pi_online else "状态未知（算力池未上报）")]
        dev_lbls = []
        dots = []
        for name, online, note in devices:
            row = QHBoxLayout()
            row.setSpacing(8)
            dot = FireflyDot(online)   # 0.0.29 萤火虫相位耦合（QUIET 开关可静止）
            dots.append(dot)
            nm = QLabel(name)
            nm.setStyleSheet("color:#c9ced8; font-size:13px; background:transparent;")
            row.addWidget(dot)
            row.addWidget(nm)
            row.addStretch(1)
            note_lb = QLabel(_elide(note, 150))
            note_lb.setToolTip(note)
            note_lb.setStyleSheet("color:#98a2b3; font-size:11px;"
                                  "background:transparent;")
            row.addWidget(note_lb)
            host = QWidget()
            host.setLayout(row)
            host.setStyleSheet("background:transparent;")
            dev_lbls.append(host)
            dev_rows.append((name, online, note))
        c3 = _glass_card("c3", "设备全景", "状态", dev_lbls)
        self._device_dots = dots   # 0.0.29 萤火虫同步取证用

        # ---- 卡 4 系统状态（0.0.36 进度条美化）----
        sys_r = _ds.system_status_detailed()
        sys_lbls = []
        if sys_r.get("ok"):
            from PySide6.QtWidgets import QProgressBar
            # 0.0.40 老板令：四条颜色互不相同（色值全抄旧控制台调色板：
            # CPU=旧默认条橙 / 内存=旧 system-card 灰蓝 / 磁盘=旧 bar-mid 黄 /
            # 电池=旧 bar-low 绿；超阈值才覆盖：>80% 黄、>95% 红——同为旧值）
            _metric_bar_colors = {"CPU 占用": "#e8833a", "内存": "#4b5563",
                                  "磁盘 C": "#eab308", "电池": "#2fa24c"}
            for label, val, pct in [
                ("CPU 占用", "%d%%" % sys_r["cpu_pct"], sys_r["cpu_pct"]),
                ("内存", "%.1f/%.1fGB %d%%" % (sys_r["mem_used"], sys_r["mem_total"], sys_r["mem_pct"]), sys_r["mem_pct"]),
                # 0.0.39：无电池台式机 pct=None（不画条），真电池才画条
                # 0.0.40：磁盘行独立成多盘 ▼ 切换（照旧控制台 disks[] 行为），见 GPU 行后
                ("电池", sys_r["battery"], sys_r.get("battery_pct")),
            ]:
                lb = QLabel(label)
                lb.setStyleSheet("color:#a9b1c1; font-size:11px; background:transparent;")
                val_lb = QLabel(val)
                # 0.0.68：数值行回到单行（0.0.67 改折行＝回归，老板圈红）；
                # 文案已压缩成「已用/总量GB 百分比」短写法，300 宽放得下
                val_lb.setProperty("xj3_single_line", True)
                val_col = "#1a7f4b"
                if pct is None:
                    val_col = "#a9b1c1"
                elif label == "电池":
                    # 0.0.40 老板令：电池绿为常态，<20% 琥珀、<5% 才红
                    if pct <= 5:
                        val_col = "#dc2626"
                    elif pct <= 20:
                        val_col = "#d97706"
                elif pct > 95:
                    val_col = "#dc2626"
                elif pct > 90:
                    val_col = "#b45309"
                elif pct >= 80:
                    val_col = "#d97706"
                val_lb.setStyleSheet("color:%s; font-size:13px; background:transparent; border:none;" % val_col)
                vl = QHBoxLayout()
                vl.setContentsMargins(0, 0, 0, 0)
                vl.addWidget(lb, 1)
                vl.addWidget(val_lb)
                hl = QWidget()
                hl.setLayout(vl)
                hl.setStyleSheet("background:transparent;")
                sys_lbls.append(hl)
                if pct is None:
                    continue   # 外接电源/无电池：不画条（没有可以按占用填的数）
                pb = QProgressBar()
                pb.setRange(0, 100)
                pb.setValue(pct)
                pb.setTextVisible(False)
                pb.setFixedHeight(6)
                bar_col = _metric_bar_colors.get(label, "#1a7f4b")
                if pct is not None:
                    if label == "电池":
                        if pct <= 5:
                            bar_col = "#e0433f"
                        elif pct <= 20:
                            bar_col = "#eab308"
                    elif pct > 95:
                        bar_col = "#e0433f"
                    elif pct >= 80:
                        bar_col = "#eab308"
                pb.setStyleSheet(
                    "QProgressBar { background: rgba(255,255,255,0.08);"
                    " border-radius: 3px; }"
                    "QProgressBar::chunk { background: %s; border-radius: 3px;"
                    " min-width: 2px; }"   # 0.0.39：≥1% 时条至少 2px 可见
                    % bar_col)
                sys_lbls.append(pb)
            # 磁盘行（0.0.40 照旧控制台多盘 ▼ 切换：disks[] 单行+菜单选盘，
            # 选择记忆 disk_letter；默认首盘 C:）
            disks = sys_r.get("disks") or []
            if len(disks) >= 2:   # 0.0.50：多盘才放切换器，单盘走「仅此一盘」文案
                sel_letter = self._cache.get("disk_letter")
                dnames = [d["name"] for d in disks]
                if sel_letter not in dnames:
                    sel_letter = dnames[0]
                dl = QPushButton("磁盘 (%s) ▾" % sel_letter)   # 0.0.50：显性触发器（旧 10px 灰 ▼ 肉眼不可见）
                dl.setCursor(Qt.CursorShape.PointingHandCursor)
                dl.setToolTip("点击切换盘符（C/D/E/F…）")
                dl.setStyleSheet(
                    "QPushButton { background:transparent; border:none;"
                    " color:#a9b1c1; font-size:11px; text-align:left;"
                    " padding:0 2px; }"
                    "QPushButton:hover { color:#c9ced8;"
                    " background:rgba(255,255,255,0.05); }")
                dval = QLabel("")
                # 0.0.68：磁盘数值行同回单行（文案在刷新处压缩）
                dval.setProperty("xj3_single_line", True)
                dval.setStyleSheet("color:#e5e7eb; font-size:13px;"
                                   "background:transparent; border:none;")
                dv = QVBoxLayout()
                dv.setContentsMargins(0, 0, 0, 0)
                dv.setSpacing(4)
                # 0.0.68：300 窄栏「按钮＋数值」同排放不下 → 拆上下两行：
                # 第一行＝磁盘切换按钮，第二行＝数值
                dv.addWidget(dl, 0)
                dv.addWidget(dval, 0)
                hl2 = QWidget()
                hl2.setLayout(dv)
                hl2.setStyleSheet("background:transparent; border:none;")
                dbar = QProgressBar()
                dbar.setRange(0, 100)
                dbar.setTextVisible(False)
                dbar.setFixedHeight(6)
                dbar.setStyleSheet(
                    "QProgressBar { background: rgba(255,255,255,0.08);"
                    " border-radius: 3px; }"
                    "QProgressBar::chunk { background: #eab308;"
                    " border-radius: 3px; min-width: 2px; }")

                def _disk_apply(letter):
                    dsel = [d for d in disks if d["name"] == letter]
                    if not dsel:
                        return
                    d = dsel[0]
                    dl.setText("磁盘 (%s) ▾" % d["name"])
                    dval.setText("%.0f/%.0fGB %d%%"
                                 % (d["used"], d["total"], d["pct"]))
                    c = "#e0433f" if d["pct"] > 95 else "#eab308"
                    dbar.setValue(d["pct"])
                    dbar.setStyleSheet(
                        "QProgressBar { background: rgba(255,255,255,0.08);"
                        " border-radius: 3px; }"
                        "QProgressBar::chunk { background: %s;"
                        " border-radius: 3px; min-width: 2px; }" % c)

                _disk_apply(sel_letter)
                dmenu = QMenu(dl)
                dmenu.setStyleSheet(
                    "QMenu { background:#22262e; border:1px solid #2f3540; }"
                    "QMenu::item { padding:5px 14px; color:#c9ced8; }"
                    "QMenu::item:selected { background:#2f6fed; color:#ffffff; }")
                for d in disks:
                    act = dmenu.addAction("%s  %.0fGB / %.0fGB (%d%%)"
                                          % (d["name"], d["used"],
                                             d["total"], d["pct"]))
                    act.setData(d["name"])

                def _disk_pick(act):
                    letter = act.data()
                    if letter:
                        self._cache["disk_letter"] = letter
                        save_cache(self._cache)
                        _disk_apply(letter)
                        self._toasts.push("磁盘已切换：%s" % letter)

                dmenu.triggered.connect(_disk_pick)

                def _open_disk_menu():
                    dmenu.exec(dl.mapToGlobal(QPoint(0, dl.height())))

                dl.clicked.connect(_open_disk_menu)
                self._disk_menu = dmenu   # 保活
                sys_lbls.insert(4, hl2)
                sys_lbls.insert(5, dbar)
            elif sys_r.get("ok") and disks:
                # 0.0.50 老板令：只有一个盘时不放点了没反应的 ▼，如实标注
                only = QLabel("磁盘 (%s) · 仅此一盘" % disks[0]["name"])
                only.setStyleSheet("color:#a9b1c1; font-size:11px;"
                                   "background:transparent; border:none;")
                sys_lbls.insert(4, only)
            # 0.0.38：GPU 温度真读（nvidia-smi 直读＋5 分钟缓存），读不到如实写原因
            g = _ds.gpu_temp_source()
            if g.get("ok"):
                gl = QLabel("GPU 温度  %d℃ · 占用 %d%%"
                            % (g["temp"], g.get("util", 0)))
                gl.setProperty("xj3_single_line", True)   # 0.0.68：GPU 行回单行（实测 300 宽放得下）
            else:
                gl = QLabel("GPU 温度  " + g.get("error", "不可用"))
            gl.setStyleSheet("color:#98a2b3; font-size:12px; background:transparent;")
            sys_lbls.append(gl)
        else:
            err = QLabel("系统状态拿不到：%s" % sys_r.get("error", ""))
            err.setStyleSheet("color:#98a2b3; background:transparent;")
            sys_lbls.append(err)
        # ---- 0.0.74 DeepSeek 余额/今日已用行（官方 /user/balance，
        # 60 秒自动刷新＋⟳ 手动；数据进桌宠泡泡队列与预警）----
        _bl_row = QWidget()
        _blv = QHBoxLayout()
        _blv.setContentsMargins(0, 0, 0, 0)
        _bl_lb = QLabel("DeepSeek 余额")
        _bl_lb.setStyleSheet("color:#a9b1c1; font-size:11px;"
                             "background:transparent;")
        self._bal_val = QLabel("待刷新")
        self._bal_val.setProperty("xj3_single_line", True)
        self._bal_val.setStyleSheet("color:#e5e7eb; font-size:12px;"
                                    "background:transparent;")
        _bl_btn = QPushButton("⟳")
        _bl_btn.setFixedSize(20, 18)
        _bl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        _bl_btn.setToolTip("立即刷新余额（官方 /user/balance）")
        _bl_btn.setStyleSheet(
            "QPushButton { background:transparent; border:none;"
            " color:#a9b1c1; font-size:12px; padding:0; }"
            "QPushButton:hover { color:#e5e7eb; }")
        _blv.addWidget(_bl_lb, 1)
        _blv.addWidget(self._bal_val)
        _blv.addWidget(_bl_btn)
        _bl_row.setLayout(_blv)
        _bl_row.setStyleSheet("background:transparent;")
        sys_lbls.append(_bl_row)
        self._bal_btn = _bl_btn
        self._bal_btn.clicked.connect(self._billing_refresh_async)
        c4 = _glass_card("c4", "系统状态", "状态", sys_lbls)

        # ---- 卡 5 MESH 调度（真数据 mesh_tasks.json）----
        mesh_r = _ds.mesh_dispatch_source()
        mesh_lbls = []
        self._mesh_w = {}
        self._mesh_recent = []
        if mesh_r.get("ok"):
            for tag, key in [("排队", "queued"), ("已派发", "dispatched"),
                             ("完成", "done"), ("死信", "dead")]:
                lb = QLabel("%s %d" % (tag, mesh_r[key]))
                lb.setStyleSheet("color:#c9ced8; font-size:12px; background:transparent;")
                mesh_lbls.append(lb)
                self._mesh_w[key] = lb
            btn_mesh = QPushButton("⚡ 派发测试任务")
            btn_mesh.setFixedHeight(32)
            btn_mesh.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_mesh.setStyleSheet(
                "QPushButton { background:#2f6fed; border:none; border-radius:8px;"
                " color:#ffffff; font-size:12px; }"
                "QPushButton:hover { background:#4d86ff; }")
            btn_mesh.clicked.connect(self._mesh_dispatch)   # 0.0.36 真派发
            mesh_lbls.append(btn_mesh)
            for t in (mesh_r.get("recent") or [])[-6:]:
                lb = QLabel("%s · %s → %s" % (t["action"], t["status"], t["target"]))
                lb.setStyleSheet("color:#98a2b3; font-size:11px; background:transparent;")
                mesh_lbls.append(lb)
                self._mesh_recent.append(lb)
        else:
            err = QLabel("MESH 调度数据拿不到：%s" % mesh_r.get("error", ""))
            err.setWordWrap(True)
            err.setStyleSheet("color:#98a2b3; background:transparent;")
            mesh_lbls.append(err)
        c5 = _glass_card("c5", "MESH 调度", "状态", mesh_lbls)

        # ---- 卡 6 天气（0.0.40 照旧网页控制台 1:1 复刻：大温度+44px 图标同行、
        # 描述胶囊、湿度/风力图标行、1px 分隔线、五列等宽五天预报；
        # 城市切换/数据源行为我们独有保留）----
        wx_city = self._cache.get("weather_city") or "长沙"
        wx_r = _ds.weather_source(wx_city)
        wx_lbls = []
        city_btn = QPushButton("")   # 0.0.63 乙案：城市名回按钮，与数据源并一行（不再重复两行）
        city_btn.setFixedHeight(24)
        city_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        city_btn.setToolTip("点击切换城市（手动输入或 IP 自动定位）")
        city_btn.setStyleSheet(
            "QPushButton { background:transparent; border:none; color:#a9b1c1;"
            " font-size:11px; text-align:left; padding:0 2px; }"
            "QPushButton:hover { color:#c9ced8;"
            " background:rgba(255,255,255,0.05); }")
        city_btn.clicked.connect(self._wx_city_dialog)
        src_lb = QLabel("")
        src_lb.setStyleSheet("color:#98a2b3; font-size:10px;"
                             "background:transparent; border:none;")
        hdr_row = QWidget()   # 0.0.63 乙案：城市＋数据源并一行（左城市钮/右来源·模式）
        hh = QHBoxLayout(hdr_row)
        hh.setContentsMargins(0, 0, 0, 0)
        hh.setSpacing(6)
        hh.addWidget(city_btn, 1)
        hh.addWidget(src_lb, 0, Qt.AlignmentFlag.AlignRight
                     | Qt.AlignmentFlag.AlignVCenter)
        hdr_row.setStyleSheet("background:transparent; border:none;")
        note = QLabel("")
        note.setWordWrap(True)
        note.setStyleSheet("color:#d97706; font-size:10px;"
                           "background:transparent; border:none;")
        # 0.0.47 老板令：定位失败时的显式「手动选城市」按钮（一眼可见，不藏）
        manual_btn = QPushButton("手动选城市")
        manual_btn.setFixedHeight(28)
        manual_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        manual_btn.setToolTip("定位失败时点这里，从常用城市里直接选")
        manual_btn.setStyleSheet(
            "QPushButton { background:#2f6fed; border:none; border-radius:8px;"
            " color:#ffffff; font-size:12px; }"
            "QPushButton:hover { background:#4d86ff; }")
        manual_btn.setVisible(False)
        manual_btn.clicked.connect(self._wx_city_dialog)
        # 温度行：左大字 34px/650/右 44px 图标（旧 .v0-weather-row 同款排布）
        big = QLabel("")
        bf = QFont(win_base_font := self.font())
        bf.setPointSizeF(31)   # ≈41px @150%（0.0.63 乙案：核心温度加大）
        bf.setWeight(QFont.Weight.DemiBold)
        bf.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 97.0)
        big.setFont(bf)
        big.setStyleSheet("color:#e5e7eb; background:transparent; border:none;")
        big_icon = QLabel("")
        big_icon.setFixedSize(44, 44)
        big_icon.setStyleSheet("background:transparent; border:none;")
        big_icon.setAlignment(Qt.AlignmentFlag.AlignBottom
                              | Qt.AlignmentFlag.AlignRight)
        temp_row = QWidget()
        tr = QHBoxLayout(temp_row)
        tr.setContentsMargins(0, 2, 0, 0)
        tr.setSpacing(10)
        tr.addWidget(big, 1)
        tr.addWidget(big_icon)
        temp_row.setStyleSheet("background:transparent; border:none;")
        # 0.0.63 乙案：胶囊退役——「天气词 · 今日 H/L」并入温度行下小字
        desc = QLabel("")
        desc.setAlignment(Qt.AlignmentFlag.AlignLeft)
        desc.setStyleSheet(
            "color:#c9ced8; font-size:12px; background:transparent;"
            "border:none;")
        # 0.0.63 乙案指标条：体感/湿度/风 三枚（值在上、标签在下，浅底条）
        stats_vals, stats_row_w = [], []
        for _k in ("体感", "湿度", "风"):
            v = QLabel("--")
            v.setProperty("xj3_single_line", True)
            v.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            v.setStyleSheet("color:#e6e9ef; font-size:12px;"
                            " font-family:Consolas,'Courier New',monospace;"
                            "background:transparent; border:none;")
            k_lb = QLabel("风 km/h" if _k == "风" else _k)
            k_lb.setProperty("xj3_single_line", True)
            k_lb.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            k_lb.setStyleSheet("color:#8f99a9; font-size:10px;"
                               "background:transparent; border:none;")
            scol = QWidget()
            sv = QVBoxLayout(scol)
            sv.setContentsMargins(0, 0, 0, 0)
            sv.setSpacing(1)
            sv.addWidget(v)
            sv.addWidget(k_lb)
            scol.setStyleSheet("background:transparent; border:none;")
            stats_row_w.append(scol)
            stats_vals.append(v)
        stats_row = QWidget()
        sr = QHBoxLayout(stats_row)
        sr.setContentsMargins(6, 6, 6, 6)
        sr.setSpacing(0)
        for _scol in stats_row_w:
            sr.addWidget(_scol, 1)
        stats_row.setStyleSheet(
            "background:rgba(255,255,255,0.04); border:none;"
            "border-radius:10px;")
        # 1px 分隔线（旧 .v0-forecast border-top）
        sep = QWidget()
        sep.setFixedHeight(1)
        sep.setStyleSheet("background:rgba(255,255,255,0.08); border:none;")
        # 五天：五列等宽网格（列内：星期→图标→高/低温，居中）
        fc = QWidget()
        fg = QGridLayout(fc)
        fg.setContentsMargins(0, 8, 0, 0)
        fg.setHorizontalSpacing(4)
        fg.setVerticalSpacing(0)
        day_lbs, day_icons, day_his, day_los, day_rows = [], [], [], [], []
        for _i in range(5):
            col = QWidget()
            cv = QVBoxLayout(col)
            cv.setContentsMargins(0, 0, 0, 0)
            cv.setSpacing(3)
            cv.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            day_lb = QLabel("")
            day_lb.setStyleSheet("color:#a9b1c1; font-size:11px;"
                                 "background:transparent; border:none;")
            day_lb.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            il = QLabel("")
            il.setFixedSize(18, 18)
            il.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            il.setStyleSheet("background:transparent; border:none;")
            hi = QLabel("")   # 0.0.63 乙案：高/低两行堆叠（各占一行，永不被列宽换行）
            hi.setProperty("xj3_single_line", True)
            hi.setStyleSheet("color:#e5e7eb; font-size:12px;"
                             " font-family:Consolas,'Courier New',monospace;"
                             "background:transparent; border:none;")
            hi.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            lo = QLabel("")   # 低温灰 #9aa7bd（对卡底 #22262e ≈6.0:1 ≥4.5）
            lo.setProperty("xj3_single_line", True)
            lo.setStyleSheet("color:#9aa7bd; font-size:12px;"
                             " font-family:Consolas,'Courier New',monospace;"
                             "background:transparent; border:none;")
            lo.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            cv.addWidget(day_lb)
            cv.addWidget(il)
            cv.addWidget(hi)
            cv.addWidget(lo)
            col.setStyleSheet("background:transparent; border:none;")
            fg.addWidget(col, 0, _i)
            day_rows.append(col)
            day_icons.append(il)
            day_lbs.append(day_lb)
            day_his.append(hi)
            day_los.append(lo)
        fc.setStyleSheet("background:transparent; border:none;")
        err = QLabel("")
        err.setWordWrap(True)
        err.setStyleSheet("color:#98a2b3; font-size:12px;"
                          "background:transparent; border:none;")
        retry = QPushButton("重试")
        retry.setFixedHeight(28)
        wx_lbls.append(hdr_row)
        wx_lbls.append(note)
        wx_lbls.append(manual_btn)
        wx_lbls.append(temp_row)
        wx_lbls.append(desc)
        wx_lbls.append(stats_row)
        wx_lbls.append(sep)
        wx_lbls.append(fc)
        wx_lbls.append(err)
        wx_lbls.append(retry)
        retry.clicked.connect(lambda: self._wx_apply(
            self._cache.get("weather_city") or "长沙"))
        self._wx_mode = self._cache.get("weather_mode", "")
        self._wx_w = {"city": city_btn, "src": src_lb, "note": note,
                      "manual": manual_btn, "big": big, "big_icon": big_icon,
                      "desc": desc, "vals": stats_vals, "temp_row": temp_row,
                      "stats_row": stats_row, "sep": sep, "fc": fc,
                      "rows": day_rows, "days": day_lbs, "icons": day_icons,
                      "his": day_his, "los": day_los,
                      "err": err, "retry": retry}
        self._wx_apply(wx_city, result=wx_r)
        c6 = _glass_card("c6", "天气", "状态", wx_lbls)
        # 0.0.36 IP 自动定位（首次无 weather_city 时后台探测并记忆；
        # 线程只写标志位，UI 刷新走主线程 QTimer 轮询，不跨线程摸控件）
        self._wx_auto = False
        if "weather_city" not in self._cache:
            import threading
            self._wx_loc_result = "pending"

            def _auto_locate():
                import data_sources as _ds2
                self._wx_loc_result = _ds2.ip_locate_city()

            threading.Thread(target=_auto_locate, daemon=True).start()

            def _poll_loc():
                r = getattr(self, "_wx_loc_result", "pending")
                if r == "pending":
                    return
                self._loc_timer.stop()
                # 0.0.48 修：ip_locate_city 自 0.0.47 起返回字典，这里只取
                # 城市名——0.0.47/48 曾把整个字典当城市名传下去，被
                # weather_source 静默吞掉，默认启动路径永远没有「自动定位」标记
                city = r.get("city") if isinstance(r, dict) else r
                self._wx_auto_done(city)

            self._loc_timer = QTimer(self)
            self._loc_timer.timeout.connect(_poll_loc)
            self._loc_timer.start(300)

        # ---- 卡 7 回收站（0.0.37 软删 30 天）----
        _ds.todo_recycle_cleanup()   # 启动顺带清到期（唯一物理删除点，轻量）
        rcy_rows, rcy_total = _ds.todo_recycle_list(8)
        rcy_lbls = []
        rcy_head = QLabel("已软删 %d 条（每条各 30 天倒计时，到期真删）" % rcy_total)
        rcy_head.setStyleSheet("color:#98a2b3; font-size:10px;"
                               "background:transparent;")
        rcy_lbls.append(rcy_head)
        self._recycle_slots = []
        for _i in range(8):
            rw = QWidget()
            rh = QHBoxLayout(rw)
            rh.setContentsMargins(0, 0, 0, 0)
            rh.setSpacing(6)
            rlb = QLabel("")
            rlb.setStyleSheet("color:#c9ced8; font-size:12px;"
                              "background:transparent;")
            rbtn = QPushButton("恢复")
            rbtn.setFixedHeight(22)
            rbtn.setFixedWidth(52)
            rbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            rbtn.setStyleSheet(
                "QPushButton { background:rgba(255,255,255,0.08); border:none;"
                " border-radius:6px; color:#c9ced8; font-size:11px; }"
                "QPushButton:hover { background:rgba(255,255,255,0.14); }")
            rbtn.setToolTip("放回待办列表，倒计时取消")
            rbtn.clicked.connect(lambda _c=False, _i=_i:
                                 self._on_recycle_slot(_i))
            rh.addWidget(rlb, 1)
            rh.addWidget(rbtn)
            rw.setVisible(False)
            rcy_lbls.append(rw)
            self._recycle_slots.append((rw, rlb, rbtn))
        self._recycle_empty = QLabel(
            "回收站是空的——删掉的待办在这里躺 30 天，到期自动真删")
        self._recycle_empty.setWordWrap(True)
        self._recycle_empty.setStyleSheet("color:#98a2b3; font-size:11px;"
                                          "background:transparent;")
        rcy_lbls.append(self._recycle_empty)
        self._recycle_total_lbl = rcy_head
        c7 = _glass_card("c7", "回收站", "状态", rcy_lbls)
        self._recycle_refresh()
        # ---- 卡 8 记忆（0.0.52 Q20：记忆三件套入口回归——dock 退役后断线） ----
        mem_lbls = []
        self._mem_status_lbl = QLabel("记忆服务检测中…")
        self._mem_status_lbl.setWordWrap(True)
        self._mem_status_lbl.setStyleSheet("color:#e5e7eb; font-size:12px;"
                                           "background:transparent;"
                                           "border:none;")
        mem_lbls.append(self._mem_status_lbl)
        self._mem_start_btn = QPushButton("启动记忆服务")
        self._mem_start_btn.setFixedHeight(30)
        self._mem_start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mem_start_btn.setStyleSheet(
            "QPushButton { background:rgba(255,255,255,0.08); border:none;"
            " border-radius:6px; color:#c9ced8; font-size:11px; }"
            "QPushButton:hover { background:rgba(255,255,255,0.14); }")
        self._mem_start_btn.setToolTip("无窗口拉起 F:\\Hindsight\\start.bat"
                                       "（约 8 秒就绪）")
        self._mem_start_btn.clicked.connect(self._start_memory)
        self._mem_start_btn.setVisible(False)   # 默认隐藏：服务健康时不放死按钮
        mem_lbls.append(self._mem_start_btn)
        mem_row = QHBoxLayout()
        mem_row.setSpacing(6)
        for txt, cb, tip in (
                ("清空记忆", self._clear_memory,
                 "高危：先停记忆服务再删数据（软熔断＋两道确认＋审计）"),
                ("删除单条", self._mem_pick_delete,
                 "先选一条记忆，走软熔断＋确认＋备份后单条删除")):
            b = QPushButton(txt)
            b.setFixedHeight(30)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton { background:rgba(255,255,255,0.08); border:none;"
                " border-radius:6px; color:#c9ced8; font-size:11px; }"
                "QPushButton:hover { background:rgba(255,255,255,0.14); }")
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, _cb=cb: _cb())
            mem_row.addWidget(b, 1)
        mem_row_w = QWidget()
        mem_row_w.setLayout(mem_row)
        mem_row_w.setStyleSheet("background:transparent; border:none;")
        mem_lbls.append(mem_row_w)
        c8 = _glass_card("c8", "记忆", "状态", mem_lbls)
        self._mem_card_refresh()
        # 0.0.40：卡头状态点按真实状态（正常绿/缺失琥珀/出错红/未知灰）
        self._cards["c1"].set_dot("ok")
        self._cards["c2"].set_dot("ok" if todo.get("ok") else "warn")
        self._cards["c3"].set_dot("ok" if pi_online else "warn")
        self._cards["c4"].set_dot("ok" if sys_r.get("ok") else "error")
        self._cards["c5"].set_dot("ok" if mesh_r.get("ok") else "warn")
        self._cards["c6"].set_dot("ok" if wx_r.get("ok")
                                  else ("unknown" if wx_r.get("source") == "无"
                                        else "warn"))
        self._cards["c7"].set_dot("ok")
        self._cards["c8"].set_dot("ok" if self._mem_total is not None
                                  else "warn")

        # ---- 卡 9 每日简报（0.0.63 形态 A：日期＋三态＋Top3，点开右区看全文）----
        import briefing as _bf_mod
        self._brief = _bf_mod
        self._startup_mode = mode
        brief_lbls = []
        brief_date = QLabel(time.strftime("%Y-%m-%d"))
        brief_date.setProperty("xj3_single_line", True)
        brief_date.setStyleSheet("color:#a9b1c1; font-size:11px;"
                                 "background:transparent; border:none;")
        brief_lbls.append(brief_date)
        self._brief_status = QLabel("")
        self._brief_status.setWordWrap(True)
        self._brief_status.setStyleSheet("color:#98a2b3; font-size:11px;"
                                         "background:transparent;"
                                         " border:none;")
        brief_lbls.append(self._brief_status)
        self._brief_rows = []
        for _i in range(3):
            rl = QLabel("")
            # 0.0.67：Top3 允许折行——300 窄栏不再被长标题撑爆
            rl.setWordWrap(True)
            rl.setStyleSheet("color:#c9ced8; font-size:12px;"
                             "background:transparent; border:none;")
            rl.setVisible(False)
            brief_lbls.append(rl)
            self._brief_rows.append(rl)
        brief_btns = QWidget()
        bbh = QHBoxLayout(brief_btns)
        bbh.setContentsMargins(0, 0, 0, 0)
        bbh.setSpacing(6)
        self._brief_open_btn = QPushButton("看全文")
        self._brief_open_btn.setFixedHeight(26)
        self._brief_open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._brief_open_btn.setToolTip("在右区「简报」页签看今天的全文")
        self._brief_open_btn.setStyleSheet(
            "QPushButton { background:rgba(255,255,255,0.08); border:none;"
            " border-radius:8px; color:#c9ced8; font-size:12px; }"
            "QPushButton:hover { background:rgba(255,255,255,0.14); }")
        self._brief_open_btn.clicked.connect(
            lambda _c=False: self._brief_open_full())
        self._brief_go_btn = QPushButton("立即生成")
        self._brief_go_btn.setFixedHeight(26)
        self._brief_go_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._brief_go_btn.setToolTip("现在就采一遍信源生成今日简报"
                                      "（每天上限 60 次模型调用，超了自动停）")
        self._brief_go_btn.setStyleSheet(
            "QPushButton { background:#2f6fed; border:none;"
            " border-radius:8px; color:#ffffff; font-size:12px; }"
            "QPushButton:hover { background:#4d86ff; }"
            "QPushButton:disabled { background:#3a404d; color:#8f99a9; }")
        self._brief_go_btn.clicked.connect(
            lambda _c=False: self._brief_run_async(manual=True))
        bbh.addWidget(self._brief_open_btn, 1)
        bbh.addWidget(self._brief_go_btn, 1)
        brief_lbls.append(brief_btns)
        c9 = _glass_card("c9", "每日简报", "状态", brief_lbls)
        self._brief_apply_state()
        # 开机补跑（今日没生成为准）＋每 10 分钟跨天轮询；
        # 探针/离屏/演示模式自动跳过真管线（不花预算）
        QTimer.singleShot(6000, self._brief_maybe_autorun)
        self._brief_timer = QTimer(self)
        self._brief_timer.timeout.connect(self._brief_rollover_check)
        self._brief_timer.start(600000)

        lw.addWidget(c1)
        lw.addWidget(c2)
        lw.addWidget(c3)
        lw.addWidget(c4)
        lw.addWidget(c5)
        lw.addWidget(c6)
        lw.addWidget(c7)
        lw.addWidget(c8)
        lw.addWidget(c9)
        # 0.0.37：启动应用记住的卡片顺序（card_order_v2；缓存缺的新卡并入队尾）
        _order = self._merged_card_order()
        if _order != ["c1", "c2", "c3", "c4", "c5", "c6", "c7", "c8", "c9"]:
            self._apply_card_order(_order)
        lw.addStretch(1)
        # 0.0.26：左栏整列滚动的前提——wrap 有真实内容高度（QFrame 无自然
        # sizeHint，不设就被 widgetResizable 压回视口高，滚动条恒 0）
        left_wrap.setMinimumHeight(left_wrap.sizeHint().height())
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setMinimumWidth(300)   # 0.0.26：左栏可拖宽（300~窗口 55%），记忆 sidebar_w_v2
        left_scroll.setStyleSheet(
            "QScrollArea { background:#1b1e24; border:none; }"
            "QScrollArea::vertical { width:8px; margin:4px 2px; background:transparent; }"
            "QScrollArea::vertical::handle { background:rgba(200,206,216,70);"
            "  border-radius:4px; }"
            "QScrollArea::vertical::handle:hover { background:rgba(200,206,216,140); }"
            "QScrollArea::vertical::add-line, QScrollArea::vertical::sub-line"
            " { height:0px; }")
        left_scroll.viewport().setAutoFillBackground(False)   # 0.0.27：视口不刷灰底
        left_scroll.viewport().setStyleSheet("background:transparent;")
        left_scroll.setWidget(left_wrap)
        self._left_scroll = left_scroll   # 0.0.52 Q19：视图菜单滚动定位用
        # 0.0.39：列滚动时强制待办卡重绘（防部分区域残影——老板截图一帧没刷全）
        left_scroll.verticalScrollBar().valueChanged.connect(
            lambda _v: self._cards["c2"].update())
        left_scroll.setMinimumWidth(300)   # 0.0.26：可拖宽下限 300（网页 MIN_W 同款）
        split = _FxSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(6)
        split.setChildrenCollapsible(False)
        split.addWidget(left_scroll)
        lay.addWidget(split, 1)

        # ================= 右区（#1b1e24，固定对话区）=================
        right = QWidget()
        right.setStyleSheet("background:#1b1e24;")
        # 0.0.39：右面板接「拖一条待办过来打开详情」
        right.setAcceptDrops(True)
        right.installEventFilter(self)
        self._right_panel = right
        right.setMinimumWidth(560)   # 0.0.27：右区最小可读宽（老板令：压到 560 不裁）
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)

        # ---- 顶部工具条（图标看得见、点出提示；动作下段接）----
        bar = QWidget()
        bar.setFixedHeight(52)
        bar.setStyleSheet("background:#1b1e24; border-bottom:1px solid #2a2f39;")
        bh = QHBoxLayout(bar)
        bh.setContentsMargins(16, 8, 16, 8)
        bh.setSpacing(8)
        # 0.0.29：标题位由粘滞标签栏（对话/待办/状态）替代——见 _right_stack 段
        bh.addStretch(1)
        # 0.0.51：旧「浏览器 TTS（降级）」是死 QLabel 没接线——换成真音色按钮，
        # 老板点名三音色（晓晓/云希/云扬），选择写 ui_cache tts_voice 重启保持
        self._tts_btn = QPushButton("音色：晓晓 ▾")
        self._tts_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tts_btn.setToolTip("点击切换朗读音色（晓晓/云希/云扬）")
        self._tts_btn.setStyleSheet(
            "QPushButton { color:#c9ced8; font-size:12px; background:#2a2f39;"
            " border:1px solid #343a46; border-radius:8px; padding:3px 10px; }"
            "QPushButton:hover { background:#323845; }")
        self._tts_menu = QMenu(self._tts_btn)
        self._tts_menu.setStyleSheet(
            "QMenu { background:#22262e; border:1px solid #2f3540; }"
            "QMenu::item { padding:5px 14px; color:#c9ced8; }"
            "QMenu::item:selected { background:#2f6fed; color:#ffffff; }")
        for _vn, _vid in self._TTS_VOICES:
            _act = self._tts_menu.addAction(_vn)
            _act.setData(_vid)
        self._tts_menu.triggered.connect(self._tts_pick_voice)
        self._tts_btn.clicked.connect(self._tts_open_menu)
        self._tts_apply_voice(self._cache.get("tts_voice"))
        bh.addWidget(self._tts_btn)
        bh.addStretch(1)
        TOOL_ICONS = [("麦克风", '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3"/>'),
                      ("扬声器", '<path d="M11 5 6 9H2v6h4l5 4z"/><path d="M15 9a4 4 0 0 1 0 6"/>'),
                      ("电源", '<path d="M12 2v10M18 5a8 8 0 1 1-12 0"/>'),
                      ("耳机", '<path d="M3 18v-6a9 9 0 0 1 18 0v6"/><rect x="3" y="14" width="4" height="7" rx="1"/><rect x="17" y="14" width="4" height="7" rx="1"/>'),
                      ("眼睛", '<path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/>'),
                      ("靶心", '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>'),
                      ("设置", '<circle cx="12" cy="12" r="3"/><path d="M19 12a7 7 0 0 0-9.6-6.5L8 4l-2 4-4 1a7 7 0 0 0 0 6l4 1 2 4a7 7 0 0 0 6.5-9.6"/>'),
                      ("铃铛", '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M10 21h4"/>'),
                      ("上传", '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/>'),
                      ("纸飞机", '<path d="M22 2 11 13M22 2 15 22l-4-9-9-4z"/>')]
        # 老板 2026-12-13 观感令：顶栏圆形图标去掉描边圈与悬停亮圈，
        # 悬停只把图标提亮（#c9ced8 → #e5e7eb），不出现底色块与描边环。
        class _ToolBtn(QPushButton):
            def __init__(self, d, parent=None):
                super().__init__(parent)
                self._d = d

            def enterEvent(self, e):
                self.setIcon(_svg_icon_pm(self._d, "#e5e7eb", 16))
                super().enterEvent(e)

            def leaveEvent(self, e):
                self.setIcon(_svg_icon_pm(self._d, "#c9ced8", 16))
                super().leaveEvent(e)

        for name, path_d in TOOL_ICONS:
            tb = _ToolBtn(path_d)
            tb.setFixedSize(28, 28)   # 0.0.27：34→28（右区最小宽压到 560）
            tb.setCursor(Qt.CursorShape.PointingHandCursor)
            if name == "扬声器":   # 0.0.51：扬声器=朗读最后一条 AI 回复（真接线）
                tb.setToolTip("朗读最后一条 AI 回复（%s）"
                              % self._tts_voice_name(self._tts_voice_id))
                tb.clicked.connect(lambda _c=False: self._tts_speak_last())
            else:
                tb.setToolTip(name + "（动作下一段接线）")
                tb.clicked.connect(
                    lambda _c=False, n=name: self._toasts.push(
                        "%s：动作下一段接线（本段只做入口）" % n))
            tb.setIcon(_svg_icon_pm(path_d, "#c9ced8", 16))
            tb.setIconSize.__call__(tb.iconSize())
            tb.setStyleSheet(
                "QPushButton { background:transparent; border:none;"
                " border-radius:17px; }")
            bh.addWidget(tb)
        st = QLabel("● 未知")
        st.setMinimumWidth(1)   # 0.0.27：允许压缩
        st.setStyleSheet("color:#a9b1c1; font-size:12px; background:transparent;")
        bh.addWidget(st)
        rv.addWidget(bar)

        # ---- 消息流（ChatPage 真链路：本地 Ollama+记忆召回+去网上查）----
        # 0.0.84 C3：模型选择从 ui_cache qt_chat_model 恢复；变更即落盘
        self._chat_page = ChatPage(
            theme_name="dark",
            model=(self._cache or {}).get("qt_chat_model"))
        self._chat_page.model_changed.connect(self._chat_model_changed)
        # 0.0.69 桌宠状态联动：真实聊天信号 → 桌宠姿势（离屏无桌宠时空操作）
        self._chat_page.sent_sig.connect(lambda: self._pet_notify("think"))
        self._chat_page.phase_sig.connect(self._pet_phase)
        self._chat_page._done.connect(self._pet_chat_result)
        self._chat_page._hitl_ask.connect(self._chat_hitl_ask)
        self._chat_page.plan_confirm_sig.connect(self._chat_plan_confirm)
        if mode == "empty":
            self._chat_page.set_empty("还没聊过（空态演示）——在下面输入框说一句话试试")
        elif mode == "error":
            self._chat_page.set_error_state("出错（演示）：示例错误——点「重试」再试一次")
        # 0.0.29 粘滞标签栏：三页签（对话/待办/状态）插到工具条最左，内容跟随切换
        todo_view = self._build_todo_view(todo)
        status_view = self._build_status_view(devices, pool)
        self._right_stack = QStackedWidget()
        self._right_stack.addWidget(self._chat_page)
        self._right_stack.addWidget(todo_view)
        self._right_stack.addWidget(status_view)
        # 0.0.63：右区第 4 页「简报」（形态 A 全文页）；0.0.67：切到本页自动加载
        self._brief_view = _BriefView()
        self._brief_view._load_cb = lambda view: self._brief_load_into(view)
        self._brief_view.setStyleSheet(
            "QTextBrowser { background:#1b1e24; border:none;"
            " color:#e6e9ef; font-size:13px; padding:16px; }")
        self._right_stack.addWidget(self._brief_view)
        # 0.0.65：右区第 5 页「今天」（老板 1B：打开第一眼）——开页时经
        # showEvent 拉新；数据全复用现有数据源（待办/天气/系统/简报状态）
        self._today_view = _TodayView()
        self._today_view._refresh_cb = lambda view: self._today_refresh(view)
        self._right_stack.addWidget(self._today_view)
        # 0.0.39：待办详情页（拖左栏行到右侧打开；不在页签里，由拖放进入）
        self._todo_detail = self._build_todo_detail()
        self._right_stack.addWidget(self._todo_detail)
        self._gooey = GooeyTabBar(["对话", "待办", "状态", "简报", "今天"],
                                  self._right_stack)
        # 0.0.65：开机默认落在「今天」（老板拍板 1B＝打开第一眼；点对话即回）
        self._gooey.setCurrent(4)
        bh.insertWidget(0, self._gooey)
        rv.addWidget(self._right_stack, 1)
        split.addWidget(right)      # 2026-12-13 确诊缺失行：右区整块挂进 central（拆分器右格）
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        # 0.0.57（老板实测反馈「最窄还是太宽」）：最窄降回 300（0.0.26 旧口径），
        # 不切字改由「内容自适应」承担——卡片里所有长文本标签一律 wordWrap，
        # 窄宽时换行/收窄，不被右缘硬切（0.0.53 的动态 486 下限退役）。
        # 0.0.59（老板实测）：数值行（内存/磁盘/电池/GPU）一律单行不换行——
        # 带 xj3_single_line 属性的标签跳过本遍历。
        for _c in self._cards.values():
            for _lb in _c.findChildren(QLabel):
                if _lb.property("xj3_single_line"):
                    continue
                if not _lb.wordWrap():
                    _lb.setWordWrap(True)
        _left_min = 300
        self._left_min_w = _left_min
        left_scroll.setMinimumWidth(_left_min)
        split._content_min = _left_min           # update_max 随窗口自适应下限
        split.setSizes([_left_min,
                        max(100, split.width() - _left_min
                            - split.handleWidth())])
        left_scroll.setMaximumWidth(max(_left_min,
                                        int(self.width() - 6 - 560)))
        self._left_split = split
        split._cache_cb = lambda w: (self._cache.__setitem__("sidebar_w_v2", int(w)),
                                     self._sw_save_timer.start())
        self._sw_save_timer = QTimer(self)
        self._sw_save_timer.setSingleShot(True)
        self._sw_save_timer.setInterval(400)
        self._sw_save_timer.timeout.connect(lambda: save_cache(self._cache))
        split.splitterMoved.connect(self._on_split_moved)
        sw = self._cache.get("sidebar_w_v2")
        if isinstance(sw, int) and sw >= _left_min:
            sw = min(sw, max(_left_min, int(self.width() * 0.55)))
            split.setSizes([sw, max(100, self.width() - sw
                                    - split.handleWidth())])
        elif isinstance(sw, int):
            # 低于最窄 300 的存值（坏值）夹到 300 并落盘
            split.setSizes([_left_min,
                            max(100, self.width() - _left_min
                                - split.handleWidth())])
            self._cache["sidebar_w_v2"] = _left_min
            save_cache(self._cache)
        # ---- 底栏：版本/服务行（自定义 QLabel 进 central 布局——确定性可见，
        #      替代被布局挤出的 QStatusBar；跨全宽、固定 26 高）----
        self._bottom_bar = QLabel("本机服务按需起停（对话走本地 Ollama 11434）｜ 版本 "
                                  + APP_VERSION)   # 0.0.27：文本缩短＋可压缩（原长文本最小宽 ~700 撑爆右区）
        self._bottom_bar.setObjectName("ovBottom")
        self._bottom_bar.setFixedHeight(26)
        self._bottom_bar.setMinimumWidth(1)
        self._bottom_bar.setStyleSheet(
            "QLabel#ovBottom { color:#a9b1c1; font-size:12px;"
            " background:#16181d; border-radius:8px; padding:0 12px; }")
        self._bottom_bar.setWordWrap(False)
        outer.addWidget(self._bottom_bar)
        self.setCentralWidget(central)
        self._toasts = ToastStack(self)   # 0.0.25 卡片式通知（statusBar 提示改版）
        # 0.0.28 径向菜单动作 → 卡片通知
        self._chat_page.radial_picked.connect(
            lambda t: self._toasts.push(t + "：动作下一段接线（本段只做入口）"))
        # 0.0.34 滚动条滑动隐藏：所有 QScrollArea 自动挂 AutoHideScroll
        from PySide6.QtWidgets import QScrollArea as _QSA
        for _sa in self.findChildren(_QSA):
            AutoHideScroll(_sa, self)
        # 0.0.31 回溯撤销：删除待办 → 底部提示条（拖回撤销/5 秒确认/Ctrl+Z）
        self._undo_strip = UndoStrip(self)
        self._undo_strip.restore_requested.connect(self._on_todo_restore)
        self._undo_strip.confirm_requested.connect(self._on_todo_confirm)
        self._undo_strip.setGeometry(max(0, (self.width() - 620) // 2),
                                     self.height() - 100, 620, 44)
        self._undo_sc = QShortcut(QKeySequence("Ctrl+Z"), self)
        self._undo_sc.activated.connect(self._on_ctrl_z_undo)

        self.show_elapsed_ms = (time.perf_counter() - self._t_ui0) * 1000.0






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

    # ---------- 面板高度（左窄右宽后 dock 退役：整页滚动，高度钩子改空转） ----------
    def _fit_dock_height(self, key, target):
        """左窄右宽重排后每页独立滚动，无需再按内容调 dock 高度——
        保留函数签名让 refresh 链零改动，函数体空转（2026-12-13）。"""
        return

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
        # 0.0.55：memory 分支删除——记忆三态与三入口已由左栏「记忆」卡（c8）
        # 承担（_mem_card_refresh），dock 分支随旧三态容器一并退役

    def _mem_panel_status(self, text):
        """记忆三件套的状态文案出口（0.0.52 起走左栏「记忆」卡 _MemCardPanel）。"""
        panel = getattr(self, "_mem_panel", None)
        if panel is not None:
            panel.set_status(text)

    def _mem_card_refresh(self):
        """0.0.52 Q20：记忆卡刷新（三态：健康=条数＋最近条｜没开=说明＋启动
        按钮｜错误=原因原文）。同时维护 _mem_total（清空记忆流程的条数依据）。
        XJ3_QT_MEM_DOWN=1 → 模拟没开（探针/取证安全路）。"""
        import data_sources as ds
        r = ds.memory_source(force_down_sim=self._mem_sim)
        if r.get("ok"):
            self._mem_status_lbl.setText(r.get("text") or "服务健康")
            self._mem_start_btn.setVisible(False)
            if "c8" in self._cards:
                self._cards["c8"].set_dot("ok")
            self._mem_total = r.get("total")
        else:
            self._mem_status_lbl.setText(
                r.get("error") or "记忆服务没开（127.0.0.1:9077 无响应）")
            self._mem_start_btn.setVisible(True)
            if "c8" in self._cards:
                self._cards["c8"].set_dot("warn")
            self._mem_total = None

    def _mem_pick_delete(self):
        """0.0.52 Q20：「删除单条」的选条弹层——读 memory_page_source 前 50 条，
        选中一条后走未改动的 _delete_memory_item 老流程（软熔断→HITL 卡→
        二次确认→备份→单条删）。服务没开/库空都如实提示，不装假。"""
        import data_sources as ds
        r = ds.memory_page_source(limit=50, force_down_sim=self._mem_sim)
        if not r.get("ok"):
            self._mem_panel_status(r.get("error") or "记忆服务没开（9077 无响应）")
            return
        items = r.get("items") or []
        if not items:
            self._mem_panel_status("没有可删的记忆条目（库是空的）。")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("删除单条记忆 · 先选一条")
        dlg.setFixedWidth(480)
        v = QVBoxLayout(dlg)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)
        hint = QLabel("选中一条，点「删除这条」——之后还有两道确认，不会立刻删。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#a9b1c1; font-size:11px;"
                           "background:transparent;")
        v.addWidget(hint)
        lst = QListWidget(dlg)
        for it in items:
            text = str(it.get("text") or "")
            QListWidgetItem("%s  %s" % (it.get("ts_str") or "时间未知",
                                        text[:44].replace("\n", " ")), lst)
        v.addWidget(lst, 1)
        row = QHBoxLayout()
        delb = QPushButton("删除这条")
        delb.setFixedHeight(30)
        delb.setStyleSheet(
            "QPushButton { background:#2f6fed; border:none; border-radius:8px;"
            " color:#ffffff; font-size:12px; }"
            "QPushButton:hover { background:#4d86ff; }")
        cand = QPushButton("先不删")
        cand.setFixedHeight(30)
        cand.setStyleSheet(
            "QPushButton { background:rgba(255,255,255,0.08); border:none;"
            " border-radius:8px; color:#c9ced8; font-size:12px; }"
            "QPushButton:hover { background:rgba(255,255,255,0.14); }")
        row.addWidget(delb, 1)
        row.addWidget(cand, 1)
        v.addLayout(row)

        def _do_del():
            row_i = lst.currentRow()
            if row_i < 0:
                hint.setText("先在列表里选中一条。")
                return
            item = items[row_i]
            dlg.accept()
            self._delete_memory_item(item)   # 未改动的老流程（含两道确认）

        delb.clicked.connect(_do_del)
        cand.clicked.connect(dlg.reject)
        dlg.exec()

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
        """显式落盘：主题（窗口几何不再持久化——0.0.17 根治「布局记忆压小窗口」，
        ui_cache 里旧几何曾把窗口还原到 837 高导致内容被裁）。"""
        c = self._cache
        c["theme"] = self.theme_name
        c["saved_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        save_cache(c)
        return c

    def closeEvent(self, e):
        # 0.0.42：最小化状态下不落几何（x()/y()=-32000 会毒化下次启动）
        if not self.isMinimized():
            self._cache["win_box_v2"] = [self.x(), self.y(), self.width(),
                                         self.height()]
        save_cache(self._cache)   # 0.0.26：记住窗口尺寸/位置（坏值启动时丢弃）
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

    def _on_split_moved(self, pos, index):
        if index == 1:
            self._cache["sidebar_w_v2"] = int(pos)
            # 只在真拖动中落盘（初始化/程序性 moveSplitter 不写脏值）；
            # 松手由把手的 persist_sidebar 立即存，关窗时 closeEvent 兜底
            if getattr(self._left_split, "_dragging", False):
                self._sw_save_timer.start()

    # ---------- 0.0.37 回收站：二次确认 → 软删 30 天 → 恢复/到期真删 ----------
    def _formation_remove(self, tid):
        """从右侧待办页签（FormationList）摘掉一行并重排 _formation_idx。
        历史旧账：0.0.31 起这里调的 self._todo_grouped 从未赋值（槽异常被
        Qt 吞掉只在日志留 traceback），行其实一直没从视图消失——本次修对。"""
        row = self._todo_rows_by_id.pop(int(tid), None)
        fm = getattr(self, "_formation", None)
        if row is not None and fm is not None:
            fm.remove_row(row)
            for i, r in enumerate(fm.rows()):
                r._formation_idx = i

    def _formation_insert(self, tid):
        """放回右侧待办页签原位（_formation_idx 记录的位置）。"""
        row = self._todo_rows_by_id.get(int(tid))
        fm = getattr(self, "_formation", None)
        if row is None or fm is None:
            return
        idx = getattr(row, "_formation_idx", None)
        fm.insert_row(row, idx if isinstance(idx, int) else 0)
        for i, r in enumerate(fm.rows()):
            r._formation_idx = i

    def _handle_todo_delete(self, todo_id):
        import data_sources as ds
        tid = int(todo_id)
        pv = ds.todo_recycle_preview(tid)
        if not pv.get("ok"):
            self._toasts.push("删除失败：" + pv.get("error", "未知"))
            return
        box = QMessageBox(self)
        box.setWindowTitle("移入回收站")
        box.setText("移到回收站？\n「%s」将在 30 天后自动删除。"
                    % pv.get("title", ""))
        yes = box.addButton("移入回收站", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not yes:
            return
        r = ds.todo_move_to_recycle(tid)
        if not r.get("ok"):
            self._toasts.push("移入失败：" + r.get("error", "未知"))
            return
        self._formation_remove(tid)
        self._undo_strip.popup(tid, r.get("title", ""),
                               note="已移入回收站 #%d %s · 剩 %d 天"
                                    % (tid, r.get("title", ""),
                                       r.get("remain_days", 30)))
        self._recycle_refresh()

    def _on_todo_confirm(self, todo_id):
        """提示条拖回不足一半/超时＝确认留在回收站（30 天倒计时继续）。"""
        self._toasts.push("已在回收站：30 天后自动删除（Ctrl+Z 可恢复）")

    def _on_todo_restore(self, todo_id):
        import data_sources as ds
        r = ds.todo_restore_from_recycle(int(todo_id))
        if r.get("ok"):
            self._formation_insert(int(todo_id))
            self._toasts.push("已恢复 #%d（倒计时取消）" % int(todo_id))
            self._recycle_refresh()
        else:
            self._toasts.push("恢复失败：" + r.get("error", "未知"))

    def _on_ctrl_z_undo(self):
        import data_sources as ds
        r = ds.todo_recycle_latest()
        if r.get("ok"):
            snap = r.get("restored") or {}
            tid = int(snap.get("id") or 0)
            self._formation_insert(tid)
            self._toasts.push("已撤销：#%d 回到待办列表" % tid)
            self._recycle_refresh()
        else:
            self._toasts.push(r.get("error", "没有可恢复的条目"))

    def _on_split_moved(self, pos, index):
        if index == 1:
            self._cache["sidebar_w_v2"] = int(pos)
            # 只在真拖动中落盘（初始化/程序性 moveSplitter 不写脏值）；
            # 松手由把手的 persist_sidebar 立即存，关窗时 closeEvent 兜底
            if getattr(self._left_split, "_dragging", False):
                self._sw_save_timer.start()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        sp = getattr(self, "_left_split", None)
        if sp is not None:
            sp.update_max(self.width())
        us = getattr(self, "_undo_strip", None)
        if us is not None:
            us.setGeometry(max(0, (self.width() - 620) // 2),
                           self.height() - 100, 620, 44)

    def _build_todo_view(self, todo):
        """0.0.29→0.0.30 页签「待办」：队形切换列表（卡片/列表，弧线动画）。"""
        from fx.formation_switch import FormationList
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(16, 10, 16, 10)
        v.setSpacing(6)
        if not todo.get("ok"):
            empty = QLabel("待办库读不到：%s" % todo.get("error", "未知"))
            empty.setWordWrap(True)
            empty.setStyleSheet("color:#98a2b3; background:transparent;")
            v.addWidget(empty)
            v.addStretch(1)
            return w
        rows = todo.get("rows") or []
        items = [(str(content)[:60] or "（空）", "#%d · %s · 待办" % (tid, pri or "-"), tid)
                 for tid, pri, content in rows]
        self._formation = FormationList(items)
        self._todo_rows_by_id = {}
        for idx, r in enumerate(self._formation.rows()):
            self._todo_rows_by_id[r._todo_id] = r
            r._formation_idx = idx
            r.delete_requested.connect(self._handle_todo_delete)
        head = QHBoxLayout()
        head.addStretch(1)
        head.addWidget(self._formation.toggle_button())
        v.addLayout(head)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setStyleSheet(
            "QScrollArea, QScrollArea > QWidget > QWidget"
            " { background: transparent; border: none; }")
        sc.setWidget(self._formation)
        sc.verticalScrollBar().valueChanged.connect(
            lambda _v: self._formation.set_viewport_provider(
                lambda: (sc.verticalScrollBar().value(), sc.viewport().height())))
        v.addWidget(sc, 1)
        return w

    def _build_status_view(self, devices, pool):
        """0.0.29 页签「状态」：设备/服务状态只读视图。"""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(16, 10, 16, 10)
        v.setSpacing(8)
        head = QLabel("设备 / 服务状态")
        head.setStyleSheet("color:#a9b1c1; font-size:12px; background:transparent;")
        v.addWidget(head)
        for name, online, note in devices:
            mark = {True: "● 在线", False: "● 离线", None: "● 未知"}.get(online, "● 未知")
            lb = QLabel("%s %s —— %s" % (mark, name, note))
            lb.setStyleSheet(
                "color:#c9ced8; font-size:13px; background:transparent;")
            v.addWidget(lb)
        txt = QLabel(pool.get("text") or "算力池：无上报数据")
        txt.setWordWrap(True)
        txt.setStyleSheet("color:#a9b1c1; font-size:12px; background:transparent;")
        v.addWidget(txt)
        v.addStretch(1)
        return w

    def showEvent(self, e):
        super().showEvent(e)



