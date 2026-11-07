# -*- coding: utf-8 -*-
"""打包链共享：前端三源一致性维护（2026-11-07 队长令重构版）。

【版本号纪律（2026-11-07 16:3x 队长立宪）】
各终端软件版本号命名互不相关：PC 版（xiaoju3.py XIAOJU3_VERSION）、
手机版（build_apk.py --version-name / build.gradle versionName）独立
演进，禁止任何打包链自动把 PC 版本号抄进手机 APP_VERSION。

本脚本职责收窄为「三源一致性」：
  1. 校验根目录 mobile_app.js 存在且含 APP_VERSION 锚；
  2. 把根件整文件复制到 www 与 assets/public 两副本（三源 SHA 全等，
     闸四依赖）；
  3. 绝不改写 APP_VERSION 的值——版本由 build_apk.py --version-name
     显式指定（仍是 mobile_app.js 单点手改/构建链改写，与本脚本无关）。

历史：2026-11-05 版本曾把 mobile APP_VERSION 硬绑 XIAOJU3_VERSION
（"PC 升手机自动跟"），2026-11-07 队长纠正（v2.5.3 手机误显 2.5.3）
后废除联动。纯 stdlib，失败返回非 0 中断打包。
"""
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
COPIES = (
    os.path.join("android_app", "www", "mobile_app.js"),
    os.path.join("android_app", "android", "app", "src", "main",
                 "assets", "public", "mobile_app.js"),
)


def main():
    js = os.path.join(ROOT, "mobile_app.js")
    if not os.path.isfile(js):
        print("[sync] FAIL mobile_app.js 缺失")
        return 1
    with open(js, encoding="utf-8") as f:
        src = f.read()
    if "APP_VERSION" not in src:
        print("[sync] FAIL mobile_app.js 未找到 APP_VERSION 锚")
        return 1
    for rel in COPIES:
        shutil.copyfile(js, os.path.join(ROOT, rel))
    print("[sync] 前端三源已对齐（仅复制，不改版本号——终端版本号互不相关）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
