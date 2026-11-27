"""真机测试前置门禁（2026-11-05 老板令）。

铁律：**请老板真机测试之前，必须先把已安装版本更新到待测版本；
同一时间有且只能出现一个版本（互斥）**。打包归位 != 已安装。

用法：
    python install_gate.py --check                 # 只读盘点 + 判定；PASS 才准开测（exit 0）
    python install_gate.py --check --expect 2.3.4 # 指定期望版本（默认读 xiaoju3.py 单一事实源）
    python install_gate.py --plan                 # 输出「收敛到唯一版本」的动作清单（dry-run）

纪律：本脚本**全程只读**——不杀进程、不写注册表、不删文件、不安装、不重打包。
      升级动作由 --plan 列出，须老板确认后由人执行，脚本不擅自改动生产环境。

隔离区语义（2026-11-05 老板令「门禁归档扫描」）：F:\\归档 里允许躺退役旧副本，
它们**不参与版本互斥判定**（否则归档有一份 v1.0.4 就永久 FAIL，等于逼人删归档）；
但任何活动指向（自启/快捷方式/卸载记录/运行中进程）一旦指到隔离区，该副本立刻
恢复普通身份并判 FAIL —— 防的正是「未来有人误把快捷方式指回旧副本」。
"""
from __future__ import annotations

import argparse
import datetime
import os
import re
import struct
import subprocess
import sys
import winreg

REPO = os.path.dirname(os.path.abspath(__file__))
EXE_NAME = "xiaoju3.exe"
VERSION_SIGNATURE = b"\xbd\x04\xef\xfe"  # VS_FIXEDFILEINFO.dwSignature

# 已知/常见安装点（新增安装目录只需补这里）
CANDIDATE_DIRS = [
    r"F:\XUNandxiaoju3",
    r"F:\测试\小橘3号",
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "小橘3号"),
    os.path.join(os.environ.get("ProgramFiles", ""), "小橘3号"),
    os.path.join(os.environ.get("ProgramFiles(x86)", ""), "小橘3号"),
    r"F:\归档",   # 隔离区根：真正的处理走下方 QUARANTINE_DIRS 递归扫描
]

