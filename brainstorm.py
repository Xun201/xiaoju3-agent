# -*- coding: utf-8 -*-
"""发散脑暴双核管线（批154 落地；批181 质量改造）。

- 发散：本地 Ollama（brain.LOCAL_URL 或 XIAOJU3_BRAINSTORM_URL），
  **绝对零云端调用**（红线：AGENTS 感知/唤醒类零云端 + 批153 本地发散禁按量扣费）；
- 批181 质量改造（老板令：质量优先，慢无所谓）：
  ① 多视角分桶发散（BRAINSTORM_PERSONAS，默认 1=单轮向后兼容）；
  ② 提示词加反面示例 + 要求每条写「触发条件+动作+机制」；
  ③ 关键词粗筛升级为本地语义筛（2026-12-02 起走本地 HF bge，失败自动回退关键词筛）；
  ④ 近重复去除 + MMR 多样性挑选，防 10 条一个样。
- 收敛：仅用户在控制台勾选后手动触发，把勾选条目(<2KB)交 brain.ask_cloud
  「严苛技术架构师」评估（temperature 0.3 冷收敛）；
- 产出标记【疯狂脑洞·未评估】，与正式回答视觉区分，绝不进主聊天上下文。
"""
import json
import math
import os
import re

import requests

BRAINSTORM_OPTIONS = {"temperature": 0.9, "top_p": 0.95, "top_k": 100,
                      "num_predict": 1200}
IDEA_COUNT = 10
EVAL_PAYLOAD_MAX_IDEAS = 10
DIVERGENCE_TAG = "【疯狂脑洞·未评估】"
# 发散专用模型键（批155 修复：主脑 r1:1.5b 发散会输出自辩语不是点子）。
# 默认 qwen3:4b-instruct；生产可用 env BRAINSTORM_MODEL 覆盖。
BRAINSTORM_MODEL = os.environ.get("BRAINSTORM_MODEL", "qwen3:4b-instruct")

_TOPIC_RETRY_TEMPERATURES = (0.7, 0.5)
_TOPIC_RETRY_MIN_KEPT = 5

# ---- 批181 多视角发散（视角数默认 1 = 单轮，向后兼容离线/测试） ----
def _env_int(name, default):
    """读整数 env；缺省/非法一律回落到默认值（不夹逼，开关类会用到 0）。"""
    try:
        raw = str(os.environ.get(name, "")).strip()
        return int(raw) if raw else int(default)
    except (TypeError, ValueError):
        return int(default)


def _env_float(name, default):
    try:
        return float(str(os.environ.get(name, "")).strip() or default)
    except (TypeError, ValueError):
        return default


PERSONA_COUNT = max(1, _env_int("BRAINSTORM_PERSONAS", 1))
_IDEAS_PER_PERSONA_ENV = str(
    os.environ.get("BRAINSTORM_IDEAS_PER_PERSONA", "")).strip()

# 四个视角：各自盯着不同的浪费来源，避免十句同一个意思。
PERSONAS = (
    {"key": "life", "name": "生活节能管家",
     "style": "从家人的真实生活习惯、时间点、动线里找浪费（谁在什么时候、因为什么忘了什么）"},
    {"key": "hardware", "name": "硬件极客",
     "style": "用电表、传感器、继电器、对旧家电的小改造去抓住浪费，成本要算得出来"},
    {"key": "reverse", "name": "反常识狂人",
     "style": "把大家默认的用电方式反过来想（该关的让它开、把浪费本身变成资源）"},
    {"key": "product", "name": "产品经理",
     "style": "只出能一周做出原型、成本低于一百块、省下的电量能说清楚的点子"},
)

# 反面示例：小模型最容易被这些套话带跑，明令禁止。
_BANNED_COMMONS = ("购买节能电器、定期维护家电、随手关灯、使用太阳能或风能、"
                   "安装智能定时器、把灯泡换成 LED、使用节能灯泡")


def _system_prompt(persona=None):
    base = ("你现在是一个疯狂但讲物理现实的想法发生器。每条必须与给定主题直接相关，"
            "允许反常识、允许改造家电，但严禁换话题、"
            "严禁泛泛的科幻场景（如时空穿越、永动机、心灵感应）。")
    if not persona:
        return base
    return (base + "\n你这一轮只负责「%s」这个视角：%s。"
            "别的视角的点子不要碰。" % (persona["name"], persona["style"]))


