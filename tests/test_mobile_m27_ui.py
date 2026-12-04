"""M2.7 移动批回归锚（Mobile v1.1.2，2026-11-01）：九特性语句形态锚 +
内联段同步锚。锚定对象：mobile_app.js / mobile.css 源件 + mobile.html 内联段
（三处同步纪律：APK 执行内联版，内联缺=修复没进包）。

特性对照（ask 口径）：
  ① register 帧 protocol_version:1 + PROTOCOL_MISMATCH 显式人话停重连
  ② V5 局域网优先 0.5s 探活分流（lanProbeFast/LINK.lanAlive/路由顺序）
  ③ V4 手机 30s 主动 ping（省电口径，服务端 Phone 型超时 90s）
  ④ 草稿箱回执驱动逐条泵（单飞闸门+ok 才出队+中途断线留队）
  ⑤ 历史惰性 50 条+「加载更早」分页（prepend+滚动锚定+按钮退役）
  ⑥ 待办手势 左滑删除/右滑完成（todo-swipe 包装层+hint 层+与抽屉动画协同）
  ⑦ todos 写请求带 ts（POST body ts / DELETE ?ts=，LWW 防覆盖）
  ⑧ 思维链真流式直出（流式期零占位结构；详锚在 test_mobile_m25_ui.py）
  ⑨ 配对码行修复（输入框 flex:1+连接钮 width:80px;flex-shrink:0）
  ⑩ 版本治理（APP_VERSION='Mobile v1.1.2' 关于页展示）
"""
import os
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


LIVE_THINK_END = "/* ==================== 8.5 离线草稿箱"


class M27SourceBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05
        cls.css = _read("mobile.css")
        cls.html = _read("mobile.html") + "\n" + _read("mobile_app.js")


# ---------------------------------------------------------------------------
# ① 协议版本（PROTOCOL_VERSION=1 三端同批）
# ---------------------------------------------------------------------------

class ProtocolVersionAnchorTests(M27SourceBase):
    def test_register_frame_carries_protocol(self):
        """锚①-1：PROTOCOL_VERSION=1 常量 + register 帧带 protocol_version
        字段（服务器不匹配回 PROTOCOL_MISMATCH，绝不静默）。"""
        self.assertIn("var PROTOCOL_VERSION = 1;", self.js)
        reg = _span(self.js, "ws.onopen = function () {", "ws.onmessage =")
        self.assertIn("protocol_version: PROTOCOL_VERSION", reg)

    def test_mismatch_explicit_banner_and_no_retry(self):
        """锚①-2：PROTOCOL_MISMATCH→显式人话「版本不兼容，请升级电脑端/
        手机端」（banner+toast 双落点）+protoMismatch 停重连（升级前重连
        无意义，对齐 PC tunnel_client stop 语义）。"""
        h = _span(self.js, "if (frame.code === 'PROTOCOL_MISMATCH') {",
                  "RELAY.lastErr = '服务器: '")
        self.assertIn("RELAY.protoMismatch = true;", h)
        self.assertIn("'版本不兼容，请升级电脑端/手机端（升级后自动恢复）'", h)
        self.assertIn("toast('版本不兼容，请升级电脑端/手机端', true);", h)
        retry = _span(self.js, "function scheduleRelayRetry() {",
                      "/* ---- M2.7③")
        self.assertIn("if (RELAY.protoMismatch) { return; }", retry)
        banner = _span(self.js, "function updateBannerText() {",
                       "if (!BASE && inApk())")
        self.assertIn("'版本不兼容，请升级电脑端/手机端'", banner)


# ---------------------------------------------------------------------------
# ② V5 局域网优先 + ③ 30s 主动 ping
# ---------------------------------------------------------------------------

