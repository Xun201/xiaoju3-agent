> ⚠️ **本文件为旧版留底（v2 审计版，2026-10-31，生产 v2.2.1 基线）。最新版已替换为同目录下的《用户界面设计文档.md》**，请以新版为准。

# 小橘3号（xiaoju3-agent）用户界面设计文档

| 项目 | 内容 |
| --- | --- |
| 项目名称 | 小橘3号（xiaoju3-agent）——住在家用设备里的私人 AI 管家 |
| 文档名称 | 用户界面设计文档 |
| 更新日期 | 2026-10-31（v2 审计版） |
| 版本基线 | 生产 v2.2.1 |
| 仓库 | <https://github.com/Xun201/xiaoju3-agent> |

> **状态标记**：🟢 已实现｜🔶 部分/实验｜🔜 规划中
>
> **审计口径（如实说明）**：本版为 2026-10-31 UI 级审计刷新——界面实态对齐生产 v2.2.1（色块化布局/流式/思维链卡/协作面板等 10 月迭代全部入档）；并按铁律二对照 2025-2026 年 AI 聊天产品 UI 共识模式做了逐项校验（§7 对照表）。移动端界面不再展开于本文档，**派生子文档见 `_dev/docs/design_mobile_*.md`**（三文档驱动铁律）。

小橘3号的界面由"网页控制台 + 桌宠独立窗口 + QQ 端 + 终端 CLI + Android APK"构成。

---

## 1. 设计语言与风格定位

### 1.1 风格定位

- **色块化布局（2026-10-29 终版口径）**：左灰右白双色硬拼接——侧栏浅灰 `#fafafa` 满幅、聊天区纯白、分界线由 `.sidebar` border-right 承载（默认 1px 浅灰 / hover+拖拽 2px 点缀蓝 `#2563eb`）；resizer 热区 4px 纯透明；接缝零第三色（杂质带禁令）。滚动条视觉整体隐藏（滚轮/触摸保留）。
- **技术形态**：零框架、零构建链，样式内联+独立 CSS 注入；SVG 图标统一收编 `console.js ICON_SVGS` 表（Lucide/Feather 线性风）。**UI 图标禁用 Emoji 铁律**（AGENTS.md 最高工程纪律）——按钮/菜单/芯片一律内联矢量 SVG；消息正文与 Toast 文案中的 Emoji 属内容表达不受限（如 🧠 思考卡为队长验收既定设计）。
- 侧栏默认宽 375px（可拖拽 300~55% 视口，双击复位，ui_pref 持久化）。

### 1.2 设计令牌表（现行实态）

| 令牌 | 值 | 用途 |
| --- | --- | --- |
| 侧栏底 | `#fafafa`（v0-n50 族） | 左栏满幅 |
| 聊天区底 | `#ffffff` | 右栏满幅 |
| 主色 | `#2563eb` | 点缀蓝（分界线 hover/拖拽、链接、主按钮） |
| 深蓝 | `#203170` 系 | 用户气泡/历史品牌色 |
| 状态色 | 绿 `#22c55e` / 橙 `#f59e0b` / 红 `#dc2626` | 连接/警告/错误 |
| 圆角 | 气泡 10px / 卡片 12px / 按钮 8-10px | 控件层级 |
| 字体 | Segoe UI 系统栈 | 全局 |
| 动效 | 0.2-0.3s ease；按压回弹 cubic-bezier(.34,1.56,.64,1) | 桌宠/气泡 |

### 1.3 主题演进 🔜

全站橘色主题（与狐狸娘形象同源色）与皮肤系统保持规划；浅色双栏为现行唯一主题。

---

## 2. 页面总体布局（桌面控制台 `:5003/console`）

