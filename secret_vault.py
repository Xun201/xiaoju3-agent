#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#373 云中继 master_secret 安全渠道：Windows 凭据管理器存储通道。

2026-11-10 老板拍板：secret 渠道 = Windows Credential Manager（安全第一，
绝不明文存储）。本模块用 ctypes 直接调 advapi32 原生 API（CredWriteW /
CredReadW / CredDeleteW），零第三方依赖（机箱原则）。

设计纪律（铁律照抄）：
  - General 凭据类型（CRED_TYPE_GENERIC=1），凭据名 xiaoju3/relay/master_secret；
  - secret 落凭据 Blob（32B 原始字节），身份/账户不进凭据体系（Persist=LOCAL_MACHINE
    会要求管理员写权限，USER 作用域即当前账户私有，够用且无 UAC 摩擦）；
  - 失败路径清晰报错不瞎兜底：所有失败抛 VaultError（带 GetLastError 原码），
    绝不返回 None 静默降级、绝不回退明文文件；
  - 绝不打印 secret 内容（repr/日志一律只出现长度与凭据名）；
  - 非 Windows 平台：显式 VaultError（渠道拍板只针对 Windows 生产机）。

CRED 结构（wincred.h，x64 下 CREDENTIAL 字段 8 字节对齐）:
  Flags, Type, TargetNameW*, CommentW*, LastWritten(FILETIME 8B),
  CredentialBlobSize(4B+4B pad), CredentialBlob*, Persist, AttributeCount,
  Attributes*, TargetAliasW*, UserNameW*
"""
import ctypes
from ctypes import wintypes
import os

# 凭据名（与 CLI 工具 scripts/relay_secret_vault.py、解析链共用单一事实源）
CRED_NAME = "xiaoju3/relay/master_secret"
CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
CRED_PERSIST_USER = 1
# CredReadW flags：无特殊要求，0 即可
ERROR_NOT_FOUND = 1168          # 凭据不存在（GetLastError）
ERROR_NO_SUCH_LOGON_SESSION = 1312

# advapi32 原型（stdcall；Win32 默认调用约定）
_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

class CREDENTIAL(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_byte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]

PCREDENTIAL = ctypes.POINTER(CREDENTIAL)

_advapi32.CredWriteW.argtypes = [PCREDENTIAL, wintypes.DWORD]
_advapi32.CredWriteW.restype = wintypes.BOOL
_advapi32.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                wintypes.DWORD, ctypes.POINTER(PCREDENTIAL)]
_advapi32.CredReadW.restype = wintypes.BOOL
_advapi32.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
_advapi32.CredDeleteW.restype = wintypes.BOOL
_advapi32.CredFree.argtypes = [ctypes.c_void_p]
_advapi32.CredFree.restype = None


class VaultError(ValueError):
    """凭据管理器操作失败（含平台不支持）。带 Windows 错误码，人话+原码。

    继承 ValueError：调用方（tunnel_client.read_master_secret_file 及
    dashboard 各处）既有 except ValueError 口径无需改动即可兜住。
    """


def is_windows():
    """渠道适用性：仅 Windows（生产机口径）。"""
    return os.name == "nt"


def has_credential(cred_name=CRED_NAME):
    """凭据存在性探测（解析链用）：存在=True；不存在/读取失败=False。

    绝不抛——解析链语义是「该级未命中则继续走文件链」；失败细节由
    read_secret 在真读取时如实报错。
    """
    try:
        read_secret(cred_name)
        return True
    except VaultError:
        return False


def write_secret(raw, cred_name=CRED_NAME, comment=None):
    """secret 32B 原始字节写入凭据管理器（General / USER 持久化）。

    成功返回 True；任何失败抛 VaultError（绝不静默、绝不兜底明文）。
    """
    if not is_windows():
        raise VaultError("非 Windows 平台不支持凭据管理器渠道")
    if not isinstance(raw, (bytes, bytearray)):
        raise VaultError("secret 必须是 bytes（拒绝 str/hex 落库）")
    raw = bytes(raw)
    if len(raw) == 0:
        raise VaultError("secret 为空，拒绝写入")
    blob = (ctypes.c_byte * len(raw)).from_buffer_copy(raw)
    cred = CREDENTIAL()
    cred.Flags = 0
    cred.Type = CRED_TYPE_GENERIC
    cred.TargetName = cred_name
    cred.Comment = comment or "xiaoju3 relay master_secret (len=%d)" % len(raw)
    cred.CredentialBlobSize = len(raw)
    cred.CredentialBlob = ctypes.cast(blob, ctypes.POINTER(ctypes.c_byte))
    # Persist=LOCAL_MACHINE：同一台机器所有账户可读（生产机单账户机器，
    # 服务/计划任务换账户跑也能读）；写此持久化级别需要管理员权限，
    # 失败时按原码报错交由管理员用 CLI 灌入，绝不降级。
    cred.Persist = CRED_PERSIST_LOCAL_MACHINE
    cred.AttributeCount = 0
    cred.Attributes = None
    cred.TargetAlias = None
    cred.UserName = None
    if not _advapi32.CredWriteW(ctypes.byref(cred), 0):
        code = ctypes.get_last_error()
        raise VaultError("CredWriteW 失败 (%s): Win32 错误码 %d"
                         % (cred_name, code))
    return True


def read_secret(cred_name=CRED_NAME):
    """从凭据管理器读 secret 原始字节；凭据不存在/损坏抛 VaultError。

    绝不打印 Blob 内容（错误信息只带凭据名与错误码）。
    """
    if not is_windows():
        raise VaultError("非 Windows 平台不支持凭据管理器渠道")
    pcred = PCREDENTIAL()
    if not _advapi32.CredReadW(cred_name, CRED_TYPE_GENERIC, 0,
                               ctypes.byref(pcred)):
        code = ctypes.get_last_error()
        if code == ERROR_NOT_FOUND:
            raise VaultError("凭据不存在 (%s)：请用 scripts/relay_secret_vault.py set 灌入" % cred_name)
        raise VaultError("CredReadW 失败 (%s): Win32 错误码 %d"
                         % (cred_name, code))
    try:
        cred = pcred.contents
        size = int(cred.CredentialBlobSize)
        blob_ptr = ctypes.cast(cred.CredentialBlob,
                               ctypes.POINTER(ctypes.c_byte))
        if size == 0 or not blob_ptr:
            raise VaultError("凭据 Blob 为空 (%s)" % cred_name)
        return ctypes.string_at(cred.CredentialBlob, size)   # 按 BlobSize 真实拷贝
    finally:
        _advapi32.CredFree(ctypes.cast(pcred, ctypes.c_void_p))


def delete_secret(cred_name=CRED_NAME):
    """删除凭据；不存在抛 VaultError（删不存在的东西=配置漂移信号，不静默）。"""
    if not is_windows():
        raise VaultError("非 Windows 平台不支持凭据管理器渠道")
    if not _advapi32.CredDeleteW(cred_name, CRED_TYPE_GENERIC, 0):
        code = ctypes.get_last_error()
        if code == ERROR_NOT_FOUND:
            raise VaultError("凭据不存在 (%s)：无需删除" % cred_name)
        raise VaultError("CredDeleteW 失败 (%s): Win32 错误码 %d"
                         % (cred_name, code))
    return True