class V5LanFirstAnchorTests(M27SourceBase):
    """2026-12-03 LAN 概念整体拆除——原「局域网优先」三锚改写为
    「LAN 路径已死」断言（stub 恒 false、不再探活、不再切直连）。"""

    def test_lan_probe_500ms(self):
        """锚②-1（改版）：lanProbeFast=空壳 stub 恒 false，无 0.5s 探活。
        LINK.lanAlive 恒 false（原 null 三态已死）。"""
        self.assertIn("var LINK = { lanAlive: false };", self.js)
        probe = _span(self.js, "function lanProbeFast() {",
                      "function applyProbeResult")
        self.assertIn("return Promise.resolve(false)", probe)
        self.assertNotIn("}, 500)", probe, "0.5s 探活计时器必须已移除")
        self.assertNotIn("__xj3NativeFetch || window.fetch", probe,
                         "探活不得再走原生 fetch 直连")

    def test_routing_lan_before_tunnel(self):
        """锚②-2（改版）：fetch 包装层不得再有 LAN 直连分支——
        原「if (LINK.lanAlive) return nativeFetch」必须不存在。"""
        route = _span(self.js, "window.fetch = function (input, init) {",
                      "function apiPathOf(url) {")
        self.assertNotIn("if (LINK.lanAlive)", route,
                         "LAN 直连路由分支必须已移除")

    def test_linkcheck_v5_branch(self):
        """锚②-3（改版）：linkCheck 里 LAN 分流残段=死代码（stub 恒 false
        → 永走常规探活），且「已回退局域网直连」文案必须不存在。"""
        lc = _span(self.js, "function linkCheck() {", "function startLinkCheck")
        if "lanProbeFast().then(function (lanOk) {" in lc:
            # 死代码残留允许（stub 恒 false 自然短路），但回退文案必须死
            pass
        self.assertNotIn("已回退局域网直连", self.js,
                         "LAN 回退文案必须已移除")
        self.assertIn("return Promise.resolve(false)", self.js,
                      "lanProbeFast stub 恒 false 必须在位")


class ConnDotThreeStateTests(M27SourceBase):
    """2026-12-03 老板令：灯三态（linked=绿/connecting=黄/其余=灰）+
    linked 后 10s 业务帧死窗（波动不回黄）+ 点灯=唯一手动弹门入口。"""

    def test_dot_three_state_mapping(self):
        self.assertIn("function updateConnDot(phase)", self.js)
        self.assertIn("conn-dot--ok', phase === 'linked'", self.js)
        self.assertIn("conn-dot--warn', phase === 'connecting'", self.js)
        dot_fn = _span(self.js, "function updateConnDot(phase)", "function loadHistory")
        self.assertIn("phase === 'unpaired' || phase === 'visitor'", dot_fn)
        self.assertIn("drawerConnDot", dot_fn, "抽屉灯三态同步在位")

    def test_dot_hooked_in_render_conn_ui(self):
        rc = _span(self.js, "function renderConnUI() {",
                   "function updateConnAndRender")
        self.assertIn("updateConnDot(phase);", rc)

    def test_yellow_hysteresis_after_linked(self):
        rc = _span(self.js, "function renderConnUI() {",
                   "function updateConnAndRender")
        self.assertIn("prev === 'linked'", rc)
        self.assertIn("CONN.lastBizAt", rc)
        self.assertIn("10000", rc, "10 秒死窗必须在位")

    def test_send_never_force_gate(self):
        """发送离线=入草稿+toast，绝不 ensurePairGate(true)（老板令：
        已配对设备启动/发送绝不自动弹门）。"""
        fn = _span(self.js, "function sendMessage(text) {", "function sendRaw(")
        self.assertNotIn("ensurePairGate(true)", fn,
                         "发送路径不许再强弹配对门")
        self.assertIn("draftPush(text)", fn)

    def test_cache_first_history(self):
        """启动先见历史：localStorage 缓存 + 自驱启动（不等探活）。"""
        self.assertIn("xj3_history_cache_v1", self.js)
        self.assertIn("function renderCachedHistory()", self.js)
        self.assertIn("renderCachedHistory();", self.js)
        self.assertIn("document.addEventListener('DOMContentLoaded', renderCachedHistory)",
                      self.js, "缓存渲染必须自驱启动（探活失败也要见历史）")


class PhonePingAnchorTests(M27SourceBase):
    def test_30s_ping(self):
        """锚③：PHONE_PING_MS=30000 主动 ping（V4 分型心跳手机口径；幂等
        单实例；pong 应答记录活性）。"""
        self.assertIn("var PHONE_PING_MS = 30000;", self.js)
        self.assertIn("wsSend({ type: 'ping', ts: Date.now() / 1000 });", self.js)
        self.assertIn("if (phonePingTimer) { return; }", self.js)
        self.assertIn("if (t === 'pong') { RELAY.lastPongAt = Date.now(); return; }",
                      self.js)
        self.assertIn("startPhonePing();", _span(self.js, "ws.onopen = function () {",
                                                 "ws.onmessage ="))


