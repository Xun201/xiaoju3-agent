# -*- coding: utf-8 -*-
"""发散脑暴双核管线（批154 落地：批153 设计的产品化）。

- 发散：本地 Ollama（brain.LOCAL_URL），temperature=1.1/top_p=0.95/top_k=100，
  **绝对零云端调用**（红线：AGENTS 感知/唤醒类零云端 + 批153 本地发散禁按量扣费）；
- 收敛：仅用户在控制台勾选后手动触发，把勾选条目(<2KB)交 brain.ask_cloud
  「严苛技术架构师」评估（temperature 0.3 冷收敛）；
- 产出标记【疯狂脑洞·未评估】，与正式回答视觉区分，绝不进主聊天上下文。
"""
import json
import os
import re

import requests

BRAINSTORM_OPTIONS = {"temperature": 0.9, "top_p": 0.95, "top_k": 100,
                      "num_predict": 1200}
IDEA_COUNT = 10
EVAL_PAYLOAD_MAX_IDEAS = 10
DIVERGENCE_TAG = "【疯狂脑洞·未评估】"
# 发散专用模型键（批155 修复：主脑 r1:1.5b 发散会输出自辩语不是点子）。
# 默认 qwen2.5:1.5b；生产可用 env BRAINSTORM_MODEL 覆盖。
BRAINSTORM_MODEL = os.environ.get("BRAINSTORM_MODEL", "qwen2.5:1.5b")

_SYSTEM = (
    "你现在是一个疯狂的想法发生器，专门围绕【给定主题】发散。"
    "规则：每条必须与主题直接相关（允许反常识、允许离谱的实现方式，"
    "但不许换话题、不许泛泛而谈人生宇宙）。"
    "只输出一个裸 JSON 数组（禁止 markdown 代码块），数组里放 %d 个字符串，每个字符串是一条与主题直接相关的脑洞（允许反常识但不许换话题），每个不超过 40 字。禁止解释与免责。"
    % IDEA_COUNT)

def generate(topic, base_url=None, model=None, post=None, timeout=90):
    """本地发散：返回点子字符串列表（解析失败返回空列表，绝不编造）。"""
    if post is None:
        def post(url, payload, timeout):
            return requests.post(url, json=payload, timeout=timeout).json()
    if base_url is None:
        import brain
        base_url = brain.LOCAL_URL
        # 批155：发散专用模型（BRAINSTORM_MODEL env 可覆盖），不跟主脑档走
        model = model or BRAINSTORM_MODEL
    payload = {"model": model,
               "messages": [{"role": "system", "content": _SYSTEM},
                            {"role": "user", "content": str(topic)[:500]}],
               "stream": False, "keep_alive": -1,
               "options": dict(BRAINSTORM_OPTIONS)}
    resp = post(base_url, payload, timeout)
    content = ""
    msg = (resp.get("message") or {}) if isinstance(resp, dict) else {}
    content = str(msg.get("content") or "")
    if not content and isinstance(resp, dict):
        # 兼容 <think> 已被 parse 的响应形态（fallback：直接取 content 键）
        content = str(resp.get("content") or "")
    # ── 解析器（批155 续3：JSON 优先 → 多分隔符回退） ──
    text = content.strip()
    # 去掉 markdown 代码块围栏（小模型常画蛇添足加 ```json ... ```）
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    # 尝试 1：裸 JSON 数组
    try:
        arr = json.loads(text)
        if isinstance(arr, list):
            return [str(s).strip().rstrip("。")[:40]
                    for s in arr if str(s).strip()][:IDEA_COUNT]
    except Exception:
        pass
    # 尝试 2：从混合文本中提取 JSON 数组片段
    m = re.search(r'\[.*\]', text, re.DOTALL)
    if m:
        try:
            arr = json.loads(m.group(0))
            if isinstance(arr, list):
                return [str(s).strip().rstrip("。")[:40]
                        for s in arr if str(s).strip()][:IDEA_COUNT]
        except Exception:
            pass
    # 回退：多分隔符切分——选产出条数最多的分隔符（防单条假命中）
    ideas = []
    best_sep_ideas = []
    for sep in ("\n", "；- ", ";- ", "；", ";", "、"):
        parts = [p for p in text.split(sep) if len(p.strip()) >= 4]
        if len(parts) > len(best_sep_ideas):
            best_sep_ideas = [
                re.sub(r"^[-*\d.、\)\（\(\s]+", "", pp.strip()).rstrip("。")
                for pp in parts]
    ideas = [x for x in best_sep_ideas if len(x) >= 4][:IDEA_COUNT]
    return ideas[:IDEA_COUNT]


def evaluate_payload(selected):
    """收敛打包：只装勾选条目（Token 闸——上限 10 条 ×100 字截断）。"""
    trimmed = [str(s)[:100] for s in (selected or [])]
    return trimmed[:EVAL_PAYLOAD_MAX_IDEAS]


def evaluate_messages(selected):
    trimmed = evaluate_payload(selected)
    return [{"role": "user", "content":
             "请作为严苛的技术架构师，逐条评估以下点子的可行性与实现路径，"
             "指出技术风险，并给出最短落地路径。点子：\n- "
             + "\n- ".join(trimmed)}]


def save_selection(topic, selected, data_dir=None):
    """勾选结果落档（可并入 Idea_Vault 流程）。"""
    if data_dir is None:
        data_dir = ".scratch"
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "brainstorm_latest.json"), "w",
              encoding="utf-8") as f:
        json.dump({"topic": str(topic)[:200], "selected": selected},
                  f, ensure_ascii=False, indent=1)
