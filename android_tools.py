# -*- coding: utf-8 -*-
"""小橘3号 · android 域工具包（adb 三件 + 视觉两件，含 ui→vision 回退链）。

插件乐高化 P2 批（2026-11-05 老板令顺势推进）：五工具整域同迁——
ui_tap_element → vision_tap_element 的代码级强制回退链（含视觉未配置
短路检查）是跨工具耦合，禁止单切，本域包内闭环。

dispatch="domain" 协议（file_tools 先例）：func(args, pm, cred, ctx)。

mock 锚兼容（三级晚绑定，web_tools/ha_tools 同款先例；P2 排雷实锤）：
- tests/test_tools 于 import 期直接把 mock 函数绑到 **tools 命名空间**
  （tools.adb_screenshot = mock 107-111 行）；
- test_brain 端到端回退链 mock.patch.object(tools, "ui_tap_element"/
  "vision_tap_element"/"VISION_MODEL"/"VISION_KEY")；
- 设备操作记录 patch tools.RECENT_ACTIONS_FILE（record_recent_action
  经 tools 模块全局读取）。
→ 本模块对外围函数/视觉配置/记录器一律 sys.modules["tools"] 晚绑定
  优先，tools 缺席回落自身 import（独立运行兜底）。
"""
import sys

from adb_tools import adb_screenshot as _adb_screenshot_import
from adb_tools import adb_tap as _adb_tap_import
from adb_tools import adb_swipe as _adb_swipe_import
from vision_tools import vision_tap_element as _vision_tap_import
from android_ui_tools import ui_tap_element as _ui_tap_import
from xiaoju3 import VISION_MODEL as _VISION_MODEL_IMPORT
from xiaoju3 import VISION_KEY as _VISION_KEY_IMPORT


def _late(name, fallback):
    """晚绑定：tools 命名空间属性优先（mock/patch 生效口），回落本模块 import。"""
    tools_mod = sys.modules.get("tools")
    fn = getattr(tools_mod, name, None) if tools_mod is not None else None
    return fn or fallback


def _vision_config():
    """视觉配置晚绑定读（mock.patch.object(tools, "VISION_MODEL") 生效口）。"""
    tools_mod = sys.modules.get("tools")
    if tools_mod is not None:
        vm = getattr(tools_mod, "VISION_MODEL", None)
        vk = getattr(tools_mod, "VISION_KEY", None)
        if vm is not None or vk is not None:
            return vm, vk
    return _VISION_MODEL_IMPORT, _VISION_KEY_IMPORT


def _record_recent_action(tool_name, detail):
    """设备操作记录晚绑定（tools.RECENT_ACTIONS_FILE patch 生效口）。"""
    tools_mod = sys.modules.get("tools")
    recorder = getattr(tools_mod, "record_recent_action", None) \
        if tools_mod is not None else None
    if recorder is not None:
        recorder(tool_name, detail)


# 视觉未配置短路文案（与 tools.py 历史文案逐字节一致——tests 断言锁定）
_DENY_VISION_UNCONFIGURED = "❌ 未配置视觉模型，无法执行点击"


def tool_adb_screenshot(args, permission_manager=None, credentials=None,
                        ctx=None):
    """截取手机屏幕图片（Lv.4 集合门在入口；读取类不记 recent_actions）。"""
    return _late("adb_screenshot", _adb_screenshot_import)()


def tool_adb_tap(args, permission_manager=None, credentials=None, ctx=None):
    """点击手机屏幕坐标（Lv.4 集合门在入口；成功后记 recent_actions）。"""
    x = args.get("x")
    y = args.get("y")
    if x is None or y is None:
        return "❌ 缺少参数：需要提供 x 和 y 坐标"
    result = _late("adb_tap", _adb_tap_import)(int(x), int(y))
    if not str(result).startswith("❌"):
        _record_recent_action("adb_tap", {"x": x, "y": y})
    return result


def tool_adb_swipe(args, permission_manager=None, credentials=None, ctx=None):
    """滑动手机屏幕（Lv.4 集合门在入口；成功后记 recent_actions）。"""
    result = _late("adb_swipe", _adb_swipe_import)(
        int(args.get("x1")), int(args.get("y1")),
        int(args.get("x2")), int(args.get("y2")))
    if not str(result).startswith("❌"):
        _record_recent_action(
            "adb_swipe", {k: args.get(k) for k in ("x1", "y1", "x2", "y2")})
    return result


def tool_vision_tap_element(args, permission_manager=None, credentials=None,
                            ctx=None):
    """视觉识别点击（Lv.4 集合门在入口；is_action 记录型）。"""
    element_name = args.get("element_name")
    if not element_name:
        return "❌ 缺少参数：需要提供 element_name (要点击的文字/图标名称)"
    return _late("vision_tap_element", _vision_tap_import)(element_name)


def tool_ui_tap_element(args, permission_manager=None, credentials=None,
                        ctx=None):
    """UI 层级精准点击（Lv.4 集合门在入口；解析失败自动回退视觉模型——
    回退链代码级强制、只发生一次、全程对模型透明，用户指令 2026-09-30）。"""
    element_name = args.get("element_name")
    if not element_name:
        # 缺参属调用方错误而非 UI 解析失败，直接拒绝、不触发回退
        return "❌ 缺少参数：需要提供 element_name (要点击的按钮或图标名称)"
    result = _late("ui_tap_element", _ui_tap_import)(element_name)
    if not str(result).startswith("❌"):
        return result
    # ⚡ 短路检查（回退块最前面）：视觉模型未配置（VISION_MODEL /
    # VISION_KEY 任一为 None 或空串，按 truthy 判定）→ 直接返回固定文案，
    # 不调用 vision_tap_element——ADB 截图、云端请求与等待全部避免，不空跑。
    vision_model, vision_key = _vision_config()
    if not vision_model or not vision_key:
        return _DENY_VISION_UNCONFIGURED
    # 🔁 视觉回退（代码级强制，用户指令）：UI 解析失败（未找到元素/解析
    # 异常/点击失败，统一表现为 ❌ 开头）时不再把"找不到元素"交回模型自行
    # 决策（避免多轮对话与"需要我试试吗"式追问），直接调用视觉模型，全程
    # 对模型透明：模型只拿到最终结果。
    # 防循环：回退只发生一次——vision 结果无论成败都直接返回，绝不再
    # 触发任何重试或二次回退。
    print(f"🔁 [视觉回退] UI 解析失败，自动调用视觉模型: {element_name}")
    # 返回串原样透传，聊天框一字不多（vision_tools 已收口极简文案）
    return str(_late("vision_tap_element", _vision_tap_import)(element_name))