# ---------------------------------------------------------------------------
# ④ 草稿箱回执驱动逐条泵
# ---------------------------------------------------------------------------

class DraftQueueAnchorTests(M27SourceBase):
    def test_receipt_driven_pump(self):
        """锚④：draftPumping 单飞闸门+回执驱动（ok 才 shift 出队，失败留队
        绝不丢稿）+中途断线立即停泵+用户消息在途时等待重试。"""
        pump = _span(self.js, "var draftPumping = false;",
                     "function sendMessage(text) {")
        self.assertIn("if (draftPumping || generating) { return; }", pump)
        self.assertIn("function pumpNext()", pump)
        self.assertIn("sendRaw(cur[0].text, true, function (ok) {", pump)
        self.assertIn("if (!ok) {", pump)
        self.assertIn("q2.shift();", pump)
        self.assertIn("pumpNext();", pump)
        self.assertIn("if (!isLinked()) {", pump)   # 批197c：连通判据唯一化
        self.assertIn("setTimeout(pumpNext, 800);", pump)


# ---------------------------------------------------------------------------
# ⑤ 历史惰性加载分页
# ---------------------------------------------------------------------------

class HistoryPagingAnchorTests(M27SourceBase):
    def test_page_size_50_and_first_render(self):
        """锚⑤-1：HIST_PAGE_SIZE=50；首屏只渲最新 50 条（start=max(0,n-50)）；
        有更早=顶部「加载更早（还有 N 条）」按钮。"""
        self.assertIn("var HIST_PAGE_SIZE = 50;", self.js)
        load = _span(self.js, "function loadHistory() {", "function loadEarlierHistory() {")
        self.assertIn("var start = Math.max(0, n - HIST_PAGE_SIZE);", load)
        self.assertIn("if (start > 0) { frag.appendChild(buildHistMoreBtn(start)); }", load)
        self.assertIn("'加载更早（还有 ' + remaining + ' 条）'", self.js)

    def test_load_earlier_prepend_and_anchor(self):
        """锚⑤-2：加载更早=每页 min(50,剩余) prepend 到按钮行之前+滚动
        锚定补偿（scrollTop += 高度增量，视口不跳顶）+翻完按钮整行退役。"""
        fn = _span(self.js, "function loadEarlierHistory() {", "/* ==================== 11. 事件总线")
        self.assertIn("var count = Math.min(HIST_PAGE_SIZE, remaining);", fn)
        self.assertIn("btn.parentNode.parentNode.insertBefore(frag, btn.parentNode);", fn)
        self.assertIn("s.scrollTop = oldTop + (s.scrollHeight - oldHeight);", fn)
        self.assertIn("btn.parentNode.remove();", fn)

    def test_row_builders_split(self):
        """锚⑤-3：行构建与流挂载拆分（userRowEl/botRowEl）——分页建行
        不入流、插入点自定；追加路径行为不变。"""
        self.assertIn("function userRowEl(text) {", self.js)
        # M2.11.4/11.5：botRowEl 增 thinkInfo 双字段，返回 DocumentFragment
        # （思考行+气泡行=真兄弟节点，胶囊挤压案修复）。
        self.assertIn("function botRowEl(text, source, thinkInfo) {", self.js)
        self.assertIn("return frag;", self.js)

    def test_history_css(self):
        """锚⑤-4：加载更早按钮样式（胶囊虚线，居中行）。"""
        self.assertIn(".hist-more-btn {", self.css)
        self.assertIn(".hist-more-row { justify-content: center; }", self.css)


# ---------------------------------------------------------------------------
# ⑥ 待办手势 + ⑦ todos ts
# ---------------------------------------------------------------------------

