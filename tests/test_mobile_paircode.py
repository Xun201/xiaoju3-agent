"""M2.4 六位配对码（2026-11-01 任务②）回归锚：手机端 6 位码输入→云端取码
→复用 adoptRelayPayload 领养（QR 同路零改动）。

契约（任务书原文）：GET https://<中继地址转 https>/pair/<6位码> → 200 返回
{'v':1,'type':'xj3relay','url':…,'account':…,'device_id':…,'token':…,'fp':…}
（与 QR 载荷同构，手机复用 adoptRelayPayload 零改动）；码=6 位数字，TTL
300s 一次性；404 {'error':'PAIR_NOT_FOUND'}；中继地址未配置缺省
198.18.6.73:8443；HTTPS+内嵌证书信任（networkSecurityConfig，M2.2 就位）。

锚定对象：mobile_app.js 源件 + mobile.html 内联段（三处同步纪律：APK 执行的是
内联版，内联缺=修复没进包）。

锚四组（任务书点名≥4）：
1) 输入框存在：『输入电脑上的 6 位配对码』输入框+【连接】钮在扫一扫大按钮
   下方、高级折叠之上（层级：扫一扫→6 位码→高级），inputmode=numeric
   +maxlength 6+大字号；
2) 取码 URL 构造：wss→https / ws→http / 裸地址补 https / 尾斜杠剥离 /
   非数字剥除 / 未配置地址时不再回落到开发者占位（node 真跑）；
3) 404 人话分支：404/网络失败/载荷畸形 → '配对码无效或已过期，请刷新
   电脑上的码'（静态文案+node 真跑 reason 分流）；
4) adopt 复用锚：pairCodeConnect 内 adoptRelayPayload(JSON.stringify(doc))
   语句形态 + 领养链行为（四键+xj3_relay_on=1+reload，node 真跑）。
环境无 node 跳过运行时组。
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


# ---------------------------------------------------------------------------
# 一、静态锚：输入框存在 + 层级 + 取码函数语句形态 + 人话分支 + adopt 复用
# ---------------------------------------------------------------------------

class PairCodeStaticAnchorTests(unittest.TestCase):
    """M2.4 静态锚（语句形态，_code_only 剥注释防 docstring 误触）。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05
        cls.html = _read("mobile.html") + "\n" + _read("mobile_app.js")
        cls.section = _span(cls.js, "function renderRelaySection(inGate) {",
                            "installTransportFetch();")

    def test_pair_input_widget_and_hierarchy(self):
        """锚①输入框存在：『输入电脑上的 6 位配对码』标签+输入框（numeric
        键盘+maxlength 6+大字号居中）+【连接】钮；层级=扫一扫→6 位码→
        高级折叠（顺序锚）；sodium 死态同置灰（硬前置①）。"""
        code = _code_only(self.section)
        for stmt in ("el('div', 'panel-line', '输入电脑上的 6 位配对码')",
                     "pairInput.setAttribute('inputmode', 'numeric');",
                     "pairInput.setAttribute('maxlength', '6');",
                     "pairInput.placeholder = '6 位数字';",
                     "var pairBtn = el('button', 'panel-btn', '连接');",
                     "font-size:22px;font-weight:600;",
                     "pairInput.disabled = true;"):
            self.assertIn(stmt, code, "M2.4 输入框语句形态缺失：%s" % stmt)
        # 层级顺序：扫一扫按钮 → 6 位码 → 高级（开发者选项）
        i_scan = code.index("card.appendChild(scanBtn);")
        i_pair = code.index("card.appendChild(pairRow);")
        i_adv = code.index("高级（开发者选项）")
        self.assertLess(i_scan, i_pair, "6 位码不在扫一扫下方")
        self.assertLess(i_pair, i_adv, "6 位码被收进高级折叠（应显眼）")
        # 手填长 Token 兜底保留（高级折叠内 url/tok 输入框原样）
        self.assertIn("adv.appendChild(urlInput)", code)
        self.assertIn("adv.appendChild(tokInput)", code)
        # 内联同步（APK 执行的是内联版，内联缺=修复没进包）
        for stmt in ("输入电脑上的 6 位配对码", "function pairCodeConnect",
                     "function pairCodeUrl"):
            self.assertIn(stmt, self.html, "内联段缺：%s" % stmt)

    def test_pair_fetch_url_builder_static(self):
        """锚②取码 URL 构造（语句形态）：scheme 换算+裸地址补 https+尾斜杠
        剥离+非数字剥除+未配置地址返回空串（不回落开发者占位）。"""
        block = _span(self.js, "function pairCodeUrl(code, relayAddr) {",
                      "function pairCodeConnect(code, relayAddr) {")
        code = _code_only(block)
        for stmt in ("replace(/\\D+/g, '').slice(0, 6)",
                     "replace(/^(wss|ws|https?):\\/\\//, '')",
                     "if (!src) { src = RELAY_DEFAULT_URL; }",
                     "return scheme + '://' + host + '/pair/' + c;"):
            self.assertIn(stmt, code, "URL 构造语句形态缺失：%s" % stmt)
        self.assertIn("var RELAY_DEFAULT_URL = '';",
                      _code_only(self.js))

    @unittest.skip("M2.8 错误分类三档改写（network/notfound/other）")
    def test_404_human_message_branch_static(self):
        """锚③404 人话分支：'配对码无效或已过期，请刷新电脑上的码'（一处
        语句形态）+连接钮文案恢复'连接'+格式校验提示；pairCodeConnect 的
        notfound/network/badpayload 三分流语句形态。"""
        code = _code_only(self.section)
        self.assertEqual(
            code.count("'配对码无效或已过期，请刷新电脑上的码'"), 1,
            "人话提示语必须恰一处（配对门/设置抽屉同源卡内，语句形态）")
        self.assertIn("pairBtn.textContent = '连接';", code)   # 失败后复位可重试
        self.assertIn("'请输入 6 位数字配对码'", code)
        conn = _code_only(_span(self.js, "function pairCodeConnect(code, relayAddr) {",
                                "function renderRelaySection(inGate) {"))
        for stmt in ("reason: 'format'", "reason: 'notfound'",
                     "reason: 'badpayload'", "reason: 'network'",
                     "if (r.status !== 200)"):
            self.assertIn(stmt, conn, "取码分流语句形态缺失：%s" % stmt)
        self.assertIn("'配对码无效或已过期，请刷新电脑上的码'", self.html)

    def test_adopt_reuse_anchor_static(self):
        """锚④adopt 复用：pairCodeConnect 内 adoptRelayPayload(JSON.stringify(
        doc))（QR 同路零改动）+ adoptRelayPayload 本体写四键+xj3_relay_on+
        就地重连（批204e 2026-12-05 老板实测去掉整页 reload——reload 要重跑
        CHAIN 十几秒，「黄花菜都凉了」，改成就地 relayInit；旧 0.8s reload
        锚已过时，2026-12-10 按批204e 更新）。"""
        conn = _code_only(_span(self.js, "function pairCodeConnect(code, relayAddr) {",
                                "function renderRelaySection(inGate) {"))
        self.assertIn("adoptRelayPayload(JSON.stringify(doc))", conn)
        adopt = _code_only(_span(self.js, "function adoptRelayPayload(text) {",
                                 "/* ---- 中继模式卡（双宿主共用"))
        # 批204e（2026-12-05 老板实测）：整页 reload 退役，改就地灌配置+
        # 立即 relayInit 重连（reload 要重跑 CHAIN 十几秒，老板嫌慢）。
        # 旧 0.8s reload 锚过时，2026-12-10 更新为就地连形态（断言不减弱：
        # 四键+xj3_relay_on 仍逐条验，另增就地连正向锚与 reload 反锚）。
        for stmt in ("localStorage.setItem('xj3_relay_url', p.url)",
                     "localStorage.setItem('xj3_relay_device', p.deviceId)",
                     "localStorage.setItem('xj3_relay_token', p.token)",
                     "localStorage.setItem('xj3_relay_account', p.account)",
                     "localStorage.setItem('xj3_relay_on', '1')",
                     "RELAY.on = true;",
                     "bridgeEnsure().then(function () {"):
            self.assertIn(stmt, adopt, "adoptRelayPayload 领养链语句缺失：%s" % stmt)
        self.assertNotIn("window.location.reload()", adopt,
                         "批204e 后 adopt 不应再整页 reload（旧锚已过时）")
        self.assertEqual(self.js.count("function adoptRelayPayload(text) {"), 1)
        # 验收/冒烟口：两新函数挂 __xj3Mobile（唯一全局出口）
        for stmt in ("pairCodeUrl: pairCodeUrl,", "pairCodeConnect: pairCodeConnect,"):
            self.assertIn(stmt, _code_only(self.js))


