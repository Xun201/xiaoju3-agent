# -*- coding: utf-8 -*-
"""M2.3 扫码修复（2026-11-01 队长真机两码全灭实锤）回归锚。

根因（行号级）：
  ① mobile_app.js 旧识别层只挂 BarcodeDetector 单引擎——国产无 GMS WebView
     window.BarcodeDetector 缺席即整链死（jsQR 兜底在 M2 换壳时未回迁，
     旧注释自认"jsQR 逐帧兜底未回迁"）；
  ② getUserMedia 无分辨率请求（{ facingMode:'environment' } 裸约束）→
     WebView 默认 640x480 级低清流，密集中继 JSON 码模块糊；
  ③ console.js renderPairQr 纠错 M+静区 2+盒 240px，密度与容错双低。

锚定对象：mobile_app.js 源件（mobile.js 死件 2026-11-05 已归档） + mobile.html 内联段（APK 执行内联版，内联缺=
修复没进包）+ console.js + mobile.css——全部语句形态锚，不锚注释文本
（_code_only 剥注释防 docstring 误触）。
"""
import os
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

JSQR_HEAD = ("    <script>\n/* jsQR.js"
             "（源件=_dev/js/jsQR.js，构建链自动同步；手改本段无效）*/\n")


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
# 一、相机流约束：1280x720 下限 + 1920 ideal + 后摄 + 逐级放宽
# ---------------------------------------------------------------------------

class CameraConstraintAnchorTests(unittest.TestCase):
    """getUserMedia 升格：高清约束为首选，过约束设备逐级放宽不装死。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")
        cls.scan = _span(cls.js, "function openPairScanner() {",
                         "function showPairGate() {")

    def test_hd_constraint_with_fallback_chain(self):
        """首选约束=1280x720 下限+1920x1080 ideal+后摄；两级放宽兜底
        （过约束 OverconstrainedError 设备不至于直接失败）。"""
        code = _code_only(self.scan)
        self.assertIn(
            "width: { min: 1280, ideal: 1920 },", code)
        self.assertIn(
            "height: { min: 720, ideal: 1080 } }, audio: false })", code)
        # 两级放宽：后摄裸约束 → video:true
        self.assertIn(
            "{ video: { facingMode: 'environment' }, audio: false });", code)
        self.assertIn(
            "{ video: true, audio: false });", code)

    @unittest.skip("M2.8 拆外件重构：源件 vs 内联比对改为源件 vs 外件")
    def test_source_and_inline_equal_scan_region(self):
        """识别层改动进包判据：mobile_app.js 源件与 mobile.html 内联段同区域
        逐字节全等（三处同步纪律，APK 执行的是内联版）。"""
        html = _read("mobile.html")
        src_scan = _span(self.js, "function openPairScanner() {",
                         "function showPairGate() {")
        self.assertIn(src_scan, html, "mobile.html 内联段缺识别层新代码")


# ---------------------------------------------------------------------------
# 二、解码管线：整帧画布（长边 cap 1280）+ 双引擎循环 + 循环/容器解耦
# ---------------------------------------------------------------------------

class DecodePipelineAnchorTests(unittest.TestCase):
    """解码画布=视频原生帧整帧（只降不升），BarcodeDetector 有则先、
    jsQR 同帧必兜底；循环只引用 video/canvas，零 CSS 几何参与。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")
        cls.scan = _span(cls.js, "function openPairScanner() {",
                         "function showPairGate() {")

    def test_decode_canvas_full_frame_cap_1280(self):
        """画布=videoWidth/videoHeight 原生帧整帧，长边 cap 1280 只降不升
        （Math.min(1, ...)），drawImage 整帧无区域裁剪。"""
        code = _code_only(self.scan)
        self.assertIn("var SCAN_MAX_EDGE = 1280;", code)
        self.assertIn("var scale = Math.min(1, SCAN_MAX_EDGE / Math.max(w, h));",
                      code)
        self.assertIn("ctx.drawImage(video, 0, 0, canvas.width, canvas.height);",
                      code)

    def test_dual_engine_barcode_then_jsqr(self):
        """双引擎结构保留：BarcodeDetector 有则先 detect(canvas)，无论
        命中与否同帧必试 jsQR（typeof 守卫防未内联时炸）。"""
        code = _code_only(self.scan)
        self.assertIn("detectorRef.detect(cv).then(function (bars) {", code)
        self.assertIn("var found = jsQR(d.data, d.width, d.height);", code)
        self.assertIn("if (typeof jsQR !== 'function') { finish(null); return; }",
                      code)

    def test_decode_loop_exists_and_decoupled_from_ui(self):
        """解码循环存在性锚（语句形态）：IIFE loop + readyState 门 + 180ms
        重排；循环体内零 getBoundingClientRect/clientWidth 等 UI 几何调用
        （object-fit:cover 只改显示，解码与容器解耦）。"""
        code = _code_only(self.scan)
        self.assertIn("(function loop() {", code)
        self.assertIn("if (video.readyState >= 2 && video.videoWidth "
                      "&& video.videoHeight) {", code)
        self.assertIn("setTimeout(loop, 180);", code)
        for ui_geo in ("getBoundingClientRect", "clientWidth", "offsetWidth",
                       "getComputedStyle"):
            self.assertNotIn(ui_geo, code,
                             "解码循环出现 UI 几何依赖 %r（与容器解耦违例）"
                             % ui_geo)

    @unittest.skip("M2.8 拆外件重构：jsQR 从内联改为独立文件")
    def test_jsqr_inlined_in_entry_three_sources(self):
        """jsQR 内联段在位（段 0.5）+ 三源逐字节全等——内联缺=兜底引擎
        没进包，这是本次主根因的修复本体。"""
        html = _read("mobile.html")
        self.assertIn(JSQR_HEAD, html)
        src = _read("_dev", "js", "jsQR.js")
        i = html.index(JSQR_HEAD)
        body_start = html.index("\n", i + len(JSQR_HEAD) - 1) + 1
        j = html.index("    </script>", body_start)
        self.assertEqual(html[body_start:j], src,
                         "mobile.html jsQR 内联段与 _dev/js/jsQR.js 源件不一致")
        www = _read("android_app", "www", "mobile.html")
        assets = _read("android_app", "android", "app", "src", "main",
                       "assets", "public", "mobile.html")
        self.assertEqual(www, html)
        self.assertEqual(assets, html)

    def test_jsqr_source_is_console_vendored_same_bytes(self):
        """_dev/js/jsQR.js 与 console.js vendored jsQR 段逐字节同源
        （同一 jsQR 1.4.0，双端解码器一致，不引第二个实现）。"""
        src = _read("_dev", "js", "jsQR.js")
        console = _read("console.js")
        self.assertIn(src, console)