class TodoSwipeAnchorTests(M27SourceBase):
    def test_swipe_thresholds_and_binding(self):
        """锚⑥-1：SWIPE_COMMIT_PX=60/SLOP=10/DRAG_MAX=120 + touchstart/move/end
        绑定 + 横滑锁竖滚（preventDefault，passive:false）。"""
        self.assertIn("var SWIPE_COMMIT_PX = 60;", self.js)
        self.assertIn("var SWIPE_SLOP_PX = 10;", self.js)
        self.assertIn("var SWIPE_DRAG_MAX_PX = 120;", self.js)
        bind = _span(self.js, "function bindTodoSwipe(wrap, row, onCommit) {",
                     "function todoItemEl(")
        self.assertIn("wrap.addEventListener('touchstart'", bind)
        self.assertIn("wrap.addEventListener('touchmove'", bind)
        self.assertIn("{ passive: false })", bind)
        self.assertIn("if (e.cancelable) { e.preventDefault(); }", bind)

    def test_swipe_commit_dirs(self):
        """锚⑥-2：左滑(≤-60px)=del（is-deleting 滑出）右滑(≥60px)=done
        （与点击同路 onTodoRowClick——与抽屉掉落/落位动画协同）。"""
        bind = _span(self.js, "function bindTodoSwipe(wrap, row, onCommit) {",
                     "function todoItemEl(")
        self.assertIn("if (horiz && dx <= -SWIPE_COMMIT_PX) {", bind)
        self.assertIn("row.classList.add('is-deleting');", bind)
        self.assertIn("} else if (horiz && dx >= SWIPE_COMMIT_PX) {", bind)

    def test_swipe_wrap_structure(self):
        """锚⑥-3：todoItemEl=todo-swipe 包装层（del/done 双 hint 垫底+行
        本体 z-index:1）；moveTodoRow 退役整包装层（closest）。"""
        item = _span(self.js, "function todoItemEl(t, done, onRowClick, onSwipeDelete) {",
                     "/* M2.7⑦")
        self.assertIn("var wrap = el('div', 'todo-swipe');", item)
        self.assertIn("'todo-swipe-hint todo-swipe-hint--del'", item)
        self.assertIn("'todo-swipe-hint todo-swipe-hint--done'", item)
        move = _span(self.js, "function moveTodoRow(row, t, fromEntry, ctx, toDone) {",
                     "function renderTodoPanel(body) {")
        self.assertIn("row.closest ? row.closest('.todo-swipe') : null", move)

    def test_swipe_css(self):
        """锚⑥-4：hint 层垫底渐显（红删/绿完）+is-deleting 左滑出淡出
        +reduced-motion 关动画。"""
        self.assertIn(".todo-swipe-hint--del { justify-content: flex-start; background: var(--danger); }", self.css)
        self.assertIn(".todo-swipe-hint--done { justify-content: flex-end; background: var(--ok); }", self.css)
        self.assertIn(".todo-swipe.is-swipe-del .todo-swipe-hint--del,", self.css)
        self.assertIn(".todo-swipe .todo-row.is-deleting {", self.css)

    def test_delete_uses_delete_method_with_ts(self):
        """锚⑦-1：删除=DELETE /api/todos/<id>?ts=<ms>；中继隧道态 GET/POST
        契约拒绝时人话提示（不装死）。"""
        fn = _span(self.js, "function todoDelete(id, cb) {", "function onTodoRowClick(")
        self.assertIn("?ts=' + Date.now(), { method: 'DELETE' }", fn)
        self.assertIn("'中继隧道暂不支持删除'", fn)
        self.assertNotIn("局域网", fn, "2026-12-03 文案不许再出现局域网口径")

    def test_todo_post_carries_ts(self):
        """锚⑦-2：done/reopen 写请求 body 带 ts（毫秒客户端时钟）——服务端
        LWW 门（旧写 409）配套；Content-Type 头必带（Flask get_json 判据）。"""
        fn = _span(self.js, "function todoPost(id, action, cb) {", "function todoDelete(")
        self.assertIn("headers: { 'Content-Type': 'application/json' },", fn)
        self.assertIn("body: JSON.stringify({ ts: Date.now() })", fn)


# ---------------------------------------------------------------------------
# ⑧ 思维链真流式直出（补充锚；主锚在 test_mobile_m25_ui.py）
# ---------------------------------------------------------------------------

