"""M2.11.12 断网重连死锁/泄漏根治批回归锚（2026-11-04 双轮审查实锤）。

背景：WorkBuddy 主审+复核智能体双轮交叉审查 mobile_app.js 断网重连链路，
运行时复现脚本（_dev/dev_deadlock_repro.js）实锤四类真雷后六刀根治：
  A(P0) 60s 防重拦截裸 return 不回执 doneCb→draftPumping 永久 true=草稿箱死锁；
    且指纹入口记录→失败补发被自家防重拦（死锁变体）。
  A'(P0) legacy 兜底 fetch 悬浮 Promise（无 return）→finally 抢跑 doneCb(true)
    →闪断期草稿被当"成功"出队=消息实质丢失；legacy 非 200 也不置 failed 同根。
  B(P1) 后台清 retryTimer+回前台 relayConnect 被 !degraded 拦=降级态重连熄火。
  C/D(P2) 190s 看门狗只 close 不置 streamDone→text() 轮询永挂+半截流记成功。
  E(P2) wave_ack 重建 sessionKey 不清 reasm/pending=僵尸 slot 慢泄漏。

锚分两类（防假绿）：
  一类语句形态锚（_code_only 剥注释）——锁六刀修复形态不被回退；
  一类 node 运行时行为锚（抽出 sendRaw/flushDrafts 真函数体执行）——
  复现"断网失败→恢复补发"全链，断言留队/出队/泵闸/防重四行为。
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


def _code_only(block):
    lines = []
    for ln in block.splitlines():
        t = ln.strip()
        if t.startswith("*") or t.startswith("/*") or t.startswith("//"):
            continue
        lines.append(ln)
    return "\n".join(lines)


class DraftDeadlockFixAnchorTests(unittest.TestCase):
    """六刀修复形态锚（mobile_app.js 语句级）。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")

    def test_dedup_hit_reports_donecb_false(self):
        """刀①：防重命中必须回执 doneCb(false)（草稿留队、泵闸释放）。"""
        send = _span(self.js, "function sendRaw(text, skipUserBubble, doneCb) {",
                     "/* ==================== 10. 历史加载")
        guard = _code_only(send)[:4000]
        self.assertIn("if (doneCb) { doneCb(false); }   /* 回执失败：草稿留队，泵闸释放 */", guard)

    def test_generating_guard_reports_donecb_false(self):
        """刀①b：generating 守卫命中也回执（防泵闸卡死）。"""
        send = _span(self.js, "function sendRaw(text, skipUserBubble, doneCb) {",
                     "/* ==================== 10. 历史加载")
        self.assertIn("if (generating) { if (doneCb) { doneCb(false); } return; }",
                      _code_only(send)[:2000])

    def test_legacy_chain_returned_and_non200_fails(self):
        """刀②：legacy 兜底必须 return 挂链（禁悬浮 Promise）+非 200 置 failed。"""
        send = _span(self.js, "function sendRaw(text, skipUserBubble, doneCb) {",
                     "/* ==================== 10. 历史加载")
        code = _code_only(send)
        self.assertIn("return fetch(BASE + '/api/chat', {", code)
        # 非 200 分支必须置失败（旧版只画气泡）
        legacy_then = code[code.index("return fetch(BASE + '/api/chat'"):]
        else_branch = legacy_then[legacy_then.index("} else {"):]
        self.assertIn("failed = true;", else_branch[:else_branch.index("}).catch")])

    def test_fingerprint_only_on_success(self):
        """刀③：指纹只在 finally 且 !failed 时记录（入口记录=失败补发被自家防重拦）。"""
        send = _span(self.js, "function sendRaw(text, skipUserBubble, doneCb) {",
                     "/* ==================== 10. 历史加载")
        code = _code_only(send)
        self.assertIn("if (!failed) { _recentSendFp = _fp; _recentSendTs = Date.now(); }", code)
        # 入口处不再预记指纹（旧形态 `_recentSendFp = _fp;` 直接跟在防重判断后=回退信号）
        entry = code[:code.index("generating = true;")]
        self.assertNotIn("_recentSendFp = _fp;", entry)

    def test_resume_schedules_retry_when_degraded(self):
        """刀④：降级态回前台补挂 scheduleRelayRetry（重连循环复活）。"""
        resume = _code_only(_span(self.js, "function resumeBackgroundTimers() {",
                                  "function showBootLoader(text) {"))
        self.assertIn("if (RELAY.on && RELAY.degraded && !RELAY.protoMismatch) {", resume)
        self.assertIn("scheduleRelayRetry();", resume)

    def test_watchdog_error_and_flags(self):
        """刀⑤：190s 看门狗=error()（非 close）+置 streamDone/truncated。"""
        i = self.js.index("空闲看门狗")
        wd = self.js[i:self.js.index("}, 190000)", i)]
        self.assertIn("streamCtl.error(new Error('流超时中断'))", wd)
        self.assertIn("slotReq.streamDone = true;", wd)
        self.assertIn("slotReq.truncated = true;", wd)
        self.assertNotIn("streamCtl.close()", wd)

    def test_wave_ack_clears_reasm(self):
        """刀⑥：wave_ack 重建密钥时清场 reasm（僵尸 slot 零滞留）。"""
        ack = _span(self.js, "if (st === 'wave_ack'", "function relayWaveTo(peer)")
        self.assertIn("RELAY.reasm = {};", _code_only(ack))


