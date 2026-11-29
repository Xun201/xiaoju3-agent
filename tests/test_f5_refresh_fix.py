"""F5/Ctrl+R 刷新修复测试（批63，2026-11-10 老板令）。

根因（实锤）：pywebview 生产非 debug 态 AreBrowserAcceleratorKeysEnabled=False
（webview/platforms/edgechromium.py:287），壳层不处理加速键，前端也无监听。
修复：console.js 前端接管（capture 拦截 → 快照 → 手动 reload → 恢复）。

三层验证：静态锚（拦截/快照/恢复语句形态）+ node 真跑行为链（拦截→reload
被调、快照内容正确、恢复四维度）+ 桥扩展（getActiveTab）。
"""
import os
import re
import subprocess
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read_console():
    with open(os.path.join(PROJECT_ROOT, "console.js"),
              encoding="utf-8") as f:
        return f.read()


def _extract_section(src, start_marker, end_marker):
    """提取 start_marker 之后到 end_marker 之间的整段（F5 模块体）。"""
    i = src.index(start_marker)
    return src[i:src.index(end_marker, i)]


def _run_node(driver_src, wait_ms=900):
    """node 真跑驱动脚本，返回 {fatal, ...结果}；无 node 跳过。"""
    node = shutil.which("node") if shutil else None
    if not node:
        self_ = unittest.TestCase()
        self_.skipTest("环境无 node")
    proc = subprocess.run([node, "-e", driver_src], capture_output=True,
                          text=True, cwd=PROJECT_ROOT, timeout=30,
                          encoding="utf-8", errors="replace")
    out = (proc.stdout or "") + (proc.stderr or "")
    m = re.search(r"__RESULT__\s*(\{.*\})\s*__END__", out, re.S)
    if not m:
        return {"fatal": "no-result-marker: " + out[-400:]}
    try:
        r = json.loads(m.group(1))
        r["fatal"] = r.get("fatal") or ""
        return r
    except Exception as e:
        return {"fatal": "result-json: %s / %s" % (e, out[-400:])}


import json  # noqa: E402
import shutil  # noqa: E402


class F5StaticAnchors(unittest.TestCase):
    """静态锚：三件套语句形态在位（锚代码不锚注释）。"""

    def setUp(self):
        self.src = _read_console()

    def test_capture_keydown_listener_exists(self):
        """capture 态 keydown 监听（壳层不吞 capture 相位事件——唯一可靠相位）。"""
        self.assertIn("document.addEventListener('keydown', onKeyDown, true)",
                      self.src)

    def test_f5_and_ctrl_r_intercepted(self):
        """F5（key/keyCode 双形态）与 Ctrl/Cmd+R（key/keyCode 双形态）全拦截。"""
        block = _extract_section(
            self.src, "F5/Ctrl+R 刷新修复", "Vendored QR 库")
        self.assertIn("e.key === 'F5'", block)
        self.assertIn("e.keyCode === 116", block)
        self.assertIn("(e.ctrlKey || e.metaKey)", block)
        self.assertRegex(block, r"e\.key === 'r'\s*\|\|\s*e\.key === 'R'")
        self.assertIn("e.keyCode === 82", block)

    def test_snapshot_before_reload(self):
        """拦截内 preventDefault → 快照 → reload 顺序（快照必须先于重载）。"""
        block = _extract_section(
            self.src, "function onKeyDown(e) {", "var __restored")
        self.assertIn("e.preventDefault();", block)
        self.assertIn("saveSnapshot();", block)
        self.assertIn("window.location.reload();", block)
        self.assertLess(block.index("e.preventDefault();"),
                        block.index("saveSnapshot();"))
        self.assertLess(block.index("saveSnapshot();"),
                        block.index("window.location.reload();"))

    def test_state_key_and_ttl(self):
        """快照键 xj3_page_state_v1 + 10s 时效戳（陈旧快照不恢复）。"""
        self.assertIn("xj3_page_state_v1", self.src)
        block = _extract_section(
            self.src, "F5/Ctrl+R 刷新修复", "Vendored QR 库")
        self.assertIn("STATE_TTL_MS = 10000", block)
        self.assertIn("Date.now() - state.ts > STATE_TTL_MS", block)

    def test_restore_registered_dual_mount(self):
        """恢复双挂载（DOMContentLoaded + load，晚到脚本也不漏）只跑一次。"""
        block = _extract_section(
            self.src, "F5/Ctrl+R 刷新修复", "Vendored QR 库")
        self.assertIn("document.addEventListener('DOMContentLoaded', restore)",
                      block)
        self.assertIn("window.addEventListener('load', restore)", block)
        self.assertIn("if (__restored) return;", block)

    def test_restore_retries_bounded(self):
        # 【热更② 2026-11-29 老板真机令重锚】滚动位置恢复整段退役：
        # 重放触发 scroll 事件把「跟随到底」开关打成 false——开软件不
        # 滚到底、误弹新回复的真根因。F5 恢复只保留 草稿+标签页 两维；
        # 旧 40×100ms 重放循环绝迹为红线（防回归钉）。
        block = _extract_section(
            self.src, "F5/Ctrl+R 刷新修复", "Vendored QR 库")
        self.assertNotIn("tries >= 40", block, "滚动重放循环必须绝迹")
        self.assertNotIn(".scrollTop = state.scrollTop", block,
                         "滚动位置重放行必须绝迹")
        self.assertIn("2026-11-29", block)   # 退役说明在位
        self.assertIn("state.draft", block)  # 草稿恢复两维仍在
        self.assertIn("switchTab(state.tab)", block)

    def test_bridge_get_active_tab(self):
        """__xiaoju3Console.getActiveTab 桥在位（快照读当前标签页）。"""
        self.assertIn("getActiveTab: function () { return activeChatTab; }",
                      self.src)


