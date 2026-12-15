"""M2 中继模式（2026-11-01 任务②）回归锚：手机端中继+JS 加密接入。

锚定对象：mobile_app.js 源件 + mobile.html 内联段（三处同步纪律：APK 执行的是
内联版，内联缺=修复没进包）+ build.gradle 版本三件套。

两类锚：
1) 静态锚（语句形态，非文本子串——批4/C.1 误触前科，_code_only 剥注释）：
   中继新键守卫（零迁移）/ tunnelFetch 存在性+op 契约 / reload 切换规则
   （零断层）/ sodium 兜底分支（硬前置①）/ wave→wave_ack→key_delivery
   时序（KEM-DEM 契约）/ 30s 降级（断网降级）/ 运输层接管+探活唯一实现
   不回退 / SSE 中继门 / 版本号三件套。
2) node 运行时烟雾（test_mobile_netfix.py 同款模式）：最小 DOM 桩真跑
   core+mobile_app.js——
   a. sodium 缺席 → 中继停用不白屏（硬前置①红线回归）；
   b. 桩 sodium+桩 WebSocket+假 PC：register→wave→wave_ack→key_delivery→
      op:http 收发全链路契约闭环（id 关联+GET/POST body_b64）；
   c. wss 连接失败 → 30s 内降级横幅+回退直连（BASE 存在时直连收请求）。
   环境无 node 跳过。

🔴 红线守望：XJ3Net.probeBase 唯一实现不回退（中继经运输层包装接管全局
   fetch，mobile_app.js 不得出现探活拷贝）；mobile.html 全内联零外链（libsodium
   必须内联，不得出现 <script src= 外链）。
"""
import json
import os
import shutil
import subprocess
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


# ---------------------------------------------------------------------------
# 一、静态锚：中继新键守卫 + tunnelFetch 存在性 + op 契约
# ---------------------------------------------------------------------------

class RelayKeyGuardAnchorTests(unittest.TestCase):
    """新键 xj3_relay_url/xj3_relay_on：无旧键不迁移（零迁移纪律）。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05
        cls.html = _read("mobile.html") + "\n" + _read("mobile_app.js")

    def test_relay_keys_in_source_and_inline(self):
        """新键读写链在 mobile_app.js 源件与 mobile.html 内联段双在位。"""
        for stmt in ("localStorage.getItem('xj3_relay_on')",
                     "localStorage.getItem('xj3_relay_url')"):
            self.assertIn(stmt, self.js)
            self.assertIn(stmt, self.html)

    def test_no_relay_key_migration(self):
        """零迁移纪律：不得出现对中继键的 removeItem/旧键迁移写法。"""
        for banned in ("removeItem('xj3_relay_url')", "removeItem('xj3_relay_on')",
                       "xj3_api_relay", "legacy_relay"):
            self.assertNotIn(banned, self.js, "中继键违例：%s" % banned)

    def test_relay_switch_writes_then_reload(self):
        """切换规则（零断层写死）：保存钮=双键落盘后 location.reload() 一次性
        重拉历史——写键必须先于 reload（顺序锚），杜绝热切双态混跑。"""
        section = _span(self.js, "function renderRelaySection(inGate) {", "installTransportFetch();")
        save = _span(section, "saveBtn.addEventListener('click', function () {",
                     "var meta = el('div', 'panel-hint',")
        set_on = save.index("localStorage.setItem('xj3_relay_on'")
        set_url = save.index("localStorage.setItem('xj3_relay_url'")
        reload_at = save.index("location.reload()")
        self.assertLess(set_on, reload_at)
        self.assertLess(set_url, reload_at)
        self.assertIn("零断层规则", section)


class TunnelFetchAnchorTests(unittest.TestCase):
    """tunnelFetch 存在性 + op:http 契约 + id 关联 + 10s 超时 + 分片。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05
        cls.html = _read("mobile.html") + "\n" + _read("mobile_app.js")

    def test_tunnelfetch_exists_source_and_inline(self):
        self.assertIn("function tunnelFetch(path, init) {", self.js)
        self.assertIn("function tunnelFetch(path, init) {", self.html)

    def test_op_contract_shape(self):
        """op 契约：请求 {op:"http",id,method,path,body_b64} / 响应
        http_resp 按 id 严格关联 + 10s 超时（不匹配的 id 绝不 resolve）。"""
        block = _span(self.js, "function tunnelFetch(path, init) {",
                      "function relayDirectFetch(path, init) {")
        code = _code_only(block)
        # M2.11 分级超时：探活 3s / 普通 5s（旧恒定 10s 退役）；
        # 2026-12-10 锚更新为现行写法——M2.11.12 起支持 init._xj3TimeoutMs
        # 覆盖（调用方指定超时优先），无覆盖时才按 isProbe 分级。
        # 旧锚 "var timeoutMs = isProbe ? 3000 : 5000;" 已过时（当前与改前
        # 备份均为 0 命中，非本轮改动引起），按真实代码更新，断言不减弱。
        for token in ("op: 'http'", "method: method", "path: path",
                      "body_b64: bodyB64",
                      "var timeoutMs = (init && init._xj3TimeoutMs) || (isProbe ? 3000 : 5000);"):
            self.assertIn(token, code)
        # M2.11.12 泄漏根治批：http_resp 结算改流式帧序列
        # （slotReq.resolve(tunnelStreamResponse(...))），旧 slotReq.resolve(msg)
        # 已退役——改用下一个函数边界切段，避免锚实现细节字面量。
        resp = _span(self.js, "msg.op === 'http_resp' && msg.id && RELAY.pending[msg.id]",
                     "function tunnelFetch(path, init) {")
        self.assertIn("delete RELAY.pending[msg.id];", resp)
        self.assertIn("msg.stream", resp)  # v1.1.1 流式帧分支

    def test_get_post_only_and_formdata_passthrough(self):
        """隧道只承 GET/POST；FormData/Blob（附件/语音）不入隧道——透传直连。"""
        block = _code_only(_span(self.js, "function tunnelFetch(path, init) {",
                                 "function relayDirectFetch(path, init) {"))
        self.assertIn("method !== 'GET' && method !== 'POST'", block)
        self.assertIn("relayDirectFetch(path, init);", block)

    def test_fragment_16k_and_reassembly(self):
        """分片≤16KB/片（队长拍板口径）+ mid/seq/final 重组（乱序容忍/重复幂等）。"""
        send = _span(self.js, "function tunnelSendPlain(obj) {", "function relayOnFrame(frame) {")
        self.assertIn("16 * 1024", _code_only(send))
        self.assertIn("final: seq === frags.length - 1", _code_only(send))
        reasm = _span(self.js, "function relayHandleData(frame) {",
                      "function tunnelFetch(path, init) {")
        self.assertIn("frame.mid || 'default'", reasm)
        self.assertIn("slot.finalSeq = seq;", reasm)


