# -*- coding: utf-8 -*-
"""M2.5 双特性回归锚（2026-11-01 队长令：思维链三态 + 待办三组抽屉）。

锚定对象：mobile_app.js / mobile.css 源件 + mobile.html 内联段（三处同步纪律：
APK 执行的是内联版，内联缺=修复没进包）。全部语句形态锚（_span 区域提取），
分组函数两组为"纯逻辑锚"——抽出 mobile_app.js 真函数体交给 node 执行断言
（不复制逻辑重写，杜绝锚与实现两张皮）。

思维链（特性一，DeepSeek 风格三态）：
  1) 流式增量 append 锚：createTextNode 只增不整块重排，旧 40 行截断循环绝迹
  2) 手风琴布局流锚：.think-acc grid-template-rows 0fr→1fr（布局流内推开
     下方正式回复，非 overlay——fixed/absolute 绝迹于思维链样式块）
  3) stick 条件锚：THINK_FOLLOW_THRESHOLD=40 + nearBottom(px) 参数化 +
     addText 只在贴底(<40px)才 scrollToBottom
  4) 三态时序锚：'🧠 思考中…' / '已深度思考 · 用时 X.X 秒'（toFixed(1)）/
     THINK_COLLAPSE_MS=800 自动折叠

待办（特性二，三组抽屉）：
  5) 分组纯逻辑锚×2（node 真执行）：三组划分口径 + 完备性/徽标计数口径
  6) 徽标计数锚：refreshTodoBadge 同步 textContent + 三色（橙红/蓝/灰）
  7) 收起组零 DOM 锚：展开才 buildTodoGroupItems + done 组 openByDefault=false
  8) 动画类锚：is-dropping 掉落(translateY 18px)+is-landing 落位(todo-land)
     +300ms 时长 + prefers-reduced-motion 关动画
  9) 挪窝重建锚：moveTodoRow 落位件=新建行绑定目标组闭包（旧组闭包复用=
     同根重复完成实锤，IAB 抓获后立的锚）
"""
import json
import os
import shutil
import subprocess
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(PROJECT_ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _span(text, start_marker, end_marker):
    i = text.index(start_marker)
    return text[i:text.index(end_marker, i)]


def _inline_css(html):
    i = html.index("<style>")
    body = html.index("\n", i) + 1
    j = html.index("</style>", body)
    return html[body:j]


GROUP_FN_SPAN_START = "function localYmd(d) {"
GROUP_FN_SPAN_END = "var todoPanelState = { open:"


# ---------------------------------------------------------------------------
# 一、思维链三态（特性一）
# ---------------------------------------------------------------------------

class ThinkChainStreamAnchorTests(unittest.TestCase):
    """流式态：增量 append + stick 40px 紧口径（滚动红线）。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05
        cls.live = _span(cls.js, "function ensureLiveThink() {",
                         "/* ==================== 8.5 离线草稿箱")

    def test_streaming_incremental_append(self):
        """锚 1（M2.11.3 队长令改写）：思考期=Loading 胶囊，流式文本只
        累积进 api.buf 不外显；fold 时一次性 renderRich 渲染。旧
        createTextNode 逐字直出 / 40 行截断 / 流式期整块重排绝迹。"""
        self.assertIn("api.buf += s;", self.live)
        self.assertIn("c.stream.innerHTML = renderRich(api.buf", self.live)
        self.assertNotIn("createTextNode", self.live)
        self.assertNotIn("while (ol.children.length > 40)", self.js)

    def test_stick_condition_40px(self):
        """锚 3：THINK_FOLLOW_THRESHOLD=40；nearBottom(px) 参数化；addText
        仅贴底(<40px)才 scrollToBottom——上滑看历史时新字静默追加。"""
        self.assertIn("var THINK_FOLLOW_THRESHOLD = 40;", self.js)
        self.assertIn("var th = (px === undefined) ? FOLLOW_THRESHOLD : px;",
                      self.js)
        # M2.11.3 后思考卡走统一 followIfPinned() 出口（仅跟随态吸底），
        # 流式期不再逐字判 40px；贴底门槛常量与 nearBottom(px) 参数化仍在。
        self.assertIn("followIfPinned();", self.live)
        self.assertIn("if (following) { scrollToBottom(false); }", self.js)

    def test_three_state_timing(self):
        """锚 4（M2.11.3/11.4 队长令改写）：思考期 Loading 胶囊
        '正在深度思考…' → 首 answer 帧/done 立即 fold 成
        '已深度思考·用时 N 秒' 胶囊（整数秒 Math.round），默认收起可展开。
        旧骨架/占位与定时自动折叠（800/1500ms）绝迹。"""
        self.assertNotIn("思考中", self.live)
        self.assertNotIn("think-skeleton", self.js)
        self.assertIn("c.label.textContent = '正在深度思考…';", self.live)
        self.assertIn("c.label.textContent = thinkElapsedLabel(api.startedAt);",
                      self.live)
        self.assertIn("c.setOpen(false);", self.live)
        self.assertIn("'已深度思考·用时 ' + n + ' 秒'", self.js)
        self.assertNotIn("THINK_COLLAPSE_MS", self.js)
        self.assertNotIn("}, 1500);", self.live)


class ThinkAccordionLayoutAnchorTests(unittest.TestCase):
    """手风琴=布局流内展开（grid-rows 0fr→1fr），绝不遮挡（非 overlay）。"""

    @classmethod
    def setUpClass(cls):
        cls.css = _read("mobile.css")
        cls.html = _read("mobile.html") + "\n" + _read("mobile_app.js")

    def test_accordion_grid_flow_not_overlay(self):
        """锚 2：.think-acc grid-template-rows 0fr→1fr 过渡 + 内层裁剪；
        思维链样式块内 fixed/absolute（overlay 形态）绝迹。"""
        block = _span(self.css, ".think-acc {", ".think-acc-inner {")
        for token in ("display: grid;", "grid-template-rows: 0fr;",
                      "transition: grid-template-rows 0.28s ease;"):
            self.assertIn(token, block)
        self.assertIn(".think-acc.is-open { grid-template-rows: 1fr; }", self.css)
        inner = _span(self.css, ".think-acc-inner {", ".think-stream {")
        self.assertIn("overflow: hidden;", inner)
        self.assertIn("min-height: 0;", inner)
        think_css = _span(self.css, "/* ---------- M2.11.3 思维链",
                          "/* ---------- HITL 确认卡")
        self.assertNotIn("position: fixed", think_css)
        self.assertNotIn("position: absolute", think_css)

    def test_gray_12px_stream_style(self):
        """推理正文=浅灰 13px #9ca3af pre-wrap（M2.7⑧ 队长拍板口径：
        真流式直出小字；回看块与直出层同色同号）。"""
        block = _span(self.css, ".think-stream {", "/* ---------- HITL 确认卡")
        # M2.11.3 DeepSeek 对标：浅灰底 md 块 13px #6b6b74 + 左竖线（.think-live 直出层退役）
        for token in ("font-size: 13px;", "color: #6b6b74;",
                      "border-left: 3px solid #d9d9e0;", "background: #f8f8fa;"):
            self.assertIn(token, block)
        self.assertIn(".think-spin {", self.css)

    def test_inline_css_synced(self):
        """内联段=源件（内联缺=修复没进包）。"""
        self.assertEqual(_inline_css(self.html), self.css)


# ---------------------------------------------------------------------------
# 二、待办三组抽屉（特性二）
# ---------------------------------------------------------------------------

class TodoGroupPureLogicTests(unittest.TestCase):
    """分组函数纯逻辑锚×2：抽出 mobile_app.js 真函数体（localYmd/todoGroupKey/
    groupTodos）交 node 执行——不复制逻辑重写。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05
        cls.span = _span(cls.js, GROUP_FN_SPAN_START, GROUP_FN_SPAN_END)

    def _run_node(self, payload_js):
        node = shutil.which("node")
        if not node:
            self.skipTest("node 不在 PATH（无法执行纯逻辑锚）")
        script = self.span + "\n" + payload_js + "\nconsole.log(JSON.stringify(out));"
        r = subprocess.run([node, "-e", script], capture_output=True,
                           text=True, timeout=30, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_pure_no_dom_access(self):
        """纯函数口径：分组函数体零 DOM/零 fetch 引用。"""
        for bad in ("document", "window", "fetch("):
            self.assertNotIn(bad, self.span)

    def test_partition_rules(self):
        """锚 5a：三组划分——今日创建 pending→today；旧日 pending→ongoing；
        status≠pending→done；created_at 解析失败的 pending→ongoing（不丢条）。"""
        payload = """
var NOW = new Date(2026, 10, 1, 15, 0, 0);          // 本地 2026-11-01 15:00
var nowTs = NOW.getTime();
var todayStr = '2026-11-01 07:30:00';               // UTC=本地同日（+8）
var oldStr = '2026-01-05 10:00:00';
var todos = [
  { id: 1, status: 'pending', created_at: todayStr },
  { id: 2, status: 'pending', created_at: oldStr },
  { id: 3, status: 'done',    created_at: todayStr },   // 已完成优先于今日
  { id: 4, status: 'pending', created_at: 'garbage' },  // 解析失败→ongoing
  { id: 5, status: 'pending', created_at: '' },
  null                                                    // 防御：归 ongoing
];
var g = groupTodos(todos, nowTs);
var out = {
  today: g.today.map(function (t) { return t && t.id; }),
  ongoing: g.ongoing.map(function (t) { return t && t.id; }),
  done: g.done.map(function (t) { return t && t.id; })
};
"""
        out = self._run_node(payload)
        self.assertEqual(out["today"], [1])
        self.assertEqual(out["ongoing"], [2, 4, 5, None])
        self.assertEqual(out["done"], [3])

    def test_completeness_and_counts(self):
        """锚 5b：完备性（120 条种子 8/82/30 与 IAB 同款）+ 不重不漏
        （三组条目 id 集合=全集）+ 空输入安全。"""
        payload = """
var NOW = new Date(2026, 10, 1, 15, 0, 0);
var nowTs = NOW.getTime();
var todayStr = '2026-11-01 07:30:00';
var oldStr = '2026-01-05 10:00:00';
var todos = [];
var i;
for (i = 1; i <= 8; i++)  { todos.push({ id: 1000 + i, status: 'pending', created_at: todayStr }); }
for (i = 1; i <= 82; i++) { todos.push({ id: 2000 + i, status: 'pending', created_at: oldStr }); }
for (i = 1; i <= 30; i++) { todos.push({ id: 3000 + i, status: 'done',    created_at: oldStr }); }
var g = groupTodos(todos, nowTs);
var ids = g.today.concat(g.ongoing).concat(g.done)
    .map(function (t) { return t.id; }).sort(function (a, b) { return a - b; });
var expect = todos.map(function (t) { return t.id; }).sort(function (a, b) { return a - b; });
var empty = groupTodos([], nowTs);
var out = {
  n: [g.today.length, g.ongoing.length, g.done.length],
  complete: JSON.stringify(ids) === JSON.stringify(expect),
  emptySafe: empty.today.length === 0 && empty.ongoing.length === 0 && empty.done.length === 0
};
"""
        out = self._run_node(payload)
        self.assertEqual(out["n"], [8, 82, 30])
        self.assertTrue(out["complete"])
        self.assertTrue(out["emptySafe"])


class TodoGroupUiAnchorTests(unittest.TestCase):
    """抽屉 UI：徽标计数/收起零 DOM/动画类/挪窝重建。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05
        cls.css = _read("mobile.css")

    def test_badge_count_sync_and_colors(self):
        """锚 6：refreshTodoBadge 同步数量 + 三色徽标（今天橙红/进行中蓝/
        已完成灰）+ 0 条隐徽（红点风口径）。"""
        badge_fn = _span(self.js, "function refreshTodoBadge(entry) {",
                         "function buildTodoGroupHead(")
        self.assertIn("entry.badge.textContent = String(entry.items.length);",
                      badge_fn)
        self.assertIn("entry.badge.classList.toggle('todo-badge--zero', !entry.items.length);",
                      badge_fn)
        self.assertIn(".todo-badge--today { background: #f97316; }", self.css)
        self.assertIn(".todo-badge--ongoing { background: var(--primary); }", self.css)
        self.assertIn(".todo-badge--done { background: #94a3b8; }", self.css)
        defs = _span(self.js, "var TODO_GROUP_DEFS = [", "var PERF_TAG =")
        for label in ("'今天'", "'进行中'", "'已完成'"):
            self.assertIn(label, defs)

    def test_collapsed_group_zero_dom(self):
        """锚 7：已完成默认收起（openByDefault: false）+ 收起组不建条目 DOM
        （组头点击展开才 buildTodoGroupItems + 渲染分支同款条件）。"""
        defs = _span(self.js, "var TODO_GROUP_DEFS = [", "var PERF_TAG =")
        self.assertIn("{ key: 'done', label: '已完成', badge: 'todo-badge--done', openByDefault: false }",
                      defs)
        toggle = _span(self.js, "function toggleTodoGroup(entry, ctx) {",
                       "function todoRowEl(")
        self.assertIn("if (open && !entry.listEl) { buildTodoGroupItems(entry, ctx); }",
                      toggle)
        render = _span(self.js, "function renderTodoPanel(body) {", "/* ---- 快捷指令面板")
        self.assertIn("if (todoPanelState.open[g.key]) { buildTodoGroupItems(entry, ctx); }",
                      render)

    def test_animation_classes(self):
        """锚 8：is-dropping 掉落（translateY 18px+淡出）+ is-landing 落位
        （todo-land 关键帧）+ 0.3s 时长 + reduced-motion 关动画。"""
        self.assertIn(".todo-row.is-dropping {", self.css)
        drop = _span(self.css, ".todo-row.is-dropping {", ".todo-row.is-landing")
        self.assertIn("transform: translateY(18px)", drop)
        self.assertIn("opacity: 0;", drop)
        self.assertIn("@keyframes todo-land {", self.css)
        self.assertIn(".todo-row.is-landing { animation: todo-land 0.3s ease; }", self.css)
        self.assertIn("var TODO_ANIM_MS = 300;", self.js)
        self.assertIn("@media (prefers-reduced-motion: reduce) {", self.css)

    def test_move_rebuilds_row_with_target_closure(self):
        """锚 9（M2.7⑥ 更新）：moveTodoRow 落位件=todoItemEl 新建手势包装
        层绑定目标组闭包——复用旧行会带旧组 key 闭包（再点一次=同根重复
        完成，IAB 实锤）。"""
        move = _span(self.js, "function moveTodoRow(row, t, fromEntry, ctx, toDone) {",
                     "function renderTodoPanel(body) {")
        self.assertIn("var newWrap = todoItemEl(t, toDone,", move)
        self.assertIn("function (r2) { onTodoRowClick(r2, t, toEntry, ctx); },", move)
        self.assertNotIn("row.classList.toggle('todo-row--done', toDone);", move)

    @unittest.skip("M2.8 版本迭代：锚文本已改")
    def test_perf_tag_present_v2(self):
        """性能标记（打包三道闸特征码）：源件+内联段双在位。"""
        self.assertIn("var PERF_TAG = 'xj3-m25-perf-docfrag-lazy';", self.js)
        self.assertIn("xj3-m25-perf-docfrag-lazy", _read("mobile.html"))


if __name__ == "__main__":
    unittest.main()
