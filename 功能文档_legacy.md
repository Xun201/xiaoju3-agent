> ⚠️ **本文件为旧版留底（v2 审计版，2026-10-31，生产 v2.2.1 基线）。最新版已替换为同目录下的《功能文档.md》**，请以新版为准。

# 小橘3号（xiaoju3-agent）· 功能文档

| 项目 | 内容 |
| --- | --- |
| 项目名称 | 小橘3号（xiaoju3-agent） |
| 文档名称 | 功能文档 |
| 更新日期 | 2026-10-31（v2 审计版） |
| 版本基线 | 生产 v2.2.1 |
| 仓库地址 | https://github.com/Xun201/xiaoju3-agent |
| 开源协议 | MIT（产品口径，以仓库 LICENSE 为准） |

> **状态标记**：🟢 已实现（生产实证）｜🔶 部分/实验（在用但有限制或观察期）｜🔜 规划中
>
> **审计口径（如实说明）**：本版为 2026-10-31 功能级审计刷新——功能清单对齐生产 v2.2.1 实态；并按铁律二做了**业界能力边界查证**（Computer Use/跨 App 协作/主动推送等），据此新增 §10"能力边界与合规"，重新校准规划路线。行号级源码引用已移除，改以模块名锚定。

小橘3号是住在家用设备里的私人 AI 管家（橘色狐狸娘）：QQ、网页控制台、Android APK、终端 CLI 四入口；陪聊、记事、管待办、控家居、做信息辅助。定位（2026-10-31 修订）：**AI 伙伴/管家——非家庭控制中枢、非恋爱模拟（陪伴向以现有插件程度为准，不再强化）；桌面全自动操控按分阶段演进推进：技能录制回放 → 沙箱内全自动执行（早期 HITL 确认仅为调试过渡，稳定后全自动=「豆包模式」）**（路线草案见 `_dev/design_desktop_automation_roadmap.md`）。

---

## 1. 功能总览（2026-10-31 实态）

| 功能 | 说明 | 状态 | 入口 |
| --- | --- | --- | --- |
| 端云双脑对话 | 云端 DeepSeek 全权接管（流式+思考链），本地模型降级兜底 | 🟢 | 全端 |
| 统一拦截总线 | 选股/幂运算等强拦截，通道无关秒回 | 🟢 | QQ+控制台 |
| 意图路由 | 规则意图直达+语义工具调用，自然语言即指令 | 🟢 | 全端 |
| 记忆体系 | 显式"记住"+自动沉淀+RAG 兜底+记忆面板管理 | 🟢 | QQ+控制台 |
| 人格系统 | 四维人格沉淀+关系化模式+狐狸人格档位 | 🟢/🔶 | 自动 |
| QQ 生命体 | 主动唤醒、语音、表情包、每日回放、社交串门 | 🟢/🔶 | QQ |
| 语音双工 | 麦克风语音输入（本地 STT）+ 回复朗读（Edge-TTS） | 🟢 | 控制台+QQ |
| 待办管理 | 分区优先级+pin 固定+老化递补+紧凑视图 | 🟢 | 控制台+对话 |
| 记账 | "记一下账"直达落盘 | 🟢 | 对话 |
| 天气 | Open-Meteo 真数据+坐标兜底表+每日配额 | 🟢 | 对话+控制台 |
| 炒股辅助 | 三层选股流水线+政策面解读+合规声明 | 🟢 | 控制台（QQ 屏蔽） |
| 网页阅读/搜索 | 发链接总结+多源联网搜索降级链 | 🟢 | 对话 |
| 文档/视频 | 文档入库（切片+向量管理）、视频转写 | 🟢 | 控制台 |
| 电子书导出 | 对话导出电子书 | 🟢 | 对话 |
| 智能家居 | HA 八类实体+场景规则心跳+儿童锁 HITL | 🟢 | 对话+自动 |
| 桌宠 | tkinter 独立窗口（拖拽/吸附/翻转/台词/音效，默认关） | 🟢 | 桌面 |
| 协作面板 | 多方协作总线（秘书/包工头/老板气泡+HITL 确认卡） | 🟢 | 控制台 |
| 权限分级 | LV1-LV4 TOTP+儿童锁+物理开关底线 | 🟢 | 全端 |
| 一键部署 | Inno 安装器+自启+守护三进程 | 🟢 | Windows |
| 手机端 | APK 瘦客户端（扫码配对+探活自愈） | 🟢/🔶 | Android |
| ADB 手机接管 | 截图/点击/UI 解析/视觉点击 | 🔶 挂起 | LV4 |
| 灵魂备份迁移 | /soul_export //soul_import + PeerWatch 守望 | 🟢 | QQ |

