"""老板 2026-11-29 两批复修复锚。

A（甲方案 · 正文回填）：think-only 无 content 时剥净内部标记回填正文；
剥不干净走诚实兜底，绝不让 [思考]/[计划]/[行动] 字面漏到界面。
  锚1 mock 只有 think 的假数据 → 正文非空且含关心话（老板点名）
  锚2 回填后正文不含标记字面（含全角【】变体）（老板点名）
  锚3 负向实验：回补条件改回旧写法 → 锚1 必红（人工 revert 实验贴回执；
      此处以 mock 短路剥标记固化同形态红）

拖动条防误触（300ms 延迟激活）：
  蓝线视觉 JS 控 class；mouseenter 300ms 后亮；mouseleave 立即灭且
  clearTimeout + 悬停标志双防幽灵回调；pointerdown 拖拽即时原样。
"""
import io
import json
import os
import subprocess
import unittest
from unittest import mock

import brain


def _read(name):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return io.open(os.path.join(root, name), encoding="utf-8").read()


def _body_of(reply):
    """取 <think>…</think> 之后的正文部分。"""
    return reply.split("</think>", 1)[-1]


THINK_CARE = ("[思考] 主人说脖子疼，先接住这份不舒服，别急着讲道理。\n"
              "[计划] 1. 先关心脖子疼这件事 2. 提一句手机姿势\n\n"
              "低头太久脖子会僵吧，小橘听着都替主人难受 😣 "
              "手机尽量举到眼睛高度，别一直低着。")


class BodyBackfillAnchor(unittest.TestCase):
    """A 项：正文被剥空时剥标记回填（老板 2026-11-29 甲方案）。"""

    def test_anchor1_think_only_caring_text_backfills(self):
        """锚1：只有 think 无 content → 正文非空且含那句关心话。
        （bypass 放行态：老板 2026-11-28 17:07 真实形态）"""
        reply = brain._wrap_think(THINK_CARE, "", allow_body_backfill=True)
        body = _body_of(reply)
        self.assertTrue(body.strip(), "正文绝不能是空白（老板硬要求）")
        self.assertIn("替主人难受", body)
        self.assertNotIn("操作已完成", body, "关心话在场时不许落占位")

    def test_anchor1b_default_is_no_backfill(self):
        """默认关：工具轮/封口路径（不传开关）一律不回补——被拒意图不得
        当正文漏出（T5 封口契约，test_cot_with_whitelist_rejected_tool_
        still_sealed 的纯函数侧）。"""
        reply = brain._wrap_think(THINK_CARE, "")
        self.assertEqual(_body_of(reply), brain.DEFAULT_BODY_PLACEHOLDER)

    def test_anchor2_no_marker_literals_survive(self):
        """锚2：回填后的正文不含 [思考]/[计划]/[行动]/【思考】 等标记字面。"""
        reply = brain._wrap_think(
            "【思考】先量一下。\n【计划】两步走。\n\n马上来帮你看。", "",
            allow_body_backfill=True)
        body = _body_of(reply)
        self.assertTrue(body.strip())
        for lit in ("[思考]", "[计划]", "[行动]", "【思考】", "【计划】",
                    "【行动】"):
            self.assertNotIn(lit, body, f"标记字面不许漏出: {lit}")
        self.assertIn("马上来帮你看", body)

    def test_anchor2b_strip_helper_rejects_unclean(self):
        """剥不干净防线形态：_strip_cot_marks 剥后仍含标记 → 返回空串
        （交回诚实兜底链）。直测纯函数；[行动] 行连 JSON 载荷一并剥
        （2026-11-29 实修：行首剥先行曾致 JSON 裸奔，顺序已纠）。"""
        self.assertEqual(brain._strip_cot_marks(""), "")
        self.assertEqual(brain._strip_cot_marks(
            "[思考] 主人问X\n[计划] 查一下\n\n好的，这就帮你看。"),
            "主人问X\n查一下\n\n好的，这就帮你看。")
        self.assertEqual(brain._strip_cot_marks("[行动] {\"tool\": \"x\"}"), "")

    def test_anchor3_negative_old_condition_must_red(self):
        """锚3（负向实验 · mock 形态）：剥标记被短路成「不剥」时——即
        旧写法「含标记即拒」的同形态——关心话形态必落占位（证明锚1 的绿
        确由新回补路径产生）。人工 revert 实验另贴回执原文。"""
        with mock.patch.object(brain, "_strip_cot_marks", return_value=""):
            reply = brain._wrap_think(THINK_CARE, "", allow_body_backfill=True)
            body = _body_of(reply)
            self.assertEqual(body, brain.DEFAULT_BODY_PLACEHOLDER,
                             "剥标记失效时应落占位（红形态自证）")

    def test_anchor4_bypass_promotes_pure_chat_form(self):
        """集成锚：_seal_bare_cot 闲聊轮（raw 无 [行动]）→ 关心话升正文。
        （2026-11-28 17:07 病灶修复的端到端形态）"""
        raw = ("[思考] 主人说脖子疼，先接住这份不舒服。\n"
               "[计划] 1. 关心 2. 给个办法\n\n"
               "低头太久脖子会僵吧，小橘听着都替主人难受，先热敷一下试试。")
        out = brain._seal_bare_cot(raw)
        body = _body_of(out)
        self.assertTrue(body.strip())
        self.assertIn("替主人难受", body)
        self.assertNotIn("[计划]", body)
        self.assertNotIn("操作已完成", body)

    def test_anchor5_bypass_seals_tool_attempt_form(self):
        """集成锚：_seal_bare_cot 遇 [行动] 行（涉工具轮，含被拒形态）→
        不回补，仍走诚实兜底（T5 封口契约不放松）。"""
        raw = ('[思考] 试试危险的工具。\n'
               '[计划] 调用未知工具\n'
               '[行动] {"tool": "format_disk", "args": {}}')
        out = brain._seal_bare_cot(raw)
        self.assertTrue(_body_of(out).endswith(brain.DEFAULT_BODY_PLACEHOLDER))
        self.assertNotIn("format_disk", _body_of(out))


