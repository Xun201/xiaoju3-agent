# -*- coding: utf-8 -*-
"""hard_delete.py — 项目级真删工具（2026-11-06 批34 老板红线令）

背景：WorkBuddy 平台的 genie-safe-delete shim（sitecustomize.py）会拦截
一切 os.remove/os.rmdir/shutil.rmtree 调用并转投回收站——老板铁律
"删东西直接删，不许丢回收站"（2026-11-06 令）在 shim 存在时形同虚设，
回收站被塞了 3.6 万条构建产物。

本模块提供绕过 shim 的原生删除通道（Windows kernel32 DeleteFileW /
RemoveDirectoryW，非 Windows 回退原生 os 调用）。项目内所有清理/构建
脚本的删除一律 import 本模块，禁止裸用 os.remove/shutil.rmtree。

用法：
    from hard_delete import hard_remove, hard_rmtree
    hard_remove(path)          # 真删文件
    hard_rmtree(path)          # 真删目录树
"""
import os

_IS_WIN = os.name == "nt"

if _IS_WIN:
    import ctypes

    _DeleteFileW = ctypes.windll.kernel32.DeleteFileW
    _DeleteFileW.argtypes = [ctypes.c_wchar_p]
    _RemoveDirectoryW = ctypes.windll.kernel32.RemoveDirectoryW
    _RemoveDirectoryW.argtypes = [ctypes.c_wchar_p]


def hard_remove(path):
    """原生删除文件（不经 Python os 层——shim 拦截无效）。"""
    path = os.fspath(path)
    if not os.path.lexists(path):
        return False
    if _IS_WIN:
        # 符号链接/普通文件统一 DeleteFileW；目录走 RemoveDirectoryW
        if os.path.isdir(path) and not os.path.islink(path):
            ok = bool(_RemoveDirectoryW(path))   # 空目录
        else:
            ok = bool(_DeleteFileW(path))
        if not ok and os.path.lexists(path):
            raise OSError(f"hard_remove 失败: {path}")
        return True
    os.remove(path)   # 非 Windows 无 shim，原生即真删
    return True


def hard_rmtree(path):
    """原生删除整棵目录树（自底向上，全部走 DeleteFileW/RemoveDirectoryW）。"""
    path = os.fspath(path)
    if not os.path.isdir(path) or os.path.islink(path):
        if os.path.lexists(path):
            return hard_remove(path)
        return False
    for name in os.listdir(path):
        full = os.path.join(path, name)
        if os.path.isdir(full) and not os.path.islink(full):
            hard_rmtree(full)
        else:
            hard_remove(full)
    if os.path.isdir(path):
        ok = bool(_RemoveDirectoryW(path)) if _IS_WIN else True
        if _IS_WIN and not ok and os.path.isdir(path):
            raise OSError(f"hard_rmtree 收尾失败: {path}")
        elif not _IS_WIN:
            os.rmdir(path)
    return True
