"""check_pyz_pc2pc.py —— 批T24 装机前验包闸（2026-12-08）。

实名核查两个新符号是否真进了包：
  - xiaoju3_dashboard 模块内的 `_build_phone_entry`（设备清单手机条目修复）
  - tunnel_client 模块内的 `connected_peer`（隧道对端会话快照公开口）
PYZ TOC 只列模块名不含函数名，故须解出模块 code object 后递归扫 co_names。
用法：python check_pyz_pc2pc.py <exe 路径>   退出码 0=两符号都在 1=缺。
临时解包文件写 F:\\（C 盘红线），用完即删。
"""
import os
import sys

from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader

TMP_PYZ = r"F:\Orangepi_number3\.scratch\pc2pc_probe\PYZ_check_t24.pyz"
TARGETS = {"xiaoju3_dashboard": "_build_phone_entry",
           "tunnel_client": "connected_peer"}


def code_names(code, acc):
    acc.update(code.co_names)
    for const in code.co_consts:
        if hasattr(const, "co_names"):
            code_names(const, acc)


def main():
    if len(sys.argv) != 2:
        print("[FAIL] 用法: python check_pyz_pc2pc.py <exe 路径>")
        return 1
    exe = sys.argv[1]
    if not os.path.exists(exe):
        print("[FAIL] exe 不存在: " + exe)
        return 1
    ar = CArchiveReader(exe)
    pyz_name = next((k for k in ar.toc if "PYZ" in str(k)), None)
    if pyz_name is None:
        print("[FAIL] exe 内未找到 PYZ 归档")
        return 1
    os.makedirs(os.path.dirname(TMP_PYZ), exist_ok=True)
    with open(TMP_PYZ, "wb") as f:
        f.write(ar.extract(pyz_name))
    zr = ZlibArchiveReader(TMP_PYZ)
    print("[闸] %s 内嵌 PYZ 模块总数=%d" % (exe, len(zr.toc)))
    rc = 0
    for mod, symbol in TARGETS.items():
        if mod not in zr.toc:
            print(f"[FAIL] PYZ 缺模块 {mod}")
            rc = 1
            continue
        code = zr.extract(mod)
        names = set()
        code_names(code, names)
        if symbol in names:
            print(f"[闸] {mod} 含符号 {symbol} —— 找到，PASS")
        else:
            print(f"[FAIL] {mod} 内未找到符号 {symbol}")
            rc = 1
    try:
        os.remove(TMP_PYZ)
    except OSError:
        pass
    return rc


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("[FAIL] 验包异常: %r" % e)
        sys.exit(1)
