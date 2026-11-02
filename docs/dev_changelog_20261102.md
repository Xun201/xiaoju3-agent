# 开发者日志 2026-11-02

## 凌晨段：队长真机截图初步反馈+全量归档

> 【补写时间：2026-11-02 00:20】【真实发生时间：2026-11-01 21:00 → 2026-11-02 00:15 深夜连环修】

### 决策背景
队长在 v1.1.4（强制诊断版）真机测试中发现：UI 完整渲染 ✓ vConsole 弹出 ✓ 白屏根治 ✓——但中继连接持续失败（L0 状态）。从 21:00 到 00:15，ZCode 闭关连环修六版测试包（v1.2.1.1→.6），每版根治一层但暴露下一层。

### 候选方案对比与拍板

**问题一：中继连接Pending死锁**
- 候选A：linkCheck 跳过+fetch 挂起 Promise（M2.9 写的"防"逻辑）
- 候选B：tunnelFetch 无分级超时+无发送前置检查
- 候选C：.then(tunnelResponse) 二次包装流式 Response
- 拍板：三候选全是真凶——连环修：.1 废除死锁+.2 超时分级+.3 去二次包装

**问题二：30 秒白屏等配对门**
- 候选A：failStreak===3 才弹门（3×15s=45s）
- 候选B：无兜底定时器
- 候选C：双横幅打架（黄"未连接"+蓝"等待上线"）
- 拍板：.4 首败即弹+2s 兜底+横幅互斥

**问题三：PC 隧道下线导致手机无声死**
- 候选A：手机 wave 重试 20s×3 后静默
- 候选B：PC 隧道进程无守护
- 拍板：.5 wave 持续重试+等待主机横幅+PC 隧道重启+watchdog

**问题四：200 数据在手但 UI 白屏**
- 候选A：r.json() 解析空串（Response 被二次包装消耗）
- 候选B：streamEl() 返回 null（DOM 元素找不到）
- 候选C：histRowEl() 渲染函数抛异常被 catch 吞
- 拍板：.6 五层日志+暴力 innerHTML 兜底+门不秒关（明早 vConsole 定案）

### 六版测试包完整链

| 版本 | 根治层 | 核心改动 | 遗留 |
|---|---|---|---|
| v1.2.1.1 | 死锁 | 废除 linkCheck skip+fetch 挂起 | 超时未生效 |
| v1.2.1.2 | 超时 | 分级 3s/5s+前置检查+历史 fire-and-forget | Response 二次包装 |
| v1.2.1.3 | Response | 去掉 .then(tunnelResponse) 二次包装 | 45s 等门 |
| v1.2.1.4 | 等门 | 首败即弹+2s 兜底+双横幅互斥 | PC 隧道下线 |
| v1.2.1.5 | 隧道 | wave 持续重试+等待主机横幅+隧道重启 | 渲染诊断 |
| v1.2.1.6 | 渲染 | 5 层日志+暴力兜底+门不秒关 | **等明早定案** |

### 架构演进（同晚发生）
1. **JS 拆外件**：mobile.html 从 1.6MB → 44KB（libsodium/jsQR/core/mobile_app 四独立文件+链式加载器）
2. **vConsole 集成**：腾讯 3.15.1，286KB 本地化，连点 7 次版本号开启
3. **四级版本号立宪**：主.次.修订.构建；第四位=测试；封板须全绿+队长真机验收
4. **C 盘禁写红线**：产出唯一存放地 F 盘交付中心
5. **云端 CORS 中间件**：server.py build_app 加 cors_mw
6. **结构化事件流**：agent_events.jsonl+query_events.py+Fix-after-log 铁律

### 坑库新增（今晚血泪四条）
1. 🔴 严禁对 fetch Response 二次包装——流式 body 只能消费一次
2. 🔴 配对门弹出时机=体验生命线——首败即弹+2s 兜底
3. 🔴 PC 隧道进程=单点故障——手机端需等待主机 UX+PC 端需 watchdog
4. 🔴 bat timeout 跨平台语法（Windows /t vs Linux -t）= 疯狂刷屏死循环

### 部署状态
- 云端 198.18.6.73:8443 — active + CORS + /pair + 限流
- PC 生产 — 最新 exe 部署 + tunnel ESTABLISHED + Python watchdog
- 交付中心 — v1.2.0 保底 + v1.2.1.6 最新
- 明早一键启动 — _dev/morning_boot.bat

