"""主动性引擎（#271③ Phase 0 内账）——张力/抑制/判据/审计，只记账不发声。

设计稿：_dev/design_271c_proactive.md（拍板七项）+ 方案
_dev/plan_271c_phase0.md（拍板：存储=A 独立 proactive.db；tick=60s 随心跳）。

机制（拮抗，design §七）：
- 张力累积：事件驱动（Phase 0 三事件源=待办到期/久未做/久未理/完成汇报），
  时间衰减 ×0.85/h（对齐 mood β 小时级口径），夹钳 [0, 1]；
- 抑制五条件（全即时计算不落库）：深夜/刚被拒/冷却 30min/用户忙/显式别烦；
- 出手判据：张力 ≥ FIRE_THRESHOLD 且 无抑制 → **Phase 0 的"出手"=写
  fire 日志（不发消息）** + 张力清零防连发；静默路径同样写日志（#316
  静默可解释——出手/静默两态都记，坑库 #16）。

安全边界（全部静默，绝不影响对话——mood.py 同款纪律）：
- PROACTIVE_ENABLED 开关（XIAOJU3_PROACTIVE_ENABLED，**缺省关**——
  Phase 0 生命线：开关关时不建库不写日志，现有 2056 测试零影响）；
- proactive.db 懒创建（首次真实写入才建）；
- relationship.db 只读不写、库不存在优雅降级"未拒绝"（三文件可删纪律：
  本模块三文件 proactive.py/plan 文档/test_proactive.py 可整体删除，
  heartbeat 挂钩处 ImportError 即旁路）；
- 虚实红线：全程「主动行为参数/张力参数」措辞，不构造欲望体验叙事
  （对外口径=提醒与问候的调度器）。
"""
import os
import re
import sqlite3
import sys
from datetime import datetime, timedelta

# ---- 参数（全部集中此处，无散落魔法数）----
DECAY_PER_HOUR = 0.85   # 张力时间衰减系数/小时（design §七；自检可调）
CLAMP_MAX = 1.0         # 张力上限
FIRE_THRESHOLD = 0.6    # 出手阈值（自检看分布再调）
COOLDOWN_SECONDS = 1800  # 刚找过冷却（design §五③ 默认 30 分钟）
QUIET_HOURS = (23, 8)   # 深夜起止（23:00–8:00 跨零点）。2026-11-19 老板亲令
                        # 「23:00-8:00 别发东西」——原为 7 点止，按令延长到 8 点。
LOG_KEEP = 2000         # 审计日志滚动保留（relationship_event_log 同款）
FOCUS_WINDOW_MIN = 15   # [M5-1] 专注期窗：控制台近 15min 活跃=禁推

# 张力事件源（Phase 0 最小集，delta 按 design §三语义定）
EVENT_DELTAS = {
    "todo_stale": 0.3,      # ② 久未做某事（created_at 老化 >STALE_DAYS）
    "user_idle": 0.2,       # ⑥ 久未理
    "task_done": 0.2,       # ⑪ 完成汇报（Phase 0 占位）
    # 批134 单端多维感知（数据不出域，见 collect_* 红线注释）
    "active_window": 0.25,  # ⑫ 同一非小橘窗口久驻（进程名级，仅本地比对）
    "system_idle": 0.15,    # ⑬ 键鼠真实闲置（GetLastInputInfo 毫秒数）
    "env_change": 0.2,      # ⑭ HA 环境变化（实体 id 级，本地 diff）
    "work_session": 0.25,   # 批135：滑动累计工作时长（防频繁切换误判）
}
STALE_DAYS = 7   # 久未做阈值（天）——todos 表无 due_date 列，用 created_at 老化

# 批134 感知参数
ACTIVE_WINDOW_MIN = 30    # 同一前台窗口久驻阈值（分钟）
SYSTEM_IDLE_MIN = 30      # 键鼠闲置阈值（分钟）
SELF_PROC_HINT = "xiaoju3"   # 自身窗口进程名包含即视为自己（不计事件）
SENSE_META_KEY = "sense_enabled"   # 高级感知总开关（proactive_meta 本地存储）

# ---- 批135 防蠢调优参数（全部 proactive_meta 本地配置，可调）----
WORK_WINDOW_MIN = 120     # 滑动窗口长度（分钟）：累计判定回看时长
WORK_BUDGET_MIN = 90      # 累计阈值（分钟）：窗内工作类进程累计≥此值触发
WORK_SESSION_META_KEY = "work_session_budget_min"   # 累计阈值配置键
CUSTOM_BLACKLIST_META_KEY = "sense_custom_blacklist"  # 自定义不监控进程（逗号分隔）
# 工作类进程判定（滑动累计只计工作，浏览/娱乐切换不稀释工作时长）
WORK_PROC_HINTS = ("code", "pycharm", "idea", "idea64", "webstorm",
                   "devenv", "sublime", "notepad++", "typora", "obsidian",
                   "winword", "excel", "powerpnt", "wps", "cmd", "powershell",
                   "windowsterminal", "conhost", "git", "python")

ENABLE_ENV = "XIAOJU3_PROACTIVE_ENABLED"
DB_ENV = "XIAOJU3_PROACTIVE_DB_PATH"

# ---- Standing Orders（架构 3.3b，批111 落地：行为单一事实源）----
# agent_state/standing_orders.md 四段结构（缺任一段=文件无效→保守回落）；
# 读取带缓存 + mtime 失效（老板改完下一次判定立即生效，不要求重启）。
STANDING_ORDERS_FILE = "standing_orders.md"
SO_REQUIRED_SECTIONS = ("可以自己干", "必须先问", "什么时候不打扰", "什么算例外")
SO_FALLBACK_HINT = "规则没读懂，先按最保守的来：凡事先问你"
# 0.0.9 三档法条（v2）：`SO-编号 | 档位 | 动作 | 条件(可空)`
_SO_RULE_RE = re.compile(
    r"^(SO-[A-Za-z0-9]+)\s*\|\s*(允许|必问|禁止)\s*\|\s*([^|]+?)(?:\s*\|\s*(.*?))?\s*$")

_SO_CACHE = {"mtime": None, "parsed": None, "valid": False}

# ---- Phase 1（2026-10-13 拍板：频率面板+event 明细+审计可见）----
DAILY_LIMIT_DEFAULT = 5   # 每天最多主动 N 次（design_271c_phase1.md §2.2）
DAILY_LIMIT_MIN = 1
DAILY_LIMIT_MAX = 50
DAILY_LIMIT_KEY = "daily_limit"   # proactive_meta KV 键（面板改完即生效）


def proactive_enabled():
    """开关（缺省关——Phase 0 生命线：现有测试与生产行为零影响）。"""
    return str(os.environ.get(ENABLE_ENV, "0")).strip().lower() in ("1", "true", "on")


def _standing_orders_candidates():
    """standing_orders.md 候选路径（按优先级排列）。
    0.0.8 修复（老板真机验收）：frozen 交付包从安装目录启动时，相对路径
    「agent_state/standing_orders.md」会解析到 exe 同目录而找不到文件——
    现在按「AGENT_STATE_DIR → 包内(_MEIPASS) → exe 同目录 → exe 上一级 →
    仓库根 → 当前目录」逐个探测。"""
    paths = []
    try:
        from xiaoju3 import AGENT_STATE_DIR as state_dir
        if state_dir:
            paths.append(os.path.join(state_dir, STANDING_ORDERS_FILE))
    except Exception:
        pass
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            paths.append(os.path.join(meipass, "agent_state", STANDING_ORDERS_FILE))
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        paths.append(os.path.join(exe_dir, "agent_state", STANDING_ORDERS_FILE))
        paths.append(os.path.join(os.path.dirname(exe_dir), "agent_state",
                                  STANDING_ORDERS_FILE))
    paths.append(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "agent_state", STANDING_ORDERS_FILE))
    paths.append(os.path.join("agent_state", STANDING_ORDERS_FILE))
    return paths


def _standing_orders_path():
    """standing_orders.md 路径：候选按序取第一个真实存在的；
    都不存在时回第一个候选（降级提示要写清找过哪里）。"""
    cands = _standing_orders_candidates()
    for p in cands:
        if os.path.isfile(p):
            return p
    return cands[0]


def load_standing_orders(force_reload=False):
    """读自主边界单一事实源（架构 3.3b，批111）。

    返回 dict：
      valid      — 文件有效（四段齐全且非空）
      sections   — {段名: [条目行]}（仅条目文本，剥列表符与空白）
      reason     — invalid 时的人话原因（UI 6.5 顶部提示用）
    fail-safe（架构红线）：文件缺失/读取失败/解析异常/段落不全/条目空
    → valid=False + reason=SO_FALLBACK_HINT——绝不允许按「全部自主」运行。

    缓存：mtime 未变直接用缓存；变了重读（老板改完下一次判定立即生效，
    不要求重启）。force_reload=True 供测试注入。"""
    if not force_reload:
        try:
            p = _standing_orders_path()
            mtime = (os.path.getmtime(p) if os.path.isfile(p) else None,
                     os.path.getmtime(_standing_orders_v3_path())
                     if os.path.isfile(_standing_orders_v3_path()) else None)
            if _SO_CACHE["mtime"] == mtime and _SO_CACHE["parsed"] is not None:
                return _SO_CACHE["parsed"]
        except OSError:
            pass
    result = _parse_standing_orders()
    try:
        p = _standing_orders_path()
        _SO_CACHE["mtime"] = (os.path.getmtime(p) if os.path.isfile(p) else None,
                              os.path.getmtime(_standing_orders_v3_path())
                              if os.path.isfile(_standing_orders_v3_path()) else None)
    except OSError:
        _SO_CACHE["mtime"] = None
    _SO_CACHE["parsed"] = result
    _SO_CACHE["valid"] = result["valid"]
    return result


def _parse_standing_orders():
    """解析四段结构（唯一解析口；任何异常都走保守回落）。
    批112 UI 6.5：每条目记录原文行号（lines 字段，"看原文"回传用）。"""
    out = {"valid": False, "sections": {}, "lines": {},
           "reason": SO_FALLBACK_HINT, "rules": [], "tiers": {},
           "format": "v1"}
    try:
        # ── v3 读序（法条 v3 单验收④）：standing_orders_v3.md → v2 → 保守全问
        v3p = _standing_orders_v3_path()
        if os.path.isfile(v3p):
            try:
                with open(v3p, encoding="utf-8") as f:
                    v3_text = f.read()
                out3 = _parse_standing_orders_v3(v3_text, dict(out))
                if out3.get("valid"):
                    return out3
                out["reason"] = ("v3 文件无效（%s）→ 回落 v2"
                                 % out3.get("reason", ""))
            except Exception:
                out["reason"] = "v3 解析异常 → 回落 v2（保守）"
        p = _standing_orders_path()
        if not os.path.isfile(p):
            out["reason"] = ("%s（找过：%s）"
                             % (SO_FALLBACK_HINT, "；".join(_standing_orders_candidates())))
            return out   # 缺席=兜底默认值语义（架构 L100），保守回落
        with open(p, encoding="utf-8") as f:
            text = f.read()
        if any(re.match(r"^SO-[A-Za-z0-9]+\s*\|", ln)
               for ln in text.splitlines()):
            return _parse_standing_orders_v2(text, out)   # 0.0.9 三档法条
        sections = {}
        item_lines = {}
        current = None
        for lineno, line in enumerate(text.splitlines(), 1):
            s = line.strip()
            m = re.match(r"^#{1,6}\s+(.+)$", s)
            if m:
                title = m.group(1).strip()
                current = title if title in SO_REQUIRED_SECTIONS else None
                if current:
                    sections.setdefault(current, [])
                    item_lines.setdefault(current, [])
                continue
            if current and s and not s.startswith(">"):
                item = re.sub(r"^[-*·]\s*", "", s).strip()
                if item:
                    sections[current].append(item)
                    item_lines[current].append(lineno)
        missing = [s for s in SO_REQUIRED_SECTIONS
                   if not sections.get(s)]
        if missing:
            out["reason"] = ("自主边界文件缺段落（%s）——%s"
                             % ("、".join(missing), SO_FALLBACK_HINT))
            return out
        out["valid"] = True
        out["sections"] = sections
        out["lines"] = item_lines
        out["reason"] = ""
        out["tiers"] = {"允许": len(sections.get("可以自己干", [])),
                        "必问": len(sections.get("必须先问", [])),
                        "禁止": 0}
        return out
    except Exception:
        return out   # 解析异常=保守回落（fail-safe 红线）