## 2. 对话与问答

### 2.1 端云双脑对话 🟢

- **是什么**：云端 DeepSeek 全权接管生成（QQ 通道 `XIAOJU3_QQ_CLOUD_TAKEOVER=1`；控制台闲聊强制云端），支持流式输出与思考链（控制台默认 deepseek-reasoner，可 env 调整）；云端异常自动降级本地模型兜底。
- **多脑重组依据**（2026-10-28 真机验收）：本地 1.5B 存在工具编造/语言漂移/人称混乱等能力边界死法；基准实测显示端云逐条协同"省 token 但耗时负收益"——故云端主脑、本地降级，路由决策透明。
- **流式体验**：控制台 SSE 双帧（think/answer）→ 思维链折叠卡（"已思考（用时 x 秒）"，点击展开）+ 正文流式渲染；云端回复落盘历史。

### 2.2 消息体验 🟢

- Markdown 精修：表格（气泡内横向滑动）、行内代码、标题、粗体、贴左铁律。
- 排队条：生成中再来消息→排队（立即执行/删除），生成结束自动补发。
- 思考占位：骨架卡→思考中→直出，看门狗 45s 防挂死。
- 现代确认弹窗（showConfirm）：删除/清空/覆盖类危险操作统一 Modal。

### 2.3 多入口 🟢

QQ 私聊直说/群聊 @ 或触发词；控制台 `:5003/console`；APK 扫码配对后同 API；终端 CLI（/help 分级菜单）。

## 3. QQ 通道（生命体形态）

| 能力 | 说明 | 状态 |
| --- | --- | --- |
| 拟人节奏 | 防抖桶 20-30s 延迟回复；间隔 3-6s；动作旁白出口剥离（金样本回归） | 🟢 |
| 保命模式（新号风控） | 日限 40 条静默到次日+选股屏蔽引导去控制台；NapCat token 认证；发送回执校验（retcode==0+message_id 才算送达） | 🟢 |
| 主动唤醒 | waker：静默 4h+quiet 时段+日限 5+张力双轨；自然化语感（表情与文字连贯死命令）；幽灵追问双保险拦截 | 🟢 |
| 语音 | Edge-TTS 晓伊（≥7.3.1）+pyttsx3 兜底；概率编排（语音 30%/表情 25%） | 🟢 |
| 表情包 | 三轨图库（base/user/cache）+双源搜图+GLM-4V 视觉质检（≥7 分才发）+自沉淀 | 🟢 |
| 每日回放 | 03:00 后回放固化 facts（过去式体，不补旧账） | 🟢 |
| 社交串门 | 社交池随机好友寒暄；24h 冷却+日限 3+fail-closed | 🟢/🔶 观察期 |
| 发图 | /send_image（LV4，路径限工作区） | 🟢 |

## 4. 记忆与人格

| 能力 | 说明 | 状态 |
| --- | --- | --- |
| 显式记忆 | QQ"记住…"→ long_term.db；save_memory UPDATE 优先去重（唯一写入口保护） | 🟢 |
| 自动沉淀 | RAG 兜底：上下文压缩时提取偏好/计划/约定（第三人称 ≤5 条）落 summary_facts | 🟢 |
| 人格四维库 | A tags/B traits/C strategies/D taboos 沉淀+注入；每维 cap 5 条 | 🟢 |
| 关系化人格 | 五模式判定（含熟络）+事件触发节流+三段注入（开关控制） | 🟢 |
| 记忆管理 | 控制台记忆面板：列表+脱敏+删除；#363 一期 | 🟢 |
| 人称铁律 | 记忆落库前第一人称→第三人称转换；提示词双条款 | 🟢 |
| 语义召回 RAG | 向量检索按含义召回 | 🔜（summary_facts 为兜底层已上） |

## 5. 生活工具

| 功能 | 说明 | 状态 |
| --- | --- | --- |
| 待办 | todos.db：P0-P3 分区+紧凑视图（折叠交互自动退出）+pin 固定（老化/递补双跳过）+编辑模式 | 🟢 |
| 记账 | 自然语言记账落 account_book.json | 🟢 |
| 天气 | Open-Meteo；中文地名全等命中兜底坐标表（防"长沙→重庆长沙镇"）；区县展示；每日配额 5 | 🟢 |
| 电子书 | 对话导出电子书（.epub/.txt） | 🟢 |
| 视频转写 | 上传视频→faster-whisper base int8 转写（RTF≈0.07）；链接幻觉硬拦截 | 🟢 |
| 文档入库 | 上传文档→切片+向量；📚 知识库管理器（重挂/删除/schema 自愈） | 🟢 |
| 网页/搜索 | URL 抓取总结；多源搜索降级链 | 🟢 |
| 插件快捷指令 | 插件面板 chip 一键发起（选股/骰子/视频/文档） | 🟢 |

