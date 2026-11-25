# -*- coding: utf-8 -*-
"""跨版本设置保留锚（2026-11-21 老板令）。

事实链：控制台把深色/白色主题存在浏览器 localStorage；pywebview 的
webview.start() 缺省 private_mode=True，WebView2 用内存态 profile →
localStorage 不落盘，主题与页面状态每次重启/升级都归零。

修法：private_mode=False + storage_path 固定到数据根下 xiaoju3_data/
webview_profile（不在 _internal，升级覆盖不到）。本文件把这条锁死。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _launcher_src():
    with open(os.path.join(ROOT, "desktop_launcher.py"), encoding="utf-8") as f:
        return f.read()


def _start_call_block():
    """只取真实调用语句（锚语句形态，不锚 docstring 里的同形字）。"""
    src = _launcher_src()
    at = src.index("webview.start(_navigate_when_ready")
    return src[at:at + 600]


def test_private_mode_disabled():
    """必须显式关掉无痕模式，否则 localStorage 永不落盘。"""
    block = _start_call_block()
    assert "private_mode=False" in block, \
        "webview.start 必须显式 private_mode=False，否则主题设置每次重启丢失"


def test_storage_path_pinned_outside_internal():
    """storage_path 必须显式传入，且目标目录不能落在 _internal。"""
    block = _start_call_block()
    assert "storage_path=_profile" in block, \
        "webview.start 必须显式传 storage_path，否则 profile 落在默认位置、升级未必保住"
    src = _launcher_src()
    path_line = [ln for ln in src.splitlines() if "webview_profile" in ln and "join" in ln]
    assert path_line, "profile 路径构造行缺失"
    assert all("_internal" not in ln for ln in path_line), \
        "profile 不能指向 _internal（升级时会被整个替换）"


def test_profile_dir_built_from_data_root():
    """路径必须由 PROJECT_ROOT（数据根）派生，不能用相对路径或 exe 目录。"""
    src = _launcher_src()
    assert re.search(r"from xiaoju3 import PROJECT_ROOT", src), \
        "profile 路径须由 PROJECT_ROOT 派生，保证升级后仍是同一目录"
    assert 'os.path.join(_data_root, "xiaoju3_data", "webview_profile")' in src


def test_theme_uses_localstorage():
    """主题读写走 localStorage——上面两条保证它跨重启/跨版本留存。"""
    with open(os.path.join(ROOT, "console.js"), encoding="utf-8") as f:
        js = f.read()
    assert "localStorage.setItem(THEME_KEY" in js
    assert "localStorage.getItem(THEME_KEY)" in js
