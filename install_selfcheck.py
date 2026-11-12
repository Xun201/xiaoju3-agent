#!/usr/bin/env python3
"""安装体检 · 应用本体实现（批106，2026-11-12）。

背景（bug_fix 事件库 2026-11-12）：批105 的体检是外部 bat/ps1 方案，在用户机
上三处断链（ps1 未随包 / install_gate.py 未随包 / 依赖系统 python），是假功能。
机箱原则修法：自检逻辑进应用本体——本模块随 PYZ 分发，自带运行时，
永不依赖用户机装没装 Python、不依赖仓库文件。

职责：只读复用 install_gate.scan()+judge() 做全机版本互斥盘点，
结论翻成人话，落盘报告 + 结构化 JSON。全程只读，不杀进程、不写注册表。

入口：
    xiaoju3.exe --install-check            # 冻结包：跑体检→落报告→记事本打开
    POST /api/selfcheck                    # 控制台：返回结构化结果（同一次体检）
    python install_selfcheck.py            # 源码形态：打印报告
"""
from __future__ import annotations

import datetime
import os
import sys

import paths  # 双根路径锚：报告落数据根 xiaoju3_data/，frozen 下同样可写

REPORT_FILENAME = "install_selfcheck.txt"


def _expect_version() -> str:
    """期望版本单一事实源：xiaoju3.XIAOJU3_VERSION（随包常量，frozen 可读）。

    不用 install_gate.repo_version()——它读 REPO/xiaoju3.py 磁盘文件，
    冻结包里没有仓库，正是批105「依赖开发环境」的复发点。
    xiaoju3 顶层 import 零副作用（模块 docstring 明文保证）。
    """
    from install_gate import norm_version
    from xiaoju3 import XIAOJU3_VERSION
    return norm_version(XIAOJU3_VERSION)


def run(expect: str | None = None) -> dict:
    """跑一次只读体检，返回结构化结果（/api/selfcheck 与 CLI 共用）。"""
    from install_gate import (
        independent_instances,
        judge,
        norm_version,
        scan,
    )

    expect = norm_version(expect) if expect else _expect_version()
    points, active_roots, running, run_rows, lnk_rows, uninstall_rows = scan()
    # 🐛 自排除（2026-11-12 clean-sim 实锤）：体检进程自身也是 xiaoju3.exe，
    # 不排除就会把自己计成"运行实例"，装机时点体检必假报"多开/活动指向分散"。
    me_exe = os.path.normcase(os.path.normpath(sys.executable or ""))
    running = [r for r in running
               if os.path.normcase(os.path.normpath(
                   r[1] if not isinstance(r, str) else r)) != me_exe]
    ok, reasons = judge(points, active_roots, expect, running)

    # lnk 去重口径与 install_gate.report() 一致：(lnk 全路径, 目标) 唯一
    seen_lnk = set()
    dedup_lnk = []
    for lp, tgt, src_dir in lnk_rows:
        key = (os.path.normcase(os.path.normpath(lp)),
               os.path.normcase(os.path.normpath(tgt)))
        if key not in seen_lnk:
            seen_lnk.add(key)
            dedup_lnk.append((lp, tgt, src_dir))

    point_rows = []
    for e in sorted(points.values(), key=lambda x: x["path"]):
        point_rows.append({
            "path": e["path"],
            "version": e.get("version"),
            "sources": sorted(e.get("sources", ())),
            "quarantined": bool(e.get("quarantined")),
        })

    return {
        "ok": ok,
        "version": expect,
        "checked_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "reasons": reasons,
        "conclusion": human_conclusion(ok, expect, reasons),
        "points": point_rows,
        "running_count": len(running),
        "independent_instances": len(independent_instances(running)),
        "autostart": [{"name": n, "exe": exe} for n, exe, _l in run_rows],
        "shortcuts": [{"lnk": lp, "target": tgt, "area": src_dir}
                      for lp, tgt, src_dir in dedup_lnk],
        "uninstalls": [{"dir": loc, "label": label}
                       for loc, label in uninstall_rows],
    }