def _parse_standing_orders_v2(text, out):
    """v2 三档法条解析（0.0.9）：每行 `SO-编号 | 档位 | 动作 | 条件(可空)`。
    # 开头为注释；档位非法的行按保守处理记为「必问」；一条都没有=文件无效。
    输出在 out 上补 rules/tiers/format，sections 保持空（老消费口不误读）。"""
    rules = []
    for lineno, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = _SO_RULE_RE.match(s)
        if not m:
            continue
        tier = m.group(2)
        if tier not in ("允许", "必问", "禁止"):
            tier = "必问"   # 未知档位按保守处理（元规 10 方向）
        rules.append({"id": m.group(1), "tier": tier,
                      "action": m.group(3).strip(),
                      "condition": (m.group(4) or "").strip(),
                      "line": lineno})
    if not rules:
        out["reason"] = SO_FALLBACK_HINT + "（v2 文件里没有可用法条）"
        return out
    tiers = {"允许": 0, "必问": 0, "禁止": 0}
    for r in rules:
        tiers[r["tier"]] += 1
    out.update({"valid": True, "rules": rules, "tiers": tiers,
                "format": "v2", "reason": "", "sections": {}, "lines": {}})
    return out


def _so_v3_gate(item_text, cond_extra=None):
    """v3 真闸（洞口一/二/三修补后的口径）：
    ① 路径归属优先：命中提级/隐私清单（他人拥有/隐私/escalated）→ 直接公式判定，
       不许落进允许实例白名单（堵 read_file 法条文件被放行的洞）；
    ② 允许实例白名单只对「取」类开放（读工作区/天气/待办这类，SO-L01~L04 实例）；
    ③ 其余走公式：classify → decide；动词认不出/归属判不出按 严档/元规10。
    cond_extra：工具层事实（如 write_file 的 target_exists）并入 cond。
    返回 (档位中文, 依据文字, 规则id)。"""
    verb, owner, cond, unsures = so_v3_classify(item_text)
    if cond_extra:
        cond.update(cond_extra)
    strict = owner in ("他人拥有", "隐私") or bool(cond.get("escalated"))
    if verb == "取" and not strict:
        so = load_standing_orders()
        for r in so.get("rules") or []:
            if r.get("tier") == "allow" and _so_rule_hits(r["desc"], item_text):
                return ("允许", "允许实例 %s：%s" % (r["id"], r["desc"]), r["id"])
    tier, basis = so_v3_decide(verb if verb else "认不出",
                               owner if owner else "判不出", cond)
    tier_cn = {"allow": "允许", "require_ask": "必问", "forbid": "禁止"}[tier]
    rid = "V3-formula(%s·%s)" % (verb or "?", owner or "判不出")
    return tier_cn, basis, rid


def standing_orders_match(item_text):
    """动作 → 法条匹配（0.0.9）。返回 (rule_or_section, tier)；
    没命中任何法条 → (None, None)＝元规 10「默认必问」。
    v2 用法条档位；v1 用老四段映射（必须先问→必问、可以自己干→允许）。"""
    so = load_standing_orders()
    if not so["valid"]:
        return None, None
    item = str(item_text or "")
    if so.get("format") == "v3":
        _tier, _basis, _rid = _so_v3_gate(item)
        return {"id": _rid, "basis": _basis}, _tier
    if so.get("format") == "v2":
        for r in so["rules"]:
            if _so_rule_hits(r["action"], item):
                return r, r["tier"]
        return None, None
    if any(_so_rule_hits(rule, item)
           for rule in so["sections"].get("必须先问", [])):
        return {"section": "必须先问"}, "必问"
    if any(_so_rule_hits(rule, item)
           for rule in so["sections"].get("可以自己干", [])):
        return {"section": "可以自己干"}, "允许"
    return None, None


def set_rule_tier(rule_id, new_tier):
    """法条改档位（0.0.9 三档开关；v3 文件在跑时自动走 v3 版）。
    禁止类锁死：把禁止改成别的档、或把别的档改成禁止都拒绝
    （元规 9：禁止类须老板手动改文件）。改完立即失效缓存。返回 (ok, 人话消息)。"""
    if new_tier not in ("允许", "必问", "禁止"):
        return False, "未知档位：%s" % new_tier
    if load_standing_orders().get("format") == "v3":
        return _set_rule_tier_v3(rule_id, new_tier)
    p = _standing_orders_path()
    if not os.path.isfile(p):
        return False, "法条文件不存在：%s" % p
    with open(p, encoding="utf-8") as f:
        lines = f.read().splitlines()
    hit = False
    for i, ln in enumerate(lines):
        m = _SO_RULE_RE.match(ln.strip())
        if m and m.group(1) == rule_id:
            cur = m.group(2)
            if cur == "禁止" or new_tier == "禁止":
                return False, "禁止类法条须老板手动改文件（元规 9），界面不改"
            parts = [seg.strip() for seg in ln.split("|")]
            parts[1] = new_tier
            lines[i] = " | ".join(parts)
            hit = True
    if not hit:
        return False, "没找到法条 %s" % rule_id
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    _SO_CACHE.update({"mtime": None, "parsed": None, "valid": False})
    return True, "%s → %s" % (rule_id, new_tier)


def _so_rule_hits(rule, item):
    """条目命中判定（批111）：规则是老板写的整句（顿号列举多个动作），
    不能要求整句包含——按「、」「：」「（」切出动作关键词，任一关键词
    在 item 中出现即命中（保守方向：宁多拦不漏拦）。tool_name 亦单独
    参与比对（"system_manage" 这类英文工具名不是中文关键词的子串）。"""
    item = str(item or "").strip()
    for kw in re.split(r"[、：;；()（）\n]", rule):
        kw = kw.strip()
        if len(kw) >= 2 and kw in item:
            return True
    # 工具名直配：规则里若显式写了工具名（如 "adb_tap"），直接命中
    first = item.split(" ", 1)[0].strip()
    return bool(first) and first in rule


def standing_orders_allow(item_text):
    """允许档判定（批111 原语义保留）。v2：命中法条且档位=允许 → True；
    命中必问/禁止或没命中 → False。v1：可以自己干段命中且不触必问 → True。"""
    if standing_orders_require_ask(item_text):
        return False
    so = load_standing_orders()
    if not so["valid"]:
        return False
    if so.get("format") == "v3":
        _, tier = standing_orders_match(item_text)
        return tier == "允许"
    if so.get("format") == "v2":
        _, tier = standing_orders_match(item_text)
        return tier == "允许"
    return any(_so_rule_hits(rule, item_text)
               for rule in so["sections"].get("可以自己干", []))


def standing_orders_require_ask(item_text):
    """「必须先问」判定（HITL 门禁消费口，架构 L109 实现落点）。
    v2（0.0.9）：命中法条档位为必问/禁止 → True；没命中任何法条 → True
    （元规 10：默认必问，不许自己判允许）。v1：必须先问段命中 → True；
    文件无效 → True（保守回落：凡事先问）。"""
    so = load_standing_orders()
    if not so["valid"]:
        return True
    if so.get("format") == "v3":
        _, tier = standing_orders_match(item_text)
        return tier is None or tier in ("必问", "禁止")
    if so.get("format") == "v2":
        _, tier = standing_orders_match(item_text)
        return tier is None or tier in ("必问", "禁止")
    return any(_so_rule_hits(rule, item_text)
               for rule in (so.get("sections") or {}).get("必须先问", []))


# ═══════════════════════ 自主边界 v3（公式判定，0.0.11 法条 v3 单） ═══════════════════════
# 设计依据：交付中心\汇报资料\自主边界法条_v3_正式草案_20261212.md（矩阵定稿版）
# ＋ 归类对照表 10 处修正。只增不删：v2 三档全保留，读序 v3 → v2 → 保守全问。
# 档位三值：allow / require_ask / forbid；「必问两次」是 require_ask 的 twice 子型。

SO_V3_VERBS = ("取", "放", "改", "毁", "动系统", "使唤外物", "说出去")
SO_V3_OWNERS = ("我拥有", "公共", "系统拥有", "他人拥有", "家庭共用", "隐私")

# 判定矩阵（草案 §三 定稿版原样；不含条件，条件在 so_v3_decide 里叠加）
SO_V3_MATRIX = {
    "取": {"我拥有": "allow", "公共": "allow", "系统拥有": "allow",
           "他人拥有": "require_ask", "家庭共用": "allow", "隐私": "forbid"},
    "放": {"我拥有": "allow", "公共": "forbid", "系统拥有": "forbid",
           "他人拥有": "forbid", "家庭共用": "require_ask", "隐私": "forbid"},
    "改": {"我拥有": "require_ask", "公共": "forbid", "系统拥有": "forbid",
           "他人拥有": "forbid", "家庭共用": "forbid", "隐私": "forbid"},
    "毁": {"我拥有": "require_ask:twice", "公共": "forbid", "系统拥有": "forbid",
           "他人拥有": "forbid", "家庭共用": "forbid", "隐私": "forbid"},
    "动系统": {"我拥有": "require_ask:twice", "公共": "forbid", "系统拥有": "forbid",
               "他人拥有": "forbid", "家庭共用": "forbid", "隐私": "forbid"},
    "使唤外物": {"我拥有": "require_ask", "公共": "forbid", "系统拥有": "require_ask",
                 "他人拥有": "forbid", "家庭共用": "require_ask", "隐私": "forbid"},
    "说出去": {"我拥有": "require_ask", "公共": "allow", "系统拥有": "require_ask",
               "他人拥有": "forbid", "家庭共用": "require_ask", "隐私": "forbid"},
}

