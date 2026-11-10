#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""#373 凭据管理器灌钥 CLI（管理员手动把 master_secret 灌入 Windows 凭据管理器）。

动作三件：set（stdin 灌入）/ get（验在位+长度，不回显内容）/ delete（删除）。
纪律（铁律照抄）：
  - secret 绝不进命令行历史：set 只从 stdin 读（管理员用粘贴或管道喂），
    绝不接受命令行参数传钥；
  - secret 绝不落文件：get 只验在位+长度，绝不打印 secret 内容（hex/明文
    都不出）；
  - 失败清晰报错（VaultError 原样透传人话），绝不瞎兜底；
  - 与 tunnel_client 解析链同一凭据名（secret_vault.CRED_NAME 单一事实源）。

用法（管理员 PowerShell）：
  python scripts/relay_secret_vault.py set     # 提示后粘贴 64 位 hex 回车
  Get-Content _dev\\relay\\secret.key | python scripts/relay_secret_vault.py set
  python scripts/relay_secret_vault.py get     # 只报在位/长度/指纹前 16 位
  python scripts/relay_secret_vault.py delete
"""
import getpass
import hashlib
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import secret_vault   # noqa: E402


def _read_secret_hex_from_stdin():
    """stdin 读 64 位 hex（32B master_secret 口径=tunnel_client.read_master_secret_file
    的文件形态）；getpass 隐藏回显，绝不回显、绝不写日志。"""
    try:
        text = getpass.getpass("粘贴 master_secret (64 位 hex) 然后回车: ")
    except Exception as e:
        raise SystemExit("stdin 读取失败: %r" % e)
    hexstr = text.strip()
    if len(hexstr) != 64 or any(c not in "0123456789abcdefABCDEF" for c in hexstr):
        raise SystemExit("输入不是 64 位 hex（当前长度 %d）——拒绝写入凭据管理器"
                         % len(hexstr))
    return bytes.fromhex(hexstr)


def main(argv):
    action = argv[1] if len(argv) > 1 else ""
    if action == "set":
        raw = _read_secret_hex_from_stdin()
        secret_vault.write_secret(raw)
        print("已写入凭据管理器: %s（32B，Persist=LOCAL_MACHINE）" % secret_vault.CRED_NAME)
        return 0
    if action == "get":
        raw = secret_vault.read_secret()   # 凭据不存在/损坏在此抛 VaultError
        fp = hashlib.sha256(raw).hexdigest()[:16]
        print("凭据在位: %s  长度=%dB  SHA256指纹前16=%s" % (
            secret_vault.CRED_NAME, len(raw), fp))
        return 0
    if action == "delete":
        secret_vault.delete_secret()
        print("已删除凭据: %s" % secret_vault.CRED_NAME)
        return 0
    print(__doc__.strip())
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
