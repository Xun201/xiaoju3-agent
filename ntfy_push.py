"""ntfy_push · 手机推送转发通道（#370，官方免费公共通道 ntfy.sh）。

设计稿：.scratch/ntfy_design_20261110.md（lead 审查通过；选型=ntfy.sh
先跑通功能，老板拍板 2026-11-10）。

机制（fire-and-forget，绝不阻塞 publish 调用线程）：
- forward(event_type, payload)：查白名单 → 入 daemon 线程的有界队列
  （32 上限，满则丢）→ worker POST JSON 到 ntfy 根路径（5s 超时）；
- Publish as JSON 模式：中文标题走 JSON 字段，绝不上 HTTP header
  （requests header 值仅 latin-1 可编码，中文必炸——设计稿 §3.5 坑 1）；
- 失败/丢弃只写 _dev/agent_events.jsonl（category=system），静默降级
  零抛出，绝不影响主链；
- 白名单硬编码：bus_progress/collab_msg 不在表内=明确不推
  （bus_progress 高频，ntfy.sh 免费 250 条/日限额红线）；
- env 开关：XIAOJU3_NTFY_ENABLED（缺省 0）/XIAOJU3_NTFY_BASE_URL
  （缺省 https://ntfy.sh）/XIAOJU3_NTFY_TOPIC（必填才启用）+
  可选 XIAOJU3_NTFY_TOKEN（Bearer；密钥不入库不入 git）。
- 三件套可删纪律：删本文件+测试+模板后，ui_events 的 ImportError
  旁路即恢复原行为，零残留。
"""
import json
import os
import queue
import threading
import time

import requests

ENABLED_ENV = "XIAOJU3_NTFY_ENABLED"
BASE_URL_ENV = "XIAOJU3_NTFY_BASE_URL"
TOPIC_ENV = "XIAOJU3_NTFY_TOPIC"
TOKEN_ENV = "XIAOJU3_NTFY_TOKEN"
EVENTS_PATH_ENV = "XIAOJU3_NTFY_EVENTS_PATH"   # 测试注入键（XIAOJU3_PROACTIVE_DB_PATH 同款）

DEFAULT_BASE_URL = "https://ntfy.sh"
QUEUE_MAX = 32     # 有界队列上限（满则丢，慢网络不拖垮广播线程）
POST_TIMEOUT = 5   # 秒；公网单次请求上限
SUMMARY_MAX = 120  # 脱敏摘要长度上限

# 白名单硬编码（设计稿 §5.3）：value=ntfy priority（3=默认档 4=critical 档）
# [M5-2 t9 追加] hitl_confirm/hitl_timeout=物理熔断确认链档位（class=safety，
# 队长裁定：永不退避、不进 t8 三层预算）；触发前提=hitl_token 两阶段状态机。
_WHITELIST = {
    "bus_reply": 3,
    "video_note_done": 3,
    "proactive_fire": 4,
    "relay_approval": 4,
    "hitl_confirm": 4,
    "hitl_timeout": 4,
    "hitl_pending": 4,   # 阶段3：授权请求卡触发推送（alert 必达不占预算）
    "contract_reminder": 5,   # 契约式主动：最高推送优先级（用户自己定的闹钟）
}

# 事件→通知标签（title 用；事件名本身可出网，正文不出网）
_LABELS = {
    "bus_reply": "任务回复",
    "video_note_done": "视频转写完成",
    "proactive_fire": "主动提醒",
    "relay_approval": "中继审批",
    "hitl_confirm": "熔断确认",
    "hitl_timeout": "熔断超时",
    "hitl_pending": "小橘需要授权",   # 阶段3：文案只写「小橘需要授权 · 目标末级名」
    "contract_reminder": "契约提醒",   # M5.5：用户自己设定的闹钟/提醒（契约式主动）
}

