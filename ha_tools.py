# -*- coding: utf-8 -*-
"""小橘3号 · ha 域工具包（get_ha_devices + control_ha_device）。

插件乐高化 P1 批迁 get_ha_devices；P3 批（2026-11-05 老板令）迁
control_ha_device——domain 动态路由门（危险实体→Lv.4 / 普通设备→Lv.3）
随域包走（门禁分层标准：等级集合门在 tools.execute_tool 入口，工具
专属门在域包内）。

mock 锚兼容（晚绑定，P1/P2 已立标准）：tests 以两种形态控制行为——
①sys.modules 注入 home_tools mock（import 期）；②mock.patch.object
(tools, "control_ha_device"/"get_ha_devices")（运行期，P3 排雷实锤
test_tools:639/650 patch 的是 tools 命名空间函数绑定）——域包调用时
一律 sys.modules["tools"] 属性优先。设备操作记录器同款晚绑定。
"""
import sys

import home_tools as _home_tools_mod
from home_tools import get_ha_devices as _get_ha_devices_import
from home_tools import control_ha_device as _control_import


def _late(name, fallback):
    """晚绑定：tools 命名空间属性优先（mock/patch 生效口），回落 import。"""
    tools_mod = sys.modules.get("tools")
    fn = getattr(tools_mod, name, None) if tools_mod is not None else None
    return fn or fallback


def tool_get_ha_devices(args, permission_manager=None, credentials=None,
                        ctx=None):
    """获取所有智能家居设备及其当前状态（感知级，无门禁）。"""
    return _late("get_ha_devices", _get_ha_devices_import)()


def tool_control_ha_device(args, permission_manager=None, credentials=None,
                           ctx=None):
    """控制家中家电设备（domain 自动路由门在域包内，随包可审计）。

    🧭 domain 自动路由（2026-10-02 权限重构定稿）：危险实体（lock/
    valve/阀/DANGER_ENTITIES 自定义）→ Lv.4 门禁；六类安全 domain
    （input_boolean/light/switch/sensor/climate/media_player）→ Lv.3
    门禁（安全家居升档）。操作级双因子已删除（/lv4_auth 授权级验证
    保留；儿童锁确认流批次②接入）。
    """
    entity_id = args.get("entity_id")
    action = args.get("action")
    if not entity_id or not action:
        return "❌ 缺少参数：需要提供 entity_id 和 action"
    if _home_tools_mod.is_dangerous_entity(entity_id):
        if not permission_manager.has_permission("control_dangerous_devices"):
            return ("❌ 安全拒绝：{entity} 属高危设备（门锁/燃气等），"
                    "控制它需要 Lv.4（主人级）权限。请联系主人完成"
                    "双因子认证后升级，或改由主人亲自操作。"
                    ).format(entity=entity_id)
    elif not permission_manager.has_permission("control_normal_devices"):
        return ("❌ 安全拒绝：当前权限不足，控制安全家居设备需要 "
                "Lv.3（代码编写者）权限。请先 /coder_auth <动态密码> 升级。")
    result = _late("control_ha_device", _control_import)(
        entity_id, action, temperature=args.get("temperature"))
    if not str(result).startswith("❌"):
        tools_mod = sys.modules.get("tools")
        recorder = getattr(tools_mod, "record_recent_action", None) \
            if tools_mod is not None else None
        if recorder is not None:
            recorder("control_ha_device",
                     {"entity_id": entity_id, "action": action})
    return result
