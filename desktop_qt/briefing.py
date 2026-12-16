# -*- coding: utf-8 -*-
"""每日 AI 简报管线（0.0.63 形态 A，老板 2026-12-15「均按推荐」拍板）。

借 AIHOT 两条机制（只学思路，不搬代码）：
  ① 预筛＋同一标准独立打两次分（分差 ≥2 判不可信弃用）
  ② 同事件聚簇去重，热度＝独立来源数
纯标准库；云端调用复用 chat_page.cloud_chat（同一 .env 的 DEEPSEEK_API_KEY，
不打印明文）。每日调用上限 DAILY_CALL_CAP＋预算熔断；断网/失败写状态文件，
绝不静默。信源只列 2026-12-15 本机实测可解析的真 RSS（探针
.scratch\brief_rss_probe_20261215.py）；必应新闻 RSS 存疑、36氪/机器之心
本轮返回 HTML，均不进首版。
"""
import datetime
import difflib
import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET

def _repo_from(here):
    r"""给定模块所在目录 → 仓库根（0.0.66 打包路径修复）：源码态上一级有
    交付中心直接用；冻结态上一级是包目录 → data_sources 同款解析
    （env XJ3_REPO_ROOT → 常见盘探测 → 兜底 F:\Orangepi_number3）。"""
    up = os.path.dirname(here)
    if os.path.isdir(os.path.join(up, "交付中心")):
        return up
    try:
        import data_sources as _ds
        r = _ds._repo_root()
        if os.path.isdir(os.path.join(r, "交付中心")):
            return r
    except Exception:
        pass
    return up


def _repo():
    return _repo_from(os.path.dirname(os.path.abspath(__file__)))


_REPO = _repo()
OUT_DIR = os.path.join(_REPO, "交付中心", "简报")
INBOX_DIR = os.path.join(_REPO, "交付中心", "简报素材", "inbox")
STATE_PATH = os.path.join(OUT_DIR, "briefing_state.json")

DAILY_CALL_CAP = 60      # 每日模型调用上限（预算熔断，超限停并明说）
CAND_CAP = 30            # 候选池上限（inbox 优先，防单源爆量）
PREFILTER_KEEP = 12      # 预筛后进双评分的条数上限
TOP_N = 8                # 成报条数
SCORE_GAP_DROP = 2       # 两次独立打分分差 ≥2 → 判不可信弃用
CLUSTER_RATIO = 0.55     # 同事件聚簇阈值（标题相似度）
DUP_RATIO = 0.8          # 判重阈值
FETCH_TIMEOUT = 4        # 单源抓取超时（秒）
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"

# 2026-12-15 实测（HTTP 200＋可解析出 <item>/<entry> 才列）：
SOURCES = (
    ("量子位", "https://www.qbitai.com/feed"),
    ("Hacker News", "https://hnrss.org/frontpage"),
    ("TechCrunch", "https://techcrunch.com/feed/"),
)

# 预筛关键词（可改；团队 inbox 素材不预筛，全收）
AI_KEYWORDS = ("AI", "人工智能", "大模型", "LLM", "GPT", "OpenAI", "Agent",
               "智能体", "机器人", "芯片", "算力", "自动驾驶", "生成式",
               "多模态", "DeepSeek", "Claude", "Gemini", "通义", "文心",
               "豆包", "Kimi", "机器学习", "深度学习", "神经网络", "Sora",
               "Anthropic", "Copilot", "开源模型")

# 打分标准（同一标准独立调两次；可改）
SCORE_PROMPT = ("你是新闻价值评审。给下面这条 AI 资讯按「对关注 AI 的个人用户"
                "的值得看程度」打分，只回一个 1 到 5 的整数"
                "（5=必看，1=没价值），不要任何其他文字。\n标题：%s%s")
SUMMARIZE_PROMPT = ("用中文给下面这条资讯写不超过两句话的摘要：客观、不夸张、"
                    "不得编造原文没有的数字与结论；只回摘要本身。\n标题：%s%s")


class BudgetExceeded(Exception):
    """当日调用额度用尽（预算熔断）。"""


# ---------------- 状态（跨进程持久：卡三态与调用计数都看它） ----------------

def _today():
    return datetime.date.today().strftime("%Y%m%d")


_STATE_LAST_ERROR = None


def state_last_error():
    """状态文件读不到/损坏的原因（0.0.66：不静默，UI 要显原因）。"""
    return _STATE_LAST_ERROR


