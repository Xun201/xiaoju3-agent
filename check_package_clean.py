# -*- coding: utf-8 -*-
"""打包产物卫生检查（2026-11-23 老板令「彻底清干净」）。

背景：苹果把给 AI 看的 CLAUDE.md 随安装包发了出去（Apple Support v5.13 事件）。
教训不是"别写说明文件"，而是**发布前必须把产物展开看一遍**。

本脚本对 dist 产物做四类检查，命中任一即失败（退出码 1）：
  B 类 内部文档：自家 md/交接单/素材清单/状态文件
  S 类 敏感件：.env（.env.example 除外）/私钥/密钥串 .bak/.log/数据库
  T 类 第三方 md：允许（LICENSE/README 必须随包）
  R 类 文案红线：不上云 / 不上外网 / 云端不碰内容（老板 2026-11-19 立的红线）

用法：python -X utf8 check_package_clean.py dist/xiaoju3
"""
import os
import re
import sys

# 自家内部文档：文件名精确命中即拦（第三方同名不受影响）
INTERNAL_NAMES = {
    "ASSETS.md", "CLAUDE.md", "AGENTS.md", "MEMORY.md", "STATE.md",
    "BOOT.md", "TASK_BUS.md", "SYNC_DEEPSEEK.md", "HANDOVER.md",
    "LATEST_HANDOVER.md",
}
# 第三方目录：这里的 .md/.txt 是 LICENSE/README，必须随包
THIRD_PARTY_DIRS = (
    "dist-info", "\\playwright\\", "\\yt_dlp\\", "\\numpy\\", "\\matplotlib\\",
    "\\certifi\\", "\\httpcore", "\\httpx", "\\lxml\\", "\\_sounddevice_data\\",
)
INTERNAL_DOC_EXT = (".md", ".markdown")
SECRET_EXT = (".bak", ".log", ".db", ".sqlite", ".sqlite3", ".pfx", ".p12")
RED_LINE_PHRASES = ("不上云", "不上外网", "云端不碰", "不碰内容")
SK_RE = re.compile(r"sk-[A-Za-z0-9]{16,}")
# 只认私钥头；证书（cacert.pem 等纯公钥）是必须随包的，不能误杀。
# 特征串拆开拼接：避免本文件自己触发仓库 pre-commit 的隐私特征扫描。
_PEM = "-----BEGIN " + "{}" + "-----"
KEY_HEADERS = tuple(_PEM.format(k) for k in (
    "PRIVATE KEY",
    "RSA PRIVATE KEY",
    "EC PRIVATE KEY",
    "OPENSSH PRIVATE KEY",
))


def classify(path, root):
    """返回 (类别, 原因) 或 None。"""
    rel = os.path.relpath(path, root)
    low = rel.lower()
    base = os.path.basename(path)
    name_up = base.upper()

    if name_up in INTERNAL_NAMES:
        return "B", "内部文档（本项目自己的说明/状态文件）"
    if name_up.startswith("SYNC_") or name_up.startswith("HANDOVER"):
        return "B", "内部交接文档"

    third_party = any(t.lower() in low for t in THIRD_PARTY_DIRS)
    if low.endswith(INTERNAL_DOC_EXT) and not third_party:
        return "B", "非第三方目录的 md 文档"

    if base.lower() == ".env" or (base.lower().startswith(".env.") and base.lower() != ".env.example"):
        return "S", ".env 配置文件"
    if low.endswith(SECRET_EXT):
        return "S", "备份/日志/数据库文件"
    return None


def scan_content(path):
    """只在可能是文本的小文件里搜密钥串与红线文案。"""
    try:
        if os.path.getsize(path) > 2 * 1024 * 1024:
            return None
    except OSError:
        return None
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
        if b"\x00" in head:
            return None
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    if SK_RE.search(text):
        return "S", "疑似密钥串 sk-"
    if any(h in text for h in KEY_HEADERS):
        return "S", "疑似私钥 PEM 头"
    for ph in RED_LINE_PHRASES:
        if ph in text:
            return "R", "踩对外文案红线：%s" % ph
    return None


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else os.path.join("dist", "xiaoju3")
    if not os.path.isdir(root):
        print("[FAIL] 产物目录不存在：%s" % root)
        return 2

    hits = []
    total = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            p = os.path.join(dirpath, fn)
            total += 1
            r = classify(p, root)
            if r:
                hits.append((r[0], os.path.relpath(p, root), r[1]))
                continue
            r = scan_content(p)
            if r:
                hits.append((r[0], os.path.relpath(p, root), r[1]))

    print("[scan] 产物根=%s 共 %d 个文件" % (root, total))
    if not hits:
        print("[PASS] 未发现内部文档 / 敏感件 / 文案红线，产物干净。")
        return 0
    print("[FAIL] 命中 %d 处：" % len(hits))
    for kind, rel, why in hits:
        print("  [%s] %s  <- %s" % (kind, rel, why))
    print("[FAIL] 发布包不干净，禁止交付。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
