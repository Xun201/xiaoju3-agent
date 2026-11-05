# -*- coding: utf-8 -*-
"""小橘3号 · web 域工具包（web_search）。

插件乐高化 P1 批（2026-11-05 老板令推进）：纯委托单工具域包，无门禁
（web_search Lv.1 不设限）、无副作用不记 recent_actions。dispatch="domain"
协议（同 file_tools 先例）：func(args, permission_manager, credentials, ctx)。

mock 锚兼容（三级晚绑定，file_tools._workspace 同款先例）：tests 的
patch 目标是 **tools 命名空间的函数绑定**（mock.patch.object(tools,
"web_search")）——本模块调用时优先经 sys.modules["tools"].web_search
解析（patch 生效口），tools 缺席（独立运行）才回落自身 import。
"""
import sys

from search_tools import web_search as _web_search_import


def _search_fn():
    """晚绑定解析：tools 命名空间优先（mock.patch.object 生效口），
    回落本模块 import 的真实函数。"""
    tools_mod = sys.modules.get("tools")
    fn = getattr(tools_mod, "web_search", None) if tools_mod is not None else None
    return fn or _web_search_import


def tool_web_search(args, permission_manager=None, credentials=None, ctx=None):
    """联网搜索（Lv.1 不设限；query 必填，max_results 缺省 5）。"""
    query = args.get("query")
    if not query:
        return "❌ 缺少参数：需要提供 query (搜索关键词)"
    return _search_fn()(query, args.get("max_results", 5))