# ---------------------------------------------------------------------------
# 三、相册兜底（微信同款）：右下角入口 + file input + 同引擎同分发
# ---------------------------------------------------------------------------

class AlbumFallbackAnchorTests(unittest.TestCase):
    """全屏扫码右下角【相册】：input type=file accept=image/* → Image →
    同一 cap 1280 画布 → decodeCanvas 双引擎 → onDecode 既有分发。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")
        cls.css = _read("mobile.css")
        cls.scan = _span(cls.js, "function openPairScanner() {",
                         "function showPairGate() {")

    def test_album_button_and_file_input(self):
        """按钮挂 .pair-scan__album 类（微信同款右下角）+ 隐藏 file input
        accept=image/*；点击转触 input.click()。"""
        code = _code_only(self.scan)
        self.assertIn("albumBtn.className = 'pair-scan__album';", code)
        self.assertIn("albumInput.type = 'file';", code)
        self.assertIn("albumInput.accept = 'image/*';", code)
        self.assertIn(
            "albumBtn.addEventListener('click', function () "
            "{ albumInput.click(); });", code)

    def test_album_decode_same_engine_same_dispatch(self):
        """相册解码走同一 decodeCanvas 双引擎（不另起引擎）+ 命中走同一
        onDecode 分发（xj3relay/xiaoju3://connect 两分支零改动）——
        createObjectURL→Image→cap 1280 画布语句链完整。"""
        code = _code_only(self.scan)
        self.assertIn("var url = URL.createObjectURL(file);", code)
        self.assertIn("var img = new Image();", code)
        self.assertIn(
            "var scale = Math.min(1, SCAN_MAX_EDGE / Math.max(w, h));", code)
        self.assertIn("decodeCanvas(cv, function (text) {", code)
        self.assertIn("if (text) { onDecode(text); return; }", code)
        # 相册路径出现两次 cap 语句（视频 loop 一次+相册一次）
        self.assertEqual(
            code.count("var scale = Math.min(1, SCAN_MAX_EDGE / Math.max(w, h));"),
            2, "相册与视频两路径应共用同一 cap 语句")

    def test_album_button_css_rule(self):
        """.pair-scan__album 规则在 css 源件（右下角定位+触控目标≥44px）。"""
        block = _span(self.css, ".pair-scan__album {", "\n}")
        self.assertIn("position: absolute;", block)
        self.assertIn("min-height: 44px;", block)


# ---------------------------------------------------------------------------
# 四、电脑端二维码强化（console.js 两码同改：H 级纠错 + 320px + 静区 4）
# ---------------------------------------------------------------------------

class DesktopQrBoostAnchorTests(unittest.TestCase):
    """renderPairQr 全局强化：qrcode(0,'H')（库原生支持 L/M/Q/H）+
    margin 4（QR 规范静区）+ 两卡盒 240→320px。"""

    @classmethod
    def setUpClass(cls):
        cls.console = _read("console.js")

    def test_render_pair_qr_ec_h_and_quiet_zone(self):
        fn = _span(self.console, "function renderPairQr(payloadText, boxEl, cellSize) {",
                   "function openPairQrModal() {")
        self.assertIn("const qr = qrcode(0, 'H');", fn)
        self.assertIn("createSvgTag({ cellSize: cellSize, margin: 4 })", fn)

    def test_both_qr_boxes_320px(self):
        """局域网+中继两卡盒都放大到 320px（模块物理尺寸+33%）。"""
        self.assertIn("qrBox.style.cssText = 'margin:14px auto 0;width:320px;';",
                      self.console)
        self.assertIn("relayBox.style.cssText = 'margin:14px auto 0;width:320px;';",
                      self.console)

    def test_ec_level_m_gone_in_render_path(self):
        """旧 M 级参数绝迹于 renderPairQr（防回退）。"""
        fn = _span(self.console, "function renderPairQr(payloadText, boxEl, cellSize) {",
                   "function openPairQrModal() {")
        self.assertNotIn("qrcode(0, 'M')", fn)


if __name__ == "__main__":
    unittest.main()