def _user_prompt(topic, count=None, persona=None):
    t = str(topic)[:200]
    n = int(count or IDEA_COUNT)
    lines = [
        "主题：%s" % t,
        "要求：输出 %d 条脑洞，每条必须与主题直接相关，允许反常识的实现方式，但不许换话题。" % n,
        "每条必须写成一句话，包含三样东西：①什么条件下触发 ②做什么动作 ③为什么这样能省到（机制）。",
        "禁止出现这些谁都知道的套话：%s。" % _BANNED_COMMONS,
        "示例（示范的是形态，不是让你照抄）：",
        "- 冰箱门开着超过 20 秒就语音催，同时让压缩机降频，门关上再补冷",
        "- 热水器只在洗澡前 40 分钟加热，由手机日程触发，避免全天保温",
        "- 洗衣机排的水先流过一个桶，用来冲厕所，省的是马桶那一路的自来水加热",
        "输出格式：只输出一个裸 JSON 数组（禁止 markdown 代码块、禁止解释），"
        "数组里放 %d 个字符串，每个不超过 50 字。每条都必须与「%s」直接相关。" % (n, t),
    ]
    if persona:
        lines.insert(1, "本轮视角：%s（%s）。" % (persona["name"], persona["style"]))
    return "\n".join(lines)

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
    """关键词粗筛（离线兜底口径）：与主题零关键词重叠的条目丢弃。"""
    if not re.search(r"[\u4e00-\u9fff]", str(topic)):
        return list(ideas)  # 非中文主题无法判定，不过滤（不编造判断）
    kws = _topic_keywords(topic)
    return [s for s in ideas if any(k in s for k in kws)]


# ---------------- 本地语义筛（批181，零云端；2026-12-02 起嵌入改走本地 HF bge，不再占 ollama） -------------

# 嵌入通道（A 案卡点2/3/4 治理，2026-12-02）：进程内不再加载 torch——由
# bge_service_client 按需拉起独立微服务（发现的 Hindsight venv python 跑
# bge_embed_service.py，闲置 5 分钟自退）；发现不到运行环境时客户端显式
# 打印原因并返回 None，调用方回退关键词筛（绝不静默）。
from bge_service_client import embed_batch as _service_embed


def _embed_hf(texts):
    """本地 bge 批量嵌入（独立微服务通道），失败返回 None（原因已打印）。"""
    return _service_embed(list(texts))

