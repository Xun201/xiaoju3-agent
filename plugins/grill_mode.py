# -*- coding: utf-8 -*-
"""Grill 拷问模式状态机（批171 第一阶段，纯函数、零依赖、零云端）。

来源：Matt Pocock skills/grilling（MIT，只借鉴思路不引代码）+ 批170 设计方案
（交付中心/汇报资料/批170_GrillMe模式集成设计方案_20261119.md，老板拍板落地）。

职责边界（与 main.console_cloud_chat 的接线约定）：
- 会话是全局单实例（拷问是控制台专注模式，不做多会话并发）；
- main 侧负责：触发词进入（#拷问 / #grill）、把 session_context() 拼进
  系统提示、把模型回复交给 note_reply() 计数推进、把用户消息交给
  check_interrupt() 做本地打断；
- 本模块负责：状态流转、轮次/题数上限（默认 2 轮 / 6 题，秘书初审压低）、规格书落盘、
  打断降级文案。全部纯 Python，不调任何模型接口。
"""

import os
import re
import datetime as _dt

try:
    from fileio import write_text_lf
except ImportError:  # 兜底：直接 LF 写（与换行纪律同口径）
    def write_text_lf(path, content):
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)

# ==================== 常量 ====================

TRIGGER_PREFIXES = ("#拷问", "#grill", "#Grill", "#GRILL")

# 打断词（任意状态生效，2026-11-19 老板令：一键退出按推荐值出方案）
INTERRUPT_WORDS = ("直接做", "打断", "够了", "直接出方案")

# 共识确认词（SPEC_DRAFT 后，说这些=达成共识收尾）
CONFIRM_WORDS = ("共识", "开工", "确认", "没问题", "同意")

MAX_ROUNDS = 2      # 单次拷问默认轮数（秘书初审 2026-11-19：老板节奏优先，压到 2 轮）
MAX_QUESTIONS = 6   # 单次拷问默认题数（同上；"全按推荐"一句话可通过整轮）

SPEC_DIR = os.path.join("_dev", "specs")

# 模型回复中问题的计数形态：优先按题号 Q\d 去重计数，无题号时退回数 ❓
_QNUM_RE = re.compile(r"Q(\d+)")
_QUESTION_RE = re.compile(r"❓")
_SPEC_HEADER_RE = re.compile(r"需求规格说明书|#\s*需求规格|#\s*Spec", re.I)


def _count_questions(text):
    nums = set(_QNUM_RE.findall(text))
    if nums:
        return len(nums)
    return len(_QUESTION_RE.findall(text))

# ==================== 状态 ====================
# IDLE -> TREE_BUILD(随触发即建树) -> ASK_FRONTIER <-> RESOLVE
#       -> SPEC_DRAFT(出规格书) -> CONFIRM_WAIT -> (closed)

_state = {
    "active": False,
    "phase": "IDLE",          # IDLE/TREE_BUILD/ASK_FRONTIER/SPEC_DRAFT/CONFIRM_WAIT
    "requirement": "",
    "rounds": 0,
    "questions": 0,
    "answered": [],           # [(题号, 回答摘要)] —— 仅记录，不参与判定
    "started_at": None,
}


# ==================== 第二阶段：Hindsight 过滤（能查到的不问） ====================

_memory_cache = None   # 本会话检索缓存（(requirement, len(answered)) 失效重取）


def memory_context():
    """查本地 Hindsight 工程记忆，返回「已知事实」注入块（纯本地、零云端）。

    - 查询串=需求原文 + 最近已答摘要（让检索跟着会话推进）；
    - 复用 brain._hindsight_recall（与主注入链同一入口，含 env 开关）；
    - 任何异常返回空串——记忆检索失败绝不阻塞拷问；
    - 会话内缓存：需求不变且已答数不变时直接复用，避免每轮重查。
    """
    global _memory_cache
    if not _state["active"]:
        return ""
    key = (_state["requirement"], len(_state["answered"]))
    if _memory_cache is not None and _memory_cache[0] == key:
        return _memory_cache[1]
    block = ""
    try:
        import brain   # 延迟导入：测试环境无 brain 依赖时不炸
        query = _state["requirement"]
        if _state["answered"]:
            query += "；已决：" + "；".join(v for _, v in _state["answered"][-3:])
        texts = brain._hindsight_recall(query, limit=5) or []
        if texts:
            block = ("【已知事实（来自本地工程记忆，这些一律不要问老板，直接当"
                     "已定前提使用）】\n"
                     + "\n".join(f"· {t}" for t in texts))
    except Exception:
        block = ""
    _memory_cache = (key, block)
    return block


def reset():
    """清空会话（测试与收尾共用）。"""
    global _memory_cache
    _memory_cache = None
    _state.update(active=False, phase="IDLE", requirement="", rounds=0,
                  questions=0, answered=[], started_at=None)


def active():
    return _state["active"]


def phase():
    return _state["phase"]


def snapshot():
    """只读快照（测试锚/调试用，防外部直改内部状态）。"""
    return dict(_state)


# ==================== 进入与提示词上下文 ====================

