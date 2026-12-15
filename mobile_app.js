
/* =========================================================
 * mobile.js — 小橘3号 移动端 MA2 网络接线层（IIFE）
/* =========================================================
 * mobile.js — 小橘3号 移动端 MA2 网络接线层（IIFE）
 * 规格来源：_dev/docs/design_mobile_ui.md / design_mobile_architecture.md
 *          design_mobile_features.md（对照表：HITL 卡✅/协作面板❌）
 * MA2 范围：探活横幅 / 历史加载 / /api/chat/stream 流式（think+answer 双帧）
 *           / /api/events 总线（bus_reply+collab_msg HITL 卡）/ legacy 回退。
 * 拷贝复用策略（架构文档 §三）：网络与渲染函数定点拷贝自 console.js@ee66ef0，
 *   每函数带溯源注释；同步清单=_dev/mobile_sync_checklist.md；桌面 console.js 零改动。
 * 沿用 MA1：抽屉/stick-to-bottom/自增高/visualViewport 兜底/Enter=换行（无 keydown 发送）。
 * netfix（2026-10-31 P0-2 断连根治）：旧键迁移(xj3_api_base→xj3_mobile_base)/
 *   APK 空基址守卫(不发虚空探活)/配对门回迁(扫码+手输,22b0d12 形态)/
 *   三击标题诊断面板(#mCssDiag)/probeBase 换 XJ3Net 核心转发+诊断回调。
 * M2 中继（2026-11-01 任务②）：libsodium-sumo 内联接入（window.sodium+
 *   await ready，WASM 失败→asm.js 备份→再失败=控件置灰停用，硬前置①）+
 *   中继模式（xj3_relay_url/xj3_relay_on 新键零迁移）+tunnelFetch 隧道运输
 *   （wave→wave_ack→key_delivery KEM-DEM，XChaCha20 密文帧，op:http 收发）+
 *   探活/历史/对话统一走隧道（硬前置③）+30s 降级横幅回退直连（断网降级）。
 * M2.1 真机补丁（2026-11-01 队长两截图实锤）：扫码全屏重构（微信/支付宝
 *   体感；识别层零改动只换 UI 皮）+配对门直连中继入口（renderRelaySection
 *   双宿主复用，门内即见开关/预填地址/令牌/本机编号；relayUsable=自动关门）。
 * M2.7 移动批（2026-11-01，Mobile v1.1.0）：①register 带 protocol_version:1
 *   +PROTOCOL_MISMATCH 显式人话停重连 ②V5 局域网优先 0.5s 探活分流 ③V4 手机
 *   30s 主动 ping ④草稿箱回执驱动逐条泵 ⑤历史惰性 50 条+加载更早分页
 *   ⑥待办手势左滑删除/右滑完成 ⑦todos 写请求带 ts ⑧思维链真流式直出
 *   （删骨架/占位/流式折叠形态）⑨配对码行 flex 修复（输入框被挤实锤）。
 * 全局污染：唯一例外 window.__xj3Mobile（验收/调试钩子）。
 * ========================================================= */