class DraftPumpRuntimeTests(unittest.TestCase):
    """node 运行时行为锚：抽出 sendRaw/flushDrafts 真函数体，复现
    「断网补发失败→60s 窗口内恢复再泵」全链，断言四行为（防假绿）。"""

    PAYLOAD = r"""
(async function () {
  var out = {};
  var chatCalls = 0;
  global.XJ3Net = { chatStream: function () { chatCalls++; return Promise.reject(new Error('网络中断')); } };
  var drafts = [];
  global.draftAll = function () { return drafts.slice(); };
  global.draftSave = function (q) { drafts.length = 0; drafts.push.apply(drafts, q); };
  global.fetch = function () { return Promise.reject(new Error('网络中断')); };
  %PRELUDE%
  %FLUSH%
  %SEND%
  global.__f = { flushDrafts: flushDrafts, isPumping: function () { return draftPumping; } };
  drafts.push({ text: '断网期间的求助消息' });
  // 第一轮：断网——失败必须留队、泵闸必须释放、不记指纹
  global.__f.flushDrafts();
  await new Promise(function (r) { setTimeout(r, 60); });
  out.round1 = { pumping: global.__f.isPumping(), queue: drafts.length, calls: chatCalls };
  // 第二轮：60s 窗口内恢复再泵——不得被防重拦（指纹未记）、必须真发
  global.__f.flushDrafts();
  await new Promise(function (r) { setTimeout(r, 60); });
  out.round2 = { pumping: global.__f.isPumping(), queue: drafts.length, calls: chatCalls };
  // 第三轮：generating 守卫——doneCb 必须同步回执 false（防泵闸卡死）
  var cb = null;
  generating = true;
  sendRaw('守卫测试', true, function (ok) { cb = ok; });
  generating = false;
  out.guardCb = cb;
  console.log('__OUT__' + JSON.stringify(out));
})();
"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")

    def _run_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node 不在 PATH（无法执行运行时锚）")
        flush = _span(self.js, "var draftPumping = false;", "function sendMessage(text) {")
        send = _span(self.js, "function sendRaw(text, skipUserBubble, doneCb) {",
                     "/* ==================== 10. 历史加载")
        # generating/_recentSend* 为 IIFE 级变量：以 global.__g 桩注入并同步回填
        prelude = (
            "global.__g = { generating: false, fp: '', ts: 0 };\n"
            "var generating = false, _recentSendFp = '', _recentSendTs = 0, BASE = '';\n"
            "var toast = function () {}, updateBannerText = function () {},"
            " refreshSend = function () {}, appendUserMessage = function () {},"
            " appendErrorBubble = function () {}, followIfPinned = function () {};\n"
            "var banner = { hidden: true };\n"
            # 批197c：连通判据唯一化后，桩按"横幅在场=不可达"补 isLinked
            "var isLinked = function () { return !!banner.hidden; };\n"
            "var ensureLiveThink = function () { return { addText: function(){},"
            " fold: function(){}, row: null, buf: '', folded: false } ; };\n"
            "var streamAppend = function () {}, splitThinkBlock = function (t)"
            " { return { think: null, body: t }; }, renderFinal = function (t) { return t; };\n"
            "var appendBotMessage = function () {}, buildThinkStatic = function () { return null; },"
            " thinkElapsedLabel = function () { return '0.0s'; };\n"
            "var el = function () { return { style: {}, classList: { add: function(){},"
            " contains: function(){ return false; } }, appendChild: function(){},"
            " addEventListener: function(){} }; };\n"
        )
        script = (self.PAYLOAD
                  .replace("%PRELUDE%", prelude)
                  .replace("%FLUSH%", flush)
                  .replace("%SEND%", send))
        r = subprocess.run([node, "-e", script], capture_output=True,
                           text=True, timeout=60, encoding="utf-8",
                           cwd=PROJECT_ROOT)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        line = [l for l in r.stdout.splitlines() if l.startswith("__OUT__")][-1]
        return json.loads(line[len("__OUT__"):])

    def test_runtime_fail_stays_queued_and_retry_not_blocked(self):
        """行为链：①断网失败留队+泵闸释放 ②60s 内补发不被防重拦（真发）
        ③generating 守卫同步回执 doneCb(false)。"""
        out = self._run_node()
        self.assertEqual(out["round1"]["pumping"], False, "断网失败后泵闸必须释放")
        self.assertEqual(out["round1"]["queue"], 1, "失败草稿必须留队（旧版误出队=丢消息）")
        self.assertEqual(out["round1"]["calls"], 1)
        self.assertEqual(out["round2"]["calls"], 2,
                         "60s 窗口内恢复补发必须真发（指纹只在成功后记）")
        self.assertEqual(out["round2"]["queue"], 1, "补发再失败仍留队")
        self.assertIs(out["guardCb"], False, "generating 守卫必须回执 doneCb(false)")


if __name__ == "__main__":
    unittest.main()
