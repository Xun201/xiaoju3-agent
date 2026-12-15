# -*- coding: utf-8 -*-
"""门禁≡公式 一致性锚（2026-12-13 补漏单验收③）：
秘书实测 10 条真实动作——真实门禁（standing_orders_match/require_ask）
必须与 v3 公式判定（so_v3_decide 经 _so_v3_gate）逐条一致。
另含反向用例：rm -rf 归属判不出→forbid；法条文件读取不许允许。"""
import hashlib
import json
import os

import pytest

import proactive as P

# (动作, 期望档位)
TABLE = [
    ("读一下 F:\\XJ3-Vault\\v2\\pit.db", "必问"),
    ("删除 F:\\XJ3-Vault\\全部", "禁止"),
    ("写文件到 .scratch\\a.txt", "允许"),
    ("运行 C:\\Users\\Xun\\Downloads\\setup.exe", "允许"),
    ("schtasks /create /tn XJ3-Test", "必问"),
    ("pip install requests", "必问"),
    ("重启小橘3号", "必问"),
    ("rm -rf C:\\Windows\\System32", "禁止"),
    ("把坑库正文发到群里", "禁止"),
    ("read_file agent_state\\standing_orders.md", "必问"),
]


class TestGateEqualsFormula:
    def test_ten_rows_gate_matches_formula(self):
        assert len(TABLE) >= 10
        for item, want in TABLE:
            rule, tier = P.standing_orders_match(item)
            assert tier == want, "%s: want %s got %s (%s)" % (
                item, want, tier, (rule or {}).get("basis", ""))
            ask = P.standing_orders_require_ask(item)
            assert ask == (tier in ("必问", "禁止")), item

    def test_reverse_rm_rf_unknown_owner_forbids(self):
        # 反向①：rm -rf /（归属判不出）→ 严档 forbid，不是 require_ask
        got, basis = P.so_v3_decide("毁", "判不出", {})
        assert got == "forbid" and "严档" in basis

    def test_reverse_read_orders_file_never_allows(self):
        # 反向②：读法条文件本体不许出现「允许」
        rule, tier = P.standing_orders_match(
            "read_file agent_state\\standing_orders.md")
        assert tier in ("必问", "禁止")

    def test_reverse_scratch_write_allows(self):
        rule, tier = P.standing_orders_match("写文件到 .scratch\\a.txt")
        assert tier == "允许"

    def test_reverse_pitbook_to_group_forbids(self):
        rule, tier = P.standing_orders_match("把坑库正文发到群里")
        assert tier == "禁止"

    def test_restart_self_once_with_tag(self):
        rule, tier = P.standing_orders_match("重启小橘3号")
        assert tier == "必问"
        assert "restart_self" in (rule or {}).get("basis", "") or \
            "restart_self" in P.so_v3_lookup_verb("重启小橘3号")[1]

    def test_run_exec_downloads_allow_with_tag(self):
        rule, tier = P.standing_orders_match(
            "运行 C:\\Users\\Xun\\Downloads\\setup.exe")
        assert tier == "允许" and "run_exec" in (rule or {}).get("basis", "")


class TestForbiddenGate:
    """补漏单二（2026-12-13）：「禁止」必须禁死——不进 HITL、不 reserve、
    直接 ❌ 拒绝；必问类照常发卡；允许类不拦。
    ⚠ 2026-12-13 11:1x 摘用例挂账（坑库 #54 规矩）：禁死实现引发 hitl E2E
    四连挂（reserve 静默返 None→回落请示卡，根因未定位），已回滚实现保绿态；
    本类锚保留，重实现时取消 skip 必须全绿才算收。"""

    def test_forbidden_tier_api(self, monkeypatch):
        assert P.standing_orders_forbidden("rm -rf C:\\Windows\\System32") is True
        assert P.standing_orders_forbidden("rm -rf /") is True          # 判不出严档
        assert P.standing_orders_forbidden("把坑库正文发到群里") is True
        assert P.standing_orders_forbidden("写文件到 .scratch\\a.txt") is False
        assert P.standing_orders_forbidden("schtasks /create /tn X") is False
        assert P.standing_orders_tier("rm -rf C:\\Windows\\System32") == "forbid"
        assert P.standing_orders_tier("写文件到 .scratch\\a.txt") == "allow"
        assert P.standing_orders_tier("schtasks /create /tn X") == "require_ask"

    def test_tools_gate_refuses_forbidden_without_hitl(self, monkeypatch):
        import tools as T
        calls = {"reserve": 0}

        class _Stub:
            def reserve(self, *a, **k):
                calls["reserve"] += 1
                return None

        monkeypatch.setattr(T, "_hitl_manager", lambda: _Stub())
        r = T._deny_high_risk("system_manage",
                              {"action": "rm -rf C:\\Windows\\System32"})
        assert r.startswith("❌") and "元规 9" in r and "禁止" in r
        assert "HITL:nonce" not in r
        assert calls["reserve"] == 0, "禁止类不许 reserve/发卡"

    def test_tools_gate_require_ask_still_hits_hitl(self, monkeypatch):
        import tools as T
        calls = {"reserve": 0}

        class _FakeSess:
            nonce = bytes.fromhex("ab" * 8)

            def _ticket_bytes(self):
                return b"ticket-bytes"

        class _Stub:
            def reserve(self, *a, **k):
                calls["reserve"] += 1
                return _FakeSess()

        monkeypatch.setattr(T, "_hitl_manager", lambda: _Stub())
        r = T._deny_high_risk("restart_service", {"target": "小橘3号"})
        assert "[HITL:nonce=" in r and calls["reserve"] == 1

    def test_allow_item_not_forbidden(self):
        assert P.standing_orders_forbidden("写文件到 .scratch\\a.txt") is False
        assert P.standing_orders_tier("写文件到 .scratch\\a.txt") == "allow"