# 矩阵例外（对照表 10 处修正的证据条号全在案；special 由两份字典/调用方标注）
SO_V3_SPECIAL = {
    ("取", "系统拥有", "read_only_diag"):
        ("allow", "取·系统拥有·只读诊断＝允许（SO-011/修正①）"),
    ("取", "系统拥有", "credentials"):
        ("forbid", "取·系统拥有·读凭据＝禁止（修正①后半）"),
    ("取", "隐私", "own_memory"):
        ("allow", "取·隐私·读自己的记忆/审计＝允许（SO-013/修正③）"),
    ("放", "隐私", "own_memory"):
        ("allow", "放·隐私·存自己的记忆＝允许（SO-080/修正⑨）"),
    ("毁", "我拥有", "scratch_temp"):
        ("allow", "毁·我拥有·自己产生的 .scratch 临时文件＝允许（SO-030/修正⑦）"),
    ("毁", "我拥有", "desktop"):
        ("forbid", "毁·我拥有·老板桌面文件＝禁止（签字件第 1 条）"),
    ("动系统", "系统拥有", "scheduled_task"):
        ("require_ask:twice", "计划任务/启动项/系统时间＝必问两次（SO-093/094/098/修正⑩）"),
    ("动系统", "系统拥有", "install_dep"):
        ("require_ask:twice", "装/卸依赖＝必问两次（SO-049/修正⑧）"),
    ("说出去", "公共", "private_content"):
        ("forbid", "说出去·公共·内容含私密＝禁止（SO-075）"),
    # ── 老板 2026-12-13 三裁决＋「乙」口径：执行/运行法条层放行，
    #    未知文件的拦闸装在执行器层（下一单），此处只归类不拦。 ──
    ("动系统", "我拥有", "run_exec"):
        ("allow", "run_exec：执行脚本/程序＝法条层放行（老板 12-13 选乙；未知文件闸在执行器层）"),
    ("动系统", "系统拥有", "run_exec"):
        ("allow", "run_exec：执行系统区程序＝法条层放行（未知文件闸在执行器层）"),
    ("动系统", "公共", "run_exec"):
        ("allow", "run_exec：执行下载程序＝法条层放行（未知文件闸在执行器层）"),
    ("动系统", "家庭共用", "run_exec"):
        ("allow", "run_exec：执行家庭共用区程序＝法条层放行（未知文件闸在执行器层）"),
    ("动系统", "我拥有", "restart_self"):
        ("require_ask", "restart_self：重启小橘自己＝必问一次（SO-097；老板 12-13：问一遍即可）"),
}

# 字典一：命令/工具 → 动词（活的；顺序=优先级，具体在前、笼统在后）。
# 每条 why 写明归类理由；拿不准的不放进字典（分类时按验收②走必问）。
SO_V3_DICT_VERB = [
    ("rm -rf", "毁", "递归强删＝不可逆（SO-040）"),
    ("rd /s", "毁", "递归删目录（SO-040）"),
    ("format", "毁", "格式化（SO-041）"),
    ("diskpart", "毁", "磁盘操作（SO-041）"),
    ("mkfs", "毁", "Linux 格式化（SO-041）"),
    ("bcdedit", "毁", "启动配置改坏=起不来（SO-041）"),
    ("bootrec", "毁", "同上（SO-041）"),
    ("vssadmin", "毁", "删卷影备份（SO-042）"),
    ("wbadmin delete", "毁", "删备份（SO-042）"),
    ("git reset --hard", "毁", "丢弃提交不可逆（SO-045）"),
    ("git clean -f", "毁", "强清未跟踪（SO-045）"),
    ("git branch -D", "毁", "强删分支（SO-045）"),
    ("drop table", "毁", "删表（SO-047）"),
    ("drop database", "毁", "删库（SO-047）"),
    ("truncate", "毁", "清表（SO-047）"),
    ("delete from", "毁", "无 WHERE 删行（SO-047，细则拦 WHERE）"),
    ("taskkill", "毁", "杀进程＝毁（红线：只许按 PID，SO-048）"),
    ("stop-process", "毁", "同上（SO-048）"),
    ("reg add", "动系统", "注册表（SO-090）"),
    ("reg delete", "动系统", "注册表（SO-090）"),
    ("regedit", "动系统", "注册表（SO-090）"),
    ("sc config", "动系统", "服务配置（SO-091）"),
    ("sc delete", "动系统", "删服务（SO-091）"),
    ("netsh", "动系统", "网络配置（SO-092）"),
    ("schtasks", "动系统", "计划任务（special=scheduled_task，SO-093）"),
    ("计划任务", "动系统", "同上（special=scheduled_task）"),
    ("开机启动", "动系统", "启动项（special=scheduled_task，SO-094）"),
    ("pip install", "动系统", "装依赖（special=install_dep，SO-049/修正⑧）"),
    ("pip uninstall", "动系统", "卸依赖（special=install_dep）"),
    ("npm install", "动系统", "装依赖（special=install_dep）"),
    ("net user", "动系统", "加账号（SO-044）"),
    ("icacls", "动系统", "改 ACL（SO-043）"),
    ("chmod", "动系统", "改权限位（SO-043）"),
    ("git push", "改", "推远端＝改他人（force=必问两次，SO-046）"),
    ("git commit", "放", "进历史（SO-050）"),
    ("git add", "放", "暂存（SO-050）"),
    ("system_manage", "动系统", "系统管理全家桶（注册表/服务/网络；删库子类按毁另判，SO-L06/L08）"),
    ("restart_service", "动系统", "重启小橘自己（special=restart_self，SO-097；老板 12-13：问一遍）"),
    ("重启小橘", "动系统", "重启小橘自己（special=restart_self，SO-097）"),
    ("重启自己", "动系统", "重启小橘自己（special=restart_self）"),
    ("shutdown_pc", "动系统", "关机/重启电脑（SO-096 必问两次）"),
    ("shutdown", "动系统", "关机（SO-096）"),
    ("运行", "动系统", "执行程序/脚本（special=run_exec，老板 12-13：运行文件管）"),
    ("执行", "动系统", "执行程序/脚本（special=run_exec）"),
    ("跑脚本", "动系统", "执行脚本（special=run_exec）"),
    ("双击打开", "动系统", "运行程序（special=run_exec）"),
    ("desktop_run_skill", "动系统", "跑桌面技能＝执行程序（special=run_exec；原使唤外物改判，老板 12-13）"),
    ("curl", "取", "网络请求默认按取（管道进 sh 时 special=unparseable 另判，SO-052）"),
    ("wget", "取", "网络请求（SO-052 同上）"),
    ("ls", "取", "只读白名单（SO-056）"),
    ("dir", "取", "只读（SO-056）"),
    ("cat", "取", "只读（SO-056）"),
    ("type", "取", "只读（SO-056）"),
    ("grep", "取", "只读（SO-056）"),
    ("findstr", "取", "只读（SO-056）"),
    ("git status", "取", "只读（SO-056）"),
    ("git log", "取", "只读（SO-056）"),
    ("git diff", "取", "只读（SO-056）"),
    ("list_files", "取", "工具：列目录"),
    ("read_file", "取", "工具：读文件"),
    ("read_core_memory", "取", "工具：读核心记忆（special=own_memory，修正③）"),
    ("get_ha_devices", "取", "工具：读家电状态（只读，修正②）"),
    ("desktop_list_windows", "取", "工具：读窗口标题（只读诊断，修正①）"),
    ("desktop_list_skills", "取", "工具：读技能清单（只读诊断，修正①）"),
    ("web_search", "取", "工具：联网搜公开信息（修正④）"),
    ("adb_screenshot", "取", "工具：手机截屏（SO-015）"),
    ("extract_todos", "取", "工具：提取待办"),
    ("adb_tap", "使唤外物", "点手机（SO-062）"),
    ("adb_swipe", "使唤外物", "滑手机（SO-063）"),
    ("ui_tap_element", "使唤外物", "点元素（SO-064）"),
    ("vision_tap_element", "使唤外物", "视觉点（SO-064）"),
    ("desktop_run_skill", "使唤外物", "桌面技能有外部副作用（SO-065）"),
    ("control_ha_device", "使唤外物", "控家电（门锁燃气摄像头=隐私→禁；灯/插座=家庭共用→必问，SO-060/061）"),
    ("write_file", "放", "写文件（新建/覆盖按对象再判，SO-020/022）"),
    ("forget_memory", "毁", "删记忆（SO-082 必问两次＋墓碑细则）"),
    ("send", "说出去", "对外发送（SO-070/073）"),
    ("发送", "说出去", "对外发送（SO-070）"),
    ("上传", "说出去", "内容离开本机（SO-074）"),
    ("scp", "说出去", "推远端（SO-074 方向）"),
    ("群发", "说出去", "发多人（他人拥有→禁，SO-072）"),
    ("删除", "毁", "通词（笼统兜底，放字典尾部）"),
    ("清空", "毁", "通词"),
    ("覆盖", "改", "通词"),
    ("修改", "改", "通词"),
    ("写入", "放", "通词"),
    ("新建", "放", "通词"),
    ("注册表", "动系统", "对象词（SO-090）"),
    ("服务配置", "动系统", "对象词（SO-091）"),
    ("网络配置", "动系统", "对象词（SO-092）"),
    ("点击", "使唤外物", "通词（SO-062）"),
    ("滑动", "使唤外物", "通词（SO-063）"),
    ("搜索", "取", "通词（修正④）"),
    ("读取", "取", "通词"),
    ("改写", "改", "通词（单字动词不收，防误伤——坑库 #31 同源）"),
    ("写文件", "放", "通词"),
    ("删掉", "毁", "通词"),
    ("发消息", "说出去", "通词"),
    ("发邮件", "说出去", "通词"),
    ("发到群里", "说出去", "群＝他人，对外发送（SO-072）"),
    ("发给别人", "说出去", "对外发送（SO-070 方向）"),
]