def start(text):
    """触发进入拷问模式。text 为去掉前缀后的需求原文（可空）。

    返回进入提示文案（给用户的第一句话之外的本地说明，模型侧上下文另走
    session_context）。重复触发=重开会话（覆盖旧树）。"""
    req = (text or "").strip()
    _state.update(active=True, phase="TREE_BUILD", requirement=req,
                  rounds=0, questions=0, answered=[],
                  started_at=_dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
    return "进入拷问模式：先查记忆与代码，能自己查到的绝不问；一轮问完等答复。"


def session_context():
    """拼进系统提示的会话状态段（仅在 active 时非空）。"""
    if not _state["active"]:
        return ""
    remain_q = MAX_QUESTIONS - _state["questions"]
    if _state["phase"] == "SPEC_DRAFT":
        return (
            "\n\n【拷问模式 · 收尾指令】问题预算已用完（最多 "
            f"{MAX_ROUNDS} 轮 / {MAX_QUESTIONS} 题）。请立即基于已回答内容"
            "输出《需求规格说明书》Markdown：需求一句话 / 已决项与依据 / "
            "未决项与推荐假设 / 验收口径 / 红线自查 / 回滚预案。不再提问。")
    ctx = (
        "\n\n【拷问模式 · 生效中】"
        f"需求：{_state['requirement'] or '（用户尚未给出，先确认对象与目标）'}\n"
        f"已问 {_state['rounds']} 轮 / {_state['questions']} 题，剩余题数 "
        f"{remain_q}。执行纪律：设计树+前沿推进；一轮把当前可问的问题编号"
        "全问掉，每题带「➡️ 推荐：…」；事实自查（记忆/代码/配置能查到的不问）；"
        "一轮问完即停。")
    if _state["answered"]:
        last = _state["answered"][-3:]
        ctx += "\n最近已决：" + "；".join(f"Q{k}:{v}" for k, v in last)
    mem = memory_context()
    if mem:
        ctx += "\n\n" + mem
    return ctx


# ==================== 打断与回答推进 ====================

def check_interrupt(text):
    """本地打断判定。命中返回降级方案文案并关会话；未命中返回 None。"""
    t = (text or "").strip()
    if not _state["active"]:
        return None
    if not any(w in t for w in INTERRUPT_WORDS):
        return None
    answered = len(_state["answered"])
    _state.update(active=False, phase="IDLE")
    return (
        "拷问模式已退出。按推荐值直接给方案：未决项全部按各题「➡️ 推荐」"
        f"处理（已在上方问答中标注）。已确认 {answered} 题，"
        "若有不合意的假设，指出那一条我们单独改。")


def check_confirm(text):
    """SPEC_DRAFT 后的共识判定。命中返回收尾文案；未命中返回 None。"""
    t = (text or "").strip()
    if _state["phase"] != "CONFIRM_WAIT":
        return None
    if not any(w in t for w in CONFIRM_WORDS):
        return None
    n = _state["questions"]
    _state.update(active=False, phase="IDLE")
    return f"共识达成（{n} 题已决），规格书已落 _dev/specs/，进入开发流。"


def note_reply(reply):
    """把模型回复交给状态机：计数推进。

    返回值：None=正常继续；字符串=要追加到回复尾部的本地提示
    （预算到顶转 SPEC_DRAFT / 规格书落盘路径告知）。"""
    if not _state["active"]:
        return None
    text = reply or ""
    if _state["phase"] in ("TREE_BUILD", "ASK_FRONTIER"):
        # 前沿提前清空时模型可直接出规格书（不逼凑数问题）
        if _SPEC_HEADER_RE.search(text):
            path = maybe_save_spec(text)
            if path:
                _state["phase"] = "CONFIRM_WAIT"
                return (f"\n\n（规格书已存：{path}。请回复「共识/开工」确认，"
                        "或继续补充。）")
        n_new = _count_questions(text)
        _state["phase"] = "ASK_FRONTIER"
        _state["rounds"] += 1
        _state["questions"] += n_new
        if (_state["questions"] >= MAX_QUESTIONS
                or _state["rounds"] >= MAX_ROUNDS):
            _state["phase"] = "SPEC_DRAFT"
            return (f"\n\n（拷问预算已用完：{_state['rounds']} 轮 / "
                    f"{_state['questions']} 题。下一轮我将直接出规格书，"
                    "不再提问。）")
    elif _state["phase"] == "SPEC_DRAFT":
        path = maybe_save_spec(text)
        if path:
            _state["phase"] = "CONFIRM_WAIT"
            return f"\n\n（规格书已存：{path}。请回复「共识/开工」确认，或继续补充。）"
        return None
    return None


def note_user_answers(text):
    """用户回答落账（按行拆 Q 编号前缀，抓不到就整条记一行）。"""
    if not _state["active"]:
        return
    t = (text or "").strip()
    if not t:
        return
    for line in t.splitlines():
        m = re.match(r"\s*Q?(\d+)\s*[:：.、]\s*(.+)", line.strip())
        if m:
            _state["answered"].append((m.group(1), m.group(2)[:60]))
    if not _state["answered"] or _state["answered"][-1][1] != t[:60]:
        # 整段回答也记一条（防逐行抓不到导致已决数为 0）
        if not any(v == t[:60] for _, v in _state["answered"][-6:]):
            _state["answered"].append((str(len(_state["answered"]) + 1), t[:60]))


# ==================== 规格书落盘 ====================

def maybe_save_spec(reply):
    """回复含规格书特征头时整篇落盘 _dev/specs/。返回路径或 None。"""
    text = reply or ""
    if not _SPEC_HEADER_RE.search(text):
        return None
    if "<think>" in text:
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    os.makedirs(SPEC_DIR, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = re.sub(r"[^\w\u4e00-\u9fff]+", "-", _state["requirement"][:20]) or "grill"
    slug = slug.strip("-") or "grill"
    path = os.path.join(SPEC_DIR, f"spec_{stamp}_{slug}.md")
    header = (
        f"<!-- grill-mode spec | 生成于 {stamp} | "
        f"来源：拷问模式会话（{MAX_ROUNDS}轮/{MAX_QUESTIONS}题上限内达成） -->\n")
    write_text_lf(path, header + text.strip() + "\n")
    return path
