# -*- coding: utf-8 -*-
"""0.0.11 联网查单元测试（全离线：解析用本地夹具，网络口用 stub）。
覆盖：四源解析/去重/相关性过滤/隐私闸/断网/源隔离/审计痕/prompt 构造。"""
import json
import os
import re
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, r"F:\Orangepi_number3\_dev\qt_p1")

import web_search as ws

FX = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                  "fixtures", "websearch")


def _read(name):
    with open(os.path.join(FX, name), encoding="utf-8") as f:
        return f.read()


class TestParse:
    def test_parse_360_fixture(self):
        rows = ws.parse_360(_read("so360.html"))
        assert len(rows) >= 3, "360 夹具应出 ≥3 条"
        for r in rows:
            assert r["title"] and r["url"] and r["source"] == "360"
            assert "so.com/link" in r["url"] or r["url"].startswith("http")

    def test_parse_360_skips_ad_skeleton(self):
        rows = ws.parse_360(_read("so360.html"))
        for r in rows:
            assert r["url"], "广告骨架块（无链接）必须被跳过"

    def test_parse_csdn_fixture(self):
        rows = ws.parse_csdn(_read("csdn.json"))
        assert len(rows) >= 20, "CSDN 夹具应出 ≥20 条"
        assert all(r["source"] == "CSDN" for r in rows)
        assert any("计划任务" in r["title"] for r in rows)

    def test_parse_baidu_detects_captcha_page(self):
        assert ws.parse_baidu("<html>安全验证码-独立验证</html>") == []


class TestPrivacy:
    def test_phone_blocked(self):
        ok, kinds = ws.privacy_scan("帮我把 13812345678 这个号发给张三")
        assert not ok and "手机号" in kinds

    def test_idcard_blocked(self):
        ok, kinds = ws.privacy_scan("身份证 110101199001011234 查一下")
        assert not ok and "身份证号" in kinds

    def test_bank_blocked(self):
        ok, kinds = ws.privacy_scan("卡号 6222020200112233456")
        assert not ok and "银行卡号" in kinds

    def test_password_word_blocked(self):
        ok, kinds = ws.privacy_scan("我的密码: abc123")
        assert not ok and "密码类内容" in kinds

    def test_clean_query_passes(self):
        ok, kinds = ws.privacy_scan("计划任务 黑框 怎么解决")
        assert ok and kinds == []

    def test_web_answer_privacy_zero_outbound(self, monkeypatch, tmp_path):
        monkeypatch.setattr(ws, "_AUDIT", str(tmp_path / "audit.jsonl"))
        before = ws.OUTBOUND_COUNT
        with pytest.raises(ws.PrivacyError):
            ws.web_answer("把 13912345678 发到网上查")
        assert ws.OUTBOUND_COUNT == before, "隐私命中必须零外发"

    def test_web_answer_privacy_writes_audit(self, monkeypatch, tmp_path):
        monkeypatch.setattr(ws, "_AUDIT", str(tmp_path / "audit.jsonl"))
        with pytest.raises(ws.PrivacyError):
            ws.web_answer("把 13912345678 发到网上查")
        line = open(tmp_path / "audit.jsonl", encoding="utf-8").read()
        assert "13912345678" not in line, "审计不许记老板原话"
        assert "websearch" in line


class TestOffline:
    def test_search_offline_raises(self, monkeypatch):
        monkeypatch.setenv(ws.OFFLINE_ENV, "1")
        with pytest.raises(ws.OfflineError):
            ws.search("计划任务")

    def test_web_answer_offline_kind(self, monkeypatch, tmp_path):
        monkeypatch.setenv(ws.OFFLINE_ENV, "1")
        monkeypatch.setattr(ws, "_AUDIT", str(tmp_path / "a.jsonl"))
        with pytest.raises(ws.OfflineError):
            ws.web_answer("计划任务")