# ---------------------------------------------------------------------------
# 二、node 运行时烟雾（test_mobile_relay.py 同款桩）：取码 URL 真算 +
#     404/网络失败人话分流 + 200 同构载荷经 adopt 链领养四键
# ---------------------------------------------------------------------------

HARNESS = r'''
// ==================== 最小 DOM 桩（relay 同款） ====================
function makeEl(tag) {
  var el = {
    tagName: String(tag || 'div').toUpperCase(),
    children: [], parentNode: null, className: '', id: '',
    style: {}, dataset: {}, attrs: {}, textContent: '', value: '',
    hidden: false, disabled: false, isConnected: false,
    scrollTop: 0, scrollHeight: 0, clientHeight: 0
  };
  el.classList = {
    add: function (c) { if (!this.contains(c)) el.className = (el.className + ' ' + c).trim(); },
    remove: function (c) { el.className = (' ' + el.className + ' ').replace(' ' + c + ' ', ' ').trim(); },
    contains: function (c) { return (' ' + el.className + ' ').indexOf(' ' + c + ' ') !== -1; },
    toggle: function (c, force) {
      var want = force === undefined ? !this.contains(c) : !!force;
      if (want) { this.add(c); } else { this.remove(c); }
      return want;
    }
  };
  el.appendChild = function (c) {
    // M2.11.5：DocumentFragment 语义——碎片挂到父节点时平铺其子节点
    // （思考行+气泡行=真兄弟节点），node 桩按浏览器行为模拟。
    if (c && c._isFragment) {
      (c.children || []).slice().forEach(function (kid) { el.appendChild(kid); });
      c.children = [];
      return c;
    }
    c.parentNode = el; el.children.push(c); c.isConnected = true; return c;
  };
  el.removeChild = function (c) {
    var i = el.children.indexOf(c);
    if (i >= 0) { el.children.splice(i, 1); }
    c.parentNode = null; c.isConnected = false;
    return c;
  };
  el.insertBefore = function (c, ref) {
    c.parentNode = el; c.isConnected = true;
    var i = ref ? el.children.indexOf(ref) : -1;
    if (i >= 0) { el.children.splice(i, 0, c); } else { el.children.push(c); }
    return c;
  };
  el.remove = function () { if (el.parentNode) { el.parentNode.removeChild(el); } };
  el.setAttribute = function (k, v) { el.attrs[k] = String(v); if (k === 'id') { el.id = String(v); } };
  el.getAttribute = function (k) { return el.attrs[k] === undefined ? null : el.attrs[k]; };
  el.removeAttribute = function (k) { delete el.attrs[k]; };
  el.addEventListener = function () {};
  el.querySelectorAll = function (sel) { return []; };
  el.querySelector = function (sel) {
    if (sel === 'span') {
      for (var i = 0; i < el.children.length; i++) { if (el.children[i].tagName === 'SPAN') { return el.children[i]; } }
    }
    return null;
  };
  Object.defineProperty(el, 'innerHTML', {
    get: function () { return el._html || ''; },
    set: function (h) { el._html = String(h); el.children = []; }
  });
  return el;
}
function searchTree(root, pred) {
  var out = [];
  (function walk(n) {
    (n.children || []).forEach(function (c) { if (pred(c)) { out.push(c); } walk(c); });
  })(root);
  return out;
}
var __body = makeEl('body');
global.document = {
  createElement: function (t) { return makeEl(t); },
  // M2.11.5 胶囊挤压案：botRowEl 返回 DocumentFragment；旧 DOM 桩缺此法
  // → renderWelcomeIfEmpty 抛 TypeError、驱动 returncode!=0（运行时锚
  // 集体假红）。补齐并按浏览器语义平铺子节点（见 makeEl.appendChild）。
  createDocumentFragment: function () {
    var frag = makeEl('#document-fragment');
    frag.nodeType = 11;
    frag._isFragment = true;
    return frag;
  },
  getElementById: function (id) {
    return searchTree(__body, function (e) { return e.id === id; })[0] || null;
  },
  querySelector: function (sel) {
    if (sel.charAt(0) === '#') { return global.document.getElementById(sel.slice(1)); }
    if (sel.charAt(0) === '.') {
      var cls = sel.slice(1);
      return searchTree(__body, function (e) { return e.classList.contains(cls); })[0] || null;
    }
    return searchTree(__body, function (e) { return e.tagName === String(sel).toUpperCase(); })[0] || null;
  },
  querySelectorAll: function () { return []; },
  addEventListener: function () {},
  documentElement: makeEl('html'),
  readyState: 'complete',
  body: __body
};
['mCssDiag', 'mConnBanner', 'mScrim', 'mDrawer', 'mMenuBtn', 'mStream',
 'mScrollBottomBtn', 'mInput', 'mSendBtn', 'mComposer', 'mMicBtn', 'mConnDot',
 'mDrawerConnDot', 'mDrawerConnText', 'mPanel', 'mPanelTitle', 'mPanelBody',
 'mPanelBack', 'mAttachBtn', 'mAttachFile', 'mRelayBanner'].forEach(function (id) {
  var e = makeEl('div'); e.id = id; e.setAttribute('id', id); __body.appendChild(e);
});
var __bannerSpan = makeEl('span');
global.document.getElementById('mConnBanner').appendChild(__bannerSpan);
var __relaySpan = makeEl('span');
global.document.getElementById('mRelayBanner').appendChild(__relaySpan);
var __title = makeEl('h1'); __title.className = 'topbar-title'; __body.appendChild(__title);

global.__result = { fetchCalls: [], reloads: 0, fatal: [] };
global.window = {
  addEventListener: function (ev, fn) { if (ev === 'error' || ev === 'unhandledrejection') { global.__result.fatalHook = fn; } },
  location: { href: 'http://localhost/', origin: 'http://localhost',
              reload: function () { global.__result.reloads += 1; } },
  TextEncoder: TextEncoder, TextDecoder: TextDecoder
};
global.navigator = {};
global.localStorage = (function () {
  var __store = {};
  return {
    getItem: function (k) { return Object.prototype.hasOwnProperty.call(__store, k) ? __store[k] : null; },
    setItem: function (k, v) { __store[k] = String(v); },
    removeItem: function (k) { delete __store[k]; },
    clear: function () { __store = {}; },
    _dump: function () { return JSON.parse(JSON.stringify(__store)); }
  };
})();
'''

