#!/usr/bin/env python3
"""一键离线装：pip install -r requirements-locked.txt --no-index --find-links .scratch/req_lock_full。

用法：python install_offline.py（在本机 Python 或任意 venv 内执行）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
LOCK = os.path.join(ROOT, "requirements-locked.txt")
WHEELS = os.path.join(ROOT, ".scratch", "req_lock_full")


def fail(msg):
    print("[FAIL] " + msg)
    sys.exit(1)


if not os.path.isfile(LOCK):
    fail("找不到依赖锁文件 requirements-locked.txt（应在仓库根）。请先确认在仓库根目录执行本脚本。")
if not os.path.isdir(WHEELS):
    fail("找不到离线 wheel 包目录 .scratch/req_lock_full。请联网执行："
         "python -m pip download -r requirements.txt -d .scratch/req_lock_full，"
         "再补 setuptools：python -m pip download setuptools -d .scratch/req_lock_full --no-deps")

cmd = [sys.executable, "-m", "pip", "install",
       "-r", LOCK, "--no-index", "--find-links", WHEELS]
print("[RUN]", " ".join(cmd))
r = subprocess.run(cmd)
if r.returncode == 0:
    print("[OK] 离线安装完成。")
else:
    print("[FAIL] 离线安装失败（exit %d）。常见原因：req_lock_full 缺 wheel 或缺 setuptools——"
          "联网补齐后重试：python -m pip download -r requirements.txt -d %s 与 "
          "python -m pip download setuptools -d %s --no-deps" % (r.returncode, WHEELS, WHEELS))
    sys.exit(r.returncode)