class TestDedupAndFilter:
    def _fake_rows(self):
        return [
            {"title": "windows 计划任务后台运行", "url": "http://a.com/1",
             "snippet": "计划任务 去掉黑窗口", "source": "360"},
            {"title": "同文镜像", "url": "http://a.com/1",      # 重复 URL
             "snippet": "", "source": "CSDN"},
            {"title": "今日美食推荐", "url": "http://b.com/2",   # 零相关
             "snippet": "红烧肉做法", "source": "CSDN"},
            {"title": "计划任务 黑框 另一种解法", "url": "http://c.com/4",
             "snippet": "任务计划程序 黑框处理", "source": "CSDN"},
        ]

    def test_dedup_by_url(self, monkeypatch):
        rows = self._fake_rows()
        monkeypatch.setattr(ws, "fetch_source",
                            lambda name, q: [r for r in rows if r["source"] == name])
        sr = ws.search("计划任务 黑框")
        urls = [r["url"] for r in sr["results"]]
        assert len(urls) == len(set(urls)), "URL 必须去重"

    def test_relevance_filter_drops_junk(self):
        kept, dropped = ws.filter_relevant("计划任务 黑框", self._fake_rows())
        titles = [r["title"] for r in kept]
        assert "今日美食推荐" not in "".join(titles)
        assert dropped >= 1 and len(kept) >= 2

    def test_source_failure_isolated(self, monkeypatch):
        def fake(name, q):
            if name.lower() == "csdn":
                return [r for r in self._fake_rows()
                        if r["source"].lower() == "csdn"][:2]
            if name.lower() == "360":
                raise ws.SourceError("360 挂了")
            return []
        monkeypatch.setattr(ws, "fetch_source", fake)
        monkeypatch.setattr(ws, "SOURCE_REGISTRY",
                            [e for e in ws.SOURCE_REGISTRY
                             if e["name"].lower() in ("360", "csdn")])
        sr = ws.search("计划任务 黑框")   # 有意义查询词（单字符会被相关性过滤光）
        # 依据（避坑5）：registry 键已统一小写 "csdn"，断言改用大小写不敏感取法，
        # 防再犯 CSDN/csdn 大小写事故（fetch_source 分派同为小写）
        src_by_key = {k.lower(): v for k, v in sr["sources"].items()}
        assert src_by_key["360"]["error"]
        assert src_by_key["csdn"]["error"] is None
        assert 1 <= len(sr["results"]) <= 2   # 同文镜像被相关性过滤掉属正确
        # registry 键名与显示名映射不得歧义（防 CSDN/csdn 大小写事故复发）
        names = [e["name"] for e in ws.SOURCE_REGISTRY]
        assert len(names) == len(set(names))
        for e in ws.SOURCE_REGISTRY:
            assert e["name"] in ws._DISPLAY_NAME or not e["name"].isascii(), \
                "registry 键缺显示名映射：" + e["name"]


class TestPromptAndAnswer:
    def _mats(self):
        return [(1, {"title": "任务计划程序", "url": "http://a/1"}, "黑框是任务计划程序在跑控制台程序"),
                (2, {"title": "解决方案", "url": "http://a/2"}, "在计划任务里设置「不管用户是否登录都要运行」")]

    def test_build_prompt_contains_materials_and_rules(self):
        p = ws.build_prompt("计划任务黑框", self._mats())
        assert "[1]" in p and "[2]" in p and "问题：" in p
        assert "不许用你自己的知识" in p and "查到的资料里没有" in p

    def test_ollama_payload_keep_alive_zero(self, monkeypatch):
        captured = {}

        class _Resp:
            def read(self):
                return json.dumps({"message": {"content": "[1] 答案"}}).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, timeout=None):
            captured["data"] = json.loads(req.data.decode("utf-8"))
            return _Resp()

        monkeypatch.setattr(ws.urllib.request, "urlopen", fake_urlopen)
        out = ws.ollama_answer("问题")
        assert out == "[1] 答案"
        assert captured["data"]["keep_alive"] == 0
        assert captured["data"]["model"] == ws.OLLAMA_MODEL

    def test_answer_verbatim_and_sources(self, monkeypatch, tmp_path):
        monkeypatch.setattr(ws, "_AUDIT", str(tmp_path / "a.jsonl"))
        rows = TestDedupAndFilter()._fake_rows()
        # 依据（避坑5）：registry 键全小写（csdn），fake 按 name 匹配须大小写不敏感
        monkeypatch.setattr(ws, "fetch_source",
                            lambda name, q: [r for r in rows
                                             if r["source"].lower() == name.lower()])
        monkeypatch.setattr(ws, "OLLAMA_MODEL", "qwen3:4b-instruct")
        # 依据（甲案语义）：stub 答案的实体必须真在材料里（黑框/计划任务均
        # 出现在行 105/109 的 snippet 里），否则会被核对删光 → no_results
        monkeypatch.setattr(ws, "ollama_answer",
                            lambda p: "计划任务 去掉黑窗口 [1]；"
                                      "任务计划程序 黑框处理 [2]。")
        out = ws.web_answer("计划任务黑框")
        assert out["kind"] == "ok"
        assert "[1]" in out["answer"] and "[2]" in out["answer"]
        assert len(out["sources"]) >= 2
        assert out["sources"][0]["n"] == 1
        assert out["sources"][0].get("category") in ("社区", "综合搜索", "开源", "学术")

    def test_fake_query_says_no_material(self, monkeypatch, tmp_path):
        rows = [{"title": "完全无关的结果", "url": "http://x/1",
                 "snippet": "毫无关系的句子", "source": "360"}]
        monkeypatch.setattr(ws, "fetch_source", lambda name, q: rows)
        kept, dropped = ws.filter_relevant("小橘3号公司年会礼物清单", rows)
        assert kept == [], "不相关结果必须被过滤光"
        monkeypatch.setattr(ws, "_AUDIT", str(tmp_path / "a.jsonl"))
        out = ws.web_answer("小橘3号公司年会礼物清单")
        assert out["kind"] == "no_results"