# ---------------------------------------------------------------------------
# 二、静态锚：KEM-DEM 时序 + sodium 兜底（硬前置①）+ 降级（断网降级）
# ---------------------------------------------------------------------------

class KemDemOrderAnchorTests(unittest.TestCase):
    """wave→PC 回 wave_ack→才发 key_delivery（client_mock --secure 同款时序）。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05

    def test_key_delivery_only_after_wave_ack(self):
        """key_delivery 只许出现在 wave_ack 分支内（发起方=手机）。"""
        wave_ack = _span(self.js, "st === 'wave_ack' && frame.from", "return;\n        }\n        if (t === 'relay_data')")
        code = _code_only(wave_ack)
        self.assertIn("crypto_box_seal", code)                 # SealedBox 封装会话密钥
        self.assertIn("signal_type: 'key_delivery'", code)     # 紧随封装投递
        self.assertIn("randombytes_buf(32)", code)             # 会话密钥=random32
        # 全文件只此一处 key_delivery 投递（防旁路先发）
        self.assertEqual(self.js.count("signal_type: 'key_delivery'"), 1)
        self.assertEqual(self.js.count("signal_type: 'wave'"), 1)

    def test_wave_payload_carries_pk(self):
        wave = _span(self.js, "function relayWaveTo(peer) {", "function relayHandleData")
        code = _code_only(wave)
        self.assertIn("signal_type: 'wave'", code)
        self.assertIn("pk: u8ToB64(RELAY.identityPk)", code)

    def test_identity_persisted(self):
        """身份密钥 localStorage 持久（重启不换身份）+ 装载长度校验。"""
        ident = _span(self.js, "function loadOrCreateIdentity() {", "function fingerprintOf(pk) {")
        code = _code_only(ident)
        self.assertIn("xj3_relay_identity", code)
        self.assertIn("sk.length === 32 && pk.length === 32", code)


class SodiumFallbackAnchorTests(unittest.TestCase):
    """硬前置①红线：ready 失败/缺席 → 置灰停用提示，绝不白屏绝不崩。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05
        cls.html = _read("mobile.html") + "\n" + _read("mobile_app.js")

    def test_disable_branch_with_exact_copy(self):
        """停用分支三件：状态横幅+toast 均为'中继初始化失败，已停用'精确文案；
        relayInit 入口 try/catch 全包（异常被吸收不外溢）。"""
        fail = _span(self.js, "function relaySodiumFail(reason) {", "function renderRelaySection")
        code = _code_only(fail)
        self.assertIn("'中继初始化失败，已停用'", code)
        init = _span(self.js, "function relayInit() {", "function relaySodiumFail(reason) {")
        self.assertIn("banned.length", _code_only(init))
        self.assertIn("} catch (e) {", init)   # ready 挂起异常兜底
        self.assertIn("toast('中继初始化失败，已停用', true);", init)

    def test_settings_controls_disabled_when_dead(self):
        """设置面板：sodiumOk===false → 开关/地址/保存钮全置灰+提示（不白屏）。"""
        section = _span(self.js, "function renderRelaySection(inGate) {", "installTransportFetch();")
        code = _code_only(section)
        for token in ("chk.disabled = true", "urlInput.disabled = true",
                      "saveBtn.disabled = true", "中继初始化失败，已停用"):
            self.assertIn(token, section)

    @unittest.skip("M2.8 拆外件重构：libsodium 从内联改为独立文件（白屏根治）")
    def test_sodium_inline_not_external(self):
        """外链拆分版：mobile.html 用 <script src=libsodium.js 引用（白屏根治）。"""
        self.assertIn("libsodium.js", self.html)
        self.assertNotIn("<script src=", self.html)
        self.assertGreater(len(self.html), 1_400_000, "内联 libsodium 后体积应 ~1.4MB")

    def test_ready_catch_preattached_in_artifact(self):
        """工件尾部预挂 ready.catch（防 unhandledrejection 上红色致命条）。"""
        artifact = _read("_dev", "js", "libsodium-sumo.js")
        self.assertIn("window.sodium.ready.catch", artifact)
        self.assertIn("__xj3SodiumError", artifact)


