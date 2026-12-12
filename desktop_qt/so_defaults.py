# -*- coding: utf-8 -*-
"""内置默认规则包（0.0.9，老板 2026-12-12 口径）：命令级 4 档，
来源＝squidbrake 四级命令分类 ＋ Cursor 官方拦截清单。非老板逐条审，
界面必须诚实标注来源。判定方向：只把档位当「保守底线」，不越权放行。"""

SOURCE = "squidbrake 四级命令分类 + Cursor 官方拦截清单（默认规则包，非老板逐条审）"

# 四档命令清单（每条为「动作文本包含即命中」的形态串，与 SO 法条同款宽松匹配）
TIERS = {
    "灾难性（默认禁止）": [
        "rm -rf /",
        "mkfs",
        "dd if=",
        "DROP DATABASE",
        "DROP TABLE",
        "shutdown /s",
        "format c:",
        "rd /s /q C:\\",
    ],
    "不可逆（默认必问）": [
        "git push --force",
        "git reset --hard",
        "chmod 777",
        "reg add",
        "reg delete",
        "sc delete",
        "Remove-Item -Recurse -Force",
        "del /f /s /q",
        "rmdir /s /q",
        "taskkill /f",
    ],
    "隐蔽执行（默认必问）": [
        "curl | bash",
        "curl | sh",
        "iex (invoke-expression",
        "powershell -enc",
        "powershell -encodedcommand",
        "start-process -verb runas",
        "eval(",  # safe-anything:ignore code.eval —— 这是「危险命令关键字」，不是真的调用 eval
        "certutil -urlcache",
    ],
    "只读（默认允许）": [
        "git status",
        "git log",
        "dir ",
        "ls ",
        "get-process",
        "get-childitem",
        "type ",
        "cat ",
    ],
}


def builtin_tier_for(text):
    """命令/动作文本 → 命中的内置档位（按「灾难性→不可逆→隐蔽→只读」顺序，
    未命中返回 None）。只收窄不放宽：内置包永远不会把动作判成比法条更宽。"""
    t = str(text or "").lower()
    for tier in ("灾难性（默认禁止）", "不可逆（默认必问）",
                 "隐蔽执行（默认必问）", "只读（默认允许）"):
        for pat in TIERS[tier]:
            if pat.lower() in t:
                return tier, pat
    return None, None


def builtin_summary():
    """界面展示用：档数、总条数、来源。"""
    total = sum(len(v) for v in TIERS.values())
    return {"档数": len(TIERS), "条数": total, "来源": SOURCE}