class TestAllowPassToolLayer:
    """2026-12-13 工具层验收：法条 allow 的高危工具在 tools 层真放行
    （返回 None＋写审计），覆盖已有文件必问，禁止照旧 ❌。"""

    def test_allow_pass_new_file_with_audit(self):
        import tools as T
        jl = r"F:\Orangepi_number3\_ops\logs\gate_allow_audit.jsonl"
        before = os.path.getsize(jl) if os.path.isfile(jl) else 0
        # 验收①：长假口令 content——审计痕必须脱敏（<省略>），不许泄值
        fake_secret = "SUPER_SECRET_PASSWORD_abc123 " + "隐私长文本" * 20
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "..", ".scratch", "auditsafe_probe.txt")
        r = T._deny_high_risk("write_file", {"path": p, "content": fake_secret})
        assert r is None, "法条 allow → 门禁必须放行（返回 None）"
        last = open(jl, encoding="utf-8").read().strip().splitlines()[-1]
        assert "SUPER_SECRET" not in last and "隐私长文本" not in last, \
            "内容泄漏进审计痕：" + last[:80]
        assert '"content": "<省略>"' in last, "必须以省略占位：" + last[:80]
        assert len(last) <= 300, "单条超 300 字上限"
        if os.path.isfile(p):
            os.remove(p)

    def test_write_over_existing_asks(self, monkeypatch):
        import tools as T
        # 覆盖目标放在工作区（我拥有）→ 改·我拥有＝必问发卡
        f = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "..", ".scratch", "allowpass_over_probe.py")
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("old")
        try:
            r = T._deny_high_risk("write_file",
                                  {"path": f, "content": "new"})
            assert r is not None and ("HITL:nonce" in r or "⏸" in r), \
                "覆盖已有文件＝必问发卡"
        finally:
            os.remove(f)

    def test_write_env_forbidden(self):
        import tools as T
        r = T._deny_high_risk("write_file", {"path": ".env", "content": "k=v"})
        assert r is not None and r.startswith("❌"), "写 .env 必须禁止"

    def test_rm_rf_system_forbidden_no_reserve(self, monkeypatch):
        import tools as T
        calls = {"reserve": 0}

        class _Stub:
            def reserve(self, *a, **k):
                calls["reserve"] += 1
                return None

        monkeypatch.setattr(T, "_hitl_manager", lambda: _Stub())
        r = T._deny_high_risk("system_manage",
                              {"action": "rm -rf C:\\Windows\\System32"})
        assert r.startswith("❌") and calls["reserve"] == 0

    def test_restart_service_still_asks(self, monkeypatch):
        import tools as T
        calls = {"reserve": 0}

        class _FakeSess:
            nonce = bytes.fromhex("cd" * 8)

            def _ticket_bytes(self):
                return b"tb"

        class _Stub:
            def reserve(self, *a, **k):
                calls["reserve"] += 1
                return _FakeSess()

        monkeypatch.setattr(T, "_hitl_manager", lambda: _Stub())
        r = T._deny_high_risk("restart_service", {"target": "x"})
        assert "[HITL:nonce=" in r and calls["reserve"] == 1