class TestMisc:
    def test_strip_tags_limit_and_clean(self):
        s = ws.strip_tags("<p>hello <b>world</b></p>", limit=8)
        assert s.startswith("hello") and len(s) <= 8

    def test_redirect_detect(self):
        assert ws.is_redirect_shell("https://www.baidu.com/link?url=x")
        assert ws.is_redirect_shell("https://so.com/link?m=abc")
        assert not ws.is_redirect_shell("https://blog.csdn.net/x/1")

    def test_resolve_redirect_passthrough(self):
        assert ws.resolve_redirect("https://blog.csdn.net/a/1") == \
            "https://blog.csdn.net/a/1"

    def test_outbound_counter_increments_on_get(self, monkeypatch):
        monkeypatch.delenv(ws.OFFLINE_ENV, raising=False)
        before = ws.OUTBOUND_COUNT

        class _Resp:
            def geturl(self):
                return "http://ok/1"

            def read(self):
                return b"ok"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        monkeypatch.setattr(ws.urllib.request, "urlopen",
                            lambda req, timeout=None, context=None: _Resp())
        ws._get("http://ok/1")
        assert ws.OUTBOUND_COUNT == before + 1


class TestRobustness:
    """第四盒锚（2026-12-13）：模型兜底重试／材料预算 2500／实体相关性加严／
    模型说没有就不列来源——问题A(HTTP 400 崩)与问题B(SEO 农场假来源)回归锚。"""

    def test_material_budget_2500(self, monkeypatch):
        rows = [{"title": "t%d" % i, "url": "http://x/%d" % i,
                 "snippet": "", "source": "360"} for i in range(1, 4)]
        monkeypatch.setattr(ws, "fetch_text", lambda url, char_cap=None: "材料" * 1500)
        mats = ws.fetch_materials(rows, cap=3, total_cap=2500)
        total = sum(len(t) for _i, _r, t in mats)
        assert total <= 2500, "材料总长必须 ≤2500（问题A 上下文超限教训）"

    def test_entity_filter_drops_wrong_model_seo(self):
        rows = [{"title": "Qwen3 27B 显存需求", "url": "http://x/1",
                 "snippet": "27B 模型显存要求", "source": "360"},
                {"title": "Qwen3.8-27B 评测", "url": "http://x/2",
                 "snippet": "27B 评测", "source": "CSDN"},
                {"title": "qwen3 4b 显存占用实测", "url": "http://ok/3",
                 "snippet": "4b 显存占用", "source": "360"}]
        kept = ws._entity_filter("qwen3 4b 显存需要多少", rows)
        assert [r["url"] for r in kept] == ["http://ok/3"], \
            "关键实体不全的 SEO 农场文必须滤掉（问题B 教训）"

    def test_model_failed_no_sources_no_crash(self, monkeypatch, tmp_path):
        monkeypatch.setattr(ws, "_AUDIT", str(tmp_path / "a.jsonl"))
        monkeypatch.setattr(ws, "fetch_source", lambda name, q: [
            {"title": "t", "url": "http://x/%d" % i,
             "snippet": "Windows 11 最新版本号", "source": "360"}
            for i in range(1, 4)])
        monkeypatch.setattr(ws, "fetch_text", lambda url, char_cap=None: None)
        monkeypatch.setattr(ws, "ollama_answer",
                            mock.Mock(side_effect=Exception("HTTP Error 400")))
        out = ws.web_answer("Windows 11 最新版本号")
        assert out["kind"] == "model_failed", "两次失败必须如实报不崩溃"
        assert "sources" not in out, "模型失败不许甩来源"
        assert "400" in out.get("error", "") or "超限" in out.get("error", "")

    def test_model_says_no_drops_sources(self, monkeypatch, tmp_path):
        monkeypatch.setattr(ws, "_AUDIT", str(tmp_path / "a.jsonl"))
        monkeypatch.setattr(ws, "fetch_source", lambda name, q: [
            {"title": "t", "url": "http://x/%d" % i, "snippet": "s",
             "source": "360"} for i in range(1, 4)])
        monkeypatch.setattr(ws, "ollama_answer",
                            lambda p: "查到的资料里没有相关内容。")
        out = ws.web_answer("Windows 11 最新版本号")
        assert out["kind"] == "no_results"
        assert "sources" not in out, "模型说没有就不许再列参考来源"

    def test_query_variants_count(self):
        v = ws.query_variants("计划任务 黑框 怎么解决")
        assert v[0] == "计划任务 黑框 怎么解决", "首项必须原句"
        assert len(v) >= 2, "去虚词版必须生成"
        assert any("怎么解决" not in x for x in v[1:]), "去虚词版不含怎么解决"

    def test_title_dedup_same_title_different_url(self, monkeypatch):
        rows = [{"title": "计划任务 黑框 解决方法", "url": "http://a.com/1",
                 "snippet": "内容 A", "source": "360"},
                {"title": "计划任务 黑框 解决方法", "url": "http://b.com/2",
                 "snippet": "内容 B", "source": "CSDN"}]
        monkeypatch.setattr(ws, "fetch_source", lambda name, q: rows)
        sr = ws.search("计划任务 黑框")
        assert len(sr["results"]) == 1, "同标题不同 URL 只留一条"