```text
┌──────────────────────────────────────────────────────────────────┐
│ 顶栏: 🦊标题 · 刷新 · 铃铛(音效) · 朗读开关 · 🔑密钥 · ⚙ 设置      │
├──────────────┬┬───────────────────────────────────────────────────┤
│ 侧栏 #fafafa ││  聊天区 #ffffff（Tab: 对话/终端/密钥/协作）          │
│ ·连接状态卡   ││  ┌─────────────────────────────────────────────┐ │
│ ·系统状态卡   ││ │ 消息流: 小橘白卡左 / 用户深蓝右                │ │
│  CPU/内存/温度││ │  · 思维链折叠卡 🧠已思考(x秒)                  │ │
│ ·天气卡      ││ │  · Markdown 表格(气泡内横滑)                  │ │
│ ·待办卡      ││ │  · HITL 确认卡(📋摘要+预设钮+自定义输入)       │ │
│  P0-P3+图钉  ││ │  · 协作气泡(🧠秘书蓝/🔧包工头灰/👑老板绿)      │ │
│ ·插件卡(▶chip)││ └─────────────────────────────────────────────┘ │
│ ·记忆卡(#363)││  ┌───────────────────────────┬──────┐           │
│ ·工具面板    ││  │ 输入框(附件＋/麦克风/SVG)  │ 发送  │           │
├──────────────┴┴───────────────────────────┴──────┴───────────┤
│ resizer 4px 热区（hover 浮现 2px 点缀蓝，拖拽调宽 300~55%）        │
└──────────────────────────────────────────────────────────────────┘
```

- 通信：状态轮询（2s）+ 聊天 SSE 长连接（`/api/chat/stream`）+ 协作 SSE（`/api/events`、`collab_msg`）——**新增长连接端点必验 werkzeug threaded**（假死教训入档）。
- 现代弹窗：showConfirm 深遮罩白卡蓝胶囊钮（原生 confirm 已绝迹）。
- 消息工具栏：复制/朗读/点赞点踩（本地互斥）。

## 3. 聊天窗口

| 能力 | 说明 | 状态 |
| --- | --- | --- |
| 流式渲染 | SSE 双帧 think/answer；骨架卡→思考中→流式直出 | 🟢 |
| 思维链折叠卡 | 默认收起"🧠 已思考（用时 x 秒）"，点击展开 | 🟢 |
| 表格 | renderRichTables 豆包风圆角容器，气泡内横滑（min-width:0 全链防撑爆） | 🟢 |
| 排队条 | 生成中排队+立即执行（中断流式）+删除 | 🟢 |
| HITL 确认卡 | 协议行 @options:/@summary:（解析剥离，围栏免疫）→ 卡片=摘要行+多预设钮（同意绿/驳回红）+自定义输入框+防重入 | 🟢 |
| 协作气泡 | 三色（秘书🧠/包工头🔧/老板👑，内联 SVG 角标）+thinking 折叠条 | 🟢 |
| 历史加载 | 刷新后加载后端历史（think 剥离） | 🟢 |
| 语音输入 | 麦克风按钮→本地 STT→入输入框 | 🟢 |
| 朗读 | WebAudio 铃铛音效+TTS 朗读开关（自持引擎兜底） | 🟢 |
| XSS 防护 | 回复转义后渲染；用户消息 textContent | 🟢 |

## 4. 侧栏卡片族

| 卡片 | 内容 | 状态 |
| --- | --- | --- |
| 连接状态 | 当前 base/探活态；失联橙色横幅 | 🟢 |
| 系统状态 | CPU/内存/温度（>80% 变红） | 🟢 |
| 天气 | /api/weather 三态降级；区县展示 | 🟢 |
| 待办 | P0-P3 分区折叠+紧凑视图+图钉 pin+编辑模式 | 🟢 |
| 插件 | 清单+启停+快捷指令 chip（▶ 一键发起） | 🟢 |
| 记忆 | #363 面板：列表+脱敏+删除（hover 浅红） | 🟢 |
| 密钥 | 🔑 Tab 承载，四方互斥注册表 | 🟢 |
| 工具面板 🧰 | 二维码配对/插件管理/主动性监控等 | 🟢 |

## 5. 桌宠

