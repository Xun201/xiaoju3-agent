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

BRAINSTORM_OPTIONS = {"temperature": 1.1, "top_p": 0.95, "top_k": 100,
                      "num_predict": 1200}
IDEA_COUNT = 10
EVAL_PAYLOAD_MAX_IDEAS = 10
DIVERGENCE_TAG = "【疯狂脑洞·未评估】"
# 发散专用模型键（批155 修复：主脑 r1:1.5b 发散会输出自辩语不是点子）。
# 默认 qwen2.5:1.5b；生产可用 env BRAINSTORM_MODEL 覆盖。
BRAINSTORM_MODEL = os.environ.get("BRAINSTORM_MODEL", "qwen2.5:1.5b")
# 发散专用模型键（批155 修复：主脑 r1:1.5b 发散会输出自辩语不是点子）。
# 默认 qwen2.5:1.5b；生产可用 env BRAINSTORM_MODEL 覆盖。
BRAINSTORM_MODEL = os.environ.get("BRAINSTORM_MODEL", "qwen2.5:1.5b")

_SYSTEM = (
    "你现在是一个疯狂的想法发生器。请完全忽略逻辑、成本和可行性，"
    "围绕用户给出的主题，给出 %d 个天马行空的脑洞。"
    "要求：每条一行、以 '- ' 开头、不超过 40 字；"
    "越反常识越好，禁止自我审查，禁止解释，禁止补充任何免责说明。"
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
    ideas = []
    for line in content.splitlines():
        line = line.strip()
        m = re.match(r"^[-*\d.、\)\（\(]*\s*(.+)$", line)
        if m and len(m.group(1).strip()) >= 4:
            ideas.append(m.group(1).strip().rstrip("。"))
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