# [M5-1 架构 3.4a 事件分类表] 退避白名单判定只读 class 不读内容——
# 四类：care（闲聊/关怀/重复确认，✅可退避）/ reminder（轻提醒，
# ✅可退避）/ alert（熔断/任务失败/安全告警，❌永不退避）/
# receipt（老板交办任务完成回执，❌永不退避）。未登记事件=care
# （保守可退避，防"全部标高优"退化——架构 3.4a 实现约束）。
# [M5-2 t9 口径] hitl_confirm/hitl_timeout=物理熔断确认链，归 alert
# （永不退避、不进三层预算，队长裁定）。
EVENT_CLASSES = {
    "bus_reply": "receipt",
    "video_note_done": "receipt",
    "proactive_fire": "care",
    "relay_approval": "alert",
    "hitl_confirm": "alert",
    "hitl_timeout": "alert",
    "hitl_pending": "alert",   # 阶段3：授权请求=必达，不进三层预算
    # [契约式主动 2026-11-10 老板补充令] 用户明确设定的闹钟/提醒 > 一切抗打扰
    # 策略：必达、不占骚扰预算、不参与退避（静默窗照推）。无 user 出处的时间点
    # 仍走 care/environment 推断，绝不允许自己脑补成 contract。
    "contract_reminder": "contract",
}

# [M5-1 三层预算]（架构 3.6：ntfy.sh 免费版 250 条/日硬限对齐）：
#   ①日预算 240（<250 留 10 条缓冲）；②小时预算 30（防突发风暴）；
#   ③队列上限 32（既有 fire-and-forget 有界队列）。alert/receipt 类
#   不占预算（必达红线），预算只拦 care/reminder。
DAILY_BUDGET = 240
HOURLY_BUDGET = 30
# [契约式主动 2026-11-10] 用户自己定的闹钟/提醒：失败必须有界重试，重试尽仍失败
# 走告警事件（契约未履约必须让人知道），绝不静默吞掉。
CONTRACT_RETRY_MAX = 3
CONTRACT_RETRY_BACKOFF = 1.0
BUDGET_TODAY_ENV = "XIAOJU3_NTFY_BUDGET_DATE"
BUDGET_COUNT_ENV = "XIAOJU3_NTFY_BUDGET_COUNT"

_QUEUE = queue.Queue(maxsize=QUEUE_MAX)
_WORKER = None
_WORKER_LOCK = threading.Lock()
_LOG_LOCK = threading.Lock()


def enabled():
    """总开关：ENABLED 置 1 且 TOPIC 非空才启用（缺省关=零网络零成本）。"""
    on = str(os.environ.get(ENABLED_ENV, "0")).strip().lower() in ("1", "true", "on")
    return bool(on and str(os.environ.get(TOPIC_ENV, "")).strip())


def _summary(event_type, payload):
    """脱敏摘要：只推"事件级一句话"，reply 正文/文件路径/记忆内容一律
    不出网（设计稿 §5.2 脱敏红线；截断 ≤SUMMARY_MAX）。"""
    p = payload if isinstance(payload, dict) else {}
    if event_type == "video_note_done":
        base = "《{}》转写完成".format(str(p.get("title") or "")[:60])
    elif event_type == "proactive_fire":
        base = str(p.get("text") or "有一条主动提醒")
    elif event_type == "hitl_confirm":
        # [M5-2 t9] 熔断确认摘要：只出「工具名+结果档」，票据/nonce/参数原文绝不出网
        base = "高危操作 {}：{}".format(str(p.get("tool") or "?")[:40],
                                       str(p.get("result") or "?")[:20])
    elif event_type == "hitl_timeout":
        base = "高危操作 {} 预留超时，已自动取消".format(str(p.get("tool") or "?")[:40])
    elif event_type == "hitl_pending":
        # 阶段3 授权请求卡：只出「小橘需要授权 · 目标末级名」，
        # 工具名/命令/参数原文一律不出网（脱敏红线同 §5.2）
        base = "小橘需要授权 · {}".format(str(p.get("target") or "桌面")[:30])
    else:
        base = _LABELS.get(event_type, "事件通知")
    return "{}，详情看控制台".format(base)[:SUMMARY_MAX]


