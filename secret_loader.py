"""敏感环境变量 → Windows 凭据管理器（M5.5 R2-2，2026-11-10 秘书红队修复）。

红队事实：生产 `xiaoju3_data/.env` 明文放着 13 个敏感项（DeepSeek/OneBot/
TOTP/注册口令/隧道密钥/LAN 码…），任何本机普通进程读这一个文件就同时拿到
QQ 控制权、2FA 旁路、提权口令与身份伪造权。

本模块做两件事：
1. `load_into_env()`：启动时把凭据管理器里的敏感项补进 os.environ——消费方
   （全仓大量直接读 os.environ）零改动；
2. `migrate_from_env_file()`：把 .env 里的敏感值搬进凭据管理器，并把 .env 里
   该行改成 `KEY=`（留空占位），原文件先备份 .bak-<时间戳>；支持 --dry-run。

纪律：任何路径都不打印、不落盘明文值；凭据名统一 `xiaoju3/env/<KEY>`；
非 Windows / 凭据库不可用时整体降级为「不启用」，绝不抛异常拖垮启动。
"""
from __future__ import annotations

import datetime
import os
import re

VAULT_PREFIX = "xiaoju3/env/"

# 红队点名的敏感项（只增不减：新增敏感键时同步加这里，否则会继续明文留在 .env）
SENSITIVE_KEYS = (
    "DEEPSEEK_API_KEY",
    "WEB_API_KEY",
    "HA_TOKEN",
    "VISION_KEY",
    "XIAOJU3_TOTP_SECRET",
    "XIAOJU3_REGISTER_PASSWORD",
    "SERPER_API_KEY",
    "TAVILY_API_KEY",
    "ONEBOT_TOKEN",
    "XIAOJU3_SOUL_TOKEN",
    # 注意：XIAOJU3_TUNNEL_SECRET 是**文件路径**不是密钥（生产实测：
    # F:\Orangepi_number3\_dev\relay\secret.key），搬进凭据库会让隧道直接起不来。
    # 文件内容才是 secret，由 secret_vault 管；此键保持原样。
    # XIAOJU3_LAN_AUTH_CODE 已于 2026-12-03 随 LAN 码整体拆除。
    "XIAOJU3_NTFY_TOKEN",
)

_LINE_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def _vault():
    """延迟导入凭据库（非 Windows/缺模块时由调用方统一降级）。"""
    import secret_vault
    return secret_vault


def _cred(key):
    return VAULT_PREFIX + key


def is_enabled():
    """当前环境是否可用凭据库（非 Windows 一律 False）。"""
    try:
        return bool(_vault().is_windows())
    except Exception:
        return False


def has_vault_secret(key):
    try:
        return bool(_vault().has_credential(_cred(key)))
    except Exception:
        return False


def read_vault_secret(key):
    try:
        raw = _vault().read_secret(_cred(key))
        return (raw.decode("utf-8", "replace") if isinstance(raw, bytes)
                else str(raw or ""))
    except Exception:
        return ""


def write_vault_secret(key, value):
    # secret_vault 只收 bytes（拒绝 str 落库，2026-11-10 实锤）
    _vault().write_secret(str(value).encode("utf-8"), _cred(key),
                          comment="xiaoju3 env secret: " + key)


def mask(value):
    """给报告用的掩码：只露长度与首字符，绝不复述值。"""
    v = str(value or "")
    if not v:
        return "(空)"
    return "%s***（%d 字符）" % (v[:1], len(v))


def _is_placeholder(value):
    """值是否为「空/注释占位」：迁移后写成 `KEY=` 或历史遗留带注释的行。

    2026-11-10 实锤事故：早版迁移把注释写成行尾 `KEY=   # 已迁…`，而 .env 解析器
    把 `#` 后面的中文当成了值（Authorization 头 latin-1 编码当场炸、隧道 secret
    路径也变成注释文本）。因此判据必须含「以 # 开头」与「空串」两种。"""
    v = str(value or "").strip()
    return (not v) or v.startswith("#")


def load_into_env(keys=None, overwrite=False):
    """把凭据管理器里的敏感项补进 os.environ。

    返回 {key: "loaded"|"missing"|"disabled"|"skipped"}。已有 **有效** env 值默认
    不覆盖（.env 仍是最高优先级的显式配置）；空值/注释占位视为无值 → 覆盖。
    overwrite=True 时一律以凭据库为准。
    """
    report = {}
    if not is_enabled():
        return {k: "disabled" for k in (keys or SENSITIVE_KEYS)}
    for key in (keys or SENSITIVE_KEYS):
        cur = os.environ.get(key)
        if not overwrite and not _is_placeholder(cur):
            report[key] = "skipped"
            continue
        val = read_vault_secret(key)
        if val:
            os.environ[key] = val
            report[key] = "loaded"
        else:
            report[key] = "missing"
    return report


