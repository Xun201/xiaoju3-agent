# -*- coding: utf-8 -*-
"""小橘3号 · memory 域工具包（read_core_memory）。

插件乐高化 P3 批（2026-11-05 老板令）：核心记忆库读取从 tools.py if/elif
迁域包。专属门（read_private_memory，Lv.4 主人独家）在域包内随包可审计。
state_manager 延迟 import 语义随迁（真实库建库在 AGENT_STATE_DIR，
tests 走真实单例断言格式化文本——test_tools:1305）。
"""


def tool_read_core_memory(args, permission_manager=None, credentials=None,
                          ctx=None):
    """读取核心记忆库（Lv.4 主人独家，定稿权限表）。"""
    if not permission_manager.has_permission("read_private_memory"):
        return "❌ 安全拒绝：核心记忆库仅主人级（Lv.4）可读取。"
    try:
        limit = max(1, min(20, int(args.get("limit", 5))))
    except (TypeError, ValueError):
        limit = 5
    from agent_state.state_manager import state_manager
    rows = state_manager.get_recent_memories(limit) or []
    if not rows:
        return "（核心记忆库暂无记录）"
    lines = [f"- [{cat}] {content}" for cat, content in rows]
    return f"🧠 核心记忆（最近 {len(lines)} 条）：\n" + "\n".join(lines)