# 隔离区：退役旧副本的存放地（只监控、不参与版本互斥，见模块 docstring）。
QUARANTINE_DIRS = [r"F:\归档"]
QUARANTINE_SCAN_MAX_DEPTH = 4
# 这些来源代表「活动指向」；命中即不再视作纯隔离副本。
_ACTIVE_SOURCE_PREFIXES = (
    "HKCU Run:", "HKLM Run:", "快捷方式:",
    "HKCU 卸载记录:", "HKLM 卸载记录:", "HKLM32 卸载记录:",
    "运行中进程",
)
LNK_DIRS = [
    os.path.join(os.environ.get("USERPROFILE", ""), "Desktop"),
    os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs"),
    os.path.join(os.environ.get("ProgramData", ""), "Microsoft", "Windows", "Start Menu", "Programs"),
]
RUN_KEYS = [
    (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", "HKCU"),
    (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run", "HKLM"),
]
UNINSTALL_KEYS = [
    (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall", "HKCU"),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", "HKLM"),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall", "HKLM32"),
]


def is_quarantined(path: str) -> bool:
    """纯函数：路径是否落在隔离区（归档）目录内。可单测，不碰真实机器。"""
    try:
        p = os.path.normcase(os.path.normpath(path))
        for d in QUARANTINE_DIRS:
            if not d:
                continue
            q = os.path.normcase(os.path.normpath(d))
            if p == q or p.startswith(q + os.sep):
                return True
    except (ValueError, OSError):
        pass
    return False


def norm_version(v: str | None) -> str:
    """'2.3.0.0' -> '2.3.0'；保留三段，末尾的 .0 段去掉。"""
    parts = (v or "").strip().split(".")
    while len(parts) > 3 and parts[-1] == "0":
        parts.pop()
    return ".".join(parts)


def pe_file_version(path: str) -> str | None:
    """纯标准库读 PE 版本资源，不依赖 pywin32 / PowerShell。"""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    i = data.find(VERSION_SIGNATURE)
    if i < 0 or i + 16 > len(data):
        return None
    ms, ls = struct.unpack_from("<II", data, i + 8)
    return norm_version("%d.%d.%d.%d" % (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF))


def repo_version() -> str:
    """期望版本的唯一事实源：xiaoju3.py 的 XIAOJU3_VERSION。"""
    p = os.path.join(REPO, "xiaoju3.py")
    with open(p, encoding="utf-8") as f:
        m = re.search(r'^XIAOJU3_VERSION\s*=\s*["\']([^"\']+)', f.read(), re.M)
    if not m:
        raise RuntimeError("xiaoju3.py 里找不到 XIAOJU3_VERSION")
    return norm_version(m.group(1))


def lnk_targets(path: str) -> list[str]:
    """纯字节解析 .lnk 里的目标 exe 路径（不实例化 COM，避免安全策略拦截）。"""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return []
    hits: set[str] = set()
    for enc in ("utf-16-le", "latin-1"):
        text = data.decode(enc, errors="ignore")
        for m in re.finditer(r"[A-Za-z]:\\[^\x00\r\n]{1,180}?\.exe", text, re.I):
            if os.path.basename(m.group(0)).lower() == EXE_NAME:
                hits.add(m.group(0))
    return sorted(hits)


def run_entries() -> list[tuple[str, str, str]]:
    """返回 (名称, exe路径, 来源标签)，只取指向 xiaoju3.exe 的项。"""
    out = []
    for hk, path, label in RUN_KEYS:
        try:
            k = winreg.OpenKey(hk, path)
        except OSError:
            continue
        i = 0
        while True:
            try:
                name, value, _ = winreg.EnumValue(k, i)
            except OSError:
                break
            i += 1
            for m in re.finditer(r"[A-Za-z]:\\[^\"']*?xiaoju3\.exe", str(value), re.I):
                out.append((name, m.group(0), "%s Run:%s" % (label, name)))
    return out


def uninstall_locations() -> list[tuple[str, str]]:
    """返回 (安装目录, 来源标签)。"""
    out = []
    for hk, path, label in UNINSTALL_KEYS:
        try:
            k = winreg.OpenKey(hk, path)
        except OSError:
            continue
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(k, i)
            except OSError:
                break
            i += 1
            try:
                sk = winreg.OpenKey(k, sub)
                disp = winreg.QueryValueEx(sk, "DisplayName")[0]
                loc = winreg.QueryValueEx(sk, "InstallLocation")[0]
                ver = ""
                try:
                    ver = winreg.QueryValueEx(sk, "DisplayVersion")[0]
                except OSError:
                    pass
                if "小橘" in str(disp) or "xiaoju" in str(disp).lower():
                    out.append((str(loc), "%s 卸载记录:%s v%s" % (label, disp, ver)))
            except OSError:
                pass
    return out


def running_exes() -> list[tuple]:
    """返回 (pid, exe路径, 启动时间字符串, 父 PID)；拿不到 PID 时 pid=-1。
    只读，不杀进程；拿不到就不阻塞门禁。父 PID 用于区分「同一次启动的主/子
    进程」和「两次互不相干的启动」（见 independent_instances）。"""
    try:
        import psutil  # 项目白名单内依赖
        out = []
        for p in psutil.process_iter(["name", "exe", "pid", "create_time", "ppid"]):
            if (p.info.get("name") or "").lower() == EXE_NAME and p.info.get("exe"):
                try:
                    ct = datetime.datetime.fromtimestamp(
                        p.info["create_time"]).strftime("%Y-%m-%d %H:%M:%S")
                except (TypeError, OSError, ValueError):
                    ct = "?"
                out.append((p.info["pid"], p.info["exe"], ct, p.info.get("ppid")))
        if out:
            return out
    except Exception:
        pass
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name='xiaoju3.exe'\" | "
             "ForEach-Object { \"$($_.ProcessId)|$($_.ExecutablePath)|"
             "$($_.CreationDate)|$($_.ParentProcessId)\" }"],
            capture_output=True, text=True, timeout=15, errors="replace")
        out = []
        for ln in (r.stdout or "").splitlines():
            parts = ln.strip().split("|", 3)
            if len(parts) == 4 and parts[1].lower().endswith(EXE_NAME):
                try:
                    ppid = int(parts[3])
                except ValueError:
                    ppid = None
                out.append((int(parts[0]), parts[1], parts[2], ppid))
        return out
    except Exception:
        return []