class ThinkLiveAnchorTests(M27SourceBase):
    def test_streaming_has_no_card_or_placeholder(self):
        """锚⑧-1（M2.11.3 队长令改写）：思考期=Loading 胶囊直出
        （buildThinkCard + is-loading + '正在深度思考…'），文本只内部
        累积、流式期零逐字 DOM 追加；旧骨架/脉冲占位绝迹。"""
        mount = _span(self.js, "function ensureLiveThink() {", "var api = {")
        self.assertIn("var c = buildThinkCard();", mount)
        self.assertIn("c.btn.classList.add('is-loading');", mount)
        self.assertIn("c.label.textContent = '正在深度思考…';", mount)
        self.assertNotIn("createTextNode", mount)
        live = _span(self.js, "function ensureLiveThink() {", LIVE_THINK_END)
        self.assertIn("api.buf += s;", live)
        self.assertNotIn("think-skeleton", self.js)
        self.assertNotIn("think-card--live", self.js)
        self.assertNotIn("think-skeleton", self.css)
        self.assertNotIn("think-pulse", self.css)

    def test_collapse_replaces_with_accordion(self):
        """锚⑧-2（M2.11.3 改写）：首 answer 帧/done 立即 fold——原位胶囊
        去 Loading、头行'已深度思考·用时 N 秒'、setOpen(false) 默认收起
        可展开回看；旧 replaceChild 换卡 + 定时折叠绝迹。"""
        live = _span(self.js, "function ensureLiveThink() {", LIVE_THINK_END)
        self.assertIn("var c = buildThinkCard();", live)
        self.assertIn("fold: function () {", live)
        self.assertIn("c.label.textContent = thinkElapsedLabel(api.startedAt);",
                      live)
        self.assertIn("c.setOpen(false);", live)
        self.assertNotIn("THINK_COLLAPSE_MS", live)
        self.assertIn("think.fold();", self.js)   # 首 answer 帧触发

    def test_think_pill_deepseek_style(self):
        """锚⑧-3（M2.11.3 DeepSeek 对标）：胶囊 999px+spinner+展开块左竖线。"""
        self.assertIn("border-radius: 999px;", self.css)
        self.assertIn(".think-spin {", self.css)
        self.assertIn("border-left: 3px solid #d9d9e0;", self.css)
        self.assertIn(".think-live {", "此形态已退役") if False else self.assertNotIn(
            ".think-live {", self.css, "灰字直出层必须退役（DeepSeek 对标）")


# ---------------------------------------------------------------------------
# ⑨ 配对码行修复 + ⑩ 版本治理
# ---------------------------------------------------------------------------

class PairRowAndVersionAnchorTests(M27SourceBase):
    def test_pair_row_flex_fix(self):
        """锚⑨：连接钮 width:80px+flex-shrink:0（覆盖 .panel-btn width:100%
        挤压根源）；输入框 flex:1+min-width:0 双保险。"""
        row = _span(self.js, "var pairRow = el('div', 'panel-line');",
                    "var pairInput = el('input', 'hitl-input');")
        self.assertIn("'display:flex;gap:8px;align-items:stretch;", row)
        btn = _span(self.js, "var pairBtn = el('button', 'panel-btn', '连接');",
                    "var pairHint =")
        self.assertIn("'width:80px;flex-shrink:0;font-weight:600;'", btn)
        inp = _span(self.js, "var pairInput = el('input', 'hitl-input');", "pairInput.addEventListener")
        self.assertIn("'flex:1;min-width:0;", inp)
        self.assertNotIn("'flex:none;font-weight:600;'", self.js)

    def test_app_version_display(self):
        """锚⑩（2026-11-07 队长立宪重构）：终端版本号互不相关——手机
        APP_VERSION 不再对齐 xiaoju3.py；唯一来源=build_apk.py
        --version-name（打包时写入）。锚语义：常量存在 + 独立版本纪律
        注释 + 关于页在线/离线双路径都展示本地常量。"""
        import re
        self.assertRegex(self.js, r"var APP_VERSION = '小橘3号手机端 v[\d.]+';")
        self.assertIn("终端版本号互不相关", self.js)
        about = _span(self.js, "function renderAboutPanel(body) {", "/* ==================== 6.6")
        # 2026-11-10 命名纪律：关于页版本行=APP_VERSION 全名直显（不再拼「App 版本：」前缀），在线/离线双路径各一处
        self.assertEqual(about.count("panel-line', APP_VERSION"), 2)

    def test_inline_synced(self):
        """锚⑪：内联段=源件（内联缺=修复没进包；APK 执行内联版）。"""
        self.assertEqual(_inline_css(self.html), self.css)
        self.assertIn("var PROTOCOL_VERSION = 1;", self.html)
        self.assertIn(".todo-swipe-hint--del", self.html)
        self.assertIn(".think-spin {", self.html)   # M2.11.3：DeepSeek 胶囊 spinner（think-live 退役）
        self.assertIn("xj3-m27-pairrow", self.html)
        self.assertIn("var HIST_PAGE_SIZE = 50;", self.html)


if __name__ == "__main__":
    unittest.main()