def human_conclusion(ok: bool, expect: str, reasons: list[str]) -> str:
    """门禁结论翻成人话（批105 口径延续）：一句话，给用户看。"""
    if ok:
        return ("✅ 体检通过——本机只安装了这一个版本（v%s），"
                "自启和快捷方式都指向它，环境正常。" % expect)
    lines = ["⚠️ 体检发现 %d 个问题：" % len(reasons)]
    lines.extend("%d. %s" % (i, r) for i, r in enumerate(reasons, 1))
    lines.append("建议：重新运行最新的 小橘3号 安装包（setup.exe）覆盖安装一次，"
                 "装完它会自动接管唯一版本。")
    return "\n".join(lines)


def report_text(result: dict) -> str:
    """人话结论 + 原始明细附录（用户看得懂的部分在前，机器可查的在后）。"""
    L = []
    L.append("小橘3号 安装体检报告")
    L.append("时间：%s    期望版本：v%s" % (result["checked_at"], result["version"]))
    L.append("")
    L.append("【结论】")
    L.append(result["conclusion"])
    L.append("")
    L.append("【原始明细（附录）】")
    L.append("--- 已安装实例（含隔离区）---")
    if not result["points"]:
        L.append("  （无）")
    for p in result["points"]:
        L.append("  %-52s v%-10s %s%s"
                 % (p["path"], p["version"] or "?",
                    ", ".join(p["sources"]),
                    "  [隔离区退役副本]" if p["quarantined"] else ""))
    L.append("--- 自启指向 ---")
    if not result["autostart"]:
        L.append("  （无）")
    for a in result["autostart"]:
        L.append("  %-28s → %s" % (a["name"], a["exe"]))
    L.append("--- 快捷方式指向 ---")
    if not result["shortcuts"]:
        L.append("  （无）")
    for s in result["shortcuts"]:
        L.append("  [%s] %s → %s"
                 % (s["area"], os.path.basename(s["lnk"]), s["target"]))
    L.append("--- 卸载记录 ---")
    if not result["uninstalls"]:
        L.append("  （无）")
    for u in result["uninstalls"]:
        L.append("  %s → %s" % (u["label"], u["dir"]))
    L.append("--- 运行中进程 ---")
    L.append("  xiaoju3.exe：%d 个（独立根实例 %d 个）"
             % (result["running_count"], result["independent_instances"]))
    return "\n".join(L)


def report_path() -> str:
    """报告唯一落点：数据根 xiaoju3_data/install_selfcheck.txt（可写持久）。"""
    return os.path.join(paths.DATA_ROOT, "xiaoju3_data", REPORT_FILENAME)


def save_report(result: dict, path: str | None = None) -> str:
    """落盘报告（UTF-8；目录惰性创建）。返回实际路径。"""
    p = path or report_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(report_text(result))
        f.write("\n")
    return p


def main(argv=None) -> int:
    """CLI 入口（desktop_launcher --install-check 分流至此）。

    打印人话报告 → 落盘 → 尝试用记事本打开（无控制台的冻结包里 print
    没人看得见，记事本是唯一展示出口；打开失败不影响退出码）。
    退出码：PASS=0 / FAIL=1。
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    expect = None
    if "--expect" in argv:
        i = argv.index("--expect")
        if i + 1 < len(argv):
            expect = argv[i + 1]
    result = run(expect)
    text = report_text(result)
    stream = sys.stdout
    if stream is not None:
        try:
            stream.write(text + "\n")
        except Exception:
            pass
    path = save_report(result)
    if getattr(sys, "frozen", False) and os.name == "nt":
        try:
            os.startfile(path)  # noqa: S606（记事本关联打开报告，唯一出口）
        except Exception:
            pass
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