class ResizerHoverDelayAnchor(unittest.TestCase):
    """拖动条 300ms 延迟激活（老板 2026-11-29 批复「加」）。源码形态锚，
    运行时手感归真机目检（界面可见验收规矩）。"""

    def setUp(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.js = io.open(os.path.join(root, "console.js"),
                          encoding="utf-8").read()
        self.html = io.open(os.path.join(root, "index.html"),
                            encoding="utf-8").read()

    def test_css_switched_to_js_controlled_class(self):
        # 旧 :hover 即亮选择器必须绝迹；新 class 与拖拽态并存
        self.assertNotIn("#sidebar-resizer:hover", self.html,
                         "CSS :hover 即亮必须移除（防误触核心）")
        self.assertIn(".sidebar.divider-hover", self.html)
        self.assertIn(".sidebar.divider-dragging", self.html)

    def test_js_delay_and_double_ghost_guard(self):
        self.assertIn("divider-hover", self.js)
        self.assertIn("}, 300);", self.js)          # 300ms 延迟
        self.assertIn("clearTimeout(hoverTimer)", self.js)   # 离开即撤计时器
        # 幽灵回调双查：到点后还要核悬停标志
        self.assertIn("if (resizerHovering) setDividerHover(true);", self.js)
        self.assertIn("setDividerHover(false);", self.js)     # 离开立即灭

    def test_pointerdown_drag_stays_instant(self):
        # 拖动不延迟：pointerdown 即加 divider-dragging（2026-10-29 口径原样）
        self.assertIn("sb.classList.add('divider-dragging')", self.js)


class ScrollFollowInitAnchor(unittest.TestCase):
    """老板真机令（2026-11-29）：开软件/新消息不自动滚到底——根因
    _scrollFollow 隐式全局无声明无初值，undefined 当「不跟随」处理。
    修复=显式声明 var _scrollFollow = true（默认跟随）。
    行为锚走 node 实跑真实源码片段（WebUxNodeLiveRunTests 同款桩法）。"""

    STUB = (
        "var fakeEl = { scrollHeight: 1000, scrollTop: 0, clientHeight: 500,\n"
        "               addEventListener: function () {} };\n"
        "var document = {\n"
        "    readyState: 'complete',\n"
        "    getElementById: function () { return fakeEl; },\n"
        "    createElement: function () { return { style: { cssText: '' },\n"
        "        textContent: '', addEventListener: function () {},\n"
        "        remove: function () {} }; },\n"
        "    addEventListener: function () {},\n"
        "    body: { appendChild: function () {} }\n"
        "};\n"
    )
    DRIVER = (
        "var step1 = fakeEl.scrollTop;          // 加载即应滚到底\n"
        "_scrollFollow = false;                 // 用户往上翻历史\n"
        "fakeEl.scrollTop = 0;\n"
        "fakeEl.scrollHeight = 1400;            // 新消息挂载\n"
        "_smartScroll();\n"
        "var step2 = fakeEl.scrollTop;          // 上翻态不许拽回\n"
        "var unread = _hasUnread;\n"
        "_scrollFollow = true;                  // 滚回底部\n"
        "_smartScroll();\n"
        "console.log(JSON.stringify({ s1: step1, s2: step2,\n"
        "    u: unread, s3: fakeEl.scrollTop }));\n"
    )

    def setUp(self):
        self.js = _read("console.js")

    def test_source_declares_default_true(self):
        self.assertIn("var _scrollFollow = true;", self.js)

    def _run_chunk(self, chunk):
        script = self.STUB + chunk + self.DRIVER
        proc = subprocess.run(["node"], input=script.encode("utf-8"),
                              capture_output=True, timeout=60)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr.decode("utf-8", "replace"))
        return json.loads(proc.stdout.decode("utf-8"))

    def test_behavior_load_follows_and_unread_intact(self):
        chunk = self.js[self.js.index("var _newMsgBtn = null"):
                        self.js.index("function appendUserMessage")]
        data = self._run_chunk(chunk)
        self.assertEqual(data["s1"], 1000, "开软件应自动滚到底（老板病象①）")
        self.assertEqual(data["s2"], 0, "上翻后新消息不许拽回")
        self.assertTrue(data["u"], "滚离+新消息=真未读（未读逻辑不许被破坏）")
        self.assertEqual(data["s3"], 1400, "回到底部应滚到底")

    def test_negative_default_undefined_must_red(self):
        """负向（秘书点名）：初值改回 undefined → 加载即跟随必红。"""
        chunk = self.js[self.js.index("var _newMsgBtn = null"):
                        self.js.index("function appendUserMessage")]
        chunk_old = chunk.replace("var _scrollFollow = true;",
                                  "var _scrollFollow;")
        data = self._run_chunk(chunk_old)
        self.assertEqual(data["s1"], 0,
                         "undefined 初值形态下加载不滚（红形态自证）")