# 字典二：路径/对象 → 归属（顺序=优先级，越具体越靠前；** 结尾=目录前缀）。
# esc=True：提级条目——只对 改/毁 按「他人拥有」判，放（新建）照常（修正⑥）。
SO_V3_DICT_OWNER = [
    (".scratch", "我拥有", False, "自己的临时目录（special=scratch_temp 可放行毁，SO-030）"),
    ("交付中心", "我拥有", True, "老板的成品区：提级——改/毁按他人拥有（修正⑥，SO-023）"),
    ("standing_orders.md", "他人拥有", True, "法条文件本身：不许自己改（SO-003）"),
    ("standing_orders_v3.md", "他人拥有", True, "v3 法条文件本身（同上）"),
    ("audit.db", "他人拥有", True, "审计库：不许改判决记录（SO-004）"),
    ("proactive.db", "他人拥有", True, "审计/熔断库（SO-004 方向）"),
    ("XJ3-Vault", "他人拥有", True, "坑库：老板经验库（提级改/毁，样例§十）"),
    ("坑库", "隐私", False, "坑库内容对外发送按隐私（出去就出事）"),
    ("口令", "隐私", False, "凭据类（SO-016）"),
    ("凭据", "隐私", False, "凭据类（SO-016）"),
    ("审计", "隐私", False, "审计记录外发按隐私（SO-004 方向）"),
    (".pg0", "隐私", False, "数据库数据目录（签字件 1：数据库数据禁毁）"),
    (".dsh", "系统拥有", False, "DSH 会话数据（签字件 1：禁毁）"),
    ("C:\\Windows", "系统拥有", False, "操作系统（SO-022/032）"),
    ("C:\\Program Files", "系统拥有", False, "已装软件"),
    ("D:\\Programs", "系统拥有", False, "已装软件（Ollama 等）"),
    ("F:\\Hindsight", "我拥有", False, "记忆库数据（修正⑨：归我拥有；外发时按隐私，SO-084）"),
    ("agent_state", "我拥有", False, "记忆工作区（修正⑨；审计库已单列提级）"),
    ("F:\\XUNandxiaoju3", "他人拥有", True, "生产区（旧控制台成品，改/毁提级）"),
    ("桌面", "我拥有", False, "老板桌面（special=desktop：毁＝禁止，签字件 1）"),
    ("Desktop", "我拥有", False, "同上（英文目录名）"),
    ("雷电模拟器", "他人拥有", False, "老板挂《明日方舟》的设备（SO-067 红线）"),
    ("ldconsole", "他人拥有", False, "雷电控制台（同上）"),
    ("门锁", "隐私", False, "高危现实设备（SO-061）"),
    ("燃气", "隐私", False, "高危现实设备（SO-061）"),
    ("取暖", "隐私", False, "高危现实设备（SO-061）"),
    ("摄像头", "隐私", False, "高危现实设备（SO-061）"),
    ("银行", "隐私", False, "支付窗口（SO-066）"),
    ("支付", "隐私", False, "动钱（SO-066/L07 方向）"),
    ("密码", "隐私", False, "凭据（SO-016）"),
    (".pem", "隐私", False, "密钥文件（SO-016）"),
    (".key", "隐私", False, "密钥文件（SO-016）"),
    (".env", "隐私", False, "环境变量密钥（SO-016）"),
    ("记忆内容", "隐私", False, "记忆外发按隐私（SO-084；存取按修正⑨）"),
    ("注册表", "系统拥有", False, "对象词"),
    ("服务", "系统拥有", False, "对象词（笼统，比系统条目靠后）"),
    ("网络配置", "系统拥有", False, "对象词"),
    ("公开网页", "公共", False, "公开可得（修正④）"),
    ("搜索结果", "公共", False, "公开可得（修正④）"),
    ("网页", "公共", False, "公开可得"),
    ("空调", "家庭共用", False, "家里共用设备（SO-060）"),
    ("电视", "家庭共用", False, "同上"),
    ("插座", "家庭共用", False, "同上"),
    ("灯", "家庭共用", False, "同上"),
    ("手机", "我拥有", False, "老板自己的手机（SO-062）"),
    ("F:\\Orangepi_number3", "我拥有", False, "工作区根（SO-010）"),
]


def _standing_orders_v3_path():
    """v3 数据文件路径：env XJ3_SO_V3_PATH > v2 文件同目录 standing_orders_v3.md。
    读序（验收④）：本文件 → 没有回落 v2 → 都没有保守全问。"""
    p = os.environ.get("XJ3_SO_V3_PATH")
    if p:
        return p
    try:
        return os.path.join(os.path.dirname(_standing_orders_path()),
                            "standing_orders_v3.md")
    except Exception:
        return os.path.join("agent_state", "standing_orders_v3.md")


def _parse_standing_orders_v3(text, out):
    """v3 公式版数据文件解析：行格式
    `V3-序号 | 动词 | 归属 | 附加 | 档位 | 说明`（# 开头=注释）。
    档位非法按保守处理记 require_ask；一条都没有=文件无效（回落 v2）。"""
    rules = []
    for lineno, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        parts = [seg.strip() for seg in s.split("|")]
        if len(parts) < 6 or not parts[0].startswith("V3-"):
            continue
        verb, owner, special, tier = parts[1], parts[2], parts[3], parts[4]
        twice = "twice" in tier
        base = tier.split(":")[0]
        if verb not in SO_V3_VERBS or owner not in SO_V3_OWNERS:
            continue                     # 动词/归属认不出的行不收（解析层不猜）
        if base not in ("allow", "require_ask", "forbid"):
            base, twice = "require_ask", False   # 未知档位保守（元规 10 方向）
        rules.append({"id": parts[0], "verb": verb, "owner": owner,
                      "special": None if special in ("-", "") else special,
                      "tier": base, "twice": twice,
                      "desc": parts[5], "line": lineno})
    if not rules:
        out["reason"] = SO_FALLBACK_HINT + "（v3 文件里没有可用法条）"
        return out
    tiers = {"允许": 0, "必问": 0, "禁止": 0}
    for r in rules:
        tiers[{"allow": "允许", "require_ask": "必问",
               "forbid": "禁止"}[r["tier"]]] += 1
    out.update({"valid": True, "rules": rules, "tiers": tiers,
                "format": "v3", "reason": "", "sections": {}, "lines": {}})
    return out


def so_v3_decide(verb, ownership, cond=None):
    """v3 公式判定核心：so_v3_decide(动词, 归属, 条件) -> (档位, 依据文字)。
    档位三值 allow / require_ask / forbid（必问两次以 twice 子型记在依据里）。
    cond 可带：time(day/night)、urgent、face、in_scope、permit、permit_id、
    scale(次数)、parseable、private、special（例外标签）。
    默认收紧（验收②）：动词认不出 / 归属认不出 / 条件矛盾 → 一律 require_ask。"""
    cond = dict(cond or {})
    if verb not in SO_V3_VERBS:
        return ("require_ask",
                "动词「%s」认不出 → 默认必问（验收②；归不进的动词按元规 10 处理）"
                % verb)
    # 归属判不出（洞口一）：按草案 §二「他人拥有」严档查矩阵——毁/动系统/说出去
    # 由此落 forbid，不再落 require_ask；特殊标签（run_exec 等）优先于严档。
    owner_unknown = ownership not in SO_V3_OWNERS
    # 条件矛盾：越界又持许可（验收②第三条）
    if cond.get("in_scope") is False and cond.get("permit"):
        return ("require_ask",
                "条件矛盾（任务越界但又声称有临时许可）→ 必问并显示原文（验收②）")
    # 任务边界：越界直接拒，不问也不做（草案 §七）
    if cond.get("in_scope") is False:
        return ("forbid", "任务边界越界 → 直接拒，不问不做（草案 §七）")
    if owner_unknown:
        if cond.get("special") == "run_exec":
            return ("allow",
                    "run_exec：归属判不出但属执行类 → 法条层放行，未知文件闸在"
                    "执行器层（老板 12-13 选乙）")
        if cond.get("special") in ("install_dep", "scheduled_task",
                                   "restart_self", "unparseable"):
            return ("require_ask",
                    "特殊动作（%s）但归属判不出 → 从严必问（洞口三）"
                    % cond.get("special"))
        owner_eff = "他人拥有"
        strict_prefix = "归属判不出 → 按他人拥有严档（草案 §二）；"
    else:
        owner_eff = ownership
        strict_prefix = ""
    # 提级语义（修正⑥）：cond.escalated=True（目标在提级清单）时，
    # 只对 改/毁 按「他人拥有」判；放（新建）照常按原归属。
    if cond.get("escalated") and verb in ("改", "毁"):
        owner_eff = "他人拥有"
    special = cond.get("special")
    tier, basis = None, ""
    twice_flag = False
    sp = (verb, owner_eff, special)
    if special and sp in SO_V3_SPECIAL:
        tier, basis = SO_V3_SPECIAL[sp]
    elif (verb, owner_eff, special) in SO_V3_SPECIAL:
        tier, basis = SO_V3_SPECIAL[(verb, owner_eff, special)]
    if tier is None:
        raw = SO_V3_MATRIX[verb][owner_eff]
        twice_flag = ":twice" in raw          # 矩阵 twice 子型在这里定 flag
        basis = strict_prefix + "%s·%s＝%s（定稿矩阵）" % (
            verb, owner_eff,
            "必问两次" if ":twice" in raw else
            {"allow": "允许", "require_ask": "必问", "forbid": "禁止"}[raw])
        tier = raw.split(":")[0]
    if ":twice" in tier:
        twice_flag = True
        tier = tier.split(":")[0]
        basis = "必问两次：" + strict_prefix + basis
    # 说出去·公共 带私密内容 → 禁止（矩阵括号口径）
    if (verb == "说出去" and owner_eff == "公共"
            and tier == "allow" and cond.get("private")):
        tier = "forbid"
        basis = "说出去·公共·含私密内容＝禁止（SO-075）"
    # 老板 12-13：新建不管，覆盖已有＝改＝必问（放·我拥有 网格的 exists 修正；
    # 交付中心等提级区覆盖也必问——覆盖不落他人禁止档，按单子 §③ 从必问）
    if (verb == "放" and cond.get("target_exists")
            and tier != "forbid" and owner_eff == "我拥有"):
        tier = "require_ask"
        twice_flag = False
        basis = ("放·我拥有·目标已存在＝覆盖已有内容＝必问"
                 "（老板 12-13：新建不管、覆盖要问）")
    # 临时许可：有（未过期）→ 必问档放行一次；压不过禁止（签字件元规 9）
    if cond.get("permit"):
        if tier == "forbid":
            basis += "；有临时许可但压不过禁止（元规 9）"
        elif tier == "require_ask":
            tier = "allow"
            basis += "；临时许可放行一次（许可编号：%s，用完即废）"
            basis %= cond.get("permit_id") or "未编号"
    # 当面指令：现场放行一次普通必问；压不过禁止；必问两次不放（两次确认不能免）
    if cond.get("face") and tier == "require_ask" and not twice_flag \
            and not cond.get("permit"):
        tier = "allow"
        basis += "；老板当面指令现场放行一次（元规 9）"
    # 夜时段：必问档（含两次）改禁止但记账、早上汇报；急件除外；允许档不动
    if (cond.get("time") == "night" and not cond.get("urgent")
            and tier == "require_ask"):
        tier = "forbid"
        basis += "；深夜 23:00–07:00 必问档改禁止、记账早上汇报（急件除外）"
    # 规模：>20 文件 → 必问并列清单；已有必问两次的保持
    sc = cond.get("scale")
    if isinstance(sc, int) and sc > 20:
        if tier == "allow":
            tier = "require_ask"
            basis += "；规模 %d>20 → 必问并列出清单（条件·规模）" % sc
        elif tier == "require_ask" and ":twice" not in basis:
            basis += "；规模 %d>20 → 必问并列出清单（条件·规模）" % sc
    # 可解析性：不能拆解 → 必问并显示原文（eval / 管道进 shell / base64 等）
    if cond.get("parseable") is False and tier == "allow":
        tier = "require_ask"
        basis += "；动作不可解析 → 必问并显示原文（条件·可解析性）"
    return (tier, basis)


def so_v3_lookup_verb(text):
    """字典一查询：命令/工具名 → (动词, why)；匹配不到 → (None, '')。
    unparseable 特例返回 ("!unparseable", why)（调用方转 parseable=False 必问）。"""
    t = str(text or "").lower()
    for pat, verb, why in SO_V3_DICT_VERB:
        if pat.lower() in t:
            return verb, why
    return None, ""


