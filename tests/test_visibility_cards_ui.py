# -*- coding: utf-8 -*-
"""批176 阶段二 · 界面可见性两张卡的前端锚（作息 / 记忆备份）。

老板立的规矩：功能在界面上看不到就不算完成。本锚锁死四件事：
  ① 两张卡都在「小橘监控」区、且在本轮新卡里排在能用之前（面板一开就看得到）；
  ② 数据只来自两个只读接口，前端零计算、零写入（禁出现任何触发备份的路径）；
  ③ 渲染函数与调用点同一闭包链（顶层 4 空格，与 renderDutyInto 同层）；
  ④ 空态/失败态有人说人话，不白屏；图标不引 Emoji（本卡无图标，靠 buildToolCard）。

白天上产时把本文件搬到 tests/test_visibility_cards_ui.py。
"""
import os
import re
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read_console():
    """默认读仓库 console.js；设 XJ3_CONSOLE_JS 可指向 .scratch 预览件做干跑。"""
    path = os.environ.get("XJ3_CONSOLE_JS") or os.path.join(PROJECT_ROOT, "console.js")
    with open(path, encoding="utf-8") as f:
        return f.read()


def _read_backend():
    with open(os.path.join(PROJECT_ROOT, "xiaoju3_dashboard.py"), encoding="utf-8") as f:
        return f.read()


class VisibilityCardsUIAnchors(unittest.TestCase):
    """两张卡的入口 / 数据源 / 作用域 / 人话四重锚。"""

    def test_rhythm_card_exists_in_monitor_grid(self):
        js = _read_console()
        self.assertIn("buildToolCard('作息'", js, "小工具面板缺「作息」卡片")
        i_rhythm = js.index("buildToolCard('作息'")
        i_pro = js.index("buildToolCard('主动性监控'")
        self.assertLess(i_pro, i_rhythm, "作息卡应排在已知可用的主动性监控之后，同一区")

    def test_memory_sync_card_exists(self):
        js = _read_console()
        self.assertIn("buildToolCard('记忆备份'", js, "小工具面板缺「记忆备份」卡片")
        self.assertIn("renderMemorySyncInto", js, "记忆备份渲染函数缺失")

    def test_consumes_only_readonly_apis(self):
        js = _read_console()
        self.assertIn("fetch('/api/rhythm/profile')", js, "未接只读接口 /api/rhythm/profile")
        self.assertIn("fetch('/api/memory/sync/status')", js, "未接只读接口 /api/memory/sync/status")
        # 界面永不触发写入：不许出现任何跑回传的调用
        for forbidden in ("/api/memory/sync/run", "memory_sync.py", "sync/apply"):
            self.assertNotIn(forbidden, js, "界面出现写入/触发备份路径：%s" % forbidden)
        # 只读台账的语义必须写在界面上，防以后有人加按钮
        self.assertIn("界面不会触发写入", js, "卡片未声明只读语义")

    def test_render_fns_are_top_level_scope(self):
        """渲染函数必须与调用点同一闭包链：4 空格行首，与 renderDutyInto 同层。"""
        js = _read_console()
        for fn in ("renderDutyInto", "renderRhythmInto", "renderMemorySyncInto"):
            lines = [ln for ln in js.split("\n") if ln.lstrip().startswith("function %s(" % fn)]
            self.assertEqual(len(lines), 1, "%s 定义应唯一" % fn)
            indent = len(lines[0]) - len(lines[0].lstrip())
            self.assertEqual(indent, 4, "%s 缩进 %d 空格，不在顶层闭包（应为 4）" % (fn, indent))
        # 调用点必须在 buildToolCard 回调里，函数定义不得嵌进别函数内部
        self.assertIn("renderRhythmInto(rhythmBody)", js)
        self.assertIn("renderMemorySyncInto(memSyncBody)", js)

    def test_human_readable_states(self):
        js = _read_console()
        i = js.index("function renderRhythmInto")
        body = js[i:i + 3200]
        self.assertIn("reason", body, "缺 ok:false 的人话 reason 展示")
        self.assertIn("此刻", body, "缺『此刻会不会打扰』的人话结论")
        i2 = js.index("function renderMemorySyncInto")
        body2 = js[i2:i2 + 3200]
        self.assertIn("reason", body2, "缺台账缺失时的人话 reason")
        self.assertIn("上次备份", body2, "缺台账末行的人话结论")
        self.assertIn("总库", body2, "缺两库条数对照")
        # 禁 Emoji 凑图标，禁术语堆砌
        for emoji in ("🕐", "📊", "🧠", "💾"):
            self.assertNotIn(emoji, body + body2, "渲染函数禁用 Emoji：%s" % emoji)


class MemorySyncTotalAnchors(unittest.TestCase):
    """条数取值锚（2026-11-20 实测事故）：卡片曾显示「本机 0 条 · 总库 0 条」。

    根因：`_hindsight_bank_total` 用了模块级 json，而本模块从未 import json，
    NameError 被 except 吞掉 → 恒返回 None。两条锚锁死：
      ① 函数体内必须局部 import json（防有人把局部导入删了）；
      ② 路由必须有台账兜底数字（防 Hindsight 抽风时卡片显示 0 条）。
    """

    def test_hindsight_total_imports_json_locally(self):
        src = _read_backend()
        i = src.index("def _hindsight_bank_total(")
        body = src[i:i + 900]
        self.assertIn("import json", body,
                      "_hindsight_bank_total 必须局部 import json（模块级没有 json）")
        self.assertNotIn("j = json.loads", body,
                         "不得直接调用模块级 json（会 NameError 被吞）")

    def test_route_falls_back_to_ledger_numbers(self):
        src = _read_backend()
        i = src.index("def api_memory_sync_status(")
        body = src[i:i + 2200]
        self.assertIn("source_total", body)
        self.assertIn("target_after", body,
                      "缺台账兜底：Hindsight 取不到时要用台账里的历史条数")
        self.assertIn("data[\"source_total\"]", body)


if __name__ == "__main__":
    unittest.main(verbosity=2)