# -*- coding: utf-8 -*-
"""一句话自动派发·规则层（批58，方案 C-A；老板 2026-11-08 拍板）。

职责：把老板的一句自然语言翻译成结构化任务（cap+payload），交
mesh_scheduler.submit 正常仲裁派发——**设备选择/重派/死信本就自动**，
本层只补「老板的话 → 任务」这块缺失。

边界（诚实原则）：
- 规则打不中 → 如实回「这句我还没学会」+ 现在会什么，**绝不装懂乱派**；
- 「每天/每周」等循环任务 v1 不接（调度器暂无循环语义），如实回未学会；
- GPIO v1 不接（针脚语义需老板逐个教，避免瞎猜拉错电平）。

方案 B（本地小模型兜底解析）为后续增强，接口不变：parse_intent 换实现即可。
"""

import re
import time


def _mk_task(cap, payload, desc, deadline=None):
    """[批61] deadline 透传：timer.cron 的等待时长必须覆盖到点时刻，
    否则 PC 侧默认 300s 判超时死信重派（重复推送）。"""
    t = {"cap": cap, "payload": payload, "desc": desc}
    if deadline is not None:
        t["deadline"] = int(deadline)
    return t


# sensor.poll 一族：体温/负载/内存同源（l0_agent 一次返回三样），desc 取命中意图
_SENSOR_KEYS = [
    (re.compile(r"温度|几度|热不热|冷不热|冷不冷|体温|多少度"), "查香橙派体温/负载/内存"),
    (re.compile(r"负载|卡不卡|忙不忙|压力大|压力如何|状态怎么样"), "查香橙派负载/体温/内存"),
    (re.compile(r"内存|还剩多少空间|磁盘|存储"), "查香橙派内存/磁盘/负载"),
]

# 「提醒我/叫我 …」→ timer.cron（PC 算好 cron_ts，L0 到点执行）
_REMIND_KEYS = re.compile(r"提醒我|叫我|记得|到点喊我")

# 「通知/推送…」→ notify.push
_NOTIFY_KEYS = re.compile(r"推送|通知|发消息|捎话|带话")


def _parse_relative_seconds(text):
    """相对时间：X分钟/X小时/X分X秒 → 秒数；无命中返回 None。"""
    total = 0
    hit = False
    m = re.search(r"(\d+)\s*个?\s*半?\s*小时", text)
    if m:
        total += int(m.group(1)) * 3600
        if "半" in m.group(0) or text[m.end():m.end() + 1] == "半":
            total += 1800   # 「2个半小时」/「2小时半」→ 整点+半
        hit = True
    m = re.search(r"(\d+)\s*个?\s*分钟", text)
    if m:
        total += int(m.group(1)) * 60
        hit = True
    m = re.search(r"(\d+)\s*个?\s*秒钟?", text)
    if m:
        total += int(m.group(1))
        hit = True
    if not hit:
        m = re.search(r"半\s*个?\s*小时", text)
        if m:
            total += 1800
            hit = True
    return total if hit else None


def _parse_absolute_epoch(text, now=None):
    """绝对时间：今天/明天/早上/下午/晚上 + X点[半/X分] → epoch 秒。

    规则：下午/晚上 且钟点数 <12 → +12h；无日期词默认今天，若已过则推明天。"""
    now = now or time.time()
    m = re.search(
        r"(?:明天|明早|明晚|后天|今天|今晚|今早)?"
        r"(?:早上|上午|中午|下午|傍晚|晚上|夜里)?"
        r"(\d{1,2})\s*[点:：]\s*(?:(\d{1,2})\s*分?|(半))?",
        text)
    if not m:
        return None
    hour = int(m.group(1))
    if hour > 23:
        return None
    minute = 0
    if m.group(2):
        minute = int(m.group(2))
    elif m.group(3):
        minute = 30
    seg = m.group(0)
    if re.search(r"下午|傍晚|晚上|夜里|下午|晚", seg) and hour < 12:
        hour += 12
    # 日期
    lt = time.localtime(now)
    import calendar
    day_offset = 0
    if re.search(r"后天", seg) or re.search(r"后天", text):
        day_offset = 2
    elif re.search(r"明天|明早|明晚", seg) or re.search(r"明天|明早|明晚", text):
        day_offset = 1
    # 今天已过 → 顺延一天（含「下午3点」在上午说的场景）
    target = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + day_offset,
                          hour, minute, 0, 0, 0, -1))
    if target <= now and day_offset == 0:
        target = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + 1,
                              hour, minute, 0, 0, 0, -1))
    if target <= now:
        return None
    return int(target)