def load_state():
    global _STATE_LAST_ERROR
    _STATE_LAST_ERROR = None
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            st = json.load(f)
        if not isinstance(st, dict):
            st = {}
    except FileNotFoundError:
        _STATE_LAST_ERROR = "状态文件不存在：%s" % STATE_PATH
        st = {}
    except Exception as e:
        _STATE_LAST_ERROR = "状态文件损坏：%s" % repr(e)[:60]
        st = {}
    if st.get("date") != _today():
        st = {"date": _today(), "calls": 0, "status": "none"}
    st.setdefault("calls", 0)
    st.setdefault("status", "none")
    return st


def save_state(st):
    os.makedirs(OUT_DIR, exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_PATH)


def should_autorun(st):
    """今日没生成成功 → 开机补跑。"""
    return (st.get("date") != _today()
            or st.get("status") not in ("ok", "empty"))


# ---------------- 采集 ----------------

def fetch_rss(name, url):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/rss+xml, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as resp:
        raw = resp.read(512 * 1024)
    root = ET.fromstring(raw)
    out = []
    nodes = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
    for n in nodes:
        title = (n.findtext("title") or "").strip()
        link = (n.findtext("link") or "").strip()
        if not link:
            le = n.find("{http://www.w3.org/2005/Atom}link")
            link = (le.get("href") or "") if le is not None else ""
        if title:
            out.append({"title": re.sub(r"\s+", " ", title)[:200],
                        "link": link, "source": name, "text": ""})
    return out


def load_inbox():
    r"""团队收集素材：交付中心\简报素材\inbox\ 下 .md/.txt/.url，全收不预筛。"""
    items = []
    try:
        names = sorted(os.listdir(INBOX_DIR))
    except Exception:
        return items
    for fn in names:
        if not fn.lower().endswith((".md", ".txt", ".url")):
            continue
        p = os.path.join(INBOX_DIR, fn)
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                body = f.read(4000)
        except Exception:
            continue
        lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
        title = ""
        text = ""
        for ln in lines:
            if ln.startswith("http"):
                continue
            title = ln.lstrip("# ").strip()
            break
        text = " ".join(lines[1:6])[:300]
        items.append({"title": title or os.path.splitext(fn)[0],
                      "link": "", "source": "团队", "text": text})
    return items


def collect():
    items, errors = [], {}
    items += load_inbox()
    for name, url in SOURCES:
        try:
            got = fetch_rss(name, url)
            items += got
            if not got:
                errors[name] = "抓到了但 0 条"
        except Exception as e:
            errors[name] = "%s: %s" % (type(e).__name__, str(e)[:60])
    items = items[:CAND_CAP]
    return dedupe(items), errors


# ---------------- 判重 / 预筛 / 聚簇（全本地 0 token） ----------------