def _run_fields(rec) -> tuple:
    """兼容 3 元组（旧口径，无父 PID）与 4 元组（带父 PID）的运行记录。"""
    return (rec[0], rec[1], rec[2], rec[3] if len(rec) > 3 else None)


def independent_instances(running: list) -> list:
    """把同一父链上的进程收拢成「独立根实例」，只数真正独立的启动。

    小橘3号生产实例是 1 个主进程 + N 个子进程，父链一节扣一节（根进程的父是
    svchost/任务计划）。同一条父链上的子进程**不算多开**；多开指的是互不相干
    的根进程同时存在（2026-11-09 实锤：PID 12944→33480→39036 是正常单实例，
    旧口径 len(running)>1 直接判 FAIL，把测前门禁自己锁死）。
    无父 PID 信息时退回保守口径：每个进程都算独立实例。
    """
    recs = [_run_fields(r) for r in running]
    parent = {pid: ppid for pid, _e, _c, ppid in recs if pid is not None}
    pids = set(parent)

    def has_ancestor_in(pid: int, pool: set) -> bool:
        seen = set()
        cur = parent.get(pid)
        while cur is not None and cur not in seen:
            if cur in pool:
                return True
            seen.add(cur)
            cur = parent.get(cur)
        return False

    roots = []
    for rec in recs:
        others = pids - {rec[0]}
        if others and has_ancestor_in(rec[0], others):
            continue
        roots.append(rec)
    return roots


