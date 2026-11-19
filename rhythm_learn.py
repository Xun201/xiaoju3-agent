# -*- coding: utf-8 -*-
"""作息学习（2026-11-19 批176 主线二）。

老板口径：现在的抗打扰靠写死的规则，不靠观察。本模块从**本机已有的事件时间戳**
里学出主人的作息，供主动关怀决定「此刻该不该打扰」。

红线：
  · 完全本地计算，零云端 API、零新依赖（纯标准库）
  · 只读时间戳，不读正文、不记内容（隐私）
  · 学不出来/数据太少 → 保守回落「不主动打扰」，绝不瞎猜

产出：agent_state/rhythm_profile.json（可人读，老板能直接打开看）
"""
import json
import os
import time

PROFILE_FILE = "rhythm_profile.json"
MIN_DAYS = 3            # 少于此天数不学（不足以下结论）
SLEEP_RATIO = 0.15      # 某小时事件量 < 该小时峰值×0.15 → 视为"静默/睡眠"
QUIET_MAX_EVENTS = 2    # 该小时总事件数低于此 → 直接算静默

# 老板 2026-11-19 明确令：「23:00-8:00 别发东西」——这是硬规则，优先于学到的画像。
# 可用 env XIAOJU3_QUIET_HOURS="23-8" 调整（跨零点区间写法：起-止）。
QUIET_WINDOW_ENV = "XIAOJU3_QUIET_HOURS"
DEFAULT_QUIET_WINDOW = "23-8"


def parse_quiet_window(spec):
    """把 "23-8" 解析成 (起, 止)。非法/缺失 → 回落默认。"""
    text = (spec or DEFAULT_QUIET_WINDOW).strip()
    try:
        a, b = text.split("-")
        start, end = int(a), int(b)
        if not (0 <= start <= 23 and 0 <= end <= 23):
            raise ValueError
        return start, end
    except Exception:
        a, b = DEFAULT_QUIET_WINDOW.split("-")
        return int(a), int(b)


def in_quiet_window(hour=None, spec=None):
    """是否落在老板规定的硬静默时段（可跨零点）。"""
    hour = time.localtime().tm_hour if hour is None else int(hour)
    spec = spec if spec is not None else os.environ.get(QUIET_WINDOW_ENV)
    start, end = parse_quiet_window(spec)
    if start == end:
        return False
    if start < end:
        return start <= hour < end
    return hour >= start or hour < end     # 跨零点：23 点起，8 点止


def _profile_path(state_dir=None):
    if state_dir:
        base = state_dir
    else:
        try:
            import xiaoju3
            base = xiaoju3.AGENT_STATE_DIR
        except Exception:
            base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent_state")
    return os.path.join(base, PROFILE_FILE)


def read_hour_counts(events_path, days=None, now=None):
    """从 JSONL 事件库数出「每小时事件数」。

    返回 (hour_counts[24], day_set)。只取 timestamp，不碰正文。
    """
    now = now or time.time()
    cutoff = (now - days * 86400) if days else None
    counts = [0] * 24
    day_set = set()
    if not os.path.exists(events_path):
        return counts, day_set
    with open(events_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            ts = str(ev.get("timestamp") or "")
            if len(ts) < 13 or ts[4] != "-":
                continue
            try:
                hour = int(ts[11:13])
                epoch = time.mktime(time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S"))
            except Exception:
                continue
            if cutoff and epoch < cutoff:
                continue
            if 0 <= hour <= 23:
                counts[hour] += 1
                day_set.add(ts[:10])
    return counts, day_set


def build_profile(hour_counts, day_count, source="agent_events.jsonl"):
    """把小时计数变成作息画像（纯函数，便于测试）。

    输出结构：
        {"ok": bool, "days": n, "per_day": [每小时日均事件数 ×24],
         "quiet_hours": [...], "active_hours": [...], "reason": str}
    """
    total = sum(hour_counts)
    if day_count < MIN_DAYS or total <= 0:
        return {"ok": False, "days": day_count, "per_day": [0] * 24,
                "quiet_hours": [], "active_hours": [],
                "reason": "样本不足（%d 天 / %d 条），保守回落不打扰" % (day_count, total),
                "source": source}

    per_day = [round(c / float(day_count), 2) for c in hour_counts]
    peak = max(per_day) or 1.0
    quiet, active = [], []
    for h, v in enumerate(per_day):
        if v <= QUIET_MAX_EVENTS or v < peak * SLEEP_RATIO:
            quiet.append(h)
        else:
            active.append(h)
    return {"ok": True, "days": day_count, "per_day": per_day,
            "quiet_hours": quiet, "active_hours": active,
            "reason": "从 %d 天 %d 条事件学到：静默 %d 小时、活跃 %d 小时"
                      % (day_count, total, len(quiet), len(active)),
            "source": source}


def learn(events_path=None, days=14, now=None):
    """跑一次学习并返回画像（不落盘）。"""
    if events_path is None:
        root = os.path.dirname(os.path.abspath(__file__))
        events_path = os.path.join(root, "_dev", "agent_events.jsonl")
    counts, day_set = read_hour_counts(events_path, days=days, now=now)
    return build_profile(counts, len(day_set), source=os.path.basename(events_path))


def save_profile(profile, state_dir=None):
    p = _profile_path(state_dir)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(profile, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)
    return p


def load_profile(state_dir=None):
    p = _profile_path(state_dir)
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def should_interrupt(profile, hour=None):
    """此刻该不该主动打扰？返回 (bool, 人话原因)。

    判定顺序（老板令优先于学习结果）：
      ① 硬静默时段（默认 23:00–8:00，老板 2026-11-19 亲令）→ 一律不打扰
      ② 没有画像 / 画像无效 → 保守不打扰
      ③ 学到该小时是静默 → 不打扰
      ④ 其余 → 允许
    """
    hour = time.localtime().tm_hour if hour is None else int(hour)
    if in_quiet_window(hour):
        start, end = parse_quiet_window(os.environ.get(QUIET_WINDOW_ENV))
        return False, "%d 点在你定的静默时段（%02d:00–%02d:00），不发东西" % (hour, start, end)
    if not profile or not profile.get("ok"):
        return False, "还没学到你的作息，先不打扰你"
    if hour in (profile.get("quiet_hours") or []):
        return False, "%d 点这个时间你一般在休息或不在电脑前" % hour
    return True, "%d 点是你平时在的时候" % hour


if __name__ == "__main__":
    import sys
    prof = learn()
    print(json.dumps(prof, ensure_ascii=False, indent=2)[:1200])
    if "--save" in sys.argv:
        print("已落盘:", save_profile(prof))
