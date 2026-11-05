# -*- coding: utf-8 -*-
"""小橘3号 · system 域工具包（system_manage + restart_service，最高危域）。

插件乐高化 P4 批（2026-11-05 老板令：最高危域最后动，此时前四批已验证
模式、安全网最厚）。安全件逐行随迁零语义变更：
- system_manage：component 防注入校验（不做静默清洗，非规范形态一律拒）
  + R3 pip 安装白名单（28 包）+ subprocess 封装；
- restart_service：先答复后 2 秒自尽（Timer + os._exit），无目标参数、
  无操作系统级调用面。

mock 锚兼容（晚绑定标准，P1-P3 已立）：
- tests/test_tools:723 mock.patch.object(tools, "subprocess") —— 域包
  执行 pip 时经 sys.modules["tools"].subprocess 解析；
- tests/test_tools:1322-1325 mock.patch.object(tools.os, "_exit") 与
  (tools.threading, "Timer") —— 同经 tools 命名空间晚绑定解析。
"""
import os
import re
import subprocess
import sys
import threading
import time


def _tools_attr(name):
    """晚绑定读 tools 命名空间属性（mock.patch.object 生效口），无则 None。"""
    tools_mod = sys.modules.get("tools")
    return getattr(tools_mod, name, None) if tools_mod is not None else None


# component 名合法字符（防 pip 参数注入；另拒绝以 - 开头的名字）
_COMPONENT_PATTERN = re.compile(r"[A-Za-z0-9._-]+")

# R3 安装白名单（2026-10-08 挂机批，安全侦察报告项 3）：system_manage 的
# pip install 面向模型暴露，任意包=安装钩子任意代码执行——收敛为常用库
# 白名单；白名单外 install 拒绝并提示主人手动安装；uninstall 不受限
# （卸载存量环境包属运维操作，注入面已被 _is_valid_component 拦截）。
# 匹配按主名归一（剥 extras/版本比较符，大小写不敏感）。
_SYSTEM_MANAGE_INSTALL_WHITELIST = frozenset((
    "requests", "httpx", "aiohttp", "beautifulsoup4", "bs4", "lxml",
    "openpyxl", "python-docx", "pypdf", "pypdf2", "pillow", "pandas",
    "numpy", "matplotlib", "psutil", "pyyaml", "yaml", "qrcode",
    "chardet", "python-dateutil", "jieba", "pypinyin", "flask",
    "flask-cors", "websockets", "websocket-client", "cryptography",
    "rich", "tqdm",
))

# 权限门禁拒绝文案（与 tools.py 历史文案逐字节一致——tests 断言锁定）
_DENY_LV4_SYSTEM = ("❌ 安全拒绝：当前权限不足，装卸系统组件需要 "
                    "Lv.4（主人级）权限。请先 /lv4_auth confirm <动态密码> 授权。")


def _is_valid_component(component):
    """组件名校验：仅字母数字 ._- 且不得以 - 开头（防注入）。

    不做静默清洗（不 strip/不过滤后放行）：非规范形态一律拒绝。
    """
    name = str(component or "")
    if not name or name.startswith("-"):
        return False
    return bool(_COMPONENT_PATTERN.fullmatch(name))


def _install_whitelisted(component):
    """组件名查安装白名单（大小写不敏感）。extras/版本形态（[ ] = < > 等）
    到不了这里——先被 _is_valid_component 防注入校验拒绝，故无需归一。"""
    return str(component or "").strip().lower() in _SYSTEM_MANAGE_INSTALL_WHITELIST


def _pip_run(cmd):
    """subprocess 封装（晚绑定：mock.patch.object(tools, "subprocess") 生效口；
    缺席回落本模块 import 的真实 subprocess）。"""
    sub = _tools_attr("subprocess") or subprocess
    import win_process
    proc = sub.run(cmd, capture_output=True, text=True, timeout=600,
                   creationflags=win_process.creation_flags())
    return proc


def _system_manage(action, component):
    """pip 装卸系统组件（subprocess 封装；测试经 mock 替换 subprocess.run）。

    install -> pip install <component>；uninstall -> pip uninstall -y <component>。
    """
    if action == "install":
        cmd = [sys.executable, "-m", "pip", "install", component]
        verb = "安装"
    else:
        cmd = [sys.executable, "-m", "pip", "uninstall", "-y", component]
        verb = "卸载"
    try:
        proc = _pip_run(cmd)
    except Exception as e:
        return f"❌ 组件 {component} {verb}失败: {e}"
    if proc.returncode == 0:
        return f"✅ 组件 {component} {verb}完成！"
    tail = ((proc.stderr or "") + (proc.stdout or "")).strip()[-300:]
    return f"❌ 组件 {component} {verb}失败：{tail}"


def tool_system_manage(args, permission_manager=None, credentials=None,
                       ctx=None):
    """一键装卸系统组件（Lv.4 等级门禁在分支内；防注入+白名单在域包）。"""
    action = args.get("action")
    component = args.get("component")
    if not action or not component:
        return "❌ 缺少参数：需要提供 action (install/uninstall) 和 component (组件名)"
    if action not in ("install", "uninstall"):
        return f"❌ 不支持的 action: {action}，仅支持 install / uninstall"
    if not _is_valid_component(component):
        return ("❌ 安全拒绝：组件名非法（仅允许字母、数字、点、下划线、"
                "连字符，且不得以 - 开头），疑似注入已拦截！")
    if action == "install" and not _install_whitelisted(component):
        # R3 安装白名单（2026-10-08 挂机批）：任意 PyPI 包=安装钩子
        # 任意代码执行，白名单外拒绝并引导主人手动安装
        return (f"❌ 安全拒绝：组件 {component} 不在安装白名单"
                "（防任意包安装执行代码）。请主人手动 pip install，"
                "或确认常用后再申请扩容白名单。")
    if not permission_manager.has_permission("system_manage"):
        return _DENY_LV4_SYSTEM
    return _system_manage(action, component)


def tool_restart_service(args, permission_manager=None, credentials=None,
                         ctx=None):
    """重启小橘3号自身进程（Lv.4 专属）。

    复活链：Linux start.sh 守护循环 2 秒自动拉起；Windows 形态由
    desktop_launcher.py 监督线程负责（批次②）。禁止重启操作系统：
    本工具无任何目标参数、无系统级调用面，只退出自身 Python 进程。

    ⚠️ mock 锚（tests/test_tools RestartServiceTests）：os._exit 与
    threading.Timer 均经 tools 命名空间晚绑定解析——patch tools.os/
    tools.threading 即拦截，绝不真退出。
    """
    result = ("✅ 重启指令已受理，小橘3号将在 2 秒后重启，"
              "稍候再叫我哦~")
    os_mod = _tools_attr("os") or os
    threading_mod = _tools_attr("threading") or threading
    timer = threading_mod.Timer(2.0, os_mod._exit, args=(0,))
    timer.daemon = False   # 回复先经 Flask 刷出，再执行退出
    timer.start()
    return result
