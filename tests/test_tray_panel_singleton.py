# -*- coding: utf-8 -*-
"""托盘面板「单实例误判」修复探针（2026-12-17）：
T1-T3 纯匹配函数（mock：powershell 提及/真脚本参数/-c 调用）；
T4 真 decoy 进程（powershell 命令行含 tray_panel.py 字样）在跑时
   find_panel_process() 仍返回 None（旧 bug 场景回归）；
T5 真面板进程（venv pythonw tray_panel.py，test-mode 离屏自退）在跑时
   能找到 pid＋可见窗（唤起目标存在）。
全程零可见窗（面板走 test-mode 离屏）、零抢前台。"""
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

ASSERTS = []


def check(name, cond, detail=""):
    ASSERTS.append(bool(cond))
    print("ASSERT %s %s %s" % ("PASS" if cond else "FAIL", name, detail),
          flush=True)


import hindsight_tray as ht  # noqa: E402

SCRIPT_NORM = os.path.normcase(os.path.normpath(ht.PANEL_SCRIPT))

# ---- T1-T3 纯匹配函数 ----
check("T1.powershell_mention_rejected",
      ht.panel_process_matches(
          "powershell.exe",
          ["powershell", "-NoProfile", "-Command",
           "Start-Sleep 2; Write-Output tray_panel.py"],
          SCRIPT_NORM) is False)
check("T2.real_python_matches",
      ht.panel_process_matches(
          "pythonw.exe",
          [r"F:\Orangepi_number3\_dev\qt_p0\venv\Scripts\pythonw.exe",
           ht.PANEL_SCRIPT],
          SCRIPT_NORM) is True)
check("T3.dash_c_rejected",
      ht.panel_process_matches(
          "python.exe",
          ["python", "-c", "import tray_panel"],
          SCRIPT_NORM) is False)

# ---- T4 真 decoy 进程在跑 → 判 None（旧 bug 场景） ----
decoy = subprocess.Popen(
    ["powershell", "-NoProfile", "-Command",
     "Start-Sleep 2; Write-Output tray_panel.py"],
    creationflags=0x08000000, stdout=subprocess.DEVNULL)
time.sleep(0.8)   # 让 decoy 真的在跑
pid_list, hwnd = ht.find_panel_process()
check("T4.decoy_not_matched", pid_list == [] and hwnd is None,
      "pids=%s hwnd=%s" % (pid_list, hwnd))
decoy.wait()

# ---- T5 真面板进程（test-mode 离屏，env 拉长存活 60 秒）→ 找到 pid＋窗 ----
FLAG = os.path.join(ht.OPS_LOGS, "panel_test_mode.flag")
with open(FLAG, "w", encoding="utf-8") as f:
    f.write("probe")
VENV_PYW = r"F:\Orangepi_number3\_dev\qt_p0\venv\Scripts\pythonw.exe"
panel = subprocess.Popen(
    [VENV_PYW, os.path.join(ROOT, "tray_panel.py")],
    cwd=ROOT, creationflags=0x08000000,
    env=dict(os.environ, XJ3_TRAY_PANEL_TEST_QUIT_MS="60000"))
try:
    pids = []
    hwnd = None
    for _ in range(40):
        time.sleep(0.4)
        pids, hwnd = ht.find_panel_process()
        if pids and hwnd:
            break
    check("T5.real_panel_found_with_window",
          bool(pids) and hwnd is not None and hwnd > 0,
          "pids=%s hwnd=%s" % (pids, hwnd))
finally:
    if panel.poll() is None:
        panel.kill()
    try:
        os.remove(FLAG)
    except Exception:
        pass

n_pass = sum(1 for v in ASSERTS if v)
print("SUMMARY %d/%d PASS %s" % (n_pass, len(ASSERTS),
                                 "ALL_PASS" if n_pass == len(ASSERTS)
                                 else "HAS_FAIL"), flush=True)
sys.exit(0 if n_pass == len(ASSERTS) else 1)