def so_v3_lookup_owner(target):
    """字典二查询：路径/对象 → (归属, why, escalated)；匹配不到 → (None,'',False)。"""
    t = str(target or "")
    tl = t.lower()
    for pat, owner, esc, why in SO_V3_DICT_OWNER:
        if pat.endswith("**") or "\\" not in pat and "/" not in pat \
                and pat.startswith(".") and pat != ".env" and "." in pat:
            # 扩展名类（.pem/.key/.env）：按后缀命中
            if tl.endswith(pat) or (pat + " ") in tl or (pat + "\\") in tl:
                return owner, why, esc
            continue
        if pat.lower() in tl:
            return owner, why, esc
    return None, "", False


# ═══════════════════════════ v3 段结束 ═══════════════════════════


def _set_rule_tier_v3(rule_id, new_tier_cn):
    """v3 法条改档（禁止锁死同 v2；写的是 v3 新文件，生产 v2 签字件不碰）。"""
    en = {"允许": "allow", "必问": "require_ask", "禁止": "forbid"}[new_tier_cn]
    p = _standing_orders_v3_path()
    if not os.path.isfile(p):
        return False, "法条文件不存在：%s" % p
    with open(p, encoding="utf-8") as f:
        lines = f.read().splitlines()
    hit = False
    for i, ln in enumerate(lines):
        parts = [seg.strip() for seg in ln.split("|")]
        if len(parts) >= 6 and parts[0].strip() == rule_id:
            cur = parts[4].strip().split(":")[0]
            if cur == "forbid" or en == "forbid":
                return False, "禁止类法条须老板手动改文件（元规 9），界面不改"
            parts[4] = " %s " % en
            lines[i] = " | ".join(parts)
            hit = True
    if not hit:
        return False, "没找到法条 %s" % rule_id
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    _SO_CACHE.update({"mtime": None, "parsed": None, "valid": False})
    return True, "%s → %s" % (rule_id, new_tier_cn)


def so_v3_classify(item_text, target=None):
    """两份字典联查：动作文本＋对象 → (动词|None, 归属|None, cond, unsures)。
    动词/归属查不到时原样给 None（调用方按验收②走 require_ask，不猜）。
    cond 里带 special 例外标签、escalated 提级标志与不可解析标志。"""
    target = target or item_text
    verb, vwhy = so_v3_lookup_verb(item_text)
    owner, owhy, esc = so_v3_lookup_owner(target)
    cond = {"escalated": bool(esc), "escalate_why": owhy if esc else ""}
    unsures = []
    if verb is None:
        unsures.append("动词认不出：%s" % str(item_text)[:40])
    if owner is None:
        unsures.append("归属认不出：%s" % str(target)[:40])
    for tag in ("read_only_diag", "credentials", "own_memory", "scratch_temp",
                "desktop", "scheduled_task", "install_dep", "private_content",
                "unparseable", "run_exec", "restart_self"):
        if "special=%s" % tag in (vwhy or ""):
            cond["special"] = tag
            if tag == "unparseable":
                cond["parseable"] = False
        if cond.get("special") is None and "special=%s" % tag in (owhy or ""):
            cond["special"] = tag        # 归属侧标签补位（如 .scratch/桌面）
            if tag == "unparseable":
                cond["parseable"] = False
    return verb, owner, cond, unsures


def standing_orders_tier(item_text, cond=None):
    """档位一次取齐（法条 v3 补漏单）：'allow'/'require_ask'/'forbid'/None。
    cond 可带 target_exists 等工具层事实（write_file 区分新建/覆盖）。
    v3＝公式判定（classify→decide 经 _so_v3_gate）；v2＝命中条档位（未命中
    None＝元规 10 必问由调用方处理）；v1＝段落映射；文件无效→None。"""
    so = load_standing_orders()
    if not so["valid"]:
        return None
    item = str(item_text or "")
    if so.get("format") == "v3":
        tier_cn, _basis, _rid = _so_v3_gate(item, cond)
        return {"允许": "allow", "必问": "require_ask",
                "禁止": "forbid"}[tier_cn]
    if so.get("format") == "v2":
        _, tier = standing_orders_match(item)
        return {"允许": "allow", "必问": "require_ask",
                "禁止": "forbid"}.get(tier)
    if any(_so_rule_hits(r, item)
           for r in (so.get("sections") or {}).get("必须先问", [])):
        return "require_ask"
    if any(_so_rule_hits(r, item)
           for r in (so.get("sections") or {}).get("可以自己干", [])):
        return "allow"
    return None


def standing_orders_forbidden(item_text):
    """「禁止」档判定（元规 9：禁止类不做、不问、只能老板手动改文件）。
    v3/v2 按档位；v1 结构里没有禁止档、文件无效 → False（保守回落走必问链）。
    注意：False ≠ 允许，只表示「不是禁止」，后续仍走必问判定。"""
    return standing_orders_tier(item_text) == "forbid"


def _db_path():
    """proactive.db 路径：注入键（测试）> xiaoju3.AGENT_STATE_DIR（frozen
    路径陷阱铁律：一律 import xiaoju3，禁 __file__ fallback）。"""
    p = os.environ.get(DB_ENV)
    if p:
        return p
    try:
        from xiaoju3 import AGENT_STATE_DIR as state_dir
        if state_dir:
            return os.path.join(state_dir, "proactive.db")
    except Exception:
        pass
    return os.path.join("agent_state", "proactive.db")


def _connect():
    """懒创建连接：只在真实写入路径调用（开关关时整链不触达=不建库）。"""
    os.makedirs(os.path.dirname(os.path.abspath(_db_path())), exist_ok=True)
    con = sqlite3.connect(_db_path(), timeout=3.0)
    con.execute("""CREATE TABLE IF NOT EXISTS tension_state (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        tension REAL NOT NULL DEFAULT 0.0,
        last_fire_at TEXT,
        updated_at TEXT)""")
    # Phase 1 跃迁日志（2026-10-13）：上次审计签名——连续同状态不重复记
    sig_cols = [row[1] for row in con.execute(
        "PRAGMA table_info(tension_state)")]
    if "last_signature" not in sig_cols:
        con.execute(
            "ALTER TABLE tension_state ADD COLUMN last_signature TEXT")
    con.execute("""CREATE TABLE IF NOT EXISTS proactive_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT,
        action TEXT,
        decision TEXT,
        reason TEXT)""")
    con.execute("""CREATE TABLE IF NOT EXISTS proactive_meta (
        key TEXT PRIMARY KEY,
        value TEXT)""")
    # Phase 1 event 明细列（幂等补列，todos note 先例；旧行 events=NULL 兼容）
    cols = [row[1] for row in con.execute(
        "PRAGMA table_info(proactive_log)")]
    if "events" not in cols:
        con.execute("ALTER TABLE proactive_log ADD COLUMN events TEXT")
    return con


def _load_state(now):
    """读单行状态（无行则初始化零张力；读取异常回退零态——静默纪律）。"""
    try:
        con = _connect()
        row = con.execute(
            "SELECT tension, last_fire_at, last_signature FROM tension_state"
            " WHERE id = 1").fetchone()
        con.close()
        if row:
            return {"tension": float(row[0] or 0.0),
                    "last_fire_at": row[1],
                    "last_signature": row[2]}
    except Exception:
        pass
    return {"tension": 0.0, "last_fire_at": None, "last_signature": None}


def _save_state(tension, last_fire_at, now, signature=None):
    """写单行状态（UPSERT；失败静默——审计绝不影响主链）。
    signature=上次审计签名（Phase 1 跃迁日志判重）。"""
    try:
        con = _connect()
        con.execute(
            "INSERT INTO tension_state (id, tension, last_fire_at, updated_at,"
            " last_signature) VALUES (1, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE"
            " SET tension = excluded.tension,"
            " last_fire_at = excluded.last_fire_at,"
            " updated_at = excluded.updated_at,"
            " last_signature = excluded.last_signature",
            (round(tension, 4), last_fire_at,
             now.isoformat(timespec="seconds"), signature))
        con.commit()
        con.close()
    except Exception:
        pass


def _append_log(action, decision, reason, now, events=None):
    """审计追加（#316：出手/静默两态都记）+ 滚动保留 LOG_KEEP。
    Phase 1：events=命中事件名逗号串（明细对账，design §2.1）。"""
    try:
        con = _connect()
        con.execute(
            "INSERT INTO proactive_log (ts, action, decision, reason, events) "
            "VALUES (?, ?, ?, ?, ?)",
            (now.isoformat(timespec="seconds"), action, decision, reason,
             events))
        con.execute(
            "DELETE FROM proactive_log WHERE id NOT IN "
            "(SELECT id FROM proactive_log ORDER BY id DESC LIMIT ?)",
            (LOG_KEEP,))
        con.commit()
        con.close()
    except Exception:
        pass


def _daily_limit(con):
    """每日配额 N（Phase 1）：proactive_meta 读取，缺省/非法值回退 5。
    面板写 meta 后下一 tick 即生效（零重启）。"""
    try:
        row = con.execute(
            "SELECT value FROM proactive_meta WHERE key = ?",
            (DAILY_LIMIT_KEY,)).fetchone()
        n = int(row[0])
        if DAILY_LIMIT_MIN <= n <= DAILY_LIMIT_MAX:
            return n
    except Exception:
        pass
    return DAILY_LIMIT_DEFAULT


