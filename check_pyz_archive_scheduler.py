"""check_pyz_archive_scheduler.py —— 批T22 归档调度器验包闸（2026-12-07）。

验证 PyInstaller 产物内嵌 PYZ 归档含 archive_scheduler 模块
（函数内延迟 import 对静态分析不可见，必须开 PYZ 实名核查）。
用法：python check_pyz_archive_scheduler.py <exe 路径>   退出码 0=在包 1=缺。
注：临时解包文件写 F:\\（C 盘红线），用完即删。
"""
import os
import sys

from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader

TMP_PYZ = r"F:\Orangepi_number3\.scratch\pc2pc_probe\PYZ_check_t22.pyz"


def main():
    if len(sys.argv) != 2:
        print("[FAIL] 用法: python check_pyz_archive_scheduler.py <exe 路径>")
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
    has = any(e == "archive_scheduler" or e.startswith("archive_scheduler.")
              for e in zr.toc)
    print("[闸] %s 内嵌 PYZ 模块总数=%d" % (exe, len(zr.toc)))
    if has:
        print("[闸] archive_scheduler 在 PYZ，PASS")
        try:
            os.remove(TMP_PYZ)
        except OSError:
            pass
        return 0
    print("[FAIL] PYZ 缺 archive_scheduler——spec hiddenimports 漏收或构建异常。")
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("[FAIL] 验包异常（非 PyInstaller 产物或产物损坏）: %r" % e)
        sys.exit(1)
