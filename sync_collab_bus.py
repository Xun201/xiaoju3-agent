# -*- coding: utf-8 -*-
"""sync_collab_bus · 发版时把开发仓库的协作总线同步到安装目录（M6，2026-11-10）。

老板令：「生产环境绝不允许直接读仓库的 Markdown」——生产只读写安装目录
`xiaoju3_data/collab/` 下的副本；仓库 `_dev/` 里的 TASK_BUS / SYNC_DEEPSEEK
通过本脚本在**打包/发版时**单向同步过去（仓库是编辑端，安装目录是运行端）。

用法：
    python sync_collab_bus.py                 # 同步到缺省安装目录
    python sync_collab_bus.py --to <目录>      # 指定 collab 目录
    python sync_collab_bus.py --dry-run

纪律：只复制「任务/同步总线」两件文本；覆盖前留 .bak-<时间戳>；
任何失败返回非零但不抛栈（构建脚本尾部调用，不拖垮打包）。
"""
from __future__ import annotations

import argparse
import datetime
import os
import shutil
import sys

FILES = ("TASK_BUS.md", "SYNC_DEEPSEEK.md")
DEFAULT_TO = os.path.join(r"F:\XUNandxiaoju3", "xiaoju3_data", "collab")


def repo_dev_dir(repo_root=None):
    root = repo_root or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(root, "_dev")


def sync(to_dir, dry_run=False, repo_root=None):
    src_dir = repo_dev_dir(repo_root)
    os.makedirs(to_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    report = {"copied": [], "missing": [], "backup": [], "to": to_dir,
              "dry_run": dry_run}
    for name in FILES:
        src = os.path.join(src_dir, name)
        dst = os.path.join(to_dir, name)
        if not os.path.isfile(src):
            report["missing"].append(name)
            continue
        report["copied"].append(name)
        if dry_run:
            continue
        if os.path.isfile(dst):
            bak = dst + ".bak-" + stamp
            shutil.copy2(dst, bak)
            report["backup"].append(bak)
        shutil.copy2(src, dst)
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description="仓库协作总线 → 安装目录单向同步")
    ap.add_argument("--to", default=os.environ.get("XIAOJU3_COLLAB_DIR", DEFAULT_TO))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    rep = sync(args.to, dry_run=args.dry_run)
    print("[%s] 目标: %s" % ("DRY-RUN" if args.dry_run else "SYNC", rep["to"]))
    print("  已同步: %s" % (", ".join(rep["copied"]) or "(无)"))
    if rep["missing"]:
        print("  源缺失: %s" % ", ".join(rep["missing"]))
    if rep["backup"]:
        print("  已备份: %d 份（.bak-时间戳）" % len(rep["backup"]))
    return 0 if rep["copied"] else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