class TestVerifyClaims:
    """甲案（2026-12-13）：逐句回原文核对——切句/实体/60%阈值/核不过即删/全删no_results。"""

    def test_split_sentences(self):
        s = "第一句。第二句！Third. 最后；换行\n另一段"
        parts = ws._split_sentences(s)
        assert len(parts) >= 4

    def test_entity_extraction(self):
        s = "qwen3 4b 的显存需求是 26340"
        hard, soft, ents = [], [], []
        for tok in ws._ENTITY_RE.findall(s):
            low = tok.lower()
            if low not in ents:
                ents.append(low)
                (hard if re.search(r"[A-Za-z0-9]", tok) else soft).append(low)
        import re as _re
        assert "qwen3" in hard and "4b" in hard and "26340" in hard

    def test_ratio_threshold_pass_and_fail(self):
        mats = [(1, {}, "qwen3 4b 显存 26340MB 起步"), (2, {}, "无关内容完全不同")]
        # 两实体全中 [1] → 核过
        vr = ws.verify_claims("qwen3 4b 显存 26340MB [1]", mats)
        assert vr["kept"] and vr["details"][0]["verdict"].startswith("核过")
        # 一实体不中（Windows 不在材料）→ 比例 2/3=0.67? 用三实体缺二 → 删
        vr = ws.verify_claims("qwen3 4b 显存 26340MB 起步价 [2]", mats)
        assert not vr["kept"]

    def test_fake_sentence_removed(self):
        # 造假定：材料里完全没有"月球背面奶酪工厂"
        mats = [(1, {}, "qwen3 4b 显存 26340MB 起步"), (2, {}, "360 搜索引擎结果")]
        vr = ws.verify_claims("月球背面有一座奶酪工厂 [1]", mats)
        assert vr["kept"] == [] and vr["dropped"] == 1

    def test_all_dropped_means_no_support(self):
        mats = [(1, {}, "毫无关联的正文")]
        vr = ws.verify_claims("月球奶酪工厂 [1] 另一句乱写 [1]", mats)
        assert vr["kept"] == []
