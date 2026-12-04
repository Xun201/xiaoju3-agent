"""契约式主动（被动式主动）锚 + R2-1 中继豁免反后门锚（2026-11-10）。

老板补充令：用户自己设定的闹钟/提醒属于「契约式主动」，优先级最高——必达、
不占 AI 骚扰预算、不受静默窗限制；失败必须有界重试，重试尽仍失败走告警事件，
绝不静默吞掉。

老板追加令（同日）：R2-1 的中继豁免必须只认合法 HMAC 中继签名链，伪造中继
头不能绕过本机令牌门（否则是后门）。本文件第二条锚锁死这一点。
"""

import json
import os
import time
from unittest import mock

import pytest

import ntfy_push


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv(ntfy_push.ENABLED_ENV, "1")
    monkeypatch.setenv(ntfy_push.TOPIC_ENV, "topic-test")
    monkeypatch.delenv(ntfy_push.BUDGET_TODAY_ENV, raising=False)
    monkeypatch.delenv(ntfy_push.BUDGET_COUNT_ENV, raising=False)
    ntfy_push._reset_for_tests()
    yield
    ntfy_push._reset_for_tests()


# ---------------------------------------------------------------- 契约式主动

def test_contract_class_registered():
    """契约式主动必须是独立 class=contract，不能混进 care/reminder。"""
    assert ntfy_push.event_class("contract_reminder") == "contract"
    assert ntfy_push.event_class("contract_reminder") not in ("care", "reminder")


def test_contract_bypasses_daily_budget(monkeypatch):
    """预算耗尽时：care 被拦，contract 必达（不占 AI 骚扰预算）。"""
    with mock.patch.object(ntfy_push, "_post"), \
            mock.patch.object(ntfy_push, "_ensure_worker"):
        # 把当日预算打到上限
        monkeypatch.setenv(ntfy_push.BUDGET_TODAY_ENV,
                           time.strftime("%Y-%m-%d", time.gmtime()))
        monkeypatch.setenv(ntfy_push.BUDGET_COUNT_ENV,
                           str(ntfy_push.DAILY_BUDGET))
        assert ntfy_push.forward("proactive_fire", {"text": "闲聊"}) is False, \
            "care 类预算耗尽必须被拦"
        assert ntfy_push.forward("contract_reminder", {"text": "8 点提醒喝水"}) is True, \
            "契约式主动不受预算限制，必须必达"


def test_contract_retry_then_alert(monkeypatch):
    """推送失败必有界重试；重试尽仍失败要记 contract_undelivered 告警事件。"""
    calls = []
    events = []

    def boom(body):
        calls.append(1)
        raise RuntimeError("network down")

    monkeypatch.setattr(ntfy_push, "_post", boom)
    monkeypatch.setattr(ntfy_push, "_log_event",
                        lambda *a, **k: events.append((a, k)))
    monkeypatch.setattr(ntfy_push, "CONTRACT_RETRY_BACKOFF", 0)
    ntfy_push.forward("contract_reminder", {"text": "考试提醒"})
    deadline = time.time() + 5
    while ntfy_push._QUEUE.unfinished_tasks > 0 and time.time() < deadline:
        time.sleep(0.01)
    assert len(calls) == ntfy_push.CONTRACT_RETRY_MAX, "契约提醒必须有界重试"
    assert any("contract_undelivered" in str(e) for e in events), \
        "重试尽必须发告警事件，不许静默吞"


def test_non_contract_no_retry(monkeypatch):
    """普通 care 类不重试（避免把骚扰放大）。"""
    calls = []
    monkeypatch.setattr(ntfy_push, "_post",
                        lambda body: (calls.append(1), (_ for _ in ()).throw(RuntimeError("x")))[0])
    monkeypatch.setattr(ntfy_push, "_log_event", lambda *a, **k: None)
    ntfy_push.forward("proactive_fire", {"text": "问候"})
    deadline = time.time() + 5
    while ntfy_push._QUEUE.unfinished_tasks > 0 and time.time() < deadline:
        time.sleep(0.01)
    assert len(calls) == 1


# ---------------------------------------------------------------- 中继豁免反后门

def test_relay_exemption_requires_valid_signature_chain():
    """伪造中继头不得绕过令牌门、更不得升成 creator。

    2026-12-03 身份制门禁新语义：伪造中继身份 → 鉴权门直接 403
    （旧语义是 200+访客空历史；新语义连访客级访问也没有，更收紧）。
    断言链：①伪造桥签 → /api/history 403 且历史内容零泄露；
    ②同请求在令牌门启用态同样被拒（豁免只免令牌，不办身份）。
    """
    import xiaoju3_dashboard as dash
    fake = [{"role": "user", "content": "老板的隐私"},
            {"role": "assistant", "content": "回复"}]
    with mock.patch.object(dash, "HISTORY_FILE", __import__("tempfile").mktemp(suffix=".json")):
        with open(dash.HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(fake, f, ensure_ascii=False)
        # 令牌门启用态（模拟生产）
        dash._LOCAL_TOKEN_CACHE.update({"tried": True, "token": "tok-real"})
        try:
            c = dash.app.test_client()
            # 2026-12-03 身份制门禁：伪造中继身份 → 鉴权门 403（历史绝不泄露）
            r = c.get("/api/history",
                      environ_base={"REMOTE_ADDR": "127.0.0.1"},
                      headers={"X-XJ3-Via": "relay",
                               "X-XJ3-Identity-Id": "ID-000001",
                               "X-XJ3-Identity-Sig": "forged",
                               "X-XJ3-Identity-Exp": "9999999999",
                               "X-XJ3-Identity-Device": "evil"})
            assert r.status_code == 403, \
                "伪造中继身份必须被鉴权门 403（不得拿任何历史）"
            assert "老板的隐私" not in r.get_data(as_text=True), \
                "伪造中继身份绝不能拿到 creator 历史（否则就是后门）"
        finally:
            dash._LOCAL_TOKEN_CACHE.update({"tried": False, "token": None})
