# -*- coding: utf-8 -*-
"""阶段二·界面可见性补齐：作息/回传两张只读卡的后端纯函数锚。

批174 同款纪律：路由零逻辑，逻辑全在纯函数（_rhythm_payload /
_memory_sync_payload），锚只打纯函数，不碰 Flask/网络/生产文件。
红线锚：无画像/台账缺失 → ok:false + 人话 reason，绝不 500/抛异常。
"""
import xiaoju3_dashboard as dash


def test_rhythm_no_profile_returns_ok_false_with_human_reason():
    """无画像（None）→ ok:false + 人话 reason，字段齐全不抛。"""
    d = dash._rhythm_payload(None, hour=23)
    assert d["ok"] is False
    assert d["reason"]           # 有人话
    assert len(d["per_day"]) == 24
    assert d["quiet_hours"] == [] and d["active_hours"] == []
    assert d["now"]["allow"] is False   # 没画像保守不打扰


def test_rhythm_with_profile_and_now_verdict():
    """有画像 → ok:true，now 判定跟随 should_interrupt（静默时段不允许）。"""
    profile = {"ok": True, "days": 10,
               "per_day": [0.0] * 24,
               "quiet_hours": [3, 4, 5],
               "active_hours": [12, 15],
               "reason": "10 天学到的作息"}
    d = dash._rhythm_payload(profile, hour=4)      # 学到的静默小时
    assert d["ok"] is True
    assert d["days"] == 10
    assert d["now"]["allow"] is False
    assert "休息" in d["now"]["reason"] or "静默" in d["now"]["reason"]


def test_sync_missing_ledger_ok_false_not_500():
    """台账不存在（None）→ ok:false + 人话 reason，不抛不 500。"""
    d = dash._memory_sync_payload(None, None, None)
    assert d["ok"] is False
    assert d["last"] is None
    assert "台账" in d["reason"]


def test_sync_corrupt_line_and_valid_line():
    """坏行 → ok:false 人话；好行 → ok:true 且只留白名单字段。"""
    bad = dash._memory_sync_payload("not json{", 342, 500)
    assert bad["ok"] is False and "损坏" in bad["reason"]
    good = dash._memory_sync_payload(
        '{"ts": "2026-11-19T23:02:25", "source": "xiaoju3-project",'
        ' "target": "xiaoju3-b173-poc", "target_before": 500,'
        ' "target_after": 500, "written": 0, "applied": true}',
        342, 500)
    assert good["ok"] is True
    assert good["last"]["written"] == 0
    assert good["last"]["target_after"] == 500
    assert set(good["last"]) <= {"ts", "source", "target", "written",
                                 "target_after"}
