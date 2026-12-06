# -*- coding: utf-8 -*-
"""批204c：桥 wsBase http→ws 致命 bug 修复锚（真机/模拟器 CDP 双实锤：
wsBase 返回 http:// → new WebSocket('http://…') 直接抛异常 → 桥从未成功过）。

锚定三层：
1. Java：wsBase 必须返回 ws://127.0.0.1:<port>，不许再出现 http://；
2. JS：normalizeWsUrl 同时归一 http:/https:（尾斜杠剥离），旧「只换 https」
   形态必须绝迹，并挂到 window.__xj3Mobile；
3. node 功能桩：复用 test_mobile_relay 的桩环境真跑 mobile_app.js，断言
   四种输入的归一化结果（纯函数桩测，不真连任何服务器）。"""
import importlib.util
import json
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

JAVA = os.path.join(ROOT, "android_app", "android", "app", "src", "main",
                    "java", "com", "xun", "xiaoju3", "RelayBridgePlugin.java")


def read(p):
    with open(os.path.join(ROOT, p), encoding="utf-8") as fh:
        return fh.read()


class JavaAnchor(unittest.TestCase):
    def test_ws_base_is_ws_scheme(self):
        src = read(os.path.relpath(JAVA, ROOT).replace("\\\\", "\\"))
        self.assertIn('ret.put("wsBase", "ws://127.0.0.1:" + port);', src)
        self.assertNotIn('ret.put("wsBase", "http://', src)


class JsAnchor(unittest.TestCase):
    def test_normalize_handles_http_and_https(self):
        js = read("mobile_app.js")
        self.assertIn("function normalizeWsUrl(u)", js)
        self.assertIn("replace(/^https:/i, 'ws:')", js)
        self.assertIn("replace(/^http:/i, 'ws:')", js)

    def test_old_https_only_form_eradicated(self):
        js = read("mobile_app.js")
        self.assertNotIn(".replace(/^https:/, 'ws:')", js,
                         "旧「只换 https」形态必须全部改为 normalizeWsUrl")

    def test_call_sites_use_normalize(self):
        js = read("mobile_app.js")
        self.assertIn("function rcOpenSocket(bridgeLoop)", js)
        self.assertIn("normalizeWsUrl(bridgeLoop || (RELAY.onLan", js)
        self.assertIn("rcOpenSocket(bridgeEnabled() ? BRIDGE.loopBase : null)", js)
        self.assertIn("normalizeWsUrl: normalizeWsUrl,", js)


class NodeFunctionalStub(unittest.TestCase):
    """node 桩环境真跑 mobile_app.js，验证归一化函数行为（不真连）。"""

    def setUp(self):
        if not shutil.which("node"):
            self.skipTest("环境无 node，跳过")

    def test_normalize_results(self):
        here = os.path.dirname(os.path.abspath(__file__))
        spec = importlib.util.spec_from_file_location(
            "relay_harness_tr", os.path.join(here, "test_mobile_relay.py"))
        tr = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tr)
        prefix = (tr.SODIUM_STUB + "\n"
                  + "global.__SEED = {'xj3_relay_on': '0'};\n"
                  + "global.__WS_MODE = 'ok';\n")
        footer = tr.FOOTER_TMPL % {"scenario": "wsnorm", "wait": 250}
        footer += ("\nconsole.log('__WS__' + JSON.stringify("
                   "(window.__xj3Mobile && window.__xj3Mobile.normalizeWsUrl)"
                   " ? ['http://127.0.0.1:17613/ws', 'https://pc.example:8443',"
                   " 'wss://relay.test:9301/', 'ws://127.0.0.1:1'].map("
                   "window.__xj3Mobile.normalizeWsUrl) : null));\n")
        proc = tr._run_node(prefix, extra_footer=footer, wait=250)
        out = proc.stdout.decode("utf-8", "replace")
        assert "__WS__" in out, "node 输出缺标记: " + out[-400:]
        got = json.loads(out[out.index("__WS__") + len("__WS__"):].splitlines()[0])
        self.assertEqual(got, [
            "ws://127.0.0.1:17613/ws",     # http → ws，路径保留
            "ws://pc.example:8443",        # https → ws
            "wss://relay.test:9301",       # wss 原样，尾斜杠剥
            "ws://127.0.0.1:1",            # ws 原样
        ])