def _embed_url(base_url):
    if not base_url:
        return ""
    base = str(base_url).strip().rstrip("/")
    for suffix in ("/api/chat", "/api/generate"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    return base + "/api/embed"


def _embed(texts, base_url, embed=None, timeout=120):
    """批量取向量；失败返回 None（调用方回退关键词筛，绝不编造）。
    2026-12-02 起首选本地 HF bge（不占 ollama），ollama /api/embed 仅作显式配置时的备选。
    """
    items = [str(t) for t in texts]
    if not items:
        return None
    if callable(embed):
        try:
            vecs = embed(items)
        except Exception:
            return None
        return vecs if isinstance(vecs, list) and len(vecs) == len(items) else None
    hf = _embed_hf(items)
    if hf is not None:
        return hf
    # 显式配置了 ollama 嵌入模型时才走 ollama 备选（默认路径已不再使用 nomic）
    ollama_embed_model = os.environ.get("BRAINSTORM_EMBED_MODEL_OLLAMA")
    if not ollama_embed_model or not base_url:
        return None
    url = _embed_url(base_url)
    model = ollama_embed_model
    try:
        resp = requests.post(url, json={"model": model, "input": items},
                             timeout=timeout)
        data = resp.json()
        vecs = data.get("embeddings")
        if isinstance(vecs, list) and len(vecs) == len(items):
            return vecs
    except Exception:
        pass
    # 旧接口逐条兜底（/api/embeddings 单条 prompt）
    out = []
    for t in items:
        try:
            resp = requests.post(_embed_url(base_url).replace(
                "/api/embed", "/api/embeddings"),
                json={"model": model, "prompt": t}, timeout=timeout)
            vec = resp.json().get("embedding")
            if not isinstance(vec, list):
                return None
            out.append(vec)
        except Exception:
            return None
    return out


def _cos(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    num = sum(x * y for x, y in zip(a, b))
    da = math.sqrt(sum(x * x for x in a))
    db = math.sqrt(sum(y * y for y in b))
    if not da or not db:
        return 0.0
    return num / (da * db)


def _semantic_keep(topic_vec, ideas, vecs):
    """按与主题的语义相似度保留，阈值 = max(绝对下限, 本轮最高分×比例)。"""
    if not vecs or len(vecs) != len(ideas):
        return list(ideas), []
    sims = [_cos(topic_vec, v) for v in vecs]
    top = max(sims) if sims else 0.0
    floor = _env_float("BRAINSTORM_SEMANTIC_MIN", 0.25)
    ratio = _env_float("BRAINSTORM_SEMANTIC_RATIO", 0.7)
    cut = max(floor, top * ratio)
    kept, kept_vecs = [], []
    for s, v, sim in zip(ideas, vecs, sims):
        if sim >= cut:
            kept.append(s)
            kept_vecs.append(v)
    if len(kept) < _TOPIC_RETRY_MIN_KEPT:  # 阈值太狠时放宽到 top×0.5
        cut2 = max(floor * 0.8, top * 0.5)
        kept, kept_vecs = [], []
        for s, v, sim in zip(ideas, vecs, sims):
            if sim >= cut2:
                kept.append(s)
                kept_vecs.append(v)
    return kept, kept_vecs


def _diverse_pick(ideas, vecs, limit, topic_vec=None, lam=0.5):
    """MMR：与主题相关的优先，但和已选条目太像的靠后，防十句一个意思。"""
    if not vecs or len(vecs) != len(ideas) or limit <= 0:
        return list(ideas)[:limit]
    rel = [_cos(topic_vec, v) for v in vecs] if topic_vec else [0.0] * len(ideas)
    remaining = list(range(len(ideas)))
    picked = []
    while remaining and len(picked) < limit:
        best_i, best_score = None, None
        for i in remaining:
            max_dup = (max(_cos(vecs[i], vecs[j]) for j in picked)
                       if picked else 0.0)
            score = rel[i] - lam * max_dup
            if best_score is None or score > best_score:
                best_i, best_score = i, score
        picked.append(best_i)
        remaining.remove(best_i)
    return [ideas[i] for i in picked]


def _dedupe_near(items, vecs, thresh=None):
    """删掉和前面条目语义近重复的（阈值默认 0.93）。"""
    thr = _env_float("BRAINSTORM_DUP_COS", 0.93) if thresh is None else thresh
    if not vecs or len(vecs) != len(items):
        return list(items), list(vecs or [])
    kept, kept_vecs = [], []
    for s, v in zip(items, vecs):
        if any(_cos(v, kv) >= thr for kv in kept_vecs):
            continue
        kept.append(s)
        kept_vecs.append(v)
    return kept, kept_vecs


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


def _one_call(topic, base_url, model, post, timeout, options,
              persona=None, count=None):
    payload = {"model": model,
               "messages": [{"role": "system",
                             "content": _system_prompt(persona)},
                            {"role": "user",
                             "content": _user_prompt(topic, count, persona)}],
               "stream": False, "keep_alive": 0,
               "options": dict(options)}
    resp = post(base_url, payload, timeout)
    msg = (resp.get("message") or {}) if isinstance(resp, dict) else {}
    content = str(msg.get("content") or "")
    if not content and isinstance(resp, dict):
        content = str(resp.get("content") or "")
    return _parse_ideas(content)


# ---------------- 挑刺-重写一道（批181 续，env BRAINSTORM_REFINE=1 开） ----------------

_CRITIC_SYSTEM = (
    "你是一个挑剔的工程师。任务不是夸，而是找出点子里物理上不成立、"
    "因果说不通、根本做不到的地方。只挑刺，不改写，一条一行。")

_REFINE_SYSTEM = (
    "你是一个务实的工程顾问。你拿到一批点子和对它们的挑刺意见，"
    "负责把站不住的点子改写成物理上成立、因果清楚的版本；"
    "实在救不回来的直接删掉，不许硬留凑数。")


def _critic_messages(ideas):
    return [{"role": "system", "content": _CRITIC_SYSTEM},
            {"role": "user",
             "content": "逐条挑刺：\n- " + "\n- ".join(ideas)}]


def _refine_messages(ideas, critique):
    return [{"role": "system", "content": _REFINE_SYSTEM},
            {"role": "user",
             "content": ("原点子：\n- " + "\n- ".join(ideas)
                         + "\n\n挑刺意见：\n" + str(critique)[:1500]
                         + "\n\n输出：只输出裸 JSON 数组，放改写后仍然成立的点子，"
                           "每个不超过 50 字。")}]


def _chat_text(base_url, model, post, timeout, messages):
    payload = {"model": model, "messages": messages, "stream": False,
               "keep_alive": 0, "options": dict(BRAINSTORM_OPTIONS)}
    resp = post(base_url, payload, timeout)
    msg = (resp.get("message") or {}) if isinstance(resp, dict) else {}
    return str(msg.get("content") or "")


def _refine(ideas, base_url, model, post, timeout):
    """先挑刺再重写；任何一步失败都原样返回，绝不因改写丢点子。"""
    if len(ideas) < 3:
        return list(ideas)
    try:
        critique = _chat_text(base_url, model, post, timeout,
                              _critic_messages(ideas))
        if not critique.strip():
            return list(ideas)
        rewritten = _parse_ideas(_chat_text(
            base_url, model, post, timeout, _refine_messages(ideas, critique)))
    except Exception:
        return list(ideas)
    out = [s for s in rewritten if 4 <= len(s) <= 80]
    return out if len(out) >= 3 else list(ideas)


def generate(topic, base_url=None, model=None, post=None, timeout=900,
             embed=None, personas=None):
    """本地发散：返回点子字符串列表（解析失败返回空列表，绝不编造）。

    timeout 缺省 900s（批182：4 视角分桶在板端 3b 实测 422s，旧的 300s
    会直接掐断整轮；单视角时代 300s 够用，分桶后必须放宽）。
    批181：personas>1 时多视角分桶并发一轮，再合并去重、语义筛、多样性挑；
    注入 post（测试/离线）时不发真实 embedding 请求，自动走关键词筛。
    """
    injected_post = post is not None
    if post is None:
        def post(url, payload, timeout):
            return requests.post(url, json=payload, timeout=timeout).json()
    if base_url is None:
        import brain
        # 批170续：发散地址可独立指板端（XIAOJU3_BRAINSTORM_URL），
        # 缺省回退主脑 LOCAL_URL——主脑档不被连带搬家
        base_url = (os.environ.get("XIAOJU3_BRAINSTORM_URL", "").strip()
                    or brain.LOCAL_URL)
    if model is None:
        model = BRAINSTORM_MODEL

    n_personas = max(1, int(personas or PERSONA_COUNT))
    per = (int(_IDEAS_PER_PERSONA_ENV)
           if _IDEAS_PER_PERSONA_ENV.isdigit()
           else max(1, IDEA_COUNT // n_personas))

    raw = []
    for idx in range(n_personas):
        persona = PERSONAS[idx % len(PERSONAS)] if n_personas > 1 else None
        try:
            raw.extend(_one_call(topic, base_url, model, post, timeout,
                                 BRAINSTORM_OPTIONS, persona=persona,
                                 count=per))
        except Exception:
            continue  # 单个视角失败不拖垮整轮（绝不编造补位）

    seen = set()
    merged = []
    for s in raw:
        if s and s not in seen:
            seen.add(s)
            merged.append(s)

    use_embed = (not injected_post) or callable(embed)
    vecs = None
    topic_vec = None
    kept_vecs = []
    if use_embed and merged:
        vecs = _embed([str(topic)] + merged, base_url, embed, timeout)

    if vecs and len(vecs) == len(merged) + 1:
        topic_vec, idea_vecs = vecs[0], vecs[1:]
        kept, kept_vecs = _semantic_keep(topic_vec, merged, idea_vecs)
    else:
        vecs = None
        kept = _relevance_filter(topic, merged)

    # 条数/主题漂移兜底：不足 5 条 → 逐级降 temp 重试，合并去重（仍是本地调用）
    for temp in _TOPIC_RETRY_TEMPERATURES:
        if len(kept) >= _TOPIC_RETRY_MIN_KEPT:
            break
        retry_opts = dict(BRAINSTORM_OPTIONS)
        retry_opts["temperature"] = temp
        try:
            retry_ideas = _one_call(topic, base_url, model, post, timeout,
                                    retry_opts,
                                    persona=(PERSONAS[0]
                                             if n_personas > 1 else None),
                                    count=per)
        except Exception:
            continue
        for s in _relevance_filter(topic, retry_ideas):
            if s not in seen:
                seen.add(s)
                kept.append(s)

    if kept_vecs and len(kept_vecs) == len(kept):
        kept, kept_vecs = _dedupe_near(kept, kept_vecs)
        kept = _diverse_pick(kept, kept_vecs, IDEA_COUNT, topic_vec)
    # 批181续：挑刺-重写（默认关，生产用 BRAINSTORM_REFINE=1 开）
    if _env_int("BRAINSTORM_REFINE", 0) > 0 and len(kept) >= 3:
        kept = _refine(kept, base_url, model, post, timeout)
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