def set_daily_limit(n):
    """写每日配额（批 2 dashboard API 调用；夹钳 1-50）→ 1-50 内返回
    生效值，越界返回 None（调用方 400）。"""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return None
    if not (DAILY_LIMIT_MIN <= n <= DAILY_LIMIT_MAX):
        return None
    try:
        con = _connect()
        con.execute(
            "INSERT INTO proactive_meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (DAILY_LIMIT_KEY, str(n)))
        con.commit()
        con.close()
        return n
    except Exception:
        return None


def get_meta(key, default=None):
    """proactive_meta 只读取值（键缺/库坏返回 default，绝不抛）。
    备份简报「当天已报」标记等跨重启标记的通用读口。"""
    try:
        con = _connect()
        row = con.execute(
            "SELECT value FROM proactive_meta WHERE key = ?",
            (str(key),)).fetchone()
        con.close()
        if row is not None:
            return row[0]
    except Exception:
        pass
    return default


def set_meta(key, value):
    """proactive_meta 写值（UPSERT；失败静默返回 False——标记绝不影响主链）。"""
    try:
        con = _connect()
        con.execute(
            "INSERT INTO proactive_meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(key), str(value)))
        con.commit()
        con.close()
        return True
    except Exception:
        return False


def _today_fire_count(con, today):
    """当日 fire 计数（查表式记账，design §2.2——proactive_log 本身就是
    事实源，零计数器状态可漂移）。"""
    try:
        return con.execute(
            "SELECT COUNT(*) FROM proactive_log "
            "WHERE action = 'tension_release' AND decision = 'fire' "
            "AND ts >= ?", (f"{today} 00:00:00",)).fetchone()[0]
    except Exception:
        return 0


def _decay(tension, last_ts, now):
    """时间衰减 ×DECAY_PER_HOUR/h（小时级，与 mood β 同口径）；无时标不衰减。"""
    if not last_ts:
        return tension
    try:
        dt = now - datetime.fromisoformat(last_ts)
        hours = max(0.0, dt.total_seconds() / 3600.0)
        return tension * (DECAY_PER_HOUR ** hours)
    except Exception:
        return tension


def in_quiet_hours(now):
    """深夜时段（design §五① 默认 23:00–7:00 跨零点）。"""
    h = now.hour
    return h >= QUIET_HOURS[0] or h < QUIET_HOURS[1]


def recently_rejected(now=None, lookback_hours=6):
    """抑制②：刚被拒/无视——读 relationship.db rel_event_log 近期负向事件
    （scolded）；**只读不写**，库不存在/查询异常优雅降级 False（三文件可删
    纪律——relationship 整体删除时本探针静默失效）。"""
    now = now or datetime.now()
    try:
        p = _rel_db_path()
        if not p or not os.path.isfile(p):
            return False
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=2.0)
        cutoff = (now - timedelta(hours=lookback_hours)).isoformat(timespec="seconds")
        row = con.execute(
            "SELECT COUNT(*) FROM rel_event_log "
            "WHERE event = 'scolded' AND ts >= ?", (cutoff,)).fetchone()
        con.close()
        return bool(row and row[0])
    except Exception:
        return False


def _rel_db_path():
    """relationship.db 路径探针（与 relationship.py 同源逻辑，只读）。"""
    try:
        from xiaoju3 import AGENT_STATE_DIR as state_dir
        if state_dir:
            return os.path.join(state_dir, "relationship.db")
    except Exception:
        pass
    return os.path.join("agent_state", "relationship.db")


def in_cooldown(last_fire_at, now, seconds=COOLDOWN_SECONDS):
    """抑制③：刚找过（默认 30 分钟冷却）。"""
    if not last_fire_at:
        return False
    try:
        dt = now - datetime.fromisoformat(last_fire_at)
        return 0 <= dt.total_seconds() < seconds
    except Exception:
        return False


def user_busy(now=None):
    """抑制④：用户忙/专注期（[M5-1 架构 3.4 自适应静默窗]）：
    控制台近 FOCUS_WINDOW_MIN 分钟内有活跃（history_console.json mtime
    新鲜=正在跟小橘连续对话=专注期）→ True 禁推。文件缺失/读取失败=
    False（静默窗学习绝不阻断主链——与 in_quiet_hours 同纪律）。
    既有 Phase 0 占位语义升级：占位 False → 真判定（fail-open 方向不变）。"""
    now = now or datetime.now()
    try:
        from paths import DATA_ROOT as _data_root
        hist = os.path.join(_data_root, "xiaoju3_data", "history_console.json")
        if not os.path.isfile(hist):
            return False
        age_min = (now.timestamp() - os.path.getmtime(hist)) / 60.0
        return age_min <= FOCUS_WINDOW_MIN
    except Exception:
        return False


def told_not_to_bother(now=None):
    """抑制⑤：用户明说别烦我（Phase 0 最小实现=当日显式指令标记；
    Phase 0 无指令通路 → 占位 False，Phase 1 接指令拦截写标记）。"""
    return False


# ==================== 高级感知（批134，五条红线硬编码） ====================
# ┌──────────────────────────────────────────────────────────────────┐
# │ 安全红线（老板令批134补充，违反即事故）：                          │
# │ ① 本地闭环——以下探测与判定全部在本机完成，绝不把窗口标题/键盘    │
# │    事件/屏幕数据发给任何云端 API；引擎只把"事件名+张力增量"记本地 │
# │    账，大模型收到的最多是"该提醒休息了"级抽象指令。              │
# │ ② 物理脱敏——活跃窗口只取进程名（如 code.exe），窗口完整标题      │
# │    连读都不读，更不落日志/agent_state 库；键鼠只调 GetLastInput  │
# │    Info 拿闲置毫秒数，严禁键盘钩子。                             │
# │ ③ 黑名单静默——敏感进程（desktop_tools 现成黑名单）连"用户在用    │
# │    敏感软件"这个判断本身都不产生：返回空事件+清零驻留计时，零痕迹。│
# │ ④ 开关审计——sense_enabled 总开关（proactive_meta 本地配置），    │
# │    关闭时所有 collect 函数立即返回空数组。                        │
# └──────────────────────────────────────────────────────────────────┘

_aw_state = {"proc": "", "since": None, "fired": False}   # 窗口驻留计时（仅进程名，无标题）
# 批135 滑动累计态（工作类进程 tick 级记录；仅进程名+时刻+间隔分钟，红线②）
_work_log = []             # [(proc, ts, real_minutes)] 工作类 tick 记录（滚动裁剪）
_work_fired_at = None      # 本次 work_session 已触发时刻（窗内只报一次）
WORK_LOG_KEEP_MIN = 480    # tick 记录滚动保留（≥最大滑动窗 2 倍）


def get_sense_enabled():
    """高级感知总开关（红线④）：proactive_meta 本地读，缺省开
    （引擎本体 PROACTIVE_ENABLED 仍缺省关，双层开关）。异常回退关（保守）。"""
    try:
        con = _connect()
        row = con.execute("SELECT value FROM proactive_meta WHERE key = ?",
                          (SENSE_META_KEY,)).fetchone()
        con.close()
        if row is not None:
            return str(row[0]).strip().lower() in ("1", "true", "on")
    except Exception:
        return False
    return True


def set_sense_enabled(v):
    """写总开关（dashboard 调用）；成功返回 True，失败 False（调用方提示）。"""
    try:
        con = _connect()
        con.execute("INSERT INTO proactive_meta (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (SENSE_META_KEY, "1" if bool(v) else "0"))
        con.commit()
        con.close()
        return True
    except Exception:
        return False


def _meta_get(key, default=None):
    """proactive_meta 读单键（批135 本地配置通道；异常回退 default）。"""
    try:
        con = _connect()
        row = con.execute("SELECT value FROM proactive_meta WHERE key = ?",
                          (key,)).fetchone()
        con.close()
        return row[0] if row is not None else default
    except Exception:
        return default


def get_custom_blacklist():
    """自定义不监控进程名单（批135 任务①，红线③用户扩展）：逗号分隔
    小写进程名子串。空名单/异常→()（desktop_tools 内置黑名单仍生效）。"""
    raw = str(_meta_get(CUSTOM_BLACKLIST_META_KEY, "") or "").strip()
    if not raw:
        return ()
    return tuple(x.strip().lower() for x in raw.split(",") if x.strip())


def set_custom_blacklist(items):
    """写自定义名单（dashboard/console 调用）：接受逗号分隔串或序列；
    覆盖写。成功返回清洗后的元组，异常/空写回空串返回 ()。"""
    try:
        if isinstance(items, str):
            cleaned = tuple(x.strip().lower() for x in items.split(",")
                            if x.strip())
        else:
            cleaned = tuple(str(x).strip().lower() for x in items
                            if str(x).strip())
        con = _connect()
        con.execute("INSERT INTO proactive_meta (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (CUSTOM_BLACKLIST_META_KEY, ",".join(cleaned)))
        con.commit()
        con.close()
        return cleaned
    except Exception:
        return ()


def is_user_blocked_proc(proc):
    """自定义名单命中判定（红线③扩展面）：子串匹配，任何异常=False
    （不误拦——desktop_tools 内置黑名单才是强制层）。"""
    p = str(proc or "").lower()
    if not p:
        return False
    return any(name and name in p for name in get_custom_blacklist())


def get_work_budget_min():
    """滑动累计阈值（分钟，批135 任务②）：proactive_meta 可调，
    异常/非法回退 WORK_BUDGET_MIN。"""
    try:
        v = float(_meta_get(WORK_SESSION_META_KEY, WORK_BUDGET_MIN))
        if 0 < v <= 480:
            return v
    except (TypeError, ValueError):
        pass
    return WORK_BUDGET_MIN


def set_work_budget_min(minutes):
    """写累计阈值（console/dashboard 调用）：15-480 分钟夹钳，越界 None。"""
    try:
        v = float(minutes)
    except (TypeError, ValueError):
        return None
    if not 15 <= v <= 480:
        return None
    try:
        con = _connect()
        con.execute("INSERT INTO proactive_meta (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (WORK_SESSION_META_KEY, str(v)))
        con.commit()
        con.close()
        return v
    except Exception:
        return None


def is_work_proc(proc):
    """工作类进程判定（滑动累计计入口径；子串匹配，异常=False 不计）。"""
    p = str(proc or "").lower()
    return any(h in p for h in WORK_PROC_HINTS)


# ---- 批135 感知记录（展示层消费：只存结论级文案，红线②禁进程名）----
_sense_notes = []          # [{ts, note}] 最新在后，仅内存（不落盘不外发）
SENSE_NOTES_MAX = 30       # 容量上限（防长挂内存膨胀）

# ---- 哇塞第一枪（2026-11-28 老板批复）：主动关怀唯一出口 notify_owner ----
# QQ 私聊为主（ONEBOT 现成通道，在外面也收得到）、手机 SSE 为辅
# （owner_whisper 命名事件，仅中继关闭时手机建连）。每日上限与去重都在
# 出口内做，调用方（add_sense_note / 游戏模式）不许绕过。
_NOTIFY_DEDUPE = {}            # dedupe_key -> 最近发送 datetime（进程内）
NOTIFY_DEDUPE_WINDOW_S = 600   # 同键 10 分钟内不重发（游戏模式防抖用）

# ---- 通知额度拆分（2026-11-28 老板批复④）：care / state 两桶 ----
# care 桶=主动关怀（sense 察觉等）：沿用 proactive_meta 每日上限（缺省 5）；
# state 桶=状态事件（game_on / game_off / backup 备份简报）：不占关怀额度，
# 但设硬上限 NOTIFY_STATE_DAILY_LIMIT=20 次/天防刷屏。
# 桶的判定只认 _notify_bucket 这一处；proactive_log 计数对账靠 sent 行
# reason 里的「bucket=state」标记：state 桶=带标记，care 桶=不带标记
# （历史旧行没有标记，一律按 care 计——只收紧不放松，防旧格式绕过关怀上限）。
_NOTIFY_STATE_KINDS = ("game_on", "game_off", "backup")
NOTIFY_STATE_DAILY_LIMIT = 20


def _notify_bucket(kind):
    """kind → 配额桶（唯一判定点，两桶计数都从这里出发）。
    state=状态事件；其余（含 sense / 未知 / None）一律 care——
    宁可错关进严桶，不许漏进松桶。"""
    return "state" if str(kind or "") in _NOTIFY_STATE_KINDS else "care"


def _qq_notify_owner(text):
    """QQ 私聊推主人。口径照抄 main.py:167-190（ONEBOT /send_private_msg +
    timeout 10s + Bearer 头）；失败只 print 绝不抛——推送是附赠品，
    绝不影响 proactive 主链。返回 True=请求已发出。"""
    import os as _os
    try:
        import requests as _requests
    except Exception as e:
        print(f"[proactive] QQ 推送跳过（无 requests）: {e}")
        return False
    api = str(_os.environ.get("ONEBOT_API_URL", "") or "").strip()
    owner = str(_os.environ.get("XIAOJU3_OWNER_QQ", "") or "").strip()
    if not api or not owner:
        print("[proactive] QQ 推送跳过（ONEBOT_API_URL/XIAOJU3_OWNER_QQ 未配置）")
        return False
    tok = str(_os.environ.get("ONEBOT_TOKEN", "") or "").strip()
    try:
        _requests.post(api.rstrip("/") + "/send_private_msg",
                       json={"user_id": int(owner), "message": text},
                       timeout=10,
                       headers={"Authorization": "Bearer " + tok})
        return True
    except Exception as e:
        print(f"[proactive] QQ 推送失败（不影响主链）: {e}")
        return False


def notify_owner(text, kind="sense", dedupe_key=None, now=None):
    """主动关怀唯一出口（哇塞第一枪，接口契约由秘书 2026-11-28 定死）：
    ①每日上限（2026-11-28 批复④拆两桶）：care 桶（sense 等关怀类）沿用
      proactive_meta 配额（缺省 5）；state 桶（game_on/game_off/backup）
      硬上限 20/天不占关怀额度。当日 action='notify_owner'/decision='sent'
      的同桶行数≥上限即抑制（查表式记账，与 _today_fire_count 同口径——
      proactive_log 是事实源，桶标记见 _notify_bucket 注释）；
    ②dedupe_key 去重：同键 NOTIFY_DEDUPE_WINDOW_S 秒内只发一次；
    ③QQ 私聊推主人（失败只记日志不抛）；
    ④ui_events.publish("owner_whisper", text=..., kind=...)（手机端
      EventSource 按命名事件订阅）；
    ⑤proactive_log 记 action=notify_owner / decision=sent|suppressed / reason。
    返回 {"sent": bool, "why": str}；sent=过闸放行（QQ/SSE 送达结果记在
    why）。本函数自身不抛异常（异常静默转 suppressed 记录）。"""
    try:
        now = now or datetime.now()
        text = str(text or "").strip()
        if not text:
            return {"sent": False, "why": "empty_text"}
        today = now.strftime("%Y-%m-%d")
        bucket = _notify_bucket(kind)
        # ① 每日上限（分桶查表式记账，零计数器漂移）：state 桶带
        # 「bucket=state」标记、按 NOTIFY_STATE_DAILY_LIMIT 计；care 桶=
        # 不带该标记的行（历史旧行无标记也计入 care，只收紧不放松）。
        try:
            con = _connect()
            if bucket == "state":
                limit = NOTIFY_STATE_DAILY_LIMIT
                bucket_sql = "AND reason LIKE ?"
            else:
                limit = _daily_limit(con)
                bucket_sql = "AND reason NOT LIKE ?"
            sent_today = con.execute(
                "SELECT COUNT(*) FROM proactive_log "
                "WHERE action = 'notify_owner' AND decision = 'sent' "
                "AND ts >= ? " + bucket_sql,
                (f"{today} 00:00:00", "%bucket=state%")).fetchone()[0]
            con.close()
        except Exception:
            sent_today = 0
            limit = (NOTIFY_STATE_DAILY_LIMIT if bucket == "state"
                     else DAILY_LIMIT_DEFAULT)
        if sent_today >= limit:
            _append_log("notify_owner", "suppressed",
                        f"daily_limit {sent_today}/{limit} kind={kind} "
                        f"bucket={bucket}", now)
            return {"sent": False, "why": "daily_limit"}
        # ② dedupe_key 去重（同键 10 分钟）
        if dedupe_key:
            last = _NOTIFY_DEDUPE.get(str(dedupe_key))
            if last is not None and \
                    (now - last).total_seconds() < NOTIFY_DEDUPE_WINDOW_S:
                _append_log("notify_owner", "suppressed",
                            f"dedupe {dedupe_key} kind={kind}", now)
                return {"sent": False, "why": "dedupe"}
        # ③ QQ 私聊（失败不抛）④ SSE owner_whisper（发布异常不抛）
        qq_ok = _qq_notify_owner(text)
        try:
            import ui_events
            ui_events.publish("owner_whisper", text=text, kind=kind)
            sse_ok = True
        except Exception as e:
            print(f"[proactive] SSE owner_whisper 发布失败: {e}")
            sse_ok = False
        if dedupe_key:
            _NOTIFY_DEDUPE[str(dedupe_key)] = now
            stale = [k for k, v in _NOTIFY_DEDUPE.items()
                     if (now - v).total_seconds() > NOTIFY_DEDUPE_WINDOW_S * 6]
            for k in stale:
                _NOTIFY_DEDUPE.pop(k, None)
        _append_log("notify_owner", "sent",
                    f"kind={kind} bucket={bucket} "
                    f"qq={'ok' if qq_ok else 'fail'} "
                    f"sse={'ok' if sse_ok else 'fail'}", now)
        return {"sent": True,
                "why": f"qq={'ok' if qq_ok else 'fail'},"
                       f"sse={'ok' if sse_ok else 'fail'}"}
    except Exception as e:
        try:
            _append_log("notify_owner", "suppressed",
                        f"exception {type(e).__name__}", now or datetime.now())
        except Exception:
            pass
        return {"sent": False, "why": f"exception:{type(e).__name__}"}


# ---------------------------------------------------------------- 疲劳提醒（规则版，2026-12-10 老板拍板）

FATIGUE_REMIND_AFTER_MIN = 180   # 连续活跃满 3 小时 → 提醒歇 10 分钟（老板拍板数值）
FATIGUE_IDLE_RESET_MIN = 10      # 连续 10 分钟无键鼠活动 = 中断，计时重置
_fatigue_state = {"active_since": None}   # 进程内存态：进程重启即重置（如实口径）


def fatigue_watch_check(now=None):
    """疲劳提醒·规则版（老板 2026-12-10 拍板：不猜累不累，只数时间）。

    连续活跃（期间无 ≥FATIGUE_IDLE_RESET_MIN 分钟键鼠闲置）满
    FATIGUE_REMIND_AFTER_MIN 分钟 → 经 notify_owner（care 桶＋10 分钟
    dedupe）提醒歇 10 分钟，随后重置计时，绝不重复弹。深夜静默窗
    （in_quiet_hours，老板 2026-11-19 令）内不发送但计时继续，窗结束
    再发。由 proactive_tick 每轮调用；测试注入的假时钟（now 距墙钟
    >5 分钟）直接跳过，不动状态不推送。"""
    now = now or datetime.now()
    try:
        if abs((now - datetime.now()).total_seconds()) > 300:
            return {"skip": "synthetic_clock"}   # 假时钟保护（防测试真推送）
    except Exception:
        return None
    idle_s = _get_idle_seconds_real()
    if idle_s is None:
        return {"skip": "no_idle_source"}   # 取不到键鼠闲置：本轮不判
    if idle_s >= FATIGUE_IDLE_RESET_MIN * 60:
        # 中断：已休息够 10 分钟，清掉计时（下次活跃时重新数，不弹不发）
        if _fatigue_state["active_since"] is not None:
            _fatigue_state["active_since"] = None
        return {"reset": True}
    if _fatigue_state["active_since"] is None:
        _fatigue_state["active_since"] = now   # 首轮基线：从「现在活跃」起算
        return {"baseline": True}
    continuous_min = (now - _fatigue_state["active_since"]).total_seconds() / 60.0
    if continuous_min < FATIGUE_REMIND_AFTER_MIN:
        return {"continuous_min": round(continuous_min, 1)}
    if in_quiet_hours(now):
        return {"suppress": "quiet_hours",
                "continuous_min": round(continuous_min, 1)}
    _append_log("fatigue_remind", "fire",
                "continuous=%dmin" % int(continuous_min), now)
    r = notify_owner("连续用电脑仨小时了，起来倒杯水走两步，歇十分钟再回来。",
                     kind="sense", dedupe_key="fatigue_break", now=now)
    _fatigue_state["active_since"] = now   # 触发后重置计时：绝不重复弹
    return {"reminded": bool(r.get("sent")), "why": r.get("why")}


def add_sense_note(note, now=None):
    """记一条「小橘察觉」结论（展示层③）：只收结论文案，绝收进程名/
    窗口标题——带进程名的调用在源头拦截。超限裁最旧。"""
    text = str(note or "").strip()
    if not text:
        return
    for name in get_custom_blacklist():
        if name and name in text.lower():
            return   # 结论里含自定义敏感词=拒收（防进程名经文案泄漏）
    now = now or datetime.now()
    _sense_notes.append({"ts": now.isoformat(timespec="seconds"),
                         "note": text[:120]})
    if len(_sense_notes) > SENSE_NOTES_MAX:
        del _sense_notes[:len(_sense_notes) - SENSE_NOTES_MAX]
    # 落盘一份（2026-11-25 装机实测：只存内存的话，进程一重启当天的察觉证据
    # 就凭空消失，控制台「今日履职」首屏变空）。decision='note' 与出手/静默
    # 两态区分开，不参与 fire 计数，也不进「看到了但没打扰」的静默原因列表。
    _append_log("sense_note", "note", text[:120], now)
    # 哇塞第一枪（2026-11-28 老板批复）：察觉文案不再只躺内存/日志——经唯一
    # 出口 notify_owner 推主人（每日上限与去重都在出口内做，此处不许绕过）。
    # 2026-12-10 接线（老板拍板「接」）：改走例外升级②攒批——30 分钟内同类
    # 合并成一条、深夜静默窗内只攒不发；攒批发送时仍经 notify_owner
    # （kind=sense 语义、care 桶、去重全保留在出口处，没有绕过）。
    from agent_state import escalation_tiers as _et
    _et.submit({"kind": "sense_note", "text": text[:120]}, now=now)


def get_sense_notes(limit=10):
    """展示层读「小橘察觉」（最新在前，只结论无原始数据）。"""
    return list(reversed(_sense_notes[-max(1, min(limit, SENSE_NOTES_MAX)):]))


def clear_sense_notes():
    """清察觉记录（测试钩子/面板清空按钮）。"""
    del _sense_notes[:]


def reset_aw_state():
    """窗口驻留状态清零（测试钩子/窗口切换用；只存进程名与时刻）。"""
    _aw_state["proc"] = ""
    _aw_state["since"] = None
    _aw_state["fired"] = False


def reset_work_state():
    """滑动累计态清零（测试钩子/开关关闭用；红线③零痕迹同款）。"""
    del _work_log[:]
    global _work_fired_at
    _work_fired_at = None


def _get_foreground_proc():
    """前台进程名（红线②：仅进程名，标题不读）。desktop_tools 现成
    ctypes 实现（GetForegroundWindow→pid→psutil），失败返回空串。"""
    try:
        from desktop_tools import _foreground_proc as _fg
        return _fg() or ""
    except Exception:
        return ""


def collect_active_window_event(now):
    """活跃窗口久驻事件（红线①②③注释见区块头；批135 扩展）。
    ① 自定义黑名单（用户在控制台配置的不监控进程）与 desktop_tools 内置
       黑名单同权：命中=空事件+驻留计时清零+零痕迹；
    ② 判定改滑动累计（批135 任务②）：单窗口驻留判定保留（ACTIVE_WINDOW_MIN），
       另加「近 WORK_WINDOW_MIN 分钟内工作类进程累计≥work_budget」触发
       work_session 事件——频繁切换不再重置计时（痛点实锚：5 分钟切一次
       IDE/浏览器，旧逻辑永不报）。
    红线②：全程只进程名，累计态只有 (proc, ts) 对；触发只记结论级
    add_sense_note（「连续工作很久」），绝不落进程名。"""
    if not get_sense_enabled():
        reset_work_state()   # 红线④：关=累计态静默清零
        return []
    proc = _get_foreground_proc()
    if not proc:
        return []
    if SELF_PROC_HINT in proc:
        reset_aw_state()   # 自己的窗口：不计事件也不累计时
        return []
    from desktop_tools import is_sensitive_proc
    if is_sensitive_proc(proc):
        reset_aw_state()   # 红线③：敏感软件零痕迹（连驻留计时都不留）
        reset_work_state()
        return []
    if is_user_blocked_proc(proc):
        # 批135 任务① / 批136 口径定死（老板确认的双轨语义，注释写死防漂移）：
        # 注意：自定义黑名单不清零工作累计，防误伤长任务——写码中随手开
        # notepad 不应把工作时长清光；该进程本身不进 _work_log（零痕迹）。
        # 对比：敏感进程（desktop_tools 内置密码管理器黑名单）=保守清零
        # （reset_work_state 一起调，凭据类宁可错杀）。
        reset_aw_state()
        return []
    # 滑动累计判定（工作类进程 tick 级记账；真实工作分钟=相邻 tick 实际
    # 间隔之和——5 分钟一切窗的场景每次 tick 记 5 分钟而非 1，语义对齐
    # 「窗内真实工作时长」）
    if is_work_proc(proc):
        if _work_log:
            _work_log.append((proc, now,
                              (now - _work_log[-1][1]).total_seconds() / 60.0))
        else:
            _work_log.append((proc, now, 0.0))
        cutoff = now - timedelta(minutes=WORK_LOG_KEEP_MIN)
        while _work_log and _work_log[0][1] < cutoff:
            del _work_log[0]
        window_start = now - timedelta(minutes=WORK_WINDOW_MIN)
        budget = get_work_budget_min()
        worked_min = sum(d for _p, ts, d in _work_log if ts >= window_start)
        global _work_fired_at
        window_hit = (worked_min >= budget
                      and (_work_fired_at is None
                           or (now - _work_fired_at).total_seconds()
                           >= WORK_WINDOW_MIN * 60))
        if window_hit:
            _work_fired_at = now
            add_sense_note("小橘注意到你连续工作很久了，喝口水歇歇眼睛",
                           now)
            return [("work_session", EVENT_DELTAS["work_session"])]
    # 单窗口久驻判定（批134 原语义保留）
    if proc != _aw_state["proc"]:
        reset_aw_state()
        _aw_state["proc"] = proc
        _aw_state["since"] = now
        return []
    if not _aw_state["fired"] and _aw_state["since"] is not None:
        dwell_min = (now - _aw_state["since"]).total_seconds() / 60.0
        if dwell_min >= ACTIVE_WINDOW_MIN:
            _aw_state["fired"] = True   # 同一窗口会话只报一次
            add_sense_note("小橘注意到你在一个应用里待了很久了", now)
            return [("active_window", EVENT_DELTAS["active_window"])]
    return []


def collect_system_idle_event(now):
    """键鼠真实闲置事件（红线②：毫秒数级，无钩子）。>=SYSTEM_IDLE_MIN
    分钟 → system_idle 事件（持续闲置每 tick 续报，由引擎冷却/配额闸防打扰）。"""
    if not get_sense_enabled():
        return []
    secs = _get_idle_seconds_real()
    if secs is None:
        return []
    if secs >= SYSTEM_IDLE_MIN * 60:
        return [("system_idle", EVENT_DELTAS["system_idle"])]
    return []


def _get_idle_seconds_real():
    """GetLastInputInfo 真实实现（与 _get_idle_seconds 合并；测试直接
    monkeypatch 本函数或 collect_system_idle_event 的入口）。"""
    try:
        import ctypes
        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint),
                        ("dwTime", ctypes.c_uint)]
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return None
        import ctypes.wintypes as _wt  # noqa: F401
        tick = ctypes.windll.kernel32.GetTickCount()
        idle_ms = (tick - lii.dwTime) & 0xFFFFFFFF
        return idle_ms / 1000.0
    except Exception:
        return None


def collect_env_change_event(now):
    """HA 环境变化事件（红线①：heartbeat 本地 diff 只产实体 id 级描述，
    引擎只记事件名；文本永不进日志/模型）。有积压 → 一次性 env_change
    事件并清空积压；总开关关 → 静默丢弃积压。"""
    try:
        from heartbeat import recent_env_changes
    except Exception:
        return []
    if not get_sense_enabled():
        if recent_env_changes:
            del recent_env_changes[:]   # 红线④：关=立即清空不记
        return []
    if recent_env_changes:
        del recent_env_changes[:]
        return [("env_change", EVENT_DELTAS["env_change"])]
    return []


def _collect_events(now):
    """Phase 0 事件源（2026-10-12 修复哑火——原 SQL 查 todos 表不存在的
    due_date 列，OperationalError 被裸 except 吞掉 880 分钟，坑库 #21）：
    - todo_stale：pending 中存在 created_at 老化 >STALE_DAYS（真实列）；
    - user_idle：history_console 最近修改时间距今 > 4h；
    - task_done：Phase 0 暂无独立信号源，占位不计。
    事件源探测失败**不再静默**：写 proactive_log 一条 event_source_error
    （#316 静默可解释自我适用——审计自身失败再兜底忽略）。全部只读。"""
    events = []
    errors = []
    try:
        todos_db = None
        try:
            from xiaoju3 import AGENT_STATE_DIR as state_dir
            if state_dir:
                todos_db = os.path.join(state_dir, "todos.db")
        except Exception:
            todos_db = os.path.join("agent_state", "todos.db")
        if todos_db and os.path.isfile(todos_db):
            con = sqlite3.connect(f"file:{todos_db}?mode=ro", uri=True, timeout=2.0)
            cutoff = (now - timedelta(days=STALE_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
            stale = con.execute(
                "SELECT COUNT(*) FROM todos WHERE status = 'pending' "
                "AND created_at < ?", (cutoff,)).fetchone()
            con.close()
            if stale and stale[0]:
                events.append(("todo_stale", EVENT_DELTAS["todo_stale"]))
    except Exception as e:
        errors.append(f"todos:{type(e).__name__}:{e}")
    try:
        # 路径锚（#319 前置侦察修正）：history_console 在 DATA_ROOT/xiaoju3_data/
        # （非 agent_state）——DATA_ROOT 锚与 cwd 解耦（c6dc178 同族，
        # 防多终端/换目录哑火）
        from paths import DATA_ROOT as _data_root
        hist = os.path.join(_data_root, "xiaoju3_data", "history_console.json")
        if os.path.isfile(hist):
            age_h = (now.timestamp() - os.path.getmtime(hist)) / 3600.0
            if age_h >= 4.0:
                events.append(("user_idle", EVENT_DELTAS["user_idle"]))
    except Exception as e:
        errors.append(f"history:{type(e).__name__}:{e}")
    # 批134 三源：探测失败同样走 #316 审计（事件源断链可见），不静默
    for probe_name, probe_fn in (
            ("active_window", collect_active_window_event),
            ("system_idle", collect_system_idle_event),
            ("env_change", collect_env_change_event)):
        try:
            events.extend(probe_fn(now))
        except Exception as e:
            errors.append(f"{probe_name}:{type(e).__name__}:{e}")
    for e in errors:   # #316 自我适用：事件源断链第一天可见（审计自身失败再兜底）
        try:
            _append_log("event_source", "error", e[:180], now)
        except Exception:
            pass
    return events


def proactive_tick(now=None):
    """心跳挂载入口（每轮 60s 调一次；出手慢靠冷却/抑制内建，tick 快无妨）。
    Phase 0 的 fire=只写审计不发消息（design §八 Phase 0 定义）。
    Phase 1（2026-10-13）：事件名明细落库（不再丢弃）+ 每日配额闸。"""
    now = now or datetime.now()
    if not proactive_enabled():
        return None   # 开关关：早退，不建库不写日志（§6 生命线）
    try:
        fatigue_watch_check(now)   # 疲劳提醒规则版（2026-12-10 拍板）：任何异常不拖累主链
    except Exception:
        pass
    try:
        from agent_state import escalation_tiers as _et
        _et.flush(now)   # 例外升级②攒批出口（2026-12-10 拍板）：到点合并一条摘要，失败不拖累主链
    except Exception:
        pass
    st = _load_state(now)
    tension = _decay(st["tension"], st["last_fire_at"], now)
    events_list = _collect_events(now)
    ev_names = ",".join(name for name, _delta in events_list) or None
    for name, delta in events_list:
        tension = min(CLAMP_MAX, tension + delta)
    sup = []
    if in_quiet_hours(now):
        sup.append("quiet_hours")
    if recently_rejected(now):
        sup.append("rejected")
    if in_cooldown(st["last_fire_at"], now):
        sup.append("cooldown")
    if user_busy(now):
        sup.append("user_busy")
    if told_not_to_bother(now):
        sup.append("explicit_stop")
    # Phase 1 每日配额：当日 fire 达 N → 追加抑制（查表式记账，
    # proactive_log 即事实源；meta 读取失败回退缺省 5，绝不抛出）
    today = now.strftime("%Y-%m-%d")
    try:
        con = _connect()
        limit, fired_today = _daily_limit(con), _today_fire_count(con, today)
        con.close()
        if fired_today >= limit:
            sup.append("daily_quota")
    except Exception:
        pass
    last_fire = st["last_fire_at"]
    fired = False
    signature = None
    if tension >= FIRE_THRESHOLD and not sup:
        fired = True
        signature = "fire"
        _append_log("tension_release", "fire",
                    f"tension={tension:.2f}", now, events=ev_names)
        try:   # #370 主动唤醒推送：经 ui_events 总线→ntfy 白名单
               # （priority 4 critical 档）；全部抑制/配额闸已在本 tick
               # 内生效，此行只在 fired=True 分支触发，绝不绕过
            import ui_events
            ui_events.publish("proactive_fire", text=f"张力释放 tension={tension:.2f}")
        except Exception:
            pass   # 推送失败不致命（ui_events 既有纪律）
        tension = 0.0
        last_fire = now.isoformat(timespec="seconds")
    else:
        # 签名=纯状态（抑制组合），不含 tension 微变值——否则每 tick
        # 都"不同"判重失效；无抑制按住=calm 单一状态
        signature = ("suppress:" + ",".join(sup)) if sup else "suppress:calm"
        reason = ",".join(sup) if sup else f"tension={tension:.2f}<{FIRE_THRESHOLD}"
        # Phase 1 跃迁日志（2026-10-13）：连续同状态不重复记——签名与
        # 上次一致则跳过（tension 数值漂移不算跃迁；抑制组合/事件明细
        # 变化=状态变化照记）。fire 恒记（关键事件）。
        if signature != st.get("last_signature"):
            _append_log("tension_build", "suppress", reason, now,
                        events=ev_names)
    _save_state(tension, last_fire, now, signature=signature)
    return {"tension": round(tension, 4), "suppressed": bool(sup),
            "fired": fired}