class BridgeTimingAnchors(unittest.TestCase):
    """批204c③：桥异步启动时序锚（领养/连接必须先等桥就绪再开 socket）。"""

    def test_static_anchors(self):
        js = read("mobile_app.js")
        self.assertIn("if (BRIDGE.starting) { return BRIDGE.starting; }", js)
        self.assertIn("starting: null", js)
        self.assertIn("bridgeEnsure().then(function () {", js,
                      "领养路径必须先等桥就绪再 relayInit")
        self.assertIn("function rcOpenSocket(bridgeLoop)", js)
        self.assertIn("桥启动超时，本次走直连", js)   # 超时直连=如实报错不静默

    def test_adopt_waits_bridge_not_direct(self):
        here = os.path.dirname(os.path.abspath(__file__))
        spec = importlib.util.spec_from_file_location(
            "relay_harness_tr2", os.path.join(here, "test_mobile_relay.py"))
        tr = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tr)
        if not shutil.which("node"):
            self.skipTest("环境无 node，跳过")
        prefix = (tr.SODIUM_STUB + "\n"
                  + "global.__SEED = {'xj3_relay_on': '0'};\n"
                  + "global.__WS_MODE = 'ok';\n")
        driver = """
window.__CapStub = {
  isNativePlatform: function () { return true; },
  Plugins: { RelayBridge: {
    start: function (args) {
      return new Promise(function (res) {
        setTimeout(function () {
          res({ wsBase: 'ws://127.0.0.1:17613', port: 17613 });
        }, 200);   /* 桥异步启动 200ms（复现旧竞态窗口） */
      });
    },
    trustState: function () { return Promise.resolve({ pending: false, known: true }); }
  } }
};
setTimeout(function () {
  window.Capacitor = window.__CapStub;   /* 领养前注入（inApk 判据） */
  var M = window.__xj3Mobile;
  var good = '{"v":1,"type":"xj3relay","url":"wss://198.18.6.73:8443/",'
    + '"account":"xiaoju","device_id":"PHONE-A1B2",'
    + '"token":"' + 'ab'.repeat(32) + '","fp":"FD:1A:B7:69"}';
  global.__adoptOk = M.adoptRelayPayload(good);
}, 60);
"""
        footer = tr.FOOTER_TMPL % {"scenario": "bridgetiming", "wait": 1500}
        footer += ("\nsetTimeout(function () {"
                   "console.log('__BR__' + JSON.stringify({"
                   "adopt: global.__adoptOk, urls: (global.__wsLog || "
                   "{instances: []}).instances.map(function (w) { return w.url; }),"
                   " bridgeKept: (global.localStorage.getItem('xj3_bridge') || '1') }));"
                   "}, 1200);\n")
        proc = tr._run_node(prefix, extra_footer=driver + footer, wait=1500)
        out = proc.stdout.decode("utf-8", "replace")
        assert "__BR__" in out, out[-400:]
        got = json.loads(out[out.index("__BR__") + len("__BR__"):].splitlines()[0])
        self.assertTrue(got["adopt"])
        # 首连必须走桥（127.0.0.1 回环），绝不先打直连 wss（旧竞态的病灶）
        self.assertEqual(got["urls"][0], "ws://127.0.0.1:17613/ws",
                         "首连没走桥: %s" % got["urls"])
        self.assertTrue(all("127.0.0.1" in u for u in got["urls"]),
                        "出现了直连尝试: %s" % got["urls"])
        # 桥不许被自动关死
        self.assertEqual(got["bridgeKept"], "1")


if __name__ == "__main__":
    unittest.main()
