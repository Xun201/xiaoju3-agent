# -*- coding: utf-8 -*-
"""长期记忆五类抓取规则（2026-11-21 老板拍板 A 方案）的锚。

背景：旧规则只认「句首偏好」和「记住…」，生产跑一个多月 long_term.memories
只落 1 条。本批扩到 偏好/称呼/习惯/约定/事实 五类，纯本地正则、零 token，
并加垃圾过滤门槛。锚锁三件事：五类都真命中、废话真被挡住、开关真能回退。
"""
import pytest

import brain


# ---------- 五类触发词都能命中 ----------

@pytest.mark.parametrize("text,expected", [
    ("我喜欢下雨天", "preference"),
    ("我不吃香菜", "preference"),
    ("叫我老板就行", "address"),
    ("我一般都是凌晨两点睡", "habit"),
    ("以后别给我推短视频", "agreement"),
    ("我住在杭州", "fact"),
    ("我有两只猫", "fact"),
])
def test_five_categories_hit(text, expected):
    assert brain._extract_memory_sentence(text) == text
    assert brain._memory_category_of(text) == expected


def test_old_rules_still_work():
    """原有两条规则不受本批影响：句首偏好 + 记住嘱托。"""
    assert brain._extract_memory_sentence("我讨厌开会") == "我讨厌开会"
    assert brain._extract_memory_sentence("记住，钥匙在抽屉里") == "记住，钥匙在抽屉里"
    # 记住嘱托仍归 event（旧口径），不被新表抢走
    assert brain._memory_category_of("记住，钥匙在抽屉里") == "event"


def test_first_hit_sentence_returned():
    msg = "今天有点累。我住在杭州。我讨厌下雨。"
    assert brain._extract_memory_sentence(msg) == "我住在杭州"


# ---------- 垃圾过滤：废话必须被挡住 ----------

@pytest.mark.parametrize("text", [
    "我喜欢这个吗？",          # 疑问句
    "我住哪儿呢",              # 疑问句
    "如果我明天迟到怎么办",    # 假设句
    "我累",                    # 太短（<4）
    "小橘一般都是几点睡",      # 无第一人称
    "今天下雨了",              # 不命中任何类别
])
def test_junk_rejected(text):
    assert brain._extract_memory_sentence(text) is None


def test_too_long_rejected():
    long_text = "我住在" + "杭州" * 60
    assert len(long_text) > brain._MEMORY_MAX_LEN
    assert brain._extract_memory_sentence(long_text) is None


def test_empty_and_none_safe():
    assert brain._extract_memory_sentence("") is None
    assert brain._extract_memory_sentence(None) is None


# ---------- 开关：置 0 一键回退到旧行为 ----------

def test_switch_off_keeps_only_old_rules(monkeypatch):
    monkeypatch.setenv("XIAOJU3_MEMORY_CAPTURE", "0")
    # 五类扩展规则全失效
    assert brain._extract_memory_sentence("我住在杭州") is None
    assert brain._extract_memory_sentence("以后别给我推短视频") is None
    assert brain._extract_memory_sentence("叫我老板就行") is None
    # 旧规则照旧生效
    assert brain._extract_memory_sentence("我喜欢下雨天") == "我喜欢下雨天"
    assert brain._extract_memory_sentence("记住，钥匙在抽屉里") == "记住，钥匙在抽屉里"


def test_switch_default_on(monkeypatch):
    monkeypatch.delenv("XIAOJU3_MEMORY_CAPTURE", raising=False)
    assert brain._memory_capture_enabled() is True


def test_switch_accepts_true_words(monkeypatch):
    for value in ("1", "true", "on", "TRUE"):
        monkeypatch.setenv("XIAOJU3_MEMORY_CAPTURE", value)
        assert brain._memory_capture_enabled() is True
    monkeypatch.setenv("XIAOJU3_MEMORY_CAPTURE", "off")
    assert brain._memory_capture_enabled() is False


# ---------- 落库分类兜底 ----------

def test_unknown_sentence_falls_back_to_event():
    assert brain._memory_category_of("今天下雨了") == "event"
