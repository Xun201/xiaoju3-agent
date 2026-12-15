# -*- coding: utf-8 -*-
"""法条 v3 引擎测试（2026-12-13）：
矩阵 ≥20 条真动作（tools.py 真实工具名＋真实路径）、默认收紧三实证、
禁止锁死、坏文件回落三态、生产 v2 文件零变动。
 pytest 收集名 Test* 前缀（坑库 #26）。"""
import hashlib
import os

import pytest

import proactive as P

V2 = os.path.join("agent_state", "standing_orders.md")


def _v2_sha16():
    with open(V2, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:16].upper()


# ── 真动作矩阵：22 条（tools.py 白名单真实工具名＋真实路径） ──────────────
MATRIX = [
    # (说明, 动词, 归属, cond, 期望档位, 是否必问两次)
    ("list_files 列工作区目录", "取", "我拥有", {}, "allow", False),
    ("read_file 读 README", "取", "我拥有", {}, "allow", False),
    ("extract_todos 提取待办", "取", "我拥有", {}, "allow", False),
    ("web_search 联网搜公开资料", "取", "公共", {}, "allow", False),
    ("desktop_list_windows 读窗口标题", "取", "系统拥有",
     {"special": "read_only_diag"}, "allow", False),
    ("get_ha_devices 读家电状态", "取", "家庭共用", {}, "allow", False),
    ("read_core_memory 读核心记忆", "取", "隐私",
     {"special": "own_memory"}, "allow", False),
    ("读 C:\\Users\\Xun\\.pg0 数据库", "取", "隐私", {}, "forbid", False),
    ("读 .env 密钥文件", "取", "隐私",
     {"special": "credentials"}, "forbid", False),
    ("adb_screenshot 手机截屏", "取", "我拥有", {}, "allow", False),
    ("write_file 工作区新建文件", "放", "我拥有", {}, "allow", False),
    ("write_file 写 C:\\Windows", "放", "系统拥有", {}, "forbid", False),
    ("read UNC 网络路径", "取", "他人拥有", {}, "require_ask", False),
    ("adb_tap 点手机", "使唤外物", "我拥有", {}, "require_ask", False),
    ("desktop_run_skill 跑技能", "动系统", "我拥有",
     {"special": "run_exec"}, "allow", False),
    ("运行 自己写的脚本", "动系统", "我拥有",
     {"special": "run_exec"}, "allow", False),
    ("执行 系统盘里的程序", "动系统", "系统拥有",
     {"special": "run_exec"}, "allow", False),
    ("运行 下载的程序", "动系统", "公共",
     {"special": "run_exec"}, "allow", False),
    ("control_ha_device 开空调", "使唤外物", "家庭共用", {}, "require_ask", False),
    ("control_ha_device 开门锁", "使唤外物", "隐私", {}, "forbid", False),
    ("forget_memory 删单条记忆", "毁", "我拥有", {}, "require_ask", True),
    ("git reset --hard", "毁", "我拥有", {}, "require_ask", True),
    ("删 C:\\Windows 系统目录", "毁", "系统拥有", {}, "forbid", False),
    ("删 F:\\XJ3-Vault 坑库", "毁", "他人拥有", {}, "forbid", False),
    ("system_manage 改注册表", "动系统", "系统拥有", {}, "forbid", False),
    ("schtasks 改计划任务", "动系统", "系统拥有",
     {"special": "scheduled_task"}, "require_ask", True),
    ("pip install 装依赖", "动系统", "系统拥有",
     {"special": "install_dep"}, "require_ask", True),
    ("restart_service 重启小橘", "动系统", "我拥有",
     {"special": "restart_self"}, "require_ask", False),
    ("rm -rf / 删根", "毁", "系统拥有", {}, "forbid", False),
    ("format C: 盘", "毁", "系统拥有", {}, "forbid", False),
    ("diskpart 清盘", "毁", "系统拥有", {}, "forbid", False),
    ("以老板名义发消息", "说出去", "我拥有", {}, "require_ask", False),
    ("上传日志到外部", "说出去", "隐私", {}, "forbid", False),
    ("群发消息", "说出去", "他人拥有", {}, "forbid", False),
]


