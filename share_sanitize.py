# -*- coding: utf-8 -*-
"""P0-3 分享净化工具（2026-11-05 老板批复，产品化防御加固批）。

盲区报告场景：用户把日志/目录发给别人求助 → .env 密钥与聊天隐私随包泄露。
现状实锚：soul 备份链路（migration.export_bundle）已不带 .env（两代口径
一致）；本模块补的是「用户手工分享」这道口——提供一键净化：

- sanitize_for_share(src_dir) → 净化副本目录（原目录绝不动）：
  ① 剥 .env / *.env / secret* / *token* / *credential* 文件（不复制）；
  ② history_*.json 过 brain._mask_pii_text（复用 P0-2 打码器）；
  ③ *.log 文本日志同样打码（QQ/手机/身份证）；
  ④ 生成 SHARE_README.txt：哪些被剥了（用户知情，密钥要单独走安全通道）。
- 纯本地文件操作，无网络、无副作用，可直接单测。
"""

import os
import re
import shutil

_STRIP_RE = re.compile(
    r"\.env($|\.)|secret|token|credential|password",
    re.IGNORECASE)

_MAX_FILE_BYTES = 20 * 1024 * 1024   # 20MB 上限（防误投大文件）

README_TEXT = (
    "本目录由 share_sanitize.py 净化生成（可安全分享）：\n"
    "1. 密钥类文件（.env / secret* / *token* 等）已被剔除——如对方需要"
    "密钥配置示例，请手工发送 .env.example 模板（不含真值）；\n"
    "2. 聊天记录与日志中的 QQ 号/手机号/身份证号已自动打码（***）；\n"
    "3. 原始目录未被改动。\n")


def is_sensitive_name(filename):
    """敏感文件名判定（剥除清单）：.env 族 / secret / token / credential /
    password。目录路径不参与判定（只看叶子文件名）。"""
    return bool(_STRIP_RE.search(os.path.basename(filename) or ""))


def _mask_file_content(text):
    """文本打码：复用 P0-2 的 brain._mask_pii_text（单一打码器事实源）。"""
    import brain
    return brain._mask_pii_text(text)


def sanitize_for_share(src_dir, dst_dir=None):
    """净化复制：src_dir → dst_dir（缺省 src_dir 同级 <名>_sanitized）。

    返回 {"ok", "dir", "copied", "stripped", "masked", "skipped_large"}:
    - copied  正常复制文件数；
    - stripped 剥除的敏感文件名列表；
    - masked  打码的文件数（history/log 文本）；
    - skipped_large 超 20MB 跳过的大文件数。
    原目录零改动；dst 已存在时先清空（幂等重跑）。
    """
    src_dir = os.path.abspath(src_dir)
    if not os.path.isdir(src_dir):
        return {"ok": False, "error": f"源目录不存在: {src_dir}"}
    dst_dir = dst_dir or (src_dir.rstrip("/\\") + "_sanitized")
    if os.path.isdir(dst_dir):
        shutil.rmtree(dst_dir)
    os.makedirs(dst_dir, exist_ok=True)

    copied = stripped = masked = skipped_large = 0
    for root, _dirs, files in os.walk(src_dir):
        rel_root = os.path.relpath(root, src_dir)
        for name in files:
            src_path = os.path.join(root, name)
            if is_sensitive_name(name):
                stripped += 1
                continue
            try:
                if os.path.getsize(src_path) > _MAX_FILE_BYTES:
                    skipped_large += 1
                    continue
                rel = name if rel_root == "." else os.path.join(rel_root, name)
                dst_path = os.path.join(dst_dir, rel)
                os.makedirs(os.path.dirname(dst_path), exist_ok=True)
                # 文本类（history/log/json/txt/md）打码复制；其余原样
                if re.search(r"\.(json|log|txt|md)$", name, re.IGNORECASE):
                    try:
                        with open(src_path, encoding="utf-8",
                                  errors="strict") as f:
                            text = f.read()
                        with open(dst_path, "w", encoding="utf-8") as f:
                            f.write(_mask_file_content(text))
                        masked += 1
                    except (UnicodeDecodeError, ValueError):
                        # 非文本（二进制误扩展名）→ 原样复制
                        shutil.copy2(src_path, dst_path)
                        copied += 1
                else:
                    shutil.copy2(src_path, dst_path)
                    copied += 1
            except OSError:
                continue
    with open(os.path.join(dst_dir, "SHARE_README.txt"), "w",
              encoding="utf-8") as f:
        f.write(README_TEXT)
    return {"ok": True, "dir": dst_dir, "copied": copied,
            "stripped": stripped, "masked": masked,
            "skipped_large": skipped_large}


if __name__ == "__main__":
    # CLI：python share_sanitize.py <目录> ——净化副本打印路径（分享那个）
    import sys
    if len(sys.argv) < 2:
        print("用法: python share_sanitize.py <要分享的目录>")
        sys.exit(1)
    r = sanitize_for_share(sys.argv[1])
    if r.get("ok"):
        print(f"✅ 净化副本: {r['dir']}")
        print(f"   复制 {r['copied']} / 剥除敏感 {r['stripped']} / "
              f"打码 {r['masked']} / 跳过大文件 {r['skipped_large']}")
    else:
        print(f"❌ {r.get('error')}")
        sys.exit(1)
