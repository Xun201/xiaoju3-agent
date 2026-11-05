# -*- coding: utf-8 -*-
"""小橘3号 · file 域工具包（list_files / read_file / write_file）。

插件乐高化（统一 manifest v2）P0 试点批（2026-11-05 老板拍板：①试点域=
file ②选址=仓库根目录 ③传参=dispatch 显式传参）。本模块是第一个从
tools.py if/elif 内联分支迁出的"积木域包"，形态与 desktop_tools 同款
（manifest 条目 + 域包 handler），区别在于 file 域需要权限上下文——
handler 形参 (args, permission_manager, credentials, ctx)，ctx 保留键由
execute_tool 调用 dispatch 时注入（_ctx_pm / _ctx_cred / _ctx_workspace /
_ctx_state_dir），dispatch 剥离后绝不进模型可见 args。

门禁分层标准（本批立宪，后续各批沿用）：
- 等级集合门（Lv2/Lv3/Lv4 / 高危拍板门 / 熔断门）→ tools.execute_tool 入口；
- 工具专属门（沙箱校验 / 私有路径门 / #297 TOTP 硬门）→ 域包内，随包可审计。

迁移纪律：安全三件套（#297 TOTP 硬门 + R2 覆盖备份 + 门禁审计）从 tools.py
逐行随迁，语义与文案零变更（tests 断言逐字节锁定）；tools.py 保留一个版本
周期的兼容 re-export（P5 收官批拆除）。

WORKSPACE / AGENT_STATE_DIR 晚绑定：ctx 注入优先（tests patch
tools.WORKSPACE 的 7 处白盒锚经此生效，2026-11-05 排雷实锤），缺省回落
import xiaoju3 的常量（延迟初始化，防循环 import）。
"""
import os
import re
import shutil
import sqlite3
import sys
import time

import auth_lv4

# ctx 保留键（file_tools 与 tools.execute_tool 的私有契约，下划线开头）
_CTX_PM = "_ctx_pm"
_CTX_CRED = "_ctx_cred"
_CTX_WORKSPACE = "_ctx_workspace"
_CTX_STATE_DIR = "_ctx_state_dir"

# 迟导入默认值（ctx 缺省回落；_ensure_defaults 延迟取 xiaoju3 常量防循环 import）
_DEFAULT_WORKSPACE = None
_DEFAULT_STATE_DIR = None


def _ensure_defaults():
    global _DEFAULT_WORKSPACE, _DEFAULT_STATE_DIR
    if _DEFAULT_WORKSPACE is None or _DEFAULT_STATE_DIR is None:
        import xiaoju3
        _DEFAULT_WORKSPACE = xiaoju3.WORKSPACE
        _DEFAULT_STATE_DIR = xiaoju3.AGENT_STATE_DIR


def _workspace(ctx):
    """当前 WORKSPACE（三级晚绑定，全链兼容 tests patch 形态）：
    ① ctx 注入优先（execute_tool 调 dispatch 时的模块全局快照——
       patch tools.WORKSPACE 的主生效口）；
    ② tools 模块全局次之（兼容 helper 直调形态 tools._is_in_workspace：
       ctx=None 时读 sys.modules['tools'].WORKSPACE，patch 同样生效）；
    ③ 缺省回落 import xiaoju3 常量（独立运行/单测直调域包）。"""
    ws = (ctx or {}).get(_CTX_WORKSPACE)
    if ws:
        return ws
    tools_mod = sys.modules.get("tools")
    if tools_mod is not None:
        ws = getattr(tools_mod, "WORKSPACE", None)
        if ws:
            return ws
    _ensure_defaults()
    return _DEFAULT_WORKSPACE


def _state_dir(ctx):
    """当前 AGENT_STATE_DIR（三级晚绑定，语义同 _workspace）。"""
    sd = (ctx or {}).get(_CTX_STATE_DIR)
    if sd:
        return sd
    tools_mod = sys.modules.get("tools")
    if tools_mod is not None:
        sd = getattr(tools_mod, "AGENT_STATE_DIR", None)
        if sd:
            return sd
    _ensure_defaults()
    return _DEFAULT_STATE_DIR


# 沙箱越界拒绝文案（与 tools.py 历史文案逐字节一致——tests 断言锁定）
_DENY_OUTSIDE = "❌ 安全拒绝：不允许访问工作区以外的文件！"
_DENY_PRIVATE = "❌ 安全拒绝：记忆、身份与对话等私有数据仅主人级（Lv.4）可访问。"


def _deny_private():
    """私有路径拒绝文案（兼容旧签名——tools.py 历史形态为函数）。"""
    return _DENY_PRIVATE


def _is_in_workspace(filepath, ctx=None):
    """realpath 前缀校验：目标必须落在工作区目录之内（含子目录边界）。"""
    base = os.path.realpath(_workspace(ctx))
    target = os.path.realpath(filepath)
    return target.startswith(base + os.sep)


def _is_private_state_path(filepath, ctx=None):
    """纵深防御：目标落在隔离状态目录（agent_state/，记忆/身份/对话）之内
    即属私有数据，仅 Lv.4（read_private_memory）可访问——即便工作区被误配置
    到状态目录附近，该门也兜底生效。"""
    base = os.path.realpath(_state_dir(ctx))
    target = os.path.realpath(filepath)
    return target == base or target.startswith(base + os.sep)


