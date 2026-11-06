# -*- coding: utf-8 -*-
"""cleanup_trash.py — 构建垃圾一次性彻底清理（2026-11-06 批34 老板令）

清理对象（真删不进回收站——走 hard_delete 原生通道）：
  1. dist/xiaoju3-test 与 dist/xiaoju3 内的 .env.example（打包误携带）
  2. 项目内散落的 .db_daily_watermark 测试残留
  3. 回收站中本项目产生的条目（F 盘 $Recycle.Bin 内 $I/$R 对——
     原路径含 Orangepi_number3 / XUNandxiaoju3 的全部清掉，
     老板铁律"不许丢回收站留给老板删"）

用法：python cleanup_trash.py [--dry-run]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hard_delete import hard_remove, hard_rmtree

ROOT = os.path.dirname(os.path.abspath(__file__))
DRY = "--dry-run" in sys.argv


def clean_build_trash():
    n = 0
    for sub in ("dist/xiaoju3", "dist/xiaoju3-test", "dist/phone"):
        base = os.path.join(ROOT, sub)
        if not os.path.isdir(base):
            continue
        for cur, dirs, files in os.walk(base):
            for f in files:
                if f == ".env.example":
                    p = os.path.join(cur, f)
                    print("  删:", p)
                    if not DRY:
                        hard_remove(p)
                    n += 1
    # 项目根散落的 watermark（agent_state 数据区除外——那是生产数据）
    for cur, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in
                   ("agent_state", "__pycache__", "node_modules", "_dev", ".git")]
        for f in files:
            if f == ".db_daily_watermark":
                p = os.path.join(cur, f)
                print("  删:", p)
                if not DRY:
                    hard_remove(p)
                n += 1
    return n


def clean_recycle_bin():
    """清 F 盘回收站里本项目产生的条目（$I 元信息 + $R 内容对删）。"""
    import struct
    rb = r"F:\$Recycle.Bin"
    n = 0
    if not os.path.isdir(rb):
        return 0
    for sid in os.listdir(rb):
        sd = os.path.join(rb, sid)
        if not os.path.isdir(sd):
            continue
        for f in os.listdir(sd):
            if not f.startswith("$I"):
                continue
            ip = os.path.join(sd, f)
            rp = os.path.join(sd, "$R" + f[2:])
            try:
                with open(ip, "rb") as fh:
                    ver = struct.unpack("<q", fh.read(8))[0]
                    fh.read(8)
                    if ver == 2:
                        fh.read(8)
                    ln = struct.unpack("<i", fh.read(4))[0]
                    orig = fh.read(ln).decode("utf-16-le", "replace")
                # [批35 宽容匹配] $I v1 解析可能截断——含 orangepi/xiaoju/
                # 小橘 任一特征即认（覆盖存证/旧目录/截断形态）
                low = orig.lower()
                if not any(k in low for k in
                           ("orangepi", "xiaoju", "小橘")):
                    continue   # 非本项目条目不碰
                print("  回收站清:", orig[:80])
                if not DRY:
                    if os.path.isdir(rp) and not os.path.islink(rp):
                        hard_rmtree(rp)
                    elif os.path.lexists(rp):
                        hard_remove(rp)
                    hard_remove(ip)
                n += 1
            except Exception as e:
                print("  跳过(损坏条目):", f, str(e)[:40])
    return n


if __name__ == "__main__":
    print(("[dry-run] " if DRY else "") + "① 清理构建垃圾（.env.example/watermark）…")
    n1 = clean_build_trash()
    print(("[dry-run] " if DRY else "") + f"② 清理回收站本项目条目…")
    n2 = clean_recycle_bin()
    print(f"完成：构建垃圾 {n1} 项 / 回收站 {n2} 项"
          + ("（dry-run 未执行）" if DRY else "（已真删）"))