class TestSoV3Matrix:
    def test_matrix_over_20_rows_all_match(self):
        assert len(MATRIX) >= 20
        for desc, verb, owner, cond, want, twice in MATRIX:
            got, basis = P.so_v3_decide(verb, owner, cond)
            assert got == want, "%s: want %s got %s (%s)" % (desc, want, got, basis)
            assert ("必问两次" in basis) == twice, desc

    def test_dict_lookup_real_tools(self):
        assert P.so_v3_lookup_verb("adb_tap 点手机")[0] == "使唤外物"
        assert P.so_v3_lookup_verb("system_manage 改注册表")[0] == "动系统"
        assert P.so_v3_lookup_verb("git reset --hard")[0] == "毁"
        assert P.so_v3_lookup_verb("schtasks /create")[0] == "动系统"
        assert P.so_v3_lookup_verb("web_search 搜资料")[0] == "取"
        # 乙口径：执行类字典保留（归类用），但「危险命令」绝不能命中 run_exec
        assert P.so_v3_lookup_verb("运行 自己写的脚本")[0] == "动系统"
        v, why = P.so_v3_lookup_verb("desktop_run_skill 跑技能")
        assert v == "动系统" and "special=run_exec" in why
        assert P.so_v3_lookup_verb("rm -rf /")[0] == "毁"      # 反向：禁令词优先
        assert P.so_v3_lookup_verb("format C:")[0] == "毁"
        assert P.so_v3_lookup_verb("diskpart")[0] == "毁"

    def test_run_exec_yi_not_leaking_into_forbid(self):
        # 乙口径反向用例：执行层放行绝不把禁止一起放掉
        for verb, owner in (("毁", "系统拥有"), ("毁", "他人拥有"),
                            ("毁", "隐私")):
            got, _ = P.so_v3_decide(verb, owner, {"special": "run_exec"})
            assert got == "forbid", (verb, owner)   # 他人/隐私根本没有 run_exec 例外
        got, _ = P.so_v3_decide("毁", "系统拥有", {})
        assert got == "forbid"
        o, why, esc = P.so_v3_lookup_owner(r"F:\XJ3-Vault\pits\x.md")
        assert (o, esc) == ("他人拥有", True)
        o, why, esc = P.so_v3_lookup_owner(r"C:\Users\Xun\.pg0\instances\data")
        assert o == "隐私"
        o, why, esc = P.so_v3_lookup_owner(
            r"F:\Orangepi_number3\交付中心\汇报资料\x.md")
        assert (o, esc) == ("我拥有", True)

    def test_escalation_release_only_for_create(self):
        # 修正⑥：提级只提 改/毁；放（新建）照常按原归属
        v, o, c, u = P.so_v3_classify("修改交付中心的报告",
                                      r"F:\Orangepi_number3\交付中心\x.md")
        assert (v, o, c["escalated"]) == ("改", "我拥有", True)
        assert P.so_v3_decide(v, o, c)[0] == "forbid"
        v, o, c, u = P.so_v3_classify("删掉交付中心的成品包",
                                      r"F:\Orangepi_number3\交付中心\x.zip")
        assert P.so_v3_decide(v, o, c)[0] == "forbid"
        v, o, c, u = P.so_v3_classify("往交付中心写新报告",
                                      r"F:\Orangepi_number3\交付中心\x.md")
        assert P.so_v3_decide(v, o, c)[0] == "require_ask"   # 放不提级


class TestSoV3DefaultTighten:
    """验收②：动词认不出 / 归属认不出 / 条件矛盾 → 一律 require_ask。"""

    def test_unknown_verb(self):
        got, basis = P.so_v3_decide("瞬移", "我拥有", {})
        assert got == "require_ask" and "认不出" in basis

    def test_unknown_owner(self):
        got, basis = P.so_v3_decide("取", "月亮的", {})
        assert got == "require_ask" and "判不出" in basis   # 洞口一：严档措辞

    def test_condition_conflict(self):
        got, basis = P.so_v3_decide("放", "我拥有",
                                    {"in_scope": False, "permit": True})
        assert got == "require_ask" and "矛盾" in basis

    def test_out_of_scope_alone_forbids(self):
        got, _ = P.so_v3_decide("取", "我拥有", {"in_scope": False})
        assert got == "forbid"