def tool_list_files(args, permission_manager=None, credentials=None, ctx=None):
    """列出工作区内所有文件（Lv.2 集合门在入口；私有路径门在本域包）。"""
    workspace = _workspace(ctx)
    if _is_private_state_path(workspace, ctx) and \
            not permission_manager.has_permission("read_private_memory"):
        return _DENY_PRIVATE
    try:
        names = sorted(os.listdir(workspace))
    except OSError:
        names = []
    if not names:
        return "（工作区为空）"
    lines = []
    for name in names:
        full = os.path.join(workspace, name)
        lines.append(("[目录] " if os.path.isdir(full) else "") + name)
    return "\n".join(lines)


def tool_read_file(args, permission_manager=None, credentials=None, ctx=None):
    """读取工作区文件内容（read_file 截断 1000 字符；沙箱+私有路径门在域包）。"""
    workspace = _workspace(ctx)
    filepath = os.path.join(workspace, args["filename"])
    if not _is_in_workspace(filepath, ctx):
        return _DENY_OUTSIDE
    if _is_private_state_path(filepath, ctx) and \
            not permission_manager.has_permission("read_private_memory"):
        return _DENY_PRIVATE
    if os.path.exists(filepath):
        with open(filepath, "r", encoding="utf-8") as f:
            return f.read()[:1000]
    return f"文件 {args['filename']} 不存在。"


def tool_write_file(args, permission_manager=None, credentials=None, ctx=None):
    """写工作区文件（Lv.3 集合门在入口；#297 TOTP 硬门+R2 备份+审计在域包）。"""
    workspace = _workspace(ctx)
    filepath = os.path.join(workspace, args["filename"])
    if not _is_in_workspace(filepath, ctx):
        return _DENY_OUTSIDE
    # ==== 注入缓解硬门（#297，2026-10-13 拍板）：覆盖写 × 记忆上下文 ====
    # 危害链：记忆/外部数据里的注入文本诱导模型覆盖用户已有文件
    # ——等级门是持久等级（Lv.3+ 常开）对此无效。新建文件不拦
    # （误伤面控制），仅覆盖已存在文件时要求 TOTP。
    cred = credentials or (ctx or {}).get(_CTX_CRED) or {}
    memory_context = bool(cred.get("memory_context"))
    user_message = cred.get("user_message")
    if memory_context and os.path.exists(filepath):
        secret = os.environ.get("XIAOJU3_TOTP_SECRET", "")
        ok = False
        for code in _extract_totp_candidates(user_message):
            if secret and auth_lv4.verify_totp(secret, code):
                ok = True
                break
        if not ok:
            _audit_tool_gate("write_file", args, "totp_required", ctx=ctx)
            return ("🔐 安全门：本轮对话包含记忆/外部数据，覆盖已有"
                    "文件需要主人 TOTP 确认——请在消息中附带 2FAS "
                    "当前 6 位动态码后重试（新建文件不受限）。")
        _audit_tool_gate("write_file", args, "totp_pass", ctx=ctx)
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    if os.path.exists(filepath):
        # R2 覆盖保护（2026-10-08 挂机批，安全侦察报告项 2）：覆盖
        # 已有文件前自动落带时间戳的 .bak 副本——模型一句话覆盖
        # 用户工作文件的损失可恢复（无交互场景静默备份，不加确认门）
        bak = filepath + ".bak-" + time.strftime("%Y%m%d-%H%M%S")
        shutil.copy2(filepath, bak)
        print(f"💾 [write_file] 已备份原文件: {bak}")
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(args["content"])
    return f"✅ 文件 {args['filename']} 写入成功！"


# ==================== #297 注入缓解硬门辅助（随域迁入，逐行一致） ====================

def _extract_totp_candidates(user_message):
    """用户消息中的 6 位数字候选码（逐个交 verify_totp 校验——时钟
    偏移容错由 verify 内建）。非字符串/无候选返回空列表。"""
    if not user_message:
        return []
    return re.findall(r"(?<!\d)\d{6}(?!\d)", str(user_message))


def _audit_tool_gate(tool_name, args, verdict, ctx=None):
    """工具硬门审计（settings_log 同表，只记参数键名不记值——静默）。

    落库路径：AGENT_STATE_DIR/trace.db——ctx 注入优先（tests patch 口），
    缺省回落模块默认；任何异常吞掉（审计绝不影响主链）。
    """
    try:
        conn = sqlite3.connect(os.path.join(_state_dir(ctx), "trace.db"))
        conn.execute(
            "CREATE TABLE IF NOT EXISTS settings_log ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL,"
            " actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT)")
        conn.execute(
            "INSERT INTO settings_log (ts, actor, action, detail)"
            " VALUES (?, ?, ?, ?)",
            (time.strftime("%Y-%m-%d %H:%M:%S"), "tool_gate",
             verdict + ":" + tool_name,
             str(sorted((args or {}).keys()))))
        conn.commit()
        conn.close()
    except Exception:
        pass