class F5NodeBehavior(unittest.TestCase):
    """node 真跑行为链：拦截→reload、快照四维、恢复三件。"""

    def test_quota_failure_still_reloads(self):
        """localStorage 配额炸（QuotaExceeded）：重载照样发生（快照尽力而为）。"""
        r = _run_node(r'''
const fs = require('fs');
const path = require('path');
const root = %s;
const src = fs.readFileSync(path.join(root, 'console.js'), 'utf-8');
const results = { reloads: 0, fatal: '' };
try {
  const makeEl = () => ({ value: 'x', scrollTop: 5, scrollHeight: 0,
    clientHeight: 0, classList: { add(){}, remove(){}, contains(){ return false; } },
    appendChild(){}, addEventListener(){}, style: {} });
  const els = { 'chat-input': makeEl(), 'chat-history': makeEl() };
  global.localStorage = { setItem() { throw new Error('QuotaExceeded'); },
                          getItem() { return null; } };
  const handlers = {};
  global.document = {
    getElementById(id) { return els[id] || null; },
    addEventListener(type, fn, cap) { handlers[type + ':' + (cap ? 'cap' : 'bub')] = fn; },
    createElement: makeEl, documentElement: makeEl(), body: makeEl(),
    querySelector() { return makeEl(); }, querySelectorAll() { return []; },
  };
  global.window = { addEventListener(){}, location: { reload() { results.reloads += 1; } } };
  global.navigator = { language: 'zh-CN' };
  const segStart = src.search(/\(function \(\) \{\r?\n    'use strict';\r?\n    var STATE_KEY/);
  if (segStart < 0) throw new Error('F5 module segment not found');
  const segEnd = src.indexOf('})();', segStart) + 5;
  eval(src.slice(segStart, segEnd));
  handlers['keydown:cap']({ key: 'F5', keyCode: 116, ctrlKey: false, metaKey: false,
                            preventDefault() {} });
} catch (e) { results.fatal = String(e && e.stack || e); }
console.log('__RESULT__' + JSON.stringify(results) + '__END__');
''' % json.dumps(PROJECT_ROOT))
        self.assertEqual(r.get("fatal", ""), "", msg=str(r.get("fatal")))
        self.assertEqual(r.get("reloads"), 1,
                         msg="快照失败不得阻断重载")

    def test_intercept_and_reload(self):
        """F5 与 Ctrl+R 均被拦截：preventDefault 生效 + reload 被调用 + 快照落键。"""
        r = _run_node(r'''
const fs = require('fs');
const path = require('path');
const root = %s;
const src = fs.readFileSync(path.join(root, 'console.js'), 'utf-8');
const global_ = global;
const results = { reloads: 0, prevented: [], storeKeys: [], fatal: '' };
try {
  const makeEl = () => ({ value: '', scrollTop: 0, scrollHeight: 0,
    clientHeight: 0, classList: { add(){}, remove(){}, contains(){ return false; } },
    appendChild(){}, addEventListener(){}, style: {} });
  const els = { 'chat-input': makeEl(), 'chat-history': makeEl() };
  els['chat-input'].value = '草稿内容ABC';
  els['chat-history'].scrollTop = 260;
  const store = {};
  global.localStorage = {
    setItem(k, v) { store[k] = v; results.storeKeys.push(k); },
    getItem(k) { return store[k] === undefined ? null : store[k]; },
  };
  const handlers = {};
  global.document = {
    getElementById(id) { return els[id] || null; },
    addEventListener(type, fn, cap) { handlers[type + ':' + (cap ? 'cap' : 'bub')] = fn; },
    createElement: makeEl, documentElement: makeEl(), body: makeEl(),
    querySelector() { return makeEl(); }, querySelectorAll() { return []; },
  };
  global.window = {
    addEventListener(type, fn) { handlers['win:' + type] = fn; },
    location: { reload() { results.reloads += 1; } },
    pywebview: undefined,
  };
  global.navigator = { language: 'zh-CN' };
  // 只执行 F5 模块段（全文件需要更全 DOM 桩——该段自包含无外部依赖）
  const segStart = src.search(/\(function \(\) \{\r?\n    'use strict';\r?\n    var STATE_KEY/);
  if (segStart < 0) throw new Error('F5 module segment not found');
  const segEnd = src.indexOf('})();', segStart) + 5;
  eval(src.slice(segStart, segEnd));
  const key = handlers['keydown:cap'];
  if (!key) throw new Error('capture keydown handler missing');
  // ① F5
  key({ key: 'F5', keyCode: 116, ctrlKey: false, metaKey: false,
        preventDefault() { results.prevented.push('F5'); } });
  // ② Ctrl+R
  key({ key: 'r', keyCode: 82, ctrlKey: true, metaKey: false,
        preventDefault() { results.prevented.push('ctrlR'); } });
  // ③ 普通按键不拦
  key({ key: 'a', keyCode: 65, ctrlKey: false, metaKey: false,
        preventDefault() { results.prevented.push('BAD-a'); } });
  const snap = JSON.parse(store['xj3_page_state_v1'] || 'null');
  results.draft = snap && snap.draft;
  results.scrollTop = snap && snap.scrollTop;
  results.hasTs = !!(snap && typeof snap.ts === 'number');
} catch (e) { results.fatal = String(e && e.stack || e); }
console.log('__RESULT__' + JSON.stringify(results) + '__END__');
''' % json.dumps(PROJECT_ROOT))
        self.assertEqual(r.get("fatal", ""), "",
                         msg="node 运行时异常: %s" % r.get("fatal"))
        self.assertEqual(r.get("reloads", 0), 2, msg="F5+Ctrl+R 应各重载一次")
        self.assertEqual(r.get("prevented", []), ["F5", "ctrlR"],
                         msg="拦截面不精确：%s" % r.get("prevented"))
        self.assertEqual(r.get("draft"), "草稿内容ABC")
        self.assertEqual(r.get("scrollTop"), 260)
        self.assertTrue(r.get("hasTs"), msg="快照缺 ts 时效戳")

    def test_restore_reapplies_state(self):
        """恢复链（热更② 2026-11-29 重锚）：有效快照 → 草稿回填 + 非
        console 标签页 switchTab；滚动位置重放已退役——scrollTop 必须
        保持初值，绝不被快照重放（老板令：开软件一律停最新一条）。"""
        r = _run_node(r'''
const fs = require('fs');
const path = require('path');
const root = %s;
const src = fs.readFileSync(path.join(root, 'console.js'), 'utf-8');
const results = { draft: '', switched: '', scrollTop: -1, fatal: '' };
try {
  const makeEl = () => ({ value: '', scrollTop: 0, scrollHeight: 0,
    clientHeight: 0, classList: { add(){}, remove(){}, contains(){ return false; } },
    appendChild(){}, addEventListener(){}, style: {} });
  const els = { 'chat-input': makeEl(), 'chat-history': makeEl() };
  const store = { xj3_page_state_v1: JSON.stringify({
    ts: Date.now() - 1000, tab: 'terminal', draft: '没发出去的话',
    scrollTop: 300 }) };
  global.localStorage = {
    setItem(k, v) { store[k] = v; },
    getItem(k) { return store[k] === undefined ? null : store[k]; },
  };
  const handlers = {};
  global.document = {
    getElementById(id) { return els[id] || null; },
    addEventListener(type, fn, cap) { handlers[type] = fn; },
    createElement: makeEl, documentElement: makeEl(), body: makeEl(),
    querySelector() { return makeEl(); }, querySelectorAll() { return []; },
  };
  global.window = {
    addEventListener(type, fn) { handlers['win:' + type] = fn; },
    location: { href: '', reload() {} },
    __xiaoju3Console: { switchTab(t) { results.switched = t; } },
  };
  global.navigator = { language: 'zh-CN' };
  const segStart = src.search(/\(function \(\) \{\r?\n    'use strict';\r?\n    var STATE_KEY/);
  if (segStart < 0) throw new Error('F5 module segment not found');
  const segEnd = src.indexOf('})();', segStart) + 5;
  eval(src.slice(segStart, segEnd));
  const fire = handlers['DOMContentLoaded'] || handlers['win:load'];
  if (!fire) throw new Error('restore hook missing');
  fire();
  // 滚动恢复轮：容器撑高后 100ms 轮询回归（真 setTimeout 时序）
  setTimeout(() => { els['chat-history'].scrollHeight = 2000;
                     els['chat-history'].clientHeight = 600; }, 150);
  setTimeout(() => { results.draft = els['chat-input'].value;
                     results.scrollTop = els['chat-history'].scrollTop; }, 700);
} catch (e) { results.fatal = String(e && e.stack || e); }
setTimeout(() => { console.log('__RESULT__' + JSON.stringify(results) + '__END__'); }, 900);
''' % json.dumps(PROJECT_ROOT), wait_ms=2000)
        self.assertEqual(r.get("fatal", ""), "",
                         msg="node 运行时异常: %s" % r.get("fatal"))
        self.assertEqual(r.get("draft"), "没发出去的话")
        self.assertEqual(r.get("switched"), "terminal")
        self.assertEqual(r.get("scrollTop"), 0,
                         msg="热更②：scrollTop 不得被快照重放（退役红线）")

    def test_stale_snapshot_not_restored(self):
        """陈旧快照（>10s）：四维全不恢复（冷启动保护）。"""
        r = _run_node(r'''
const fs = require('fs');
const path = require('path');
const root = %s;
const src = fs.readFileSync(path.join(root, 'console.js'), 'utf-8');
const results = { draft: '', switched: '', fatal: '' };
try {
  const makeEl = () => ({ value: '', scrollTop: 0, scrollHeight: 0,
    clientHeight: 0, classList: { add(){}, remove(){}, contains(){ return false; } },
    appendChild(){}, addEventListener(){}, style: {} });
  const els = { 'chat-input': makeEl(), 'chat-history': makeEl() };
  els['chat-history'].scrollHeight = 2000; els['chat-history'].clientHeight = 600;
  const store = { xj3_page_state_v1: JSON.stringify({
    ts: Date.now() - 60000, tab: 'terminal', draft: '陈旧草稿', scrollTop: 300 }) };
  global.localStorage = { setItem(){}, getItem(k){ return store[k]||null; } };
  const handlers = {};
  global.document = {
    getElementById(id) { return els[id] || null; },
    addEventListener(type, fn) { handlers[type] = fn; },
    createElement: makeEl, documentElement: makeEl(), body: makeEl(),
    querySelector() { return makeEl(); }, querySelectorAll() { return []; },
  };
  global.window = { addEventListener(){}, location: { href: '', reload() {} },
    __xiaoju3Console: { switchTab(t) { results.switched = t; } } };
  global.navigator = { language: 'zh-CN' };
  const segStart = src.search(/\(function \(\) \{\r?\n    'use strict';\r?\n    var STATE_KEY/);
  if (segStart < 0) throw new Error('F5 module segment not found');
  const segEnd = src.indexOf('})();', segStart) + 5;
  eval(src.slice(segStart, segEnd));
  (handlers['DOMContentLoaded'] || handlers['win:load'])();
  results.draft = els['chat-input'].value;
} catch (e) { results.fatal = String(e && e.stack || e); }
setTimeout(() => { console.log('__RESULT__' + JSON.stringify(results) + '__END__'); }, 600);
''' % json.dumps(PROJECT_ROOT), wait_ms=1500)
        self.assertEqual(r.get("fatal", ""), "", msg=str(r.get("fatal")))
        self.assertEqual(r.get("draft"), "", msg="陈旧草稿不应恢复")
        self.assertEqual(r.get("switched"), "", msg="陈旧标签页不应恢复")