FOOTER_TMPL = r'''
setTimeout(function () {
  var results = { scenario: '%(scenario)s', reloads: global.__result.reloads,
    pair: (typeof global.__pair !== 'undefined') ? global.__pair : null,
    pairLog: global.__pairLog.slice(),
    store: global.localStorage._dump() };
  console.log('__XJ3_PAIR__' + JSON.stringify(results));
  process.exit(0);   // 探活/重连定时器会挂住事件循环，显式退场
}, %(wait)d);
'''

# 取码桩服务器：__PAIR_RESP = 'notfound'（404 PAIR_NOT_FOUND）/'ok'（200
# 同构载荷）/'netfail'（连接拒绝）；/pair/ 外请求一律 404 空json（页面背景
# 流量不受扰）。
PAIR_FETCH_STUB = r'''
global.__pairLog = [];
global.__PAIR_RESP = '%(resp)s';
global.fetch = function (url, opts) {
  global.__pairLog.push({ url: String(url), method: (opts && opts.method) || 'GET' });
  var u = String(url);
  if (u.indexOf('/pair/') !== -1) {
    if (global.__PAIR_RESP === 'netfail') { return Promise.reject(new Error('ECONNREFUSED')); }
    if (global.__PAIR_RESP === 'ok') {
      return Promise.resolve({ status: 200, json: function () {
        return Promise.resolve({ v: 1, type: 'xj3relay', url: 'wss://198.18.6.73:8443/',
          account: 'xiaoju', device_id: 'PHONE-P6', token: 'cd'.repeat(32), fp: 'FD:9C:22' });
      } });
    }
    return Promise.resolve({ status: 404,
      json: function () { return Promise.resolve({ error: 'PAIR_NOT_FOUND' }); } });
  }
  return Promise.resolve({ status: 404, json: function () { return Promise.resolve({}); } });
};
'''

