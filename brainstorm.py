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

_TOPIC_RETRY_TEMPERATURES = (0.7, 0.5)
_TOPIC_RETRY_MIN_KEPT = 5

# 主题粗筛同义词表（批155 续4）：只按主题里出现的领域字扩展关键词，零云端。
# 注意：自定义黑名单无关；此处仅脑暴本地过滤，注释与黑名单口径无关。
_SYNONYM_TABLE = {
    "电": ("电", "节能", "省电", "能耗", "插座", "灯", "家电", "电器", "空调",
           "用电", "电池", "充电", "待机", "功耗", "能源", "太阳能", "光伏",
           "发电", "节电", "电费"),
    "能": ("节能", "省电", "能耗", "能源", "用电", "充电", "待机", "功耗"),
    "水": ("水", "节水", "用水", "龙头", "热水", "滤水"),
    "钱": ("钱", "省钱", "费用", "成本", "花费", "预算"),
    "费": ("费", "省钱", "成本", "电费", "水费", "花费"),
    "油": ("油", "加油", "油耗", "燃油"),
}


def _system_prompt():
    return ("你现在是一个疯狂的想法发生器。规则：每条必须与给定主题直接相关，"
            "允许反常识、允许离谱的实现方式，但严禁换话题、"
            "严禁泛泛的科幻场景（如时空穿越、永动机、心灵感应）。")


def _user_prompt(topic):
    t = str(topic)[:200]
    return (
        "主题：%s\n"
        "要求：输出 %d 条脑洞，每条必须与主题直接相关（允许反常识的实现方式，"
        "但不许换话题）。\n"
        "示例（主题=让家里更省电时合格的输出）：\n"
        "1. 智能插座自动切断待机电器的电源\n"
        "2. 空调随人体感应自动调节温度省电\n"
        "输出格式（最后一步才考虑）：只输出一个裸 JSON 数组（禁止 markdown "
        "代码块、禁止解释），数组里放 %d 个字符串，每个不超过 40 字；"
        "数组里每一条都必须与「%s」直接相关。"
        % (t, IDEA_COUNT, IDEA_COUNT, t))


def _strip_item(s):
    """剥掉小模型 JSON 残片里的引号/逗号/前缀符号（批155 续4）。"""
    s = str(s).strip()
    s = re.sub(r"^[-*\d.、\)\（\(\"\[\{\"'“”'，,。；;\s]+", "", s)
    s = re.sub(r"[\"\]\"'“”'，,。；;\}\s]+$", "", s)
    return s.strip()


def _topic_keywords(topic):
    """关键词 = 主题原文 + 相邻双字组合 + 领域同义词表扩展（纯本地）。"""
    t = str(topic)
    kws = {t} | {t[i:i + 2] for i in range(len(t) - 1)}
    for ch in set(re.findall(r"[\u4e00-\u9fff]", t)):
        kws.update(_SYNONYM_TABLE.get(ch, ()))
    return kws


def _relevance_filter(topic, ideas):
    """本地粗筛：与主题（含领域同义词扩展）零关键词重叠的条目丢弃。"""
    if not re.search(r"[\u4e00-\u9fff]", str(topic)):
        return list(ideas)  # 非中文主题无法判定，不过滤（不编造判断）
    kws = _topic_keywords(topic)
    return [s for s in ideas if any(k in s for k in kws)]


def _parse_ideas(content):
    text = str(content).strip()
    # 批171：3b 实锚粘连形态——10 条以 \"},{\" 连在一行，先展开为换行再走
    # 统一切分（生产端点真串样本，Run2 2026-11-17）
    text = re.sub(r'\"\s*\}\s*,\s*\{\s*\"', '\n', text)
    # 去掉 markdown 代码块围栏（小模型常画蛇添足加 ```json ... ```）
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    for attempt in ("direct", "embedded"):
        arr = None
        if attempt == "direct":
            try:
                arr = json.loads(text)
            except Exception:
                continue
        else:
            m = re.search(r"\[.*\]", text, re.DOTALL)
            if not m:
                break
            try:
                arr = json.loads(m.group(0))
            except Exception:
                break
        if isinstance(arr, list):
            return [_strip_item(s) for s in arr if _strip_item(s)][:IDEA_COUNT]
    # 回退：多分隔符切分——选产出条数最多的分隔符（防单条假命中）
    best_sep_ideas = []
    for sep in ("\n", "；- ", ";- ", "；", ";", "、"):
        parts = [p for p in text.split(sep) if len(p.strip()) >= 4]
        if len(parts) > len(best_sep_ideas):
            best_sep_ideas = [_strip_item(pp) for pp in parts]
    return [x for x in best_sep_ideas if len(x) >= 4][:IDEA_COUNT]


def _one_call(topic, base_url, model, post, timeout, options):
    payload = {"model": model,
               "messages": [{"role": "system", "content": _system_prompt()},
                            {"role": "user", "content": _user_prompt(topic)}],
               "stream": False, "keep_alive": 0,
               "options": dict(options)}
    resp = post(base_url, payload, timeout)
    msg = (resp.get("message") or {}) if isinstance(resp, dict) else {}
    content = str(msg.get("content") or "")
    if not content and isinstance(resp, dict):
        content = str(resp.get("content") or "")
    return _parse_ideas(content)


def generate(topic, base_url=None, model=None, post=None, timeout=300):
    """本地发散：返回点子字符串列表（解析失败返回空列表，绝不编造）。
    timeout 缺省 300s（批170续2：板端 A55 跑 3b 单轮实测 66~151s，
    90s 超时线让慢轮次必炸 502——生产实锚后放宽覆盖冷态）。"""
    if post is None:
        def post(url, payload, timeout):
            return requests.post(url, json=payload, timeout=timeout).json()
    if base_url is None:
        import brain
        # 批170续：发散地址可独立指板端（XIAOJU3_BRAINSTORM_URL），
        # 缺省回退主脑 LOCAL_URL——主脑档不被连带搬家
        base_url = (os.environ.get("XIAOJU3_BRAINSTORM_URL", "").strip()
                    or brain.LOCAL_URL)
        # 批155：发散专用模型（BRAINSTORM_MODEL env 可覆盖），不跟主脑档走
        model = model or BRAINSTORM_MODEL
    ideas = _one_call(topic, base_url, model, post, timeout, BRAINSTORM_OPTIONS)
    kept = _relevance_filter(topic, ideas)
    seen = set(kept)
    # 条数/主题漂移兜底：不足 5 条 → 逐级降 temp 重试，合并去重（仍是本地调用）
    for temp in _TOPIC_RETRY_TEMPERATURES:
        if len(kept) >= _TOPIC_RETRY_MIN_KEPT:
            break
        retry_opts = dict(BRAINSTORM_OPTIONS)
        retry_opts["temperature"] = temp
        retry_ideas = _one_call(topic, base_url, model, post, timeout,
                                retry_opts)
        for s in _relevance_filter(topic, retry_ideas):
            if s not in seen:
                seen.add(s)
                kept.append(s)
    return kept[:IDEA_COUNT]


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