def scan():
    """只读盘点。返回 (points, active_roots, running, run_rows, lnk_rows, uninstall_rows)。

    points 每项额外带 quarantined 标记：落在隔离区且**没有任何活动指向**的
    退役副本。这类副本只报告、不参与版本互斥判定。
    """
    points: dict[str, dict] = {}

    def add(path: str, source: str, allow_renamed: bool = False):
        if not path:
            return
        try:
            p = os.path.normpath(path)
        except (ValueError, OSError):
            return
        fn = os.path.basename(p).lower()
        # 隔离区里的备份副本常叫 xiaoju3.exe.v2.3.3，一并纳入监控
        named_ok = (fn == EXE_NAME or
                    (allow_renamed and fn.startswith(EXE_NAME + ".")))
        if os.path.isfile(p) and named_ok:
            points.setdefault(p.lower(), {"path": p, "sources": set()})["sources"].add(source)

    for d in CANDIDATE_DIRS:
        if d:
            add(os.path.join(d, EXE_NAME), "候选安装点")

    # 隔离区递归扫描（限深 + 只读，绝不改动归档内容）
    for qdir in QUARANTINE_DIRS:
        if not qdir or not os.path.isdir(qdir):
            continue
        base = qdir.rstrip("\\/").count(os.sep)
        for root, dirs, files in os.walk(qdir):
            if root.count(os.sep) - base >= QUARANTINE_SCAN_MAX_DEPTH:
                dirs[:] = []
                continue
            dirs[:] = [x for x in dirs if not x.startswith(".")]
            for fn in files:
                low = fn.lower()
                if low == EXE_NAME or low.startswith(EXE_NAME + "."):
                    add(os.path.join(root, fn), "隔离区副本", allow_renamed=True)

    run_rows = run_entries()
    for name, exe, label in run_rows:
        add(exe, label)

    lnk_rows = []
    for d in LNK_DIRS:
        if not d or not os.path.isdir(d):
            continue
        if d == os.path.join(os.environ.get("USERPROFILE", ""), "Desktop"):
            src_dir = "桌面"
        elif "Roaming" in d:
            src_dir = "开始菜单(用户)"
        else:
            src_dir = "开始菜单(公共)"
        for root, _dirs, files in os.walk(d):
            for fn in files:
                if fn.lower().endswith(".lnk") and ("小橘" in fn or "xiaoju" in fn.lower()):
                    lp = os.path.join(root, fn)
                    for tgt in lnk_targets(lp):
                        lnk_rows.append((lp, tgt, src_dir))
                        # 来源标签带目录，sources 里能分清是哪条 lnk（2026-11-09 秘书意见）
                        add(tgt, "快捷方式[%s]:" % src_dir + fn)

    uninstall_rows = uninstall_locations()
    for loc, label in uninstall_rows:
        add(os.path.join(loc, EXE_NAME), label)

    running = running_exes()
    for rec in running:
        add(rec[1], "运行中进程")

    for e in points.values():
        e["version"] = pe_file_version(e["path"])
        has_active = any(s.startswith(_ACTIVE_SOURCE_PREFIXES)
                         for s in e["sources"])
        e["quarantined"] = is_quarantined(e["path"]) and not has_active

    active_roots = set()
    for _name, exe, _label in run_rows:
        active_roots.add(os.path.dirname(os.path.normpath(exe)))
    for _lp, tgt, _src in lnk_rows:
        active_roots.add(os.path.dirname(os.path.normpath(tgt)))
    for rec in running:
        active_roots.add(os.path.dirname(os.path.normpath(rec[1])))

    return points, active_roots, running, run_rows, lnk_rows, uninstall_rows


def judge(points: dict, active_roots: set, expect: str, running: list) -> tuple[bool, list[str]]:
    """纯函数判定：可单测，不碰真实机器。"""
    reasons: list[str] = []
    if not points:
        reasons.append("全机没找到任何已安装的 xiaoju3.exe（等于没装）")
    # 2026-11-09 批62 复核加固（秘书指出）：running 允许 str/元组混用，
    # 入口统一 normalize 成 (pid, exe, cmdline, ppid) 元组——str 形态
    # rec[0] 取到字符会让多开格式化抛 TypeError。纯函数不留隐患。
    norm_running: list[tuple] = []
    for rec in running or []:
        if isinstance(rec, str):
            norm_running.append((None, rec, "", None))
        else:
            norm_running.append(_run_fields(rec))
    running = norm_running
    for e in points.values():
        v = e.get("version")
        # 隔离区退役副本豁免；一旦被活动指向，scan() 已清掉该标记
        if v != expect and not e.get("quarantined", False):
            reasons.append("存在非期望版本：%s → %s（期望 %s，违反版本互斥）"
                           % (e["path"], v or "读不到版本资源", expect))
    def _run_dir(rec) -> str:
        # 2026-11-09 批62 回归修复：running 记录有两种形态——
        # 元组 (pid, exe_path, cmdline, ppid)（_run_fields 口径）或
        # 整条字符串路径（老调用方）。字符串形态 rec[1] 会取到 ':'
        # 这类残根，dirname 出空串导致「活动指向分散到 2 个目录：、f:\...」。
        if isinstance(rec, str):
            exe = rec
        else:
            try:
                exe = rec[1]
            except (IndexError, TypeError):
                return ""
        if not isinstance(exe, str) or len(exe) < 3:
            return ""
        return os.path.dirname(os.path.normpath(exe))

    roots = {os.path.normpath(r).lower() for r in active_roots if r} | {
        os.path.normpath(d).lower()
        for d in (_run_dir(rec) for rec in running) if d
    }
    for r in sorted(roots):
        if is_quarantined(r):
            reasons.append("活动指向落在隔离区：%s（旧副本不得被自启/快捷方式/进程指向）" % r)
    if len(roots) > 1:
        reasons.append("活动指向分散到 %d 个目录：%s" % (len(roots), "、".join(sorted(roots))))
    # 多开拦截（2026-11-09 老板令）：独立根实例多于 1 个直接 FAIL。
    # 同一条父链上的子进程属于同一次启动，不算多开（见 independent_instances）。
    instances = independent_instances(running)
    if len(instances) > 1:
        reasons.append("检测到 %d 个独立的运行实例（多开绝对不允许）：%s"
                       % (len(instances), "、".join(
                           "PID %s %s 启动于 %s" % (rec[0] if rec[0] is not None else "?",
                                                    rec[1], rec[2])
                           for rec in instances)))
    if not active_roots and points:
        reasons.append("装了但没有自启/快捷方式/进程指向它（无法确认哪个是活动版本）")
    return (not reasons), reasons


