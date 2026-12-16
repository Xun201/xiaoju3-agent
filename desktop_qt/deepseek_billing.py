# -*- coding: utf-8 -*-
r"""DeepSeek 计费与账本（0.0.74 小鲸鱼记账批，学 MeteorNOX accounting 思路、
代码零搬运）。价目来源＝官方文档 api-docs.deepseek.com/zh-cn/quick_start/pricing/
（2026-12-16 抓取）：
  deepseek-flash（旧名 deepseek-chat 同价，官方脚注①）每百万 tokens：
    输入缓存命中 空闲 0.02 / 高峰 0.04；未命中 空闲 1 / 高峰 2；输出 空闲 4 / 高峰 8
  deepseek-v4-pro：0.15/0.30、4.5/9.0、13.5/27.0
峰谷＝北京时间周一至周五 9:00-12:00、14:00-18:00 高峰，其余空闲
  （法定节假日本地无日历表，按工作日时刻判定——偏差在回执/挂账注明）。
金额一律 1e-8 整数单元防浮点误差；今日已用＝余额观测差（下降计消费、
上升单独记充值/赠金不冲销、观测缺口>10 分钟当天记不完整）；账本保留 90 天。
零新依赖；Key 只在调用方传入、本模块绝不打印。"""
import json
import os
import threading
import time
import urllib.request
from datetime import datetime, timezone, timedelta

YUAN = 10 ** 8                      # 1 元 = 1e-8 整数单元
BALANCE_URL = "https://api.deepseek.com/user/balance"
GAP_S = 600                         # 观测缺口 >10 分钟＝不完整天
RETAIN_DAYS = 90                    # 账本保留期
PRICING_SOURCE = ("api-docs.deepseek.com/zh-cn/quick_start/pricing/"
                  "（官方文档，2026-12-16 抓取）")
_ALIASES = {"deepseek-chat": "deepseek-flash",
            "deepseek-reasoner": "deepseek-flash"}
_PEAK = ((9 * 60, 12 * 60), (14 * 60, 18 * 60))   # 高峰分钟段（北京）
_BJ = timezone(timedelta(hours=8))


def peak_of(ts=None):
    """峰谷判定：北京周一至周五 9-12/14-18=高峰，其余空闲（节假日按工作日
    近似——本地无官方节假日表，挂账注明）。"""
    ts = time.time() if ts is None else ts
    bj = datetime.fromtimestamp(ts, _BJ)
    if bj.weekday() >= 5:
        return "空闲"
    m = bj.hour * 60 + bj.minute
    for a, b in _PEAK:
        if a <= m < b:
            return "高峰"
    return "空闲"


def to_units(yuan):
    """元（str/float）→ 1e-8 整数单元。"""
    return int(round(float(yuan) * YUAN))


def yuan_str(units):
    """单元 → 人话元串（去尾零；0 → "0"）。"""
    s = "%.6f" % (units / float(YUAN))
    s = s.rstrip("0").rstrip(".")
    return s or "0"


def _pricing_for(model):
    m = _ALIASES.get(model, model)
    return {"deepseek-flash": {"hit": (0.02, 0.04), "miss": (1.0, 2.0),
                               "out": (4.0, 8.0)},
            "deepseek-v4-pro": {"hit": (0.15, 0.30), "miss": (4.5, 9.0),
                                "out": (13.5, 27.0)},
            }.get(m) or {"hit": (0.02, 0.04), "miss": (1.0, 2.0),
                         "out": (4.0, 8.0)}


def round_cost_units(usage, model, ts=None):
    """一轮云端消耗（1e-8 整数单元）。usage 无/空 → None（不算钱不显示 0）。"""
    if not isinstance(usage, dict) or not usage:
        return None
    i = 1 if peak_of(ts) == "高峰" else 0
    p = _pricing_for(model)
    hit = int(usage.get("prompt_cache_hit_tokens") or 0)
    miss = int(usage.get("prompt_cache_miss_tokens") or 0)
    if miss <= 0:
        miss = max(0, int(usage.get("prompt_tokens") or 0) - hit)
    out = int(usage.get("completion_tokens") or 0)
    u = (hit * p["hit"][i] + miss * p["miss"][i] + out * p["out"][i])
    return int(round(u * YUAN / 1e6))


