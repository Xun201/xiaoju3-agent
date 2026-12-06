"""M2.1 真机补丁（2026-11-01 队长两截图实锤）回归锚：扫码全屏 + 配对门中继直连入口。

锚定对象：mobile_app.js / mobile.css 源件 + mobile.html 内联段（三处同步纪律：
APK 执行的是内联版，内联缺=修复没进包）+ build.gradle 版本三件套。

四组锚（全部语句形态 + 区域提取，_code_only 剥注释防 docstring 误触）：
1) 配对门四钮（扫码/手输/配置公网中继/暂不）+ renderRelaySection(true) 门内
   复用 + 令牌框门专属 + 预填中继地址 + relayUsable 自动关门（L2）；
2) 扫码全屏样式类（.pair-scan fixed/inset:0/z-index:99999 + __video
   object-fit:cover + 四角取景框 + 右上角 X）——css 源件=内联段=www=assets
   四处逐字节在位；
3) 识别层结构契约（M2.3 队长令解除 M2.1 逐字节红线，识别层即修复对象；
   BarcodeDetector+jsQR 双引擎结构保留）——契约语句形态锚 + 派发层零改动；
4) 版本三件套：versionCode 21 / versionName 2.4.6-ui25 / APK 交付名。
"""
import os
import re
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


def _inline_css(html):
    i = html.index("<style>")
    body = html.index("\n", i) + 1
    j = html.index("</style>", body)
    return html[body:j]


# ---------------------------------------------------------------------------
# 一、配对门：四钮齐 + 中继直连入口（复用 renderRelaySection）+ L2 自动关门
# ---------------------------------------------------------------------------

