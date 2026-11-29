"""小橘3号 · 统一工具登记表（model_tool 合并钩子的唯一真相）。

按 docs/ARCHITECTURE_BOUNDARY.md §3.3（2026-10-04 拍板①落地）：过去新增一个
模型工具要手工同步 tools.py 白名单、brain.py 白名单（重复清单！）、prompts.py
工具协议、权限分组共三四处；本模块把"声明"收敛为一张 TOOL_MANIFEST——
tools.py 的白名单/权限组、brain.py 的入口白名单、prompts.py 的工具协议段
全部由派生函数生成，一处登记三处自动生效。

条目字段（全部声明式，权限执行仍收口在 tools.execute_tool，本表不做门禁）：
- name：工具名（模型 [行动] JSON 的 tool 值，全局唯一）；
- desc / params / note：工具协议行三段（"N. name - desc。参数：params" +
  note 可选尾注），必须与模型理解口径一致；
- level：权限等级分组（2/3/4 → tools._LV2/_LV3/_LV4_TOOLS；缺省 = 不进
  分组门禁，逐分支门禁或无门禁）；
- dangerous：tools.DANGER_TOOLS 成员（高危集合）；
- is_action：tools.ACTION_TOOLS 成员（操作记录型，成功后记 recent_actions）；
- in_protocol：是否进模型协议/白名单（False = 纯能力声明，如 send_image——
  声明在案但实际门禁在 main.py /send_image 指令，模型不可直接调用）；
- module：实现模块（插件工具必填 = xiaoju3.spec hiddenimports 抄录源，
  动态 import 不被 PyInstaller 静态分析抓到，漏加 = dev 正常、exe 里崩）；
- handler："模块:函数" 字符串（插件模型工具专用）：execute_tool 尾部统一
  分派，importlib 动态解析，形参 = 工具 JSON args 键（intent_router 的
  handler_name 同款先例），返回面向用户的中文文本（❌ 开头 = 失败）。

核心工具（list_files/adb_tap 等）的执行体仍是 tools.execute_tool 既有
if/elif 分支（老代码不动）；本表只接管它们的"声明"。新增插件模型工具 =
本表加一条（含 handler + module）+ spec hiddenimports 加一行，零核心改动；
新增核心工具 = 本表加一条 + execute_tool 加分支。

import 零副作用（纯数据 + 纯函数，零第三方依赖）；派生函数全部接受可选
manifest 参数（默认 TOOL_MANIFEST），测试可传扩展副本验证"一处登记三处
生效"而无需污染真实登记。
"""
import importlib

# 域包 ctx 保留键（插件乐高化 P0，2026-11-05）：execute_tool 调用 dispatch
# 时注入的上下文通道（权限管理器/凭据/工作区/状态目录），下划线开头——
# 绝不进模型可见的 args。域包 handler 统一签名：
#     func(args, permission_manager=None, credentials=None, ctx=None) -> str
CTX_PM = "_ctx_pm"
CTX_CRED = "_ctx_cred"
CTX_WORKSPACE = "_ctx_workspace"
CTX_STATE_DIR = "_ctx_state_dir"

# 外部插件工具条目（#312 插件总线汇聚容器）：plugin_loader 写入，_entries
# 合并消费——派生函数（白名单/权限组/协议行）自动覆盖插件工具，一处生效三处。
# 本模块不 import plugin_loader（单向依赖：loader → registry）。
external_tools = []