def fetch_balance(key, timeout=15):
    """官方 /user/balance（Bearer）。字段按 balance_infos[0] 防御式解析
    （total/granted/topped_up/is_available——与 dsh-whale-widget 实证同款；
    官方文档该端点页 404，字段以实际返回为准，缺什么如实报）。"""
    try:
        req = urllib.request.Request(
            BALANCE_URL, headers={"Authorization": "Bearer %s" % key})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        infos = data.get("balance_infos") or []
        b0 = infos[0] if infos else {}
        if "total_balance" not in b0:
            return {"ok": False, "error": "返回里没有 total_balance 字段"}
        return {"ok": True,
                "is_available": bool(data.get("is_available")),
                "currency": b0.get("currency", "CNY"),
                "total": to_units(b0.get("total_balance") or 0),
                "granted": to_units(b0.get("granted_balance") or 0),
                "topped": to_units(b0.get("topped_up_balance") or 0)}
    except Exception as e:
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:80])}


def _bj_day_key(ts):
    return datetime.fromtimestamp(ts, _BJ).strftime("%Y-%m-%d")


class Ledger:
    """账本：billing_state.json（聚合）＋usage_rounds.jsonl（逐轮流水）。
    线程安全（worker 记轮次与定时器观测并发）。"""

    def __init__(self, directory=None):
        d = directory or os.path.join(
            os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
            "小橘3号")
        os.makedirs(d, exist_ok=True)
        self.state_path = os.path.join(d, "billing_state.json")
        self.rounds_path = os.path.join(d, "usage_rounds.jsonl")
        self._lock = threading.Lock()
        self._save_fails = 0
        global ERROR_LOG_PATH
        ERROR_LOG_PATH = os.path.join(d, "billing_errors.log")
        self._state = {"days": {}, "last_total": None, "last_ts": None,
                       "observations": []}
        loaded = None
        try:
            with open(self.state_path, encoding="utf-8") as f:
                loaded = json.load(f)
        except Exception:
            loaded = None
        if loaded is None and os.path.exists(self.state_path):
            # 0.0.75：文件在但读不出（损坏/占用）——先另存 .bak-时间戳
            # 再重置，绝不静默丢
            ERRORS["load_corrupt"] += 1
            bak = self.state_path + ".bak-损坏-" + time.strftime("%Y%m%d-%H%M%S")
            try:
                os.replace(self.state_path, bak)
                _err_log("账本损坏已另存 %s 后重置" % os.path.basename(bak))
            except Exception as e:
                _err_log("账本损坏另存失败：%s" % str(e)[:60])
        if isinstance(loaded, dict):
            self._state.update(loaded)
        self._prune()

    def _save(self):
        try:
            with open(self.state_path, "w", encoding="utf-8") as f:
                json.dump(self._state, f, ensure_ascii=False)
            self._save_fails = 0
        except Exception as e:
            # 0.0.75：写盘失败可见化——计数＋错误日志（不再静默吞）
            self._save_fails += 1
            ERRORS["save_fail"] += 1
            _err_log("billing_state.json 写盘失败第 %d 次：%s"
                     % (self._save_fails, str(e)[:60]))

    def _prune(self):
        cutoff = time.time() - RETAIN_DAYS * 86400
        self._state["observations"] = [
            o for o in self._state.get("observations", [])
            if o.get("ts", 0) >= cutoff]
        days = self._state.get("days", {})
        for k in list(days):
            if _bj_day_key(cutoff) > k:
                days.pop(k)

    def _day(self, ts):
        key = _bj_day_key(ts)
        days = self._state.setdefault("days", {})
        return days.setdefault(key, {"consumed": 0, "topup": 0,
                                     "rounds": 0, "incomplete": False})

    def record_round(self, ts, kind, model, usage, cost_units):
        """逐轮流水：cloud（带 usage/成本）或 local（无 usage 不算钱）。"""
        with self._lock:
            day = self._day(ts)
            day["rounds"] += 1
            if cost_units:
                day["consumed"] = day.get("consumed", 0) + cost_units
            row = {"ts": ts, "bj_day": _bj_day_key(ts), "kind": kind,
                   "model": model, "cost_units": cost_units or 0,
                   "usage": usage if isinstance(usage, dict) else None}
            try:
                with open(self.rounds_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
            except Exception as e:
                ERRORS["rounds_fail"] += 1
                _err_log("usage_rounds.jsonl 追加失败第 %d 次：%s"
                         % (ERRORS["rounds_fail"], str(e)[:60]))
            self._save()

    def observe_balance(self, total_units, ts=None):
        """余额观测：下降计消费、上升记充值/赠金不冲销、缺口>10 分钟
        记当天不完整。返回事件 dict 供上层提醒。"""
        with self._lock:
            now = time.time() if ts is None else ts
            day = self._day(now)
            ev = {"event": "none", "delta": 0, "incomplete":
                  bool(day.get("incomplete"))}
            last = self._state.get("last_total")
            last_ts = self._state.get("last_ts")
            if last is not None:
                if total_units < last:
                    d = last - total_units
                    day["consumed"] = day.get("consumed", 0) + d
                    ev.update(event="consume", delta=d)
                elif total_units > last:
                    d = total_units - last
                    day["topup"] = day.get("topup", 0) + d
                    ev.update(event="topup", delta=d)
            if last_ts is not None and now - last_ts > GAP_S:
                day["incomplete"] = True
                ev["incomplete"] = True
            self._state["last_total"] = total_units
            self._state["last_ts"] = now
            self._state.setdefault("observations", []).append(
                {"ts": now, "total": total_units})
            self._prune()
            self._save()
            return ev

    def today(self, ts=None):
        day = self._day(time.time() if ts is None else ts)
        return {"consumed": day.get("consumed", 0),
                "topup": day.get("topup", 0),
                "rounds": day.get("rounds", 0),
                "incomplete": bool(day.get("incomplete"))}

    def rounds_today(self, ts=None):
        key = _bj_day_key(time.time() if ts is None else ts)
        n = 0
        try:
            with open(self.rounds_path, encoding="utf-8") as f:
                for ln in f:
                    if '"bj_day": "%s"' % key in ln:
                        n += 1
        except Exception:
            pass
        return n


_LEDGER = None
_LEDGER_LOCK = threading.Lock()
LAST_CLOUD_USAGE = {}
# 0.0.75：写盘失败可见化（老板拍板修 2 条 medium——不再静默吞）
ERRORS = {"save_fail": 0, "rounds_fail": 0, "load_corrupt": 0,
          "write_fail": 0}
ERROR_LOG_PATH = None   # 默认＝账本目录\billing_errors.log；探针可改


def _err_log(msg):
    """错误日志：只写时间＋原因（无 Key/无对话内容/无堆栈敏感值）。"""
    global ERROR_LOG_PATH
    try:
        p = ERROR_LOG_PATH
        if not p:
            d = os.path.join(
                os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                "小橘3号")
            os.makedirs(d, exist_ok=True)
            p = os.path.join(d, "billing_errors.log")
        with open(p, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + " | " + msg + "\n")
    except Exception:
        pass


def note_write_failure(msg):
    """对外口径：任何计费写失败都计数＋落错误日志（不静默）。"""
    ERRORS["write_fail"] += 1
    _err_log("write_fail#%d %s" % (ERRORS["write_fail"], str(msg)[:80]))


def ledger(directory=None):
    """进程内单例账本（探针可传 directory 隔离到临时目录）。"""
    global _LEDGER
    with _LEDGER_LOCK:
        if _LEDGER is None:
            _LEDGER = Ledger(directory)
        return _LEDGER


def set_ledger_directory(d):
    global _LEDGER
    with _LEDGER_LOCK:
        _LEDGER = Ledger(d)


def warn_checks(cfg, total_units, today_consumed_units):
    """余额预警＋今日预算判定：未启用/未设阈值 → 不打扰（返回空）。"""
    if not isinstance(cfg, dict) or not cfg.get("enabled"):
        return []
    out = []
    th = cfg.get("balance_yuan")
    if th and float(th) > 0 and total_units is not None \
            and total_units < to_units(float(th)):
        out.append("余额低于 %s 元，记得充值" % th)
    bg = cfg.get("budget_yuan")
    if bg and float(bg) > 0 and today_consumed_units is not None \
            and today_consumed_units > to_units(float(bg)):
        out.append("今日已用超预算（%s 元）" % bg)
    return out
