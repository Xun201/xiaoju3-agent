# -*- coding: utf-8 -*-
"""check_pyz_bs4.py —— 生产打包验包闸（2026-11-04 老板令）。

验证 PyInstaller 产物内嵌 PYZ 归档含 bs4 模块全套。
教训固化：bs4 是纯 Python 包，打进 PYZ 归档（exe 内嵌），**不落
_internal 目录**——查目录永远查不到，必须开 PYZ 验。
用法：python check_pyz_bs4.py <exe 路径>   退出码 0=在包 1=缺。
"""
import os
import sys
import tempfile

from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader


def main():
    if len(sys.argv) != 2:
        print("[FAIL] 用法: python check_pyz_bs4.py <exe 路径>")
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
    tmp = os.path.join(tempfile.mkdtemp(prefix="xj3pyz_"), "PYZ.pyz")
    with open(tmp, "wb") as f:
        f.write(ar.extract(pyz_name))
    zr = ZlibArchiveReader(tmp)
    has_bs4 = any(e == "bs4" or e.startswith("bs4.") for e in zr.toc)
    print("[闸] %s 内嵌 PYZ 模块总数=%d" % (exe, len(zr.toc)))
    if has_bs4:
        print("[闸] bs4 在 PYZ，PASS")
        return 0
    print("[FAIL] PYZ 缺 bs4——构建环境未装 beautifulsoup4 或打包漏收。")
    print("       修复: pip install beautifulsoup4 后重建。禁止交付降级包。")
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("[FAIL] 验包异常（非 PyInstaller 产物或产物损坏）: %r" % e)
        sys.exit(1)