TOOL_MANIFEST = [
    # ── 工作区文件（Lv.2/Lv.3；P0 试点批 2026-11-05 起执行体迁 file_tools
    #    域包，dispatch="domain" 走 ctx 传参协议；tools.py if/elif 分支退役）──
    {"name": "list_files", "desc": "列出工作区内的所有文件", "params": "无",
     "level": 2, "module": "file_tools",
     "handler": "file_tools:tool_list_files", "dispatch": "domain"},
    {"name": "read_file", "desc": "读取工作区内指定文件的内容",
     "params": "filename", "level": 2, "module": "file_tools",
     "handler": "file_tools:tool_read_file", "dispatch": "domain"},
    {"name": "write_file", "desc": "在工作区内创建一个新文件并写入内容",
     "params": "filename, content", "level": 3, "dangerous": True,
     "risk_class": "high", "is_action": True, "module": "file_tools",   # is_action=True（2026-11-05 补：写文件=改盘副作用，
     # 熔断语义"切断一切副作用"必须覆盖（P2 安全测试集挖出 ACTION_TOOLS
     # 漏拦 write_file——熔断态下写文件不该被放行）
     # risk_class=high（2026-11-27 批193-B 老板批：写文件进高危门）
     "handler": "file_tools:tool_write_file", "dispatch": "domain"},
    # ── 智能家居（感知 Lv.1 / 控制 Lv.3+高危；P1 批 get_ha_devices 先迁
    #    ha_tools 域包，control_ha_device 留 P3 批随 domain 动态路由门整迁）──
    {"name": "get_ha_devices", "desc": "获取所有智能家居设备及其当前状态",
     "params": "无", "module": "ha_tools",
     "handler": "ha_tools:tool_get_ha_devices", "dispatch": "domain"},
    {"name": "control_ha_device", "desc": "控制家中家电设备（灯/开关/空调/传感器/插座等）——凡是开灯、关灯、调温等家电请求必用此工具",
     "params": "entity_id (设备ID), action (turn_on/turn_off/toggle/set_temperature), "
               "temperature (set_temperature 时的目标温度，数字，如 26)",
     "level": 3, "dangerous": True, "risk_class": "high", "is_action": True, "module": "ha_tools",
     # level 3 与 risk_class high 为 2026-11-27 批193-B 补（老板批：家电进高危门；
     # level 原条目漏了字段，与注释「控制 Lv.3+高危」一致）。相应 17 条测试锚
     # 按新契约重写（见 tests/test_tools.py 等三处，安全属性不变）。
     "handler": "ha_tools:tool_control_ha_device", "dispatch": "domain"},
    # ── ADB 手机接管（全套 Lv.4）──
    {"name": "adb_screenshot", "desc": "截取手机屏幕图片", "params": "无",
     "level": 4, "module": "android_tools",
     "handler": "android_tools:tool_adb_screenshot", "dispatch": "domain"},
    {"name": "adb_tap", "desc": "点击手机屏幕坐标",
     "params": "x (横坐标), y (纵坐标)",
     "level": 4, "dangerous": True, "is_action": True,
     "module": "android_tools", "handler": "android_tools:tool_adb_tap",
     "dispatch": "domain"},
    {"name": "adb_swipe", "desc": "滑动手机屏幕", "params": "x1, y1, x2, y2",
     "level": 4, "dangerous": True, "is_action": True,
     "module": "android_tools", "handler": "android_tools:tool_adb_swipe",
     "dispatch": "domain"},
    {"name": "ui_tap_element", "desc": "通过系统底层 UI 解析精准点击手机屏幕元素（仅限手机/平板界面，家电控制禁止用此工具）",
     "params": "element_name (要点击的元素的文字，如 “设置”、“确认”)",
     "level": 4, "is_action": True,   # is_action=True（2026-11-05 补：点击=
     "module": "android_tools", "handler": "android_tools:tool_ui_tap_element",
     "dispatch": "domain"},   # 物理动作，与 adb_tap 同语义，熔断必须拦
     # 物理动作，与 adb_tap 同语义，熔断必须拦
    {"name": "vision_tap_element", "desc": "视觉识别点击（仅在 ui_tap_element "
     "失效时备用，仅限手机屏幕）", "params": "element_name", "level": 4,
     "is_action": True,   # is_action=True（2026-11-05 补：同 ui_tap_element
     "module": "android_tools",
     "handler": "android_tools:tool_vision_tap_element", "dispatch": "domain"},
    # ── 信息与系统能力（web_search P1 批迁 web_tools 域包）──
    {"name": "web_search", "desc": "联网搜索，检索互联网上的公开信息",
     "params": "query (搜索关键词), max_results (可选，结果条数，默认 5)",
     "module": "web_tools", "handler": "web_tools:tool_web_search",
     "dispatch": "domain"},
    {"name": "system_manage", "desc": "一键安装/卸载系统组件（仅 Lv.4 主人级可用）",
     "params": "action (install/uninstall), component (组件名，仅允许字母数字._-)",
     "risk_class": "high", "is_action": True,
     "module": "system_tools", "handler": "system_tools:tool_system_manage",
     "dispatch": "domain"},   # is_action=True（2026-11-05 补：
     # 装卸组件=系统级副作用，熔断必须拦（安全测试集挖出漏拦）
    {"name": "read_core_memory", "desc": "读取核心记忆库（仅 Lv.4 主人级可用）",
     "params": "limit (可选，条数，默认 5)", "module": "memory_tools",
     "handler": "memory_tools:tool_read_core_memory", "dispatch": "domain"},
    {"name": "restart_service", "desc": "重启小橘3号自身进程（LV4 主人级专属，"
     "重启后需等待守护进程拉起，期间会短暂离线）", "params": "无",
     "level": 4, "risk_class": "high", "module": "system_tools",
     "handler": "system_tools:tool_restart_service", "dispatch": "domain"},
    # ── 待办提取（Lv.2；2026-10-04 待办提取；P1 批迁 todo_tools 域包）──
    {"name": "extract_todos", "desc": "提取 DeepSeek 分享链接里的待办事项并存入"
     "待办清单（后台处理，受理后立即返回）",
     "params": "url（完整分享链接，须以 https://chat.deepseek.com/share/ 开头）",
     "note": "当主人发来分享链接并表达“记下待办/整理清单”类意图时使用",
     "level": 2, "module": "todo_tools",
     "handler": "todo_tools:tool_extract_todos", "dispatch": "domain"},
    # ── 桌面技能（DA1 阶段一：录制回放；2026-10-31 立项，全套 Lv.4）──
    {"name": "desktop_list_skills", "desc": "列出已保存的桌面操作技能"
     "（录制回放，控制台 🧰 面板可录制）", "params": "无",
     "level": 4, "module": "desktop_tools",
     "handler": "desktop_tools:tool_list_skills"},
    {"name": "desktop_run_skill", "desc": "回放一个已保存的桌面操作技能"
     "（会真实执行录制时的鼠标键盘操作；敏感窗口自动拦截中止）",
     "params": "name (技能名，先 desktop_list_skills 查询)",
     "level": 4, "dangerous": True, "is_action": True,
     "risk_class": "high",
     "module": "desktop_tools", "handler": "desktop_tools:tool_run_skill"},
    {"name": "desktop_list_windows", "desc": "列出当前打开的桌面窗口标题"
     "（回放前确认目标窗口是否在场）", "params": "无",
     "level": 4, "module": "desktop_tools",
     "handler": "desktop_tools:tool_list_windows"},
    # ── 关机专线（2026-11-28 老板批复二）：单工具白名单 + 工具内双步确认，
    #    与全局 HITL/等级解耦——绝不升全局 Lv.4，不进 risk_class=high 全局
    #    请示卡路径（老板红线：日常使用不许被弹窗烦死，关机单独校验双步）。
    #    level=3（生产主人即 Lv.3 即可发起）；is_action=True（紧急熔断总闸
    #    必须能拦关机这种副作用）。双步细节见 tools.tool_shutdown_pc。──
    {"name": "shutdown_pc",
     "desc": "关闭电脑本机（仅主人可用；两步确认：第一步「关机」发起进入待确认，"
             "第二步主人新消息回「确认关机」才真关机，60 秒内有效、只能用一次）",
     "params": "confirm_token (第二步确认时传「确认关机」；第一步发起时"
               "不传此参数)",
     "level": 3, "dangerous": True, "is_action": True, "module": "tools",
     "handler": "tools:tool_shutdown_pc", "dispatch": "domain"},
    # ── 遗忘权（2026-11-28 老板批 MVP）：单条记忆删除。Lv.4 主人级
    #    （permission.py「读私有记忆」即 Lv.4，删更重；Lv.3 家里人拒），
    #    双步确认 + 冷备 + SQL 单条 + 墓碑，绝不调 Hindsight 删除接口。
    #    is_action=True（熔断总闸必须能拦删除类副作用）。──
    {"name": "forget_memory",
     "desc": "遗忘权：删除一条本地长期记忆（仅主人 Lv.4；三步：search 查候选 →"
             " arm 选号复述原文 → confirm 带主人新消息里的「确认删除」"
             "才真删（须隔主人新消息，60 秒内）；Hindsight 侧只标记不再召回，不真删）",
     "params": "action (search/arm/confirm), keyword (search 用), "
               "memory_id (arm 用；confirm 可省自动取待确认槽), "
               "confirm_token (confirm 用，须为「确认删除」)",
     "level": 4, "dangerous": True, "is_action": True, "module": "tools",
     "handler": "tools:tool_forget_memory", "dispatch": "domain"},
    # ── 非协议能力声明（不进白名单/工具协议，仅权限分组在案）──
    {"name": "send_image", "desc": "QQ 发图（能力声明；实际门禁在 main.py "
     "/send_image 指令，模型不可直接调用）", "params": "无",
     "level": 4, "in_protocol": False},
]