def _strip_remind_prefix(text):
    """去掉「提醒我/叫我」引导词，取正文做提醒内容。"""
    body = _REMIND_KEYS.sub("", text, count=1)
    body = re.sub(r"^\s*[，,。.：:、\s]+", "", body)
    return body.strip() or "（老板没说要提醒啥）"


def parse_intent(text):
    """一句话 → (tasks, reply)。

    tasks: [{cap, payload, desc}]（0 条=未接住）；reply: 给老板的人话回执。"""
    text = (text or "").strip()
    if not text:
        return [], "空指令——跟小橘说句话，比如「看下屋里温度」或「30分钟后提醒我喝水」。"

    # 循环任务：v1 如实不接
    if re.search(r"每天|每周|每月|每隔|定时.{0,4}循环| recurring", text):
        return [], "循环任务（每天/每周…）我还没学会，先记下了——等调度器支持循环语义就接。"

    # ① 提醒（相对/绝对时间）
    if _REMIND_KEYS.search(text):
        body = _strip_remind_prefix(text)
        rel = _parse_relative_seconds(text)
        if rel:
            body = re.sub(r"(?:\d+\s*个?\s*半?\s*小时半?|\d+\s*个?\s*分钟"
                          r"|\d+\s*个?\s*秒钟?|半个?小时)(?:之?后|以后)?", "", body)
            body = body.strip(" ，,。.：:、") or "（老板没说要提醒啥）"
            # [批61] deadline 必须覆盖等待时长——默认 300s 会让 10 分钟
            # 提醒在 PC 侧被判超时死信重派（重复推送）。+120s 执行余量。
            return [_mk_task("timer.cron",
                             {"cron_ts": int(time.time() + rel), "text": body},
                             "%s 后提醒：%s" % (_fmt_dur(rel), body),
                             deadline=rel + 120)], \
                   "收到，%s 后提醒你：%s" % (_fmt_dur(rel), body)
        epoch = _parse_absolute_epoch(text)
        if epoch:
            body = re.sub(r"(?:今天|明天|明早|明晚|后天|今晚|今早)?"
                          r"(?:早上|上午|中午|下午|傍晚|晚上|夜里)?"
                          r"\d{1,2}\s*[点:：]\s*(?:\d{1,2}\s*分?|半)?(?:之?后|以后)?",
                          "", body)
            body = body.strip(" ，,。.：:、") or "（老板没说要提醒啥）"
            lt = time.localtime(epoch)
            hhmm = "%02d:%02d" % (lt.tm_hour, lt.tm_min)
            when = "明天" if epoch - (time.time()) > 12 * 3600 else ""
            return [_mk_task("timer.cron",
                             {"cron_ts": epoch, "text": body},
                             "%s %s 提醒：%s" % (when, hhmm, body),
                             deadline=max(60, int(epoch - time.time()) + 120))], \
                   "收到，%s%s 提醒你：%s" % (when, hhmm, body)
        return [], "想提醒你，但没看懂时间——试「30分钟后提醒我…」或「明天8点提醒我…」。"

    # ② 传感器一族（一次 poll 全回）
    for rx, desc in _SENSOR_KEYS:
        if rx.search(text):
            return [_mk_task("sensor.poll", {}, desc)], \
                   "收到，这就去查香橙派——%s，结果马上回报。" % desc

    # ③ 推送/通知
    if _NOTIFY_KEYS.search(text):
        body = re.sub(_NOTIFY_KEYS, "", text, count=1)
        body = re.sub(r"^(给|向|跟|对|帮我|帮我)\s*", "", body.strip())
        body = re.sub(r"^[，,。.：:、\s]+", "", body)
        body = body or "(空消息)"
        return [_mk_task("notify.push", {"text": body}, "推送消息：%s" % body)], \
               "收到，推送内容：「%s」" % body

    # ④ 未接住：如实交代 + 现在会什么
    return [], ("这句我还没学会（不装懂乱派）。现在会："
                "「看下温度/负载/内存」、「30分钟后提醒我喝水」、"
                "「明天8点提醒我开会」、「推送：晚饭好了」。"
                "教我会新活或等小模型上线后随便说。")


def _fmt_dur(sec):
    sec = int(sec)
    if sec % 3600 == 0 and sec >= 3600:
        return "%d 小时" % (sec // 3600)
    if sec >= 60:
        m, s = divmod(sec, 60)
        return "%d 分 %d 秒" % (m, s) if s else "%d 分钟" % m
    return "%d 秒" % sec