def _sim(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


def dedupe(items):
    kept = []
    for it in items:
        if all(_sim(it["title"], k["title"]) < DUP_RATIO for k in kept):
            kept.append(it)
    return kept


def prefilter(items):
    kept = []
    for it in items:
        if it.get("source") == "团队":
            kept.append(it)          # 团队素材全收
            continue
        t = it["title"]
        if any(w.lower() in t.lower() for w in AI_KEYWORDS):
            kept.append(it)
    return kept[:PREFILTER_KEEP]


def cluster(items):
    """同事件聚簇：标题相似度 ≥CLUSTER_RATIO 归一组；热度＝组内独立来源数。"""
    groups = []
    for it in items:
        placed = False
        for g in groups:
            if _sim(it["title"], g[0]["title"]) >= CLUSTER_RATIO:
                g.append(it)
                placed = True
                break
        if not placed:
            groups.append([it])
    out = []
    for g in groups:
        head = g[0]
        heat = len({x["source"] for x in g})
        out.append(dict(head, heat=heat, merged=len(g)))
    return out


# ---------------- 云端（复用 chat_page 同一 Key；每次调用计数＋熔断） ----------------

def _cloud_ask(state, prompt):
    if state.get("calls", 0) >= DAILY_CALL_CAP:
        raise BudgetExceeded("今日额度已用完（上限 %d 次调用）" % DAILY_CALL_CAP)
    from chat_page import cloud_chat   # 惰性导入（同一 .env Key，不打印明文）
    state["calls"] = state.get("calls", 0) + 1
    content, _model = cloud_chat([{"role": "user", "content": prompt}])
    return (content or "").strip()


def _parse_score(txt):
    m = re.search(r"[1-5]", (txt or "")[:8])
    return int(m.group()) if m else None


def double_score(items, state):
    scored = []
    for it in items:
        extra = ("\n内容：%s" % it["text"]) if it.get("text") else ""
        prompt = SCORE_PROMPT % (it["title"], extra)
        s1 = _parse_score(_cloud_ask(state, prompt))
        s2 = _parse_score(_cloud_ask(state, prompt))
        if s1 is None or s2 is None:
            it["drop"] = "评分没解析出整数"
            continue
        if abs(s1 - s2) >= SCORE_GAP_DROP:
            it["drop"] = "两次打分分差 %d，判不可信" % abs(s1 - s2)
            continue
        it["score"] = round((s1 + s2) / 2, 1)
        scored.append(it)
    return scored


def summarize(items, state):
    for it in items:
        extra = ("\n内容：%s" % it["text"]) if it.get("text") else ""
        try:
            it["summary"] = _cloud_ask(state, SUMMARIZE_PROMPT
                                       % (it["title"], extra))[:220]
        except BudgetExceeded:
            raise
        except Exception as e:
            it["summary"] = "（摘要生成失败：%s）" % type(e).__name__


# ---------------- 成报 ----------------

def build_report(ranked, state, errors):
    now = datetime.datetime.now()
    ymd = now.strftime("%Y%m%d")
    md_path = os.path.join(OUT_DIR, "简报_%s.md" % ymd)
    lines = ["# 每日 AI 简报 %s" % now.strftime("%Y-%m-%d"), "",
             "生成时刻 %s ｜ 入选 %d 条 ｜ 模型调用 %d 次（上限 %d）"
             % (now.strftime("%H:%M"), len(ranked), state["calls"],
                DAILY_CALL_CAP), ""]
    if errors:
        lines.append("数据源状态：" + "；".join(
            "%s %s" % (k, v) for k, v in errors.items()) + "")
        lines.append("")
    if not ranked:
        lines.append("今天没有值得报的条目（候选为空或全被筛掉）。")
    for i, it in enumerate(ranked, 1):
        lines.append("## %d. %s" % (i, it["title"]))
        lines.append("")
        lines.append("%s" % it.get("summary", ""))
        lines.append("")
        meta = "来源：%s ｜ 评分 %s ｜ 热度 %d 个独立来源" % (
            it["source"], it.get("score", "?"), it.get("heat", 1))
        if it.get("link"):
            meta += " ｜ [%s](%s)" % ("原文链接", it["link"])
        lines.append(meta)
        lines.append("")
    lines.append("（AI 摘要可能出错，以原文为准；只摘标题＋自写摘要＋链接，"
                 "不整段转载正文。）")
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return md_path


def run():
    """整条管线。返回状态 dict（绝不向调用方抛未捕获异常）。"""
    state = load_state()
    state["status"] = "running"
    save_state(state)
    try:
        items, errors = collect()
        if not items:
            state.update({"status": "empty", "generated_at":
                          datetime.datetime.now().strftime("%H:%M"),
                          "error": "候选为空（信源全败或全被判重）",
                          "top": [], "md_path": ""})
            save_state(state)
            return state
        picked = prefilter(items)
        scored = double_score(picked, state)
        scored = [x for x in scored if "score" in x]
        if scored:
            summarize(scored, state)
        ranked = cluster(scored)
        ranked.sort(key=lambda x: (-x.get("heat", 1),
                                   -float(x.get("score", 0))))
        ranked = ranked[:TOP_N]
        md_path = build_report(ranked, state, errors)
        state.update({"status": "ok" if ranked else "empty",
                      "generated_at": datetime.datetime.now().strftime("%H:%M"),
                      "error": "" if ranked else "候选全被筛掉",
                      "top": [{"title": x["title"], "source": x["source"]}
                              for x in ranked[:3]],
                      "calls_used": state["calls"], "md_path": md_path})
    except BudgetExceeded as e:
        state.update({"status": "quota", "error": str(e),
                      "generated_at": datetime.datetime.now().strftime("%H:%M")})
    except Exception as e:
        state.update({"status": "failed", "error": "%s: %s"
                      % (type(e).__name__, str(e)[:120]),
                      "generated_at": datetime.datetime.now().strftime("%H:%M")})
    save_state(state)
    return state


def collect_only():
    """无模型调用版（探针/体检用）：只采集→判重→预筛，报条数与样例。"""
    items, errors = collect()
    picked = prefilter(items)
    return {"candidates": len(items), "prefiltered": len(picked),
            "errors": errors,
            "sample": [x["title"][:40] for x in picked[:3]]}


if __name__ == "__main__":
    import io
    import sys
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                                  errors="replace")
    if "--run" in sys.argv:
        st = run()
        print("STATUS=%s calls=%s err=%s" % (st.get("status"),
                                             st.get("calls"),
                                             str(st.get("error"))[:80]))
        for t in st.get("top", []):
            print("TOP: %s（%s）" % (t["title"][:36], t["source"]))
        print("MD: %s" % st.get("md_path"))
    else:
        r = collect_only()
        print("collect_only: %s" % json.dumps(r, ensure_ascii=False))