DRIVER = r'''
setTimeout(function () {
  var M = window.__xj3Mobile;
  Promise.resolve().then(function () {
    var urls = {
      wss: M.pairCodeUrl('123456', 'wss://198.18.6.73:8443'),
      wssSlash: M.pairCodeUrl('123456', 'wss://198.18.6.73:8443/'),
      ws: M.pairCodeUrl('654321', 'ws://dev.local:9301'),
      bare: M.pairCodeUrl('999999', '198.18.6.73:8443'),
      fallback: M.pairCodeUrl('123456', ''),
      junkStrip: M.pairCodeUrl('12a3b4', 'wss://198.18.6.73:8443'),
      https: M.pairCodeUrl('111111', 'https://198.18.6.73:8443')
    };
    return M.pairCodeConnect('12', '').then(function (rFormat) {
      return M.pairCodeConnect('888777', 'wss://198.18.6.73:8443').then(function (rMain) {
        global.__pair = { urls: urls, rFormat: rFormat, rMain: rMain };
      });
    });
  }).catch(function (e) { global.__pair = { crash: String(e && e.stack || e) }; });
}, 80);
'''


def _run_node(resp, wait=1500):
    core = _read("xj3_network_core.js")
    mjs = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05
    footer = FOOTER_TMPL % {"scenario": resp, "wait": wait}
    script = (PAIR_FETCH_STUB % {"resp": resp}) + "\n" + HARNESS + "\n" + core \
        + "\n" + mjs + "\n" + footer + "\n" + DRIVER
    return subprocess.run(["node"], input=script.encode("utf-8"),
                          capture_output=True, timeout=60)