def _entries(manifest=None):
    """条目列表（None = 内置登记表 + 插件总线汇聚合并视图；测试传扩展副本）。"""
    if manifest is None:
        return TOOL_MANIFEST + external_tools
    return manifest


def whitelist_names(manifest=None):
    """工具白名单（tools.TOOL_WHITELIST / brain.TOOL_WHITELIST 的唯一来源）：
    in_protocol 条目的 name，按登记序。"""
    return [t["name"] for t in _entries(manifest)
            if t.get("in_protocol", True)]


def level_set(level, manifest=None):
    """权限等级分组（tools._LV2/_LV3/_LV4_TOOLS 的唯一来源）。"""
    return {t["name"] for t in _entries(manifest)
            if t.get("level") == level}


def danger_set(manifest=None):
    """高危工具集合（tools.DANGER_TOOLS 的唯一来源）。"""
    return {t["name"] for t in _entries(manifest)
            if t.get("dangerous", False)}


def risk_high_set(manifest=None):
    """risk_class=high 集合（tools._HIGH_RISK_TOOLS 的唯一来源；
    第一期 P1-2 风险分级拍板门）。缺省 low 走旁路——只有显式标 high
    的工具在无二次确认凭据时触发 HITL 请示（collab_hub 卡片）。"""
    return {t["name"] for t in _entries(manifest)
            if t.get("risk_class") == "high"}


