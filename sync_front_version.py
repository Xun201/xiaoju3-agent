# -*- coding: utf-8 -*-
"""打包链共享：前端 APP_VERSION 自动对齐单一版本源（2026-11-05 老板令）。

build_exe.bat（[2.2/5]）与 build_apk.py（_sync_front_version）打包前各跑
一次，幂等：版本已是目标值时不写盘，三源 SHA 始终一致（闸四/闸二依赖）。

背景：PC 版本升了、前端忘升 → 闸二特征码失配拦包 / 关于卡显示旧版本。
从此版本号只改 xiaoju3.py 一处，两条打包链自动把 mobile_app.js 三源对齐。
纯 stdlib，失败返回非 0 让打包脚本中断（不带错版本出包）。
"""
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
COPIES = (
    os.path.join("android_app", "www", "mobile_app.js"),
    os.path.join("android_app", "android", "app", "src", "main",
                 "assets", "public", "mobile_app.js"),
)


def main():
    core = os.path.join(ROOT, "xiaoju3.py")
    with open(core, encoding="utf-8") as f:
        m = re.search(r'XIAOJU3_VERSION\s*=\s*["\']([^"\']+)', f.read())
    if not m:
        print("[sync] FAIL 版本源 XIAOJU3_VERSION 缺失")
        return 1
    ver = m.group(1)

    js = os.path.join(ROOT, "mobile_app.js")
    with open(js, encoding="utf-8") as f:
        src = f.read()
    new = re.sub(r"var APP_VERSION = '[^']*';",
                 "var APP_VERSION = 'Mobile v%s';" % ver, src, count=1)
    if new == src and "APP_VERSION" not in src:
        print("[sync] FAIL mobile_app.js 未找到 APP_VERSION 锚")
        return 1
    changed = new != src
    if changed:
        with open(js, "w", encoding="utf-8", newline="\n") as f:
            f.write(new)
    for rel in COPIES:
        shutil.copyfile(js, os.path.join(ROOT, rel))
    print("[sync] 前端三源 APP_VERSION → Mobile v%s（%s）"
          % (ver, "已改写" if changed else "本已一致"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