def expected_setup(expect: str) -> str:
    return os.path.join(REPO, "交付中心", "安装包", "电脑", "正式版",
                        "xiaoju3-%s-setup.exe" % expect)


def report(expect: str) -> bool:
    points, active_roots, running, run_rows, lnk_rows, uninstall_rows = scan()
    print("=== 真机测试前置门禁 | 期望版本 v%s ===" % expect)
    print("--- 已安装实例（PE 版本资源实读）---")
    if not points:
        print("  （无）")
    for e in sorted(points.values(), key=lambda x: x["path"]):
        if not e.get("quarantined"):
            print("  %-46s v%-10s [%s]" % (e["path"], e["version"] or "?",
                                           ", ".join(sorted(e["sources"]))))
    q = sorted((e for e in points.values() if e.get("quarantined")),
               key=lambda x: x["path"])
    print("--- 隔离区副本（只监控，不参与版本互斥）---")
    if not q:
        print("  （无）")
    for e in q:
        print("  %-46s v%-10s [%s]" % (e["path"], e["version"] or "?",
                                       ", ".join(sorted(e["sources"]))))
    print("--- 活动指向 ---")
    for name, exe, label in run_rows:
        print("  %-28s → %s" % (label, exe))
    # 去重：只按（lnk 全路径, 目标）去重——不同目录的同名 .lnk 是真实存在的
    # 两个快捷方式，必须分别展示（2026-11-09 秘书意见：删行会吞掉真实情况）
    seen_lnk = set()
    dedup_lnk_rows = []
    for lp, tgt, src_dir in lnk_rows:
        key = (os.path.normcase(os.path.normpath(lp)),
               os.path.normcase(os.path.normpath(tgt)))
        if key in seen_lnk:
            continue
        seen_lnk.add(key)
        dedup_lnk_rows.append((lp, tgt, src_dir))
    lnk_rows = dedup_lnk_rows
    for lp, tgt, src_dir in lnk_rows:
        print("  快捷方式[%s] %s → %s" % (src_dir, os.path.basename(lp), tgt))
    for loc, label in uninstall_rows:
        print("  %s → %s" % (label, loc))
    print("  运行中 xiaoju3.exe：%d 个（独立根实例 %d 个）"
          % (len(running), len(independent_instances(running))))
    for rec in running:
        _pid, _exe, _ct, _ppid = _run_fields(rec)
        print("    PID %-6d 父 PID %-6s 启动于 %s  %s"
              % (_pid, _ppid if _ppid is not None else "?", _ct, _exe))
    setup = expected_setup(expect)
    print("--- 待测安装包 ---")
    print("  %s  %s" % (setup, "存在" if os.path.isfile(setup) else "缺失"))
    ok, reasons = judge(points, active_roots, expect, running)
    if not os.path.isfile(setup):
        ok = False
        reasons.append("找不到待测安装包 %s（没打包就别开测）" % setup)
    print("--- 判定 ---")
    if ok:
        print("  [PASS] 已安装版本 = v%s 且全机唯一 → 可以请老板开测" % expect)
    else:
        print("  [FAIL] 禁止开测，逐条先修：")
        for i, r in enumerate(reasons, 1):
            print("    %d) %s" % (i, r))
    return ok


