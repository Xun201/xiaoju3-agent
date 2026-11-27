"""M3.5 第 7 格「网络未验证」小条回归锚（2026-11-04 队长批方案 A·微信式通告栏）。

产品口径（队长 2026-11-04 拍板，调研 3 源交叉：微信/QQ=顶部通告栏持续在场
不挡操作；京东=snackbar；行业共识=禁弹窗）：
  caps 拉取失败且非 lan_only → 顶部温和通告「网络未验证，云功能暂不可用
  ——恢复后自动开启」；拉取成功或 lan_only → 自动消失。

技术形态：复用 relayBanner 基建（#mRelayBanner 静态节点），capsState 三态
机 + 让位守卫（中继模式/主横幅在场时不画，防双横幅噪音与叙事冲突）。

锚：
  一类语句锚——小条函数形态/让位守卫/fetch 三态写 capsState；
  一类 node 运行时锚——抽真函数体驱动「未验证→画条/lan_only→不画/
  拉取成功→清条/让位→不画」四行为。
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


class CapsStripAnchorTests(unittest.TestCase):
    """第 7 格小条语句形态锚。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")

    def test_caps_state_and_strip_function(self):
        """capsState 三态机+小条函数存在，未验证态文案精确（微信式温和通告）。"""
        sec = _span(self.js, "var capsState = 'unknown';", "function fetchCapabilities() {")
        self.assertIn("function capsStripUpdate() {", sec)
        self.assertIn("'网络未验证，云功能暂不可用——恢复后自动开启'", sec)

    def test_yield_guards(self):
        """让位守卫：中继模式（RELAY.on）与主横幅在场都不画小条（防双横幅）。"""
        sec = _code_only(_span(self.js, "function capsStripUpdate() {", "function fetchCapabilities() {"))
        self.assertIn("var yieldToOthers = RELAY.on || !isLinked();", sec)   # 批197c：连通判据唯一化
        self.assertIn("if (yieldToOthers) { capsStripShown = false; return; }", sec)

    def test_lan_only_never_shows_strip(self):
        """lan_only 本地开关=用户明示不用云，永不画小条。"""
        sec = _code_only(_span(self.js, "function capsStripUpdate() {", "function fetchCapabilities() {"))
        self.assertIn("if (capsState === 'unknown' && !lanOnly) {", sec)

    def test_fetch_sets_caps_state_both_paths(self):
        """fetch 成功=ok（无论 caps 开关）；失败=unknown；无中继配置=unknown+联动。"""
        sec = _code_only(_span(self.js, "function fetchCapabilities() {", "var bgPaused = false;"))
        self.assertIn("capsState = 'ok';", sec)
        self.assertIn("capsState = 'unknown';", sec)
        self.assertIn("if (!relayUrl) { capsStripUpdate(); return; }", sec)

    def test_strip_hooked_into_single_source(self):
        """小条挂进 updateBannerText 单一声源（任何状态变迁自动 repaint）。"""
        ub = _code_only(_span(self.js, "function updateBannerText() {", "function flushDrafts() {"))
        self.assertIn("if (typeof capsStripUpdate === 'function') { capsStripUpdate(); }", ub)

    def test_three_source_sync(self):
        """三源同步纪律：源码=assets/public 副本（www 为构建产物不入库）。"""
        src = _read("mobile_app.js")
        asset = _read("android_app", "android", "app", "src", "main",
                      "assets", "public", "mobile_app.js")
        self.assertEqual(src, asset, "mobile_app.js 源件与 APK assets 副本必须逐字节一致")


class CapsStripRuntimeTests(unittest.TestCase):
    """node 运行时行为锚：抽真 capsStripUpdate+relayBanner 桩驱动四行为。"""

    PAYLOAD = r"""
(async function () {
  var out = {};
  var shown = null;   /* relayBanner 桩记录最后文案（''=清条） */
  global.relayBanner = function (t) { shown = t; };
  global.RELAY = { on: false };
  global.banner = { hidden: true };
  /* 批197c：连通判据唯一化后，桩按"横幅在场=不可达"补 isLinked */
  global.isLinked = function () { return !!banner.hidden; };
  var store = {};
  global.localStorage = { getItem: function (k) { return store[k] || null; } };
  %STRIP%
  global.__c = { update: capsStripUpdate, setState: function (s) { capsState = s; } };
  // ①未验证+非 lan_only → 画条
  global.__c.update();
  out.unknown_shows = shown;
  // ②lan_only → 不画（且此前画过则清）
  store['xj3_transit_mode'] = 'lan_only';
  global.__c.update();
  out.lan_only_after_show = shown;
  // ③拉取成功 → 清条
  store['xj3_transit_mode'] = 'official';
  global.__c.setState('ok');
  global.__c.update();
  out.ok_clears = shown;
  // ④让位：中继模式开 → 不画并自我清除
  global.RELAY.on = true;
  global.__c.setState('unknown');
  global.__c.update();
  out.relay_on_yields = shown;
  console.log('__OUT__' + JSON.stringify(out));
})();
"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")

    def _run_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node 不在 PATH")
        strip = _span(self.js, "var capsState = 'unknown';", "function fetchCapabilities() {")
        script = self.PAYLOAD.replace("%STRIP%", strip)
        r = subprocess.run([node, "-e", script], capture_output=True,
                           text=True, timeout=30, encoding="utf-8",
                           cwd=PROJECT_ROOT)
        self.assertEqual(r.returncode, 0, r.stderr[-600:])
        line = [l for l in r.stdout.splitlines() if l.startswith("__OUT__")][-1]
        return json.loads(line[len("__OUT__"):])

    def test_strip_four_behaviors(self):
        out = self._run_node()
        self.assertIn('网络未验证', out['unknown_shows'])
        self.assertEqual(out['lan_only_after_show'], '')
        self.assertEqual(out['ok_clears'], '')
        self.assertEqual(out['relay_on_yields'], '')


if __name__ == "__main__":
    unittest.main()
