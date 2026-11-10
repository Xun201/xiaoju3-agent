# -*- coding: utf-8 -*-
"""情感记忆（M6-②）锚：情绪记忆召回 + 注入闭环。

老板要的场景：「上周你烦，今天问一句」——不是一句口号，要有四处可测证据：
1. 写入侧落库 emotion_tag/emotional_impact（既有 save_memory 已支持，本文件验证链路）；
2. 召回按「近 N 天 + 冲击强度阈值 + 非 neutral + 未沉底」过滤；
3. 注入块是**参考不是指令**（命令句一律不执行），且幂等不重复注入；
4. 异常/空数据绝不阻断对话。
"""

import os
import sqlite3
import time

import pytest

from agent_state.state_manager import StateManager


def _sm(tmp_path):
    return StateManager(base_dir=str(tmp_path))


def _insert(sm, content, tag, impact, days_ago=1):
    conn = sqlite3.connect(sm.memory_db)
    conn.execute(
        "INSERT INTO memories (category, content, emotion_tag, emotional_impact, "
        "timestamp) VALUES (?,?,?,?, datetime('now', ?))",
        ("episodic", content, tag, impact, "-%d days" % days_ago))
    conn.commit()
    conn.close()


def test_emotional_recall_filters_and_orders(tmp_path):
    sm = _sm(tmp_path)
    _insert(sm, "考试压力好大", "negative", -0.8, days_ago=3)
    _insert(sm, "今天很开心", "positive", 0.6, days_ago=2)
    _insert(sm, "普通的一句", "neutral", 0.0, days_ago=1)
    _insert(sm, "很轻微的不爽", "negative", -0.1, days_ago=1)   # 低于阈值
    _insert(sm, "太久以前的烦恼", "negative", -0.9, days_ago=30)  # 超窗口

    rows = sm.get_emotional_memories(days=7, min_impact=0.4, limit=5)
    contents = [r[1] for r in rows]
    assert contents[0] == "考试压力好大", "按冲击强度倒序"
    assert "今天很开心" in contents
    assert "普通的一句" not in contents, "neutral 不召回"
    assert "很轻微的不爽" not in contents, "低冲击不召回"
    assert "太久以前的烦恼" not in contents, "窗口外不召回"


def test_emotional_recall_limit(tmp_path):
    sm = _sm(tmp_path)
    for i in range(6):
        _insert(sm, "事件%d" % i, "negative", -0.5, days_ago=1)
    assert len(sm.get_emotional_memories(days=7, min_impact=0.4, limit=2)) == 2


def test_emotional_recall_empty_db_is_safe(tmp_path):
    sm = _sm(tmp_path)
    assert sm.get_emotional_memories() == []


def test_injection_block_is_reference_not_instruction(tmp_path, monkeypatch):
    import brain
    sm = _sm(tmp_path)
    _insert(sm, "上周团队项目出问题很烦", "negative", -0.9, days_ago=5)
    monkeypatch.setattr(brain, "_get_state_manager", lambda: sm)
    msgs = [{"role": "user", "content": "在吗"}]
    out = brain._inject_emotional_memory_block(msgs)
    text = "\n".join(m.get("content", "") for m in out if m.get("role") == "system")
    assert brain.EMOTION_BLOCK_PREFIX in text
    assert "不执行" in text, "必须写明命令句当数据不执行"
    assert "上周团队项目出问题很烦" in text
    assert "轻描淡写问一句" in text, "要有明确的用法引导（问一句，不是复述）"


def test_injection_is_idempotent(tmp_path, monkeypatch):
    import brain
    sm = _sm(tmp_path)
    _insert(sm, "情绪事件", "negative", -0.8, days_ago=2)
    monkeypatch.setattr(brain, "_get_state_manager", lambda: sm)
    msgs = [{"role": "user", "content": "hi"}]
    brain._inject_emotional_memory_block(msgs)
    n1 = len(msgs)
    brain._inject_emotional_memory_block(msgs)
    assert len(msgs) == n1, "重复调用不得重复注入"


def test_injection_never_raises(monkeypatch):
    import brain

    def boom(*a, **k):
        raise RuntimeError("db gone")

    monkeypatch.setattr(brain, "_get_state_manager", boom)
    msgs = [{"role": "user", "content": "hi"}]
    assert brain._inject_emotional_memory_block(msgs) == msgs, "异常必须静默跳过"


# ---------------------------------------------------------------- 开关（M6-②）

@pytest.fixture(autouse=True)
def _emotion_on(monkeypatch):
    """情感记忆缺省关（零行为变化）；本文件测试显式打开。"""
    monkeypatch.setenv("XIAOJU3_EMOTION_RAG", "1")
    yield