### 明早待办
1. 队长双击 morning_boot.bat → 全服务拉起
2. 装 v1.2.1.6 → 配对 → 看 vConsole [history] 日志定案渲染问题
3. 验收通过 → 封板 v1.2.1 正式版

---

## 晨间事故批：手机 key=no 白屏→隧道随生产自启+等待态 UX（v1.2.1.7/vc27，2026-11-02 09:2x-09:5x）

### 讨论背景
队长晨间真机 vConsole 截图糊脸：`Error: 隧道未就绪 (ws=open key=no) : /api/history`——手机 WS 已连云端信令，但等不到 PC 的加密密钥，tunnelFetch 前置拒绝拉历史。Error 栈实锤触发链：2s 强刷(1388)→loadHistory(2325)→window.fetch 包装(1317)→tunnelFetch 前置检查(1200)。

### 根因（两层）
1. **主因**：PC 早重启后隧道零自启——tunnel_run.bat 与 tunnel_watchdog.py 均未注册开机自启；dashboard 内置隧道挂钩（XIAOJU3_TUNNEL_ENABLED）缺省关且生产 .env 未配；morning_boot.bat 需人工双击未执行。手机对云端挥手，PC 根本不在线。
2. **放大器**：v1.2.1.6「catch 绝不静默」把等待期的隧道未就绪异常以 Error 糊进 vConsole。

### 候选对比与拍板
- 自启方案对比：A. 生产 .env 开内置挂钩（隧道随生产进程生灭，产品级，exe 11-01 18:18 构建已含挂钩）vs B. HKCU Run 注册 watchdog+bat（本机特调味，bat/路径硬编码脆）。**拍板 A**。
- 单一所有者判定：云端 server.py:41「重复 device_id 注册=顶掉旧连接(4001)」→进程内+外置双客户端必互踢震荡→**外置 watchdog+bat 退役**（进程内线程自带重连退避，本身就是 watchdog）。
- 隧道生命周期⊆生产生命周期是正确架构：生产死了隧道无意义（5003 没人应答）。

### 落地
1. 生产 `F:\XUNandxiaoju3\xiaoju3_data\.env` 追加 TUNNEL 七键（备份 .bak-20261102-tunnelauto；identity 指仓库既有文件保 fp=478985f0-ROTATED 连续性）
2. mobile_app.js 五刀：loadHistory 等密钥早退（info）+catch 区分隧道未就绪（warn 不 error）+三处横幅统一「正在等待电脑下发密钥…」
3. 版本锚活锚化：vc21 死值锚（两处）在 vc22→27 期间全程漏更→改「只升不降>=21+四级格式」活锚
4. test_disabled_by_default 隔离修正：钉 _PROD_ENV 到临时路径（生产机开 ENABLED 后 .env 兜底捞回 popped 键的污染实锤）
5. v1.2.1.7/vc27 三道闸出厂→交付中心（SHA 4c49ada00fb0530497bba217b0fea69687da02c1dfc2a9b96e919c7906c8aca4）

### 验证
生产重启后 netstat ESTABLISHED 属主=xiaoju3.exe PID3476；云端 `/api/online?account_id=xiaoju` 实抓 PC-XIAOJU connected_at=09:34:18；run_secure_e2e 21 PASS/0 FAIL；APK 解包 grep 新文案 4+1 处；全仓 3180 passed/13 skipped/0 failed（skipped 5→13 为环境相关，封板门再核）。

### 坑（新入）
- 🔴 **printf 追加 .env=反斜杠葬场**：`\relay` 的 `\r` 被解释成回车，路径行全毁（`_delay`/TAB 乱码实锤）——写含反斜杠路径的配置必须 Write 工具/heredoc 纯文本，禁 printf 格式串。
- 🔴 **管道吃退出码**：`pytest | tail` 的退出码是 tail 的——构建/测试判成败必须看输出里的 passed/failed 原文，不能信管道退出码。
- 🔴 **测试环境耦合**：_load_env 类「os.environ+真身配置文件兜底」设计会让测试被部署机配置打穿——涉 config 文件的测试必须钉住配置路径。
- P3 记账：run_secure_e2e.py render_png 在 Py3.14 下 r.stdout=None（PNG 证据生成挂，协议链无恙）；client_mock 被 M2.7 V3 token 方案拒（/api/online 已替代观察用途）。
