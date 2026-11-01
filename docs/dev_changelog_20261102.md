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