class F5EdgeAnchors(unittest.TestCase):
    """边缘场景补锚（t3 前端审计，2026-11-10，只增不减）。

    覆盖 11 条基线锚之外的五类边界：
    ①快照 JSON 损坏（旧版本写入/被污染）→ 恢复静默跳过不抛错；
    ②localStorage.getItem 抛异常（配额/隐私模式拒绝读）→ 恢复静默跳过；
    ③双挂载重复触发（DOMContentLoaded+load 都到）→ 只恢复一次；
    ④桥缺席（__xiaoju3Console 未就绪）→ 恢复不崩且草稿仍回归；
    ⑤快照字段门控（空草稿/零滚动不写入快照，防恢复脏数据）。
    """

    def _node_edge(self, body_src, wait_ms=900):
        return _run_node(r'''
const fs = require('fs');
const path = require('path');
const root = %s;
const src = fs.readFileSync(path.join(root, 'console.js'), 'utf-8');
const results = { fatal: '' };
try {
  const makeEl = () => ({ value: '', scrollTop: 0, scrollHeight: 0,
    clientHeight: 0, classList: { add(){}, remove(){}, contains(){ return false; } },
    appendChild(){}, addEventListener(){}, style: {} });
  const els = { 'chat-input': makeEl(), 'chat-history': makeEl() };
  const store = {};
  let getItemThrows = false;
  let chatHistoryAbsent = false;
  global.localStorage = {
    setItem(k, v) { store[k] = v; },
    getItem(k) {
      if (getItemThrows) throw new Error('SecurityError: storage denied');
      return store[k] === undefined ? null : store[k];
    },
  };
  const handlers = {};
  global.document = {
    getElementById(id) {
      if (chatHistoryAbsent && id === 'chat-history') return null;
      return els[id] || null;
    },
    addEventListener(type, fn, cap) {
      handlers[type + ':' + (cap ? 'cap' : 'bub')] = fn;
    },
    createElement: makeEl, documentElement: makeEl(), body: makeEl(),
    querySelector() { return makeEl(); }, querySelectorAll() { return []; },
  };
  global.window = {
    addEventListener(type, fn) { handlers['win:' + type] = fn; },
    location: { href: '', reload() {} },
    __xiaoju3Console: { switchTab(t) {
      results.switchCalls = (results.switchCalls || 0) + 1;
      results.switched = t; } },
  };
  global.navigator = { language: 'zh-CN' };
  const segStart = src.search(/\(function \(\) \{\r?\n    'use strict';\r?\n    var STATE_KEY/);
  if (segStart < 0) throw new Error('F5 module segment not found');
  const segEnd = src.indexOf('})();', segStart) + 5;
  eval(src.slice(segStart, segEnd));
  %s
} catch (e) { results.fatal = String(e && e.stack || e); }
setTimeout(() => { console.log('__RESULT__' + JSON.stringify(results) + '__END__'); }, %d);
''' % (json.dumps(PROJECT_ROOT), body_src, wait_ms))

    def test_corrupt_snapshot_json_no_crash(self):
        """①快照 JSON 损坏：JSON.parse 抛错被吞，页面正常（零恢复、零异常）。"""
        r = self._node_edge(r'''
  store.xj3_page_state_v1 = '{corrupted!! not json';
  (handlers['DOMContentLoaded:bub'] || handlers['win:load'])();
  results.draft = els['chat-input'].value;
''')
        self.assertEqual(r.get("fatal", ""), "",
                         msg="损坏快照不得抛异常: %s" % r.get("fatal"))
        self.assertEqual(r.get("draft"), "", msg="损坏快照不得回填草稿")

    def test_snapshot_read_denied_no_crash(self):
        """②localStorage 读取被拒（隐私模式/配额锁定）：恢复静默跳过，不崩。"""
        r = self._node_edge(r'''
  getItemThrows = true;
  (handlers['DOMContentLoaded:bub'] || handlers['win:load'])();
  results.draft = els['chat-input'].value;
''')
        self.assertEqual(r.get("fatal", ""), "",
                         msg="读取被拒不得抛异常: %s" % r.get("fatal"))
        self.assertEqual(r.get("draft"), "")

    def test_restore_idempotent_double_mount(self):
        """③双挂载重复触发：DOMContentLoaded 与 load 都到，switchTab 只调一次。"""
        r = self._node_edge(r'''
  store.xj3_page_state_v1 = JSON.stringify({ ts: Date.now() - 500,
    tab: 'terminal', draft: '幂等草稿', scrollTop: 100 });
  els['chat-history'].scrollHeight = 900; els['chat-history'].clientHeight = 600;
  const dom = handlers['DOMContentLoaded:bub']; const load = handlers['win:load'];
  if (!dom || !load) throw new Error('dual mount hooks missing');
  dom(); load();
  results.draft = els['chat-input'].value;
''')
        self.assertEqual(r.get("fatal", ""), "", msg=str(r.get("fatal")))
        self.assertEqual(r.get("draft"), "幂等草稿", msg="草稿必须恢复")
        self.assertEqual(r.get("switchCalls"), 1,
                         msg="双挂载重复触发不得二次 switchTab")

    def test_bridge_absent_restore_still_safe(self):
        """④桥缺席（__xiaoju3Console 未就绪）：switchTab 跳过，草稿仍回归。"""
        r = self._node_edge(r'''
  store.xj3_page_state_v1 = JSON.stringify({ ts: Date.now() - 500,
    tab: 'terminal', draft: '无桥草稿' });
  delete global.window.__xiaoju3Console;   // 桥缺席
  (handlers['DOMContentLoaded:bub'] || handlers['win:load'])();
  results.draft = els['chat-input'].value;
''')
        self.assertEqual(r.get("fatal", ""), "",
                         msg="桥缺席不得抛异常: %s" % r.get("fatal"))
        self.assertEqual(r.get("draft"), "无桥草稿",
                         msg="桥缺席只丢标签页维度，草稿必须恢复")
        self.assertFalse(r.get("switched"), msg="桥缺席不得触发 switchTab")

    def test_snapshot_field_gating(self):
        """⑤快照字段门控：空草稿与零滚动位不写入（防恢复脏数据覆盖现场）。"""
        r = self._node_edge(r'''
  els['chat-input'].value = '';        // 空草稿
  els['chat-history'].scrollTop = 0;   // 零滚动
  const key = handlers['keydown:cap'];
  if (!key) throw new Error('capture keydown handler missing');
  key({ key: 'F5', keyCode: 116, ctrlKey: false, metaKey: false,
        preventDefault() {} });
  const snap = JSON.parse(store['xj3_page_state_v1'] || 'null');
  results.snapKeys = snap ? Object.keys(snap).sort() : [];
''')
        self.assertEqual(r.get("fatal", ""), "", msg=str(r.get("fatal")))
        self.assertEqual(r.get("snapKeys"), ["ts"],
                         msg="空草稿/零滚动不得进快照: %s" % r.get("snapKeys"))


if __name__ == "__main__":
    unittest.main()