- **形态切换（2026-10-28 拍板）**：网页内嵌桌宠（desktop-pet.js）已从 index.html 退役；现为 **tkinter 独立窗口方案**（零新依赖，pet_pref 三开关缺省关）。拖拽/吸附/翻转/按压形变/随机台词/程序合成音效（WebAudio）均延续 🟢。
- per-pixel 点击穿透需独立透明窗口（pywebview #311 侦察已批）🔜；情绪 0 新图用 CSS 滤镜方案 🔜。

## 6. 移动端界面（派生文档统领）

- **现状 🟢/🔶**：APK（Capacitor 6.2.3）瘦客户端=扫码配对门（getUserMedia+BarcodeDetector+jsQR 兜底）+ 探活自愈 + 错误红条上屏诊断 + 三击标题诊断面板；历史上复用桌面页在窄视口下曾发生 CSS 层叠事故（@media 被同特异性后声明压死），已确认为**结构性缺陷**。
- **立项 🔜**：移动端改用**独立 mobile.html 专用入口**（方案 C），三份子文档为单一事实源：`_dev/docs/design_mobile_architecture.md`（架构）/ `design_mobile_features.md`（功能裁剪对照表）/ `design_mobile_ui.md`（触控界面规范）。手机浏览器窄视口同走 mobile.html；桌面体验零改动。

## 7. 2026 业界共识对照（AI 聊天产品 UI 模式逐项校验）

> 查证来源见文末 [1]-[9]。结论：小橘桌面端已对齐 8/10 项共识，差距集中在移动端与 Artifacts 类侧板。

| # | 业界共识模式 | 业界依据 | 小橘现状 |
| --- | --- | --- | --- |
| 1 | 消息按 parts 流式渲染（text/reasoning/tool 分段） | Vercel AI SDK Stream Protocol [1] | 🟢 SSE think/answer 双帧+工具 ack 帧 |
| 2 | Reasoning 折叠卡（默认收起可展开） | AI Elements Reasoning [1] | 🟢 思维链折叠卡 |
| 3 | 工具调用卡（状态机 pending/running/done/error） | Vercel tool parts 状态机 [1] | 🟢 总线 ack+排队条+看门狗（简化形态）|
| 4 | HITL 确认卡（批准/拒绝/可编辑参数） | OpenAI Agents SDK needs_approval [2]；Vercel approval-requested 态 [1] | 🟢 确认卡（摘要+预设钮+自定义输入）——超时策略无业界权威规范，自定 |
| 5 | Generative UI（结构化结果→原生组件） | Vercel Generative UI [1] | 🟢 表格/天气卡/选股表格 |
| 6 | Artifacts 侧板（长内容出会话区） | Claude Artifacts [3] | 🔜 规划（文档/电子书预览可套用） |
| 7 | 透明与信任（徽章/免责声明/降级路径） | Microsoft Copilot design guidance [4] | 🟢 来源徽标+选股免责声明+失败兜底文案 |
| 8 | 气泡排版 fit-content + max-width ~75-80% | OTTO 设计系统/业界惯例 [5][6] | 🟢 桌面 70%；移动端将按 75-80% 执行 |
| 9 | 移动输入硬规：字号 ≥16px 防 iOS 缩放；键盘适配 interactive-widget(Chrome 108+)/visualViewport | CSS-Tricks [7]；Chrome blog [8] | 🔜 移动端子文档已采纳为硬规 |
| 10 | 响应式导航：<600dp 用 modal drawer | M3 Navigation drawer [9] | 🔜 移动端抽屉方案对齐 |

## 8. 交互规范汇总（事件 → 响应，现行实态）