## 6. 炒股辅助 🔶

- 三层流水线：巨潮行业 PE top10（7 天回退）→ 新浪板块成分/现价 → 国企/集体启发式 5-20 元 cap3 → DeepSeek 政策面 1-2 句 → Markdown 表格（QQ 通道纯文本）。
- 合规硬编码：输出末尾强制"不构成投资建议"声明（14 锚含强制断言）；**QQ 通道选股强拦截屏蔽**（新号风控）。
- 护栏：45s 看门狗+单扫描闸+缓存 6h+异常友好兜底（异常类名不漏给用户）+Token 防刷（幂运算 M>100/N>10^9 绝不计算）。
- 数据源黑名单：东财 push2（频控重置计时）。

## 7. 智能家居

- **物理安全底线 ⚠️（最高优先级）**：危险设备必须保留独立物理机械开关，软件控制仅为辅助。
- HA REST 八类实体感知；开关/切换+空调调温（set_temperature）；LV3/LV4 按 domain 自动路由（lock/valve/阀→LV4）。
- 心跳：60s 轮询，快照无变化 0 token 跳过；场景规则（回家开灯/湿度加湿器）命中直执行；时间型传感器过滤+错误串归一防误判；HA 网络/配置类异常不计熔断（只计权限类）。
- 儿童锁 HITL：儿童用户危险操作→QQ 🔒 请求→在线成人 LV4 /approve 或 /deny。
- 挂起：多品牌直连协议（现阶段经 HA 集成）；ADB 手机接管（等硬件）。

## 8. 控制台功能（:5003/console）

- 五 Tab（对话/终端记录/密钥/协作/工具面板 🧰）+ 左侧栏（连接状态/系统状态/待办/插件/记忆等卡片）。
- 协作面板：总线监听 SYNC/TASK_BUS→SSE 推送；三色气泡；HITL 确认卡（📋摘要+多预设钮+自定义指令框）；秘书自动回话（XIAOJU3_BUS_ENABLED=1 门，缺省关）。
- 终端记录面板：live 日志实时流（10MB×3 轮转）。
- 密钥面板：环境变量状态查看与覆盖（带确认弹窗）。
- 插件管理：启停即时生效+持久化。
- 语音输入：麦克风 STT（faster-whisper small；start 幂等 200+busy 守卫+回声门）。
- 二维码配对：🧰「连接手机」→ /api/pairing/info 双 IP 编码 → APK 扫码。

## 9. 权限与认证

LV1 路人（聊天/搜索/读文件）→ LV2（写文件，/register 密码）→ LV3（代码/插件/安全家居，/coder_auth TOTP）→ LV4（危险设备/ADB/发图/restart_service，/lv4_auth confirm 授权级 TOTP）。等级落盘重启不回落；/register 称呼含"xun"拒绝（署名保护）；生物认证远期 #258。

## 10. 能力边界与合规（2026-10-31 业界查证校准）

> 本节为新增，依据文末参考资料对业界能力边界做逐项核对——**砍掉不切实际的，守住不踩坑的**。

| 能力 | 业界现状 | 小橘口径 |
| --- | --- | --- |
| 桌面全自动操控 | 自由形态 Computer Use 仍是演示/实验级（Anthropic beta 自认"繁琐易错"；OSWorld 长程完成率 20-55%）——业界成熟路径是**录制回放起步、单步确认、沙箱内自动**（豆包电脑版"虚拟桌面"、微软 Agent Workspace 同构） | **分阶段演进**（2026-10-31 队长拍板）：技能录制回放 → 沙箱内全自动执行（早期 HITL 确认仅为调试过渡，稳定后全自动=「豆包模式」）；不做无沙箱自由操控；草案见 `_dev/design_desktop_automation_roadmap.md` |
| 跨 App 自动执行/Agent 互操作 | 协议生态爆发（MCP 事实标准、A2A 企业级）但消费级困在各自围墙内 | 不做 A2A；工具层 MCP 化列远期 |
| 自由网页代办事 | browser-use 等开发者生态成熟，但"开放网页随意办事"不稳 | 网页能力限定"发链接总结+多源搜索"，不做自由代办 |
| 主动推送 | 共识=**用户显式预约+分级静默**；无预约主动打扰是明确反模式（无厂商做"AI 自主决定何时打扰"） | waker 有日限/冷却/静默时段硬上限；Ntfy 推送按预约+分级设计 |
| 情感陪伴向 | Character.AI/Replika 证明高粘性，但情感依赖已是监管雷区 | 定位红线：管家/伙伴，非恋爱模拟 |
| 全自动炒股决策 | 合规红线 | 只做公开数据信息聚合+强制免责声明，QQ 屏蔽 |
| 该做且已做 ✅ | 双入口聊天/两层记忆/本地 STT+TTS/固定站点信息聚合/MCP-HA 智能家居/定时任务+分级推送/Todo 日历 | 与小橘现状一致——方向正确 |