def action_set(manifest=None):
    """操作记录型工具集合（tools.ACTION_TOOLS 的唯一来源，成功后记
    recent_actions 供指代消解）。"""
    return {t["name"] for t in _entries(manifest)
            if t.get("is_action", False)}


def prompt_tool_lines(manifest=None):
    """工具协议行（prompts.py 工具段唯一来源）："N. name - desc。参数：
    params" + note 尾注，编号按 in_protocol 登记序 1 起连续。"""
    lines = []
    n = 0
    for t in _entries(manifest):
        if not t.get("in_protocol", True):
            continue
        n += 1
        line = f"{n}. {t['name']} - {t['desc']}。参数：{t['params']}"
        if t.get("note"):
            line += f"。{t['note']}。"
        lines.append(line)
    return lines


def find_entry(name, manifest=None):
    """按工具名取条目（无则 None）。"""
    for t in _entries(manifest):
        if t["name"] == name:
            return t
    return None


def plugin_tool_names(manifest=None):
    """插件模型工具名单（handler 字符串条目，execute_tool 尾部统一分派）。

    口径（P0 试点批 2026-11-05 起）：仅收 dispatch 缺省（外部插件协议，
    func(**args)）的条目；dispatch="domain" 的内置域包条目（file_tools 等，
    走 ctx 传参协议）不计入——dashboard 技能卡消费本函数做内置工具名
    并集，若混入域包条目会同表双计。"""
    return [t["name"] for t in _entries(manifest)
            if "handler" in t and t.get("dispatch") != "domain"]


def dispatch_plugin_tool(name, args, manifest=None, ctx=None):
    """插件/域包模型工具统一执行（execute_tool 尾部调用）：importlib 解析
    "模块:函数"；加载失败/执行异常一律返回中文 ❌ 串，绝不让插件拖垮工具
    主链。核心工具不走此路径（既有 if/elif 分支）。

    两种 handler 协议（P0 试点批 2026-11-05 起）：
    - dispatch 缺省（外部插件协议）：func(**args)——历史行为不变；
    - dispatch="domain"（内置域包协议，老板拍板显式传参）：func(args,
      permission_manager, credentials, ctx)，ctx 三件由调用方（tools.
      execute_tool）注入本模块导出的 CTX_* 保留键，从 args 剥离后传参。
    """
    entry = find_entry(name, manifest)
    if entry is None or "handler" not in entry:
        return f"❌ 工具 {name} 未在登记表注册处理器。"
    try:
        module_path, func_name = entry["handler"].split(":", 1)
        module = importlib.import_module(module_path)
        func = getattr(module, func_name)
    except (ValueError, ImportError, AttributeError):
        return (f"❌ 插件工具 {name} 不可用（处理器加载失败，"
                "请检查依赖安装与打包收录）。")
    if entry.get("dispatch") == "domain":
        # 域包协议：ctx 里 CTX_PM/CTX_CRED 升位为显式形参，其余键
        # （CTX_WORKSPACE/CTX_STATE_DIR）原样留在 ctx 传给域包——由
        # 调用方（tools.execute_tool）在调用时读模块全局注入（tests
        # patch tools.WORKSPACE 的生效口）。args 里任何 _ctx 前缀键
        # 一律剥离（防模型伪造注入保留通道）。
        # 异常语义（与旧 if/elif 分支逐字节等价）：域包异常**不做**本地
        # 包装、直接冒泡——由 tools.execute_tool 外层 except 统一包成
        # "工具执行失败: ..."（锚：test_tools.py test_exception_wrapped）。
        # 外部插件协议分支的本地 try/except（隔离设计）不受影响。
        ctx = dict(ctx or {})
        pm = ctx.pop(CTX_PM, None)
        cred = ctx.pop(CTX_CRED, None)
        clean_args = {k: v for k, v in (args or {}).items()
                      if not str(k).startswith("_ctx")}
        return func(clean_args, permission_manager=pm, credentials=cred,
                    ctx=ctx)
    try:
        return func(**args)
    except Exception as e:   # 插件崩了给模型一句 ❌，主链照常
        return f"❌ 插件工具 {name} 执行失败: {e}"