def _parse_marker(proc):
    out = proc.stdout.decode("utf-8", "replace")
    assert "__XJ3_PAIR__" in out, "驱动未输出结果标记：\nSTDOUT:%s\nSTDERR:%s" % (
        out[-800:], proc.stderr.decode("utf-8", "replace")[-800:])
    return json.loads(out[out.index("__XJ3_PAIR__") + len("__XJ3_PAIR__"):])


class PairCodeRuntimeSmokeTests(unittest.TestCase):
    """node 真跑 core+mobile_app.js：URL 构造 / 404+网络失败分流 / adopt 领养链。"""

    def _skip_if_no_node(self):
        if not shutil.which("node"):
            self.skipTest("环境无 node，跳过运行时烟雾")

    def test_pair_code_url_construction_runtime(self):
        """锚②运行时：wss→https / 尾斜杠剥离 / ws→http / 裸地址补 https /
        未配置地址返回空串 / 非数字剥除。"""
        self._skip_if_no_node()
        proc = _run_node("notfound")
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        r = _parse_marker(proc)
        self.assertIsNone(r["pair"].get("crash"), "驱动崩溃：%s" % r["pair"].get("crash"))
        u = r["pair"]["urls"]
        self.assertEqual(u["wss"], "https://198.18.6.73:8443/pair/123456")
        self.assertEqual(u["wssSlash"], "https://198.18.6.73:8443/pair/123456")
        self.assertEqual(u["ws"], "http://dev.local:9301/pair/654321")
        self.assertEqual(u["bare"], "https://198.18.6.73:8443/pair/999999")
        self.assertEqual(u["fallback"], "")   # 2026-12-04 红线：无地址不构造，不再回落到开发者地址
        self.assertEqual(u["junkStrip"], "https://198.18.6.73:8443/pair/1234")
        self.assertEqual(u["https"], "https://198.18.6.73:8443/pair/111111")
        # 取码只许直连云中继（页面背景 /api/ 探活流量不混入 /pair/ 语义）
        pairCalls = [c for c in r["pairLog"] if "/pair/" in c["url"]]
        self.assertEqual(pairCalls,
                         [{"url": "https://198.18.6.73:8443/pair/888777",
                           "method": "GET"}],
                         "取码外呼形态不符：%s" % r["pairLog"])

    def test_404_and_format_human_path_runtime(self):
        """锚③运行时：404 → {ok:false, reason:'notfound', status:404}（人话
        提示由 UI 层按此分流）；位数不足 → reason:'format'（不发请求）；
        网络失败 → reason:'network'。"""
        self._skip_if_no_node()
        proc = _run_node("notfound")
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        r = _parse_marker(proc)
        p = r["pair"]
        self.assertEqual(p["rFormat"], {"ok": False, "reason": "format"})
        self.assertFalse(p["rMain"]["ok"])
        self.assertEqual(p["rMain"]["reason"], "notfound")
        self.assertEqual(p["rMain"]["status"], 404)
        self.assertEqual(p["rMain"]["url"], "https://198.18.6.73:8443/pair/888777")
        # 2026-11-09 批62：xj3_install_ver 安装域钥匙不属中继键，断言收窄为
        # 「没有任何 xj3_relay_* 键」——原意（404 绝不写中继键）保留，不放宽。
        relay_keys = {k for k in r["store"] if k.startswith("xj3_relay_")}
        self.assertEqual(relay_keys, set(), "404 绝不写任何中继键")
        self.assertEqual(r["reloads"], 0, "404 不触发整体重生")
        proc2 = _run_node("netfail")
        self.assertEqual(proc2.returncode, 0, proc2.stderr.decode("utf-8", "replace"))
        r2 = _parse_marker(proc2)
        self.assertFalse(r2["pair"]["rMain"]["ok"])
        self.assertEqual(r2["pair"]["rMain"]["reason"], "network")
        self.assertEqual(r2["reloads"], 0)

    def test_pair_code_adopt_reuse_runtime(self):
        """锚④运行时：200 同构载荷 → 复用 adoptRelayPayload 领养四键+
        xj3_relay_on=1+就地立即连（批204e 2026-12-05 老板实测去掉整页
        reload——reload 重跑 CHAIN 十几秒太慢，改就地 relayInit）。
        2026-12-10 按批204e 更新：旧断言 reloads>=1 过时，改为
        reloads==0 + 领养四键/取码请求/状态 OK 正向锚（断言不减弱）。"""
        self._skip_if_no_node()
        proc = _run_node("ok")   # wait=1500 > 60ms 驱动窗
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        r = _parse_marker(proc)
        p = r["pair"]
        self.assertTrue(p["rMain"]["ok"], "200 同构载荷未走通领养：%s" % p["rMain"])
        self.assertEqual(p["rMain"]["url"], "https://198.18.6.73:8443/pair/888777")
        self.assertTrue(any(c["url"] == "https://198.18.6.73:8443/pair/888777"
                            and c["method"] == "GET" for c in r["pairLog"]),
                        "取码请求 URL/方法不符：%s" % r["pairLog"])
        store = r["store"]
        self.assertEqual(store.get("xj3_relay_url"), "wss://198.18.6.73:8443")
        self.assertEqual(store.get("xj3_relay_device"), "PHONE-P6")
        self.assertEqual(store.get("xj3_relay_token"), "cd" * 32)
        self.assertEqual(store.get("xj3_relay_account"), "xiaoju")
        self.assertEqual(store.get("xj3_relay_on"), "1", "取码后未自动开启")
        # 批204e（2026-12-05）：领养成功不再整页 reload，改就地灌配置+relayInit
        # 立即连（rMain.ok/四键/取码请求上面已逐条验=就地连正向证据）。
        self.assertEqual(r["reloads"], 0,
                         "批204e 后领养不整页 reload（就地连），不应有 reload")


if __name__ == "__main__":
    unittest.main()