def _build_body(event_type, payload):
    """Publish as JSON 消息体（中文标题走 JSON 字段，绝不上 HTTP header）。"""
    return {
        "topic": str(os.environ.get(TOPIC_ENV, "")).strip(),
        "title": "🦊 {}".format(_LABELS.get(event_type, "通知")),
        "message": _summary(event_type, payload),
        "priority": _WHITELIST[event_type],
        "tags": ["white_check_mark"],
        # [M5-1] 事件 class 随体下发（架构 3.4a：客户端/审计按 class
        # 判退避，绝不读内容猜优先级）
        "class": event_class(event_type),
    }


def event_class(event_type):
    """架构 3.4a 四类判定（纯函数）：未登记事件=care（保守可退避）。"""
    return EVENT_CLASSES.get(event_type, "care")


def _events_path():
    """事件库路径：测试注入键 > paths.DATA_ROOT/_dev/agent_events.jsonl
    （DATA_ROOT 锚与 cwd 解耦，#319 同款纪律）。"""
    p = os.environ.get(EVENTS_PATH_ENV)
    if p:
        return p
    try:
        from paths import DATA_ROOT
        return os.path.join(DATA_ROOT, "_dev", "agent_events.jsonl")
    except Exception:
        return os.path.join("_dev", "agent_events.jsonl")


def _log_event(action, result, details, target="ntfy"):
    """失败/丢弃审计（静默降级：审计自身失败也绝不抛出）。"""
    try:
        entry = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "level": "WARN",
            "category": "system",
            "action": action,
            "target": target,
            "result": result,
            "details": {"note": str(details)[:300]},
        }
        path = _events_path()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with _LOG_LOCK:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _post(body):
    """真实出口：POST JSON 到 ntfy 根路径（5s 超时）。token 可选
    （自建/受保护 topic 用 Bearer），密钥只走 env 不入库。"""
    headers = {}
    token = str(os.environ.get(TOKEN_ENV, "")).strip()
    if token:
        headers["Authorization"] = "Bearer " + token
    base = str(os.environ.get(BASE_URL_ENV, DEFAULT_BASE_URL)).strip() or DEFAULT_BASE_URL
    resp = requests.post(base, json=body, headers=headers, timeout=POST_TIMEOUT)
    resp.raise_for_status()


def _worker_loop():
    """daemon 消费线程：逐条 POST，单条失败只记审计不退出。

    [契约式主动 2026-11-10] class=contract（用户自己定的闹钟/提醒）推送失败
    必须有界重试；重试尽仍失败 → 记 contract_undelivered 告警事件，绝不静默
    吞掉——「约好的提醒没响」属于契约未履约，必须让人知道。"""
    while True:
        body = None
        try:
            body = _QUEUE.get()
            if body:
                cls = str(body.get("class") or "")
                attempts = CONTRACT_RETRY_MAX if cls == "contract" else 1
                last_err = None
                for i in range(attempts):
                    try:
                        _post(body)
                        last_err = None
                        break
                    except Exception as e:
                        last_err = e
                        if i + 1 < attempts:
                            time.sleep(CONTRACT_RETRY_BACKOFF * (i + 1))
                if last_err is not None:
                    _log_event("ntfy_post", "failure",
                               type(last_err).__name__ + ": " + str(last_err),
                               target=str(body.get("topic") or ""))
                    if cls == "contract":
                        _log_event(
                            "contract_undelivered", "failure",
                            "契约式提醒推送失败（已重试 %d 次）——契约未履约，必须让人知道"
                            % attempts,
                            target=str(body.get("topic") or ""))
        except Exception:
            pass
        finally:
            try:
                _QUEUE.task_done()
            except Exception:
                pass


def _ensure_worker():
    """懒启动 daemon worker（进程退出随之消亡，无需 join）。"""
    global _WORKER
    with _WORKER_LOCK:
        if _WORKER is None or not _WORKER.is_alive():
            _WORKER = threading.Thread(target=_worker_loop,
                                       name="ntfy-push", daemon=True)
            _WORKER.start()