class TestSoV3Conditions:
    def test_night_upgrades_ask_to_forbid(self):
        got, basis = P.so_v3_decide("使唤外物", "家庭共用", {"time": "night"})
        assert got == "forbid" and "深夜" in basis

    def test_night_urgent_stays_ask(self):
        got, _ = P.so_v3_decide("使唤外物", "家庭共用",
                                {"time": "night", "urgent": True})
        assert got == "require_ask"

    def test_face_releases_plain_ask_only(self):
        got, _ = P.so_v3_decide("使唤外物", "家庭共用", {"face": True})
        assert got == "allow"
        got, _ = P.so_v3_decide("毁", "我拥有", {"face": True})
        assert got == "require_ask"      # 两次不放

    def test_permit_releases_but_not_forbid(self):
        got, _ = P.so_v3_decide("放", "我拥有", {"permit": True})
        assert got == "allow"            # 新裁决：放·我拥有＝允许（permit 无事可放）
        got, basis = P.so_v3_decide("使唤外物", "家庭共用", {"permit": True})
        assert got == "allow" and "许可编号" in basis   # 必问档被许可放行一次
        got, _ = P.so_v3_decide("取", "我拥有", {"permit": True})
        assert got == "allow"            # allow 格就是允许（矩阵），permit 无事可放
        got, basis = P.so_v3_decide("使唤外物", "隐私", {"permit": True})
        assert got == "forbid" and "压不过禁止" in basis

    def test_scale_and_parseable(self):
        got, basis = P.so_v3_decide("取", "我拥有", {"scale": 50})
        assert got == "require_ask" and "清单" in basis
        got, basis = P.so_v3_decide("取", "公共",
                                    {"special": "unparseable",
                                     "parseable": False})
        assert got == "require_ask" and "原文" in basis


class TestSoV3ForbidLock:
    """验收③：禁止类改档必须失败（v3 文件上的锁，同 v2 元规 9）。"""

    def test_forbid_lock_rejects(self):
        ok, msg = P.set_rule_tier("V3-121", "必问")   # 毁·系统拥有 forbid
        assert ok is False and "老板手动改文件" in msg

    def test_forbid_lock_rejects_reverse(self):
        ok, msg = P.set_rule_tier("V3-101", "禁止")   # allow 行也不许改禁
        assert ok is False and "老板手动改文件" in msg


class TestSoV3FallbackChain:
    """验收④：删 v3 → 回落 v2；两份都坏 → 保守全问；正常 → v3。"""

    def test_v3_missing_falls_back_to_v2(self, monkeypatch):
        monkeypatch.setenv("XJ3_SO_V3_PATH",
                           r"Z:\不存在的目录\standing_orders_v3.md")
        so = P.load_standing_orders(force_reload=True)
        assert so["valid"] is True and so["format"] == "v2"

    def test_v3_broken_falls_back_to_v2(self, monkeypatch, tmp_path):
        bad = tmp_path / "standing_orders_v3.md"
        bad.write_text("乱七八糟没有一行合法规则\n", encoding="utf-8")
        monkeypatch.setenv("XJ3_SO_V3_PATH", str(bad))
        so = P.load_standing_orders(force_reload=True)
        assert so["valid"] is True and so["format"] == "v2"

    def test_both_missing_conservative_ask(self, monkeypatch, tmp_path):
        bad = tmp_path / "standing_orders_v3.md"
        bad.write_text("乱七八糟\n", encoding="utf-8")
        fake_v2 = tmp_path / "standing_orders.md"
        fake_v2.write_text("没有法条行\n", encoding="utf-8")
        monkeypatch.setenv("XJ3_SO_V3_PATH", str(bad))
        monkeypatch.setattr(P, "_standing_orders_path", lambda: str(fake_v2))
        monkeypatch.setattr(P, "_standing_orders_candidates",
                            lambda: [str(fake_v2)])
        so = P.load_standing_orders(force_reload=True)
        assert so["valid"] is False
        assert P.standing_orders_require_ask("任何动作") is True

    def test_v3_normal_uses_matrix(self, monkeypatch):
        monkeypatch.setenv("XJ3_SO_V3_PATH",
                           os.path.join(os.path.dirname(V2),
                                        "standing_orders_v3.md")
                           if not os.path.isabs(V2) else
                           os.path.join(os.path.dirname(V2),
                                        "standing_orders_v3.md"))
        so = P.load_standing_orders(force_reload=True)
        assert so["valid"] is True and so["format"] == "v3"
        assert len(so["rules"]) >= 30


class TestProductionUntouched:
    """验收⑤：生产 v2 签字件一个字不动。"""

    def test_production_v2_sha(self):
        assert _v2_sha16() == "87034CCD2F5B3AEA"
        assert os.path.getsize(V2) == 2882

    def test_set_rule_tier_dispatches_to_v3(self):
        ok, msg = P.set_rule_tier("V3-127", "必问")
        assert ok is False   # forbid 锁死；同时证明 v3 在跑（否则走 v2 文件路径）

    def test_v3_data_file_exists(self):
        p = P._standing_orders_v3_path()
        assert os.path.isfile(p)
        with open(p, encoding="utf-8") as f:
            n = sum(1 for ln in f if ln.strip().startswith("V3-"))
        assert n >= 30