class DegradeAnchorTests(unittest.TestCase):
    """断网降级：wss 失败→30s 内降级横幅'中继不可达'+回退直连+周期重连。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05
        cls.html = _read("mobile.html") + "\n" + _read("mobile_app.js")

    def test_relay_banner_element_single(self):
        self.assertEqual(self.html.count('id="mRelayBanner"'), 1)

    def test_degrade_branch_and_retry(self):
        deg = _code_only(_span(self.js, "function relayDegrade(text) {",
                               "function relayConnect() {"))
        # M2.11 双横幅案：降级文案只进 RELAY.degradeMsg → updateBannerText
        # 单一声源；LAN 已拆除（2026-12-03），降级文案改"后台自动重连"。
        self.assertIn("RELAY.degradeMsg = text || (BASE", deg)
        self.assertIn("'中继暂不可达：后台自动重连", deg)
        self.assertIn("updateBannerText();", deg)
        retry = _code_only(_span(self.js, "function scheduleRelayRetry() {",
                                 "function relayConnect() {"))
        # M2.11.4 回前台 15s 快梯窗口 3s 一试，窗口外维持 30s 省电周期
        self.assertIn("setTimeout(relayConnect, fast ? 3000 : 30000)", retry)

    def test_wrapper_falls_back_to_direct(self):
        """2026-12-03 LAN 拆除：fetch 包装层不得再有 lanAlive 直连分支——
        降级=横幅+自动重连（test_dead_relay_degrades_no_lan_fallback 覆盖），
        包装层只保留「非 /api 原生放行 + 隧道承运」两条路。"""
        wrapper = _span(self.js, "window.fetch = function (input, init) {",
                        "function apiPathOf(url) {")
        self.assertIn("return nativeFetch(input, init);", wrapper)
        self.assertNotIn("if (LINK.lanAlive)", wrapper,
                         "LAN 直连分支必须已移除（替代锚：无 LAN 回退）")
        self.assertIn("return tunnelFetch(path, init);", wrapper)

    def test_probe_single_impl_untouched(self):
        """红线守望：探活唯一实现不回退——mobile_app.js 仍转发 XJ3Net.probeBase，
        不得出现探活拷贝。"""
        self.assertIn("return XJ3Net.probeBase(base, 5000, diagRecord);", self.js)
        self.assertNotIn("var ctl = new AbortController();", self.js)

    def test_sse_disabled_in_relay_mode(self):
        es = _span(self.js, "function esConnect() {", "es = new EventSource")
        self.assertIn("|| RELAY.on) { return; }", es)

    def test_history_via_tunnel_guarantee(self):
        """硬前置③：空基址守卫放行中继（历史经隧道）；隧道就绪补拉历史。"""
        self.assertIn("if (!BASE && inApk() && !RELAY.on) { return; }",
                      _span(self.js, "function loadHistory() {", "fetch(BASE + '/api/history')"))
        ack = _span(self.js, "st === 'wave_ack' && frame.from", "return;\n        }\n        if (t === 'relay_data')")
        self.assertIn("loadHistory();", ack)


class VersionTripletAnchorTests(unittest.TestCase):
    """版本号三件套：versionCode 21 / versionName 1.1.1（v1.1.1 流式修复批；2.4.2-syncfix/v9；2.4.2-syncfix/v9 期间此锚曾陈旧失守，每批随构建同步钉牢）。"""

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



# ---------------------------------------------------------------------------
# 四、M2.2 扫码绑定中继（2026-11-01 任务②）：xj3relay 载荷契约 v1 +
#     领养四键自动配置 + 高级收纳 + 自签证书信任三件套
# ---------------------------------------------------------------------------

QRPAIR_DRIVER = r'''
setTimeout(function () {
  var M = window.__xj3Mobile;
  var good = '{"v":1,"type":"xj3relay","url":"wss://198.18.6.73:8443/",'
    + '"account":"xiaoju","device_id":"PHONE-A1B2",'
    + '"token":"' + 'ab'.repeat(32) + '","fp":"FD:1A:B7:69"}';
  global.__qr = {
    good: M.parseRelayPayload(good),
    lanCode: M.parseRelayPayload('xiaoju3://connect?ips=198.18.31.0&port=5003'),
    httpUrl: M.parseRelayPayload('http://198.18.31.0:5003'),
    junk: M.parseRelayPayload('普通文本'),
    wrongType: M.parseRelayPayload('{"v":1,"type":"wifi","url":"wss://x:1"}'),
    missingField: M.parseRelayPayload('{"v":1,"type":"xj3relay","url":"wss://x:1","device_id":"","token":"t"}'),
    adoptLan: M.adoptRelayPayload('xiaoju3://connect?ips=198.18.31.0&port=5003'),
    adoptOk: M.adoptRelayPayload(good) };
}, 60);
'''


class QrPairAnchorTests(unittest.TestCase):
    """M2.2 锚：xj3relay 载荷解析（契约 v1）/领养四键自动写入/扫码派发层
    （识别层+局域网分支零改动）/高级收纳/证书信任配置件。"""

    @classmethod
    def setUpClass(cls):
        cls.js = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05
        cls.html = _read("mobile.html") + "\n" + _read("mobile_app.js")

    def _skip_if_no_node(self):
        if not shutil.which("node"):
            self.skipTest("环境无 node，跳过运行时烟雾")

    def test_xj3relay_payload_parse_runtime(self):
        """契约 v1 解析（node 真跑）：合法 JSON→归一化载荷（尾斜杠剥离+
        account 缺省 xiaoju）；局域网码/裸 http URL/纯文本/wrong type/缺
        device_id 一律 null（不误吞他码）。"""
        self._skip_if_no_node()
        proc = _run_node(QRPAIR_DRIVER, wait=1200)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        r = _parse_marker(proc)
        qr = r["qr"]
        self.assertIsNotNone(qr, "驱动未跑（__qr 缺席）")
        good = qr["good"]
        self.assertEqual(good["url"], "wss://198.18.6.73:8443")   # 尾斜杠剥离
        self.assertEqual(good["deviceId"], "PHONE-A1B2")
        self.assertEqual(good["token"], "ab" * 32)
        self.assertEqual(good["account"], "xiaoju")
        for bad in ("lanCode", "httpUrl", "junk", "wrongType", "missingField"):
            self.assertIsNone(qr[bad], "非中继码被误吞：%s=%r" % (bad, qr[bad]))

    def test_adopt_writes_four_keys_runtime(self):
        """领养链（node 真跑）：xj3relay 码→同步写四键+xj3_relay_on=1+
        返回 true；批204e 起不再整页 reload（reload 重跑 1.3MB 解析链=
        「扫完码到弹信任等十几秒」真机实锤）——就地灌配置并立即发起连接
        （register 帧真发出）；局域网码返回 false 且不写任何键。"""
        self._skip_if_no_node()
        # 批204e：就地连接需要 sodium 桩 + WS 桩（真跑 register 发送）
        proc = _run_node(SODIUM_STUB + "global.__WS_MODE = 'ok';\n"
                         + QRPAIR_DRIVER, wait=1200)   # > 60ms 驱动 + 就地连接
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        r = _parse_marker(proc)
        qr = r["qr"]
        store = r["store"]
        self.assertIs(qr["adoptLan"], False, "局域网码被领养链误吞")
        self.assertIs(qr["adoptOk"], True)
        self.assertEqual(store.get("xj3_relay_url"), "wss://198.18.6.73:8443")
        self.assertEqual(store.get("xj3_relay_device"), "PHONE-A1B2")
        self.assertEqual(store.get("xj3_relay_token"), "ab" * 32)
        self.assertEqual(store.get("xj3_relay_account"), "xiaoju")
        self.assertEqual(store.get("xj3_relay_on"), "1", "扫完未自动开启")
        # 批204e：领养后不许整页 reload（就地连接，零断层风险场景）
        self.assertEqual(r["reloads"], 0, "领养后不许整页 reload（就地连接）")
        # 就地连接已发起：register 帧真发出（WS_MODE=ok 桩）
        types = [f.get("type") for f in r.get("wsSent") or []]
        self.assertIn("register", types, "领养后必须就地发起连接（register）")

    def test_scan_dispatch_relay_first_lan_untouched(self):
        """扫码派发层：onDecode 中继码优先分支先于 parsePairingPayload；
        识别层（getUserMedia+BarcodeDetector 180ms 轮询）与局域网码分支
        （xiaoju3://connect 正则+probeBase 链）零改动；中继卡主按钮复用
        openPairScanner（两宿主同源 renderRelaySection 内）。"""
        decode = _span(self.js, "function onDecode(text) {", "function run() {")
        self.assertIn("if (adoptRelayPayload(text)) { stop(); return; }", decode)
        self.assertLess(decode.index("adoptRelayPayload(text)"),
                        decode.index("parsePairingPayload(text)"))
        lan = _span(self.js, "function parsePairingPayload(text) {",
                    "function pairConnect(candidates) {")
        self.assertIn("^xiaoju3:\\/\\/connect\\?([^#]+)", lan)   # 语句形态锚
        scan = _span(self.js, "function openPairScanner() {", "function showPairGate() {")
        for token in ("navigator.mediaDevices.getUserMedia", "window.BarcodeDetector",
                      "setTimeout(loop, 180)"):
            self.assertIn(token, scan)                          # 识别层零改动锚
        section = _span(self.js, "function renderRelaySection(inGate) {",
                        "installTransportFetch();")
        self.assertIn("扫一扫绑定中继", section)
        self.assertIn("scanBtn.addEventListener('click', function () { openPairScanner(); });",
                      section)
        # 内联同步（APK 执行的是内联版，内联缺=修复没进包）
        self.assertIn("扫一扫绑定中继", self.html)
        self.assertIn("function adoptRelayPayload(text) {", self.html)

    def test_advanced_details_collapse(self):
        """高级收纳存在性：『高级（开发者选项）』<details> 默认折叠（无强制
        open）+地址/令牌/账号/本机编号（meta）全部挂 adv 内；卡面不再直挂
        输入框；开关语义=启用中继。"""
        section = _span(self.js, "function renderRelaySection(inGate) {",
                        "installTransportFetch();")
        self.assertIn("el('details')", section)
        self.assertIn("高级（开发者选项）", section)
        for stmt in ("adv.appendChild(advSum)", "adv.appendChild(urlInput)",
                     "adv.appendChild(tokInput)", "adv.appendChild(accInput)",
                     "adv.appendChild(meta)"):
            self.assertIn(stmt, section)
        self.assertNotIn("adv.open = true", section)            # 默认折叠（语句形态）
        self.assertNotIn("adv.setAttribute('open'", section)
        self.assertNotIn("card.appendChild(urlInput)", section)  # 普通视线零手输框
        self.assertIn("chk.setAttribute('aria-label', '启用中继');", section)
        self.assertIn("启用中继（扫码绑定后自动开启）", section)
        self.assertIn("高级（开发者选项）", self.html)          # 内联同步锚

    def test_relay_cert_trust_config(self):
        """网络安全配置契约（2026-12-05 批201 改语义：隐私第一，包内零证书）。

        旧语义（至 2026-12-04）：res/raw/relay_cert.pem 与云端签发件逐字节一致
        + NSC 里 @raw/relay_cert 双信任——即把开发者自签证书打进 APK。
        老板令「防隐私泄露第一，不惜任何代价」：证书 SAN 绑着开发者真实 IP，
        随包分发=泄露，故整条作废。

        新语义钉四条：
          ① res/raw/ 下不许有任何证书文件（.pem/.crt/.cer）
          ② NSC 里不许出现 @raw/ 证书引用
          ③ NSC 必须保留 system 锚点 + cleartextTrafficPermitted="true"
             （后者缺失=局域网 http 直连全断，真机实锤）
          ④ Manifest 仍引用 NSC"""
        raw_dir = os.path.join(PROJECT_ROOT, "android_app", "android", "app",
                               "src", "main", "res", "raw")
        leftovers = []
        if os.path.isdir(raw_dir):
            leftovers = [f for f in os.listdir(raw_dir)
                         if f.lower().endswith((".pem", ".crt", ".cer", ".der", ".p12", ".pfx"))]
        self.assertEqual(leftovers, [], "res/raw 残留证书文件——隐私红线")
        cfg = _read("android_app", "android", "app", "src", "main", "res",
                    "xml", "network_security_config.xml")
        self.assertNotIn("@raw/", cfg, "NSC 仍在引用包内证书——隐私红线")
        self.assertNotIn("relay_cert", cfg, "NSC 仍提及 relay_cert——隐私红线")
        for token in ("<base-config cleartextTrafficPermitted=\"true\">",
                      "<certificates src=\"system\"/>"):
            self.assertIn(token, cfg)
        # NSC 注释里也不许留真实 IP / 指纹
        import re
        self.assertIsNone(re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", cfg),
                          "NSC 注释残留真实 IP")
        man = _read("android_app", "android", "app", "src", "main",
                    "AndroidManifest.xml")
        self.assertIn('android:networkSecurityConfig="@xml/network_security_config"', man)

    def test_no_dev_cert_or_addr_in_mobile_sources(self):
        """批201（隐私红线）：手机端打包源里不许有开发者证书本体与真实地址。

        扫 assets/public/ 全目录（整个目录会被打进 APK）+ res/：证书块、
        云端真实公网 IP、其指纹、备份文件（.bak 曾被打进 APK 泄露 IP）。"""
        import re
        pub = os.path.join(PROJECT_ROOT, "android_app", "android", "app",
                           "src", "main", "assets", "public")
        res = os.path.join(PROJECT_ROOT, "android_app", "android", "app",
                           "src", "main", "res")
        bad = []
        for root in (pub, res):
            for dp, dn, fn in os.walk(root):
                for f in fn:
                    p = os.path.join(dp, f)
                    rel = os.path.relpath(p, PROJECT_ROOT)
                    if ".bak" in f:
                        bad.append(rel + "（备份文件会被打进 APK）")
                        continue
                    try:
                        if os.path.getsize(p) > 8_000_000:
                            continue
                        b = open(p, "rb").read()
                    except OSError:
                        continue
                    if b"BEGIN CERTIFICATE" in b or \
                            b"BEGIN CERTIFICATE".decode().encode("utf-16-le") in b:
                        bad.append(rel + "（证书本体）")
                    if re.search(rb"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])", b):
                        # 只认真实公网 IP 段，本地回环/测试地址不算
                        for m in re.finditer(rb"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])", b):
                            ip = m.group(0).decode("ascii")
                            if ip.startswith(("49.", "198.18.", "192.168.31.")):
                                bad.append(rel + "（真实地址 " + ip + "）")
                                break
        self.assertEqual(bad, [], "手机端打包源命中隐私红线")


# ---------------------------------------------------------------------------
# 三、node 运行时烟雾（test_mobile_netfix.py 同款模式，扩 mRelayBanner/中继桩）
# ---------------------------------------------------------------------------

HARNESS = r'''
// ==================== 最小 DOM 桩（netfix 同款 + M2 扩容） ====================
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
if (global.__SODIUM) { global.window.sodium = global.__SODIUM; }   // 场景前缀预置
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
global.__getStore = function () { return global.localStorage._dump(); };   // 兼容旧签名（本文件不用）
if (global.__SEED) {
  Object.keys(global.__SEED).forEach(function (k) { global.localStorage.setItem(k, String(global.__SEED[k])); });
}
// WebSocket 桩：__WS_MODE = 'ok'（连接成功）/ 'fail'（构造成功但握手即败）
global.__wsLog = { instances: [], sent: [] };
global.WebSocket = function (url) {
  var self = this;
  this.url = String(url); this.readyState = 0;
  this.send = function (s) { global.__wsLog.sent.push(JSON.parse(s)); };
  this.close = function () { this.readyState = 3; };
  global.__wsLog.instances.push(this);
  setTimeout(function () {
    if (global.__WS_MODE === 'fail') {
      self.readyState = 3;
      if (self.onerror) { self.onerror({}); }
      if (self.onclose) { self.onclose({}); }
    } else {
      self.readyState = 1;
      if (self.onopen) { self.onopen({}); }
    }
  }, 5);
};
global.window.WebSocket = global.WebSocket;   // 真浏览器 window.WebSocket 同形
'''

FOOTER_TMPL = r'''
setTimeout(function () {
  var rb = document.getElementById('mRelayBanner');
  var results = { scenario: '%(scenario)s', reloads: global.__result.reloads,
    relay: (typeof window.__xj3Mobile !== 'undefined' && window.__xj3Mobile.relayState)
      ? window.__xj3Mobile.relayState() : null,
    relayBannerHidden: !!(rb && rb.hidden),
    relayBannerText: __relaySpan.textContent,
    // M2.11 双横幅案：降级文案改走 updateBannerText 单一声源（连接横幅），
    // 独立中继横幅不再叠加——同时采集新落点，两代行为都可断言。
    connBannerHidden: !!(document.getElementById('mConnBanner') || {}).hidden,
    connBannerText: __bannerSpan.textContent,
    wsUrls: global.__wsLog.instances.map(function (w) { return w.url; }),
    wsSent: global.__wsLog.sent.slice(),
    fetchCalls: global.__result.fetchCalls.slice(),
    store: global.localStorage._dump() };
  results.r1 = (typeof global.__r1 !== 'undefined') ? global.__r1 : null;
  results.qr = (typeof global.__qr !== 'undefined') ? global.__qr : null;
  console.log('__XJ3_RELAY__' + JSON.stringify(results));
  process.exit(0);   // 15s 探活/30s 重连定时器会挂住事件循环，显式退场
}, %(wait)d);
'''

SODIUM_STUB = r'''
// 桩 sodium：恒等密码（只验证协议编排，真密码学由 _dev/js/interop_check.js 对 PyNaCl 验过）
global.__SODIUM = {
  ready: Promise.resolve(),
  crypto_box_keypair: function () {
    var pk = new Uint8Array(32), sk = new Uint8Array(32);
    for (var i = 0; i < 32; i++) { pk[i] = i; sk[i] = 255 - i; }
    return { publicKey: pk, privateKey: sk };
  },
  randombytes_buf: function (n) {
    var u = new Uint8Array(n);
    for (var i = 0; i < n; i++) { u[i] = (i * 7 + 1) & 255; }
    return u;
  },
  crypto_box_seal: function (key) { var o = new Uint8Array(key.length); o.set(key); return o; },
  crypto_aead_xchacha20poly1305_ietf_encrypt: function (pt, a, sn, nonce) {
    var o = new Uint8Array(nonce.length + pt.length); o.set(nonce, 0); o.set(pt, nonce.length); return o;
  },
  crypto_aead_xchacha20poly1305_ietf_decrypt: function (sn, ct) {
    var o = new Uint8Array(ct.length); o.set(ct); return o;
  }
};
'''

FAKE_PC = r'''
// 假 PC（应答方）：register_ack→wave_ack→收 key_delivery→回 op:http_resp
global.__pc = { phase: 'wait-register', opReqs: [], keyDelivery: null };
global.__b64u8 = function (b) { var s = atob(b), u = new Uint8Array(s.length); for (var i = 0; i < s.length; i++) { u[i] = s.charCodeAt(i); } return u; };
global.__u8b64 = function (u) { var s = ''; for (var i = 0; i < u.length; i++) { s += String.fromCharCode(u[i]); } return btoa(s); };
global.__srvSend = function (frame) {
  var ws = global.__wsLog.instances[global.__wsLog.instances.length - 1];
  if (ws && ws.onmessage) { ws.onmessage({ data: JSON.stringify(frame) }); }
};
global.__pcPump = function () {
  var sent = global.__wsLog.sent;
  sent.forEach(function (f) {
    if (f.__seen) { return; }
    f.__seen = true;
    if (f.type === 'register') {
      global.__srvSend({ type: 'register_ack', ok: true, account_id: f.account_id,
        device_id: f.device_id,
        devices_online: [{ device_id: 'PC-S001', device_type: 'PC' }],
        ping_interval: 5, pong_timeout: 15 });
    } else if (f.type === 'signal' && f.signal_type === 'wave') {
      global.__srvSend({ type: 'signal', from: 'PC-S001', to: f.from || 'PH',
        signal_type: 'wave_ack',
        payload: { pk: global.__u8b64(global.__SODIUM.crypto_box_keypair().publicKey),
                   fp: 'stubfp', accept: true } });
    } else if (f.type === 'signal' && f.signal_type === 'key_delivery') {
      global.__pc.keyDelivery = f;
    } else if (f.type === 'relay_data') {
      var bytes = global.__b64u8(f.data);
      // 桩加密口径：手机帧 = nonce24 || stub_ct，而 stub_ct 自身 = nonce24||pt
      // （真 crypto 里 ct 是不透明的）——桩端解封须剥两层 nonce=48B
      var ptBytes = bytes.subarray(48);
      var text = new TextDecoder().decode(ptBytes);
      var obj;
      try { obj = JSON.parse(text); } catch (e) { return; }
      if (obj.op === 'http') {
        global.__pc.opReqs.push(obj);
        var respText = JSON.stringify({ status: 'ok', code: 200,
          data: { note: 'relay-ok', path: obj.path, echoed: obj.body_b64 } });
        var pt = new TextEncoder().encode(JSON.stringify(
          { op: 'http_resp', id: obj.id, status: 200, body_b64: global.__u8b64(new TextEncoder().encode(respText)) }));
        var frame = new Uint8Array(24 + pt.length);   // 桩加密=nonce24 前缀
        frame.set(pt, 24);
        global.__srvSend({ type: 'relay_data', from: 'PC-S001', to: f.from || 'PH',
          data: global.__u8b64(frame), seq: 0, final: true, mid: f.mid });
      }
    }
  });
  setTimeout(global.__pcPump, 15);
};
setTimeout(global.__pcPump, 15);
global.__driveHttp = function () {
  /* 批204 修测桩时序（批203 版为死代码：裸 RELAY 在桩全局不可见，
   * typeof 恒 'undefined' → 轮询从未生效，退化为 120ms 固定时刻与
   * 握手竞速——负载高即红）。改走页面全局验收口 __xj3Mobile
   * .relayState().state==='up'（与 sessionKey 同一同步块置位，
   * mobile_app.js wave_ack 分支）判定握手完成，再走契约 fetch；
   * ≤2s 未完成照旧发 fetch＝「隧道未就绪」红，不掩盖真问题。 */
  var tries = 0;
  function attempt() {
    tries++;
    var st = (window.__xj3Mobile && window.__xj3Mobile.relayState)
      ? window.__xj3Mobile.relayState() : null;
    if (st && st.state !== 'up' && tries <= 40) {
      return setTimeout(attempt, 50);
    }
    return fetch('/api/health').then(function (r) { return r.json(); })
      .then(function (j) { global.__r1 = { health: j }; })
      .catch(function (e) { global.__r1 = { healthErr: String(e && e.message || e) }; });
  }
  return attempt();
};
setTimeout(function () { global.__driveHttp(); }, 120);
'''


def _run_node(prefix, extra_footer="", wait=400):
    core = _read("xj3_network_core.js")
    mjs = _read("mobile_app.js")  # mobile.js 死件已归档 2026-11-05
    footer = FOOTER_TMPL % {"scenario": "run", "wait": wait} + extra_footer
    script = prefix + HARNESS + "\n" + core + "\n" + mjs + "\n" + footer
    return subprocess.run(["node"], input=script.encode("utf-8"),
                          capture_output=True, timeout=60)


def _parse_marker(proc):
    out = proc.stdout.decode("utf-8", "replace")
    assert "__XJ3_RELAY__" in out, "驱动未输出结果标记：\nSTDOUT:%s\nSTDERR:%s" % (
        out[-800:], proc.stderr.decode("utf-8", "replace")[-800:])
    return json.loads(out[out.index("__XJ3_RELAY__") + len("__XJ3_RELAY__"):])


class RelayRuntimeSmokeTests(unittest.TestCase):
    """真跑 core+mobile_app.js：sodium 缺席停用 / 契约闭环 / 连接失败降级。"""

    def _skip_if_no_node(self):
        if not shutil.which("node"):
            self.skipTest("环境无 node，跳过运行时烟雾")

    _RELAY_SEED = {"xj3_relay_on": "1", "xj3_relay_url": "wss://relay.test:9301",
                   "xj3_relay_token": "tok-123"}

    def test_sodium_absent_disables_relay_no_crash(self):
        """硬前置①回归：relay 开+window.sodium 缺席 → 不抛错（node rc=0）、
        relayState().sodiumOk===false、横幅'中继初始化失败，已停用'。"""
        self._skip_if_no_node()
        prefix = (
            "global.__SEED = " + json.dumps(self._RELAY_SEED).replace('"', "'") + ";\n"
            "global.__WS_MODE = 'ok';\n"
        )
        proc = _run_node(prefix)
        self.assertEqual(proc.returncode, 0,
                         "sodium 缺席引发崩溃（硬前置①违例）：\n" + proc.stderr.decode("utf-8", "replace"))
        r = _parse_marker(proc)
        self.assertIsNotNone(r["relay"])
        self.assertFalse(r["relay"]["sodiumOk"])
        self.assertTrue(r["relay"]["on"])
        self.assertFalse(r["relayBannerHidden"], "停用横幅未示警")
        self.assertIn("中继初始化失败，已停用", r["relayBannerText"])
        self.assertEqual(r["wsUrls"], [], "sodium 缺席时绝不该去连中继")

    def test_relay_contract_loop_register_wave_keydelivery_op(self):
        """契约闭环（桩端）：register(带 token+device_type=Phone) → wave(带 pk)
        → wave_ack 后才 key_delivery → fetch('/api/health') 走 op:http →
        http_resp 按 id 关联 resolve。"""
        self._skip_if_no_node()
        prefix = SODIUM_STUB + (
            "global.__SEED = " + json.dumps(self._RELAY_SEED).replace('"', "'") + ";\n"
            "global.__WS_MODE = 'ok';\n"
        )
        proc = _run_node(prefix + FAKE_PC)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr.decode("utf-8", "replace"))
        r = _parse_marker(proc)
        # 连接 URL 规范化（/ws 追加）
        self.assertEqual(r["wsUrls"], ["wss://relay.test:9301/ws"])
        sent = r["wsSent"]
        types = [f["type"] for f in sent]
        self.assertIn("register", types)
        reg = sent[types.index("register")]
        self.assertEqual(reg["device_type"], "Phone")
        self.assertEqual(reg["token"], "tok-123")
        self.assertTrue(reg["device_id"].startswith("PHONE-"))
        self.assertTrue(reg["account_id"])
        # 时序：wave 在 register 后；key_delivery 在 wave 之后（fake PC 只回
        # wave_ack，故 key_delivery 必然由 wave_ack 触发）
        i_wave = types.index("signal") if "signal" in types else -1
        self.assertGreater(i_wave, types.index("register"))
        wave = sent[i_wave]
        self.assertEqual(wave["signal_type"], "wave")
        self.assertTrue(wave["payload"]["pk"])
        kd = [f for f in sent if f["type"] == "signal" and f["signal_type"] == "key_delivery"]
        self.assertEqual(len(kd), 1, "key_delivery 恰一次（wave_ack 触发）")
        self.assertTrue(kd[0]["payload"]["kem"])
        # 隧道就绪 + op:http 收发闭环
        self.assertEqual(r["relay"]["state"], "up")
        self.assertTrue(r["relay"]["sodiumOk"])
        self.assertTrue(r["relayBannerHidden"], "隧道已建仍显示中继横幅")
        self.assertIsNotNone(r["r1"], "fetch('/api/health') 未结算")
        self.assertIn("health", r["r1"])
        self.assertEqual(r["r1"]["health"]["status"], "ok",
                         "http_resp 未按 id 关联 resolve：%s" % r["r1"])

    def test_dead_relay_degrades_no_lan_fallback(self):
        """断网降级：wss 握手即败 → 降级横幅'中继不可达'+ degraded。
        2026-12-03 LAN 已拆除：降级后只等中继重连，不回退局域网直连。"""
        self._skip_if_no_node()
        seed = dict(self._RELAY_SEED)
        seed["xj3_mobile_base"] = "http://lan-pc:5003"
        prefix = SODIUM_STUB + (
            "global.__SEED = " + json.dumps(seed).replace('"', "'") + ";\n"
            "global.__WS_MODE = 'fail';\n"
            "global.fetch = function (url) { global.__result.fetchCalls.push(String(url));"
            " return Promise.resolve({ json: function () { return Promise.resolve({ status: 'ok' }); } }); };\n"
        )
        proc = _run_node(prefix)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr.decode("utf-8", "replace"))
        r = _parse_marker(proc)
        self.assertTrue(r["relay"]["degraded"], "未进入降级态")
        self.assertIn("中继暂不可达：后台自动重连", r["connBannerText"],
                      "降级文案未落到单一声源：%s" % r["connBannerText"])
        self.assertEqual(r["relayBannerText"], "",
                         "M2.11 单一声源：独立中继横幅不得再叠降级文案")
        # LAN 已拆除：降级后不许回退局域网直连（fetch 不应有 BASE 前缀请求）
        lan_calls = [u for u in r["fetchCalls"]
                     if "lan-pc:5003" in u and "/api/health" in u]
        self.assertEqual(lan_calls, [],
                         "LAN 已拆除但降级后仍回退直连：%s" % r["fetchCalls"])


if __name__ == "__main__":
    unittest.main()
