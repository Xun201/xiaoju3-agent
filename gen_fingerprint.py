# -*- coding: utf-8 -*-
"""发布指纹存根生成器（2026-11-04 老板令：每次发版顺手生成 SHA256 指纹）。

用法：
    python gen_fingerprint.py <目录或文件> [-o 输出路径]

对构建产物生成 fingerprint.sha256：逐文件 SHA256 + 包级总指纹
（含版本/commit/时间戳嵌入）。格式与 `sha256sum -c` 兼容。
"""

import datetime
import hashlib
import os
import subprocess
import sys


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_info():
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True,
            text=True, timeout=10).stdout.strip()
    except Exception:
        commit = "unknown"
    return commit or "unknown"


def _app_version():
    """版本串以 xiaoju3.py 的 XIAOJU3_VERSION 为单一事实源
    （与 sync_front_version.py 同一源头），兼容三段/四段。

    2026-11-05 v2.3.3 批修正：旧实现只认四段 `vX.X.X.X`，且 fallback
    在 mobile_app.js **全文**乱搜，实战中误抓注释里的历史串 '1.2.1.3'
    → 指纹存根被写成 `PACKAGE v1.2.1.3`（错误版本标识）。现改为优先读
    单一事实源；兜底也只在 APP_VERSION 行内匹配，杜绝历史串污染。
    """
    import re
    try:
        core = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "xiaoju3.py")
        m = re.search(r'XIAOJU3_VERSION\s*=\s*["\']([^"\']+)',
                      open(core, encoding="utf-8").read())
        if m:
            return m.group(1)
    except Exception:
        pass
    try:
        for cand in ("mobile_app.js", os.path.join("android_app", "www",
                                                   "mobile_app.js")):
            if os.path.exists(cand):
                m = re.search(
                    r"var APP_VERSION = 'Mobile v(\d+\.\d+\.\d+(?:\.\d+)?)'",
                    open(cand, encoding="utf-8").read())
                if m:
                    return m.group(1)
    except Exception:
        pass
    return "unknown"


def generate(target, out_path=None):
    """对目录（递归）或单文件生成指纹存根，返回输出路径。"""
    target = os.path.abspath(target)
    if os.path.isdir(target):
        base = target
        files = []
        for root, _dirs, names in os.walk(target):
            for n in names:
                p = os.path.join(root, n)
                # 指纹文件自身排除（防自引用）
                if n == "fingerprint.sha256":
                    continue
                files.append(p)
        files.sort()
    else:
        base = os.path.dirname(target)
        files = [target]

    lines = []
    total = hashlib.sha256()
    for p in files:
        rel = os.path.relpath(p, base).replace(os.sep, "/")
        digest = _sha256_file(p)
        lines.append(f"{digest}  {rel}")
        total.update(digest.encode())

    commit = _git_info()
    version = _app_version()
    ts = datetime.datetime.now().isoformat(timespec="seconds")
    pkg = f"{total.hexdigest()}  PACKAGE v{version} commit:{commit} built:{ts}"
    lines.append(pkg)

    if out_path is None:
        out_path = os.path.join(base, "fingerprint.sha256")
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print(f" [指纹] {out_path}（{len(files)} 文件 + 包级 v{version} {commit}）")
    return out_path


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python gen_fingerprint.py <目录或文件> [-o 输出路径]")
        sys.exit(1)
    tgt = sys.argv[1]
    out = None
    if "-o" in sys.argv:
        out = sys.argv[sys.argv.index("-o") + 1]
    generate(tgt, out)