def plan(expect: str) -> None:
    points, active_roots, _running, run_rows, lnk_rows, uninstall_rows = scan()
    ok, _ = judge(points, active_roots, expect, _running)
    print("=== 收敛到唯一版本 v%s 的动作清单（dry-run，脚本不执行）===" % expect)
    if ok:
        print("  当前已满足，无需动作。")
        return
    root = sorted(active_roots)[0] if active_roots else r"F:\XUNandxiaoju3"
    print("0) 先征得老板同意：会关闭当前正在运行的小橘窗口（生产实例），"
          "旧副本只移入归档、不删除。")
    print("1) 备份当前活动目录的 exe（37MB 量级，整目录含数据 3GB+ 不整备）：")
    print('   copy "%s\\xiaoju3.exe" "%s\\xiaoju3.exe.bak-pre-%s"' % (root, root, expect))
    print("2) 让旧程序彻底退出（旧版 2.3.0 托盘退出不彻底，必要时任务管理器结束进程树）。")
    print("3) 静默安装到唯一目录，务必显式 /DIR，不能让 Inno 沿用旧安装记录：")
    print('   "%s" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="%s"'
          % (expected_setup(expect), root))
    print("4) 隔离其它版本的残留副本（移入归档，不删除）：")
    for e in sorted(points.values(), key=lambda x: x["path"]):
        if (not e.get("quarantined")
                and os.path.dirname(e["path"]).lower() != root.lower()):
            _archive = (os.environ.get("XIAOJU3_ARCHIVE_DIR")
                        or (os.path.splitdrive(root)[0] + "\\归档"))
            print('   move "%s" "%s\\小橘3号旧版\\%s-v%s"'
                  % (os.path.dirname(e["path"]), _archive,
                     os.path.basename(os.path.dirname(e["path"])),
                     e["version"] or "unknown"))
    print("5) 统一活动指向，全部只留一个 root：")
    for name, exe, label in run_rows:
        if os.path.dirname(os.path.normpath(exe)).lower() != root.lower():
            print('   [修正] %s 当前指向 %s' % (label, exe))
    for lp, tgt, _src in lnk_rows:
        if os.path.dirname(os.path.normpath(tgt)).lower() != root.lower():
            print('   [修正] 快捷方式[%s] %s 当前指向 %s'
                  % (_src, os.path.basename(lp), tgt))
    for loc, label in uninstall_rows:
        if os.path.normpath(loc).lower().rstrip("\\") != root.lower().rstrip("\\"):
            print('   [修正] %s 记录目录 %s（与实际不符）' % (label, loc))
    print("6) 核对自启项：现有 %d 条（%s），多条会重复拉起；"
          "只保留一条指向唯一 root，或确认程序内部有单实例守卫。"
          % (len(run_rows), "、".join(n for n, _e, _l in run_rows)))
    print("7) 复验（必须 PASS 才能请老板开测）：python install_gate.py --check")


def main() -> int:
    ap = argparse.ArgumentParser(description="真机测试前置门禁：测前必装 + 版本互斥")
    ap.add_argument("--check", action="store_true", help="只读盘点并判定（默认）")
    ap.add_argument("--plan", action="store_true", help="输出收敛动作清单（dry-run）")
    ap.add_argument("--expect", default=None, help="期望版本，默认读 xiaoju3.py")
    args = ap.parse_args()
    expect = norm_version(args.expect) if args.expect else repo_version()
    if args.plan:
        plan(expect)
        return 0
    return 0 if report(expect) else 1


if __name__ == "__main__":
    sys.exit(main())
