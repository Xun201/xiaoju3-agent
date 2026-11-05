# -*- coding: utf-8 -*-
"""小橘3号 · ha 域工具包（get_ha_devices；control_ha_device 留 P3 批）。

插件乐高化 P1 批：纯读单工具域包（Lv.1 感知无门禁、不记 recent_actions）。
P3 批再迁 control_ha_device（domain 动态路由门），届时本域包补齐控制件。

mock 锚兼容（三级晚绑定，web_tools 同款先例）：tests 以 sys.modules mock
注入 + tools.get_ha_devices 直改绑定两种形态控制行为——本模块调用时优先
经 sys.modules["tools"].get_ha_devices 解析（mock 生效口，且免疫懒加载
时序），tools 缺席才回落自身 import。
"""
import sys

from home_tools import get_ha_devices as _get_ha_devices_import


def tool_get_ha_devices(args, permission_manager=None, credentials=None,
                        ctx=None):
    """获取所有智能家居设备及其当前状态（感知级，无门禁）。"""
    tools_mod = sys.modules.get("tools")
    fn = getattr(tools_mod, "get_ha_devices", None) \
        if tools_mod is not None else None
    return (fn or _get_ha_devices_import)()