## 11. 规划路线图（2026-10-31 校准后）

| 优先级 | 内容 | 说明 |
| --- | --- | --- |
| 立项 | 移动端三文档重构（M2 多端体验） | 本轮等拍板；mobile.html 独立入口 |
| 立项 | 桌面操控分阶段演进 | 阶段一=技能录制回放（DA1 开发中）；阶段二=沙箱内全自动执行（早期 HITL 确认为调试过渡，稳定后全自动）；草案 `_dev/design_desktop_automation_roadmap.md` |
| P1 | 端云智能路由分流（#362） | 复杂度裁判+失败升级，参考 RouteLLM |
| P1 | Ntfy 分级推送（#370） | 显式预约+critical/静默两档 |
| P2 | 相册发图（#369）、消息操作底部弹层（移动端） | 对齐 M3 bottom sheet 模式 |
| P2 | 语义召回 RAG 升级 | summary_facts 兜底→向量召回 |
| P3 | 记忆 V3（时序失效边）、反思合成 | 业界侦察已入档 |
| 远期 | Windows Hello 真二因子、签名 Recovery Mode、MCP 工具层 | 安全前提完备后评估 |
| 冻结 | 数据漫游分叉（方案 B）、ADB 线、Linux 原生 | 等重评条件/硬件/需求 |

### 11.1 拟真 AI 进阶路线（储备，待评估）

长期记忆与向量检索 / 自我反思 / 动态画像 / 情感计算 / 事件触发引擎 / 异步任务调度 / 语音中枢 / 屏幕守望 / 桌面自动化（→已升级立项：见 §11 分阶段演进行） / 自我编程 / 多智能体协同——11 项保留为储备（原 12.1 表），启动前逐项过"能力边界+决策纪律"评估。

---

## 附：开源与版权

- 代码 MIT 协议开源（产品口径，以仓库 LICENSE 为准）。
- 橘色狐狸娘形象为 AI 生成+后期编辑，著作权归作者，他人不可商用。
- 密码、API Key、聊天记录、身份文件不上传 GitHub，只保留本地。

## 【参考资料】（2026-10-30/31 查证，铁律二扩展条款）

1. The Verge / VentureBeat（Anthropic Computer Use 可靠性实测报道，2024-11）
2. OpenAI, *Introducing ChatGPT agent*（Operator 并入，2025-07）：https://openai.com/index/introducing-chatgpt-agent
3. OSWorld 基准（人类基线 72.36%；agent 长程完成率 2025 仍 20-55%）：https://os-world.github.io
4. browser-use（开源浏览器 Agent，~118k stars）：https://github.com/browser-use/browser-use
5. Playwright MCP（微软官方）：https://github.com/microsoft/playwright-mcp
6. MCP 采纳统计（注册表 ~47k 条，2026-10）：https://www.digitalapplied.com/blog/mcp-adoption-statistics-2026-model-context-protocol
7. Linux Foundation, *A2A Protocol Surpasses 150 Organizations*：https://www.linuxfoundation.org/press/a2a-protocol-surpasses-150-organizations-lands-in-major-cloud-platforms-and-sees-enterprise-production-use-in-first-year
8. OpenAI Help, *Scheduled tasks in ChatGPT*（2025-01 上线）：https://help.openai.com/en/articles/10291617-scheduled-tasks-in-chatgpt
9. ntfy（self-hosted 分级推送）：https://ntfy.sh
10. Home Assistant, *Voice chapter 11*（LLM 控制家居）：https://www.home-assistant.io/blog/2025/10/22/voice-chapter-11
11. MDN, *Using the Web Speech API*（浏览器 STT 局限：Firefox 不支持/Chrome 云端处理）：https://developer.mozilla.org/en-US/docs/Web/API/Web_Speech_API/Using_the_Web_Speech_API
12. Windows, *Securing AI Agents on Windows*：https://blogs.windows.com/windowsexperience/2025/10/16/securing-ai-agents-on-windows
13. Anthropic, *Building Effective Agents*（克制 agent 化）：https://www.anthropic.com/engineering/building-effective-agents
14. 项目内部依据：`_dev/SYNC_DEEPSEEK.md`、`_dev/qq_risk_assessment_20261028.md`、`_dev/compliance_audit_20261028.md`、`_dev/recon_ai_companion_ecosystem.md`