def scan_env_file(path):
    """只读解析 env 文件，返回 [(key, value, lineno)]（不打印值）。"""
    out = []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f, 1):
                m = _LINE_RE.match(line.strip())
                if m:
                    out.append((m.group(1), m.group(2).strip(), i))
    except OSError:
        return []
    return out


def migrate_from_env_file(path, dry_run=True, keys=None, backup=True):
    """把 .env 中敏感键的值搬进凭据管理器，文件里改成 `KEY=` 占位。

    返回 {moved: [...], present_empty: [...], missing: [...], backup: 路径或 None,
          dry_run: bool, rewritten: bool}——只报键名，不含值。
    """
    keys = tuple(keys or SENSITIVE_KEYS)
    entries = scan_env_file(path)
    if not entries:
        return {"moved": [], "present_empty": [], "missing": list(keys),
                "backup": None, "dry_run": dry_run, "rewritten": False,
                "error": "env 文件不存在或不可读"}
    by_key = {k: v for k, v, _ in entries}
    moved, present_empty, missing = [], [], []
    for key in keys:
        val = by_key.get(key)
        if val is None:
            missing.append(key)
            continue
        if not val or val.startswith("#"):
            present_empty.append(key)
            continue
        moved.append(key)
    plan = {"moved": moved, "present_empty": present_empty,
            "missing": missing, "backup": None, "dry_run": dry_run,
            "rewritten": False}
    if dry_run:
        return plan
    if not is_enabled():
        plan["error"] = "凭据库不可用（非 Windows），未迁移"
        return plan
    # 先写凭据库，全部成功后才改文件（失败=文件保持原样，绝不半迁移）
    for key in moved:
        write_vault_secret(key, by_key[key])
    # 备份原文件（.bak-时间戳；隐私排雷清单里 *.bak 不入库，符合纪律）
    if backup:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        bak = path + ".bak-" + stamp
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            raw = f.read()
        with open(bak, "w", encoding="utf-8") as f:
            f.write(raw)
        plan["backup"] = bak
    # 改写：敏感非空行 → `KEY=`（**绝不行尾加注释**：.env 解析器会把注释当值，
    # 2026-11-10 实锤事故）。迁移说明统一放文件头一行，避免污染 KEY 的值。
    lines = raw.splitlines(True)
    out_lines = []
    note_done = False
    for line in lines:
        m = _LINE_RE.match(line.strip())
        if m and m.group(1) in moved:
            if not note_done:
                out_lines.append("# [凭据迁移] 下列敏感项已迁 Windows 凭据管理器"
                                 "（xiaoju3/env/<KEY>），本文件只留空占位\n")
                note_done = True
            out_lines.append("%s=\n" % m.group(1))
        else:
            out_lines.append(line if line.endswith("\n") else line + "\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(out_lines))
    plan["rewritten"] = True
    return plan


def _main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="xiaoju3 敏感项凭据库迁移")
    ap.add_argument("--env", default=None, help="env 文件路径（缺省 xiaoju3_data/.env）")
    ap.add_argument("--apply", action="store_true", help="真正迁移（缺省 dry-run）")
    args = ap.parse_args(argv)
    path = args.env
    if not path:
        try:
            import paths
            path = os.path.join(paths.DATA_ROOT, ".env")
        except Exception:
            path = os.path.join("xiaoju3_data", ".env")
    if not os.path.exists(path):
        print("[SKIP] env 文件不存在：%s" % path)
        return 1
    plan = migrate_from_env_file(path, dry_run=not args.apply)
    print("[%s] 待迁移 %d 项：%s"
          % ("DRY-RUN" if plan["dry_run"] else "APPLY",
             len(plan["moved"]), ", ".join(plan["moved"]) or "(无)"))
    print("已是空占位 %d 项 / 文件里没有 %d 项" % (len(plan["present_empty"]), len(plan["missing"])))
    if plan.get("backup"):
        print("原文件备份：%s" % plan["backup"])
    if plan.get("error"):
        print("[ERROR] %s" % plan["error"])
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