(function () {
    'use strict';

    function $(sel) { return document.querySelector(sel); }

    /* ---------- 元素引用 ---------- */
    var drawer = $('#mDrawer');
    var scrim = $('#mScrim');
    var menuBtn = $('#mMenuBtn');
    var stream = $('#mStream');
    var fab = $('#mScrollBottomBtn');
    var input = $('#mInput');
    var sendBtn = $('#mSendBtn');
    var composer = $('#mComposer');
    var micBtn = $('#mMicBtn');
    var banner = $('#mConnBanner');
    var connDot = $('#mConnDot');
    var drawerConnDot = $('#mDrawerConnDot');
    var drawerConnText = $('#mDrawerConnText');

    /* ---------- 构建号指纹（2026-11-19 老板令纠正，替换原「安装域钥匙」） ----------
     * 历史：11-09 曾在此处置「版本号一变就清空全部 xj3_*」的门槛，理由是防旧身份
     * 残留连带旧主机。副作用=每次覆盖安装都要重新扫码，老板 11-19 明确否掉：
     * 对标微信电脑版「扫一次就一直用，升级不许再扫」。
     * 现行口径：本函数只记录构建号，绝不触碰任何 xj3_* 凭证（device_id/token/
     * identity/relay_url 全部跨版本保留）。要换主机或重新配对，走设置页
     * 「扫码配对 / 重连主机」（showPairGate）或「清除本页数据并刷新」。 */
    var APP_VERSION = '小橘3号手机端 v1.0.4.25';   /* 手机独立版本号（2026-11-07 队长立宪：终端版本号互不相关，不跟 PC 走；2026-11-10 队长最终命名纪律：展示=「小橘3号手机端 v[版本]」，严禁拼接词后缀）；由 build_apk.py --version-name 在打包时改写并同步三源。构建号指纹同源于本常量（2026-11-19 起仅记录版本，不清凭证） */
    var INSTALL_KEY = 'xj3_install_ver';
    (function installDomainGate() {
        try {
            var seen = localStorage.getItem(INSTALL_KEY) || '';
            if (seen !== APP_VERSION) {
                localStorage.setItem(INSTALL_KEY, APP_VERSION);
                /* 仅留痕供 vConsole 排查版本切换，不做任何清理 */
                try { window.__XJ3_INSTALL_VER = { from: seen || '(空)', to: APP_VERSION }; }
                catch (e) { /* */ }
            }
        } catch (e) { /* 隐私模式：忽略 */ }
    })();

    /* ---------- API 基址（单点；MA3 接候选切换） ----------
     * 缺省 ''=同源相对路径（mobile.html 经 /console/mobile.html 同源托管，
     * 对齐 console.js 的相对路径策略——探活函数已按 base 参数化）。
     * netfix（2026-10-31 P0-2）旧键迁移：v2.2.x console.js 壳扫码配对写的
     * 是 xj3_api_base（fce91ee:console.js:124/180 考古实锤），换 mobile 壳
     * 后该值成孤儿数据（新壳零读取零迁移）→ 覆盖升级即 BASE='' 断连。
     * 迁移规则：新键为空而旧键有值 → 一次性迁入 xj3_mobile_base；幂等=
     * 新键已有值永不重迁（saved 先行早退），旧键保留不删（回滚旧 APK
     * 配对不丢）。 */
    var BASE_SRC = '默认空（同源相对）';
    var BASE = (function () {
        try {
            var saved = localStorage.getItem('xj3_mobile_base');
            if (saved) { BASE_SRC = '已保存地址（xj3_mobile_base）'; return saved; }
            var legacy = localStorage.getItem('xj3_api_base');
            if (legacy) {
                try { localStorage.setItem('xj3_mobile_base', legacy); } catch (e) { /* 忽略 */ }
                BASE_SRC = '旧配对键迁移（xj3_api_base→xj3_mobile_base）';
                return legacy;
            }
        } catch (e) { /* 隐私模式忽略 */ }
        var injected = (typeof window.__XJ3_MOBILE_BASE === 'string')
            ? window.__XJ3_MOBILE_BASE : '';
        if (injected) { BASE_SRC = '注入（window.__XJ3_MOBILE_BASE）'; }
        return injected;
    })();

    /* APK 环境判定（22b0d12 console.js 同款口径 window.Capacitor）：
     * 空基址守卫/配对门只在 Capacitor 壳内启用——浏览器同源托管
     * （/console/mobile.html）BASE='' 是合法形态，不许弹门。 */
    function inApk() {
        try {
            return !!(window.Capacitor && (
                typeof window.Capacitor.isNativePlatform !== 'function' ||
                window.Capacitor.isNativePlatform()));
        } catch (e) { return false; }
    }

    /* ---------- 网络诊断（netfix：诊断面板数据源） ----------
     * probeBase 只回 bool 的旧口径下，失败类别全被 catch 吞掉——断连排查
     * 只能瞎猜。此处集中记录，供三击顶栏标题呼出的诊断面板（#mCssDiag
     * 复用）与 window.__xj3Mobile.diag（验收/调试钩子）展示。 */
    var DIAG = {
        base: BASE, baseSrc: BASE_SRC,
        env: inApk() ? 'APK（Capacitor）' : '浏览器',
        last: null                       /* 最近一次探活 {url,ts,ok,err} */
    };
    function diagRecord(entry) {
        DIAG.last = entry;
        diagRender();
    }
    function diagRender() {
        var d = document.getElementById('mCssDiag');
        if (!d || d.style.display === 'none' || !DIAG.last) { return; }
        var t = DIAG.last.ts instanceof Date ? DIAG.last.ts : new Date();
        d.textContent = '[小橘3号 网络诊断]\n'
            + '环境: ' + DIAG.env + ' | 能力级: '
            + (document.body && document.body.getAttribute('data-caps')) + '\n'
            + '基址: ' + (DIAG.base || '（空=同源相对）') + '\n'
            + '来源: ' + DIAG.baseSrc + '\n'
            + '最近探活: GET ' + DIAG.last.url + ' @'
            + t.toLocaleTimeString('zh-CN', { hour12: false }) + '\n'
            + '结果: ' + (DIAG.last.ok ? '✅ ok' : '❌ ' + DIAG.last.err);
    }

    /* ==================== 1. 抽屉开合（MA1 原样） ==================== */
    function openDrawer() {
        drawer.classList.add('is-open');
        scrim.classList.add('is-shown');
        drawer.setAttribute('aria-hidden', 'false');
        menuBtn.setAttribute('aria-expanded', 'true');
        if (typeof window.__xj3RefreshLease === 'function') {
            window.__xj3RefreshLease();   /* 阶段4：开抽屉即刷租约灰字 */
        }
    }

    function closeDrawer() {
        drawer.classList.remove('is-open');
        scrim.classList.remove('is-shown');
        drawer.setAttribute('aria-hidden', 'true');
        menuBtn.setAttribute('aria-expanded', 'false');
    }

    function bindDrawer() {
        menuBtn.addEventListener('click', openDrawer);
        scrim.addEventListener('click', closeDrawer);
        var items = drawer.querySelectorAll('.drawer-item');
        Array.prototype.forEach.call(items, function (item) {
            item.addEventListener('click', function () {
                Array.prototype.forEach.call(items, function (it) {
                    var active = it === item;
                    it.classList.toggle('is-active', active);
                    if (active) { it.setAttribute('aria-current', 'page'); }
                    else { it.removeAttribute('aria-current'); }
                });
                /* MA2.1（队长真机反馈"侧边栏按钮全死"）：每个条目必须有真实
                 * 去处——聊天=回消息流，其余=打开对应面板（待办/快捷指令/
                 * 连接设置/关于）。只关抽屉无下文=体感死按钮。 */
                handleNav(item.dataset.nav);
                closeDrawer();
            });
        });
        var tsX = null, tsY = null;
        drawer.addEventListener('touchstart', function (e) {
            if (e.touches.length !== 1) { tsX = null; return; }
            tsX = e.touches[0].clientX;
            tsY = e.touches[0].clientY;
        }, { passive: true });
        drawer.addEventListener('touchend', function (e) {
            if (tsX === null) { return; }
            var t = e.changedTouches[0];
            var dx = t.clientX - tsX;
            var dy = t.clientY - tsY;
            tsX = null;
            if (Math.abs(dx) >= 60 && Math.abs(dx) > Math.abs(dy) * 1.2) {
                closeDrawer();
            }
        }, { passive: true });
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape') { closeDrawer(); }
        });
    }

    /* ==================== 2. 消息流 stick-to-bottom（MA1 原样） ====================
     * M2.5 滚动红线（队长令）：思维链流式出字只允许"真正贴底"时跟随——
     * nearBottom(px) 参数化阈值，思维链走 40px 紧口径（上滑看历史时新字
     * 静默追加，绝不拉回底部）；普通消息流维持 80px 旧口径不变。 */
    var FOLLOW_THRESHOLD = 80;
    var THINK_FOLLOW_THRESHOLD = 40;   /* M2.5：思维链流式跟随的贴底判定 */
    var following = true;

    function streamAppend(row) {
        var s = streamEl();
        if (!s) { return; }        /* 流缺失=静默跳过（极端时序防御） */
        s.appendChild(row);
    }

    function streamEl() {
        /* 惰性解析+自愈（排雷批）：内联后元素捕获时序曾致 null——
         * 调用时重查 DOM，仍无则如实返回 null 由调用方防御 */
        if (stream && stream.isConnected) { return stream; }
        stream = document.getElementById('mStream');
        return stream;
    }

    function nearBottom(px) {
        var s = streamEl();
        if (!s) { return true; }   /* 无流=默认跟随（不做强制滚动） */
        var th = (px === undefined) ? FOLLOW_THRESHOLD : px;
        return s.scrollHeight - s.scrollTop - s.clientHeight <= th;
    }

    function scrollToBottom(smooth) {
        var s = streamEl();
        if (!s) { return; }
        if (smooth && typeof s.scrollTo === 'function') {
            s.scrollTo({ top: s.scrollHeight, behavior: 'smooth' });
        } else {
            s.scrollTop = s.scrollHeight;
        }
    }

    function followIfPinned() {
        /* 渲染管线统一出口：仅跟随态吸底，流式绝不强制拉扯 */
        if (following) { scrollToBottom(false); }
    }

    function bindStream() {
        streamEl().addEventListener('scroll', function () {
            following = nearBottom();
            fab.classList.toggle('is-visible', !following);
        }, { passive: true });
        fab.addEventListener('click', function () {
            following = true;
            fab.classList.remove('is-visible');
            scrollToBottom(true);
        });
    }

    /* ==================== 3. textarea 自增高（MA1 原样） ==================== */
    var INPUT_MAX_HEIGHT = 108;

    function autoGrow() {
        input.style.height = 'auto';
        var h = Math.min(input.scrollHeight, INPUT_MAX_HEIGHT);
        input.style.height = h + 'px';
        input.style.overflowY = input.scrollHeight > INPUT_MAX_HEIGHT ? 'auto' : 'hidden';
    }

    function refreshSend() {
        sendBtn.disabled = generating || input.value.trim().length === 0;
    }

    function bindComposer() {
        input.addEventListener('input', function () {
            autoGrow();
            refreshSend();
        });
        /* Enter=换行不发送（UI 文档 §五）；发送只靠按钮 */
        sendBtn.addEventListener('click', function () {
            var text = input.value.trim();
            if (!text || generating) { return; }
            input.value = '';
            autoGrow();
            refreshSend();
            sendMessage(text);
        });
        autoGrow();
        refreshSend();
    }

    /* ==================== 3.5 「＋」菜单（批200 极简输入栏） ====================
     * 附件/传文件/剪贴板三个低频钮收进 #mPlusMenu（按钮 id 与原绑定不变）。
     * 开关：点「＋」切换；点菜单外任意处、按返回键、或输入框获得焦点（键盘
     * 将起，菜单会被顶住）→ 收起。缺元素（旧 HTML/桩环境）直接返回不报错。 */
    /* 批204e②：横幅「立即重连」——清退避立即试一把（老板令：不许再让用户
     * 进设置找连接状态；横幅上直接点）。 */
    function bindReconnectNow() {
        var btn = document.getElementById('mReconnectNow');
        if (!btn) { return; }
        btn.addEventListener('click', function () {
            btn.disabled = true;
            setTimeout(function () { btn.disabled = false; }, 1500);
            clearTimeout(RELAY.retryTimer);
            RELAY.reconnectFails = 0;
            RELAY.degraded = false;
            RELAY.degradeMsg = '';
            RELAY.fastRetryUntil = Date.now() + 15000;   /* 后续自动重连走 3s 快梯 */
            RELAY.onLan = false;
            RELAY.lanTried = false;
            toast('正在重连…');
            renderConnUI();
            relayConnect();
            linkCheck();
        });
    }

    function bindPlusMenu() {
        var plusBtn = $('#mPlusBtn');
        var menu = $('#mPlusMenu');
        if (!plusBtn || !menu) { return; }
        function closePlus() {
            menu.hidden = true;
            plusBtn.setAttribute('aria-expanded', 'false');
        }
        plusBtn.addEventListener('click', function (e) {
            e.stopPropagation();
            var willOpen = menu.hidden;
            menu.hidden = !willOpen;
            plusBtn.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
        });
        document.addEventListener('click', function (e) {
            if (menu.hidden) { return; }
            if (menu.contains(e.target) || plusBtn.contains(e.target)) { return; }
            closePlus();
        });
        input.addEventListener('focus', closePlus);
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && !menu.hidden) { closePlus(); }
        });
    }

    /* ==================== 4. visualViewport 键盘兜底（MA1 原样） ==================== */
    function bindViewportFallback() {
        var vv = window.visualViewport;
        if (!vv) { return; }
        var MIN_KEYBOARD = 120;
        function applyViewport() {
            if (!composer) { return; }   /* head 阶段元素未就绪防御（排雷批） */
            var scale = vv.scale || 1;
            if (Math.abs(scale - 1) > 0.01) {
                composer.style.transform = '';
                return;
            }
            var overlap = Math.round(window.innerHeight - (vv.offsetTop + vv.height));
            if (overlap > MIN_KEYBOARD) {
                composer.style.transform = 'translateY(-' + overlap + 'px)';
            } else {
                composer.style.transform = '';
            }
        }
        vv.addEventListener('resize', applyViewport);
        vv.addEventListener('scroll', applyViewport);
    }

    /* ==================== 5. 连接状态（MA1 setConnState + MA2 探活触发源） ==================== */
    function inGrace() {
        return Date.now() < (RELAY.graceUntil || 0);
    }

    function setConnState(ok) {
        /* 批197b：黄条可见性已归 renderConnUI 唯一所有（含 3s 阈值与 linked 即灭），
         * 此处只刷状态灯与能力分级——两处都写 hidden 就是"多套状态源"复发。 */
        /* 能力分级（2026-10-31 队长指令：移动端自适应降级）：探活状态唯一落点
         * 追加 body 能力属性切换——可达='l2' 全面板；不可达='l0' 重型模块
         * 由 CSS [data-needs-server] 统一门控隐藏。初值保守 'l0'（mobile.html
         * body 标签），探活成功才升 'l2'。探活/重载逻辑本体零改动。 */
        if (document.body) {
            document.body.setAttribute('data-caps', ok ? 'l2' : 'l0');
        }
        if (connDot) {
            connDot.classList.toggle('conn-dot--ok', ok);
            connDot.classList.toggle('conn-dot--warn', !ok);
            connDot.setAttribute('aria-label', ok ? '连接状态：已连接' : '连接状态：重连中');
            connDot.setAttribute('title', ok ? '已连接' : '重连中…');
        }
        if (drawerConnDot) {
            drawerConnDot.classList.toggle('conn-dot--ok', ok);
            drawerConnDot.classList.toggle('conn-dot--warn', !ok);
        }
        if (drawerConnText) { drawerConnText.textContent = ok ? '已连接' : '重连中…'; }
    }

    /* ==================== 6. 探活自愈（拷贝自 console.js@ee66ef0 probeBase L2687 /
     *                        xj3LinkCheck L2739，移动端 MA2 只探当前 base 不换址） ==================== */
    function probeBase(base) {
        /* netfix：探活唯一实现=XJ3Net.probeBase（防拷贝漂移红线，桌面
         * console.js:2689 同款转发形态）；本层只挂诊断记录（失败类别
         * 透出）。URL/5s 超时/j.status==='ok' 判据口径零改动。 */
        return XJ3Net.probeBase(base, 5000, diagRecord);
    }

    var linkTimer = null;
    var failStreak = 0;               /* 连续探活失败计数（无效基址兜底触发器） */

    /* ==================== 6.1 局域网优先——2026-12-03 老板令废除 ====================
     * LAN 概念整体拆除：手机只走跨网络中继一条路。
     * lanProbeFast 保留为空壳 stub（返回 false）——下游引用不需逐一改。 */
    var LINK = { lanAlive: false };
    function lanProbeFast() {
        return Promise.resolve(false);   /* 2026-12-03 LAN 已废除：恒 false */
    }

    function applyProbeResult(ok) {
        if (ok) { CONN.lastProbeOkAt = Date.now(); }   /* 批197c：探活成功=可达证据 */
        failStreak = ok ? 0 : (failStreak + 1);
        setConnState(ok);
        updateBannerText();
        if (ok) {
            hideBootLoader();   /* M2.10.9：探活成功=加载态退场 */
            /* M2.11.1（LDPlayer 靶场实锤）：探活成功=配对门自动关门——直连
             * 模式此前无任何关门路径（门在探活返回前弹出后永卡）；关门后
             * 欢迎气泡/历史兜底必有内容，绝不关进白屏。 */
            var g0 = document.getElementById('mPairGate');
            if (g0) {
                pairGateDismissed = true;
                g0.remove();
                console.log('[pairGate] 连接成功=自动关门');
            }
            /* 批118：配对成功=注册 HITL 签名公钥。签名能力=libsodium.js
     *         （链式加载第一位，window.sodium，Ed25519 crypto_sign 全功能）
     *         ——批117 引入 tweetnacl 的决定改为复用 libsodium：体积已付
     *         （1.3MB 在 assets）、先于 mobile_app 加载、同一 Ed25519。
     * 私钥存储=b′：原生 Keystore AES-256-GCM 加密后落 SharedPreferences
     *         （密钥不出硬件），签名时 unwrap 回 JS。 */
            try {
                var hk = window.Capacitor && window.Capacitor.Plugins
                    && window.Capacitor.Plugins.HitlKeystore;
                var doHitlReg = function () {
                    if (!hk || !window.sodium) {
                        console.log('[hitl] 插件或 sodium 未就绪，跳过注册');
                        return Promise.resolve(null);
                    }
                    return window.sodium.ready.then(function () {
                        var kp = window.sodium.crypto_sign_keypair();
                        var privB64 = window.btoa(String.fromCharCode.apply(
                            null, kp.privateKey));
                        var pubB64 = window.btoa(String.fromCharCode.apply(
                            null, kp.publicKey));
                        window.__xj3HitlPriv = kp.privateKey;
                        return hk.wrapAndStorePrivKey(
                            {privB64: privB64}).then(function (w) {
                            console.log('[hitl] wrap:', JSON.stringify(w));
                            return fetch(BASE + '/api/hitl/pubkey', {
                                method: 'POST',
                                headers: {'Content-Type': 'application/json'},
                                body: JSON.stringify({
                                    device_id: 'console',
                                    public_key: pubB64 })
                            }).then(function (r) { return r.json(); })
                              .then(function (j) {
                                  console.log('[hitl] pubkey registered:',
                                      JSON.stringify(j));
                              });
                        });
                    });
                };
                doHitlReg();
            } catch (e) {
                console.log('[hitl] 插件不可用（旧包/浏览器形态）:', e);
            }
            /* 批117：配对成功=注册 HITL 签名公钥（探测→自适应 a/b′）。
             * 路径 a：Keystore Ed25519 原生签名（私钥不出硬件）；
             * 路径 b′：tweetnacl 私钥 → 原生 AES-GCM 加密存储
             *（tweetnacl 依赖引入方式待定——工程无打包器，npm 包
             * 无法 import，vendored 需老板点头，见批117 回执）。 */
            try {
                var hk = window.Capacitor && window.Capacitor.Plugins
                    && window.Capacitor.Plugins.HitlKeystore;
                if (hk) {
                    hk.probe().then(function (probe) {
                        console.log('[hitl] probe:', JSON.stringify(probe));
                        if (probe.supported) {
                            return hk.generateEd25519().then(function (g) {
                                if (g.ok) {
                                    return fetch(BASE + '/api/hitl/pubkey', {
                                        method: 'POST',
                                        headers: {'Content-Type': 'application/json'},
                                        body: JSON.stringify({
                                            device_id: 'phone_' + (window.__xj3DeviceTag || 'main'),
                                            public_key: g.pubB64 })
                                    }).then(function (r) { return r.json(); })
                                      .then(function (j) {
                                          console.log('[hitl] pubkey registered:',
                                              JSON.stringify(j));
                                      });
                                }
                                console.log('[hitl] gen fail:', g.error);
                                return null;
                            });
                        }
                        /* 路径 b′：tweetnacl 引入方式定后接线（wrapAndStorePrivKey
                         * 原生端已就绪）。 */
                        console.log('[hitl] keystore Ed25519 不支持，降级 b′ 待接线');
                        return null;
                    }).catch(function (e) {
                        console.log('[hitl] 注册失败（不影响连接）:', e);
                    });
                }
            } catch (e) {
                console.log('[hitl] 插件不可用（旧包/浏览器形态）:', e);
            }
            flushDrafts();
            /* M2.11 混合保活：后台恢复的首次成功探活=toast+历史重建 */
            if (recoveringFromBg) {
                recoveringFromBg = false;
                toast('已恢复连接');
                historyLoaded = false;
                historyAll = null;
                var st = document.getElementById('mStream');
                if (st) {
                    while (st.firstChild) { st.removeChild(st.firstChild); }
                }
                loadHistory();   /* 全量重建（mBoot 遮罩下完成，不闪白） */
                setTimeout(function () { hideBootLoader(); }, 600);
            }
        }
        /* M2.10.4 队长令：首败即弹配对门（原 failStreak===3 要等 45s）——
         * 真机实锤 30 秒白屏等配对门的根因。APK 内探活失败=主机不可达，
         * 立刻给用户配对入口，不许傻等 3 轮。 */
        if (!ok && inApk() && failStreak >= 1) { updateConnAndRender(); }   /* 批197：探活失败=辅助显示 */
    }

    function linkCheck() {
        /* 空基址守卫（netfix）：APK 内 BASE='' 时同源 /api/health 探活会
         * 被 Capacitor WebViewLocalServer '**' 通配+html5mode 劫持成
         * 200+index.html → r.json() 必炸 → 永假 → 15s 一轮的永久离线
         * 死循环（探活请求根本没出 WebView，手机网络再好也无济于事；
         * bf4b6a8 真机 ERR_CONNECTION_REFUSED@http://localhost/ 同根）。
         * 守卫=不发虚空请求，直接离线态+唤起配对门——绝不静默滑进永久
         * 离线。浏览器同源托管不触发（inApk() 门控）。 */
        if (!BASE && inApk() && !RELAY.on) {
            setConnState(false);
            updateBannerText();
            updateConnAndRender();   /* 批197：unpaired 由状态机决定是否展示门 */
            return;
        }
        /* M2.10 队长令废除全部"未就绪跳过"逻辑——之前 state=down 时跳过
         * 探活→永远不知道隧道已通→永远 down→死锁。现在：只要 RELAY.on=1
         * 就无条件发探活，探活 200 即升 l2，不管什么 wave_ack 状态。 */
        if (RELAY.on && BASE) {
            /* M2.7② V5 分流：中继开且有局域网基址→先 0.5s 探直连；
             * 通=直连口径（探活即直连），不通=落常规探活（有隧道走隧道）。 */
            lanProbeFast().then(function (lanOk) {
                LINK.lanAlive = lanOk;
                if (lanOk) {
                    applyProbeResult(true);
                    notifyConnectionUsable('lan');   /* 批195-A：局域网连接成功即关 */
                    return;
                }
                probeBase(BASE).then(applyProbeResult);
            });
            return;
        }
        probeBase(BASE).then(applyProbeResult);
    }
    function startLinkCheck() {
        linkCheck();                                   /* 启动即探一次 */
        if (!linkTimer) { linkTimer = setInterval(linkCheck, 15000); }   /* 15s 周期（同桌面）；幂等 */
        if (!connRenderTimer) { connRenderTimer = setInterval(renderConnUI, 3000); }   /* 批197：状态机时钟 */
        fetchCapabilities();                           /* M3：能力清单拉取（幂等一次性） */
    }

    /* ==================== M3 能力分级·capabilities 消费（2026-11-02） ====================
     * 中继可达时拉一次 /api/capabilities → body 标记 data-caps-cloud=on/off
     * → CSS [data-needs-cloud] 统一门控（与 needs-server 正交）。
     * 失败静默（capabilities 是增强信息，不是功能依赖）。 */
    var capsFetched = false;
    /* M3.5 第 7 格（队长批方案 A·微信式通告栏，2026-11-04）：caps 拉取失败
     * 且非 lan_only =「网络未验证」态——顶部温和通告持续在场不挡操作，
     * 拉取成功/lan_only 自动消失；云功能按钮保持可点，点击时轻 toast 引导。
     * 横幅占位规则：中继状态机优先（RELAY.on 且未 up=隧道事大云验证事小，
     * 不抢位）；清条只清自己画的（capsStripShown 守卫防误清中继消息）。 */
    var capsState = 'unknown';        /* 'ok'=云能力已验证 / 'unknown'=网络未验证 */
    var capsStripShown = false;
    function capsStripUpdate() {
        var lanOnly = false;
        try { lanOnly = localStorage.getItem('xj3_transit_mode') === 'lan_only'; } catch (e) { /* */ }
        /* 让位守卫：①中继模式=隧道状态机独占云叙事（connecting/degraded 它在
         * 讲重连，up=隧道本身就是云验证，小条永远不掺和）；②主横幅在场
         * （L0 离线/断连）=连接叙事优先，双横幅=噪音。两态都不画小条。 */
        var yieldToOthers = RELAY.on || !isLinked();   /* 批197c：不可达=主横幅在场，小条让位 */
        if (yieldToOthers) { capsStripShown = false; return; }
        if (capsState === 'unknown' && !lanOnly) {
            relayBanner('网络未验证，云功能暂不可用——恢复后自动开启');
            capsStripShown = true;
        } else if (capsStripShown) {
            capsStripShown = false;
            relayBanner('');
        }
    }
    function fetchCapabilities() {
        if (capsFetched) { return; }
        capsFetched = true;
        var relayUrl = (localStorage.getItem('xj3_relay_url') || '').trim();
        if (!relayUrl) { capsStripUpdate(); return; }   /* 无中继配置=同样未验证态 */
        var httpBase = relayUrl.replace(/^wss:\/\//, 'https://').replace(/^ws:\/\//, 'http://')
            .replace(/\/ws\/?$/, '').replace(/\/$/, '');
        var ctl = (typeof AbortController === 'function') ? new AbortController() : null;
        var timer = ctl ? setTimeout(function () { ctl.abort(); }, 4000) : null;
        fetch(httpBase + '/api/capabilities', ctl ? { signal: ctl.signal } : undefined)
            .then(function (r) { return r.json(); })
            .then(function (j) {
                if (timer) { clearTimeout(timer); }
                var caps = (j && j.caps) || {};
                document.body.setAttribute('data-caps-cloud',
                    caps.cloud_relay ? 'on' : 'off');
                capsState = 'ok';      /* 拉到答案=已验证（无论开关） */
                capsStripUpdate();
                console.log('[caps] 能力清单:', JSON.stringify(caps),
                            'tier=' + (j && j.tier));
            })
            .catch(function () {
                if (timer) { clearTimeout(timer); }
                /* 拉取失败=不标记（保守不隐藏云功能） */
                capsState = 'unknown';
                capsStripUpdate();
                console.info('[caps] capabilities 拉取失败（增强信息，不影响功能）');
            });
    }

    /* ==================== M2.11 混合保活·默认层（队长拍板 2026-11-02） ====================
     * 后台休眠（hidden）=停探活/重连/ping 三定时器（防后台定时器风暴+省电）；
     * 回前台（visible）=1-2s 加载动画→重连→toast 恢复提示→历史重建，全程
     * mBoot 遮罩过渡不闪白。高级层=FGS 开关（xj3_keepalive，默认关）。 */
    var bgPaused = false;
    var recoveringFromBg = false;
    /* 2026-11-19 老板真机根治（二修）：切后台再回来会"卡很久"才连上，大退重开
     * 反而秒连。根因=后台期间那条 WS 已被服务端/系统静默掐断，但客户端
     * readyState 仍是 1（半开连接），旧逻辑据此判"还活着"直接返回、干等超时。
     * 一修（v1.0.1.9）=回前台看"距上次入站帧多久"，超 8s 判死。老板真机实测
     * 仍卡——该判据不成立：手机 ping 周期 30s（PHONE_PING_MS），8s 窗口比心跳
     * 周期短得多，半死连接常被离开前刚收到的旧帧"救活"，于是跳过重连干等。
     * 二修（本版）=主动探活：回前台立刻发一次 ping，RESUME_PROBE_MS 内收到任意
     * 入站帧才算真活，零应答即强制重连。判据不依赖任何轮询周期，也不再看被动
     * 时间戳。 */
    var RESUME_PROBE_MS = 1500;   /* 回前台主动探活等待窗口（远小于 30s 心跳周期） */
    function pauseBackgroundTimers() {
        if (bgPaused) { return; }
        bgPaused = true;
        if (linkTimer) { clearInterval(linkTimer); linkTimer = null; }
        if (phonePingTimer) { clearInterval(phonePingTimer); phonePingTimer = null; }
        clearTimeout(RELAY.retryTimer);
        console.log('[bg] 后台休眠：探活/重连/ping 定时器已停');
    }
    function resumeBackgroundTimers() {
        if (!bgPaused) { return; }
        bgPaused = false;
        if (!linkTimer) { linkTimer = setInterval(linkCheck, 15000); }
        startPhonePing();
        /* M2.11.12 死锁根治批（2026-11-04 双轮审查实锤）：后台休眠清掉了
         * retryTimer，而回前台的 relayConnect 直连被 !RELAY.degraded 门槛
         * 拦住——降级态回前台后重连循环永久熄火（横幅常驻只能 reload）。
         * 修复：degraded 态在此补挂 scheduleRelayRetry，重连循环复活。 */
        if (RELAY.on && RELAY.degraded && !RELAY.protoMismatch) {
            scheduleRelayRetry();
            console.log('[bg] 回前台：降级态补挂中继重连');
        }
        console.log('[bg] 回前台：定时器已恢复');
    }
    function showBootLoader(text) {
        hideBootLoader();
        var b = document.createElement('div');
        b.id = 'mBoot';
        b.style.cssText = 'position:fixed;inset:0;z-index:9998;background:#ffffff;'
            + 'display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;';
        b.innerHTML = '<div style="font-size:20px;font-weight:700;color:#1f2937;letter-spacing:2px;">小橘3号</div>'
            + '<div style="width:26px;height:26px;border:3px solid #e5e7eb;border-top-color:#203170;'
            + 'border-radius:50%;animation:xj3spin .9s linear infinite;"></div>'
            + '<div style="color:#9ca3af;font-size:13px;">' + (text || '正在连接电脑端…') + '</div>';
        document.body.appendChild(b);
    }
    function resumeFromBackground() {
        /* 死连接恢复分支：铺恢复动画 + 2s 宽限 + 15s 快梯 + 强制重连。 */
        function hardRecover(staleSocket) {
            if (staleSocket) {
                console.log('[bg] 回前台：WS 显示在线但探活无应答（半开连接），强制重连');
            }
            /* M2.11.2 队长令：2s 静默重连宽限——先默默重连，成功=无事发生；
             * 宽限期过后仍断才亮温和横幅（黄条秒弹案根治）。
             * M2.11.4：同时开 15s 快梯窗口（3s 一试）——黄条即便亮也是秒级退场。 */
            RELAY.graceUntil = Date.now() + 2000;
            RELAY.fastRetryUntil = Date.now() + 15000;
            setTimeout(function () {
                if (RELAY.on && !relayUsable() && !inGrace()) {
                    renderConnUI();   /* 批197b：显隐交给状态机（含 3s 阈值） */
                }
            }, 2200);
            recoveringFromBg = true;
            showBootLoader('正在恢复连接…');
            if (RELAY.on && (staleSocket || !RELAY.ws || RELAY.ws.readyState !== 1)
                && !RELAY.degraded && !RELAY.protoMismatch) {
                relayConnect();   /* 自带旧连接清场（onclose/onerror 解绑后 close） */
            }
            linkCheck();
            setTimeout(function () { hideBootLoader(); }, 3000);   /* M2.11 队长令：3s 内连不上撤罩进主界面，后台悄悄重连 */
        }
        var socketOpen = !!(RELAY.on && RELAY.ws && RELAY.ws.readyState === 1 && !RELAY.degraded);
        if (!socketOpen) { hardRecover(false); return; }
        /* 主动探活：发一次 ping，看 RESUME_PROBE_MS 内有没有任何入站帧。
         * 探活期间不铺遮罩（正常路径几十毫秒就回来，铺了反而白闪）；
         * 探活通过 → 直接增量刷新；零应答 → 交给 hardRecover 铺恢复动画重连。 */
        var probeMark = RELAY.lastAliveAt || 0;
        var settled = false;
        try { wsSend({ type: 'ping', ts: Date.now() / 1000 }); }
        catch (e) { /* 发不出去 = 连接已死，下面必然走 hardRecover */ }
        setTimeout(function () {
            if (settled) { return; }
            settled = true;
            if ((RELAY.lastAliveAt || 0) > probeMark) {
                console.log('[bg] 回前台：探活应答正常，直接增量刷新');
                linkCheck();
                return;
            }
            hardRecover(true);
        }, RESUME_PROBE_MS);
    }

    /* ==================== 6.8 配对门（netfix：22b0d12 console.js 形态回迁） ====================
     * v2.2.x 旧壳的 pairProbe『断连自动弹门扫码秒连』+扫码主路径在换 mobile
     * 壳时全灭（grep 零痕迹，考古实锤）——断连只剩菜单三层深的手输自救，
     * 体感即"永久离线"。本节按 22b0d12 既有形态回迁：扫码主路径
     * （getUserMedia 后摄+BarcodeDetector）+手输折叠兜底+xiaoju3://connect
     * 载荷解析+逐候选探活（XJ3Net.probeBase 唯一实现，首个 ok 落键重载）。
     * M2.3 扫码修复（2026-11-01 队长真机两码全灭实锤，识别层开放重修）：
     * ① jsQR 1.4.0 兜底回迁内联（_dev/js/jsQR.js 经 m2_build_mobile.py 内联
     *    段 0.5，全内联零外链纪律不变）——BarcodeDetector 在无 GMS 的国产
     *    WebView 常缺席，缺席即全灭是本次主根因；
     * ② 双引擎串联保留（BarcodeDetector 有则先→同帧 jsQR 兜底，谁先命中
     *    谁出货）——console.js:22b0d12 既有结构回归；
     * ③ 相机流约束升格 1280x720 下限+1920 ideal+后摄（逐级放宽防过约束）；
     * ④ 解码画布=视频原生帧整帧（长边 cap 1280 只降不升），与 CSS 显示
     *    几何（object-fit:cover）完全解耦；
     * ⑤ 相册兜底（微信同款）：右下角【相册】→ file input → 同一双引擎
     *    解码 → 命中走既有分发（xj3relay/xiaoju3://connect 两分支零改动）。 */
    function parsePairingPayload(text) {
        /* 解析二维码载荷：xiaoju3://connect?ips=a,b&port=5003（新）/
         * http://ip:port 直填（兼容手输）。返回候选 base 列表。 */
        var s = String(text || '').trim();
        if (!s) { return []; }
        var m = s.match(/^xiaoju3:\/\/connect\?([^#]+)/);
        if (m) {
            var q = new URLSearchParams(m[1]);
            var ips = (q.get('ips') || '').split(',')
                .map(function (x) { return x.trim(); }).filter(Boolean);
            var port = q.get('port') || '5003';
            lastPairCaB64 = (q.get('ca_b64') || '').trim();
            return ips.map(function (ip) {
                return 'http://' + ip + ':' + port;
            });
        }
        if (/^https?:\/\//.test(s)) { return [s.replace(/\/+$/, '')]; }
        return [];
    }

    var BRIDGE = { on: false, loopBase: null, fails: 0, starting: null };
    function normalizeWsUrl(u) {
        /* 批204c 实锤修复：wsBase 历史上返回过 http://（Java 侧已改 ws://），
         * JS 侧同时把 http:/https: 都归一为 ws: 作双保险——WebSocket 构造器
         * 只认 ws/wss，http 进来直接抛异常（真机/模拟器 CDP 双实锤）。 */
        return String(u || '').trim()
            .replace(/^https:/i, 'ws:')
            .replace(/^http:/i, 'ws:')
            .replace(/\/+$/, '');
    }
    function bridgeEnabled() {
        /* 批203（乙′）：桥开关——localStorage xj3_bridge，'0'=关（回退直连）。
         * 仅 APK 壳内启用；桥异常连续 3 次由连接层自动置 0 回退，不静默。 */
        try {
            if (!inApk()) { return false; }
            return (localStorage.getItem('xj3_bridge') || '1') !== '0';
        } catch (e) { return false; }
    }
    function bridgeEnsure() {
        /* 批204c③：改返回 Promise——领养/连接前先等桥真正就绪（start 异步）。
         * 旧版同步调 start 不等结果：首连必走直连被自签拒 → fails++ → 桥被
         * 关死（模拟器 CDP 实锤：桥单独调用是好的，只是连接没等它）。 */
        if (!bridgeEnabled()) { return Promise.resolve(null); }
        if (BRIDGE.loopBase) { return Promise.resolve(BRIDGE.loopBase); }
        var hk = window.Capacitor && window.Capacitor.Plugins
            && window.Capacitor.Plugins.RelayBridge;
        var url = (RELAY.onLan && RELAY.lanUrl ? RELAY.lanUrl : RELAY.url) || '';
        if (!hk || url.indexOf('wss:') !== 0) { return Promise.resolve(null); }
        if (BRIDGE.starting) { return BRIDGE.starting; }   /* 并发去重：复用同一次启动 */
        BRIDGE.starting = hk.start({ relayUrl: url }).then(function (res) {
            BRIDGE.starting = null;
            if (res && res.wsBase) {
                BRIDGE.loopBase = res.wsBase;
                BRIDGE.on = true;
                return res.wsBase;
            }
            return null;
        }).catch(function () {
            BRIDGE.starting = null;
            return null;   /* 启动失败＝回直连（连接层如实计失败，不静默关桥） */
        });
        return BRIDGE.starting;
    }
    var lastPairCaB64 = null;   /* 批202：二维码可携带中继 CA（Base64），配对成功后引导安装 */
    function pairConnect(candidates) {
        /* 逐候选探活，首个 /api/health ok 的写入 xj3_mobile_base 并重载
         * （键=新壳唯一键；与 BASE 迁移链同键，无双写）。 */
        var i = 0;
        var gate = document.getElementById('mPairGate');
        var statusEl = gate ? gate.querySelector('.pair-status') : null;
        function setStatus(t) { if (statusEl) { statusEl.textContent = t; } }
        function next() {
            if (i >= candidates.length) {
                setStatus('扫到的地址都连不上——请确认电脑端小橘在线，或改用手动输入');
                return;
            }
            var base = candidates[i++];
            setStatus('正在连接 ' + base + ' …');
            XJ3Net.probeBase(base).then(function (ok) {
                if (!ok) { next(); return; }
                try { localStorage.setItem('xj3_mobile_base', base); } catch (e) { /* 忽略 */ }
                if (lastPairCaB64 && window.Capacitor && window.Capacitor.Plugins
                    && window.Capacitor.Plugins.CertInstall) {
                    showCaGuide(lastPairCaB64, base);
                    return;   /* 引导完成后再重载；引导浮层自带跳过 */
                }
                window.location.reload();
            });
        }
        next();
    }

    function showCaGuide(caB64, base) {
        /* 批202（甲路线）：首次配对的证书引导浮层——三步人话：
         * ①点「安装证书」→ 跳系统安装器 → 输锁屏密码确认
         * ②回到小橘点「我装好了」 → ③自动重连。
         * [跳过]＝不装证书直接连（自签中领会失败，横幅如实提示）。 */
        var ov = document.createElement('div');
        ov.className = 'ca-guide';
        ov.setAttribute('role', 'dialog');
        ov.setAttribute('aria-modal', 'true');
        ov.style.cssText = 'position:fixed;inset:0;z-index:100000;'
            + 'background:rgba(2,6,16,.92);display:flex;align-items:center;'
            + 'justify-content:center;padding:24px;';
        var card = document.createElement('div');
        card.style.cssText = 'max-width:420px;width:100%;background:#141824;'
            + 'border:1px solid #2A3A4A;border-radius:16px;padding:24px;'
            + 'color:#E5E7EB;font-size:16px;line-height:1.6;';
        var h = document.createElement('div');
        h.style.cssText = 'font-weight:bold;font-size:18px;margin-bottom:12px;';
        h.textContent = '首次连接：先安装一张信任证书';
        var body = document.createElement('div');
        body.textContent = '① 点下面「安装证书」——系统会要求你输入锁屏密码；'
            + '② 安装完成回到这里点「我装好了」；③ 小橘自动重连，以后再也不用装。'
            + '证书只在这台手机上生效，不影响其它任何 App。';
        body.style.cssText = 'margin-bottom:16px;';
        var btnInstall = document.createElement('button');
        btnInstall.type = 'button';
        btnInstall.textContent = '① 安装证书';
        btnInstall.style.cssText = 'width:100%;padding:12px;margin-bottom:10px;'
            + 'border-radius:10px;border:none;background:#22D3EE;'
            + 'color:#06202A;font-size:16px;font-weight:bold;';
        var btnDone = document.createElement('button');
        btnDone.type = 'button';
        btnDone.textContent = '② 我装好了，去连接';
        btnDone.style.cssText = 'width:100%;padding:12px;margin-bottom:10px;'
            + 'border-radius:10px;border:none;background:#1D3A5C;'
            + 'color:#E5E7EB;font-size:16px;font-weight:bold;';
        btnDone.disabled = true;
        btnDone.style.opacity = '.45';
        var btnSkip = document.createElement('button');
        btnSkip.type = 'button';
        btnSkip.textContent = '跳过（不装，直接试连）';
        btnSkip.style.cssText = 'width:100%;padding:10px;border-radius:10px;'
            + 'border:1px solid #2A3A4A;background:transparent;color:#9CA3AF;'
            + 'font-size:14px;';
        btnInstall.addEventListener('click', function () {
            try {
                var hk = window.Capacitor && window.Capacitor.Plugins
                    && window.Capacitor.Plugins.CertInstall;
                if (!hk) { body.textContent = '当前环境不支持证书安装（非 APK 壳）。'; return; }
                hk.installCa({ pemB64: caB64 }).then(function () {
                    btnDone.disabled = false;
                    btnDone.style.opacity = '1';
                    btnInstall.textContent = '① 已调起系统安装器';
                }).catch(function (e) {
                    body.textContent = '调起失败：' + (e && e.message ? e.message : e);
                });
            } catch (e) {
                body.textContent = '调起失败：' + (e && e.message ? e.message : e);
            }
        });
        function done() {
            if (ov.parentNode) { ov.parentNode.removeChild(ov); }
            window.location.reload();
        }
        btnDone.addEventListener('click', done);
        btnSkip.addEventListener('click', done);
        card.appendChild(h);
        card.appendChild(body);
        card.appendChild(btnInstall);
        card.appendChild(btnDone);
        card.appendChild(btnSkip);
        ov.appendChild(card);
        document.body.appendChild(ov);
    }

    function openPairScanner() {
        /* 扫码器（M2.1 全屏重构，体验对齐微信/支付宝，队长真机实锤令）：
         * 🔴识别层（getUserMedia 后摄 + BarcodeDetector 原生解码，180ms 逐帧
         * 轮询）一行不动——本函数只换 UI 层的皮：全屏黑底（.pair-scan
         * position:fixed;inset:0;z-index:99999）+video object-fit:cover 铺满
         * +顶部居中白字'对准二维码'+右上角 X 关闭+四角取景框（仪式感）。
         * 样式全部走 mobile.css .pair-scan* 类（可锚可验，computed 可查）。 */
        var overlay = document.createElement('div');
        overlay.className = 'pair-scan';
        overlay.setAttribute('role', 'dialog');
        overlay.setAttribute('aria-modal', 'true');
        overlay.setAttribute('aria-label', '扫码连接');
        var video = document.createElement('video');
        video.className = 'pair-scan__video';
        video.setAttribute('playsinline', '');
        video.muted = true;
        var topHint = document.createElement('div');
        topHint.className = 'pair-scan__top';
        topHint.textContent = '对准二维码';
        var closeBtn = document.createElement('button');
        closeBtn.type = 'button';
        closeBtn.className = 'pair-scan__close';
        closeBtn.setAttribute('aria-label', '关闭扫码');
        closeBtn.innerHTML = '<svg viewBox="0 0 24 24" width="22" height="22" '
            + 'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            + 'stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" '
            + 'x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>';
        var frame = document.createElement('div');
        frame.className = 'pair-scan__frame';
        ['--tl', '--tr', '--bl', '--br'].forEach(function (pos) {
            var corner = document.createElement('span');
            corner.className = 'pair-scan__corner pair-scan__corner' + pos;
            frame.appendChild(corner);
        });
        var beam = document.createElement('span');
        beam.className = 'pair-scan__beam';
        frame.appendChild(beam);
        var hint = document.createElement('div');
        hint.className = 'pair-scan__hint';
        hint.textContent = '打开后请稍候——首次会请求相机权限';
        /* M2.3 相册兜底（微信同款）：右下角【相册】按钮 + 隐藏 file input——
         * 相机识别不了/二维码在截图里时，从相册选图走同一双引擎解码。 */
        var albumBtn = document.createElement('button');
        albumBtn.type = 'button';
        albumBtn.className = 'pair-scan__album';
        albumBtn.setAttribute('aria-label', '从相册识别二维码');
        albumBtn.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" '
            + 'fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            + 'stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" '
            + 'height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/>'
            + '<path d="M21 15l-5-5L5 21"/></svg><span>相册</span>';
        var albumInput = document.createElement('input');
        albumInput.type = 'file';
        albumInput.accept = 'image/*';
        albumInput.style.display = 'none';
        overlay.appendChild(video);
        overlay.appendChild(frame);
        overlay.appendChild(topHint);
        overlay.appendChild(closeBtn);
        overlay.appendChild(hint);
        overlay.appendChild(albumBtn);
        overlay.appendChild(albumInput);
        document.body.appendChild(overlay);
        var stopped = false;
        var streamRef = null;
        var SCAN_MAX_EDGE = 1280;   /* 解码画布长边上限（整帧、只降不升） */
        function stop() {
            stopped = true;
            if (streamRef) { streamRef.getTracks().forEach(function (t) { t.stop(); }); }
            if (overlay.parentNode) { overlay.remove(); }
        }
        closeBtn.addEventListener('click', stop);
        function onDecode(text) {
            if (stopped) { return; }
            /* M2.2 派发层只加这一优先分支：xj3relay 中继码→领养四键自动
             * 开启；其余形态走既有 parsePairingPayload 局域网码链（零改动）。
             * M2.3 识别层重修，本派发层结构保持不变。 */
            if (adoptRelayPayload(text)) { stop(); return; }
            var candidates = parsePairingPayload(text);
            if (candidates.length) {
                stop();
                pairConnect(candidates);
            } else {
                hint.textContent = '二维码不是小橘的配对码，请重试';
            }
        }
        /* 双引擎（M2.3 回迁）：BarcodeDetector 有则先（原生快），无论其
         * 存在与否同帧必试 jsQR（纯 JS，无 GMS 依赖）——谁先命中谁出货。
         * 实时视频帧与相册图共用本入口，两路径行为一致。 */
        var Detector = window.BarcodeDetector || null;
        var detectorRef = null;
        if (Detector) {
            try { detectorRef = new Detector({ formats: ['qr_code'] }); }
            catch (e) { detectorRef = null; }
        }
        function decodeCanvas(cv, cb) {
            var done = false;
            function finish(t) { if (!done) { done = true; cb(t); } }
            function jsqrPass() {
                if (typeof jsQR !== 'function') { finish(null); return; }
                try {
                    var c2 = cv.getContext('2d', { willReadFrequently: true });
                    var d = c2.getImageData(0, 0, cv.width, cv.height);
                    var found = jsQR(d.data, d.width, d.height);
                    finish(found && found.data ? found.data : null);
                } catch (e) { finish(null); }
            }
            if (detectorRef) {
                try {
                    detectorRef.detect(cv).then(function (bars) {
                        var t = bars && bars.length ? bars[0].rawValue : null;
                        if (t) { finish(t); return; }
                        jsqrPass();
                    }).catch(function () { jsqrPass(); });
                    return;
                } catch (e) { /* 同步炸（个别 WebView 实现）→ 落 jsQR */ }
            }
            jsqrPass();
        }
        function decodeImageFile(file) {
            /* 相册兜底解码路径：file → Image → 解码画布（同一 SCAN_MAX_EDGE
             * cap 1280）→ decodeCanvas 双引擎 → 命中走 onDecode 既有分发。 */
            if (!file) { return; }
            hint.textContent = '正在识别相册图片…';
            var url = URL.createObjectURL(file);
            var img = new Image();
            function fail(msg) {
                URL.revokeObjectURL(url);
                hint.textContent = msg;
            }
            img.onload = function () {
                try {
                    var w = img.naturalWidth, h = img.naturalHeight;
                    var scale = Math.min(1, SCAN_MAX_EDGE / Math.max(w, h));
                    var cv = document.createElement('canvas');
                    cv.width = Math.max(1, Math.round(w * scale));
                    cv.height = Math.max(1, Math.round(h * scale));
                    cv.getContext('2d', { willReadFrequently: true })
                        .drawImage(img, 0, 0, cv.width, cv.height);
                    decodeCanvas(cv, function (text) {
                        URL.revokeObjectURL(url);
                        if (text) { onDecode(text); return; }
                        hint.textContent = '相册图片里没找到小橘的配对码，请换一张';
                    });
                } catch (e) { fail('相册图片读取失败，请换一张'); }
            };
            img.onerror = function () { fail('相册图片读取失败，请换一张'); };
            img.src = url;
        }
        albumBtn.addEventListener('click', function () { albumInput.click(); });
        albumInput.addEventListener('change', function () {
            var f = albumInput.files && albumInput.files[0];
            albumInput.value = '';   /* 清值=同名重选可再触发 change */
            decodeImageFile(f);
        });
        function run() {
            if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
                hint.textContent = '此设备不支持相机，请用相册或手动输入';
                return;
            }
            /* 相机流约束（M2.3）：1280x720 下限+1920x1080 ideal+后摄——
             * 无分辨率请求时 WebView 默认给 640x480 级低清流，密集中继码
             * 模块糊成一团；逐级放宽防个别设备过约束直接失败。 */
            navigator.mediaDevices.getUserMedia(
                { video: { facingMode: 'environment',
                           width: { min: 1280, ideal: 1920 },
                           height: { min: 720, ideal: 1080 } }, audio: false })
                .catch(function () {
                    return navigator.mediaDevices.getUserMedia(
                        { video: { facingMode: 'environment' }, audio: false });
                })
                .catch(function () {
                    return navigator.mediaDevices.getUserMedia(
                        { video: true, audio: false });
                })
                .then(function (s) {
                    streamRef = s;
                    video.srcObject = s;
                    return video.play();
                })
                .then(function () {
                    if (!detectorRef && typeof jsQR !== 'function') {
                        hint.textContent = '此 WebView 不支持扫码识别，请用相册或手动输入';
                        return;
                    }
                    var canvas = document.createElement('canvas');
                    var ctx = canvas.getContext('2d', { willReadFrequently: true });
                    hint.textContent = '相机已就绪（' + (video.videoWidth || '?')
                        + '×' + (video.videoHeight || '?') + '），对准二维码';
                    (function loop() {
                        if (stopped) { return; }
                        if (video.readyState >= 2 && video.videoWidth && video.videoHeight) {
                            /* 解码画布=视频原生帧整帧（长边 cap 1280，只降不升），
                             * 坐标零 CSS 参与——object-fit:cover 只改显示不改帧，
                             * 解码循环与 UI 容器几何完全解耦。 */
                            var w = video.videoWidth, h = video.videoHeight;
                            var scale = Math.min(1, SCAN_MAX_EDGE / Math.max(w, h));
                            canvas.width = Math.max(1, Math.round(w * scale));
                            canvas.height = Math.max(1, Math.round(h * scale));
                            ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
                            decodeCanvas(canvas, function (text) {
                                if (text) { onDecode(text); return; }
                                setTimeout(loop, 180);
                            });
                            return;
                        }
                        setTimeout(loop, 180);
                    })();
                })
                .catch(function () {
                    hint.textContent = '相机打开失败（权限未授予）——可用相册或手动输入';
                });
        }
        run();
    }

    function showPairGate() {
        hideBootLoader();   /* M2.10.9：门亮相=加载态退场（换岗不叠影） */
        /* M2.10.4：门弹出时隐藏两个横幅（黄"未连接"+蓝"中继等待"打架） */
        var cb = document.getElementById('mConnBanner');
        if (cb) { cb.hidden = true; }
        var rb = document.getElementById('mRelayBanner');
        if (rb) { rb.hidden = true; }
        /* 首启/断连配对门：扫码为主（像正经 App），手动输入折叠兜底；
         * 可"暂不连接"离线用（L0 底线：聊天+草稿箱永存，门绝不锁死）。 */
        var overlay = document.createElement('div');
        overlay.id = 'mPairGate';
        overlay.setAttribute('role', 'dialog');
        overlay.setAttribute('aria-modal', 'true');
        overlay.setAttribute('aria-label', '连接小橘主机');
        overlay.style.cssText = 'position:fixed;inset:0;z-index:9999;background:rgba(15,23,42,0.55);'
            + 'display:flex;align-items:center;justify-content:center;padding:24px;';
        var card = document.createElement('div');
        card.className = 'pair-card';   /* M2.10.8：红字提示挂载点——.pair-card 查询曾恒 null=818 崩溃真根 */
        card.style.cssText = 'background:#fff;border-radius:16px;padding:22px 18px;'
            + 'width:min(86vw,340px);box-shadow:0 12px 40px rgba(15,23,42,0.25);'
            + 'color:#1f2937;font-size:14px;';
        var titleEl = document.createElement('div');
        titleEl.style.cssText = 'font-size:17px;font-weight:700;margin-bottom:6px;';
        titleEl.textContent = '连接小橘';
        var msgEl = document.createElement('p');
        msgEl.style.cssText = 'margin:0 0 6px;color:#6b7280;line-height:1.5;';
        msgEl.textContent = '扫电脑端「连接手机」二维码，或手动输入主机地址。'
            + '消息会先存草稿箱，连上后自动发送。';
        var statusEl = document.createElement('div');
        statusEl.className = 'pair-status';
        statusEl.style.cssText = 'min-height:18px;margin:0 0 10px;color:#b45309;'
            + 'font-size:12px;line-height:1.4;';
        var scanBtn = document.createElement('button');
        scanBtn.type = 'button';
        scanBtn.className = 'panel-btn';
        scanBtn.style.cssText = 'display:flex;align-items:center;justify-content:center;gap:8px;'
            + 'font-weight:600;background:#203170;border-color:#203170;color:#fff;';
        scanBtn.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" '
            + 'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            + 'stroke-linejoin="round" aria-hidden="true"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>'
            + '<span>扫码连接</span>';
        scanBtn.addEventListener('click', function () {
            /* M2.1 关闭交互：门不再自毁——全屏扫码器（z 99999）盖在门
             * （z 9999）之上，X 关闭即回到门，流程像微信（不点穿）。 */
            openPairScanner();
        });
        var manual = document.createElement('details');
        manual.style.cssText = 'margin-top:12px;font-size:12px;color:#6b7280;';
        var summary = document.createElement('summary');
        summary.style.cssText = 'cursor:pointer;';
        summary.textContent = '手动输入地址（备用）';
        var input = document.createElement('input');
        input.type = 'text';
        input.className = 'hitl-input';
        input.placeholder = '扫码自动填入，或手填你自己的地址';
        input.setAttribute('aria-label', '服务器地址');
        var saveBtn = document.createElement('button');
        saveBtn.type = 'button';
        saveBtn.className = 'panel-btn';
        saveBtn.textContent = '保存并连接';
        saveBtn.addEventListener('click', function () {
            var base = input.value.trim().replace(/\/+$/, '');
            if (!base) { return; }
            try { localStorage.setItem('xj3_mobile_base', base); } catch (e) { /* 忽略 */ }
            window.location.reload();
        });
        var relayBtn = document.createElement('button');
        relayBtn.type = 'button';
        relayBtn.className = 'panel-btn';
        relayBtn.style.cssText = 'display:flex;align-items:center;justify-content:center;gap:8px;'
            + 'font-weight:600;';
        relayBtn.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" '
            + 'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            + 'stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/>'
            + '<path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/>'
            + '<path d="M2 12h20"/></svg>'
            + '<span>配置公网中继（出门在外用）</span>';
        relayBtn.addEventListener('click', function () { showGateRelay(); });
        var laterBtn = document.createElement('button');
        laterBtn.type = 'button';
        laterBtn.className = 'panel-btn';
        laterBtn.style.cssText = 'border:none;background:none;color:#6b7280;min-height:36px;';
        laterBtn.textContent = '暂不连接（离线使用，消息存草稿箱）';
        laterBtn.addEventListener('click', function () {
            pairGateDismissed = true;   /* 记住选择：15s 周期探活不再自动弹门 */
            if (overlay.parentNode) { overlay.remove(); }
        });
        manual.appendChild(summary);
        manual.appendChild(input);
        manual.appendChild(saveBtn);
        /* M2.1：门内容整体收进 mainView——点「配置公网中继」时让位给中继卡
         * 视图（返回键换回），四钮（扫码/手输/中继/暂不）布局不变。
         * 卡片加 max-height+overflow-y：门内挂中继卡后小屏不裁底。 */
        card.style.cssText += 'max-height:calc(100dvh - 48px);overflow-y:auto;';
        var mainView = document.createElement('div');
        mainView.appendChild(titleEl);
        mainView.appendChild(msgEl);
        mainView.appendChild(statusEl);
        mainView.appendChild(scanBtn);
        mainView.appendChild(manual);
        mainView.appendChild(relayBtn);
        mainView.appendChild(laterBtn);
        card.appendChild(mainView);
        overlay.appendChild(card);
        document.body.appendChild(overlay);

        function showGateRelay() {
            /* M2.1 配对门直连中继入口（队长令：现路径埋三层太深）：直接在
             * 门上下文渲染中继模式卡——复用 renderRelaySection(true)（该函数
             * 只依赖 el()+RELAY 模块态，无主界面 DOM 闭包依赖，直接挂入）；
             * 开门即见 开关+预填地址+令牌框+本机编号；保存=写键后 reload，
             * 中继连上（relayUsable）门自动关闭进主界面（pairGateCloseOnRelayUp）。 */
            var relayView = document.createElement('div');
            var backBtn = el('button', 'panel-btn', '返回上一步');
            backBtn.type = 'button';
            backBtn.addEventListener('click', function () {
                relayView.remove();
                mainView.hidden = false;
            });
            relayView.appendChild(backBtn);
            relayView.appendChild(renderRelaySection(true));
            relayView.appendChild(el('div', 'panel-hint',
                '出门在外跨网连接电脑端小橘时用：开启后经公网加密隧道连接电脑端小橘，'
                + '中继服务器只见密文。默认切后台休眠、回前台 1-2 秒自动恢复；'
                + '需要后台/息屏不断线请勾选上方「后台保活（试验性）」'
                + '（会挂常驻通知+息屏耗电增加）。'));
            mainView.hidden = true;
            card.appendChild(relayView);
        }
    }

    var pairGateDismissed = false;   /* 用户点过「暂不连接」→ 周期探活不再骚扰 */
    /* M2.10.9 队长令：启动加载态四路解除 + 已配中继连接期不弹门（闪门根治） */
    function hideBootLoader() {
        var b = document.getElementById('mBoot');
        if (b) { b.remove(); }
    }
    function bootGateSuppressed() {
        /* M2.11 队长令（打地鼠案）：已配中继=连接期绝不弹门——重连闪断/
         * 临时降级都只许 Loading+横幅，连续 3 次彻底失败才放门；版本不匹配
         * （protoMismatch）为确定性失败立即放门。用户主动动作走 force。 */
        return RELAY.on && !RELAY.protoMismatch && RELAY.reconnectFails < 3;
    }
    /* ==================== 批197：连接状态机（唯一事实源，队长令 2026-11-27） ====================
     * phase 四值互斥：unpaired（从未配对，唯一可展示配对门）/ connecting（已配对
     * 但暂无可用通道，只许黄条）/ linked（有业务证据，门/黄条/Toast 全灭）/
     * visitor（服务端明确非造物主，门+文案，不清已到消息）。
     * 业务帧=最高优先级证据：收到任何服务端有效业务消息立即判 linked。
     * 探活失败/重连中只是辅助显示，绝不挡门也绝不弹门。 */
    var CONN = { phase: 'unpaired', lastBizAt: 0, lastFrameAt: 0,
                 lastProbeOkAt: 0,   /* 批197c：最近一次探活成功=可达证据（LAN 直连靠它进 linked） */
                 identityCreator: null, connectingSince: 0 };
    var connRenderTimer = null;

    function derivePhase(st) {
        /* 纯函数（不碰 DOM，可单测）。 */
        var now = st.now || 0;
        if (st.lastBizAt && (now - st.lastBizAt) < 45000) { return 'linked'; }
        if (st.wsOpen && st.lastFrameAt && (now - st.lastFrameAt) < 45000) { return 'linked'; }
        /* 批197c：LAN 直连没有 WS 业务帧，探活成功就是可达证据（20s 窗口≈探活周期）。
         * 缺这条会让纯局域网形态永远停在 connecting：黄条永亮、消息全进草稿箱。 */
        if (st.lastProbeOkAt && (now - st.lastProbeOkAt) < 20000) { return 'linked'; }
        /* 批197b：identityCreator===false 只来自服务端明确答复，优先于"有配置"判定，
         * 否则配了中继的访客永远进不了 visitor。 */
        if (st.identityCreator === false) { return 'visitor'; }
        if (st.relayOn || st.hasBase || st.lanAlive) { return 'connecting'; }
        return 'unpaired';
    }

    function isLinked() {
        /* 批197c：全端唯一「当前是否连通」判据——任何地方都不许再用 banner.hidden
         * 或 RELAY.state 自行推断（多套状态源就是这么长出来的）。 */
        return CONN.phase === 'linked';
    }

    function renderConnUI() {
        var st = {
            relayOn: RELAY.on,
            wsOpen: !!(RELAY.ws && RELAY.state === 'up'),
            lastBizAt: CONN.lastBizAt,
            lastFrameAt: (RELAY.lastAliveAt || CONN.lastFrameAt),
            lastProbeOkAt: CONN.lastProbeOkAt,
            lanAlive: !!LINK.lanAlive,
            hasBase: !!BASE,
            identityCreator: CONN.identityCreator,
            now: Date.now()
        };
        var phase = derivePhase(st);
        var prev = CONN.phase;
        CONN.phase = phase;
        updateConnDot(phase);   /* 2026-12-03：灯三态唯一驱动点 */
        var gate = document.getElementById('mPairGate');
        if (phase === 'linked') {
            /* 批197b：黄条可见性唯一归属本函数——收到业务帧即隐藏，不等探活回包。 */
            if (gate) { pairGateDismissed = true; gate.remove(); }
            if (banner) { banner.hidden = true; }
            updateBannerText();
            hideReconnectToast();
            console.log('[conn] phase=linked gate=' + !!document.getElementById('mPairGate')
                + ' banner=' + (banner ? !banner.hidden : 'n/a')
                + ' toast=' + !!_reconnectToastEl);
            return;
        }
        if (phase === 'connecting') {
            if (gate) { pairGateDismissed = true; gate.remove(); }
            if (!CONN.connectingSince) {
                CONN.connectingSince = Date.now();
                if (prev === 'linked') { toast('连接波动，正在重连…'); }   /* 仅跳变当次 */
            }
            var over3s = (Date.now() - CONN.connectingSince) > 3000;
            /* 2026-12-03 老板令：已连接后 10 秒内有业务帧=波动，只 Toast 不回黄 */
            if (prev === 'linked' &&
                    (Date.now() - (CONN.lastBizAt || 0)) < 10000) {
                over3s = false;
            }
            if (banner) { banner.hidden = !over3s; }   /* 批197b：>3s 才亮，之前一律不挡 */
            if (over3s) {
                updateBannerText();   /* 文案由 degradeMsg/updateBannerText 组 */
            }
            console.log('[conn] phase=connecting gate=' + !!document.getElementById('mPairGate')
                + ' banner=' + (banner ? !banner.hidden : 'n/a')
                + ' toast=' + !!_reconnectToastEl);
            return;
        }
        CONN.connectingSince = 0;
        hideReconnectToast();
        if (banner) { banner.hidden = true; }   /* 批197b：门独占，绝不与黄条同屏 */
        updateBannerText();
        if (phase === 'visitor') {
            if (!gate) { ensurePairGate(true); }
            console.log('[conn] phase=visitor gate=' + !!document.getElementById('mPairGate')
                + ' banner=' + (banner ? !banner.hidden : 'n/a'));
            return;
        }
        /* unpaired */
        if (!gate && !pairGateDismissed) { ensurePairGate(); }
        console.log('[conn] phase=unpaired gate=', !!document.getElementById('mPairGate'));
    }
    function updateConnAndRender() { renderConnUI(); }

    function ensurePairGate(force) {
        if (typeof CONN !== 'undefined' && CONN.phase === 'linked') { return; }   /* 批197：已连通绝不弹门 */
        if (!force && pairGateDismissed) { return; }   /* 尊重离线使用的选择 */
        if (!force && bootGateSuppressed()) {
            console.log('[pairGate] 中继已配置且连接中——不弹门（加载态/等待横幅接管）');
            return;
        }
        if (document.getElementById('mPairGate')) { return; }   /* 去重：同时至多一扇门 */
        showPairGate();
    }
    function pairGateCloseOnRelayUp() {
        /* 批195（队长令 2026-11-27）改版：关门判据=「relay up 或 局域网探活成功」，
         * 连上即关，不再绑历史渲染（原 M2.10.6「门保留等渲染」废弃）。
         * 历史未渲染时聊天区放骨架占位（绝不白屏）；加载失败以 Toast 提示
         * 「聊天记录加载失败，重试中」（见 loadHistory catch 分支），绝不挡门。 */
        var usable = relayUsable() || LINK.lanAlive;
        if (!usable) { return; }
        var gate = document.getElementById('mPairGate');
        if (gate) {
            /* 批195：历史未渲染也有骨架占位顶着，门不再等它 */
            showHistorySkeleton();
            pairGateDismissed = true;
            gate.remove();
            console.info('[pairGate] 连接可用即关门（批195）：via=',
                         (relayUsable() ? 'relay' : 'lan'));
        }
    }

    /* ==================== 批195：连接可用统一钩子 + 重连轻提示 ==================== */
    function showHistorySkeleton() {
        /* 历史未渲染时聊天区占位（绝不白屏）；渲染成功/失败时清除 */
        var s = document.getElementById('mStream');
        if (!s || s.children.length > 0) { return; }
        if (document.getElementById('historySkeleton')) { return; }
        var sk = document.createElement('div');
        sk.id = 'historySkeleton';
        sk.style.cssText = 'padding:14px;text-align:center;color:#9a9a9a;font-size:13px;';
        sk.textContent = '正在加载聊天记录…';
        s.appendChild(sk);
    }
    function clearHistorySkeleton() {
        var sk = document.getElementById('historySkeleton');
        if (sk) { sk.remove(); }
    }
    var _reconnectToastEl = null;
    function showReconnectToast() {
        /* 批195-C：中继断/重连期间轻提示，别让用户干等；连上即收 */
        if (_reconnectToastEl || !document.body) { return; }
        var t = el('div', 'toast', '连接波动，正在重连…');
        document.body.appendChild(t);
        setTimeout(function () { t.classList.add('is-shown'); }, 30);
        _reconnectToastEl = t;
    }
    function hideReconnectToast() {
        if (_reconnectToastEl) {
            var t = _reconnectToastEl;
            _reconnectToastEl = null;
            t.classList.remove('is-shown');
            setTimeout(function () { t.remove(); }, 300);
        }
    }
    function relaySetState(s) {
        /* 批195-A→批197：RELAY.state 统一出口；UI 全部由 renderConnUI 单向驱动
         * （Toast 只在 linked→connecting 跳变弹一次，见渲染器）。 */
        RELAY.state = s;
        if (s === 'up') { CONN.lastFrameAt = Date.now(); }
        renderConnUI();
    }
    function notifyConnectionUsable(via) {
        /* 批195-A：连接可用的唯一出口——关门 + 收重连提示 */
        hideReconnectToast();
        pairGateCloseOnRelayUp();
    }

    /* ==================== 6.82 中继模式（M2 2026-11-01 任务②：跨公网加密隧道） ====================
     * 线缆契约（双端共同遵守，不得擅改）：
     *   帧=RS2 既有：register{account_id,device_id,device_type,token} /
     *   signal{to,signal_type,payload} / relay_data{to,data:b64密文帧,seq,final,mid}。
     *   加密=KEM-DEM 既有：手机=发起方，会话密钥 random32→SealedBox(PC公钥)封装
     *   经 signal/key_delivery 投递；数据帧=XChaCha20-Poly1305-IETF nonce24||密文
     *   （对齐 _dev/relay/crypto.py:102 frame_encrypt / framing.py:18 ≤16KB 分片）。
     *   隧道载荷 op：请求 {op:"http",id,method,path,body_b64} / 响应
     *   {op:"http_resp",id,status,body_b64}；correlation=id 严格匹配，超时 10s。
     *   流程复刻 client_mock --secure（_dev/relay/client_mock.py:194-258）：
     *   register→register_ack(查 devices_online 拿 PC)→wave→PC 回 wave_ack→
     *   手机才发 key_delivery→密文互发（WS 有序：密钥先于密文到达）。
     * 硬前置①（红线）：window.sodium+await ready，ready 失败/异常 → 中继控件
     *   置灰+提示'中继初始化失败，已停用'——绝不白屏绝不崩，本节入口 catch 全包。
     * 硬前置③：探活/历史/对话统一走 tunnelFetch（本文件既有 fetch 调用零改——
     *   经 transportFetch 包装层路由）；模式切换=写配置后 location.reload 一次
     *   性重拉历史（零断层规则，见 renderSettingsPanel 保存钮注释）。
     * 断网降级：wss 连接失败 → 30s 内降级横幅'中继不可达'+回退直连（有局域网
     *   基址走直连，无基址诚实离线），30s 周期自动重连恢复即回隧道。 */
    var RELAY = {
        on: false, url: '', state: 'off',   /* off|init|connecting|up|down */
        sodiumOk: null, degraded: false, ws: null,
        sessionKey: null, peerPk: null, peerId: null,
        deviceId: '', accountId: '', fp: '', lastErr: '',
        pending: {}, reasm: {}, opSeq: 0, midSeq: 0,
        retryTimer: null, decryptFails: 0,
        protoMismatch: false,               /* M2.7①：协议不匹配=停重连（升级前重连无意义） */
        tofuPending: false,                 /* 批204c：首连「信任」弹窗未决（期间绝不掐 ws） */
        reconnectFails: 0,                  /* M2.11：连续重连失败计数（3 次才许弹门） */
        degradeMsg: '',                     /* M2.11：降级文案单一声源（防双横幅） */
        graceUntil: 0,                      /* M2.11.2：回前台静默重连宽限截止（2s 内断连不亮横幅不 toast） */
        fastRetryUntil: 0,                  /* M2.11.4：回前台快梯重连窗口截止（15s 内 3s 一试） */
        /* 2026-11-19 板端中继（局域网直连）：云端连不上时先试一次家里板子，
         * 成功就一直用；失败则回原降级路径。
         * 2026-12-05 批201：包内已不再内置任何证书（隐私红线）——自签中继
         * 在本包上会被系统拒连，此回落路径对自签板端同样不生效。 */
        lanUrl: '', onLan: false, lanTried: false
    };
    /* M2.7①（三端同批纪律，AGENTS.md 版本治理立宪）：register 帧必带
     * protocol_version；不匹配服务器回 PROTOCOL_MISMATCH 错误帧——本端显式
     * 人话提示「版本不兼容，请升级电脑端/手机端」，绝不静默失联。
     * 同批递增方：_dev/relay/server.py PROTOCOL_VERSION / tunnel_client.py。 */
    var PROTOCOL_VERSION = 1;
    (function readRelayConfig() {
        /* 新键 xj3_relay_url / xj3_relay_on（'1'开）；迁移纪律：无旧键不迁移。 */
        try {
            RELAY.on = localStorage.getItem('xj3_relay_on') === '1';
            RELAY.url = (localStorage.getItem('xj3_relay_url') || '').trim();
            RELAY.deviceId = localStorage.getItem('xj3_relay_device') || '';
            RELAY.accountId = localStorage.getItem('xj3_relay_account') || 'xiaoju';
            /* 2026-11-19：板端中继地址（家里局域网直连）。缺省=板子固定内网地址。 */
            RELAY.lanUrl = (localStorage.getItem('xj3_relay_lan_url') || '').trim();
            if (!RELAY.url) { RELAY.on = false; }
            RELAY.state = RELAY.on ? 'init' : 'off';
        } catch (e) { RELAY.on = false; RELAY.state = 'off'; }
    })();

    function relayToken() {
        /* 接入令牌：XJ3RelayToken 注入优先，复用配置键 xj3_relay_token 兜底。 */
        try {
            if (typeof window.XJ3RelayToken === 'string' && window.XJ3RelayToken) {
                return window.XJ3RelayToken;
            }
            return localStorage.getItem('xj3_relay_token') || '';
        } catch (e) { return ''; }
    }
    function relayTtl() {
        /* S1-1 TTL：短时凭证（配对签发时存入）。过期/缺失返回 null——
         * register 不带 ttl 字段=服务器走长期 token 原路径（零破坏）。 */
        try {
            var tok = localStorage.getItem('xj3_relay_ttl_token');
            var exp = parseInt(localStorage.getItem('xj3_relay_ttl_exp') || '0', 10);
            if (tok && exp && exp > Math.floor(Date.now() / 1000)) {
                return { token: tok, exp: exp };
            }
        } catch (e) {}
        return null;
    }
    function relayUsable() { return !!(RELAY.on && RELAY.state === 'up' && RELAY.ws); }

    /* M2.8 急修③：主机验证——relayUsable（WS 连上+wave_ack）≠PC 隧道真通。
     * 中继状态升 'up' 时发一次 tunnelFetch /api/health：200→hostVerified=true
     * （状态行才说"已连接"）；非 200/超时→hostVerified=false（"等待主机验证"）。
     * 30s 周期重验（PC 隧道可能中途下线/恢复），状态面板渲染即时刷新。 */
    function relayVerifyHost() {
        if (!relayUsable()) { RELAY.hostVerified = false; return; }
        tunnelFetch('/api/health', { method: 'GET' }).then(function (r) {
            RELAY.hostVerified = !!(r && r.ok);
        }).catch(function () {
            RELAY.hostVerified = false;
        });
    }

    function relayBanner(text) {
        /* 独立降级横幅（#mRelayBanner，mobile.html 静态节点）：与连接横幅
         * 分工——连接横幅管主机可达性，本横幅只管中继隧道状态。 */
        try {
            var el = document.getElementById('mRelayBanner');
            if (!el) { return; }
            var span = el.querySelector('span');
            if (!text) { el.hidden = true; return; }
            if (span) { span.textContent = text; }
            el.hidden = false;
        } catch (e) { /* 横幅失败绝不影响主流程 */ }
    }

    /* ---- b64 工具（标准字母表=atob/btoa 口径，与 PC 端 Python base64 互通；
     * sodium.to_base64 默认变体非标准填充，禁用） ---- */
    var B64A = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
    function u8ToB64(u8) {
        var out = '', i;
        for (i = 0; i + 2 < u8.length; i += 3) {
            var n = (u8[i] << 16) | (u8[i + 1] << 8) | u8[i + 2];
            out += B64A[(n >> 18) & 63] + B64A[(n >> 12) & 63] + B64A[(n >> 6) & 63] + B64A[n & 63];
        }
        var rem = u8.length - i;
        if (rem === 1) { var n1 = u8[i] << 16; out += B64A[(n1 >> 18) & 63] + B64A[(n1 >> 12) & 63] + '=='; }
        else if (rem === 2) { var n2 = (u8[i] << 16) | (u8[i + 1] << 8); out += B64A[(n2 >> 18) & 63] + B64A[(n2 >> 12) & 63] + B64A[(n2 >> 6) & 63] + '='; }
        return out;
    }
    function b64ToU8(s) {
        var bin = atob(s), u = new Uint8Array(bin.length);
        for (var i = 0; i < bin.length; i++) { u[i] = bin.charCodeAt(i); }
        return u;
    }

    /* ---- 身份密钥（X25519，localStorage 持久=重启不换身份，fingerprint 稳定） ---- */
    function loadOrCreateIdentity() {
        var sodium = window.sodium;
        var doc = null;
        try { doc = JSON.parse(localStorage.getItem('xj3_relay_identity') || 'null'); }
        catch (e) { doc = null; }
        if (doc && doc.sk && doc.pk) {
            /* 本构建（0.8.4）无 crypto_box_keypair_from_secretkey 符号（符号面
             * 实测）——pk/sk 成对由本端生成并存储，装载时仅做 32B 长度校验；
             * 损坏即弃并重生成身份（M1 crypto.py 同语义）。 */
            var sk = b64ToU8(doc.sk), pk = b64ToU8(doc.pk);
            if (sk.length === 32 && pk.length === 32) {
                return { publicKey: pk, privateKey: sk };
            }
        }
        var kp = sodium.crypto_box_keypair();
        try {
            localStorage.setItem('xj3_relay_identity', JSON.stringify({
                pk: u8ToB64(kp.publicKey), sk: u8ToB64(kp.privateKey),
                created_at: new Date().toISOString()
            }));
        } catch (e) { /* 隐私模式：本会话临时身份（重启换身份可接受） */ }
        return kp;
    }
    function fingerprintOf(pk) {
        /* fingerprint=sha256(pk) 前 8 hex（对齐 crypto.py:76）；http 环境
         * crypto.subtle 缺席时以 'n/a' 诚实示明，绝不装假值。
         * 恒返回 Promise（调用方 .then 链式，非 Promise 会 TypeError）。 */
        if (!(window.crypto && window.crypto.subtle && window.crypto.subtle.digest)) {
            return Promise.resolve('n/a');
        }
        return window.crypto.subtle.digest('SHA-256', pk).then(function (h) {
            var hex = '', arr = new Uint8Array(h);
            for (var i = 0; i < 4; i++) { hex += ('0' + arr[i].toString(16)).slice(-2); }
            return hex;
        }).catch(function () { return 'n/a'; });
    }

    /* ---- WS 帧收发 ---- */
    function wsSend(frame) {
        try {
            if (RELAY.ws && RELAY.ws.readyState === 1) { RELAY.ws.send(JSON.stringify(frame)); }
        } catch (e) { RELAY.lastErr = 'send: ' + e.message; }
    }
    function tunnelSendPlain(obj) {
        /* 明文对象 → JSON → UTF-8 → ≤16KB 分片 → 每片独立加密(nonce24||ct)
         * → relay_data 逐片投递（对齐 client_mock send_relay）。 */
        var sodium = window.sodium;
        var bytes = new TextEncoder().encode(JSON.stringify(obj));
        var FRAG = 16 * 1024, frags = [], i;
        for (i = 0; i < bytes.length; i += FRAG) { frags.push(bytes.subarray(i, i + FRAG)); }
        if (!frags.length) { frags.push(new Uint8Array(0)); }
        var mid = 'ph-' + (++RELAY.midSeq) + '-' + Date.now();
        for (var seq = 0; seq < frags.length; seq++) {
            var nonce = sodium.randombytes_buf(24);
            var ct = sodium.crypto_aead_xchacha20poly1305_ietf_encrypt(
                frags[seq], null, null, nonce, RELAY.sessionKey);
            var frame = new Uint8Array(24 + ct.length);
            frame.set(nonce, 0); frame.set(ct, 24);
            wsSend({ type: 'relay_data', to: RELAY.peerId, data: u8ToB64(frame),
                     seq: seq, final: seq === frags.length - 1, mid: mid });
        }
        return mid;
    }

    function relayOnFrame(frame) {
        var t = frame.type;
        if (t === 'ping') { wsSend({ type: 'pong', ts: frame.ts || Date.now() / 1000 }); return; }
        if (t === 'pong') { RELAY.lastPongAt = Date.now(); return; }   /* M2.7③：30s 主动 ping 的应答（活性佐证） */
        if (t === 'register_ack') {
            var peer = null;
            try { peer = localStorage.getItem('xj3_relay_peer') || ''; } catch (e) { peer = ''; }
            if (!peer) {
                var others = frame.devices_online || [];
                for (var i = 0; i < others.length; i++) {
                    if (others[i] && others[i].device_type === 'PC' && others[i].device_id !== RELAY.deviceId) {
                        peer = others[i].device_id; break;
                    }
                }
            }
            if (peer) { relayWaveTo(peer); }
            else {
                /* 中继可达但 PC 不在线：等 presence 上线事件再招手——不是
                 * 降级态（ws 活着，degraded=false，横幅文案=等待而非不可达）。 */
                relaySetState('down');
                relayBanner('中继已连接，正在等待电脑上线并下发密钥…');
            }
            return;
        }
        if (t === 'presence' && frame.event === 'online' && frame.device_type === 'PC') {
            relayWaveTo(frame.device_id);
            return;
        }
        if (t === 'signal') {
            var st = frame.signal_type, payload = frame.payload || {};
            if (st === 'wave_ack' && frame.from) {
                /* 发起方收到招手应答：生成会话密钥并 SealedBox 封装投递
                 * （key_delivery 先于首条密文——WS 有序，client_mock 同款）。 */
                var sodium = window.sodium;
                try { RELAY.peerPk = b64ToU8(payload.pk || ''); }
                catch (e) { RELAY.peerPk = new Uint8Array(0); }
                if (!RELAY.peerPk || RELAY.peerPk.length !== 32) {
                    RELAY.lastErr = 'wave_ack 公钥非法'; relayDegrade('中继握手失败（对端公钥非法）'); return;
                }
                RELAY.peerId = frame.from;
                RELAY.sessionKey = sodium.randombytes_buf(32);
                /* M2.11.12 泄漏根治批：新会话密钥=旧会话的分片/请求全部作废
                 * （旧密文在新 key 下必然解密失败，slot 永不可能完成=慢泄漏）。
                 * 握手成功即清场 reasm/pending，僵尸态零滞留。 */
                RELAY.reasm = {};
                var sealed = sodium.crypto_box_seal(RELAY.sessionKey, RELAY.peerPk);
                wsSend({ type: 'signal', to: RELAY.peerId, signal_type: 'key_delivery',
                         payload: { kem: u8ToB64(sealed), fp: RELAY.fp } });
                relaySetState('up'); RELAY.degraded = false; RELAY.decryptFails = 0;
                RELAY.reconnectFails = 0; RELAY.degradeMsg = '';   /* M2.11：成功复位 */
                hideBootLoader();   /* M2.10.9：隧道握手完成=加载态退场 */
                if (keepAliveWanted()) { nativeKeepAlive(true); }   /* M2.11：FGS 开关驱动（默认关） */
                RELAY.hostVerified = false;   /* M2.8③：先标未验证，探活过才升 */
                relayBanner('');
                toast('中继隧道已建立（端到端加密）');
                relayVerifyHost();            /* M2.8③：立即探 PC 主机真通性 */
                linkCheck();          /* 隧道就绪立即探活（升 l2 全面板） */
                loadHistory();        /* 隧道就绪补拉历史（硬前置③：历史必经隧道） */
                flushDrafts();        /* 隧道恢复=网络恢复，补发草稿箱 */
                pairGateCloseOnRelayUp();   /* M2.1 L2：门内配好中继即自动关门进主界面 */
            }
            return;
        }
        if (t === 'relay_data') {
            relayHandleData(frame);
            return;
        }
        if (t === 'error') {
            if (frame.code === 'PROTOCOL_MISMATCH') {
                /* M2.7①：版本不兼容=显式人话+停重连（对齐 PC tunnel_client
                 * stop 语义——升级前重连无意义），横幅/状态双落点，绝不静默。 */
                RELAY.protoMismatch = true;
                nativeKeepAlive(false);   /* M2.11：确定性失败=保活退役 */
                RELAY.lastErr = '协议不匹配: ' + (frame.message || '');
                relaySetState('down');
                try {
                    if (RELAY.ws) { RELAY.ws.onclose = null; RELAY.ws.onerror = null; RELAY.ws.close(); }
                } catch (e) { /* 关闭失败忽略 */ }
                RELAY.ws = null;
                clearTimeout(RELAY.retryTimer);
                relayBanner('版本不兼容，请升级电脑端/手机端（升级后自动恢复）');
                toast('版本不兼容，请升级电脑端/手机端', true);
                updateBannerText();
                return;
            }
            RELAY.lastErr = '服务器: ' + (frame.code || '') + ' ' + (frame.message || '');
            relayDegrade('中继拒绝接入（' + (frame.code === 'AUTH_FAILED' ? '令牌不匹配，检查 xj3_relay_token' : (frame.code || '错误')) + '）');
            return;
        }
        if (t === 'delivery_failed') { RELAY.lastErr = '投递失败(对端离线?)'; return; }
    }

    function relayWaveTo(peer) {
        if (RELAY.state === 'up') { return; }
        RELAY.peerId = peer;
        relaySetState('connecting');
        relayBanner('中继已连接，正在与电脑端握手…');
        wsSend({ type: 'signal', to: peer, signal_type: 'wave',
                 payload: { pk: u8ToB64(RELAY.identityPk), fp: RELAY.fp,
                            hello: RELAY.deviceId + ' 请求加密会话' } });
        /* M2.10.5 队长令：wave_ack 5 秒无回应→显示"等待电脑上线"+持续重试
         * （原 20s×3 轮后静默——PC 隧道下线时手机无声死掉=配对门反复弹） */
        clearTimeout(RELAY.waveTimer);
        RELAY.waveTimer = setTimeout(function () {
            if (RELAY.on && RELAY.state !== 'up' && RELAY.ws) {
                relayBanner('正在等待电脑下发密钥…（电脑端小橘需保持运行）');
                relayWaveTo(peer);   /* 持续重招，不限次数 */
            }
        }, 5000);
    }

    function relayHandleData(frame) {
        var sodium = window.sodium;
        if (!RELAY.sessionKey) { return; }             /* 密文先于密钥=协议乱序，弃 */
        if (frame.from !== RELAY.peerId) { return; }   /* 只收对端 */
        var bytes;
        try { bytes = b64ToU8(frame.data || ''); } catch (e) { return; }
        if (bytes.length < 24 + 16) { return; }
        var pt;
        try {
            pt = sodium.crypto_aead_xchacha20poly1305_ietf_decrypt(
                null, bytes.subarray(24), null, bytes.subarray(0, 24), RELAY.sessionKey);
        } catch (e) {
            RELAY.decryptFails += 1;
            RELAY.lastErr = '帧解密失败x' + RELAY.decryptFails;
            if (RELAY.decryptFails >= 5) { relayDegrade('中继解密连续失败，已回退直连'); }
            return;
        }
        /* 重组（Reassembler 语义对齐 framing.py:30：按 mid 收片、乱序容忍、
         * 集齐恰返回一次；final 已到仍不齐=corrupt 报废该 mid）。 */
        var mid = frame.mid || 'default', seq = frame.seq | 0, final = !!frame.final;
        var slot = RELAY.reasm[mid];
        if (!slot) { slot = RELAY.reasm[mid] = { parts: {}, finalSeq: null }; }
        if (slot.parts.hasOwnProperty(seq)) { return; }       /* duplicate */
        slot.parts[seq] = pt;
        if (final) { slot.finalSeq = seq; }
        var fs = slot.finalSeq;
        if (fs === null) { return; }
        var complete = true;
        for (var s = 0; s <= fs; s++) { if (!slot.parts.hasOwnProperty(s)) { complete = false; break; } }
        if (!complete) {
            if (Object.keys(slot.parts).length > fs + 1) { delete RELAY.reasm[mid]; }  /* corrupt */
            return;
        }
        var total = 0;
        for (var k = 0; k <= fs; k++) { total += slot.parts[k].length; }
        var assembled = new Uint8Array(total), off = 0;
        for (var k2 = 0; k2 <= fs; k2++) { assembled.set(slot.parts[k2], off); off += slot.parts[k2].length; }
        delete RELAY.reasm[mid];
        var text;
        try { text = new TextDecoder().decode(assembled); }
        catch (e) { return; }
        var msg;
        try { msg = JSON.parse(text); } catch (e) { return; }
        if (msg && msg.op === 'http_resp' && msg.id && RELAY.pending[msg.id]) {
            var slotReq = RELAY.pending[msg.id];
            if (msg.stream && slotReq.binary) {
                /* 批204（阶段二·电脑→手机）：文件下载槽位——二进制逐片收集，
                 * 不进文本流路径（tunnelStreamResponse 是给 SSE 文本用的） */
                relayFileChunk(slotReq, msg);
                return;
            }
            if (msg.stream) {
                /* 流式帧序列（2026-11-01 思维链逐字直出修复：PC 桥逐块回投） */
                var chunkBytes = new Uint8Array(0);
                try { chunkBytes = msg.chunk_b64 ? b64ToU8(msg.chunk_b64) : new Uint8Array(0); }
                catch (e) { chunkBytes = new Uint8Array(0); }
                clearTimeout(slotReq.timer);
                /* 空闲看门狗：每 chunk 到达即重置 190s（对齐 PC 流式桥顶档）
                 * M2.11.12 泄漏根治批：超时必须置 streamDone+truncated——
                 * 旧版只 close 不置位：①text() 的 80ms 轮询永不清除、Promise
                 * 永不 resolve（定时器+闭包泄漏）；②reader 正常 done 让上层
                 * 记"发送成功"（半截回复被当补发成功出队=消息丢失）。 */
                slotReq.timer = setTimeout(function () {
                    if (slotReq.streamCtl) { try { slotReq.streamCtl.error(new Error('流超时中断')); } catch (e2) {} }
                    slotReq.streamDone = true;
                    slotReq.truncated = true;
                    delete RELAY.pending[msg.id];
                }, 190000);
                if (!slotReq.streamStarted) {
                    slotReq.streamStarted = true;
                    slotReq.textParts = [];
                    slotReq.resolve(tunnelStreamResponse(msg, slotReq));
                }
                if (msg.final) {
                    clearTimeout(slotReq.timer);
                    try { slotReq.streamCtl.close(); } catch (e3) {}
                    slotReq.streamDone = true;
                    delete RELAY.pending[msg.id];
                } else if (chunkBytes.length) {
                    slotReq.textParts.push(chunkBytes);
                    try { slotReq.streamCtl.enqueue(chunkBytes); } catch (e4) {}
                }
            } else {
                if (slotReq.binary) {
                    /* 批204：桥接兜底单帧（status=0 连接失败；status=200 旧式整包） */
                    delete RELAY.pending[msg.id];
                    clearTimeout(slotReq.timer);
                    if (msg.status === 200) {
                        try { slotReq.resolve(b64ToU8(msg.body_b64 || '')); }
                        catch (e6) { slotReq.reject(new Error('下载内容解码失败')); }
                    } else {
                        var rawTxt = '';
                        try { rawTxt = new TextDecoder().decode(b64ToU8(msg.body_b64 || '')); }
                        catch (e5) { /* 解不出就报原文空 */ }
                        var human2 = rawTxt;
                        try { var j2 = JSON.parse(rawTxt); if (j2 && j2.error) { human2 = j2.error; } }
                        catch (e7) { /* 非 JSON 原文直出 */ }
                        slotReq.reject(new Error(human2 || ('下载失败（HTTP ' + msg.status + '）')));
                    }
                    return;
                }
                /* 旧式单帧（错误响应/非流式 PC 端兼容） */
                delete RELAY.pending[msg.id];
                clearTimeout(slotReq.timer);
                /* M2.10.3：旧式单帧也要包装成 Response（之前靠外层 .then(tunnelResponse)
                 * 做的，现在外层已去掉，必须在这里包装——否则 r.json() 不存在） */
                slotReq.resolve(tunnelResponse(msg));
            }
        }
    }

    /* ---- op:http 请求（tunnelFetch 核心） ----
     * M2.10.2 队长令：64 秒 Pending 死等根治——三刀：
     * ① 发送前置检查：隧道发不了（无 WS/无密钥）→ 立即 reject，不等 10s
     * ② 分级超时：探活 3s / 普通请求 5s（原 10s 太长导致 6 轮×10s=60s+ 连锁挂起）
     * ③ 超时立刻清 pending+abort，不留僵尸 */
    function tunnelFetch(path, init) {
        var id = 'r' + (++RELAY.opSeq) + '-' + Date.now();
        var method = ((init && init.method) || 'GET').toUpperCase();
        if (method !== 'GET' && method !== 'POST') {
            return Promise.reject(new Error('中继隧道只支持 GET/POST：' + method));
        }
        var bodyB64 = '';
        if (init && typeof init.body === 'string') {
            bodyB64 = u8ToB64(new TextEncoder().encode(init.body));
        } else if (init && init.body != null) {
            return relayDirectFetch(path, init);
        }
        /* ① 发送前置检查：隧道发不了就立刻失败（不等超时） */
        if (!RELAY.ws || RELAY.ws.readyState !== 1 || !RELAY.sessionKey) {
            return Promise.reject(new Error('隧道未就绪（ws=' + (RELAY.ws ? 'open' : 'null')
                + ' key=' + (RELAY.sessionKey ? 'yes' : 'no') + '）：' + path));
        }
        /* ② 分级超时：探活 3s，普通 5s；调用方可用 init._xj3TimeoutMs 覆盖
         * （批T9：待办 147 条/295KB 经中继加密分片回投，5s 在弱网/重启重连窗口易超时 → 15s） */
        var isProbe = path.indexOf('/api/health') >= 0;
        var timeoutMs = (init && init._xj3TimeoutMs) || (isProbe ? 3000 : 5000);
        return new Promise(function (resolve, reject) {
            RELAY.pending[id] = {
                resolve: resolve,
                timer: setTimeout(function () {
                    delete RELAY.pending[id];
                    reject(new Error('中继请求超时(' + (timeoutMs / 1000) + 's)：' + path));
                }, timeoutMs)
            };
            try {
                /* M4：op:http 契约不含 headers（tunnel_client.dispatch_plain_payload
                 * 忽略多余键，桥接只读 extra_headers），隧道帧一律不带头。
                 * relay 身份主通道 = WS register 三字段 → 云端盖章 → PC 桥接签名；
                 * LAN 直连四头由 withIdentityHeaders 注入 native fetch（预留增强）。 */
                tunnelSendPlain({ op: 'http', id: id, method: method, path: path, body_b64: bodyB64 });
            } catch (e) {
                clearTimeout(RELAY.pending[id].timer);
                delete RELAY.pending[id];
                reject(new Error('隧道发送异常：' + e.message));
            }
        });
    }
    function relayDirectFetch(path, init) {
        var url = (BASE || '') + path;
        return window.__xj3NativeFetch(url, init);
    }
    function tunnelStreamResponse(firstFrame, slotReq) {
        /* 流式 Response 替身（2026-11-01）：body.getReader() 返回真 ReadableStream
         * ——chunk 帧到达即 enqueue，chatStream 的 reader 逐块拿到，思维链恢复
         * 逐字直出。text()/json() 聚合全文（流关闭后可读，兼容非 reader 消费者）。 */
        var status = firstFrame.status;
        var ctl = null;
        var stream = new ReadableStream({
            start: function (controller) { ctl = controller; slotReq.streamCtl = ctl; }
        });
        return {
            ok: status >= 200 && status < 300,
            status: status,
            url: '(relay-tunnel)stream/' + (firstFrame.id || ''),
            text: function () {
                return new Promise(function (resolve) {
                    var wait = setInterval(function () {
                        if (slotReq.streamDone) {
                            clearInterval(wait);
                            var all = slotReq.textParts || [];
                            var n = 0, i;
                            for (i = 0; i < all.length; i++) { n += all[i].length; }
                            var merged = new Uint8Array(n), off = 0;
                            for (i = 0; i < all.length; i++) { merged.set(all[i], off); off += all[i].length; }
                            resolve(new TextDecoder().decode(merged));
                        }
                    }, 80);
                });
            },
            json: function () {
                return this.text().then(function (t) { return JSON.parse(t); });
            },
            body: { getReader: function () { return stream.getReader(); } }
        };
    }
    function tunnelResponse(msg) {
        var bytes = new Uint8Array(0);
        try { bytes = msg.body_b64 ? b64ToU8(msg.body_b64) : new Uint8Array(0); }
        catch (e) { bytes = new Uint8Array(0); }
        var text = new TextDecoder().decode(bytes);
        return {
            ok: msg.status >= 200 && msg.status < 300,
            status: msg.status,
            url: '(relay-tunnel)http_resp/' + (msg.id || ''),
            text: function () { return Promise.resolve(text); },
            json: function () {
                try { return Promise.resolve(JSON.parse(text)); }
                catch (e) { return Promise.reject(e); }
            },
            body: {
                getReader: function () {
                    var done = false;
                    return { read: function () {
                        if (done) { return Promise.resolve({ done: true }); }
                        done = true;
                        return Promise.resolve({ done: false, value: bytes });
                    } };
                }
            }
        };
    }

    /* ---- M4 身份请求头（统一组装处：installTransportFetch + tunnelFetch 共用） ----
     * 三件齐全且未过期才返回四个 X-XJ3-Identity-* 头；否则返回空对象——
     * 调用方据此「一个头都不带」，旧版零破坏、访客零报错。 */
    function identityHeaders() {
        var cred = identityCred();
        if (!cred) { return {}; }
        return {
            'X-XJ3-Identity-Id': cred.id,
            'X-XJ3-Identity-Sig': cred.sig,
            'X-XJ3-Identity-Exp': String(cred.exp),
            'X-XJ3-Identity-Device': identityDevice()
        };
    }
    function withIdentityHeaders(init) {
        /* 把身份头合并进 init.headers（不改调用方原对象）；无凭证=原样返回。
         * 兼容普通对象/数组/Headers 三种 init.headers 形态，桩环境兜底空对象。 */
        var idh = identityHeaders();
        if (!Object.keys(idh).length) { return init; }
        var base = (init && init.headers) || {};
        var h = {};
        try {
            if (Array.isArray(base)) {
                base.forEach(function (p) { if (p && p.length >= 2) { h[p[0]] = p[1]; } });
            } else if (base && typeof base.forEach === 'function') {
                base.forEach(function (v, k) { h[k] = v; });
            } else {
                Object.keys(base).forEach(function (k) { h[k] = base[k]; });
            }
        } catch (e) { h = {}; }
        Object.keys(idh).forEach(function (k) { h[k] = idh[k]; });
        var out = {};
        Object.keys(init || {}).forEach(function (k) { if (k !== 'headers') { out[k] = init[k]; } });
        out.headers = h;
        return out;
    }

    /* ---- transportFetch：开关开=替代 fetch 的运输层（硬前置③统一入口） ----
     * 安装即全局接管 window.fetch（native 实现存 __xj3NativeFetch 供降级直连）；
     * 只路由 /api/ 路径（相对 / BASE 前缀 / 本页同源绝对），其余（配对候选
     * 探活等外源 URL）一律原样直连——绝不偷跑外网流量进隧道。 */
    function installTransportFetch() {
        if (window.__xj3NativeFetch) { return; }   /* 幂等（重复执行保护） */
        /* native 取向：window.fetch 优先；桩环境/非浏览器宿主 window 与
         * globalThis 可能是两个对象，兜底 globalThis.fetch（真机两者同一）。
         * 双双缺席则不接管（无 fetch 可包=直连本来就不存在）。 */
        var nativeFetch = (typeof window.fetch === 'function') ? window.fetch.bind(window)
            : ((typeof globalThis !== 'undefined' && typeof globalThis.fetch === 'function')
                ? globalThis.fetch.bind(globalThis) : null);
        if (!nativeFetch) { return; }
        window.__xj3NativeFetch = nativeFetch;
        window.fetch = function (input, init) {
            try {
                var url = (typeof input === 'string') ? input
                    : (input && input.url) || String(input);
                var path = apiPathOf(url);
                if (path === null) { return nativeFetch(input, init); }
                /* M4：所有 /api/ 请求统一注入身份头（直连/隧道两路共用同一组装处；
                 * 三件不齐/过期=一个头都不带，旧行为不变）。 */
                init = withIdentityHeaders(init);
                if (!RELAY.on) { return nativeFetch(input, init); }
                /* M2.10.3 队长令：去掉 .then(tunnelResponse) 二次包装——
                 * 流式 Response 已有 json()/text()，再过 tunnelResponse 会读
                 * 不存在的 body_b64 → 空数据 → json 解析空串 → catch 吞 → 白屏。
                 * tunnelFetch 自己返回完整 Response（流式或单帧均已包装好）。 */
                return tunnelFetch(path, init);
            } catch (e) {
                return Promise.reject(e);
            }
        };
    }
    function apiPathOf(url) {
        var s = String(url || '');
        if (s.indexOf('/api/') === 0) { return s; }
        if (BASE && s.indexOf(BASE + '/') === 0) { return s.slice(BASE.length); }
        try {
            var origin = window.location && window.location.origin;
            if (origin && s.indexOf(origin + '/api/') === 0) { return s.slice(origin.length); }
        } catch (e) { /* 无 origin 桩环境 */ }
        return null;
    }

    /* ---- 连接生命周期 ---- */
    /* M2.11 前台服务保活桥（2026-11-02 真机三连案根治）：隧道 up=挂常驻通知
     * （安卓硬性规定，拒绝权限则通知隐藏服务仍活）；中继降级/关闭=彻底释放。
     * 浏览器/旧包无此插件=守卫静默跳过。原生件=KeepAliveService（dataSync 型）。 */
    function nativeKeepAlive(on) {
        try {
            var ka = window.Capacitor && window.Capacitor.Plugins
                && window.Capacitor.Plugins.KeepAlive;
            if (!ka) { return false; }
            if (on) { ka.start({}); } else { ka.stop({}); }
            return true;
        } catch (e) { console.warn('[keepAlive] 原生桥调用失败（不影响连接）', e); return false; }
    }
    /* M2.11 高级层开关（队长拍板 2026-11-02）：默认关（'0'/缺省）——v1.2.1.3
     * 的"隧道 up 自动挂通知"收回为开关驱动；真机耗电数据回填后再议默认值。 */
    function keepAliveWanted() {
        try { return localStorage.getItem('xj3_keepalive') === '1'; } catch (e) { return false; }
    }

    function relayDegrade(text) {
        if (!RELAY.on) { return; }
        relaySetState('down');
        RELAY.degraded = true;
        RELAY.reconnectFails += 1;   /* M2.11：连续失败计数（3 次才放门） */
        nativeKeepAlive(false);   /* 中继确定性失败=保活退役 */
        /* M2.11 队长令（双横幅案）：降级文案只进 updateBannerText 单一声源——
         * 不再 relayBanner 叠加第二条；且无局域网基址时不得喊"回退直连"
         * （没东西可回退），改温和的"正在重连"。 */
        RELAY.degradeMsg = text || (BASE
            ? '中继暂不可达：后台自动重连（第 ' + RELAY.reconnectFails + ' 次）'
            : '正在重连电脑（第 ' + RELAY.reconnectFails + ' 次，后台自动恢复）');
        if (RELAY.reconnectFails === 1 && !inGrace()) { toast(RELAY.degradeMsg); }   /* M2.11.2：宽限期内不 toast（每回合最多一次） */
        updateBannerText();
        linkCheck();
        scheduleRelayRetry();
    }
    function scheduleRelayRetry() {
        clearTimeout(RELAY.retryTimer);
        if (!RELAY.on) { return; }
        if (RELAY.protoMismatch) { return; }   /* M2.7①：版本不匹配停重连（升级前无意义） */
        /* M2.11.4（黄条半分钟案）：回前台后 15s 快梯窗口内 3s 一试——恢复期
         * 重连从半分钟压到秒级；窗口外维持 30s 常规周期（省电）。 */
        var fast = Date.now() < (RELAY.fastRetryUntil || 0);
        RELAY.retryTimer = setTimeout(relayConnect, fast ? 3000 : 30000);
    }

    /* ---- M2.7③ V4 分型心跳（队长 16:45 拍板）：手机 30s 主动 ping ----
     * 服务端 Phone 型 pong 超时放宽 90s（PC 15s 一刀切会误判省电策略下的
     * 手机掉线）；本端 30s 一 ping 主动保活（任何入站帧也刷新活性）。 */
    var PHONE_PING_MS = 30000;
    var phonePingTimer = null;
    function startPhonePing() {
        if (phonePingTimer) { return; }        /* 幂等：单实例 interval 贯穿页面生命周期 */
        phonePingTimer = setInterval(function () {
            if (RELAY.ws && RELAY.ws.readyState === 1) {
                wsSend({ type: 'ping', ts: Date.now() / 1000 });
            }
            relayVerifyHost();   /* M2.8③：每 30s 复验主机真通性（PC 可中途下线） */
        }, PHONE_PING_MS);
    }
    function phonePingNow() {                  /* 验收/调试钩子：立即发一次 ping */
        if (RELAY.ws && RELAY.ws.readyState === 1) {
            wsSend({ type: 'ping', ts: Date.now() / 1000 });
            return true;
        }
        return false;
    }
    function relayConnect() {
        if (!RELAY.on || !RELAY.sodiumOk) { return; }
        clearTimeout(RELAY.retryTimer);
        try { if (RELAY.ws) { RELAY.ws.onclose = null; RELAY.ws.onerror = null; RELAY.ws.close(); } }
        catch (e) { /* 旧连接清场失败忽略 */ }
        RELAY.ws = null;
        relaySetState('connecting');
        /* M2.10 队长令：2s 超时强刷——WS 建立后 2 秒内没收到 wave_ack/
         * key_delivery → 强行发一次探活+拉历史，不许傻等状态机。 */
        clearTimeout(RELAY.forceProbeTimer);
        RELAY.forceProbeTimer = setTimeout(function () {
            if (RELAY.on && RELAY.state !== 'up') {
                console.log('[relay] 2s 超时强刷：state=' + RELAY.state + '，强行探活+拉历史');
                linkCheck();
                loadHistory();
            }
        }, 2000);
        if (bridgeEnabled() && !BRIDGE.loopBase) {
            /* 批204c③：桥异步启动中——等它就绪（2.5s 兜底超时）再决定走桥
             * 还是直连；超时直连并如实报错（不静默）。旧版不等=首连必走
             * 直连被自签拒 → fails++ → 桥被关死（CDP 实锤）。 */
            var waited = false;
            var bridgeTimeout = setTimeout(function () {
                if (waited) { return; }
                waited = true;
                RELAY.lastErr = '桥启动超时，本次走直连';
                rcOpenSocket(null);
            }, 2500);
            bridgeEnsure().then(function (loopBase) {
                if (waited || !RELAY.on) { return; }
                waited = true;
                clearTimeout(bridgeTimeout);
                rcOpenSocket(loopBase);
            });
            return;
        }
        rcOpenSocket(bridgeEnabled() ? BRIDGE.loopBase : null);
    }
    function rcOpenSocket(bridgeLoop) {
        var wsUrl = normalizeWsUrl(bridgeLoop || (RELAY.onLan && RELAY.lanUrl ? RELAY.lanUrl : RELAY.url));
        if (!/\/ws$/.test(wsUrl)) { wsUrl += '/ws'; }   /* server.py 路由=/ws；桥模式＝回环 ws，TLS 在原生层 */
        var ws;
        var opened = false;   /* 2026-11-19：区分"从没连上"与"连上后掉线" */
        try { ws = new WebSocket(wsUrl); }
        catch (e) {
            RELAY.lastErr = 'WebSocket 构造失败: ' + e.message;
            relayDegrade();
            return;
        }
        RELAY.ws = ws;
        var failTimer = setTimeout(function () {
            if (RELAY.state !== 'connecting') { return; }
            /* 批204c：TOFU 等待期保护——首连弹「信任」时原生层最长等 120s，
             * 旧 3s 强杀把弹窗期间的连接掐死且 BRIDGE.fails++（满 3 次直接
             * 关桥回退直连=自签永连不上=永久卡死，真机实锤）。改为：桥开启
             * 时先查原生 trustState——弹窗未决=不掐，转「等待信任」轮询
             * （点完信任同一条 ws 立刻通，无需重连）；其余照旧快速失败。 */
            if (BRIDGE.on && window.Capacitor && window.Capacitor.Plugins
                && window.Capacitor.Plugins.RelayBridge
                && window.Capacitor.Plugins.RelayBridge.trustState) {
                window.Capacitor.Plugins.RelayBridge.trustState({})
                    .then(function (st) {
                        if (st && st.pending) {
                            RELAY.tofuPending = true;
                            renderConnUI();   /* 横幅转「等待点信任」人话 */
                            rcWaitTrust(ws);
                            return;
                        }
                        rcFailOld(ws);
                    })
                    .catch(function () { rcFailOld(ws); });
                return;
            }
            rcFailOld(ws);
        }, 3000);   /* M2.11 队长令：重连超时 3s——连不上快速进主界面后台悄悄重试 */
        function rcFailOld(ws) {
            /* 批204e：只对"自己这条 ws"生效——旧连接的残留定时器不许污染
             * 新连接的失败计数（领养就地重连后旧 failTimer 仍在跑）。 */
            if (RELAY.ws !== ws || RELAY.state !== 'connecting') { return; }
            if (BRIDGE.on) {
                BRIDGE.fails++;
                if (BRIDGE.fails >= 3) {
                    try { localStorage.setItem('xj3_bridge', '0'); } catch (e) { /* 忽略 */ }
                    BRIDGE.on = false;
                    BRIDGE.loopBase = null;
                    RELAY.lastErr = '桥模式异常，已自动回退直连';
                }
            }
            RELAY.lastErr = '连接超时(3s)';
            try { ws.close(); } catch (e) { /* */ }
        }
        function rcWaitTrust(ws) {
            /* 等用户点「信任」（上限 130s=原生 120s+余量）：不杀 ws、不计失败。
               ws 一旦通（onopen）或了结（onclose/onerror 换新）即退出轮询。 */
            var waited = 0;
            var t = setInterval(function () {
                if (RELAY.ws !== ws || ws.readyState === 1) {
                    clearInterval(t);
                    RELAY.tofuPending = false;
                    renderConnUI();
                    return;
                }
                if (waited > 130000) {
                    clearInterval(t);
                    RELAY.tofuPending = false;
                    rcFailOld(ws);
                    return;
                }
                waited += 800;
                window.Capacitor.Plugins.RelayBridge.trustState({})
                    .then(function (st) {
                        if (RELAY.ws !== ws) { clearInterval(t); return; }
                        if (st && !st.pending) {
                            clearInterval(t);
                            RELAY.tofuPending = false;
                            renderConnUI();
                            if (st.known) {
                                /* 信任已保存：同一条 ws 马上就通（插件在原 socket
                                 * 上完成握手）；3s 兜底——万一这条 socket 已废，
                                 * 原地立即重连，不等 30s 退避。 */
                                setTimeout(function () {
                                    if (RELAY.ws === ws && ws.readyState !== 1
                                        && RELAY.state === 'connecting') {
                                        try { ws.close(); } catch (e) { /* */ }
                                        relayConnect();
                                    }
                                }, 3000);
                            } else {
                                rcFailOld(ws);   /* 用户点了取消：按旧失败路径走 */
                            }
                        }
                    })
                    .catch(function () { /* 查询失败继续等下一轮 */ });
            }, 800);
        }
        ws.onopen = function () {
            clearTimeout(failTimer);
            RELAY.tofuPending = false;   /* 批204c：连上了=信任已过，清等待态 */
            renderConnUI();
            /* 批204e②：真连接已通——关掉 TOFU 预热探针（避免闲置占连接槽） */
            try {
                if (window.__xj3TofuProbe && window.__xj3TofuProbe !== ws) {
                    window.__xj3TofuProbe.close();
                }
                window.__xj3TofuProbeClosed = true;
            } catch (e2) { /* 忽略 */ }
            opened = true;
            RELAY.lanTried = false;   /* 连上了=网络可用，下次断线允许再试板子 */
            RELAY.waveRetry = 0;
            var reg = {
                type: 'register', account_id: RELAY.accountId,
                device_id: RELAY.deviceId, device_type: 'Phone',
                token: relayToken(),
                protocol_version: PROTOCOL_VERSION   /* M2.7①：三端同批校验，缺/错=服务器 PROTOCOL_MISMATCH */
            };
            /* S1-1 TTL（2026-11-04 A 口径）：本地有短时凭证且未过期则附带；
             * 服务器优先校验 ttl，缺失/过期 fallback 长期 token（日常使用不掉线）。 */
            var ttl = relayTtl();
            if (ttl) { reg.ttl_token = ttl.token; reg.ttl_exp = ttl.exp; }
            /* M4 身份凭证：仅当本地三件齐全且未过期才追加（服务端已从 frame
             * 拿到 device_id，勿另发 device 字段；PROTOCOL_VERSION 恒 1 不提升） */
            var cred = identityCred();
            if (cred) {
                reg.identity_id = cred.id;
                reg.identity_sig = cred.sig;
                reg.identity_exp = cred.exp;
            }
            wsSend(reg);
            startPhonePing();   /* M2.7③：注册即起 30s 主动 ping 心跳 */
        };
        ws.onmessage = function (ev) {
            RELAY.lastAliveAt = Date.now();   /* 任何入站帧都算活性证据（回前台判死用） */
            try {
                var frame = JSON.parse(ev.data);
                /* 批197（队长令）：任何解析成功的业务帧=连通的最高优先级证据，
                 * 立即关门/清横幅/收 Toast，不等 wave_ack、不等探活、不等历史。 */
                CONN.lastBizAt = Date.now();
                CONN.lastFrameAt = CONN.lastBizAt;
                renderConnUI();
                relayOnFrame(frame);
            }
            catch (e) { RELAY.lastErr = '坏帧: ' + e.message; }
        };
        ws.onclose = function () {
            clearTimeout(failTimer);
            RELAY.tofuPending = false;   /* 批204c：本轮连接已了结，清等待态 */
            renderConnUI();
            if (RELAY.ws === ws) { RELAY.ws = null; }
            if (RELAY.on) {
                RELAY.lastErr = RELAY.lastErr || '连接关闭';
                /* 2026-11-19 板端优先：云端一次都没连上（多半是不在家/云不可达）→
                 * 先试家里板子一次；试过还不行就回原降级路径，行为与旧版一致。 */
                if (!opened && !RELAY.onLan && !RELAY.lanTried && RELAY.lanUrl) {
                    RELAY.lanTried = true;
                    RELAY.onLan = true;
                    console.log('[relay] 云端不可达，改试板端中继 ' + RELAY.lanUrl);
                    relayConnect();
                    return;
                }
                if (RELAY.onLan) { RELAY.onLan = false; }   /* 板子也不通=回云端，交给降级重连 */
                relayDegrade();
            }
        };
        ws.onerror = function () { RELAY.lastErr = 'wss 连接失败（不可达/证书不受信）'; };
    }

    function relayInit() {
        /* 中继总入口：sodium 就绪检查（硬前置①）→ 身份/编号就绪 → 连接。
         * 任一步失败=控件置灰停用提示，绝不抛出绝不白屏。 */
        if (!RELAY.on) { return; }
        /* 批204e②：加载链重排后 sodium 在后台加载（界面先行秒活）——首启
         * 未就绪时等待（300ms×133≈40s 上限），就位即连，不再永久停用中继。 */
        if ((!window.sodium || !window.sodium.ready) && window.__XJ3_BOOT_PENDING_SODIUM) {
            RELAY.sodiumWaits = (RELAY.sodiumWaits || 0) + 1;
            if (RELAY.sodiumWaits <= 133) {
                setTimeout(relayInit, 300);
                return;
            }
        }
        var banned = [];
        if (!window.sodium || !window.sodium.ready) { banned.push('sodium 缺席'); }
        if (typeof window.TextEncoder === 'undefined' || typeof window.TextDecoder === 'undefined') {
            banned.push('TextEncoder 缺席');
        }
        if (typeof window.WebSocket === 'undefined') { banned.push('WebSocket 缺席'); }
        if (banned.length) {
            RELAY.sodiumOk = false;
            RELAY.lastErr = banned.join('+');
            relayBanner('中继初始化失败，已停用');
            toast('中继初始化失败，已停用', true);
            return;
        }
        var settled = false;
        var guard = setTimeout(function () {
            if (!settled) { settled = true; relaySodiumFail('ready 超时(12s)'); }
        }, 12000);
        try {
            window.sodium.ready.then(function () {
                if (settled) { return; }
                settled = true; clearTimeout(guard);
                var s = window.sodium;
                if (!s.crypto_box_keypair || !s.crypto_box_seal ||
                    !s.crypto_aead_xchacha20poly1305_ietf_encrypt ||
                    typeof s.randombytes_buf !== 'function') {
                    relaySodiumFail('符号面不全（sumo 构建损坏）');
                    return;
                }
                RELAY.sodiumOk = true;
                var kp = loadOrCreateIdentity();
                RELAY.identityPk = kp.publicKey;
                if (!RELAY.deviceId) {
                    var rnd = s.randombytes_buf(2);
                    RELAY.deviceId = 'PHONE-' + u8ToB64(rnd).replace(/[^A-Za-z0-9]/g, '').slice(0, 4);
                    try { localStorage.setItem('xj3_relay_device', RELAY.deviceId); } catch (e) { /* */ }
                }
                fingerprintOf(kp.publicKey).then(function (fp) {
                    RELAY.fp = fp;
                    relayConnect();
                }, function () { RELAY.fp = 'n/a'; relayConnect(); });
            }, function (e) {
                if (settled) { return; }
                settled = true; clearTimeout(guard);
                relaySodiumFail('ready 拒绝: ' + ((e && e.message) || e));
            });
        } catch (e) {
            if (!settled) { settled = true; clearTimeout(guard); relaySodiumFail('异常: ' + e.message); }
        }
    }
    function relaySodiumFail(reason) {
        /* 硬前置①红线落点：置灰停用+提示，绝不白屏绝不崩。 */
        RELAY.sodiumOk = false;
        RELAY.lastErr = reason + (window.__xj3SodiumError ? ('（' + window.__xj3SodiumError + '）') : '');
        relayBanner('中继初始化失败，已停用');
        toast('中继初始化失败，已停用', true);
    }

    /* ---- M4 身份凭证（载荷契约 v2 三个可选字段，2026-11-07） ----
     * PC 配对码可带 identity_id / identity_sig / identity_exp（HMAC 凭证，
     * exp=unix 秒）；旧码无这三键 → 不写 localStorage、请求不带任何身份头
     * → PC 判访客，绝不报错、绝不提权、绝不影响连接。所有 localStorage
     * 读写经 try/catch（隐私模式/桩环境抛异常不崩）。 */
    var CREATOR_ID_FALLBACK = 'ID-000001';   /* 与 PC identity_manager.CREATOR_ID 默认值一致：仅关于页离线兜底 */
    function identityCred() {
        /* 三件齐全且 identity_exp 未过期才返回凭证；否则 null=一个头都不带 */
        var id = '', sig = '', exp = 0;
        try {
            id = String(localStorage.getItem('xj3_identity_id') || '').trim();
            sig = String(localStorage.getItem('xj3_identity_sig') || '').trim();
            exp = parseInt(localStorage.getItem('xj3_identity_exp') || '0', 10) || 0;
        } catch (e) { return null; }
        if (!id || !sig || !exp) { return null; }
        if (Math.floor(Date.now() / 1000) >= exp) { return null; }
        return { id: id, sig: sig, exp: exp };
    }
    function identityDevice() {
        try { return RELAY.deviceId || localStorage.getItem('xj3_relay_device') || ''; }
        catch (e) { return RELAY.deviceId || ''; }
    }

    /* ---- M2.2 扫码领养（二维码载荷契约 v1：电脑签发/手机领养，2026-11-01） ----
     * 载荷=JSON 文本：{"v":1,"type":"xj3relay","url":"wss://…","account":
     * "xiaoju","device_id":"PHONE-xxxx","token":"<64hex>","fp":"<指纹>"}。
     * 识别 type=xj3relay 即走中继自动配置（领养 device_id+token 四键）；
     * 既有 xiaoju3://connect 局域网码分支零改动（parsePairingPayload/
     * pairConnect 一行不动，扫码派发层只加本优先分支）。 */
    function parseRelayPayload(text) {
        var s = String(text || '').trim();
        if (!s || s.charAt(0) !== '{') { return null; }   /* 快排非 JSON 整形 */
        var doc = null;
        try { doc = JSON.parse(s); } catch (e) { return null; }
        if (!doc || doc.type !== 'xj3relay') { return null; }
        var url = String(doc.url || '').trim().replace(/\/+$/, '');
        var deviceId = String(doc.device_id || '').trim();
        var token = String(doc.token || '').trim();
        /* 有效性硬校验：非 wss/ws 形态、缺编号/令牌=非中继码（不误吞他码） */
        if (!/^wss?:\/\/.+/.test(url) || !deviceId || !token) { return null; }
        var account = String(doc.account || '').trim();
        /* S1-1 TTL：短时凭证可选携带（旧签发端无此字段=undefined，零破坏） */
        var ttlExp = parseInt(doc.ttl_exp || '0', 10) || 0;
        /* M4 载荷契约 v2：身份凭证三可选字段（旧码无=空值，零破坏） */
        var identityId = String(doc.identity_id || '').trim();
        var identitySig = String(doc.identity_sig || '').trim();
        var identityExp = parseInt(doc.identity_exp || '0', 10) || 0;
        return { v: doc.v || 1, url: url, account: account || 'xiaoju',
                 deviceId: deviceId, token: token, fp: String(doc.fp || ''),
                 ttlToken: String(doc.ttl_token || ''), ttlExp: ttlExp,
                 identityId: identityId, identitySig: identitySig,
                 identityExp: identityExp };
    }
    function adoptRelayPayload(text) {
        /* 领养=写四键（url/device/token/account）+自动开（xj3_relay_on=1）
         * +toast+整体重生（零断层规则：reload 后 relayInit 以领养的
         * device_id/token 起隧道；wave_ack 时 pairGateCloseOnRelayUp 自动
         * 关配对门）。返回 false=不是中继码（上层继续走局域网码分支）。 */
        var p = parseRelayPayload(text);
        if (!p) { return false; }
        try {
            localStorage.setItem('xj3_relay_url', p.url);
            localStorage.setItem('xj3_relay_device', p.deviceId);
            localStorage.setItem('xj3_relay_token', p.token);
            localStorage.setItem('xj3_relay_account', p.account);
            localStorage.setItem('xj3_relay_on', '1');
            /* S1-1 TTL：短时凭证随领养落键（旧码无此段=不写，走长期 token） */
            if (p.ttlToken && p.ttlExp) {
                localStorage.setItem('xj3_relay_ttl_token', p.ttlToken);
                localStorage.setItem('xj3_relay_ttl_exp', String(p.ttlExp));
            }
            /* M4 身份凭证：旧码无这三字段=不写键（PC 判访客，零破坏） */
            if (p.identityId && p.identitySig && p.identityExp) {
                localStorage.setItem('xj3_identity_id', p.identityId);
                localStorage.setItem('xj3_identity_sig', p.identitySig);
                localStorage.setItem('xj3_identity_exp', String(p.identityExp));
            }
        } catch (e) { /* 隐私模式忽略 */ }
        toast('中继已配置，正在连接…');
        /* 批204e：领养成功**不再整页 reload**（真机实锤 2026-12-05：reload 要
         * 重跑 CHAIN 串行加载——libsodium 1.3MB 解析+jsQR+全套初始化，扫完码
         * 到弹「信任」等十几秒，老板原话「黄花菜都凉了」）。就地灌配置+立即
         * 连：①凭证函数（relayToken/relayTtl/identityCred）全部即时读
         * localStorage，无缓存；②首次配对本就未连接，零断层风险（批197
         * 零断层规则针对"已连接热切"，此处不适用）；③桥 loopBase 指向旧
         * 中继必须失效重建（bridgeEnsure 按新 RELAY.url 重新 start）。 */
        RELAY.on = true;
        RELAY.url = p.url;
        RELAY.deviceId = p.deviceId;
        RELAY.accountId = p.account;
        relaySetState('init');   /* 状态只走唯一出口（批195 锚：禁裸赋值） */
        RELAY.degraded = false;
        RELAY.reconnectFails = 0;
        RELAY.lastErr = '';
        RELAY.protoMismatch = false;
        BRIDGE.on = false;
        BRIDGE.loopBase = null;
        BRIDGE.fails = 0;
        renderConnUI();
        /* 先等桥就绪再连（bridgeEnsure 现返回 Promise）——就绪后 relayInit→
         * relayConnect 时 loopBase 已在位=首连即走桥弹信任（批204c③：
         * 旧版不等桥，首连必走直连被自签拒）。TOFU 预热探针不受影响
         * （桥 on 后它才发，正好复用已就绪的桥）。 */
        bridgeEnsure().then(function () {
            renderConnUI();
            relayInit();
        });
        /* 批204e②（TOFU 预热）：不等 sodium 解析完——立刻开一条裸 ws 触发
         * 原生「信任这台中继？」弹窗（TLS 在原生层，弹窗不需要加密库），
         * sodium 解析与「用户点信任」并行走。真连接由 relayInit 在 sodium
         * 就绪后发起（此时已信任=秒通），真连接 onopen 时关闭这条探针。 */
        (function probeTofu() {
            var tries = 0;
            var t = setInterval(function () {
                tries++;
                if (window.__xj3TofuProbeClosed || tries > 20) { clearInterval(t); return; }
                if (BRIDGE.on && BRIDGE.loopBase) {
                    clearInterval(t);
                    try {
                        var probe = new WebSocket(
                            normalizeWsUrl(BRIDGE.loopBase) + '/ws');
                        window.__xj3TofuProbe = probe;
                    } catch (e) { /* 探针失败不影响主流程 */ }
                }
            }, 100);
        })();
        return true;
    }

    /* ---- 中继模式卡（双宿主共用：连接设置抽屉 + M2.1 配对门直连入口） ----
     * renderRelaySection(inGate)：M2.2 反人类 UI 清理（队长令）——普通用户
     * 视线里只有：扫一扫绑定中继大按钮+状态行+启用开关；本机编号/令牌/
     * 账号/服务器地址手输全部收进 <details>『高级（开发者选项）』默认折叠
     * +小字灰显。inGate 真值=配对门形态（地址预填默认中继），两宿主同源。 */
    var RELAY_DEFAULT_URL = '';   /* 2026-12-04 红线：不预填任何开发者/官方地址；地址由扫码带入或用户手填 */
    function relayStatusText() {
        if (!RELAY.on) { return '未启用（局域网/同源直连）'; }
        if (RELAY.sodiumOk === false) { return '初始化失败，已停用'; }
        if (relayUsable()) {
            /* M2.8 急修③：假阳性根治——WS 连上+wave_ack≠PC 隧道真通。op:http
             * 探活（tunnelFetch /api/health）成功才升"已连接"；否则只说
             * "已连中继，等待主机验证"（队长真机截图实锤显示已连但实际不通）。 */
            return RELAY.hostVerified
                ? '已连接（端到端加密：SealedBox+XChaCha20）'
                : '已连接中继，等待主机验证…';
        }
        if (RELAY.degraded) { return '中继不可达（已回退直连，30s 自动重连）'; }
        return '正在建立加密隧道…';
    }
    /* ---- M2.4 六位配对码取码（次选通道：电脑弹 6 位码 → 手机输入领养） ----
     * 契约（与 QR 载荷同构）：GET https://<中继>/pair/<6位码> → 200
     * {'v':1,'type':'xj3relay','url':…,'account':…,'device_id':…,'token':…,
     * 'fp':…}；未找到/过期 → 404 {'error':'PAIR_NOT_FOUND'}；码 TTL 300s
     * 一次性消费（取走即删）。直连云中继 HTTPS（不经隧道——隧道本身要靠
     * 配对建立，鸡生蛋）；自签证书由 networkSecurityConfig 内嵌信任（M2.2
     * 已就位）。取到载荷即复用 adoptRelayPayload 领养四键（QR 同路零改动）。 */
    function pairCodeUrl(code, relayAddr) {
        var c = String(code || '').replace(/\D+/g, '').slice(0, 6);
        var src = String(relayAddr || '').trim().replace(/\/+$/, '');
        if (!src) { src = RELAY_DEFAULT_URL; }
          if (!src) { return ''; }   /* 无地址不构造：由调用方提示扫码或手填 */
        var host = src.replace(/^(wss|ws|https?):\/\//, '');
        var scheme = /^(ws|http):\/\//.test(src) ? 'http' : 'https';
        return scheme + '://' + host + '/pair/' + c;
    }
    function pairCodeConnect(code, relayAddr) {
        /* 取码+领养一体：200 同构载荷 → adoptRelayPayload（写四键+自动开+
         * toast+0.8s 后整体重生）；404/网络失败/载荷畸形一律 {ok:false}
         * 上抛给调用方出人话提示。返回 Promise<结果对象>（验收/冒烟口）。 */
        var c = String(code || '').replace(/\D+/g, '').slice(0, 6);
        if (!/^\d{6}$/.test(c)) {
            return Promise.resolve({ ok: false, reason: 'format' });
        }
        var url = pairCodeUrl(c, relayAddr);
          if (!url) { return Promise.resolve({ ok: false, reason: 'noaddr' }); }
        return fetch(url, { method: 'GET' }).then(function (r) {
            if (r.status !== 200) {
                return { ok: false, reason: r.status === 404 ? 'notfound' : 'server',
                         status: r.status, url: url };
            }
            return r.json().then(function (doc) {
                if (!adoptRelayPayload(JSON.stringify(doc))) {
                    return { ok: false, reason: 'badpayload', url: url };
                }
                return { ok: true, url: url };
            });
        }).catch(function () {
            return { ok: false, reason: 'network', url: url };
        });
    }
    function renderRelaySection(inGate) {
        var card = el('div', 'panel-card');
        var head = el('div', 'panel-line', '中继模式（跨公网加密隧道）');
        head.style.fontWeight = '600';
        card.appendChild(head);
        var status = el('div', 'panel-line', '状态：' + relayStatusText());
        status.style.fontSize = '12px';
        card.appendChild(status);
        var dead = (RELAY.sodiumOk === false);
        /* M2.2 顶部主按钮：扫一扫绑定中继——复用 M2.1 全屏扫码组件
         * （识别层零改动），xj3relay 码经 onDecode→adoptRelayPayload 领养
         * 四键并自动开启；扫描取消（X）原路返回不收面板。 */
        var scanBtn = el('button', 'panel-btn');
        scanBtn.type = 'button';
        scanBtn.style.cssText = 'display:flex;align-items:center;justify-content:center;'
            + 'gap:8px;font-weight:600;background:#203170;border-color:#203170;color:#fff;';
        scanBtn.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" '
            + 'stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            + 'stroke-linejoin="round" aria-hidden="true">'
            + '<rect width="5" height="5" x="3" y="3" rx="1" ry="1"/>'
            + '<rect width="5" height="5" x="16" y="3" rx="1" ry="1"/>'
            + '<rect width="5" height="5" x="3" y="16" rx="1" ry="1"/>'
            + '<path d="M21 16h-3a2 2 0 0 0-2 2v3"/>'
            + '<path d="M21 21v.01"/><path d="M12 7v3a2 2 0 0 1-2 2H7"/>'
            + '<path d="M3 12h.01"/><path d="M12 3h.01"/><path d="M12 16v.01"/>'
            + '<path d="M16 12h1"/><path d="M21 12v.01"/><path d="M12 21v-1"/>'
            + '</svg><span>扫一扫绑定中继</span>';
        scanBtn.setAttribute('aria-label', '扫一扫绑定中继');
        if (dead) {
            scanBtn.disabled = true;
            scanBtn.style.opacity = '0.5';
        } else {
            scanBtn.addEventListener('click', function () { openPairScanner(); });
        }
        card.appendChild(scanBtn);
        /* M2.4 次选通道（队长拍板层级：扫一扫→6 位码→高级折叠）：扫一扫
         * 大按钮正下方=「输入电脑上的 6 位配对码」输入框+【连接】钮。码=6 位
         * 数字（inputmode=numeric 弹数字键盘+maxlength 6+非数字即剥），大
         * 字号居中（跨屋檐抬头可读）；提交→pairCodeConnect 取同构载荷→
         * 复用 adoptRelayPayload 领养（QR 同路零改动）；404/网络失败=人话
         * 提示'配对码无效或已过期，请刷新电脑上的码'（one-time 码 TTL 300s）。
         * 中继地址取高级框当前值（未动过=RELAY.url/门内预填），空则缺省。 */
        var pairLabel = el('div', 'panel-line', '输入电脑上的 6 位配对码');
        pairLabel.style.cssText = 'font-size:12px;color:#6b7280;margin-top:10px;';
        card.appendChild(pairLabel);
        var pairRow = el('div', 'panel-line');
        /* M2.7 急修⑨（队长真机截图实锤：输入框被挤成细条）：输入框 flex:1
         * 扩展 + 连接钮 width:80px + flex-shrink:0 固定宽——.panel-btn 基类
         * 的 width:100% 是挤压根源，行内显式宽度覆盖后并排不互挤。 */
        pairRow.style.cssText = 'display:flex;gap:8px;align-items:stretch;margin-top:4px;'
            + 'width:100%;';
        pairRow.dataset.m27 = 'xj3-m27-pairrow';   /* 打包特征码+IAB 布局锚点 */
        var pairInput = el('input', 'hitl-input');
        pairInput.type = 'text';
        pairInput.setAttribute('inputmode', 'numeric');
        pairInput.setAttribute('maxlength', '6');
        pairInput.setAttribute('pattern', '[0-9]*');
        pairInput.setAttribute('autocomplete', 'one-time-code');
        pairInput.setAttribute('aria-label', '输入电脑上的 6 位配对码');
        pairInput.placeholder = '6 位数字';
        /* 急修⑨双保险：flex:1+min-width:0（弹性扩展不被挤没） */
        pairInput.style.cssText = 'flex:1;min-width:0;font-size:22px;font-weight:600;'
            + 'letter-spacing:6px;text-align:center;';
        pairInput.addEventListener('input', function () {
            pairInput.value = String(pairInput.value).replace(/\D+/g, '').slice(0, 6);
        });
        pairRow.appendChild(pairInput);
        var pairBtn = el('button', 'panel-btn', '连接');
        pairBtn.type = 'button';
        pairBtn.setAttribute('aria-label', '用 6 位配对码连接中继');
        /* 急修⑨：width:80px + flex-shrink:0 固定宽——覆盖 .panel-btn 的
         * width:100%（挤压根源），与输入框 flex:1 并排不互挤。 */
        pairBtn.style.cssText = 'width:80px;flex-shrink:0;font-weight:600;';
        var pairHint = el('div', 'panel-hint', '');
        pairHint.style.cssText = 'display:none;margin-top:4px;';
        function pairSubmit() {
            var code = String(pairInput.value || '');
            pairHint.style.display = 'none';
            if (!/^\d{6}$/.test(code)) {
                pairHint.textContent = '请输入 6 位数字配对码';
                pairHint.style.display = '';
                return;
            }
            pairBtn.disabled = true;
            pairBtn.textContent = '取码中…';
            var addr = String(urlInput.value || '').trim() || RELAY.url || RELAY_DEFAULT_URL;
              if (!addr) {
                  pairBtn.disabled = false;
                  pairBtn.textContent = '连接';
                  pairHint.textContent = '请先扫码，或在地址框里填写你自己的中继地址';
                  pairHint.style.display = '';
                  return;
              }
            pairCodeConnect(code, addr).then(function (r) {
                if (r.ok) { return; }   /* adopt 已 toast，0.8s 后整体重生 */
                pairBtn.disabled = false;
                pairBtn.textContent = '连接';
                /* M2.8④：错误分类（网络不通≠码过期，人话分开） */
                if (r.reason === 'network') {
                    pairHint.textContent = '无法连接中继服务器，请检查网络或稍后重试';
                } else if (r.reason === 'notfound') {
                    pairHint.textContent = '配对码无效或已过期——请看电脑上的倒计时，在有效期内输入';
                } else {
                    pairHint.textContent = '配对失败（' + (r.reason || '未知') + '），请刷新电脑上的码';
                }
                pairHint.style.display = '';
            });
        }
        pairBtn.addEventListener('click', pairSubmit);
        pairRow.appendChild(pairBtn);
        card.appendChild(pairRow);
        card.appendChild(pairHint);
        var row = el('label', 'panel-line');
        row.style.cssText = 'display:flex;align-items:center;gap:8px;cursor:pointer;';
        var chk = el('input');
        chk.type = 'checkbox';
        chk.checked = RELAY.on;
        chk.setAttribute('aria-label', '启用中继');
        var chkText = el('span', null, '启用中继（扫码绑定后自动开启）');
        chkText.style.fontSize = '13px';
        row.appendChild(chk);
        row.appendChild(chkText);
        card.appendChild(row);
        /* M2.11 高级层：后台保活（试验性）开关——队长拍板分层混合方案；
         * 默认关。开启=FGS 常驻通知+息屏保活（KeepAliveService 全链路）。 */
        var kaRow = el('label', 'panel-line');
        kaRow.style.cssText = 'display:flex;align-items:center;gap:8px;cursor:pointer;margin-top:6px;';
        var kaChk = el('input');
        kaChk.type = 'checkbox';
        kaChk.checked = keepAliveWanted();
        kaChk.setAttribute('aria-label', '后台保活（试验性）');
        var kaText = el('span', null, '后台保活（试验性）');
        kaText.style.fontSize = '13px';
        kaRow.appendChild(kaChk);
        kaRow.appendChild(kaText);
        card.appendChild(kaRow);
        var kaHint = el('div', 'panel-hint',
            '开启后通知栏会显示运行状态，且息屏耗电会增加（切后台/息屏保持与电脑的连接；'
            + '默认关闭=切后台休眠，回前台 1-2 秒自动恢复）');
        kaHint.style.cssText = 'font-size:11px;color:#9ca3af;margin:2px 0 0;';
        card.appendChild(kaHint);
        kaChk.addEventListener('change', function () {
            try {
                localStorage.setItem('xj3_keepalive', kaChk.checked ? '1' : '0');
            } catch (e) { /* 忽略 */ }
            location.reload();   /* 与中继开关同款：落键重载走干净启停链路 */
        });
        /* M3 中转模式开关（队长令 2026-11-03）：
         * 「使用官方云中转（需配置）」/「仅局域网·自建」——选后者时公网相关
         * 按钮（扫一扫/6 位码）置灰+提示"出门在外将无法连接主机"。
         * 键=xj3_transit_mode：'official'（默认，云中转）/'lan_only'。 */
        var tmRow = el('label', 'panel-line');
        tmRow.style.cssText = 'display:flex;align-items:center;gap:8px;cursor:pointer;margin-top:6px;';
        var tmChk = el('input');
        tmChk.type = 'checkbox';
        try { tmChk.checked = localStorage.getItem('xj3_transit_mode') !== 'lan_only'; }
        catch (e) { tmChk.checked = true; }
        tmChk.setAttribute('aria-label', '使用官方云中转');
        var tmText = el('span', null, '使用官方云中转（出门在外用）');
        tmText.style.fontSize = '13px';
        tmRow.appendChild(tmChk);
        tmRow.appendChild(tmText);
        card.appendChild(tmRow);
        var tmHint = el('div', 'panel-hint',
            '取消勾选=仅局域网·自建模式：扫一扫和 6 位配对码将置灰，'
            + '出门在外将无法连接主机（内网自建中继不受影响）。');
        tmHint.style.cssText = 'font-size:11px;color:#9ca3af;margin:2px 0 0;';
        card.appendChild(tmHint);
        tmChk.addEventListener('change', function () {
            try {
                localStorage.setItem('xj3_transit_mode',
                    tmChk.checked ? 'official' : 'lan_only');
            } catch (e) { /* 忽略 */ }
            location.reload();
        });
        /* M3：lan_only 模式下置灰公网入口（data-needs-cloud CSS 门控由
         * fetchCapabilities 驱动；此处直接按本地开关兜底置灰） */
        if (!tmChk.checked) {
            scanBtn.disabled = true;
            scanBtn.style.opacity = '0.5';
            scanBtn.title = '已选择仅局域网模式——勾选上方「使用官方云中转」恢复';
        }
        /* M2.2 反人类 UI 清理落点：<details>『高级（开发者选项）』默认折叠
         * +小字灰显——本机编号/令牌手输框/账号框/服务器地址全收进去，普通
         * 用户视线里只剩：扫一扫大按钮+状态行+启用开关。 */
        var adv = el('details');
        adv.style.cssText = 'margin-top:10px;font-size:12px;color:#6b7280;';
        var advSum = el('summary', null, '高级（开发者选项）');
        advSum.style.cssText = 'cursor:pointer;color:#9ca3af;';
        adv.appendChild(advSum);
        var urlInput = el('input', 'hitl-input');
        urlInput.type = 'text';
        urlInput.value = RELAY.url || (inGate ? RELAY_DEFAULT_URL : '');
        urlInput.placeholder = 'wss://服务器地址:端口';
        urlInput.setAttribute('aria-label', '中继服务器地址');
        adv.appendChild(urlInput);
        var tokInput = el('input', 'hitl-input');
        tokInput.type = 'text';
        tokInput.value = relayToken();
        tokInput.placeholder = '接入令牌（与电脑端中继令牌一致）';
        tokInput.setAttribute('aria-label', '中继接入令牌');
        tokInput.style.marginTop = '6px';
        adv.appendChild(tokInput);
        var accInput = el('input', 'hitl-input');
        accInput.type = 'text';
        accInput.value = RELAY.accountId;
        accInput.placeholder = '账号（默认 xiaoju）';
        accInput.setAttribute('aria-label', '中继账号');
        accInput.style.marginTop = '6px';
        adv.appendChild(accInput);
        var saveBtn = el('button', 'panel-btn', '保存并应用（自动重载）');
        saveBtn.type = 'button';
        saveBtn.style.marginTop = '8px';
        /* 硬前置①落点：sodium 初始化失败 → 中继控件置灰禁用（不白屏、
         * 页面其余功能照常），提示语与横幅/toast 三处同口径。 */
        if (dead) {
            chk.disabled = true;
            urlInput.disabled = true;
            tokInput.disabled = true;
            accInput.disabled = true;
            saveBtn.disabled = true;
            saveBtn.style.opacity = '0.5';
            pairInput.disabled = true;   /* M2.4：6 位码通道同守硬前置①（置灰不白屏） */
            pairBtn.disabled = true;
            pairBtn.style.opacity = '0.5';
            card.appendChild(el('div', 'panel-hint',
                '中继初始化失败，已停用（' + (RELAY.lastErr || 'sodium 未就绪') + '）——其余功能不受影响'));
        } else {
            saveBtn.addEventListener('click', function () {
                /* 🔴 零断层规则（写死）：模式切换（开/关或改址）=写配置后
                 * location.reload 一次性重拉历史——运行中热切会让旧探活/旧
                 * SSE/旧隧道与新状态混跑（断层+双跑），一律整体重生。 */
                try {
                    localStorage.setItem('xj3_relay_on', chk.checked ? '1' : '0');
                    localStorage.setItem('xj3_relay_url', urlInput.value.trim().replace(/\/+$/, ''));
                    localStorage.setItem('xj3_relay_token', tokInput.value.trim());
                    localStorage.setItem('xj3_relay_account', accInput.value.trim() || 'xiaoju');
                } catch (e) { /* 隐私模式忽略 */ }
                location.reload();
            });
            adv.appendChild(saveBtn);
        }
        var meta = el('div', 'panel-hint',
            '本机编号 ' + (RELAY.deviceId || '（启用时生成）') + ' | 账号 ' + RELAY.accountId
            + (dead ? '' : (' | 密钥指纹 ' + (RELAY.fp || '…'))));
        meta.style.marginTop = '6px';
        adv.appendChild(meta);
        card.appendChild(adv);
        card.appendChild(el('div', 'panel-hint',
            '扫电脑端二维码或输入电脑弹出的 6 位配对码=自动绑定（领养编号+令牌并自动开启）；'
            + '隧道=招手→密钥交付→XChaCha20 端到端加密，中继服务器只见密文；'
            + '断链 30s 内自动回退直连并周期重连。'));
        return card;
    }

    installTransportFetch();   /* 运输层先于 init() 就位（首探活即走隧道口径） */
    /* 桩环境对齐：window 与 globalThis 可能是两个对象（真机同一），核心
     * core/mobile.js 裸标识符 fetch 走 global 作用域——双对象宿主下同步
     * 一份，保证包装层对裸 fetch 调用方（XJ3Net 核心）同样生效。 */
    if (typeof globalThis !== 'undefined' && globalThis !== window &&
        typeof window.fetch === 'function') {
        try { globalThis.fetch = window.fetch; } catch (e) { /* 忽略 */ }
    }
    if (RELAY.on) {
        /* 异步初始化：不阻塞 DOMContentLoaded（页面先活，隧道后台就位） */
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', relayInit);
        } else {
            setTimeout(relayInit, 0);
        }
    }

    /* ==================== 7. 富文本渲染（拷贝自 console.js@ee66ef0：
     *                        escapeHtml / renderRich L3540 / renderRichTables L3579） ==================== */
    function escapeHtml(s) {
        return String(s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }

    function renderRichTables(text) {
        /* 表格块 → 圆角容器内横滑表格（表格只在气泡内滑动，页面级永不横滚） */
        var lines = String(text).split('\n');
        var out = [];
        var i = 0;
        function isRow(l) { return /^\s*\|.*\|\s*$/.test(l); }
        function isSep(l) { return /^\s*\|[\s:\-|]+\|\s*$/.test(l); }
        while (i < lines.length) {
            if (isRow(lines[i]) && i + 1 < lines.length && isSep(lines[i + 1])) {
                var head = lines[i].split('|').slice(1, -1);
                i += 2;
                var rows = [];
                while (i < lines.length && isRow(lines[i])) {
                    rows.push(lines[i].split('|').slice(1, -1));
                    i += 1;
                }
                var html = '<div class="md-table-wrap"><table><thead><tr>';
                head.forEach(function (c) { html += '<th>' + escapeHtml(c.trim()) + '</th>'; });
                html += '</tr></thead><tbody>';
                rows.forEach(function (r) {
                    html += '<tr>';
                    r.forEach(function (c) { html += '<td>' + escapeHtml(c.trim()) + '</td>'; });
                    html += '</tr>';
                });
                html += '</tbody></table></div>';
                out.push(html);
            } else {
                out.push(escapeHtml(lines[i]));
                i += 1;
            }
        }
        return out.join('\n');
    }

    function renderRich(text) {
        /* 转义 → 行内 code/粗体/标题/换行（console.js renderRich 精简镜像） */
        var s = escapeHtml(text);
        s = s.replace(/`([^`\n]+)`/g, '<code class="md-code">$1</code>');
        s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
        s = s.replace(/^### (.+)$/gm, '<div class="md-h">$1</div>');
        return s;
    }

    function renderFinal(text) {
        /* done 后正文富化：表格优先，其余走 renderRich（逐行保留换行结构） */
        if (/^\s*\|.*\|\s*$/m.test(text) && text.indexOf('|') !== -1) {
            return renderRichTables(text);
        }
        return renderRich(text);
    }

    /* ==================== 8. 消息构建器（镜像 console.js appendUserMessage L3838 /
     *                        appendBotMessage L4765 的移动端精简形态） ==================== */
    /* M2.5：ICON_BRAIN 退役——思考头行标识走内容文字"🧠"（内容标识 */
    /* 豁免，沿用桌面先例）；折叠态头行=纯文字"已深度思考"+▸chevron SVG。 */
    var ICON_CHEV = '<svg class="think-chevron" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="9 6 15 12 9 18"/></svg>';
    var ICON_CLIP = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1" ry="1"/></svg>';
    var ICON_CHECK = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>';
    var ICON_X = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>';

    /* M2.7⑤：行构建与流挂载拆分（userRowEl/botRowEl）——历史分页需要
     * "建行不入流"（prepend 插入点自定），追加路径 appendXxx 行为不变。 */
    function userRowEl(text) {
        var row = document.createElement('div');
        row.className = 'msg-row msg-row--me';
        var b = document.createElement('div');
        b.className = 'bubble bubble--me';
        b.textContent = text;                     /* 用户消息 textContent=零 XSS（桌面同源纪律） */
        row.appendChild(b);
        return row;
    }

    function appendUserMessage(text) {
        var row = userRowEl(text);
        streamAppend(row);
        followIfPinned();
        return row.firstChild;
    }

    /* <think> 块剥离（拷贝自 console.js splitThinkBlock L3640 的行为契约：
     * 成对/游离标签容错剥离，正文空则给占位） */
    function splitThinkBlock(text) {
        var think = null;
        var body = String(text == null ? '' : text);
        var m = body.match(/<think>([\s\S]*?)<\/think>/);
        if (m) {
            think = m[1];
            body = body.replace(m[0], '');
        } else if (/<think>/.test(body)) {
            var idx = body.indexOf('<think>');
            think = body.slice(idx + 7);
            body = body.slice(0, idx);
        }
        body = body.replace(/^\s+|\s+$/g, '');
        return { think: think, body: body || (think !== null ? '（已思考完毕）' : text) };
    }

    /* ==================== 8.2 思维链卡（M2.11.3 全量对标 DeepSeek，队长令） ====================
     * 三态：①思考期=.think-toggle.is-loading 胶囊（spinner+「正在深度思考…」，
     * 思考文本只内部累积不外显——M2.7 灰字流式直出形态退役）
     * ②思考完=灰底胶囊「已深度思考 (用时 X.X 秒) >」（chevron）
     * ③展开=.think-stream 浅灰底 Markdown 块（13px+左竖线），首 answer 帧
     * 或 done 即刻折叠。
     * 结构（普通文档流，无 overlay/绝对定位）：
     *   .think-card > button.think-toggle（胶囊头行）+ .think-acc > .think-acc-inner
     *   > .think-stream（浅灰 Markdown 回看块）
     * 手风琴机制=.think-acc 的 grid-template-rows 0fr→1fr 过渡（展开=推开
     * 下方内容而非浮层遮盖）；▸chevron 展开时旋转 90°朝下。
     * 红线：①stick-to-bottom 仅当距底 <THINK_FOLLOW_THRESHOLD(40px，见顶部既有声明）
     * ②正文气泡绝不混入思考内容（独立子节点）。 */

    function buildThinkCard() {
        var row = el('div', 'msg-row msg-row--them');
        var card = el('div', 'think-card');
        var btn = el('button', 'think-toggle');
        btn.type = 'button';
        btn.style.whiteSpace = 'nowrap';   /* M2.11.5 队长令：胶囊文字绝不折行 */
        btn.setAttribute('aria-expanded', 'false');
        var label = el('span', 'think-label', '');
        btn.appendChild(label);
        btn.insertAdjacentHTML('beforeend', ICON_CHEV);
        var acc = el('div', 'think-acc');           /* 手风琴外壳（grid-rows 过渡） */
        var inner = el('div', 'think-acc-inner');   /* overflow:hidden 裁剪层 */
        var stream = el('div', 'think-stream');     /* 浅灰推理正文（pre-wrap） */
        inner.appendChild(stream);
        acc.appendChild(inner);
        card.appendChild(btn);
        card.appendChild(acc);
        row.appendChild(card);
        var api = {
            row: row, card: card, btn: btn, label: label,
            acc: acc, inner: inner, stream: stream, open: false,
            setOpen: function (open) {
                api.open = !!open;
                acc.classList.toggle('is-open', api.open);
                btn.classList.toggle('is-open', api.open);
                btn.setAttribute('aria-expanded', String(api.open));
            },
            toggle: function () { api.setOpen(!api.open); }
        };
        btn.addEventListener('click', function () {
            api.toggle();
            followIfPinned();
        });
        return api;
    }

    /* M2.11.4 队长最新口径：整数秒「已深度思考·用时 N 秒」（DeepSeek 同款） */
    function thinkSecsLabel(secs) {
        var n = Math.max(1, Math.round(Number(secs) || 1));
        return '已深度思考·用时 ' + n + ' 秒';
    }
    function thinkElapsedLabel(startedAt) {
        return thinkSecsLabel(Math.max(0, (Date.now() - startedAt) / 1000));
    }

    function buildThinkStatic(thinkText, elapsedLabel) {
        /* 静态胶囊卡（历史/bus_reply 用）：与流式卡同形态，展开=浅灰底
         * Markdown 块（M2.11.3 DeepSeek 对标）。 */
        var c = buildThinkCard();
        c.label.textContent = elapsedLabel || '已深度思考';
        /* 批61 P0-2：空思考=有意义的内容就不硬塞卡片——空文案兜底只留
         * 温和人话，绝不显示机器味的「（无推理内容）」 */
        c.stream.innerHTML = renderRich(String(thinkText || '').trim()
            || '（这条小橘直接回答了，没走深度思考）');
        return c.row;
    }

    function botRowEl(text, source, thinkInfo) {
        /* 静态 bot 气泡行（历史/bus_reply 用）：think 剥离→折叠卡+富文本正文。
         * M2.11.4 双字段（丢卡案）：thinkInfo={text,secs}（服务器 content 干净
         * +think 字段分离）优先；缺字段回退 content 内 <think> 解析。
         * M2.11.5（胶囊挤压案）：返回 DocumentFragment——思考卡行与气泡行=
         * 真兄弟节点垂直布局（旧形态把 think 卡行嵌进气泡行内部=横向 flex
         * 下被正文挤成细条折行，真机截图实锤）。 */
        var parts = thinkInfo
            ? { think: (thinkInfo.text && String(thinkInfo.text).trim())
                ? thinkInfo.text : null, body: text }
            : splitThinkBlock(text);
        /* 批61 P0-2（老板死命令）：splitThinkBlock 命中 `<think></think>`
         * 空壳也视为无思考——空思考卡片零渲染（DeepSeek 口径：没思考就
         * 不显示思考块），绝不出现「（无推理内容）」机器语。 */
        if (parts.think !== null && !String(parts.think).trim()) { parts.think = null; }
        var frag = document.createDocumentFragment();
        if (parts.think !== null) {
            var lbl = thinkInfo
                ? (thinkInfo.secs ? thinkSecsLabel(thinkInfo.secs) : '已深度思考')
                : '';
            frag.appendChild(buildThinkStatic(parts.think, lbl));   /* 独立行 */
        }
        var row = document.createElement('div');
        row.className = 'msg-row msg-row--them';
        var b = document.createElement('div');
        b.className = 'bubble bubble--them';
        b.innerHTML = renderFinal(parts.body);
        if (source) {
            var tag = document.createElement('span');
            tag.className = 'msg-src';
            tag.textContent = source;
            b.appendChild(document.createElement('br'));
            b.appendChild(tag);
        }
        row.appendChild(b);
        frag.appendChild(row);
        return frag;   /* M2.11.5：fragment（思考行+气泡行=兄弟节点） */
    }

    function appendBotMessage(text, source) {
        var row = botRowEl(text, source);
        streamAppend(row);
        followIfPinned();
        return row.querySelector('.bubble');
    }

    function appendErrorBubble(text) {
        var row = document.createElement('div');
        row.className = 'msg-row msg-row--them';
        var b = document.createElement('div');
        b.className = 'bubble bubble--them bubble--error';
        b.textContent = text;
        row.appendChild(b);
        streamAppend(row);
        followIfPinned();
        return b;
    }

    /* ==================== 9. 流式对话（拷贝自 console.js@ee66ef0：
     *   sendMessageStream L5042 / pump L5227 / handleEvent L5155 / ensureThinkCard L5080） ==================== */
    var generating = false;
    /* 看门狗/总闸已移交 XJ3Net.chatStream（双端唯一实现） */

    function el(tag, cls, textContent) {
        var e = document.createElement(tag);
        if (cls) { e.className = cls; }
        if (textContent !== undefined) { e.textContent = textContent; }
        return e;
    }

    /* ==================== 8.2b 思维链流式挂载（M2.11.3 DeepSeek 对标） ====================
     * 思考期=Loading 胶囊；文本内部累积；首 answer 帧/done=fold 成胶囊。 */
    /* M2.11.3 队长令：思维链全量对标 DeepSeek——思考期=Loading 胶囊（文本
     * 只内部累积不外显，灰字流式直出形态退役）；首 answer 帧或 done=立即
     * fold 成「已深度思考 (用时 X.X 秒) >」胶囊；点击展开浅灰底 Markdown 块。 */
    function ensureLiveThink() {
        var c = buildThinkCard();
        c.btn.classList.add('is-loading');
        var spin = el('span', 'think-spin');
        c.btn.insertBefore(spin, c.btn.firstChild);
        c.label.textContent = '正在深度思考…';
        streamAppend(c.row);
        followIfPinned();
        var api = {
            row: c.row, card: c.card, btn: c.btn, label: c.label,
            stream: c.stream, cardApi: c,
            startedAt: Date.now(), folded: false, buf: '',
            addText: function (delta) {
                var s = String(delta == null ? '' : delta);
                if (!s) { return; }
                api.buf += s;                  /* 只累积不外显（Loading 态由胶囊呈现） */
            },
            fold: function () {                /* 首 answer 帧/done=立即折叠成胶囊 */
                if (api.folded) { return; }
                api.folded = true;
                c.btn.classList.remove('is-loading');
                if (spin.parentNode) { spin.remove(); }
                c.label.textContent = thinkElapsedLabel(api.startedAt);
                c.stream.innerHTML = renderRich(api.buf.trim()
                    || '（这条小橘直接回答了，没走深度思考）');
                c.setOpen(false);
                followIfPinned();
            }
        };
        return api;
    }

    /* ==================== 8.5 离线草稿箱（红线加固：断网不发虚空） ====================
     * 断网时消息进 localStorage 队列（有序持久），探活恢复后按序自动补发；
     * 横幅文案带队列数=离线模式可视化（红线 A2，2026-10-31 队长最高指令）。 */
    var DRAFT_KEY = 'xj3_draft_queue';
    function draftAll() {
        try { return JSON.parse(localStorage.getItem(DRAFT_KEY) || '[]'); }
        catch (e) { return []; }
    }
    function draftSave(q) {
        try { localStorage.setItem(DRAFT_KEY, JSON.stringify(q)); } catch (e) { /* 隐私模式忽略 */ }
    }
    function draftPush(text) {
        var q = draftAll();
        q.push({ text: text, ts: Date.now() });
        draftSave(q);
        updateBannerText();
    }
    function draftCount() { return draftAll().length; }

    /* ==================== M2.11.5 草稿箱可视化（队长令：断网消息不许石沉大海） ====================
     * 输入框上方提示条（📦 有 N 条待发+点击查看）+底部抽屉（列表+删除）；
     * 探活恢复 flushDrafts 既有自动按序重发，队列清空提示条自动消失。 */
    function renderDraftStrip() {
        var strip = document.getElementById('mDraftStrip');
        if (!strip) { return; }
        var n = draftCount();
        strip.hidden = n === 0;
        if (n) {
            strip.textContent = '📦 离线模式：有 ' + n + ' 条消息待发送（点击查看）';
        }
    }
    function draftRemove(i) {
        var q = draftAll();
        q.splice(i, 1);
        draftSave(q);
        updateBannerText();
        var sheet = document.getElementById('mDraftSheet');
        if (sheet) { openDraftDrawer(); }   /* 抽屉开着=原地重渲染 */
    }
    function openDraftDrawer() {
        var old = document.getElementById('mDraftSheet');
        if (old) { old.remove(); }
        var q = draftAll();
        if (!q.length) { return; }
        var sheet = el('div');
        sheet.id = 'mDraftSheet';
        sheet.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:9997;'
            + 'background:#ffffff;border-radius:16px 16px 0 0;box-shadow:0 -8px 30px rgba(15,23,42,0.18);'
            + 'padding:14px 16px 18px;max-height:60vh;overflow-y:auto;';
        var head = el('div', null, '草稿箱（' + q.length + ' 条待发，恢复连接后自动按序发送）');
        head.style.cssText = 'font-size:14px;font-weight:600;color:#1f2937;margin-bottom:10px;';
        sheet.appendChild(head);
        q.forEach(function (d, i) {
            var item = el('div');
            item.style.cssText = 'display:flex;align-items:center;gap:10px;padding:10px 8px;'
                + 'border-bottom:1px solid #f1f1f4;';
            var txt = el('div', null, d.text);
            txt.style.cssText = 'flex:1;min-width:0;font-size:14px;color:#374151;'
                + 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap;';
            var del = el('button', 'panel-btn', '删除');
            del.type = 'button';
            del.style.cssText = 'flex:none;min-height:34px;padding:0 14px;font-size:13px;color:#dc2626;';
            del.addEventListener('click', function () { draftRemove(i); });
            item.appendChild(txt);
            item.appendChild(del);
            sheet.appendChild(item);
        });
        var close = el('button', 'panel-btn', '关闭');
        close.type = 'button';
        close.style.cssText = 'margin-top:12px;width:100%;min-height:42px;';
        close.addEventListener('click', function () { sheet.remove(); });
        sheet.appendChild(close);
        document.body.appendChild(sheet);
    }

    function updateBannerText() {
        renderDraftStrip();   /* M2.11.5：提示条随横幅单一更新点联动 */
        if (typeof capsStripUpdate === 'function') { capsStripUpdate(); }   /* M3.5：第 7 格小条随声源联动（内含让位守卫） */
        var span = banner ? banner.querySelector('span') : null;
        /* 批204e②：「立即重连」钮只在重连/断连态出现（点了立刻试，不用进设置） */
        var reconnectBtn = banner ? banner.querySelector('#mReconnectNow') : null;
        if (reconnectBtn) { reconnectBtn.hidden = true; }
        if (!span) { return; }
        if (RELAY.on && !relayUsable()) {
            if (reconnectBtn && !RELAY.protoMismatch
                && RELAY.sodiumOk !== false && !RELAY.tofuPending) {
                reconnectBtn.hidden = false;   /* 重连态才给钮（版本不匹配重连无意义/等待信任不用钮） */
            }
            /* M2：中继开而隧道未就绪——横幅单一声源（M2.11：降级文案只走这里，
             * 不再叠第二条蓝横幅）。M2.7①：协议不匹配置顶优先。
             * M2.11.5：重连期草稿积压感知（队长令）。 */
            var nd = draftCount();
            if (nd > 0 && !RELAY.protoMismatch && RELAY.sodiumOk !== false) {
                span.textContent = '正在重连电脑（后台恢复中，有 ' + nd + ' 条消息待发）';
                return;
            }
            /* 批204c：TOFU 等待期——横幅说人话，不再显示「正在重连（第 N 次）」
             * 误导用户以为没成功（真机实锤：弹窗点完信任后还挂着重连文案）。 */
            if (RELAY.tofuPending) {
                span.textContent = '首次连接：请在手机弹窗里点「信任」——点完就自动连上';
                return;
            }
            span.textContent = RELAY.protoMismatch
                ? '版本不兼容，请升级电脑端/手机端'
                : (RELAY.sodiumOk === false
                    ? '中继初始化失败，已停用——后台自动重连'
                    : (RELAY.degraded
                        ? (RELAY.degradeMsg || '中继暂不可达，后台自动重连…')
                        : '中继模式：正在等待电脑下发密钥…'));
            return;
        }
        if (!BASE && inApk()) {
            /* netfix：APK 空基址≠"重连中"（没有可重连的目标）——明示
             * 未连接主机+草稿箱兜底+配对门引导，不装死不瞎转。 */
            span.textContent = '未连接主机：消息自动存草稿箱——扫码或输入地址连接后发送';
            return;
        }
        var n = draftCount();
        span.textContent = n
            ? '📦 离线模式：有 ' + n + ' 条消息待发送（点击输入框上方查看）'
            : '连接断开，正在重连…';
    }

    /* ==================== 8.6 M2.7④ 草稿箱队列逐条发送（回执驱动，队长令） ====================
     * 单飞原则：同一时刻只允许一条草稿在途（draftPumping 闸门+每条等回执
     * doneCb(ok) 才出队下一条）——旧形态多触发源（探活/隧道就绪）并发时
     * 首条失败会静默卡队；现在失败=停下留队，等下一轮恢复事件再从头泵。 */
    var draftPumping = false;
    function flushDrafts() {
        if (draftPumping || generating) { return; }
        var q = draftAll();
        if (!q.length) { return; }
        draftPumping = true;
        toast('网络恢复，补发草稿箱消息（' + q.length + ' 条）…');
        (function pumpNext() {
            var cur = draftAll();
            if (!cur.length) {                     /* 队列已清（他处消费）→收闸 */
                draftPumping = false;
                updateBannerText();
                toast('草稿箱已清空');
                return;
            }
            if (!isLinked()) {                     /* 中途又断线→留队等下轮恢复 */
                draftPumping = false;
                updateBannerText();
                return;
            }
            if (generating) {                      /* 用户消息在途→稍后重试（sendRaw 忙时不回执） */
                setTimeout(pumpNext, 800);
                return;
            }
            sendRaw(cur[0].text, true, function (ok) {   /* 回执驱动：ok 才出队 */
                if (!ok) {
                    draftPumping = false;          /* 失败=留队，绝不丢稿 */
                    updateBannerText();
                    return;
                }
                var q2 = draftAll();
                q2.shift();
                draftSave(q2);
                updateBannerText();
                pumpNext();
            });
        })();
    }

    function sendMessage(text) {
        if (generating) { return; }
        /* 红线 A2：断网不发虚空——探活失败即入草稿箱（恢复自动补发）；
         * netfix：APK 空基址=无目标可发，同走草稿箱+唤起配对门（横幅
         * 文案引导），绝不向本地资产服务器发虚空请求。
         * M2：中继开且隧道 up=有路可发（BASE 可空，tunnelFetch 承运）。 */
        if (!isLinked() || (!BASE && inApk() && !RELAY.on)) {   /* 批197c：连通判据唯一化 */
            draftPush(text);
            appendUserMessage(text);   /* M2.11.5：死文本退役——草稿可视化由提示条+抽屉承担 */
            if (!BASE && inApk() && !RELAY.on) {
                /* 2026-12-03 老板令：已配对设备绝不自动弹门——入草稿即可，
                 * 手动连接唯一入口=点状态灯（updateConnDot 挂 title 提示）。 */
                toast('未连接主机：消息已存草稿箱，连接后自动发送');
            } else {
                toast('当前离线：消息已存草稿箱，恢复后自动发送');
            }
            return;
        }
        sendRaw(text, false, null);
    }

    /* M2.11.10 闭关令：同消息短窗防重（一问三答根因——多路 flushDrafts/
     * legacy 回退竞态导致同一条消息被发多次） */
    var _recentSendFp = "";
    var _recentSendTs = 0;

    function sendRaw(text, skipUserBubble, doneCb) {
        var failed = false;          /* 单次上报口径：失败只在 finally 报一次 */
        if (generating) { if (doneCb) { doneCb(false); } return; }   /* M2.11.12：守卫命中也回执（防泵闸卡死） */
        /* 🔴 M2.11.11 终极审判令：同消息 60s 防重（旧版 5s——重连场景
         * 断线→重试→隧道重连耗时 >5s 窗口过期→同消息被发两次=双回复根因）
         * M2.11.12 死锁根治批（2026-11-04 双轮审查实锤）：①防重命中必须
         * 回执 doneCb(false)——草稿泵靠回执出队/收闸，静默 return=泵闸
         * 永久卡死（断网恢复补发同文本即触发）；②指纹只在发送成功后记录
         * （旧版发送前记录=失败补发被自家防重拦截，60s 内草稿箱假死）。 */
        var _fp = String(text || '').substring(0, 100);
        var _now = Date.now();
        if (_fp === _recentSendFp && _now - _recentSendTs < 60000) {
            console.warn('[send] 同消息 60s 防重拦截:', String(text).substring(0, 20));
            if (doneCb) { doneCb(false); }   /* 回执失败：草稿留队，泵闸释放 */
            return;
        }
        generating = true;
        refreshSend();
        if (!skipUserBubble) { appendUserMessage(text); }   /* 草稿补发不重复画用户气泡 */
        var think = ensureLiveThink();
        var answerEl = null;

        function ensureAnswer() {
            if (answerEl) { return answerEl; }
            var row = el('div', 'msg-row msg-row--them');
            var b = el('div', 'bubble bubble--them');
            var content = el('div', 'bubble-content');
            b.appendChild(content);
            row.appendChild(b);
            streamAppend(row);
            answerEl = content;
            followIfPinned();
            return content;
        }

        var accAnswer = '';
        var accThink = '';
        var finished = false;

        function handleEvent(etype, data) {
            if (etype === 'think' && data && data.delta) {
                accThink += data.delta;
                think.addText(data.delta);
            } else if (etype === 'tool' && data && data.name) {
                think.addText('调用工具：' + data.name + '\n');
            } else if (etype === 'answer' && data && data.delta) {
                /* M2.11.3 队长令：首 answer 帧=思考框立即折叠，正文开始打字机 */
                if (!think.folded) { think.fold(); }
                accAnswer += data.delta;
                ensureAnswer().textContent = accAnswer;
                followIfPinned();
            } else if (etype === 'done') {
                finished = true;
                var parts = splitThinkBlock((data && data.reply) || accAnswer);
                /* 批61 P0-2：空壳 <think></think> 视同零思考——卡片退役，
                 * 不给用户看空思考（DeepSeek 口径）。 */
                if (parts.think !== null && !String(parts.think).trim()) { parts.think = null; }
                /* M2.5：乐观卡原位转正（不再移除+重建静态卡——那是 done 瞬间
                 * 的整块重排跳动源）。零思考（无流式字且最终回复无 <think>）
                 * 才退役整卡；流式没接到字而回复带 <think> 时兜底补全正文。 */
                if (!accThink && parts.think === null) {
                    if (think.row && think.row.parentNode) { think.row.remove(); }
                } else if (!accThink && parts.think !== null) {
                    /* M2.11.2→M2.11.3（迟到案）：流式零 think 而终稿带 think
                     * （帧经隧道丢失/legacy 回退）——静态胶囊卡插正文上方。 */
                    if (think.row && think.row.parentNode) { think.row.remove(); }
                    var ansRow = null, n = answerEl;
                    while (n && n !== document.body) {
                        if (n.classList && n.classList.contains('msg-row')) { ansRow = n; break; }
                        n = n.parentNode;
                    }
                    var sc = buildThinkStatic(parts.think, thinkElapsedLabel(think.startedAt));
                    if (ansRow && ansRow.parentNode) {
                        ansRow.parentNode.insertBefore(sc, ansRow);
                    } else {
                        streamAppend(sc);
                    }
                    followIfPinned();
                } else {
                    /* M2.11.3：流式已累积（或终稿补全）→done 即刻折叠成胶囊 */
                    if (parts.think !== null && !think.buf) { think.buf = parts.think; }
                    think.fold();
                }
                if (answerEl) {
                    answerEl.innerHTML = renderFinal(parts.body);
                    if (data && data.source) {
                        answerEl.appendChild(document.createElement('br'));
                        var tag = el('span', 'msg-src', data.source);
                        answerEl.appendChild(tag);
                    }
                } else if (parts.body) {
                    appendBotMessage((data && data.reply) || parts.body, data && data.source);
                }
                followIfPinned();
            } else if (etype === 'error') {
                finished = true;
                if (think.row && think.row.parentNode) { think.row.remove(); }
                appendErrorBubble('❌ ' + ((data && data.error) || '请求失败，稍后再试'));
                followIfPinned();
                failed = true;                   /* 服务端错误帧=草稿补发失败，留队重试 */
            }
        }

        XJ3Net.chatStream({
            message: text,
            base: BASE,
            onFrame: function (etype, data) {
                try { handleEvent(etype, data); } catch (e) { /* 帧处置异常不上抛（移动口径） */ }
            },
        }).catch(function (e) {
            if (finished) { return; }
            /* M2.11.10 闭关令（一问三答根治）：已收到任何流式帧（think 或
             * answer）=服务端已在生成——绝不再走 legacy 重发（否则同一条
             * 消息被模型处理两次=两条不同回复的根因）。只放弃本轮流式，
             * 不发 legacy、不重试。 */
            if (accThink || accAnswer) {
                console.warn('[send] 流式中断但已有帧（think=' + accThink.length
                    + ' answer=' + accAnswer.length + '）——不走 legacy 防一问多答');
                if (think.row && think.row.parentNode) { think.row.remove(); }
                /* 🔴 终极审判令：绝不说"请重试"——服务器已收到请求正在生成，
                 * 重连后历史/推送会带出回复。提示用户等待而非重发。 */
                appendErrorBubble('⏳ 网络波动了一下，小橘正在等回复送过来～（请勿重发）');
                followIfPinned();
                failed = true;
                return;
            }
            if (e && e.xj3Watchdog) {
                /* 看门狗中断：报错不转 legacy（桌面同款口径） */
                if (think.row && think.row.parentNode) { think.row.remove(); }
                appendErrorBubble('❌ ⏱️ 长时间无响应已自动中断——请直接重试');
                followIfPinned();
                failed = true;
                return;
            }
            /* 流式失败且零帧 → legacy 单帧回退（安全：服务端没收到请求）
             * M2.11.12 死锁根治批：①必须 return 挂进 Promise 链——旧版
             * 悬浮 Promise 让 finally 抢跑（legacy 还在飞，doneCb(true) 已
             * 出口=闪断期草稿被当成功出队而消息实质丢失，P0 实锤）；②服务端
             * 非 200 也必须记失败（旧版只画错误气泡不置 failed=同样误出队）。 */
            return fetch(BASE + '/api/chat', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ message: text })
            }).then(function (r) { return r.json(); }).then(function (j) {
                if (j && j.code === 200 && j.data && j.data.reply) {
                    var d = j.data;
                    handleEvent('done', { reply: d.reply, source: d.source });
                } else {
                    appendErrorBubble('❌ ' + ((j && j.error) || '请求失败，稍后再试'));
                    followIfPinned();
                    failed = true;
                }
            }).catch(function () {
                appendErrorBubble('❌ 网络异常——请检查与主机的连接');
                followIfPinned();
                failed = true;
            });
        }).finally(function () {
            /* 看门狗/总闸已移交 XJ3Net 核心（唯一实现）——此处只管生成态收尾
             * M2.11.12：指纹只在发送成功时记录（入口记录=失败补发被自家
             * 60s 防重拦截）；失败不记，恢复后补发畅通。 */
            generating = false;
            if (!failed) { _recentSendFp = _fp; _recentSendTs = Date.now(); }
            refreshSend();
            if (doneCb) { doneCb(!failed); }   /* 单次上报（成功=补发成功出队） */
        });
    }

    /* ==================== 10. 历史加载（拷贝自 console.js loadHistory L4852） ====================
     * M2.7⑤ 惰性加载（深水区排雷批：全量历史一次性渲染在长历史下首屏卡顿）：
     * 首屏只渲染最新 HIST_PAGE_SIZE(50) 条（DocumentFragment 单次挂载），
     * 更早历史经顶部「加载更早」按钮分页 prepend（每页 50 条）+滚动锚定
     * （prepend 后按高度增量补偿 scrollTop，视口内容不跳变）。全量数据
     * 仍在内存（historyAll），翻页零额外网络请求。 */
    var historyLoaded = false;   /* M2：隧道就绪后补拉历史防重复渲染 */
    var historyLoading = false;
    var HIST_PAGE_SIZE = 50;     /* M2.7⑤：首页/每页条数 */
    var historyAll = null;       /* 全量历史（时间正序） */
    var historyRendered = 0;     /* 已渲染条数（自尾部向头部推进） */
    var HIST_MORE_ID = 'mHistMore';

    function histRowEl(m) {
        if (m.role === 'user') { return userRowEl(m.content); }
        /* M2.11.4：历史 think 双字段还原（切后台丢卡根治）——有 think 字段
         * 走分离还原（带用时），否则回退 content 内解析。 */
        return botRowEl(m.content, m.source,
            m.think ? { text: m.think, secs: m.think_secs } : null);
    }

    function histMoreLabel(remaining) {
        return '加载更早（还有 ' + remaining + ' 条）';
    }

    function buildHistMoreBtn(remaining) {
        var row = el('div', 'msg-row msg-row--them hist-more-row');
        var btn = el('button', 'hist-more-btn');
        btn.type = 'button';
        btn.id = HIST_MORE_ID;
        btn.setAttribute('aria-label', '加载更早的历史消息');
        btn.textContent = histMoreLabel(remaining);
        btn.addEventListener('click', loadEarlierHistory);
        row.appendChild(btn);
        return row;
    }

    /* M2.10.8 队长令：刚连上历史空/没拉下来——绝不崩绝不白屏，默认欢迎气泡 */
    function renderWelcomeIfEmpty() {
        if (document.getElementById('mWelcome')) { return; }   /* 幂等 */
        var s = document.getElementById('mStream');
        if (!s) { s = document.querySelector('.stream') || document.querySelector('main'); }
        if (!s || s.children.length > 0) { return; }           /* 已有内容不抢座 */
        /* M2.11.5：botRowEl 现返回 fragment——id 落在气泡行（末子节点）上 */
        s.appendChild(botRowEl('终于连上啦～我是电脑端的小橘 🦊\n很高兴见到你！随便聊点什么吧', null));
        if (s.lastElementChild) { s.lastElementChild.id = 'mWelcome'; }
    }

    /* P0 身份先行（2026-11-09 老板令）：历史是造物主私有数据——先问身份，
     * creator 才拉；访客绝不发 history 请求（后端虽已空列表兜底，前端
     * 不发才是零暴露），并清空聊天 DOM 防任何残留渲染。
     * v1.0.1.4 修正（秘书探针拦截）：弃同步 XHR——①带 owning window 的
     * 同步请求设 timeout 会抛 InvalidAccessError→全员误判访客；②XHR 未被
     * 中继隧道劫持（window.fetch 才被劫持），中继模式下探测根本走不出
     * 隧道。改为异步 fetch（自动走隧道），loadHistory 侧 .then 接续。
     * 探测失败/超时/非 200 一律按访客（fail-closed：不拉历史不泄露）。 */
    var identityVerifiedCreator = false;
    function ensureIdentityBeforeHistory() {
        /* 批197（根因修复）：探测必须与历史/对话同链路——中继可用走 tunnelFetch，
         * 不再裸 fetch(BASE)（5G 下 BASE 是内网地址必失败→误判访客→弹门的死循环）。 */
        if (identityVerifiedCreator) { return Promise.resolve(true); }
        var doFetch;
        if (relayUsable() && typeof tunnelFetch === 'function') {
            doFetch = function () { return tunnelFetch('/api/identity/status'); };
        } else {
            doFetch = function () { return fetch(BASE + '/api/identity/status'); };
        }
        return doFetch()
            .then(function (r) { return (r && r.ok) ? r.json() : null; })
            .then(function (j) {
                if (!j || !j.data) { return 'unknown'; }
                var done = (j.data.level === 'creator'
                    || j.data.identity_id === 'ID-000001');
                identityVerifiedCreator = done;
                CONN.identityCreator = done;
                renderConnUI();
                return done;
            })
            .catch(function () {
                /* 批197：失败=未知——不判访客、不弹门、不清聊天 DOM */
                return 'unknown';
            });
    }

    var HIST_CACHE_KEY = 'xj3_history_cache_v1';
    function renderCachedHistory() {
        /* 2026-12-03 老板令：启动先见历史——离线也渲染上次缓存，
         * 新鲜历史到达后 .mCachedMsg 整批退役（build 复用 histRowEl）。 */
        try {
            var raw = localStorage.getItem(HIST_CACHE_KEY);
            if (!raw) { return; }
            var msgs = JSON.parse(raw);
            if (!Array.isArray(msgs) || !msgs.length) { return; }
            var s0 = streamEl();
            if (!s0) { return; }
            /* 只拦真消息（.msg-row）——欢迎气泡/骨架不拦（老板令：先见历史） */
            if (s0.querySelector('.msg-row')) { return; }
            historyAll = msgs;
            var n = msgs.length;
            var start = Math.max(0, n - HIST_PAGE_SIZE);
            historyRendered = n - start;
            var frag = document.createDocumentFragment();
            var note = document.createElement('div');
            note.className = 'mCachedMsg';
            note.style.cssText = 'text-align:center;font-size:11px;color:#9ca3af;padding:6px 0;';
            note.textContent = '—— 离线缓存 · 连上后自动刷新 ——';
            frag.appendChild(note);
            for (var k = start; k < n; k++) {
                /* histRowEl 可能返回 DocumentFragment（botRowEl 批11.5）——
                 * 无 classList，统一包 wrapper 挂缓存标记。 */
                var wrap = document.createElement('div');
                wrap.appendChild(histRowEl(msgs[k]));
                wrap.classList.add('mCachedMsg');
                frag.appendChild(wrap);
            }
            var wOld = document.getElementById('mWelcome');
            if (wOld) { wOld.remove(); }
            s0.appendChild(frag);
            console.info('[history] 缓存先行渲染 ' + historyRendered + ' 条');
        } catch (e) { try { window.__cacheErr = String(e && e.stack || e); } catch (_e) {} }
    }
    function updateConnDot(phase) {
        /* 2026-12-03 老板令：灯三态——linked=绿 / connecting=黄 / 其余=灰。
         * 点灯=手动连接入口（唯一主动弹门路径）。 */
        if (typeof connDot !== 'undefined' && connDot) {
            connDot.classList.toggle('conn-dot--ok', phase === 'linked');
            connDot.classList.toggle('conn-dot--warn', phase === 'connecting');
            connDot.classList.toggle('conn-dot--off',
                phase === 'unpaired' || phase === 'visitor');
            var label = phase === 'linked' ? '已连接' :
                (phase === 'connecting' ? '重连中…' : '未连接');
            connDot.setAttribute('aria-label', '连接状态：' + label);
            connDot.setAttribute('title', label);
        }
        if (typeof drawerConnDot !== 'undefined' && drawerConnDot) {
            drawerConnDot.classList.toggle('conn-dot--ok', phase === 'linked');
            drawerConnDot.classList.toggle('conn-dot--warn', phase === 'connecting');
            drawerConnDot.classList.toggle('conn-dot--off',
                phase === 'unpaired' || phase === 'visitor');
        }
        if (typeof drawerConnText !== 'undefined' && drawerConnText) {
            drawerConnText.textContent = phase === 'linked' ? '已连接' :
                (phase === 'connecting' ? '重连中…' : '未连接');
        }
    }
    /* 2026-12-03 老板令：缓存渲染自驱启动——不等探活/隧道（探活失败也要见历史） */
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', renderCachedHistory);
    } else {
        renderCachedHistory();
    }
    function loadHistory() {
        /* 2026-11-09 批62 回归修复：空基址守卫必须先于身份探测——
         * APK 未配对时连 /api/identity/status 也不许发（netfix 铁律：
         * 空基址零请求）。探测失败=访客路径（绝不静默拉历史）。 */
        renderCachedHistory();   /* 成功路径重入=幂等（真消息在则跳过） */
        if (!BASE && inApk() && !RELAY.on) { return; }
        /* P0 红线：未验证 creator=绝不发历史请求。访客路径：清聊天 DOM
         * （零残留）+欢迎气泡+强制配对门。身份探测异步化后经 .then 接续，
         * 探测失败=访客路径（绝不静默拉历史）。 */
        ensureIdentityBeforeHistory().then(function (ok) {
            if (ok === 'unknown') {
                console.info('[history] 身份未知（探测失败）——等待可用通道后自动补拉');
                /* 12-11 本地化人话（老板口径「联网功能说人话不白屏」）：连不上电脑
                 * 就直说，骨架不转圈假等；通道恢复后的自动补拉会清掉本提示。 */
                clearHistorySkeleton();
                var s0 = streamEl();
                if (s0 && !s0.querySelector('.msg-row')) {
                    var off = document.createElement('div');
                    off.id = 'offlineHistoryNote';
                    off.style.cssText = 'margin:24px 8px;padding:14px;border:1px solid var(--border,#e0e4ec);'
                        + 'border-radius:12px;background:var(--bg-drawer,#fafafa);'
                        + 'color:#6b7280;font-size:14px;line-height:1.7;';
                    off.textContent = '这是联网功能，现在用不了——连上电脑后，聊天记录会自动出现在这里。';
                    s0.appendChild(off);
                }
                return;
            }
            if (ok === false) {
                var s0 = streamEl();
                if (s0) { while (s0.firstChild) { s0.removeChild(s0.firstChild); } }
                renderWelcomeIfEmpty();
                console.info('[history] 访客身份——历史已隔离（仅造物主可见）');
                CONN.identityCreator = false;
                updateConnAndRender();   /* visitor 态由渲染器建门 */
                return;
            }
            loadHistoryAfterIdentityCheck();
        });
    }

    function loadHistoryAfterIdentityCheck() {
        if (historyLoaded || historyLoading) { return; }
        if (!BASE && inApk() && !RELAY.on) { return; }
        /* M2.10.7 队长令（晨间 key=no 白屏案）：等密钥≠错误——中继已连但
         * 会话密钥未到（电脑端离线/握手未完成），此刻拉历史必被 tunnelFetch
         * 前置检查拒绝并往 vConsole 糊 Error。握手完成（wave_ack 处理器）
         * 会自动补拉历史，这里静默等待即可。 */
        if (RELAY.on && !RELAY.sessionKey) {
            console.info('[history] 等待电脑下发密钥——握手完成后自动补拉聊天记录');
            return;
        }
        /* M2.10.2 队长令：历史渲染与探活彻底解绑——不等 health 结果，
         * 直接 fire-and-forget 发 history 请求，拿到 200 立刻渲染 DOM。 */
        historyLoading = true;
        var histTimeout = setTimeout(function () { historyLoading = false; }, 8000);
        fetch(BASE + '/api/history').then(function (r) {
                console.log('[history] HTTP 状态:', r.status, 'ok:', r.ok, '有json:', typeof r.json);
                return r.json();
            })
            .then(function (res) {
                historyLoading = false;
                console.log('[history] 响应:', JSON.stringify(res).substring(0, 200),
                            '| code=' + (res && res.code), '| data=' + !!res, '| messages=' + (res && res.data && res.data.messages ? res.data.messages.length : 'N/A'));
                /* M2.10.8 队长令：强类型校验——messages 非数组（null/对象/字符串）
                 * 一律按空处理绝不进循环（not iterable 崩溃根治）；异常与真空
                 * 都给欢迎气泡，绝不把空屏/报错留给用户。 */
                var msgs = (res && res.code === 200 && res.data
                            && Array.isArray(res.data.messages)) ? res.data.messages : null;
                if (!msgs) {
                    console.warn('[history] 响应异常或 messages 非数组（code='
                        + (res && res.code) + '）——按空历史渲染欢迎气泡');
                    renderWelcomeIfEmpty();
                    return;
                }
                historyLoaded = true;
                clearHistorySkeleton();
                /* 2026-12-03：缓存节点退役 + 快照最新 50 条供下次离线先行渲染 */
                var _cached = document.querySelectorAll('.mCachedMsg');
                for (var _ci = 0; _ci < _cached.length; _ci++) { _cached[_ci].remove(); }
                var _offNote = document.getElementById('offlineHistoryNote');
                if (_offNote) { _offNote.remove(); }   /* 12-11：离线提示随真历史到达退役 */
                try { localStorage.setItem('xj3_history_cache_v1',
                    JSON.stringify(msgs.slice(-50))); } catch (_ce) { /* 配额满=忽略 */ }
                historyAll = msgs;
                historyRendered = 0;
                var n = historyAll.length;
                if (n === 0) {
                    clearHistorySkeleton();
                    renderWelcomeIfEmpty();
                    console.log('[history] 历史为空——欢迎气泡上屏');
                    return;
                }
                var wOld = document.getElementById('mWelcome');
                if (wOld) { wOld.remove(); }   /* 真历史到来=欢迎气泡退役 */
                var start = Math.max(0, n - HIST_PAGE_SIZE);
                historyRendered = n - start;
                var frag = document.createDocumentFragment();
                if (start > 0) { frag.appendChild(buildHistMoreBtn(start)); }
                for (var i = start; i < n; i++) { frag.appendChild(histRowEl(historyAll[i])); }
                var s = streamEl();
                if (!s) {
                    /* M2.10.6 队长令：streamEl 为 null 也不能静默——暴力找容器 */
                    console.error('[history] streamEl()=null！mStream 不在 DOM？尝试 querySelector 兜底');
                    s = document.querySelector('#mStream') || document.querySelector('.stream')
                        || document.querySelector('main');
                    if (!s) {
                        console.error('[history] 所有容器选择器均 null——DOM 结构异常');
                        return;
                    }
                    console.log('[history] 兜底容器找到:', s.tagName, s.id || s.className);
                }
                if (s.firstChild) { s.insertBefore(frag, s.firstChild); }
                else { s.appendChild(frag); }
                followIfPinned();
                console.log('[history] 渲染完成：' + historyRendered + ' 条已插入 DOM，容器子节点=' + s.children.length);
            })
            .catch(function (err) {
                historyLoading = false;
                var em = err && err.message ? err.message : String(err);
                if (em.indexOf('隧道未就绪') >= 0) {
                    /* M2.10.7：等待态误入（2s 强刷/竞态）——不算错误，
                     * 握手完成后 wave_ack 处理器会自动补拉，绝不糊 Error。 */
                    console.warn('[history] 隧道未就绪（等待电脑下发密钥中），握手后自动补拉');
                    return;
                }
                /* M2.10.6 队长令：catch 绝不静默——打出完整错误+暴力兜底
                 * M2.10.8：错误只进 vConsole（红墙已拆），屏幕上给欢迎气泡兜底 */
                console.error('[history] 渲染异常：', em,
                              err && err.stack ? '\n' + String(err.stack).substring(0, 400) : '');
                clearHistorySkeleton();
                toast('聊天记录加载失败，重试中', true);   /* 批195-B：门已关，失败用轻提示 */
                renderWelcomeIfEmpty();
                /* 暴力兜底：如果拿到了数据但正常渲染失败，用 innerHTML 硬塞 */
                if (historyAll && historyAll.length > 0) {
                    var s2 = document.getElementById('mStream');
                    if (s2 && s2.children.length === 0) {
                        console.warn('[history] 暴力兜底：innerHTML 硬塞第一句');
                        var first = historyAll[historyAll.length - 1];
                        var who = first && first.role === 'user' ? '你' : '小橘';
                        var txt = (first && first.content || '').substring(0, 100);
                        s2.innerHTML = '<div style="padding:12px;margin:8px;border-radius:12px;'
                            + 'background:' + (who === '你' ? '#e0e7ff' : '#f0fdf4') + '">'
                            + '<b>' + who + '：</b>' + txt + '</div>'
                            + '<div style="text-align:center;color:#9ca3af;font-size:12px;padding:8px">'
                            + '⚠ 渲染异常，已暴力兜底显示最后一条（共' + historyAll.length + '条）</div>';
                    }
                }
            });
    }

    function loadEarlierHistory() {
        /* 顶部「加载更早」：prepend 一页（50 条）+滚动锚定补偿。 */
        if (!historyAll || !historyRendered) { return; }
        var n = historyAll.length;
        var remaining = n - historyRendered;
        if (remaining <= 0) { return; }
        var count = Math.min(HIST_PAGE_SIZE, remaining);
        var start = n - historyRendered - count;
        var s = streamEl();
        if (!s) { return; }
        var btn = document.getElementById(HIST_MORE_ID);
        var oldHeight = s.scrollHeight, oldTop = s.scrollTop;
        var frag = document.createDocumentFragment();
        for (var i = start; i < start + count; i++) { frag.appendChild(histRowEl(historyAll[i])); }
        if (btn && btn.parentNode && btn.parentNode.parentNode) {
            /* 新行插在按钮行之前（按钮永远置顶，更早内容从其下生长） */
            btn.parentNode.parentNode.insertBefore(frag, btn.parentNode);
        } else {
            s.insertBefore(frag, s.firstChild);
        }
        historyRendered += count;
        var left = n - historyRendered;
        if (left > 0 && btn) {
            btn.textContent = histMoreLabel(left);
        } else if (btn && btn.parentNode) {
            btn.parentNode.remove();   /* 翻完=按钮整行退役 */
        }
        /* 滚动锚定：补偿 prepend 增量，用户视口停在原内容上（绝不跳顶）。 */
        s.scrollTop = oldTop + (s.scrollHeight - oldHeight);
    }

    /* ==================== 11. 事件总线（拷贝自 console.js initUiEvents L4457：
     *                        bus_reply L4497 + collab_msg L4526 的移动端形态） ==================== */
    function initUiEvents() {
        if (typeof EventSource !== 'function') { return; }
        /* 排雷批：指数退避重连（2s 起、30s 封顶+抖动）——多 tab/后台线程
         * 同时连 /api/events 时不再以固定 3s 硬重试打后端；恢复即清退避。 */
        var es = null;
        var esBackoff = 2000;
        var esTimer = null;
        function esConnect() {
            /* 空基址守卫（netfix）：APK 内 SSE 同样吃资产服务器劫持的亏
             * （200+HTML→es.onerror→被反复打回离线，探活偶然通过也会被
             * 打穿）——BASE 空时不建连；配对成功即 reload 重建。
             * M2：中继模式不建 SSE——隧道为 op:http 请求-响应型，长挂流
             * 不适配（聊天/历史经隧道已覆盖；bus_reply/HITL 推送本批明示
             * 不入隧道，回复本体仍在 chatStream 响应里，不丢）。 */
            if ((!BASE && inApk()) || RELAY.on) { return; }
            es = new EventSource(BASE + '/api/events');
            es.onopen = function () {
                esBackoff = 2000;         /* 恢复清退避 */
                linkCheck();
            };
            es.onerror = function () {
                setConnState(false);      /* SSE 断=连接异常，横幅示警 */
                try { es.close(); } catch (e) { /* 忽略 */ }
                es = null;
                if (esTimer) { clearTimeout(esTimer); }
                var delay = esBackoff + Math.floor(Math.random() * 800);
                esBackoff = Math.min(30000, esBackoff * 2);
                esTimer = setTimeout(esConnect, delay);
            };
            es.addEventListener('bus_reply', busReplyHandler);
            es.addEventListener('collab_msg', collabMsgHandler);
            es.addEventListener('owner_whisper', function (ev) {
                /* 哇塞第一枪（2026-11-28）：主动关怀直达——SSE 命名事件
                 * owner_whisper（proactive.notify_owner ④ 发布）。渲染成
                 * 机器人气泡+轻前缀，避免与正常聊天回复混淆；
                 * bus_reply/collab_msg 既有逻辑一字不动。 */
                var d = null;
                try { d = JSON.parse(ev.data); } catch (e) { d = null; }
                var t = (d && (d.text || d.reply)) || '';
                if (!t) { return; }
                appendBotMessage('（小橘悄悄说）' + t);
            });
            es.addEventListener('phone_push', function (ev) {
                /* 电脑→手机推送（2026-12-01 演示点）：控制台点一下，手机弹出来 */
                var d = null;
                try { d = JSON.parse(ev.data); } catch (e) { d = null; }
                var t = (d && d.text) || '';
                if (!t) { return; }
                appendBotMessage('（电脑推来的）' + t);
            });
        }
        var busReplyHandler = function (ev) {
            try {
                var d = JSON.parse(ev.data);
                if (d && d.reply) { appendBotMessage(d.reply, d.source); }
            } catch (e) { /* 坏帧丢弃 */ }
        };
        var collabMsgHandler = function (ev) {
            try {
                var m = JSON.parse(ev.data);
                if (m && m.hitl) { renderHitlCard(m); }
            } catch (e) { /* 坏帧丢弃 */ }
        };
        esConnect();
    }

    /* ==================== 12. HITL 确认卡（镜像 console.js renderCollabMsg L4542 /
     *                        sendCollab L4663；移动端=老板手机审批面） ==================== */
    function renderHitlCard(m) {
        var options = (m.options && m.options.length) ? m.options
            : ['同意', '驳回', '暂缓', '修改方案'];
        var summary = String(m.summary || m.preview || '小橘请求确认').slice(0, 120);
        var row = el('div', 'msg-row msg-row--them');
        var card = el('div', 'hitl-card');
        card.setAttribute('role', 'group');
        card.setAttribute('aria-label', '操作确认卡');
        var head = el('div', 'hitl-head');
        head.innerHTML = ICON_CLIP;
        head.appendChild(el('span', 'hitl-title', '⏸ 需要老板确认'));
        card.appendChild(head);
        card.appendChild(el('p', 'hitl-summary', summary));
        var actions = el('div', 'hitl-actions');
        var done = false;

        function settle() {
            done = true;
            Array.prototype.forEach.call(actions.querySelectorAll('button'), function (b) {
                b.disabled = true;
            });
            customInput.disabled = true;
        }
        function sendCollab(text) {
            if (done) { return; }
            settle();
            fetch(BASE + '/api/collab/send', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ text: text })   /* 契约=body.text（桌面 sendCollab 同款） */
            }).then(function (r) { return r.json(); })
                .then(function (j) {
                    var ok = j && (j.code === 200 || j.code === 0);
                    card.appendChild(el('div', 'hitl-result',
                        ok ? '✅ 已写回总线，等待小橘执行' : '❌ 写回失败，请到桌面控制台处理'));
                })
                .catch(function () {
                    card.appendChild(el('div', 'hitl-result', '❌ 网络异常，请重试或到桌面处理'));
                });
            followIfPinned();
        }
        options.forEach(function (opt) {
            var b = el('button', 'hitl-btn');
            b.type = 'button';
            if (opt === '同意') { b.className += ' hitl-btn--approve'; }
            if (opt === '驳回') { b.className += ' hitl-btn--reject'; }
            b.innerHTML = (opt === '同意' ? ICON_CHECK : (opt === '驳回' ? ICON_X : ''))
                + '<span>' + escapeHtml(opt) + '</span>';
            b.addEventListener('click', function () {
                sendCollab('选择了：' + opt + ' — ' + summary.slice(0, 60));
            });
            actions.appendChild(b);
        });
        card.appendChild(actions);
        var customInput = el('input', 'hitl-input');
        customInput.type = 'text';
        customInput.placeholder = '自定义回复（可选）…';
        customInput.setAttribute('aria-label', '自定义回复');
        customInput.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') {
                var v = customInput.value.trim();
                if (v) { sendCollab('自定义指令：' + v); }
            }
        });
        card.appendChild(customInput);
        row.appendChild(card);
        streamAppend(row);
        followIfPinned();
    }

    /* ==================== 12b. HITL 待确认卡（阶段3：手机高危操作确认终端）
     * 数据源：GET /api/hitl/pending（脱敏：工具名/目标末级名/到期/args_digest/
     * nonce/ticket——绝无命令原文与完整参数）。允许=调既有 __xj3HitlConfirm
     * 签名提交 /api/hitl/confirm（零新协议）；拒绝=本地拒（不签名），桌面侧
     * 票据由超时链自动作废并留痕（agent_events）。四态：待决/展开/临期变色/
     * 超时自动拒；撤回=清单里消失即卡转「已失效」。 */
    var ICON_SHIELD = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M12 8v4"/><path d="M12 16h.01"/></svg>';
    var ICON_CHEV = '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>';
    var hitlCards = {};          /* nonce -> {settle} 存活待决卡 */
    var hitlHandled = {};        /* nonce -> 1 已决（不再弹） */
    var hitlPollTimer = null;
    var HITL_CARD_TTL = 30000;   /* 卡 30 秒不决=自动拒绝（桌面票据另有超时链） */
    var HITL_RING_C = 100.53;    /* 2πr, r=16 */

    (function hitlSheetStyles() {
        if (document.getElementById('hitlSheetStyle')) { return; }
        var s = document.createElement('style');
        s.id = 'hitlSheetStyle';
        s.textContent =
            '.hitl-sheet-root{position:fixed;left:0;right:0;bottom:0;z-index:1000001;display:flex;flex-direction:column;gap:8px;padding:0 10px 12px;pointer-events:none;}'
            + '.hitl-sheet{pointer-events:auto;background:var(--bg-card,#fff);border-radius:16px;box-shadow:0 -4px 24px rgba(0,0,0,.18);padding:14px;animation:hitlUp .25s ease;}'
            + '@keyframes hitlUp{from{transform:translateY(30px);opacity:0}to{transform:none;opacity:1}}'
            + '.hitl-sheet-head{display:flex;align-items:center;gap:8px;color:#1a7f4b;}'
            + '.hitl-sheet-title{font-weight:700;font-size:15px;flex:1;}'
            + '.hitl-ring{position:relative;width:40px;height:40px;flex:0 0 auto;}'
            + '.hitl-ring-bg{stroke:#e5e7eb;fill:none;}'
            + '.hitl-ring-fg{stroke:#1a7f4b;stroke-linecap:round;fill:none;}'
            + '.hitl-ring-num{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:700;color:#1a7f4b;}'
            + '.hitl-sheet.is-warn .hitl-ring-fg{stroke:#d97706;}'
            + '.hitl-sheet.is-warn .hitl-ring-num{color:#d97706;}'
            + '.hitl-sheet-tool{font-size:20px;font-weight:800;margin:10px 0 4px;word-break:break-all;}'
            + '.hitl-sheet-prev{font-size:12px;color:#6b7280;cursor:pointer;text-decoration:underline dotted;margin-bottom:4px;display:flex;align-items:center;gap:4px;}'
            + '.hitl-sheet-detail{display:none;font-family:ui-monospace,Consolas,monospace;font-size:11px;background:#f6f7f9;border-radius:8px;padding:8px;white-space:pre-wrap;word-break:break-all;margin:0 0 6px;}'
            + '.hitl-sheet-target{font-size:12px;color:#374151;margin-bottom:10px;word-break:break-all;}'
            + '.hitl-sheet-actions{display:flex;gap:10px;}'
            + '.hitl-sheet-btn{flex:1;display:flex;align-items:center;justify-content:center;gap:6px;padding:12px 0;font-size:16px;font-weight:700;border-radius:12px;border:2px solid transparent;background:transparent;}'
            + '.hitl-sheet-btn--deny{border-color:#9ca3af;color:#374151;}'
            + '.hitl-sheet-btn--allow{background:#1a7f4b;color:#fff;}'
            + '.hitl-sheet-btn:disabled{opacity:.5;}'
            + '.hitl-sheet-result{margin-top:10px;font-size:13px;color:#374151;}'
            + '.hitl-sheet.is-settled{opacity:.88;}';
        document.head.appendChild(s);
    })();

    function hitlSheetRoot() {
        var root = document.getElementById('hitlSheetRoot');
        if (!root) {
            root = el('div', 'hitl-sheet-root');
            root.id = 'hitlSheetRoot';
            document.body.appendChild(root);
        }
        return root;
    }

    function buildHitlCard(item) {
        var sheet = el('div', 'hitl-sheet');
        sheet.setAttribute('role', 'alertdialog');
        sheet.setAttribute('aria-label', '小橘请求授权');
        var head = el('div', 'hitl-sheet-head');
        head.innerHTML = ICON_SHIELD;
        head.appendChild(el('span', 'hitl-sheet-title', '小橘请求授权'));
        var ring = el('div', 'hitl-ring');
        ring.innerHTML = '<svg viewBox="0 0 40 40" width="40" height="40">'
            + '<circle class="hitl-ring-bg" cx="20" cy="20" r="16" stroke-width="4"></circle>'
            + '<circle class="hitl-ring-fg" cx="20" cy="20" r="16" stroke-width="4" transform="rotate(-90 20 20)"></circle></svg>';
        var ringFg = ring.querySelector('.hitl-ring-fg');
        ringFg.style.strokeDasharray = String(HITL_RING_C);
        var ringNum = el('span', 'hitl-ring-num', '30');
        ring.appendChild(ringNum);
        head.appendChild(ring);
        sheet.appendChild(head);
        sheet.appendChild(el('div', 'hitl-sheet-tool', String(item.tool || '未知工具')));
        var prev = el('div', 'hitl-sheet-prev');
        prev.innerHTML = ICON_CHEV + '<span>票据信息（脱敏，点开看）</span>';
        var detail = el('pre', 'hitl-sheet-detail', '');
        detail.textContent = 'tool: ' + String(item.tool || '') + '\n'
            + 'args_digest: ' + String(item.args_digest || '') + '\n'
            + 'target: ' + String(item.target || '（无路径类参数）') + '\n'
            + 'exp: ' + new Date((item.exp || 0) * 1000).toLocaleTimeString() + '\n'
            + 'nonce: ' + String(item.nonce || '').slice(0, 8) + '…';
        prev.addEventListener('click', function () {
            var open = detail.style.display !== 'none';
            detail.style.display = open ? 'none' : 'block';
        });
        sheet.appendChild(prev);
        sheet.appendChild(detail);
        sheet.appendChild(el('div', 'hitl-sheet-target',
            '目标位置：' + (item.target || '未提供（详见桌面）')));
        var result = el('div', 'hitl-sheet-result', '');
        var actions = el('div', 'hitl-sheet-actions');
        var btnDeny = el('button', 'hitl-sheet-btn hitl-sheet-btn--deny');
        btnDeny.type = 'button';
        btnDeny.innerHTML = ICON_X + '<span>拒绝</span>';
        var btnAllow = el('button', 'hitl-sheet-btn hitl-sheet-btn--allow');
        btnAllow.type = 'button';
        btnAllow.innerHTML = ICON_CHECK + '<span>允许</span>';
        actions.appendChild(btnDeny);
        actions.appendChild(btnAllow);
        sheet.appendChild(actions);
        sheet.appendChild(result);

        var done = false;
        var ttl = Math.min(HITL_CARD_TTL,
            Math.max(3000, (item.ttl_left || 30) * 1000));
        var start = Date.now();
        var deadline = start + ttl;
        var cdTimer = null;
        function settle(text, out) {
            if (done) { return; }
            done = true;
            if (cdTimer) { clearInterval(cdTimer); cdTimer = null; }
            hitlHandled[item.nonce] = 1;
            delete hitlCards[item.nonce];
            btnAllow.disabled = true;
            btnDeny.disabled = true;
            result.textContent = text;
            sheet.classList.add('is-settled');
            sheet.classList.remove('is-warn');
            setTimeout(function () {
                if (sheet.parentNode) { sheet.parentNode.removeChild(sheet); }
            }, 4000);
        }
        btnDeny.addEventListener('click', function () {
            settle('🚫 已拒绝，该请求不会执行（桌面侧票据将超时作废并留痕）');
        });
        btnAllow.addEventListener('click', function () {
            if (done) { return; }
            var fn = window.__xj3HitlConfirm;
            if (typeof fn !== 'function') {
                result.textContent = '❌ 签名能力未就绪（旧包或浏览器形态），请到桌面确认';
                return;
            }
            btnAllow.disabled = true;
            result.textContent = '… 正在签名提交…';
            Promise.resolve(fn(item.nonce, item.ticket)).then(function (j) {
                if (j && j.ok === false) {
                    btnAllow.disabled = false;
                    result.textContent = '❌ 签名失败：' + String(j.error || '未知') + '，可重试';
                    return;
                }
                if (j && j.code === 200 && j.data && j.data.state === 'executed') {
                    settle('✅ 已允许，小橘正在执行');
                } else {
                    btnAllow.disabled = false;
                    result.textContent = '❌ 桌面未放行：'
                        + String((j && j.data && j.data.message)
                            || ('code=' + (j && j.code))) + '，可重试';
                }
            }).catch(function (e) {
                btnAllow.disabled = false;
                result.textContent = '❌ 网络异常：'
                    + String((e && e.message) || '请检查连接') + '，可重试';
            });
        });
        function tick() {
            if (done) { return; }
            var left = deadline - Date.now();
            if (left <= 0) {
                settle('⏱ 30 秒未确认，已自动拒绝');
                return;
            }
            if (left <= 10000) { sheet.classList.add('is-warn'); }
            var ratio = Math.max(0, left / ttl);
            ringFg.style.strokeDashoffset = String(HITL_RING_C * (1 - ratio));
            ringNum.textContent = String(Math.ceil(left / 1000));
        }
        tick();
        cdTimer = setInterval(tick, 250);
        hitlSheetRoot().appendChild(sheet);
        return { settle: settle, nonce: item.nonce };
    }

    function hitlPollOnce() {
        if (typeof fetch !== 'function') { return; }
        fetch(BASE + '/api/hitl/pending', { cache: 'no-store' })
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (j) {
                var data = j && j.data;
                if (!data || !data.items) { return; }
                var alive = {};
                data.items.forEach(function (it) { alive[it.nonce] = it; });
                /* 撤回/失效检测：存活卡不在最新清单=桌面已处理或已超时 */
                Object.keys(hitlCards).forEach(function (n) {
                    if (!alive[n]) {
                        var c = hitlCards[n];
                        if (c && typeof c.settle === 'function') {
                            c.settle('请求已失效（桌面已撤销或已处理）');
                        }
                    }
                });
                data.items.forEach(function (it) {
                    if (hitlHandled[it.nonce] || hitlCards[it.nonce]) { return; }
                    hitlCards[it.nonce] = buildHitlCard(it);
                });
            })
            .catch(function () { /* 轮询失败静默：卡自带 30s 超时兜底 */ });
    }

    function startHitlPoll() {
        if (hitlPollTimer) { return; }
        hitlPollOnce();
        hitlPollTimer = setInterval(hitlPollOnce, 3000);
    }
    startHitlPoll();

    /* ==================== 12c. 租约灰字（阶段4：手机端「拼桌子」状态行）
     * 落点=抽屉底部一行灰字（控制台侧 console.js:5118 已接，手机端此前空白；
     * console.js 归属纪律：本 Bot 不改生产 console.js）。三态硬红线：
     * 有租约/无租约/取不到（可重试）——不许白屏不许空行。 */
    (function () {
        function leaseStyles() {
            if (document.getElementById('mLeaseStyle')) { return; }
            var s = document.createElement('style');
            s.id = 'mLeaseStyle';
            s.textContent =
                '.drawer-lease{font-size:12px;color:#9ca3af;padding:10px 16px;'
                + 'border-top:1px solid var(--line,#eee);line-height:1.5;word-break:break-all;}'
                + '.drawer-lease.is-busy{color:#d97706;}'
                + '.drawer-lease button{background:none;border:1px solid #d1d5db;'
                + 'border-radius:8px;color:#374151;font-size:12px;padding:2px 10px;margin-left:6px;}';
            document.head.appendChild(s);
        }
        function leaseLine() {
            var line = document.getElementById('mLeaseLine');
            if (!line) {
                line = el('div', 'drawer-lease');
                line.id = 'mLeaseLine';
                /* 抽屉底部=nav 之后追加；找不到 nav 就挂抽屉根（桩环境兜底） */
                var nav = drawer.querySelector('.drawer-nav');
                (nav || drawer).appendChild(line);
            }
            return line;
        }
        function refreshLease() {
            var line = leaseLine();
            if (typeof fetch !== 'function') { return; }
            fetch(BASE + '/api/lease/status', { cache: 'no-store' })
                .then(function (r) { return r.ok ? r.json() : null; })
                .then(function (j) {
                    var d = j && j.data;
                    if (!d || typeof d.text !== 'string' || !d.text) { throw new Error('bad payload'); }
                    line.textContent = d.text;
                    line.classList.toggle('is-busy', !!(d && d.active));
                })
                .catch(function () {
                    line.textContent = '租约状态取不到';
                    var b = el('button', '', '重试');
                    b.type = 'button';
                    b.addEventListener('click', function () {
                        line.textContent = '… 正在重新查询…';
                        refreshLease();
                    });
                    line.appendChild(b);
                });
        }
        window.__xj3RefreshLease = refreshLease;
        function boot() {
            leaseStyles();
            refreshLease();
            if (!window.__mLeaseTimer) {
                window.__mLeaseTimer = setInterval(refreshLease, 60000);
            }
        }
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', boot);
        } else {
            boot();
        }
    })();

    /* ==================== 12d. 疲劳弱提示（阶段4 轻量版：只观察不判定）
     * 采集三样、全部本地（localStorage）、绝不外传、绝不记录按键内容：
     * ① 聊天输入框按键间隔（只存毫秒数字，不碰 e.key/e.value）
     * ② 本次会话可见累计时长  ③ 切出/切回次数（visibilitychange 只计数）
     * 输出=弱观察文案（「比平时慢一些/切得很频繁」），禁止结论式判定
     * （疲劳度百分比/你累了），一天最多 1 条，不打断对话、零弹窗。 */
    (function () {
        var LS_BASE = 'xj3_fatigue_baseline';
        var LS_DAY = 'xj3_fatigue_lastday';
        var typing = [];            /* 本会话按键间隔样本（ms 数字） */
        var lastKey = 0;
        var visCount = 0;           /* 切出/切回次数 */
        var visMs = 0;              /* 可见累计时长 */
        var lastVis = document.visibilityState === 'visible' ? Date.now() : 0;
        var fired = false;

        function loadBase() {
            try { return JSON.parse(localStorage.getItem(LS_BASE) || '{}'); }
            catch (e) { return {}; }
        }
        function median(arr) {
            if (!arr.length) { return 0; }
            var a = arr.slice().sort(function (x, y) { return x - y; });
            var m = Math.floor(a.length / 2);
            return a.length % 2 ? a[m] : Math.round((a[m - 1] + a[m]) / 2);
        }
        function today() {
            var d = new Date();
            return String(d.getFullYear()) + String(d.getMonth() + 1) + String(d.getDate());
        }
        /* 基线同日冻结：一天只滚动一次（当天首次 maybeCheck 时），当日判定
         * 全程用冻结名——若每轮滚动，持续慢打字会把基线逐轮抬到当前值，
         * 「今天比平时慢」在观察窗(30 分钟)内就永不成立（合成证明实测踩到）。 */
        var dayKey = today();
        function showTip(text) {
            if (fired) { return; }
            try {
                if (localStorage.getItem(LS_DAY) === today()) { return; }
                localStorage.setItem(LS_DAY, today());
            } catch (e) { return; }
            fired = true;
            var tip = el('div', 'fatigue-tip', text);
            tip.style.cssText = 'font-size:12px;color:#6b7280;background:#f6f7f9;'
                + 'border-radius:10px;padding:8px 12px;margin:6px 10px;text-align:center;';
            var feed = document.getElementById('mFeed') || document.body;
            feed.insertBefore(tip, feed.firstChild);
            setTimeout(function () {
                if (tip.parentNode) { tip.parentNode.removeChild(tip); }
            }, 60000);
        }
        function maybeCheck() {
            if (fired) { return; }
            var base = loadBase();
            var med = median(typing);
            var visMin = Math.round(visMs / 60000);
            /* 触发门槛保守：样本足、明显偏离自己基线、当天首条。
             * 注意顺序：先用「旧基线」判偏离，再滚动更新基线——
             * 若先更新后判断，基线会被当次会话样本一路抬高，
             * 持续慢打字永远追平基线，「比平时慢」永不触发（合成证明实测踩到）。 */
            if (typing.length >= 30 && base.typing_median
                    && med > base.typing_median * 1.5 && visMin >= 30) {
                showTip('今天打字比平时慢一些，歇一会儿再继续');
                return;
            }
            if (visCount >= 15 && base.switch_typical
                    && visCount > base.switch_typical * 1.5) {
                showTip('这一小时切进切出挺频繁，注意休息');
                return;
            }
            if (typing.length >= 30 && med > 0 && base.baseline_day !== dayKey) {
                base.typing_median = base.typing_median
                    ? Math.round(base.typing_median * 0.8 + med * 0.2) : med;
                base.baseline_day = dayKey;
                base.updated = Date.now();
                try { localStorage.setItem(LS_BASE, JSON.stringify(base)); } catch (e) { /* 忽略 */ }
            }
            if (visCount >= 4 && base.switch_day !== dayKey) {
                base.switch_typical = base.switch_typical
                    ? Math.round(base.switch_typical * 0.8 + visCount * 0.2) : visCount;
                base.switch_day = dayKey;
                try { localStorage.setItem(LS_BASE, JSON.stringify(base)); } catch (e) { /* 忽略 */ }
            }
        }
        function bindTyping() {
            var input = document.getElementById('mInput');
            if (!input) { return; }
            input.addEventListener('keydown', function () {
                var now = Date.now();
                if (lastKey && now - lastKey < 3000) { typing.push(now - lastKey); }
                if (typing.length > 200) { typing.shift(); }   /* 只留最近样本 */
                lastKey = now;
            });
        }
        document.addEventListener('visibilitychange', function () {
            var now = Date.now();
            if (document.visibilityState === 'visible') {
                visCount++;
                lastVis = now;
            } else if (lastVis) {
                visMs += now - lastVis;
                lastVis = 0;
                maybeCheck();
            }
        });
        setInterval(function () {
            if (lastVis) { visMs += Date.now() - lastVis; lastVis = Date.now(); }
            maybeCheck();
        }, 300000);   /* 每 5 分钟静默自查，绝不弹窗打断 */
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', bindTyping);
        } else {
            bindTyping();
        }
    })();

    /* ==================== 6.5 面板系统（MA2.1：抽屉条目的真实去处） ====================
     * 待办=真实列表（/api/todos + done/reopen）；快捷指令=chip 直发；
     * 连接设置=连接信息+刷新+清缓存；关于=版本+免责。 */
    function handleNav(nav) {
        if (nav === 'chat') { closePanel(); return; }
        openPanel(nav);
    }

    var panel = $('#mPanel');
    var panelTitle = $('#mPanelTitle');
    var panelBody = $('#mPanelBody');
    var panelBack = $('#mPanelBack');
    if (panelBack) { panelBack.addEventListener('click', closePanel); }

    function openPanel(nav) {
        if (!panel) { return; }
        panel.hidden = false;
        var titles = { todo: '待办', quick: '快捷指令', mesh: '多端调度',
                       ir: '家电控制',
                       settings: '连接设置', about: '关于',
                       pcfiles: '电脑文件' };
        panelTitle.textContent = titles[nav] || '';
        panelBody.textContent = '';
        if (nav === 'todo') { renderTodoPanel(panelBody); }
        else if (nav === 'quick') { renderQuickPanel(panelBody); }
        else if (nav === 'mesh') { renderMeshPanel(panelBody); }
        else if (nav === 'ir') {
            /* 批T9：悬浮圆钮退役——IR 渲染器由文件尾 IrRemote IIFE 提供；
             * 无红外插件（浏览器/桩环境）= 人话提示，绝不白板 */
            if (typeof window.__xj3RenderIr === 'function') {
                window.__xj3RenderIr(panelBody);
            } else {
                panelBody.appendChild(el('div', 'panel-hint',
                    '这台手机没有红外硬件/插件——家电控制在带红外的手机上可用'));
            }
        }
        else if (nav === 'settings') { renderSettingsPanel(panelBody); }
        else if (nav === 'about') { renderAboutPanel(panelBody); }
        else if (nav === 'pcfiles') { renderPcFilesPanel(panelBody); }
    }

    function closePanel() {
        if (panel) { panel.hidden = true; panelBody.textContent = ''; }
    }

    function toast(text, isError) {
        var t = el('div', 'toast' + (isError ? ' toast--err' : ''), text);
        document.body.appendChild(t);
        setTimeout(function () { t.classList.add('is-shown'); }, 30);
        setTimeout(function () {
            t.classList.remove('is-shown');
            setTimeout(function () { t.remove(); }, 300);
        }, 2600);
    }
    window.__xj3Toast = toast;   /* M2.10.9 跨 IIFE 桥：dev 暗门在兄弟作用域，toast 必须经此（旧暗门 toast 从未生效的真根） */

    /* ---- M2.5 待办三组抽屉（今天/进行中/已完成，队长令） ----
     * 分组=纯函数（零后端改动，用既有字段）：已完成=status≠pending；未完成按
     * created_at（SQLite CURRENT_TIMESTAMP=UTC）换算本地日——今天创建→「今天」
     * 组（todos schema 无到期字段，「今日到期」口径不适用，挂账），否则→「进行中」。
     * 红线：①组头=组名+数量徽标（今天=橙红/进行中=蓝/已完成=灰，微信未读红点风）
     * ②已完成默认收起 ③勾选完成→300ms 掉落动画挪入已完成组+徽标同步
     * ④性能=DocumentFragment 整组批量挂载+收起组零 DOM（展开才建）+PERF_TAG。 */
    var TODO_GROUP_DEFS = [
        { key: 'today', label: '今天', badge: 'todo-badge--today', openByDefault: true },
        { key: 'ongoing', label: '进行中', badge: 'todo-badge--ongoing', openByDefault: true },
        { key: 'done', label: '已完成', badge: 'todo-badge--done', openByDefault: false },
    ];
    var PERF_TAG = 'xj3-m25-perf-docfrag-lazy';   /* 性能标记（打包三道闸特征码） */
    var TODO_ANIM_MS = 300;                       /* 掉落/落位动画时长 */
    var ICON_CHEV_TODO = '<svg class="todo-chevron" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="9 6 15 12 9 18"/></svg>';

    function localYmd(d) {
        return d.getFullYear() + '-' + (d.getMonth() + 1 < 10 ? '0' : '') + (d.getMonth() + 1)
            + '-' + (d.getDate() < 10 ? '0' : '') + d.getDate();
    }

    function todoGroupKey(t, todayYmd) {
        if (!t) { return 'ongoing'; }
        if (t.status !== 'pending') { return 'done'; }
        /* created_at=UTC"YYYY-MM-DD HH:MM:SS"——补 Z 换算本地日再比对；
         * 解析失败归「进行中」（绝不静默丢条目）。 */
        var raw = String(t.created_at || '');
        var d = null;
        if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(raw)) {
            var iso = raw.replace(' ', 'T');
            if (!/Z$|[+\-]\d{2}:?\d{2}$/.test(raw)) { iso += 'Z'; }
            d = new Date(iso);
        }
        return (d && !isNaN(d.getTime()) && localYmd(d) === todayYmd) ? 'today' : 'ongoing';
    }

    function groupTodos(todos, nowTs) {
        var todayYmd = localYmd(new Date(nowTs === undefined ? Date.now() : nowTs));
        var groups = { today: [], ongoing: [], done: [] };
        (todos || []).forEach(function (t) {
            groups[todoGroupKey(t, todayYmd)].push(t);
        });
        return groups;
    }

    var todoPanelState = { open: { today: true, ongoing: true, done: false } };

    function refreshTodoBadge(entry) {
        if (!entry.badge) { return; }
        entry.badge.textContent = String(entry.items.length);
        entry.badge.classList.toggle('todo-badge--zero', !entry.items.length);
    }

    function buildTodoGroupHead(entry, ctx) {
        var g = entry.def;
        var head = el('button', 'todo-group-head');
        head.type = 'button';
        var open = !!todoPanelState.open[g.key];
        if (open) { head.classList.add('is-open'); }
        head.setAttribute('aria-expanded', String(open));
        var badge = el('span', 'todo-badge ' + g.badge);
        entry.badge = badge;
        head.appendChild(el('span', 'todo-group-title', g.label));
        head.appendChild(badge);
        head.insertAdjacentHTML('beforeend', ICON_CHEV_TODO);
        refreshTodoBadge(entry);
        head.addEventListener('click', function () { toggleTodoGroup(entry, ctx); });
        entry.wrap.appendChild(head);
    }

    function buildTodoGroupItems(entry, ctx) {
        /* 按需渲染：仅在组展开时调用（收起组零 DOM 红线）；
         * DocumentFragment 整组一次挂载=单 reflow（100+条不卡顿红线）。
         * M2.7⑥：行=todo-swipe 包装层（手势壳+行本体），点击/右滑共用
         * onTodoRowClick 完成链，左滑走 onTodoSwipeDelete 删除链。 */
        var g = entry.def;
        var listEl = el('div', 'todo-items');
        entry.listEl = listEl;
        var frag = document.createDocumentFragment();
        entry.items.forEach(function (t) {
            frag.appendChild(todoItemEl(t, g.key === 'done',
                function (row) { onTodoRowClick(row, t, entry, ctx); },
                function (wrap) { onTodoSwipeDelete(wrap, t, entry); }));
        });
        listEl.appendChild(frag);
        entry.wrap.appendChild(listEl);
    }

    function toggleTodoGroup(entry, ctx) {
        var g = entry.def;
        var open = !todoPanelState.open[g.key];
        todoPanelState.open[g.key] = open;
        var head = entry.wrap.querySelector('.todo-group-head');
        if (head) {
            head.classList.toggle('is-open', open);
            head.setAttribute('aria-expanded', String(open));
        }
        if (open && !entry.listEl) { buildTodoGroupItems(entry, ctx); }   /* 展开才建 DOM */
        if (entry.listEl) { entry.listEl.hidden = !open; }
    }

    function todoRowEl(t, done, onClick) {
        /* 行本体（button）：点击=完成/恢复；M2.7⑥ 手势由外层 todo-swipe
         * 包装层承担（左滑删除/右滑完成），行元素自身零改动。 */
        var row = el('button', 'todo-row' + (done ? ' todo-row--done' : ''));
        row.type = 'button';
        row.appendChild(el('span', 'todo-dot'));
        row.appendChild(el('span', 'todo-text', String(t.content || t.text || t.title || '')));
        if (t.priority) { row.appendChild(el('span', 'todo-pri', String(t.priority))); }
        /* 2026-12-03 依赖骨架占位：行内「等 N 项 / 2/5」灰字标记
         * （字段只在 ?view=next 数据里出现，普通列表零影响）。 */
        if (t.deps_total > 0) {
            var mark = t.deps_blocked > 0
                ? '等 ' + t.deps_blocked + ' 项'
                : t.deps_done + '/' + t.deps_total;
            row.appendChild(el('span', 'todo-dep-mark', mark));
        }
        if (onClick) { row.addEventListener('click', function () { onClick(row); }); }
        return row;
    }

    /* ==================== M2.7⑥ 待办手势（队长令：左滑删除/右滑完成） ====================
     * 结构：.todo-swipe（overflow 裁剪层+定位壳）> 两个 hint 层（左=红删除/
     * 右=绿完成，随滑动渐显）+ .todo-row 本体（跟手 translateX，阻尼封顶
     * 120px）。判定：横向位移 ≥60px 且 |dx|>|dy|（竖滚不劫持）；松手才提交
     * （ onDelete/完成 复用既有回执链），不足阈值弹回。与抽屉动画协同：
     * 右滑完成=is-dropping 掉落+is-landing 落位（与点击同路）；左滑删除=
     * is-deleting 左滑出+淡出后整包装层退役。 */
    var SWIPE_COMMIT_PX = 60;      /* 提交阈值 */
    var SWIPE_SLOP_PX = 10;        /* 起手判定死区（防竖滚误触） */
    var SWIPE_DRAG_MAX_PX = 120;   /* 跟手位移封顶（阻尼感） */
    var ICON_TRASH = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>';

    function bindTodoSwipe(wrap, row, onCommit) {
        var sx = 0, sy = 0, dx = 0, dragging = false, horiz = null;
        function reset() {
            dragging = false; horiz = null; dx = 0;
            row.style.transform = '';
            wrap.classList.remove('is-swipe-del', 'is-swipe-done');
        }
        wrap.addEventListener('touchstart', function (e) {
            if (e.touches.length !== 1) { reset(); return; }
            sx = e.touches[0].clientX; sy = e.touches[0].clientY;
            dragging = true; horiz = null; dx = 0;
            row.style.transition = 'none';       /* 跟手期去过渡 */
        }, { passive: true });
        wrap.addEventListener('touchmove', function (e) {
            if (!dragging) { return; }
            var t = e.touches[0];
            dx = t.clientX - sx;
            var dy = t.clientY - sy;
            if (horiz === null) {
                if (Math.abs(dx) < SWIPE_SLOP_PX && Math.abs(dy) < SWIPE_SLOP_PX) { return; }
                horiz = Math.abs(dx) > Math.abs(dy);
            }
            if (!horiz) { return; }              /* 竖滚交还系统 */
            if (e.cancelable) { e.preventDefault(); }   /* 横滑锁定（阻竖滚抢走） */
            var clamped = Math.max(-SWIPE_DRAG_MAX_PX, Math.min(SWIPE_DRAG_MAX_PX, dx));
            row.style.transform = 'translateX(' + clamped + 'px)';
            wrap.classList.toggle('is-swipe-del', dx < -SWIPE_SLOP_PX);
            wrap.classList.toggle('is-swipe-done', dx > SWIPE_SLOP_PX);
        }, { passive: false });
        function end() {
            if (!dragging) { return; }
            row.style.transition = '';
            var committed = null;
            if (horiz && dx <= -SWIPE_COMMIT_PX) {
                row.classList.add('is-deleting');       /* 左滑出+淡出 */
                committed = 'del';
            } else if (horiz && dx >= SWIPE_COMMIT_PX) {
                committed = 'done';                     /* 右滑=完成/恢复（与点击同路） */
            }
            reset();
            if (committed && onCommit) { onCommit(committed); }
        }
        wrap.addEventListener('touchend', end);
        wrap.addEventListener('touchcancel', reset);
    }

    function todoItemEl(t, done, onRowClick, onSwipeDelete) {
        var row = todoRowEl(t, done, null);
        var wrap = el('div', 'todo-swipe');
        wrap.dataset.todoId = String(t.id);
        var delHint = el('div', 'todo-swipe-hint todo-swipe-hint--del');
        delHint.innerHTML = ICON_TRASH + '<span>删除</span>';
        var doneHint = el('div', 'todo-swipe-hint todo-swipe-hint--done');
        doneHint.innerHTML = ICON_CHECK + '<span>' + (done ? '恢复' : '完成') + '</span>';
        wrap.appendChild(delHint);
        wrap.appendChild(doneHint);
        wrap.appendChild(row);
        if (onRowClick) {
            row.addEventListener('click', function () { onRowClick(row); });
        }
        bindTodoSwipe(wrap, row, function (dir) {
            if (dir === 'del') {
                if (onSwipeDelete) { onSwipeDelete(wrap); }
            } else if (onRowClick) {
                onRowClick(row);
            }
        });
        return wrap;
    }

    /* M2.7⑦ 时间戳防冲突（五雷之三）：todos 写族请求带 ts（客户端时钟，
     * 毫秒）——服务端 last-write-wins 显式化（旧写 409 人话提示），双端
     * 同时改同一条不再后写静默覆盖先写。 */
    function todoPost(id, action, cb) {
        fetch(BASE + '/api/todos/' + id + '/' + action, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ ts: Date.now() })
        })
            .then(function (r) { return r.json(); })
            .then(function (j) {
                if (j && j.code === 200) { cb(null, j); }
                else { cb((j && j.error) || '操作失败'); }
            })
            .catch(function () { cb('网络异常'); });
    }

    function todoDelete(id, cb) {
        /* 删除=DELETE + ?ts=（服务端 M2.7 LWW 门同族）。中继隧道 op 契约
         * 只载 GET/POST——隧道态删除会被 tunnelFetch 拒绝，如实报人话
         * （2026-12-03 跨网络一体化后删除经中继不支持即如实报错）。 */
        fetch(BASE + '/api/todos/' + id + '?ts=' + Date.now(), { method: 'DELETE' })
            .then(function (r) { return r.json(); })
            .then(function (j) {
                if (j && j.code === 200) { cb(null); }
                else { cb((j && j.error) || '删除失败'); }
            })
            .catch(function (e) {
                var msg = (e && e.message) || '';
                cb(msg.indexOf('GET/POST') !== -1
                    ? '中继隧道暂不支持删除' : '网络异常');
            });
    }

    function onTodoRowClick(row, t, entry, ctx) {
        var wrap = row.closest ? row.closest('.todo-swipe') : null;
        if (row.dataset.busy || (wrap && wrap.dataset.busy)) { return; }   /* 点击/左滑/右滑互斥 */
        var toDone = entry.def.key !== 'done';
        row.dataset.busy = '1';
        if (toDone) { row.classList.add('is-dropping'); }   /* 300ms 掉落动画（正反馈） */
        todoPost(t.id, toDone ? 'done' : 'reopen', function (err) {
            if (err) {
                row.classList.remove('is-dropping');
                delete row.dataset.busy;
                toast(err, true);
                return;
            }
            setTimeout(function () {          /* 掉落动画走完再挪窝（300ms） */
                row.classList.remove('is-dropping');
                delete row.dataset.busy;
                moveTodoRow(row, t, entry, ctx, toDone);
            }, toDone ? TODO_ANIM_MS : 0);
        });
    }

    function onTodoSwipeDelete(wrap, t, entry) {
        /* 左滑删除（M2.7⑥）：is-deleting 滑出动画+DELETE?ts=（M2.7⑦），
         * 回执成功才移除（徽标-1+整包装层退役）；失败=弹回+人话 toast。 */
        var row0 = wrap.querySelector('.todo-row');
        if (wrap.dataset.busy || (row0 && row0.dataset.busy)) { return; }
        wrap.dataset.busy = '1';
        todoDelete(t.id, function (err) {
            delete wrap.dataset.busy;
            if (err) {
                wrap.classList.remove('is-deleting');
                var row = wrap.querySelector('.todo-row');
                if (row) { row.classList.remove('is-deleting'); }
                toast(err, true);
                return;
            }
            var i = entry.items.indexOf(t);
            if (i >= 0) { entry.items.splice(i, 1); }
            refreshTodoBadge(entry);          /* 徽标 -1 */
            if (wrap.parentNode) { wrap.parentNode.removeChild(wrap); }
            toast('已删除待办');
        });
    }

    function moveTodoRow(row, t, fromEntry, ctx, toDone) {
        t.status = toDone ? 'done' : 'pending';
        var toKey = toDone ? 'done' : todoGroupKey(t, localYmd(new Date()));
        var toEntry = ctx.groups[toKey];
        var i = fromEntry.items.indexOf(t);
        if (i >= 0) { fromEntry.items.splice(i, 1); }
        toEntry.items.unshift(t);
        refreshTodoBadge(fromEntry);          /* 旧组徽标 -1 */
        refreshTodoBadge(toEntry);            /* 新组徽标 +1 */
        var wrap = row.closest ? row.closest('.todo-swipe') : null;   /* M2.7⑥：退役整个手势包装层 */
        var retire = wrap || row;
        if (retire.parentNode) { retire.parentNode.removeChild(retire); }
        /* 目标组收起=零 DOM 纪律：只退役行+徽标计数；展开=落入组顶+落位动画。
         * 落位件=新建行（绑定目标组闭包）——复用旧行会带着旧组的点击闭包
         * （旧组 key 已失真，再点一次=同根重复完成实锤），必须重建。 */
        if (todoPanelState.open[toKey] && toEntry.listEl) {
            var newWrap = todoItemEl(t, toDone,
                function (r2) { onTodoRowClick(r2, t, toEntry, ctx); },
                function (w2) { onTodoSwipeDelete(w2, t, toEntry); });
            toEntry.listEl.insertBefore(newWrap, toEntry.listEl.firstChild);
            var newRow = newWrap.querySelector('.todo-row');
            newRow.classList.add('is-landing');
            setTimeout(function () { newRow.classList.remove('is-landing'); }, TODO_ANIM_MS + 20);
        }
    }

    var todoNextMobile = false;   /* 批203：「接下来」只读视图开关（面板会话级） */
    function appendTodoRetry(body, msg) {
        /* 批T9：加载失败不再是死端——失败文案 + 「点我重试」chip（重启窗口/
         * 弱网瞬断一键恢复，不再只能杀 App 重开） */
        body.appendChild(el('div', 'panel-hint', msg || '待办加载失败'));
        var retry = el('button', 'quick-chip', '点我重试');
        retry.type = 'button';
        retry.addEventListener('click', function () { renderTodoPanel(body); });
        body.appendChild(retry);
    }
    function renderTodoPanel(body) {
        body.textContent = '加载中…';
        var chipRow = el('div', 'panel-hint');
        var chip = el('button', 'quick-chip',
            todoNextMobile ? '看全部待办' : '只看接下来能做的');
        chip.type = 'button';
        chip.addEventListener('click', function () {
            todoNextMobile = !todoNextMobile;
            renderTodoPanel(body);
        });
        chipRow.appendChild(chip);
        body.appendChild(chipRow);
        fetch(BASE + (todoNextMobile ? '/api/todos?view=next' : '/api/todos'),
              { _xj3TimeoutMs: 15000 }).then(function (r) { return r.json(); })
            .then(function (res) {
                body.textContent = '';
                if (!res || res.code !== 200 || !res.data || !res.data.todos) {
                    appendTodoRetry(body);
                    return;
                }
                var todos = res.data.todos || [];
                if (!todos.length) {
                    body.appendChild(el('div', 'panel-hint',
                        todoNextMobile ? '现在没有能做的——等前置完成后再来看。'
                        : '待办清单是空的——对我说"记个待办"就行。'));
                    return;
                }
                var groups = groupTodos(todos, Date.now());
                body.dataset.perf = PERF_TAG;
                var ctx = { body: body, groups: {} };
                var frag = document.createDocumentFragment();   /* 整面板单次挂载 */
                TODO_GROUP_DEFS.forEach(function (g) {
                    var wrap = el('div', 'todo-group');
                    wrap.dataset.group = g.key;
                    var entry = { def: g, wrap: wrap, items: groups[g.key], badge: null, listEl: null };
                    ctx.groups[g.key] = entry;
                    frag.appendChild(wrap);
                    buildTodoGroupHead(entry, ctx);
                    if (todoPanelState.open[g.key]) { buildTodoGroupItems(entry, ctx); }
                });
                body.appendChild(frag);
            })
            .catch(function () {
                /* 12-11 本地化人话：未连电脑=这是联网功能（老板口径），给重试 chip */
                body.textContent = '';
                var msg = (typeof isLinked === 'function' && isLinked())
                    ? '待办加载失败（网络异常）'
                    : '这是联网功能，现在用不了——连上电脑后恢复';
                appendTodoRetry(body, msg);
            });
    }

    /* ---- 快捷指令面板：chip 直发（对齐桌面 PLUGIN_QUICK_ACTIONS 可用子集）
     * [M5-1 预砍降级]（架构 8.2 ①）：股票/骰子属低频娱乐类，撤一级入口
     * 改语音可达（点麦克风说"帮我选股"/"掷骰子"即达，链路未删零功能损失）。
     * 保留记个待办/系统自检两个高频实用项。 ---- */
    function renderQuickPanel(body) {
        body.appendChild(el('div', 'panel-hint', '点一下=直接对小橘说这句话：'));
        body.appendChild(el('div', 'panel-hint',
            '选股、掷骰子等娱乐指令请按麦克风语音说出（如"帮我选股"）。'));
        var grid = el('div', 'quick-grid');
        [
            { label: '记个待办', text: '帮我记个待办：' },
            { label: '系统自检', text: '系统自检' },
        ].forEach(function (q) {
            var chip = el('button', 'quick-chip', q.label);
            chip.type = 'button';
            chip.addEventListener('click', function () {
                closePanel();
                if (q.text.endsWith('：')) {
                    input.value = q.text;      /* 需要补内容的指令：填入输入框 */
                    input.focus();
                    autoGrow();
                    refreshSend();
                } else {
                    sendMessage(q.text);       /* 完整指令：直接发 */
                }
            });
            grid.appendChild(chip);
        });
        body.appendChild(grid);
    }

    /* ---- M4 多端调度面板（批58：一句话自动派发——老板说人话，系统拆活、
     * 选设备、派发、回报全自动；手动按钮退役。复用既有 panel、hitl 样式类） ---- */
    function renderMeshPanel(body) {
        body.textContent = '加载中…';
        fetch(BASE + '/api/mesh/devices').then(function (r) { return r.json(); })
            .then(function (res) {
                body.textContent = '';
                var devs = (res && res.data && res.data.devices) || [];
                /* 一句话派活（自动拆解+自动选设备） */
                var cmdCard = el('div', 'panel-card');
                cmdCard.appendChild(el('div', 'panel-line', '跟小橘说一句话（自动派活）：'));
                var input = el('input', 'hitl-input');
                input.type = 'text';
                input.placeholder = '例：看下温度 / 30分钟后提醒我喝水 / 明天8点提醒我开会';
                input.maxLength = 120;
                cmdCard.appendChild(input);
                var sendBtn = el('button', 'panel-btn', '派活');
                sendBtn.type = 'button';
                sendBtn.addEventListener('click', function () {
                    autoDispatchTask(sendBtn, input);
                });
                cmdCard.appendChild(sendBtn);
                input.addEventListener('keydown', function (e) {
                    if (e.key === 'Enter') autoDispatchTask(sendBtn, input);
                });
                cmdCard.appendChild(el('div', 'panel-hint',
                    '会：查温度/负载/内存 · X分钟后提醒我 · 明天X点提醒我 · 推送消息。不会的会直说，不装懂。'));
                body.appendChild(cmdCard);
                body.appendChild(el('div', 'panel-hint', '在线设备（活由小橘自动挑着派）：'));
                if (!devs.length) {
                    body.appendChild(el('div', 'panel-hint', '暂无注册设备（设备上线后自动出现）。'));
                } else {
                    devs.forEach(function (d) {
                        var card = el('div', 'panel-card');
                        var name = String(d.device || '未命名设备');
                        var caps = (d.caps_effective && d.caps_effective.length)
                            ? d.caps_effective : (d.caps_registered || []);
                        card.appendChild(el('div', 'panel-line',
                            name + ' · ' + (d.online ? '在线' : '离线')
                            + ' · 能力：' + (caps.length ? caps.join('/') : '无')));
                        body.appendChild(card);
                    });
                }
                /* 最近任务（任务全景，仅列最近 5 条） */
                body.appendChild(el('div', 'panel-hint', '最近任务：'));
                var taskBox = el('div', 'panel-card');
                taskBox.appendChild(el('div', 'panel-line', '加载中…'));
                body.appendChild(taskBox);
                fetch(BASE + '/api/mesh/tasks').then(function (r) { return r.json(); })
                    .then(function (tres) {
                        taskBox.textContent = '';
                        var tasks = (tres && tres.data && tres.data.tasks) || [];
                        if (!tasks.length) {
                            taskBox.appendChild(el('div', 'panel-line', '暂无任务。'));
                            return;
                        }
                        tasks.slice(-5).reverse().forEach(function (t) {
                            taskBox.appendChild(el('div', 'panel-line',
                                String(t.cap || '?') + ' · ' + String(t.status || '?')
                                + ' · ' + String(t.task_id || '')));
                        });
                    })
                    .catch(function () { taskBox.textContent = '最近任务加载失败'; });
            })
            .catch(function () { body.textContent = '设备列表加载失败（网络异常）'; });
    }

    function autoDispatchTask(btn, input) {
        /* 一句话自动派发：立刻「派活中…」→ 人话回执 toast；403 人话指引。
         * 回执后 2.5s 刷新最近任务（能看到新任务进队列）。 */
        var text = String(input.value || '').trim();
        if (!text) { toast('先跟小橘说句话'); return; }
        var old = btn.textContent;
        btn.disabled = true;
        input.disabled = true;
        btn.textContent = '派活中…';
        fetch(BASE + '/api/mesh/auto_dispatch', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                text: text,
                idempotency_key: 'phone-' + Date.now() + '-' + Math.floor(Math.random() * 1000)
            })
        }).then(function (r) {
            return r.json().then(function (res) { return { status: r.status, res: res }; });
        }).then(function (out) {
            btn.disabled = false;
            input.disabled = false;
            btn.textContent = old;
            if (out.status === 403) {
                toast('当前是访客设备，需重新扫码配对造物主设备', true);
            } else if (out.res && out.res.code === 200) {
                var data = out.res.data || {};
                toast(data.reply || '已派活');
                if (data.parsed_count > 0) input.value = '';
                setTimeout(function () {
                    var panel = document.querySelector('[data-panel="mesh"]');
                    if (panel) renderMeshPanel(panel);
                }, 2500);
            } else {
                toast('派活失败：' + ((out.res && out.res.error) || ('HTTP ' + out.status)), true);
            }
        }).catch(function () {
            btn.disabled = false;
            input.disabled = false;
            btn.textContent = old;
            toast('派活失败（网络异常）', true);
        });
    }

    /* ==================== 为什么只用云端（批205：手机端全部走云端） ====================
     * 老板口径（2026-12-06 改）：**每次打开 App 都弹**（启动后 800ms，不等连接），
     * 卡片两个动作——「知道了」只关这一次下次还弹；「不再提醒」写标记永久
     * 不自动弹（设置页入口随时可再看）。底部滑出、非模态、不挡聊天与输入框。 */
    var CLOUD_EXPLAIN_MUTED = 'xj3_cloud_explain_muted';
    function showCloudExplainCard() {
        if (document.getElementById('mCloudExplain')) { return; }
        var sheet = el('div');
        sheet.id = 'mCloudExplain';
        sheet.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:99990;'
            + 'background:#fff;border-radius:16px 16px 0 0;'
            + 'padding:18px 18px calc(14px + env(safe-area-inset-bottom));'
            + 'box-shadow:0 -6px 24px rgba(0,0,0,.18);'
            + 'transform:translateY(105%);transition:transform .28s ease;';
        var title = el('div', null, '小橘手机版为什么只用云端');
        title.style.cssText = 'font-size:15px;font-weight:700;margin-bottom:8px;';
        sheet.appendChild(title);
        var body = el('div');
        body.style.cssText = 'font-size:13px;line-height:1.8;color:#374151;';
        body.appendChild(el('div', null,
            '手机能塞下的模型太小（1.5B～3B），它容易一本正经地编，而且跑一会儿就发烫、卡顿。'));
        body.appendChild(el('div', null,
            '与其给你一个「说得像真的一样」其实在瞎猜的助手，不如把回答交给云端——联网时它跟电脑上一样靠谱。'));
        body.appendChild(el('div', null,
            '断网时小橘只能查你已经存下的记忆，不会硬编话来糊弄你。'));
        sheet.appendChild(body);
        var hint = el('div', null, '设置里随时能再看：为什么手机版只用云端');
        hint.style.cssText = 'font-size:12px;color:#9ca3af;margin-top:8px;';
        sheet.appendChild(hint);
        function closeSheet() {
            sheet.style.transform = 'translateY(105%)';
            setTimeout(function () { sheet.remove(); }, 300);
        }
        var okBtn = el('button', 'panel-btn', '知道了');
        okBtn.type = 'button';
        okBtn.style.cssText = 'margin-top:10px;width:100%;min-height:42px;';
        okBtn.addEventListener('click', closeSheet);   /* 只关这次：下次打开还弹 */
        sheet.appendChild(okBtn);
        var muteBtn = el('button', 'panel-btn panel-btn--warn', '不再提醒');
        muteBtn.type = 'button';
        muteBtn.style.cssText = 'margin-top:8px;width:100%;min-height:38px;font-size:13px;';
        muteBtn.addEventListener('click', function () {
            try { localStorage.setItem(CLOUD_EXPLAIN_MUTED, '1'); } catch (e) { /* 忽略 */ }
            closeSheet();
        });
        sheet.appendChild(muteBtn);
        document.body.appendChild(sheet);
        setTimeout(function () { sheet.style.transform = 'translateY(0)'; }, 30);
    }
    function maybeShowCloudExplain() {
        /* 每次启动都调（init 尾部）；「不再提醒」标记在位=静默返回 */
        try {
            if (localStorage.getItem(CLOUD_EXPLAIN_MUTED) === '1') { return; }
        } catch (e) { return; }
        showCloudExplainCard();
    }

    /* ---- 连接设置面板 ---- */
    function renderSettingsPanel(body) {
        body.textContent = '';
        var info = el('div', 'panel-card');
        info.appendChild(el('div', 'panel-line', '连接地址：' + (BASE || '同源（当前页面托管地址）')));
        var online = isLinked() ? '已连接' : '重连中';   /* 批197c：唯一判据 */
        info.appendChild(el('div', 'panel-line', '连接状态：' + online));
        body.appendChild(info);
        var addrWrap = el('div', 'panel-card');
        addrWrap.appendChild(el('div', 'panel-line', '中继地址（扫码自动填入；手填请用你自己的中继地址）：'));
        var addrInput = el('input', 'hitl-input');
        addrInput.type = 'text';
        addrInput.value = BASE;
        addrInput.placeholder = '留空=同源';
        addrInput.setAttribute('aria-label', '服务器地址');
        addrWrap.appendChild(addrInput);
        var saveBtn = el('button', 'panel-btn', '保存地址并重连');
        saveBtn.type = 'button';
        saveBtn.addEventListener('click', function () {
            var v = addrInput.value.trim().replace(/\/+$/, '');
            try { localStorage.setItem('xj3_mobile_base', v); } catch (e) { /* 忽略 */ }
            location.reload();
        });
        addrWrap.appendChild(saveBtn);
        body.appendChild(addrWrap);
        /* ---- M2 中继模式区：开关+中继地址+状态（localStorage 新键
         * xj3_relay_url / xj3_relay_on，无历史旧键零迁移） ---- */
        body.appendChild(renderRelaySection());
        var pair = el('button', 'panel-btn', '扫码配对 / 重连主机');
        pair.type = 'button';
        pair.addEventListener('click', function () { showPairGate(); });
        body.appendChild(pair);
        var act = el('button', 'panel-btn', '立即检测连接');
        act.type = 'button';
        act.addEventListener('click', function () {
            linkCheck();
            toast('已发起连接检测');
        });
        body.appendChild(act);
        var clear = el('button', 'panel-btn panel-btn--warn', '清除本页数据并刷新');
        clear.type = 'button';
        clear.addEventListener('click', function () {
            try { localStorage.clear(); sessionStorage.clear(); } catch (e) { /* 忽略 */ }
            location.reload();
        });
        /* ---- 批206d：意识包（离线记忆；原生 SoulPack 插件；SAF 选文件
         * 零存储权限——Android 10+ 禁止按绝对路径读 /sdcard，实测 EACCES） ---- */
        var soulCard = el('div', 'panel-card');
        soulCard.appendChild(el('div', 'panel-line', '意识包（离线记忆 · 原生插件）'));
        var soulPickBtn = el('button', 'panel-btn', '选择意识包文件');
        soulPickBtn.type = 'button';
        soulCard.appendChild(soulPickBtn);
        var soulPicked = el('div', 'panel-hint', '未选择文件');
        soulCard.appendChild(soulPicked);
        var soulPw = el('input', 'hitl-input');
        soulPw.type = 'password';
        soulPw.placeholder = '导出时设的口令（不保存）';
        soulCard.appendChild(soulPw);
        var soulMsg = el('div', 'panel-hint',
            '点「选择意识包文件」→ 系统选择器里选电脑导出的 .xj3soul'
            + ' → 输口令 → 导入。口令只用一次，不保存。');
        soulCard.appendChild(soulMsg);
        var soulBtn = el('button', 'panel-btn', '导入意识包');
        soulBtn.type = 'button';
        var pickedUri = null;
        soulBtn.addEventListener('click', function () {
            var sp = window.Capacitor && window.Capacitor.Plugins
                && window.Capacitor.Plugins.SoulPack;
            if (!sp) { toast('需在手机 APP 里使用（浏览器无原生存储）', true); return; }
            if (!pickedUri || !soulPw.value) {
                toast('先选文件再填口令', true);
                return;
            }
            soulBtn.disabled = true;
            soulMsg.textContent = '正在导入（流式解密，稍等）…';
            sp.importPack({ uri: pickedUri, passphrase: soulPw.value })
                .then(function (ret) {
                    soulBtn.disabled = false;
                    soulPw.value = '';
                    soulMsg.textContent = '已导入 ' + ret.count + ' 条记忆'
                        + (ret.earliest ? ('（' + ret.earliest + ' → ' + ret.latest + '）') : '')
                        + '。原始包可自行删除，这里可随时清除已导入数据。';
                })
                .catch(function (e) {
                    soulBtn.disabled = false;
                    soulMsg.textContent = '导入失败：' + (e && e.message ? e.message : e);
                });
        });
        soulPickBtn.addEventListener('click', function () {
            var sp = window.Capacitor && window.Capacitor.Plugins
                && window.Capacitor.Plugins.SoulPack;
            if (!sp || !sp.pickPack) {
                toast('需在手机 APP 里使用（浏览器无系统文件选择）', true);
                return;
            }
            soulPickBtn.disabled = true;
            sp.pickPack({}).then(function (ret) {
                soulPickBtn.disabled = false;
                if (ret && ret.canceled) {
                    soulPicked.textContent = '未选择文件';
                    return;
                }
                if (ret && ret.uri) {
                    pickedUri = ret.uri;
                    soulPicked.textContent = '已选择：' + (ret.name || 'soul.xj3soul');
                    toast('文件已选，填口令后点「导入意识包」');
                }
            }).catch(function (e) {
                soulPickBtn.disabled = false;
                toast('选择失败：' + (e && e.message ? e.message : e), true);
            });
        });
        soulCard.appendChild(soulBtn);
        var soulSearchInp = el('input', 'hitl-input');
        soulSearchInp.type = 'text';
        soulSearchInp.placeholder = '关键词（离线搜已有记忆，不做语义）';
        soulCard.appendChild(soulSearchInp);
        var soulSearchBtn = el('button', 'panel-btn', '搜索记忆');
        soulSearchBtn.type = 'button';
        soulSearchBtn.addEventListener('click', function () {
            var sp = window.Capacitor && window.Capacitor.Plugins
                && window.Capacitor.Plugins.SoulPack;
            if (!sp) { toast('需在手机 APP 里使用', true); return; }
            if (!soulSearchInp.value.trim()) { toast('先填关键词', true); return; }
            soulSearchBtn.disabled = true;
            sp.searchMemory({ keyword: soulSearchInp.value.trim(), limit: 50 })
                .then(function (ret) {
                    soulSearchBtn.disabled = false;
                    soulCard.querySelectorAll('.soul-hit').forEach(function (n) { n.remove(); });
                    var sum = el('div', 'panel-hint soul-hit',
                        '命中 ' + ret.count + ' 条'
                        + (ret.truncated ? ('（已截断 ' + ret.truncated + ' 条）') : ''));
                    soulCard.appendChild(sum);
                    ret.hits.forEach(function (h) {
                        var line = el('div', 'panel-hint soul-hit',
                            (h.created_at || '') + ' ｜ ' + h.text);
                        line.style.wordBreak = 'break-all';
                        soulCard.appendChild(line);
                    });
                })
                .catch(function (e) {
                    soulSearchBtn.disabled = false;
                    toast('检索失败：' + (e && e.message ? e.message : e), true);
                });
        });
        soulCard.appendChild(soulSearchBtn);
        var soulClear = el('button', 'panel-btn panel-btn--warn', '清除已导入意识');
        soulClear.type = 'button';
        soulClear.addEventListener('click', function () {
            var sp = window.Capacitor && window.Capacitor.Plugins
                && window.Capacitor.Plugins.SoulPack;
            if (!sp) { return; }
            sp.clearMemory({}).then(function () {
                toast('已清除手机上的已导入记忆');
                soulCard.querySelectorAll('.soul-hit').forEach(function (n) { n.remove(); });
            });
        });
        soulCard.appendChild(soulClear);
        body.appendChild(soulCard);
        body.appendChild(clear);
        var whyBtn = el('button', 'panel-btn', '为什么手机版只用云端');
        whyBtn.type = 'button';
        whyBtn.addEventListener('click', function () { showCloudExplainCard(); });
        body.appendChild(whyBtn);
        body.appendChild(el('div', 'panel-hint',
            '说明：默认经同源/局域网直连主机；跨公网场景启用上方中继模式（加密隧道）。'));
    }

    /* ---- M4 关于页身份状态条（微信「登录设备管理」式一行标注 + 小字灰显来源） ----
     * 数据优先 GET /api/identity/status；失败/离线按本地 identity_id 兜底并
     * 明确标注「未校验」，离线绝不显示误导性的 LV4。只读、无权限标签。 */
    function appendIdentityStatus(card) {
        var line = el('div', 'panel-line', '当前身份：正在校验…');
        /* P0 文案治谎（2026-11-09）：默认写「未配对」——只有拿到服务端
         * 「creator」实锤才许出现「扫码配对」字样；访客/未校验绝不撒谎。 */
        var hint = el('div', 'panel-hint', '凭证：未配对 · 最近同步：—');
        card.appendChild(line);
        card.appendChild(hint);
        var stamp = function () {
            var d = new Date();
            return ('0' + d.getHours()).slice(-2) + ':'
                 + ('0' + d.getMinutes()).slice(-2) + ':'
                 + ('0' + d.getSeconds()).slice(-2);
        };
        var fallback = function () {
            var id = '';
            try { id = String(localStorage.getItem('xj3_identity_id') || '').trim(); }
            catch (e) { id = ''; }
            var creator = !!(id && id === CREATOR_ID_FALLBACK);
            /* 离线/未校验：绝不出现 LV4 字样，避免误导 */
            line.textContent = creator ? '当前身份：造物主设备（用户XUN，未校验）'
                                       : '当前身份：访客设备（未配对/未校验）';
            hint.textContent = creator ? '凭证：扫码配对（未校验） · 最近同步：未同步'
                                       : '凭证：未配对 · 最近同步：未同步';
        };
        fetch(BASE + '/api/identity/status').then(function (r) { return r.json(); })
            .then(function (res) {
                if (!res || res.code !== 200 || !res.data) { fallback(); return; }
                var d = res.data;
                if (d.level === 'creator') {
                    line.textContent = '当前身份：LV4 造物主设备（' + (d.title || '用户XUN') + '）';
                    hint.textContent = '凭证：扫码配对（已校验） · 最近同步：' + stamp();
                } else {
                    /* 访客=如实说未配对——「扫码配对」四个字只属于造物主设备 */
                    line.textContent = '当前身份：访客设备（未配对）';
                    hint.textContent = '凭证：未配对（需扫码取得造物主凭证） · 最近同步：' + stamp();
                }
            })
            .catch(fallback);
    }

    /* ---- 关于面板 ---- */
    /* M2.7 版本治理（AGENTS.md 立宪）：UI 只展示清晰大版本（Mobile vX.Y.Z），
     * versionCode 机械递增与展示版本解耦——常量已上移至文件头（安装域钥匙
     * 同源，2026-11-09 P0 修复），此处直接引用。 */
    function renderAboutPanel(body) {
        body.textContent = '加载中…';
        fetch(BASE + '/api/status').then(function (r) { return r.json(); })
            .then(function (res) {
                body.textContent = '';
                var v = (res && res.data && res.data.version) || '未知';
                var card = el('div', 'panel-card');
                appendIdentityStatus(card);
                card.appendChild(el('div', 'panel-line', '小橘3号 移动端'));
                card.appendChild(el('div', 'panel-line', APP_VERSION));   /* 2026-11-10 命名纪律：常量即全名「小橘3号手机端 v[版本]」，禁止重复前缀 */
                card.appendChild(el('div', 'panel-hint', '连点上方版本行 7 次可开启诊断模式（vConsole）'));
                card.appendChild(el('div', 'panel-line', '小橘3号 v' + v));
                card.appendChild(el('div', 'panel-line', '定位：本地个人辅助 AI 管家'));
                body.appendChild(card);
                body.appendChild(el('div', 'panel-hint',
                    '⚠️ 免责提示：自动化操作可能存在误差，重要文件请提前备份。'));
            })
            .catch(function () {
                body.textContent = '';
                var card = el('div', 'panel-card');   /* 离线也亮 App 版本（本地常量） */
                appendIdentityStatus(card);
                card.appendChild(el('div', 'panel-line', '小橘3号 移动端'));
                card.appendChild(el('div', 'panel-line', APP_VERSION));
                card.appendChild(el('div', 'panel-hint', '连点上方版本行 7 次可开启诊断模式（vConsole）'));
                body.appendChild(card);
                body.appendChild(el('div', 'panel-hint', '版本信息获取失败（离线？）'));
            });
    }

    /* ==================== 6.6 语音输入（MA2.1：麦克风必须活） ====================
     * getUserMedia 权限申请 → MediaRecorder 录音 → POST /api/stt/transcribe
     * （PyAV 解码+Whisper，与桌面 STT 同门槛）→ 文字填入输入框（可改后发送）。 */
    var mediaStream = null;
    var mediaRecorder = null;
    var chunks = [];

    function setMicRecording(on) {
        micBtn.classList.toggle('mic-rec', on);
        micBtn.setAttribute('aria-label', on ? '停止录音' : '语音输入');
    }

    function bindMic() {
        micBtn.addEventListener('click', function () {
            if (mediaRecorder && mediaRecorder.state === 'recording') {
                mediaRecorder.stop();          /* 停止→转写→填输入框 */
                return;
            }
            if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
                toast('当前环境不支持麦克风（需 HTTPS/权限）', true);
                return;
            }
            navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
                mediaStream = stream;
                try {
                    mediaRecorder = new MediaRecorder(stream);
                } catch (e) {
                    toast('录音器初始化失败：' + e.message, true);
                    stream.getTracks().forEach(function (t) { t.stop(); });
                    return;
                }
                chunks = [];
                mediaRecorder.ondataavailable = function (e) {
                    if (e.data && e.data.size) { chunks.push(e.data); }
                };
                mediaRecorder.onstop = function () {
                    mediaStream.getTracks().forEach(function (t) { t.stop(); });
                    setMicRecording(false);
                    var blob = new Blob(chunks, { type: mediaRecorder.mimeType || 'audio/webm' });
                    if (blob.size < 1000) { toast('录音太短', true); return; }
                    toast('转写中…');
                    var fd = new FormData();
                    fd.append('audio', blob, 'voice.webm');
                    fetch(BASE + '/api/stt/transcribe', { method: 'POST', body: fd })
                        .then(function (r) { return r.json(); })
                        .then(function (j) {
                            if (j && j.code === 200) {
                                var text = (j.data && j.data.text) || '';
                                if (text) {
                                    input.value = (input.value ? input.value + ' ' : '') + text;
                                    input.focus();
                                    autoGrow();
                                    refreshSend();
                                    toast('已转写');
                                } else {
                                    toast((j.data && j.data.note) || '没听清', true);
                                }
                            } else {
                                toast((j && j.error) || '转写失败', true);
                            }
                        })
                        .catch(function () { toast('转写请求失败', true); });
                };
                mediaRecorder.start();
                setMicRecording(true);
                toast('开始录音，再点一次结束');
            }).catch(function (e) {
                toast('麦克风权限被拒绝，请在系统设置中允许 APP 使用麦克风后重试', true);
            });
        });
    }

    /* ==================== 6.7 附件上传（MA3：复用 doc_ingest 解析链） ==================== */
    function bindAttach() {
        var attachBtn = $('#mAttachBtn');
        var fileInput = $('#mAttachFile');
        if (!attachBtn || !fileInput) { return; }
        attachBtn.addEventListener('click', function () { fileInput.click(); });
        fileInput.addEventListener('change', function () {
            var file = fileInput.files && fileInput.files[0];
            fileInput.value = '';                 /* 允许重复选同一文件 */
            if (!file) { return; }
            toast('附件上传中：' + file.name);
            var fd = new FormData();
            fd.append('file', file, file.name);
            fetch(BASE + '/api/attach_upload', { method: 'POST', body: fd })
                .then(function (r) { return r.json(); })
                .then(function (j) {
                    if (j && j.code === 200) {
                        toast('📎 附件已就绪：' + (j.data && j.data.name) + '（随下一条消息发送）');
                    } else {
                        toast('❌ ' + ((j && j.error) || '附件上传失败'), true);
                    }
                })
                .catch(function () { toast('附件上传失败（网络）', true); });
        });
    }

    /* 文件收件箱（阶段一 2026-12-01）：选任意文件直接传到电脑 D:\XJ3_收件箱 */
    function bindDrop() {
        var btn = $('#mDropBtn');
        var input = $('#mDropFile');
        if (!btn || !input) { return; }
        btn.addEventListener('click', function () { input.click(); });
        input.addEventListener('change', function () {
            var file = input.files && input.files[0];
            input.value = '';
            if (!file) { return; }
            toast('正在传到电脑：' + file.name);
            var fd = new FormData();
            fd.append('file', file, file.name);
            fetch(BASE + '/api/file_drop', { method: 'POST', body: fd })
                .then(function (r) { return r.json(); })
                .then(function (j) {
                    if (j && j.code === 200) {
                        toast('已存到电脑：' + j.data.name);
                    } else {
                        toast('传文件失败：' + ((j && j.error) || '未知错误'), true);
                    }
                })
                .catch(function () { toast('传文件失败（网络）', true); });
        });
    }

    /* ==================== 6.8b 电脑文件（批204 阶段二 2026-12-05：电脑→手机保存） ====================
     * 电脑收件箱列表（/api/inbox/list，已配对身份才放行）→ 点「保存」→
     * 拉取字节（/api/file_get）→ 原生 FileSaver 插件落进手机「下载」目录。
     * 隧道侧：PC 回程一律流式分片（4KB/片）→ binary 槽位逐片收集
     * （relayFileChunk，190s 空闲看门狗与文本流同口径）；直连侧走原生
     * fetch（无 5s 隧道超时限制）。浏览器/旧包无插件=明确提示不假装成功；
     * 保存成功/失败都有 toast，绝不静默。 */
    function fmtBytes(n) {
        if (n >= 1048576) { return (n / 1048576).toFixed(1) + 'MB'; }
        if (n >= 1024) { return (n / 1024).toFixed(0) + 'KB'; }
        return (n || 0) + 'B';
    }
    function concatU8(parts) {
        var total = 0, i;
        for (i = 0; i < parts.length; i++) { total += parts[i].length; }
        var out = new Uint8Array(total), off = 0;
        for (i = 0; i < parts.length; i++) { out.set(parts[i], off); off += parts[i].length; }
        return out;
    }
    function relayFileChunk(slotReq, msg) {
        clearTimeout(slotReq.timer);
        if (!slotReq.binParts) { slotReq.binParts = []; }
        if (msg.chunk_b64) {
            try { slotReq.binParts.push(b64ToU8(msg.chunk_b64)); }
            catch (e) { /* 坏片跳过，final 时按累计校验 */ }
        }
        if (msg.final) {
            delete RELAY.pending[msg.id];
            if (msg.status !== 200) {
                var errText = '';
                try { errText = new TextDecoder().decode(concatU8(slotReq.binParts)); }
                catch (e2) { /* 解码失败留空 */ }
                var human = errText;
                try { var j = JSON.parse(errText); if (j && j.error) { human = j.error; } }
                catch (e3) { /* 非 JSON 原文直出 */ }
                slotReq.reject(new Error(human || ('下载失败（HTTP ' + msg.status + '）')));
                return;
            }
            slotReq.resolve(concatU8(slotReq.binParts));
            return;
        }
        /* 空闲看门狗：每片到达重置 190s（对齐文本流顶档口径） */
        slotReq.timer = setTimeout(function () {
            delete RELAY.pending[msg.id];
            slotReq.reject(new Error('下载中断（190 秒没有新数据）'));
        }, 190000);
    }
    function fileGetViaTunnel(name) {
        /* 电脑→手机下载（加密隧道流式回程；长超时适配大文件） */
        var id = 'f' + (++RELAY.opSeq) + '-' + Date.now();
        return new Promise(function (resolve, reject) {
            if (!RELAY.ws || RELAY.ws.readyState !== 1 || !RELAY.sessionKey) {
                reject(new Error('隧道未就绪，先连上电脑再保存'));
                return;
            }
            RELAY.pending[id] = {
                binary: true,
                resolve: resolve,
                reject: reject,
                timer: setTimeout(function () {
                    delete RELAY.pending[id];
                    reject(new Error('下载超时（隧道 300 秒未完成）'));
                }, 300000)
            };
            try {
                tunnelSendPlain({ op: 'http', id: id, method: 'GET',
                    path: '/api/file_get?name=' + encodeURIComponent(name),
                    body_b64: '' });
            } catch (e) {
                clearTimeout(RELAY.pending[id].timer);
                delete RELAY.pending[id];
                reject(new Error('隧道发送异常：' + e.message));
            }
        });
    }
    function fileGetBytes(name) {
        if (RELAY.on && relayUsable()) { return fileGetViaTunnel(name); }
        var url = BASE + '/api/file_get?name=' + encodeURIComponent(name);
        var nf = window.__xj3NativeFetch || window.fetch;
        return nf.call(window, url).then(function (r) {
            if (!r || !r.ok) {
                return (r ? r.text() : Promise.resolve('')).then(function (t) {
                    var human = t || ('HTTP ' + (r ? r.status : '?'));
                    try { var j = JSON.parse(t); if (j && j.error) { human = j.error; } }
                    catch (e) { /* 非 JSON 原文直出 */ }
                    throw new Error(human);
                });
            }
            return r.arrayBuffer().then(function (buf) { return new Uint8Array(buf); });
        });
    }
    function saveBytesToPhone(name, u8) {
        var fs = window.Capacitor && window.Capacitor.Plugins
            && window.Capacitor.Plugins.FileSaver;
        if (!fs) {
            toast('当前环境不支持保存到手机下载（需在小橘3号 APP 里打开）', true);
            return Promise.resolve(false);
        }
        return fs.save({ name: name, dataB64: u8ToB64(u8) }).then(function (ret) {
            toast('已保存到手机下载：' + ((ret && ret.savedTo) || name));
            return true;
        }).catch(function (e) {
            toast('保存失败：' + ((e && e.message) || e), true);
            return false;
        });
    }
    function savePcFile(name) {
        toast('正在下载：' + name);
        return fileGetBytes(name).then(function (u8) {
            if (u8.length > 50 * 1024 * 1024) {
                /* 与 PC 端中继回程 50MB 上限同口径（直连侧 JS 堆护栏） */
                toast('这个文件超过 50MB，传不动——回家在局域网里传也一样受限', true);
                return false;
            }
            return saveBytesToPhone(name, u8);
        }).catch(function (e) {
            toast('下载失败：' + ((e && e.message) || e), true);
            return false;
        });
    }
    function renderPcFilesPanel(body) {
        body.appendChild(el('div', 'panel-hint',
            '电脑收件箱里的文件，点「保存」存进手机「下载」目录'));
        var listWrap = el('div', 'panel-card');
        body.appendChild(listWrap);
        listWrap.textContent = '读取中…';
        fetch(BASE + '/api/inbox/list').then(function (r) {
            if (r.status === 403) {
                return r.json().then(function (j) {
                    throw new Error((j && j.error) || '需要已配对的设备身份');
                });
            }
            return r.json();
        }).then(function (j) {
            listWrap.textContent = '';
            var files = j && j.data && j.data.files;
            if (!j || j.code !== 200 || !files || !files.length) {
                listWrap.appendChild(el('div', 'panel-line',
                    '收件箱还是空的——电脑往收件箱放文件后回来点刷新'));
                return;
            }
            files.forEach(function (f) {
                var row = el('div', 'panel-line');
                row.style.display = 'flex';
                row.style.alignItems = 'center';
                row.style.justifyContent = 'space-between';
                row.style.gap = '8px';
                var info = el('div', '', (f.name || '') + '  ' + fmtBytes(f.size || 0));
                info.style.flex = '1';
                info.style.wordBreak = 'break-all';
                var btn = el('button', 'panel-btn', '保存');
                btn.type = 'button';
                btn.style.flex = '0 0 auto';
                btn.addEventListener('click', function () {
                    btn.disabled = true;
                    savePcFile(f.name).then(function () { btn.disabled = false; });
                });
                row.appendChild(info);
                row.appendChild(btn);
                listWrap.appendChild(row);
            });
        }).catch(function (e) {
            listWrap.textContent = '';
            listWrap.appendChild(el('div', 'panel-line',
                '读取失败：' + ((e && e.message) || '网络异常')));
        });
    }
    function bindPcFiles() {
        var btn = $('#mPcFilesBtn');
        if (!btn) { return; }
        btn.addEventListener('click', function () { openPanel('pcfiles'); });
    }

    /* ==================== 6.9 诊断面板呼出（netfix） ====================
     * 三击顶栏标题「小橘3号」切换 #mCssDiag（MA3 记录的三击呼出当时未
     * 落实，本批补齐）：显示当前基址+来源/最近探活 URL+结果+失败类别/
     * 能力级——断连排查从"瞎猜"变"看数"。600ms 内三连击生效。 */
    function bindDiagToggle() {
        var title = document.querySelector('.topbar-title');
        if (!title) { return; }
        var taps = 0, last = 0;
        title.addEventListener('click', function () {
            var now = Date.now();
            taps = (now - last < 600) ? (taps + 1) : 1;
            last = now;
            if (taps < 3) { return; }
            taps = 0;
            var d = document.getElementById('mCssDiag');
            if (!d) { return; }
            var show = d.style.display === 'none';
            d.style.display = show ? 'block' : 'none';
            if (show) { diagRender(); }
        });
    }

    /* ==================== 初始化 ==================== */
    function init() {
        /* M2.11：中继未开=清掉上次会话可能残留的保活服务（页面重载不清服务） */
        if (!keepAliveWanted()) { nativeKeepAlive(false); }
        var ds = document.getElementById('mDraftStrip');
        if (ds) { ds.addEventListener('click', openDraftDrawer); }   /* M2.11.5 草稿可视化入口 */
        /* M4：多端调度入口（动态注入抽屉导航，零改 mobile.html / 双入口同源；
         * 必须在 bindDrawer 之前注入，才能被 querySelectorAll('.drawer-item') 一并绑定） */
        (function () {
            try {
                var nav = drawer.querySelector('.drawer-nav');
                if (!nav || nav.querySelector('[data-nav="mesh"]')) { return; }
                var meshBtn = el('button', 'drawer-item');
                meshBtn.type = 'button';
                meshBtn.setAttribute('data-nav', 'mesh');
                meshBtn.setAttribute('data-needs-server', '');
                meshBtn.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="3" width="20" height="8" rx="2"/><rect x="2" y="13" width="20" height="8" rx="2"/><line x1="6" y1="7" x2="6.01" y2="7"/><line x1="6" y1="17" x2="6.01" y2="17"/></svg><span>多端调度</span>';
                nav.appendChild(meshBtn);
            } catch (e) { /* 桩环境/缺抽屉元素忽略，绝不白屏 */ }
        })();
        /* 批T9：家电控制入口（抽屉——悬浮圆钮退役，老板令 2026-12-06；
         * 红外是手机本地能力，不标 needs-server：离线可用） */
        (function () {
            try {
                var nav2 = drawer.querySelector('.drawer-nav');
                if (!nav2 || nav2.querySelector('[data-nav="ir"]')) { return; }
                var irBtn = el('button', 'drawer-item');
                irBtn.type = 'button';
                irBtn.setAttribute('data-nav', 'ir');
                irBtn.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 5h16"/><path d="M7 9h10"/><circle cx="12" cy="15" r="2"/><path d="M12 17v3"/></svg><span>家电控制</span>';
                nav2.appendChild(irBtn);
            } catch (e) { /* 桩环境/缺抽屉元素忽略，绝不白屏 */ }
        })();
        bindDrawer();
        bindStream();
        bindComposer();
        bindPlusMenu();   /* 批200：「＋」菜单（须在 bindComposer 之后、bindAttach 之前） */
        bindReconnectNow();   /* 批204e②：横幅「立即重连」钮 */
        bindMic();
    /* 手机→电脑剪贴板（2026-12-01 演示点）：把输入框文字写进电脑剪贴板 */
    function bindClip() {
        var btn = $('#mClipBtn');
        var input = $('#mInput');
        if (!btn || !input) { return; }
        btn.addEventListener('click', function () {
            var text = (input.value || '').trim();
            if (!text) { toast('先输入要粘到电脑的文字'); return; }
            toast('正在粘到电脑…');
            fetch(BASE + '/api/clipboard/set', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ text: text })
            }).then(function (r) { return r.json(); }).then(function (j) {
                if (j && j.code === 200) {
                    toast('已到电脑剪贴板，Ctrl+V 就能粘贴');
                } else {
                    toast('粘不过去：' + ((j && j.error) || '未知错误'), true);
                }
            }).catch(function () { toast('粘不过去（网络）', true); });
        });
    }

        bindAttach();
        bindDrop();
        bindClip();
        bindPcFiles();   /* 批204：电脑文件入口（＋菜单 → 面板） */
        bindViewportFallback();
        bindDiagToggle();
        following = true;
        scrollToBottom(false);
        startLinkCheck();
        loadHistory();
        initUiEvents();
        /* M2.10.4 队长令：2 秒兜底弹配对门——APK 内无论探活/中继/WS 什么
         * 状态，2 秒内必须给用户看到配对入口，绝不许白屏傻等 30 秒。
         * M2.10.9：已配中继的连接期由 bootGateSuppressed 抑制（闪门根治）。 */
        setTimeout(function () {
            if (inApk() && !document.getElementById('mPairGate')
                && document.body.getAttribute('data-caps') !== 'l2') {
                console.log('[init] 2s 兜底弹配对门（未连接且无门）——批197 走状态机');
                updateConnAndRender();
            }
            /* 12-11 本地化：2 秒还没连上电脑 → 启动文案改说离线实话（不再空等话术） */
            if (typeof CONN !== 'undefined' && CONN.phase !== 'linked') {
                var bt = document.getElementById('mBootText');
                if (bt) { bt.textContent = '离线模式：连接电脑的功能暂不可用'; }
            }
        }, 2000);
        /* M2.10.9→M2.11：加载态 4s 安全兜底（队长令收紧）——任何路径卡死也不许困 loader */
        setTimeout(function () { hideBootLoader(); }, 4000);
        /* M2.10.9→M2.11 混合保活：hidden=休眠停表；visible=快连恢复流程。
         * 只有真从后台回来（bgPaused）才走恢复——初始加载的 visible 事件
         * 不算（实测实锤：否则每次开 APP 都误弹「已恢复连接」）。 */
        document.addEventListener('visibilitychange', function () {
            if (document.visibilityState === 'visible') {
                if (bgPaused) {
                    resumeBackgroundTimers();
                    resumeFromBackground();
                }
            } else if (document.visibilityState === 'hidden') {
                pauseBackgroundTimers();
            }
        });
        /* 批205：每次打开都弹「为什么只用云端」（启动后 800ms，界面已出；
         * 「不再提醒」标记在位则静默——设置里随时可重看） */
        setTimeout(maybeShowCloudExplain, 800);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }

    /* 验收/调试钩子（唯一全局出口；netfix 扩容：配对门+诊断；M2 扩容：中继状态；
     * M2.7 扩容：V5 链路快照/30s ping 立发/历史分页/草稿泵） */
    window.__xj3Mobile = {
        setConnState: setConnState,
        sendMessage: sendMessage,
        linkCheck: linkCheck,
        showPairGate: showPairGate,
        pairConnect: pairConnect,
        parsePairingPayload: parsePairingPayload,
        parseRelayPayload: parseRelayPayload,       /* M2.2：xj3relay 载荷契约 v1 解析（验收/冒烟） */
        adoptRelayPayload: adoptRelayPayload,       /* M2.2：扫码领养四键（验收/冒烟） */
        pairCodeUrl: pairCodeUrl,                   /* M2.4：6 位码取码 URL 构造（验收/冒烟） */
        pairCodeConnect: pairCodeConnect,           /* M2.4：取码+领养一体（复用 adopt 链，验收/冒烟） */
        groupTodos: groupTodos,                     /* M2.5：待办三组分组纯函数（验收/冒烟） */
        renderTodoPanel: renderTodoPanel,           /* M2.5：待办面板直驱（IAB 冒烟计时） */
        renderPcFilesPanel: renderPcFilesPanel,     /* 批204：电脑文件面板直驱（验收/冒烟） */
        savePcFile: savePcFile,                     /* 批204：保存流程直驱（桩测试） */
        fileGetViaTunnel: fileGetViaTunnel,         /* 批204：隧道下载直驱（桩测试） */
        normalizeWsUrl: normalizeWsUrl,             /* 批204c：ws 归一化（桩测试/防回流） */
        showCloudExplainCard: showCloudExplainCard, /* 批205：说明卡直驱（桩测试/验收） */
        maybeShowCloudExplain: maybeShowCloudExplain, /* 批205：启动弹出门（桩测试） */
        todoPanelState: todoPanelState,             /* M2.5：三组展开态（只读快照用） */
        diag: DIAG,
        relayState: function () {   /* 只读快照（验收/冒烟用，不含密钥本体） */
            return {
                on: RELAY.on, url: RELAY.url, state: RELAY.state,
                sodiumOk: RELAY.sodiumOk, degraded: RELAY.degraded,
                deviceId: RELAY.deviceId, accountId: RELAY.accountId,
                fp: RELAY.fp, peerId: RELAY.peerId, lastErr: RELAY.lastErr,
                pendingIds: Object.keys(RELAY.pending).length,
                protoMismatch: RELAY.protoMismatch,             /* M2.7①：协议不匹配停重连态 */
                phonePing: phonePingNow                          /* M2.7③：立发一次 ping（验收） */
            };
        },
        linkSnapshot: function () {  /* M2.7② V5：链路分流快照（验收/冒烟） */
            return {
                relayOn: RELAY.on, lanAlive: LINK.lanAlive,
                relayUp: relayUsable(), base: BASE,
                protoMismatch: RELAY.protoMismatch
            };
        },
        lanProbeFast: lanProbeFast,                 /* M2.7②：0.5s 局域网探针直驱 */
        loadEarlierHistory: loadEarlierHistory,     /* M2.7⑤：分页直驱（验收/冒烟） */
        historyInfo: function () {                  /* M2.7⑤：分页状态快照 */
            return {
                total: historyAll ? historyAll.length : 0,
                rendered: historyRendered,
                moreBtn: !!document.getElementById(HIST_MORE_ID)
            };
        },
        draftQueue: function () { return draftAll(); },   /* M2.7④：草稿队列只读快照 */
        flushDrafts: flushDrafts,
        appVersion: APP_VERSION                     /* M2.7 版本治理：UI 大版本 */
    };
})();

/* ==================== vConsole 开发者诊断面板（M2.9 队长令） ====================
 * 技术选型：vConsole 3.15.1（腾讯开源，MIT，286KB 本地化=零外链）
 * 暗门：关于页版本号连点 7 次（安卓原生同款交互）→ 激活/关闭 vConsole
 * 持久化：localStorage xj3_dev_mode = '1' → 下次启动自动加载
 * 按需加载：仅 dev_mode 开启时动态注入 vconsole.min.js（不拖慢正常启动） */
(function () {
    'use strict';
    var DEV_KEY = 'xj3_dev_mode';
    var CLICK_THRESHOLD = 7;
    var clickCount = 0;
    var clickTimer = null;
    var vcLoaded = false;

    function loadVConsole() {
        if (vcLoaded || typeof window.VConsole !== 'undefined') { return; }
        var s = document.createElement('script');
        s.src = 'vconsole.min.js';
        s.onload = function () {
            if (typeof window.VConsole !== 'undefined') {
                new window.VConsole();
                vcLoaded = true;
                console.log('[dev] vConsole 已激活（Console/Network/Element/Storage/System 五面板）');
            }
        };
        s.onerror = function () {
            console.warn('[dev] vconsole.min.js 加载失败（本地资产缺失？）');
        };
        document.head.appendChild(s);
    }

    /* 暗门绑定 M2.10.9：旧 bindDevTrigger（一次性 MutationObserver 只绑首个
     * panel-body 的版本行，关于面板后渲染=永不绑定，真机实锤暗门已死）已
     * 退役——改文档级事件委托，见本 IIFE 尾部 document.body click 委托。 */

    /* 启动时检查：dev_mode 已开 → 直接加载 vConsole */
    if (localStorage.getItem(DEV_KEY) === '1') {
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', loadVConsole);
        } else {
            loadVConsole();
        }
    }
    /* DOM 就绪后绑定暗门。M2.10.9 修复：旧实现=一次性 MutationObserver 绑定
     * 首个 .panel-body 里碰巧存在的版本行——关于面板是点开才渲染的，首绑时
     * 版本行根本不在 DOM=暗门实际已死（真机实锤：连点版本行零反应）。
     * 改事件委托：任何时刻渲染出的「小橘3号手机端 v」行点击都走同一条计数逻辑（2026-11-10 命名纪律同步）。 */
    document.body.addEventListener('click', function (ev) {
        var t = ev.target;
        if (!t || t.children.length > 0 || !t.textContent
            || t.textContent.indexOf('小橘3号手机端 v') < 0) { return; }
        t.style.cursor = 'pointer';
        t.style.userSelect = 'none';
        clickCount += 1;
        clearTimeout(clickTimer);
        clickTimer = setTimeout(function () { clickCount = 0; }, 2000);
        if (clickCount >= CLICK_THRESHOLD) {
            clickCount = 0;
            var isOn = localStorage.getItem(DEV_KEY) === '1';
            if (!isOn) {
                localStorage.setItem(DEV_KEY, '1');
                loadVConsole();
                (window.__xj3Toast || function () {})('开发者模式已开启');
            } else {
                localStorage.removeItem(DEV_KEY);
                (window.__xj3Toast || function () {})('开发者模式已关闭（重启 APP 生效）');
            }
        } else {
            /* M2.10.9 队长令：暗门不再暗——每次点击都提示剩余次数 */
            var remain = CLICK_THRESHOLD - clickCount;
            (window.__xj3Toast || function () {})('还需点击 ' + remain + ' 次开启诊断模式');
        }
    });
})();

/* ==================== M2.10.8 红墙拆除收尾 ====================
 * M2.9 强制诊断版（无条件加载 vConsole 悬浮球）就此退役——白屏诊断期
 * 脚手架不得留在正式版（队长令：正式版绝不把底层报错糊用户脸上）。
 * 诊断入口回归产品形态：关于页版本号连点 7 次（上方暗门，localStorage
 * xj3_dev_mode='1' 持久化，下次启动自动加载）。 */

/* 批118：HITL 挑战签名确认（挂全局，HITL 卡按钮/控制台均可调）。
 * 入参取请示卡文本里的 [HITL:nonce=hex] 与 [HITL:ticket=b64]，
 * 签名=libsodium crypto_sign_detached（与 PC PyNaCl 验签同曲线）。
 * b′ 私钥=原生 unwrap（AES-GCM 解密），不落 JS 明文存储。 */
window.__xj3HitlConfirm = function (nonceHex, ticketB64) {
    var hk = window.Capacitor && window.Capacitor.Plugins
        && window.Capacitor.Plugins.HitlKeystore;
    if (!hk || !window.sodium || !window.__xj3HitlPriv) {
        return Promise.resolve({ok: false,
            error: '签名能力未就绪（插件/sodium/私钥）'});
    }
    return hk.unwrapPrivKey({}).then(function (u) {
        if (!u.ok) return {ok: false, error: u.error || 'unwrap 失败'};
        var priv = new Uint8Array(atob(u.privB64).split('')
            .map(function (c) { return c.charCodeAt(0); }));
        var ticket = atob(ticketB64).split('')
            .map(function (c) { return c.charCodeAt(0); });
        var sig = window.sodium.crypto_sign_detached(
            new Uint8Array(ticket), priv);
        var sigB64 = btoa(String.fromCharCode.apply(null,
            new Uint8Array(sig)));
        return fetch(BASE + '/api/hitl/confirm', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({nonce: nonceHex, signature: sigB64})
        }).then(function (r) { return r.json(); });
    });
};


/* ==================== 家电红外（格力空调）——抽屉「家电控制」面板 ====================
 * 批T9（2026-12-06 老板令）：右下角悬浮「家电」圆钮退役——入口挪进侧边抽屉
 * （init() 注入 data-nav="ir" → openPanel('ir') → 本渲染器）。
 * 只在有红外插件的手机里生效（浏览器里抽屉项点了显示不可用提示）。
 * 点一下发一条格力空调码：手机自带红外 → 空调应「哔」一声。不联网。 */
(function () {
    var cap = window.Capacitor;
    var ir = cap && cap.Plugins && cap.Plugins.IrRemote;
    if (!ir) { return; }

    var st = { power: false, mode: 1, temp: 26 };
    window.__xj3RenderIr = function (body) {
        body.textContent = '';
        var tip = document.createElement('div');
        tip.className = 'panel-hint';
        tip.textContent = '手机对着空调，几米内';
        body.appendChild(tip);
        function row() {
            var r = document.createElement('div');
            r.style.cssText = 'display:flex;align-items:center;justify-content:' +
                'space-between;gap:10px;margin-top:12px;';
            return r;
        }
        function btn(label, bg) {
            var b = document.createElement('button');
            b.type = 'button';
            b.textContent = label;
            b.style.cssText = 'flex:1;height:40px;border-radius:10px;border:0;' +
                'font-size:14px;' + bg;
            return b;
        }
        var tempRow = row();
        var minus = btn('−', 'background:rgba(0,0,0,.08);color:inherit;');
        var tempVal = document.createElement('span');
        tempVal.textContent = st.temp + '℃';
        tempVal.style.cssText = 'font-size:16px;font-weight:600;';
        var plus = btn('+', 'background:rgba(0,0,0,.08);color:inherit;');
        tempRow.appendChild(minus);
        tempRow.appendChild(tempVal);
        tempRow.appendChild(plus);
        body.appendChild(tempRow);
        var onBtn = btn('开 空 调', 'background:#2563eb;color:#fff;');
        var offBtn = btn('关 空 调', 'background:rgba(0,0,0,.08);color:inherit;');
        body.appendChild(onBtn);
        body.appendChild(offBtn);
        function say(msg) { tip.textContent = msg; }
        function send(power) {
            st.power = power;
            say('发射中…');
            ir.sendGree({ power: power, mode: st.mode, temp: st.temp, fan: 0 })
                .then(function (r) {
                    say(r && r.hex ? '已发 ' + r.hex.slice(0, 8) + '…' : '已发射');
                })
                .catch(function (e) {
                    say('失败：' + ((e && e.message) || e));
                });
        }
        minus.addEventListener('click', function () {
            if (st.temp > 16) { st.temp--; tempVal.textContent = st.temp + '℃'; }
        });
        plus.addEventListener('click', function () {
            if (st.temp < 30) { st.temp++; tempVal.textContent = st.temp + '℃'; }
        });
        onBtn.addEventListener('click', function () { send(true); });
        offBtn.addEventListener('click', function () { send(false); });
    };
})();
