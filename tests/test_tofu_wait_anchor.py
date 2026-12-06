# -*- coding: utf-8 -*-
"""批204c：TOFU 等待期保护静态锚（防回流）。

真机实锤（2026-12-05）：首连弹「信任这台中继？」期间，旧 3s 强杀掐死 ws
且 BRIDGE.fails++（3 次关桥回退直连=自签永连不上=永久卡死）。本批钉住：
- 桥开启时 3s 超时先查原生 trustState，弹窗未决=不掐、转等待轮询；
- 信任保存后同一条 ws 兜底 3s 内原地重连（不等 30s 退避）；
- 横幅等待期说人话（不再显示「正在重连（第 N 次）」误导）；
- 真失败路径保留（fails>=3 关桥语义不丢）。
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(p):
    with open(os.path.join(ROOT, p), encoding="utf-8") as fh:
        return fh.read()


class TofuWaitJsAnchors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = read("mobile_app.js")

    def test_fail_timer_probes_native_trust_state(self):
        self.assertIn("Plugins.RelayBridge.trustState", self.js)
        self.assertIn("function rcWaitTrust", self.js)
        self.assertIn("RELAY.tofuPending = true", self.js)

    def test_pending_state_never_kills_socket(self):
        # 等待期不掐 ws：rcWaitTrust 轮询体内不许出现 close
        i = self.js.index("function rcWaitTrust")
        j = self.js.index("function rcFailOld") if "function rcFailOld" in self.js[i:] \
            else len(self.js)
        body = self.js[i:]
        self.assertNotIn("ws.close()", body.split("if (waited > 130000)")[1]
                         .split("window.Capacitor")[0],
                         "等待轮询期间不许 close")

    def test_trusted_then_instant_reconnect_guard(self):
        self.assertIn("不等 30s 退避", self.js)
        self.assertIn("relayConnect();", self.js)

    def test_banner_human_text(self):
        self.assertIn("首次连接：请在手机弹窗里点「信任」——点完就自动连上",
                      self.js)
        self.assertIn("RELAY.tofuPending", self.js)

    def test_fast_fail_and_bridge_retire_kept(self):
        # 真失败路径原样保留（3s 超时、fails>=3 关桥）——等待保护不许吞掉它
        self.assertIn("}, 3000);", self.js)
        self.assertIn("localStorage.setItem('xj3_bridge', '0')", self.js)
        self.assertIn("桥模式异常，已自动回退直连", self.js)

    def test_state_cleared_on_open_and_close(self):
        # 清理点：onopen / onclose / rcWaitTrust 三分支（轮询退出/130s 超时/信任已决）
        self.assertGreaterEqual(self.js.count("RELAY.tofuPending = false"), 3,
                                "onopen/onclose/等待结束至少三处清理")


class TofuWaitPluginAnchors(unittest.TestCase):
    def test_trust_state_method_exists(self):
        src = read(os.path.join("android_app", "android", "app", "src",
                                "main", "java", "com", "xun", "xiaoju3",
                                "RelayBridgePlugin.java"))
        self.assertIn("public void trustState(PluginCall call)", src)
        self.assertIn('"pending"', src)
        self.assertIn('"known"', src)


class ThreeSourceSync(unittest.TestCase):
    def test_mobile_app_js_copies_identical(self):
        base = read("mobile_app.js")
        for copy in (os.path.join(ROOT, "android_app", "www", "mobile_app.js"),
                     os.path.join(ROOT, "android_app", "android", "app",
                                  "src", "main", "assets", "public",
                                  "mobile_app.js")):
            self.assertEqual(base, read(os.path.relpath(copy, ROOT)),
                             "漂移: %s" % copy)


class AdoptNoReloadAnchors(unittest.TestCase):
    """批204e：扫码领养后不许整页 reload（真机实锤：reload 重跑 CHAIN 串行
    加载 libsodium 1.3MB 解析——「扫完码到弹信任等十几秒，黄花菜都凉了」）。
    领养必须就地灌配置 + relayInit() 立即连。"""

    def test_adopt_connects_in_place(self):
        js = read("mobile_app.js")
        i = js.index("function adoptRelayPayload")
        j = js.index("function renderRelaySection", i) if \
            "function renderRelaySection" in js[i:] else \
            js.index("/* ---- 中继模式卡", i)
        body = js[i:j]
        self.assertIn("RELAY.on = true;", body, "领养必须就地启用中继")
        self.assertIn("relayInit();", body, "领养必须立即发起连接")
        self.assertIn("BRIDGE.loopBase = null;", body, "旧桥必须失效重建")
        self.assertNotIn("location.reload", body, "领养路径禁止整页 reload")

    def test_stale_fail_timer_guard(self):
        js = read("mobile_app.js")
        self.assertIn("RELAY.ws !== ws || RELAY.state !== 'connecting'", js,
                      "旧连接残留定时器不许污染新连接失败计数")


class BootFastAnchors(unittest.TestCase):
    """批204e②：启动提速三刀的锚（横幅重连钮/加载链重排+等待环/TOFU 预热）。"""

    @classmethod
    def setUpClass(cls):
        cls.html = read("mobile.html")

    def test_banner_has_reconnect_button(self):
        self.assertIn('id="mReconnectNow"', self.html)
        self.assertIn("立即重连", self.html)

    def test_chain_order_core_and_app_first(self):
        m = re.search(r"var CHAIN = \[(.*?)\];", self.html, re.S)
        self.assertTrue(m, "CHAIN 定义缺失")
        chain = re.findall(r"'([^']+)'", m.group(1))
        self.assertEqual(chain[0], "xj3_network_core.js")
        self.assertEqual(chain[1], "mobile_app.js")
        self.assertIn("libsodium.js", chain[2:])
        self.assertIn("__XJ3_BOOT_PENDING_SODIUM", self.html)

    def test_relay_init_waits_for_sodium(self):
        js = read("mobile_app.js")
        self.assertIn("__XJ3_BOOT_PENDING_SODIUM", js)
        self.assertIn("RELAY.sodiumWaits", js)

    def test_reconnect_button_wired(self):
        js = read("mobile_app.js")
        self.assertIn("getElementById('mReconnectNow')", js)
        self.assertIn("function bindReconnectNow", js)
        self.assertIn("bindReconnectNow();", js)

    def test_tofu_probe_exists_and_cleaned(self):
        js = read("mobile_app.js")
        self.assertIn("__xj3TofuProbe", js)
        self.assertIn("__xj3TofuProbeClosed = true", js)


if __name__ == "__main__":
    unittest.main()