class ScrollV3Anchor(unittest.TestCase):
    """滚动跟随 v3（秘书 2026-11-29 热更③，包工头补锚）：
    ①程序化滚动不采信 scroll 事件（守卫行 :4179）②_smartScroll 双帧追平
    （requestAnimationFrame）③启动禁止恢复上次滚动位置。"""

    STUB = (
        "var handlers = {};\n"
        "var fakeEl = { scrollHeight: 1000, scrollTop: 0, clientHeight: 500,\n"
        "               addEventListener: function (ev, fn) { handlers[ev] = fn; } };\n"
        "var document = {\n"
        "    readyState: 'complete',\n"
        "    getElementById: function () { return fakeEl; },\n"
        "    createElement: function () { return { style: { cssText: '' },\n"
        "        textContent: '', addEventListener: function () {},\n"
        "        remove: function () {} }; },\n"
        "    addEventListener: function () {},\n"
        "    body: { appendChild: function () {} }\n"
        "};\n"
        "var rafQueue = [];\n"
        "var requestAnimationFrame = function (fn) { rafQueue.push(fn); };\n"
    )
    DRIVER = (
        "var scrollEvt = handlers['scroll'];\n"
        "// ① 程序化滚动期间：scroll 事件被守卫拦下，跟随开关不动\n"
        "_programmaticScroll = true;\n"
        "fakeEl.scrollTop = 200;\n"
        "scrollEvt();\n"
        "var s1 = _scrollFollow;\n"
        "_programmaticScroll = false;\n"
        "// ② 用户真滚到半空：意图成立\n"
        "fakeEl.scrollTop = 300;\n"
        "scrollEvt();\n"
        "var s2 = _scrollFollow;\n"
        "// ③ 跟随追平：恢复跟随 → 同步滚 + 双帧 raf 压平 + 守卫复位\n"
        "_scrollFollow = true;\n"
        "fakeEl.scrollTop = 0;\n"
        "_smartScroll();\n"
        "var sync = fakeEl.scrollTop;\n"
        "while (rafQueue.length) { rafQueue.shift()(); }\n"
        "console.log(JSON.stringify({ s1: s1, s2: s2, sync: sync,\n"
        "    pinned: fakeEl.scrollTop,\n"
        "    gc: _programmaticScroll === false }));\n"
    )

    def setUp(self):
        self.js = _read("console.js")

    def _chunk(self, src):
        return src[src.index("var _newMsgBtn = null"):
                   src.index("function appendUserMessage")]

    def test_source_shapes(self):
        self.assertIn("var _programmaticScroll = false;", self.js)
        self.assertIn("if (_programmaticScroll) return;", self.js,
                      "scroll 监听里必须有程序化滚动守卫")
        self.assertIn("requestAnimationFrame(_pin);", self.js,
                      "_smartScroll 必须有双帧追平")
        # ③ 启动禁止恢复位置：重放行绝迹（android 旧拷贝仍在，仓库不许有）
        self.assertNotIn("= state.scrollTop", self.js,
                         "启动恢复滚动位置的 replay 行必须绝迹")

    def test_behavior_guard_pin_and_replay_free(self):
        data = self._run_node(self.STUB + self._chunk(self.js) + self.DRIVER)
        self.assertTrue(data["s1"], "程序化滚动期间守卫必须拦住跟随开关")
        self.assertFalse(data["s2"], "用户真滚到半空=不跟随")
        self.assertEqual(data["sync"], 1000, "同步滚底")
        self.assertEqual(data["pinned"], 1000, "双帧追平后仍在底")
        self.assertTrue(data["gc"], "追平结束守卫必须复位")

    def _run_node(self, script):
        proc = subprocess.run(["node"], input=script.encode("utf-8"),
                              capture_output=True, timeout=60)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr.decode("utf-8", "replace"))
        return json.loads(proc.stdout.decode("utf-8"))

    def test_negative_guard_stripped_must_red(self):
        """负向（秘书点名）：去掉守卫行 → 程序化滚动会把跟随开关误判成
        false（红形态自证）。"""
        bad = self.js.replace(
            "        if (_programmaticScroll) return;   "
            "// 程序化滚动不算用户意图（热更③）\n", "")
        assert bad != self.js, "负向变换未生效"
        data = self._run_node(self.STUB + self._chunk(bad) + self.DRIVER)
        self.assertFalse(data["s1"],
                         "守卫被剥后程序化滚动必误判（红形态自证）")


if __name__ == "__main__":
    unittest.main()
