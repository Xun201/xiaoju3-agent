"""M2.10.8 红墙拆除回归锚（2026-11-02 正式版报错墙事故）。

队长真机实锤：v1.2.1 正式版屏幕上下两道血红 JS 报错横幅（mJsErrTrap+
mFatalBar 双拦截器）+818 行 null.appendChild 崩溃（.pair-card 类名从未赋值
查询恒 null）。本锚锁死四条铁律：
  ①错误只进 console/localStorage，DOM 渲染红墙=永久禁止
  ②vConsole 强制激活（白屏诊断版）不得留在正式版——只留 7 连点暗门
  ③loadHistory 必须 Array.isArray 强校验（not iterable 根治）
  ④配对门挂载点判空兜底+pair-card 类名在位
"""
import os
import unittest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(PROJECT_ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class RedWallDemolitionAnchors(unittest.TestCase):
    """红墙拆除：错误上屏的 DOM 创建代码必须物理不存在。"""

    def test_no_error_wall_dom_creation(self):
        """锚①：html 里不允许再出现错误横幅的 DOM 创建（createElement 红墙）。"""
        html = _read("mobile.html")
        self.assertNotIn("id = 'mJsErrTrap'", html,
                         "mJsErrTrap 红墙复活——错误只许进 console")
        self.assertNotIn("id = 'mFatalBar'", html,
                         "mFatalBar 红墙复活——错误只许进 console/localStorage")
        # 拦截器本体必须在（console 通道保留，vConsole 可查）
        self.assertIn("window.onerror", html, "错误拦截器被整体删除=静默回退")

    def test_no_forced_vconsole(self):
        """锚②：强制诊断版（无条件加载 vConsole 悬浮球）不得回流。"""
        js = _read("mobile_app.js")
        self.assertNotIn("强制激活", js, "vConsole 强制激活回流——只留 7 连点暗门")
        self.assertNotIn("forceLoadVConsole", js, "强制加载函数回流")
        # 暗门保留（产品形态的诊断入口）
        self.assertIn("xj3_dev_mode", js, "7 连点暗门（localStorage 持久化）必须保留")


class HistoryRobustnessAnchors(unittest.TestCase):
    """loadHistory 强类型校验+欢迎气泡兜底。"""

    def test_array_isinstance_guard(self):
        """锚③：messages 必须 Array.isArray 才进循环。"""
        js = _read("mobile_app.js")
        self.assertIn("Array.isArray(res.data.messages)", js,
                      "强类型校验缺失——not iterable 崩溃风险回归")

    def test_welcome_bubble(self):
        """锚④a：空历史/异常历史=欢迎气泡，绝不白屏。"""
        js = _read("mobile_app.js")
        self.assertIn("function renderWelcomeIfEmpty", js, "欢迎气泡兜底缺失")
        self.assertIn("s.lastElementChild.id = 'mWelcome'", js,
                      "欢迎气泡必须有稳定 id 供真历史替换（M2.11.5 fragment 形态）")

    def test_pair_card_class_and_guard(self):
        """锚④b：pair-card 类名在位。
        批195 契约变更（队长 2026-11-27 拍板）：门内红字兜底分支随「连上即关」
        废弃——历史失败改走聊天区骨架占位 + Toast（绝不白屏、绝不挡门），
        故改锚为骨架与 Toast 文案存在，不再是 (pc || gate) 红字挂载。"""
        js = _read("mobile_app.js")
        self.assertIn("card.className = 'pair-card'", js,
                      "门卡片类名缺失——querySelector('.pair-card') 恒 null=818 崩溃根")
        self.assertIn("正在加载聊天记录…", js, "历史骨架占位缺失（批195）")
        self.assertIn("聊天记录加载失败，重试中", js, "历史失败 Toast 缺失（批195）")


class ThreeSourceSyncAnchors(unittest.TestCase):
    """三源一致：root 与 android 两份拷贝必须同源（红墙修复三处同步）。"""

    def test_mobile_app_js_three_source_sync(self):
        import hashlib
        h = []
        for p in ("mobile_app.js",
                  os.path.join("android_app", "android", "app", "src", "main",
                               "assets", "public", "mobile_app.js"),
                  os.path.join("android_app", "www", "mobile_app.js")):
            with open(os.path.join(PROJECT_ROOT, p), "rb") as f:
                h.append(hashlib.sha256(f.read()).hexdigest())
        self.assertEqual(len(set(h)), 1, "mobile_app.js 三源 SHA 不一致: %r" % h)

    def test_entry_html_three_source_sync(self):
        import hashlib
        h = []
        for p in ("mobile.html",
                  os.path.join("android_app", "android", "app", "src", "main",
                               "assets", "public", "index.html"),
                  os.path.join("android_app", "www", "index.html")):
            with open(os.path.join(PROJECT_ROOT, p), "rb") as f:
                h.append(hashlib.sha256(f.read()).hexdigest())
        self.assertEqual(len(set(h)), 1, "入口 html 三源 SHA 不一致: %r" % h)


class BootAndDoorAnchors(unittest.TestCase):
    """M2.10.9 真机三连案锚：启动闪门/暗门提示/后台断连恢复。"""

    def test_boot_loader_in_html(self):
        """锚⑤：启动加载态必须静态先行（已存 Token 不许闪门）。"""
        html = _read("mobile.html")
        self.assertIn('id="mBoot"', html, "启动加载态缺失")
        self.assertIn("正在连接电脑端", html, "加载态文案缺失")

    def test_gate_suppression(self):
        """锚⑥：已配中继连接期抑制自动弹门。"""
        js = _read("mobile_app.js")
        self.assertIn("function bootGateSuppressed", js, "弹门抑制函数缺失")
        self.assertIn("不弹门（加载态/等待横幅接管）", js, "抑制路径缺失")
        self.assertIn("function hideBootLoader", js, "加载态解除函数缺失")

    def test_dev_door_delegation_and_toast(self):
        """锚⑦：暗门=事件委托（旧一次性绑定死于兄弟作用域）+toast 桥。"""
        js = _read("mobile_app.js")
        self.assertIn("__xj3Toast", js, "跨 IIFE toast 桥缺失（旧暗门 toast 哑根）")
        self.assertIn("还需点击 ' + remain", js, "每击剩余次数提示缺失")
        self.assertIn("连点上方版本行 7 次", js, "关于页暗门可见提示缺失（2026-11-10 命名纪律：展示行=APP_VERSION 全名，提示语不再硬编码「App 版本」）")

    def test_visibility_resume_reconnect(self):
        """锚⑧：回前台即探活+重连（安卓后台休眠恢复加速）。"""
        js = _read("mobile_app.js")
        self.assertIn("visibilitychange", js, "可见性监听缺失")
        self.assertIn("document.visibilityState === 'visible'", js, "回前台分支缺失")


class ForegroundServiceAnchors(unittest.TestCase):
    """M2.11 前台服务保活锚（2026-11-02 真机三连案根治，自写内聚选型）。"""

    def test_manifest_permissions_and_service(self):
        """锚⑨：Android 14 合规三件+WAKE_LOCK+service dataSync 声明。"""
        mf = _read("android_app", "android", "app", "src", "main", "AndroidManifest.xml")
        for perm in ("FOREGROUND_SERVICE", "FOREGROUND_SERVICE_DATA_SYNC",
                     "POST_NOTIFICATIONS", "WAKE_LOCK"):
            self.assertIn(perm, mf, "缺权限 %s" % perm)
        self.assertIn('.KeepAliveService', mf, "前台服务未声明")
        self.assertIn('android:foregroundServiceType="dataSync"', mf,
                      "Android 14 必须 dataSync 型声明")

    def test_plugin_registered(self):
        """锚⑩：MainActivity 注册 KeepAlive 插件+通知运行时权限。"""
        ja = _read("android_app", "android", "app", "src", "main", "java",
                   "com", "xun", "xiaoju3", "MainActivity.java")
        self.assertIn("registerPlugin(KeepAlivePlugin.class)", ja, "插件未注册")
        self.assertIn("POST_NOTIFICATIONS", ja, "通知权限未请求")

    def test_js_bridge_wiring(self):
        """锚⑪：JS 桥四挂点（up 启动/降级停/协议不匹配停/开机清理）。"""
        js = _read("mobile_app.js")
        self.assertIn("function nativeKeepAlive", js, "保活桥缺失")
        self.assertEqual(js.count("nativeKeepAlive(true)"), 1, "隧道 up 启动挂点异常")
        self.assertGreaterEqual(js.count("nativeKeepAlive(false)"), 3,
                                "停服务挂点不足（降级/协议不匹配/开机清理）")

    def test_p0_stop_never_uses_startforegroundservice(self):
        """锚⑮（P0 闪退教训 2026-11-02）：停止路径绝不走 startForegroundService
        ——FGS 契约要求其启动的服务必须 startForeground，否则系统抛致命
        RemoteServiceException（v1.2.1.4 启动即闪退真根）。"""
        java = _read("android_app", "android", "app", "src", "main", "java",
                     "com", "xun", "xiaoju3", "KeepAliveService.java")
        self.assertEqual(java.count("ContextCompat.startForegroundService("), 1,
                         "startForegroundService 只许出现在 start() 一处")
        self.assertIn("ctx.stopService(new Intent", java,
                      "停止必须走 stopService 直停（无 FGS 契约）")
        self.assertGreaterEqual(java.count("catch (Throwable"), 3,
                                "原生路径必须全包 Throwable（失败降级绝不炸）")




class HybridKeepAliveAnchors(unittest.TestCase):
    """M2.11 分层混合保活锚（队长拍板 2026-11-02：默认休眠快连+FGS 可选默认关）。"""

    def test_bg_pause_resume(self):
        """锚⑫：hidden 停三定时器/visible 走恢复流程且须真从后台回来。"""
        js = _read("mobile_app.js")
        self.assertIn("function pauseBackgroundTimers", js)
        self.assertIn("function resumeFromBackground", js)
        self.assertIn("if (bgPaused) {", js, "初始加载 visible 不得触发恢复（双弹实锤教训）")

    def test_fgs_switch_default_off(self):
        """锚⑬：FGS 开关默认关（v1.2.1.3 自动挂通知行为收回）。"""
        js = _read("mobile_app.js")
        self.assertIn("function keepAliveWanted", js)
        self.assertIn("localStorage.getItem('xj3_keepalive') === '1'", js)
        self.assertIn("if (keepAliveWanted()) { nativeKeepAlive(true); }", js,
                      "wave_ack 挂点必须开关驱动")
        self.assertIn("开启后通知栏会显示运行状态，且息屏耗电会增加", js, "代价小字缺失")

    def test_recovery_flow(self):
        """锚⑭：恢复流程=加载动画+toast+历史全量重建。"""
        js = _read("mobile_app.js")
        self.assertIn("正在恢复连接", js)
        self.assertIn("toast('已恢复连接')", js)
        self.assertIn("historyLoaded = false", js)

    def test_resume_half_open_socket_forces_reconnect(self):
        """2026-11-19 老板真机：切后台再回来「卡很久」，大退重开反而秒连。

        根因=后台期间那条 WS 已被静默掐断，但客户端 readyState 仍是 1
        （半开连接）：旧逻辑据此判「还活着」直接 return，只能干等 90s pong
        超时；大退重开=全新握手所以快。
        二修口径（本锚）：一修拿「距上次入站帧多久」判活，但手机 ping 周期 30s，
        8s 窗口比心跳周期短，半死连接会被离开前的旧帧救回 → 改为回前台主动发
        ping + RESUME_PROBE_MS 短超时等应答，零应答即强制重连。
        """
        js = _read("mobile_app.js")
        # ① 主动探活窗口常量在位，且被动时间戳判据已下线
        self.assertIn("RESUME_PROBE_MS", js)
        self.assertNotIn("RESUME_STALE_MS", js,
                         "被动时间戳判据（阈值<心跳周期）回流，半死连接仍会被判活")
        # ② 任何入站帧都刷新活性时间（探活靠它认应答）
        self.assertIn("RELAY.lastAliveAt = Date.now()", js,
                      "入站帧未刷新活性时间，主动探活无从判定应答")
        # ③ 回前台必须真的发 ping，不能只读时间戳
        i_fn = js.index("function resumeFromBackground")
        i_probe = js.index("wsSend({ type: 'ping'", i_fn)
        self.assertGreater(i_probe, i_fn, "回前台未主动发 ping，探活形同虚设")
        # ④ 探活超时必须落到强制重连分支（半开连接识别 + 真重连，不是只打日志）
        self.assertIn("半开连接", js)
        self.assertIn("hardRecover(true)", js, "探活失败未落到强制重连")
        i_probe_ok = js.index("(RELAY.lastAliveAt || 0) > probeMark", i_fn)
        i_hard = js.index("hardRecover(true)", i_probe_ok)
        self.assertLess(i_probe_ok, i_hard, "应答判定必须先于强制重连")
        # ⑤ 正常路径不许铺遮罩（否则每次回前台都白闪）
        i_good = js.index("探活应答正常", i_fn)
        seg = js[i_good:i_hard]
        self.assertNotIn("showBootLoader", seg, "探活正常路径不得铺恢复遮罩")

    def test_version_upgrade_keeps_pairing_credentials(self):
        """2026-11-19 老板令：升级装新包不许掉配对、不许重扫码。

        历史坑：11-09 立过「版本号一变就清空全部 xj3_*」的安装域门槛，副作用=
        每次覆盖安装都要重新扫码。老板明确否掉（对标微信：扫一次就一直用）。
        本锚锁死：构建号指纹函数只记版本，绝不碰任何 xj3_* 凭证。
        """
        js = _read("mobile_app.js")
        i_fn = js.index("(function installDomainGate()")
        i_end = js.index("})();", i_fn)
        body = js[i_fn:i_end]
        self.assertIn("localStorage.setItem(INSTALL_KEY, APP_VERSION)", body,
                      "构建号指纹未回写，同一构建会反复进判断分支")
        self.assertNotIn("removeItem", body,
                         "安装域门槛又在清键——升级后必重扫码，老板已明确禁止")
        self.assertNotIn("localStorage.clear", body,
                         "安装域门槛又在清库——升级后必重扫码，老板已明确禁止")
        self.assertNotIn("sessionStorage.clear", body,
                         "安装域门槛又在清会话——升级后必重扫码，老板已明确禁止")


class StateMachineGentleAnchors(unittest.TestCase):
    """M2.11 温和状态机锚（打地鼠/双横幅/10 秒案，2026-11-02）。"""

    def test_three_strikes_gate(self):
        """锚⑯：已配中继连续 3 次彻底失败才放门（重连闪断绝不弹门）。"""
        js = _read("mobile_app.js")
        self.assertIn("RELAY.reconnectFails < 3", js, "三振出局规则缺失")
        self.assertIn("reconnectFails: 0", js, "失败计数字段缺失")
        self.assertIn("RELAY.reconnectFails = 0; RELAY.degradeMsg = ''",
                      js, "握手成功必须复位计数与降级文案")

    def test_degrade_single_voice(self):
        """锚⑰：降级文案单一声源（updateBannerText），无局域网基址不得喊回退直连。"""
        js = _read("mobile_app.js")
        self.assertIn("RELAY.degradeMsg = text || (BASE", js,
                      "降级文案必须区分有无局域网基址（没东西可回退不喊回退）")
        self.assertIn("'正在重连电脑（第 ' + RELAY.reconnectFails", js,
                      "无基址温和文案缺失")
        self.assertIn("RELAY.reconnectFails === 1 && !inGrace()) { toast", js,
                      "每回合只 toast 一次且宽限期内不 toast（M2.11.2）")
        self.assertIn("(RELAY.degradeMsg || '中继暂不可达，后台自动重连…')", js,
                      "updateBannerText 降级分支必须用单一声源文案")

    def test_timeouts_tightened(self):
        """锚⑱：重连超时 3s+恢复罩 3s+冷启动罩 4s（10 秒案）。"""
        js = _read("mobile_app.js")
        self.assertIn("}, 3000);   /* M2.11 队长令：重连超时 3s", js)
        self.assertIn("}, 3000);   /* M2.11 队长令：3s 内连不上撤罩", js)
        self.assertIn("setTimeout(function () { hideBootLoader(); }, 4000);", js)


class GateAutoCloseAnchors(unittest.TestCase):
    """M2.11.1 直连自动关门锚（LDPlayer 靶场实锤：门在探活成功前弹出后永卡）。"""

    def test_probe_success_closes_gate(self):
        """锚⑲：探活成功=配对门自动关（直连模式此前零关门路径）。"""
        js = _read("mobile_app.js")
        self.assertIn("'[pairGate] 连接成功=自动关门'", js,
                      "探活成功关门路径缺失")
        self.assertIn("pairGateDismissed = true;\n                g0.remove();", js,
                      "关门必须置 dismissed 防复弹")




class ThinkAndGraceAnchors(unittest.TestCase):
    """M2.11.2 真机双瑕疵锚（思考框迟到/黄条秒弹，2026-11-02）。"""

    def test_think_deepseek_style(self):
        """锚⑳（M2.11.3 DeepSeek 对标）：Loading 胶囊+首 answer 帧折叠+迟到静态卡。"""
        js = _read("mobile_app.js")
        html = _read("mobile.html")
        self.assertIn("'正在深度思考…'", js, "思考期 Loading 胶囊文案缺失")
        self.assertIn("if (!think.folded) { think.fold(); }", js, "首 answer 帧必须立即折叠")
        self.assertIn("已深度思考·用时 ", js, "胶囊文案必须 DeepSeek 整数秒口径" )
        self.assertIn("think-spin", html, "Loading spinner 样式缺失")
        self.assertIn("border-left: 3px solid", html, "展开块左竖线缺失")
        self.assertIn("buildThinkStatic(parts.think, thinkElapsedLabel(think.startedAt))", js,
                      "迟到路径直达带用时静态卡")
        self.assertIn("ansRow.parentNode.insertBefore(sc, ansRow)", js, "静态卡必须插在正文上方")

    def test_grace_period(self):
        """锚㉑：回前台 2s 静默宽限（横幅双门+toast 门）。

        批197b 重锚：旧锚断言的 `banner.hidden = ok || inGrace()` 正是被收掉的
        那一处"多套状态源"（老板真机 门+黄条+Toast 同屏的根因）。新契约=黄条
        可见性唯一归属 renderConnUI，宽限语义由状态机 3s 阈值统一执行。
        """
        js = _read("mobile_app.js")
        self.assertIn("function inGrace()", js, "宽限判定函数缺失")
        self.assertIn("RELAY.graceUntil = Date.now() + 2000", js, "回前台宽限置位缺失")
        self.assertIn("!inGrace()) { toast", js, "degrade toast 宽限门缺失")
        # 重锚①：setConnState 不许再碰 banner.hidden（否则多源复发）
        i = js.index("function setConnState(ok) {")
        body = js[i:]
        body = body[:body.index("\n    }")]
        self.assertNotIn("banner.hidden", body,
                         "setConnState 又写 banner.hidden 了——多源复发")
        # 重锚②：状态机内的 3s 阈值显隐必须在
        self.assertIn("banner.hidden = !over3s;", js, "状态机 3s 阈值显隐缺失")




class ThinkRestoreAnchors(unittest.TestCase):
    """M2.11.4 丢卡案锚：历史 think 双字段还原+快梯重连。"""

    def test_hist_dual_field_restore(self):
        """锚㉒：histRowEl 用 m.think/m.think_secs 还原胶囊（content 保持干净）。"""
        js = _read("mobile_app.js")
        self.assertIn("m.think ? { text: m.think, secs: m.think_secs } : null", js,
                      "历史双字段还原缺失")
        self.assertIn("thinkInfo.secs ? thinkSecsLabel(thinkInfo.secs)", js,
                      "历史胶囊必须带用时")

    def test_fast_retry_ladder(self):
        """锚㉓：回前台 15s 快梯窗口（3s 一试）替代 30s 固定周期。"""
        js = _read("mobile_app.js")
        self.assertIn("fast ? 3000 : 30000", js, "快梯周期缺失")
        self.assertIn("RELAY.fastRetryUntil = Date.now() + 15000", js,
                      "回前台快梯窗口置位缺失")

    def test_pc_dual_field(self):
        """锚㉔：PC 读史层 think 字段提取+落库 think_secs。"""
        dash = _read("xiaoju3_dashboard.py")
        self.assertIn('m.setdefault("think", mm.group(1).strip())', dash,
                      "读史层 think 提取缺失")
        self.assertIn('entry["think_secs"] = round(float(think_secs), 1)', dash,
                      "落库 think_secs 缺失")




class PillLayoutAndDraftAnchors(unittest.TestCase):
    """M2.11.5 真机三死角锚：胶囊垂直脱钩/草稿可视化/黄条联动。"""

    def test_pill_vertical_decoupled(self):
        """锚㉕：botRowEl 返回 fragment（思考行+气泡行真兄弟）+胶囊 nowrap。"""
        js = _read("mobile_app.js")
        self.assertIn("var frag = document.createDocumentFragment();", js,
                      "fragment 结构缺失（嵌套挤压病根）")
        self.assertIn("btn.style.whiteSpace = 'nowrap';", js, "胶囊折行防线缺失")
        self.assertNotIn("'[已存草稿箱]'", "此串已退役") if False else self.assertNotIn(
            "text + '  [已存草稿箱]'", js, "气泡死文本必须退役")

    def test_draft_visualization(self):
        """锚㉖：提示条+抽屉+删除+自动清。"""
        js = _read("mobile_app.js")
        html = _read("mobile.html")
        self.assertIn('id="mDraftStrip"', html, "提示条元素缺失")
        self.assertIn("📦 离线模式：有 ' + n + ' 条消息待发送", js, "提示条文案缺失")
        self.assertIn("function openDraftDrawer", js, "抽屉缺失")
        self.assertIn("function draftRemove", js, "删除操作缺失")

    def test_banner_draft_linkage(self):
        """锚㉗：重连期横幅携带积压数。"""
        js = _read("mobile_app.js")
        self.assertIn("'正在重连电脑（后台恢复中，有 ' + nd + ' 条消息待发）'", js,
                      "黄条草稿联动文案缺失")




class BulletproofLayoutAnchors(unittest.TestCase):
    """M2.11.6 队长红线令锚：防弹布局+图标统一+可见版本。"""

    def test_nested_row_forced_column(self):
        """锚㉘：嵌套 .msg-row 强制纵向（旧嵌套形态即便复活也压不碎）。"""
        css = _read("mobile.css")
        self.assertIn(".msg-row .msg-row {", css, "嵌套翻转规则缺失")
        self.assertIn("flex-direction: column;", css)
        self.assertIn(".msg-row { display: flex; width: 100%; min-width: 0; }", css)

    def test_bubble_hardening(self):
        """锚㉙：气泡 85% 封顶+min-width:0+bubble-content 加固。"""
        css = _read("mobile.css")
        self.assertIn("max-width: 85%", css, "队长令 85% 封顶")
        self.assertIn(".bubble-content {", css, "bubble-content 规则缺失")
        self.assertIn("flex: 1;", css)

    def test_icons_unified(self):
        """锚㉚：输入栏图标统一 24x24 stroke-2（2026-12-05 批200 改语义；
        批204 扩「电脑文件」入菜单后计数 6→7）。

        旧语义（至 2026-12-04）：24x24 恰好 6 处 = 输入栏 5 钮（附件/传文件/
        剪贴板/麦克风/发送）+ 抽屉 1 钮，钉的是「5 钮平铺」的旧布局。
        批200：发送键与电脑端统一为向上箭头（22x22 stroke-2.5，照
        index.html:2469），不再是 24x24 的纸飞机；输入栏常驻改为「＋/麦克风/
        发送」三钮，附件/传文件/剪贴板三钮收进 #mPlusMenu（id 不变、原绑定
        照旧）。批204：电脑文件（mPcFilesBtn）第四钮进菜单。
        故 24x24 计数 = 「＋」+ 麦克风 + 菜单内四钮 + 抽屉 1 钮 = 7。
        下面逐条钉住新结构，防有人把旧布局或纸飞机改回来。"""
        html = _read("mobile.html")
        self.assertEqual(html.count('width="24" height="24"'), 7)
        # 发送键：与电脑端同形态（向上箭头 22x22 stroke-2.5）
        self.assertIn('<path d="m5 12 7-7 7 7"/><path d="M12 19V5"/>', html,
                      "发送键必须是向上箭头（与电脑端 .send-btn 同形态）")
        self.assertNotIn('<polygon points="22 2 15 22 11 13 2 9 22 2"/>', html,
                         "纸飞机图标回流——发送键须与电脑端统一为向上箭头")
        # 「＋」菜单存在且默认收起；四个低频钮在菜单内
        self.assertIn('id="mPlusMenu"', html)
        i_menu = html.index('id="mPlusMenu"')
        i_end = html.index("</footer>", i_menu)
        menu = html[i_menu:i_end]
        for bid in ("mAttachBtn", "mDropBtn", "mClipBtn", "mPcFilesBtn"):
            self.assertIn('id="%s"' % bid, menu, "%s 必须在「＋」菜单内" % bid)
        # 常驻行只许三钮：「＋」在行首、其后是输入框、麦克风、发送
        i_row = html.index('class="composer-row"')
        row = html[i_row:i_menu]
        self.assertEqual(row.count("<button"), 3, "常驻行必须恰好 3 个按钮")
        self.assertLess(row.index('id="mPlusBtn"'), row.index('id="mInput"'),
                        "「＋」必须在输入框左侧")
        self.assertLess(row.index('id="mInput"'), row.index('id="mMicBtn"'))
        self.assertLess(row.index('id="mMicBtn"'), row.index('id="mSendBtn"'))

    def test_composer_not_squeezed(self):
        """锚㉜（2026-12-05 批200）：输入栏不许再被挤成一坨。

        病根=5 个 48px 钮 + 间距/内边距共吃 296px，360 宽手机上输入框只剩
        64px（约 3 个汉字）。钉住：常驻钮 40px、发送键与电脑端同蓝同置灰、
        「＋」菜单开关已接 JS。"""
        css = _read("mobile.css")
        self.assertIn("width: 40px;", css, "常驻钮须为 40px")
        self.assertNotIn("width: 48px;                   /* 语音/发送钮 48px",
                         css, "48px 常驻钮回流——输入栏又会被挤没")
        self.assertIn(".round-btn--primary { background: #2563eb; color: #fff; }",
                      css, "发送键须与电脑端 .send-btn 同蓝 #2563eb")
        self.assertIn(".round-btn--primary:disabled { opacity: 0.4;",
                      css, "发送键空态须与电脑端同种置灰（opacity 0.4）")
        self.assertIn(".plus-menu[hidden] { display: none; }", css)
        js = _read("mobile_app.js")
        self.assertIn("function bindPlusMenu()", js, "「＋」菜单开关未接 JS")
        self.assertIn("bindPlusMenu();", js, "bindPlusMenu 未在 init 挂载")

    def test_visible_version(self):
        """锚㉛（2026-11-07 队长立宪重构）：终端版本号互不相关——手机
        APP_VERSION 不再对齐 xiaoju3.py XIAOJU3_VERSION，唯一来源=
        build_apk.py --version-name（打包时写入）。锚语义改为：APP_VERSION
        常量存在 + 注释声明独立版本纪律；三源一致性由
        sync_front_version.py（仅复制不改值）+ 闸四保证。"""
        import re
        js = _read("mobile_app.js")
        self.assertRegex(js, r"var APP_VERSION = '小橘3号手机端 v[\d.]+';")
        self.assertIn("终端版本号互不相关", js)


if __name__ == "__main__":
    unittest.main()