| 事件 | 响应 | 状态 |
| --- | --- | --- |
| 每 2s | 轮询 /api/status | 🟢 |
| 发送消息 | 骨架卡→SSE 流式→done 落历史；失败看门狗 45s | 🟢 |
| 生成中再发消息 | 排队条（立即执行/删除） | 🟢 |
| 拖拽 resizer | 侧栏宽 300~55%，ui_pref 持久化（retry×3 防竞态） | 🟢 |
| 双击 resizer | 复位默认宽 | 🟢 |
| 折叠待办分组 | 自动退出紧凑视图（quota 跨组共享事故修复） | 🟢 |
| HITL 钮 | 写回 TASK_BUS [老板拍板]+防重入 | 🟢 |
| 麦克风 | start 幂等 200+busy 守卫；回声门收窄 | 🟢 |
| 二维码配对 | /api/pairing/info → APK 扫码逐候选探活 | 🟢 |
| 危险操作 | showConfirm 弹窗（删除/清空/覆盖） | 🟢 |
| 探活失败 | 错误红条+诊断面板（三击标题：UA/base/localStorage/错误） | 🟢 |

---

## 9. 规划路线图（UI 线，2026-10-31 刷新）

| 阶段 | 能力 | 说明 |
| --- | --- | --- |
| 立项 | 移动端 mobile.html 三件套 | 子文档等拍板；含键盘/安全区/触控目标硬规 |
| 近期 | 待办操作底部弹层（移动端）、消息操作（长按复制） | 对齐 M3 bottom sheet |
| 近期 | Artifacts 式侧板评估 | 文档/电子书/视频转写结果预览 |
| 中期 | 全站橘色主题与皮肤系统；音效体系扩展 | 素材 CC0 合规 |
| 中期 | PWA manifest 评估（手机浏览器轻量入口） | 与 APK 主载体并存，缓存策略需过"探活模型冲突"审计 |
| 远期 | 情绪气泡/状态展示、语音唤醒悬浮窗 | 拟真交互配套 |

---

本文档为桌面与全端 UI 的总纲；移动端细化以 `_dev/docs/design_mobile_*.md` 为单一事实源（总纲统领派生）。文档不含任何密钥或敏感信息。

## 【参考资料】（2026-10-30/31 查证，铁律二扩展条款）

1. Vercel AI SDK UI 文档（tool parts 状态机 / Reasoning / Stream Protocol / Generative UI）：https://ai-sdk.dev/docs/ai-sdk-ui/chatbot-tool-usage ；https://ai-sdk.dev/docs/ai-sdk-core/reasoning ；https://ai-sdk.dev/docs/ai-sdk-ui/generative-user-interfaces
2. OpenAI Agents SDK, *Human-in-the-loop*：https://openai.github.io/openai-agents-python/human_in_the_loop
3. Claude 官方帮助，*What are Artifacts*：https://support.claude.com/en/articles/17153992-what-are-artifacts-and-how-do-i-use-them
4. Microsoft Learn, *Copilot agent design guidance and best practices*（accurate/actionable/engaging；Adaptive Cards 内联操作；透明与信任）：https://learn.microsoft.com/en-us/microsoft-365/copilot/employee-self-service/design-best-practices
5. OTTO 设计系统（气泡 fit-content、上限容器 80%）：https://zeroheight.com/730aa8112/p/20baed
6. Samuel Kraft, *CSS chat bubbles*（max-width+flex 气泡实现参照）：https://samuelkraft.com/blog/chat-bubbles-css
7. CSS-Tricks, *16px or Larger Text Prevents iOS Form Zoom*：https://css-tricks.com/16px-or-larger-text-prevents-ios-form-zoom/
8. Chrome 官方博客, *Prepare for viewport resize behavior changes*（interactive-widget 三值，Chrome 108+）：https://developer.chrome.com/blog/viewport-resize-behavior
9. Material Design 3, *Navigation drawer*（modal drawer 用于 <600dp 紧凑窗口）：https://m3.material.io/components/navigation-drawer/overview ；M2 遗留宽度惯例（320dp/屏宽−56dp）：https://m2.material.io/components/navigation-drawer
10. Material 3 Expressive（2025-05-20 I/O 发布）：https://m3.material.io/blog/building-with-m3-expressive
11. Apple HIG（Text Fields / iMessage apps and stickers）：https://developer.apple.com/design/human-interface-guidelines/text-fields
12. 项目内部依据：`_dev/SYNC_DEEPSEEK.md`（2026-10 批次战报）、`docs/dev_changelog_*.md`