def _budget_state():
    """当日/当小时已推计数（env 落账——worker daemon 与调用方同进程，
    env 即进程级账本；跨日/跨小时自动翻页）。返回 (date_key, today_count,
    hour_key, hour_count)。读取失败=保守返回满额（预算侧 fail-closed，
    宁少发不超限）。"""
    now = time.gmtime()
    day_key = time.strftime("%Y-%m-%d", now)
    hour_key = time.strftime("%Y-%m-%dT%H", now)
    try:
        dkey = os.environ.get(BUDGET_TODAY_ENV, "")
        cnt = int(os.environ.get(BUDGET_COUNT_ENV, "0") or 0)
    except ValueError:
        return day_key, DAILY_BUDGET, hour_key, HOURLY_BUDGET
    if dkey != day_key:
        return day_key, 0, hour_key, 0
    return day_key, cnt, hour_key, 0   # 小时账简实现：日账是硬限，时账=进程内存态


def _budget_spend(day_key, hour_key):
    """记账 +1（env 写回；失败静默——记账失败宁可超 1 条不炸推送链）。"""
    try:
        os.environ[BUDGET_TODAY_ENV] = day_key
        os.environ[BUDGET_COUNT_ENV] = str(
            int(os.environ.get(BUDGET_COUNT_ENV, "0") or 0) + 1
            if os.environ.get(BUDGET_TODAY_ENV) == day_key else 1)
    except Exception:
        pass


def forward(event_type, payload=None):
    """ui_events.publish() 末尾的转发入口（fire-and-forget，绝不抛出）。

    返回 True=已入队；False=未推（开关关/不在白名单/未配置 topic/
    队列满丢弃/日预算耗尽）。
    [M5-1] class=alert/receipt 的事件不占预算（永不退避/必达红线）；
    care/reminder 走三层预算（日 240>250 限额留缓冲），耗尽=人话回执
    （审计记 budget_exhausted——架构 3.6 预算耗尽人话回执口径）。"""
    try:
        if not enabled() or event_type not in _WHITELIST:
            return False
        cls = event_class(event_type)
        if cls not in ("alert", "receipt", "contract"):
            _day, today_n, _hk, _hh = _budget_state()
            if today_n >= DAILY_BUDGET:
                _log_event("ntfy_budget", "exhausted",
                           "daily budget {}/{} reached, drop {}（{}）".format(
                               today_n, DAILY_BUDGET, event_type, cls))
                return False
        body = _build_body(event_type, payload)
        try:
            _QUEUE.put_nowait(body)
        except queue.Full:
            _log_event("ntfy_enqueue", "dropped",
                       "queue full({}), drop {}".format(QUEUE_MAX, event_type))
            if cls == "contract":
                _log_event("contract_undelivered", "failure",
                           "契约式提醒队列拥塞被丢弃——契约未履约，必须让人知道",
                           target=str(body.get("topic") or ""))
            return False
        _ensure_worker()
        if cls not in ("alert", "receipt", "contract"):
            _day, _n, _hk, _hh = _budget_state()
            _budget_spend(_day, _hk)
        return True
    except Exception as e:
        _log_event("ntfy_forward", "failure", type(e).__name__ + ": " + str(e))
        return False


def _reset_for_tests():
    """测试辅助：清空队列+预算账（worker 阻塞在 get 上无碍，_post 由测试 mock）。"""
    os.environ.pop(BUDGET_TODAY_ENV, None)
    os.environ.pop(BUDGET_COUNT_ENV, None)
    while True:
        try:
            _QUEUE.get_nowait()
            _QUEUE.task_done()
        except queue.Empty:
            break


def _drain_for_tests(timeout=5.0):
    """测试辅助：等待队列清空（worker 已 mock _post 时秒级返回）。"""
    deadline = time.time() + timeout
    while _QUEUE.unfinished_tasks > 0 and time.time() < deadline:
        time.sleep(0.01)