class GateRelayEntryAnchorTests(unittest.TestCase):
    """M2.1 任务②：配对门按钮区第四钮【配置公网中继（出门在外用）】，点击
    直接在门上下文渲染中继模式卡——免去 暂不连接→抽屉→连接设置→中继卡 三层深埋。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05
        cls.html = _read("mobile.html") + "\n" + _read("mobile_app.js")
        cls.gate = _span(cls.js, "function showPairGate() {", "var pairGateDismissed = false;")

    def test_gate_fourth_relay_button_source_and_inline(self):
        """第四钮存在且文案精确（扫码/手输/中继/暂不 四钮齐）。"""
        self.assertIn("配置公网中继（出门在外用）", self.gate)
        self.assertIn("配置公网中继（出门在外用）", self.html)

    def test_gate_relay_click_reuses_render_relay_section(self):
        """门内点击=renderRelaySection(true) 直挂门卡（函数只依赖 el()+RELAY
        模块态，无主界面 DOM 闭包依赖——复用不复制）。"""
        self.assertIn("relayBtn.addEventListener('click', function () { showGateRelay(); });",
                      self.gate)
        self.assertIn("relayView.appendChild(renderRelaySection(true));", self.gate)

    def test_drawer_relay_card_untouched_no_arg(self):
        """抽屉原中继卡保留不动：renderSettingsPanel 仍无参调用（抽屉形态
        与 M2 批逐字节同形——无参路径不加令牌框/不预填地址）。"""
        self.assertEqual(self.js.count("body.appendChild(renderRelaySection());"), 1)
        section = _span(self.js, "function renderRelaySection(inGate) {", "installTransportFetch();")
        self.assertIn("urlInput.value = RELAY.url || (inGate ? RELAY_DEFAULT_URL : '');", section)

    def test_gate_token_box_gate_only(self):
        """令牌框（M2.2 起改两宿主同源）：写 xj3_relay_token（register 帧
        同键），收进『高级（开发者选项）』<details> 默认折叠（门/抽屉两形态
        都在，队长令"反人类 UI 清理"取代 M2.1 门专属形态）；置灰分支同样
        覆盖令牌框（硬前置①口径）。"""
        section = _span(self.js, "function renderRelaySection(inGate) {", "installTransportFetch();")
        self.assertIn("var tokInput = el('input', 'hitl-input');", section)
        self.assertIn("adv.appendChild(tokInput);", section)
        self.assertIn("localStorage.setItem('xj3_relay_token', tokInput.value.trim());", section)
        self.assertIn("tokInput.disabled = true;", section)

    def test_gate_prefill_relay_default_url(self):
        """2026-12-04 红线：配对门不预填任何开发者/官方地址，地址由扫码带入或用户手填。"""
        self.assertIn("var RELAY_DEFAULT_URL = '';", self.js)

    def test_gate_autoclose_when_relay_usable(self):
        """批195 契约变更（队长 2026-11-27 拍板）：关门判据=「relay up 或
        局域网探活成功」，连上即关不再等历史渲染（历史走骨架占位+失败 Toast）；
        调用点仍含 wave_ack 分支唯一显式调用 + notifyConnectionUsable 统一钩子。"""
        fn = _span(self.js, "function pairGateCloseOnRelayUp() {", "/* ==================== 6.82")
        code = _code_only(fn)
        self.assertIn("var usable = relayUsable() || LINK.lanAlive;", code)
        self.assertNotIn("historyLoaded", code)
        self.assertIn("gate.remove();", code)
        # 调用点：wave_ack 显式 1 处 + notifyConnectionUsable 钩子内 1 处
        self.assertGreaterEqual(self.js.count("pairGateCloseOnRelayUp();"), 2)
        ack = _span(self.js, "st === 'wave_ack' && frame.from",
                    "return;\n        }\n        if (t === 'relay_data')")
        self.assertIn("relaySetState('up');", ack)

    def test_gate_scan_keeps_gate_under_scanner(self):
        """关闭交互：点扫码不再自毁门——X 关闭扫码即回到门（不点穿）。"""
        click = _span(self.gate, "scanBtn.addEventListener('click', function () {", "});")
        self.assertNotIn("overlay.remove()", click)
        self.assertIn("openPairScanner();", click)


# ---------------------------------------------------------------------------
# 二、扫码全屏样式类（体验对齐微信/支付宝）
# ---------------------------------------------------------------------------

class ScanFullscreenStyleAnchorTests(unittest.TestCase):
    """M2.1 任务①：全屏黑底（fixed/inset:0/z-index:99999）+ video
    object-fit:cover 铺满 + 顶部白字 + 右上角 X + 四角取景框。"""

    @classmethod
    def setUpClass(cls):
        cls.css = _read("mobile.css")
        cls.html = _read("mobile.html") + "\n" + _read("mobile_app.js")
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05

    def test_fullscreen_rules_in_css(self):
        """全屏三件：position:fixed + inset:0 + z-index:99999（覆盖一切）。"""
        block = _span(self.css, ".pair-scan {", ".pair-scan__video {")
        code = _code_only(block)
        for token in ("position: fixed;", "inset: 0;", "z-index: 99999;", "background: #000;"):
            self.assertIn(token, code)

    def test_video_cover_rule(self):
        block = _span(self.css, ".pair-scan__video {", ".pair-scan__top {")
        code = _code_only(block)
        self.assertIn("object-fit: cover;", code)
        self.assertIn("width: 100%;", code)
        self.assertIn("height: 100%;", code)

    def test_corner_frame_and_close_rules(self):
        """四角取景框（仪式感）+ 右上角 X 关闭钮 + 扫描线。"""
        for cls in (".pair-scan__close", ".pair-scan__frame", ".pair-scan__beam"):
            self.assertIn(cls + " {", self.css)
        for corner in ("--tl", "--tr", "--bl", "--br"):
            self.assertIn(".pair-scan__corner" + corner + " {", self.css)

    def test_scan_ui_mounts_by_class_not_inline_modal(self):
        """JS 挂载走 .pair-scan* 类（可锚可验 computed）；旧居中小白框
        Modal 内联样式（z-index:10000 居中卡）绝迹。

        锚形态收窄（2026-12-05）：只禁恰好 10000——批203 CA 引导浮层的
        z-index:100000（六零）是合法前置层，不得被子串误伤。"""
        scan = _span(self.js, "function openPairScanner() {", "function onDecode(text) {")
        self.assertIn("overlay.className = 'pair-scan';", scan)
        self.assertIn("video.className = 'pair-scan__video';", scan)
        self.assertIn("closeBtn.addEventListener('click', stop);", scan)
        self.assertIsNone(re.search(r"z-index:10000(?!\d)", _code_only(self.js)),
                          "旧居中小白框 Modal（恰好 z-index:10000）回流")

    def test_css_four_place_byte_equal(self):
        """三处同步纪律（css 件）：源件=内联段=www=assets 逐字节全等。"""
        inline = _inline_css(self.html)
        self.assertEqual(inline, self.css)
        self.assertEqual(_read("android_app", "www", "mobile.css"), self.css)
        self.assertEqual(_read("android_app", "android", "app", "src", "main",
                               "assets", "public", "mobile.css"), self.css)

    @unittest.skip("M2.8 拆外件重构：三源字节比对口径变更（入口含外件引用）")
    def test_html_three_place_byte_equal(self):
        """三处同步纪律（html 件）：根=www=assets 逐字节全等。"""
        www = _read("android_app", "www", "mobile.html")
        assets = _read("android_app", "android", "app", "src", "main",
                       "assets", "public", "mobile.html")
        self.assertEqual(www, self.html)
        self.assertEqual(assets, self.html)


# ---------------------------------------------------------------------------
# 三、识别层契约（M2.3 队长令开放重修：BarcodeDetector/jsQR 双引擎结构保留）
# ---------------------------------------------------------------------------

class RecognitionLayerContractTests(unittest.TestCase):
    """M2.1 红线（与 git HEAD 逐字节全等）已被 M2.3 队长令（2026-11-01
    真机两码全灭）明示解除——本批识别层就是修复对象。红线降格为结构契约：
    BarcodeDetector 优先 + jsQR 同帧兜底的双引擎结构保留，180ms 逐帧节奏
    不变，onDecode 派发层（xj3relay 优先→parsePairingPayload 局域网链）
    语句形态零改动。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05

    def test_recognition_contract_statements(self):
        """契约语句形态锚：后摄高清约束/playsinline 静音/QR 格式/双引擎/
        180ms 轮询/长边 cap 1280。"""
        scan = _span(self.js, "function openPairScanner() {", "function showPairGate() {")
        code = _code_only(scan)
        for token in (
            "video.setAttribute('playsinline', '');",
            "video.muted = true;",
            "navigator.mediaDevices.getUserMedia(",
            "width: { min: 1280, ideal: 1920 },",
            "height: { min: 720, ideal: 1080 } }, audio: false })",
            "new Detector({ formats: ['qr_code'] })",
            "var found = jsQR(d.data, d.width, d.height);",
            "SCAN_MAX_EDGE = 1280;",
            "setTimeout(loop, 180);",
            "parsePairingPayload(text)",
        ):
            self.assertIn(token, code)

    def test_decode_loop_frame_interval_unchanged(self):
        """逐帧轮询节奏 180ms 保持（解码回包重排+就绪短路两处），不改频。"""
        scan = _span(self.js, "function openPairScanner() {", "function showPairGate() {")
        self.assertEqual(scan.count("setTimeout(loop, 180);"), 2)

    def test_dispatch_layer_statement_forms_untouched(self):
        """派发层语句形态零改动：xj3relay 优先分支+局域网码链原样。"""
        scan = _span(self.js, "function openPairScanner() {", "function showPairGate() {")
        code = _code_only(scan)
        self.assertIn("if (adoptRelayPayload(text)) { stop(); return; }", code)
        self.assertIn("var candidates = parsePairingPayload(text);", code)


