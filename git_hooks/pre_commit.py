#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""批148 推送黑名单 pre-commit 钩子：
① 文件名命中黑名单（.env/.db/.sqlite/agent_state 私钥/soul 导出/交付中心 等）→ 拒；
② 内容命中 sk- / token= / password= / BEGIN PRIVATE KEY 特征 → 拒。
绕行通道：git commit --no-verify（留逃生门，违者按纪律追责）。"""
import re
import subprocess
import sys

NAME_BLACKLIST = re.compile(
    r"(\.env$|\.env\.|\.db$|\.sqlite|update_signing_key|soul_pack_export|"
    r"soul.*\.zip|xiaoju3_soul_|交付中心/|\.pem$|\.pfx$|\.key$)",
    re.IGNORECASE)
CONTENT_BLACKLIST = re.compile(
    r"(sk-[A-Za-z0-9]{20,}"
    r"|BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY"
    r"|(?i:api_?key|secret_?key|access_?token|password|passwd|token)"
    r"\s*[=:]\s*['\"][A-Za-z0-9_\-]{8,})")
ALLOW = re.compile(
    r"(^\.env\.example$|^\!|example|placeholder|pre_commit|\.gitignore|LICENSE|COMMERCIAL_TERMS)",
    re.IGNORECASE)


def staged_files():
    out = subprocess.run(["git", "diff", "--cached", "--name-only",
                          "--diff-filter=ACMR", "-z"],
                         capture_output=True)
    # 只看新增/复制/修改/改名：纯删除不会新增可泄露内容，
    # 且旧逻辑读工作区文件会把要移出仓库的第三方文件误判成敏感件。
    return [f for f in out.stdout.decode("utf-8", "replace").split("\x00") if f]


def main():
    bad = []
    for f in staged_files():
        if ALLOW.search(f):
            continue
        if NAME_BLACKLIST.search(f):
            bad.append((f, "文件名命中黑名单"))
            continue
        try:
            with open(f, "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            continue   # 二进制件只做文件名闸
        m = CONTENT_BLACKLIST.search(text)
        if m:
            bad.append((f, "内容命中敏感特征: %s" % m.group(0)[:40]))
    if bad:
        print("[pre-commit][REJECT] 以下文件命中推送黑名单，提交被拒：")
        for f, why in bad:
            print("  -", f, "->", why)
        print("处理：移出暂存区或脱敏后重提；确需豁免用 --no-verify（违者追责）。")
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