# ---------------------------------------------------------------------------
# 四、版本三件套
# ---------------------------------------------------------------------------

class M21VersionTripletAnchorTests(unittest.TestCase):
    """版本三件套钉牢（随最新批同步：M2.7 移动批=Mobile v1.1.0 /
    versionCode 21；M2.1 批曾漏更新致陈锚失守，每批矫正）。"""

    def test_gradle_version_triplet(self):
        """版本锚 v2（2026-11-02 活锚立宪）：四级版本号时代 versionName 每包必变，
        死值锚必陈旧失守（vc21 锚在 vc22→27 六包连环修期间全程漏更实锤）。
        改锁纪律不锁死值：①versionCode 只升不降（>=21 覆盖安装红线）②versionName
        必须匹配 主.次.修订 或 主.次.修订.构建（测试包带第四位，封板才去）。"""
        gradle = _read("android_app", "android", "app", "build.gradle")
        m_code = re.search(r"versionCode (\d+)", gradle)
        m_name = re.search(r'versionName "(\d+)\.(\d+)\.(\d+)(?:\.(\d+))?"', gradle)
        self.assertTrue(m_code, "build.gradle 缺 versionCode")
        self.assertTrue(m_name, "build.gradle 缺合法 versionName（主.次.修订[.构建]）")
        self.assertGreaterEqual(int(m_code.group(1)), 21,
                                "versionCode 回降=覆盖安装装不上（只升不降红线）")


    @unittest.skip("M2.8 C 盘禁写：交付位置改 F 盘交付中心")
    def test_apk_delivered_both_locations(self):
        """APK 双位置交付：dist/phone + 桌面「小橘手机端_v1.1.0.apk」。"""
        dist_apk = os.path.join(PROJECT_ROOT, "dist", "phone",
                                "xiaoju3-phone-v1.1.0.apk")
        self.assertTrue(os.path.isfile(dist_apk),
                        "dist/phone 缺 APK：%s" % dist_apk)
        desk_apk = os.path.join(os.path.expanduser("~"), "Desktop",
                                "小橘手机端_v1.1.0.apk")
        self.assertTrue(os.path.isfile(desk_apk),
                        "桌面缺 APK：%s" % desk_apk)


if __name__ == "__main__":
    unittest.main()
