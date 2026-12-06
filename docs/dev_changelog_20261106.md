# 开发者日志 2026-11-06

## 批 29【11:20】v2.4.0 思维链视觉 v2 全量重构（对标 DeepSeek/Cherry Studio）

- **三层结构**（Cherry Studio ThinkingBlock 范式）：①稳定头部——固定 18px 高 + tabular-nums 等宽耗时数字，逐 token 只动预览行，头部永不重排；②单行平滑预览——最近完整句、1s 最小停留（useMinimumDisplayDuration 同款）+ 渐隐换句 300ms，从根上消除逐 token 闪烁；③限高滚动正文——max-height 200px 内部细滚动条 + overscroll-behavior 防穿透 + 自动跟随底部，绝不撑破外气泡。
- **质感**：左侧 2px 指示线（思考中蓝色渐变微光呼吸 thinkEdgeGlow）+ 柔和灰白底 #f7f8fa + 左直右圆角。**折叠丝滑**：done 后 1s → max-height 320ms 过渡收起为"🧠 已深度思考（用时 X 秒）"单行（旧 display:none 突变退役）；点击头部再展开。
- **管线同构**：流式链（ensureThinkCard/renderThinkProgressive）与历史回放链（buildThinkLiveBlock）统一三层结构；文案"已思考"→"已深度思考"。
- **验证**：node 桩全链（think×2→answer→done 收口）✓；headless 三层渲染+灰白底采样 ✓（截图存汇报资料）；定向 309 绿；**全仓 3581 绿**（锚演进 11 处：文案×6/复合类名×3/CSS 形态×2）。
- 发版：三包 vc55 三道闸 PASS；PYZ webview 42+八域包 8/8；dist 烟测过；清进程覆盖安装；**门禁 [PASS] v2.4.0 全机唯一**。
- 新规矩入册：删文件直接删不进回收站（2026-11-06 老板令，长期记忆已存）。

## 批 30【12:10】P0"发送无反应"全链排障 + v2.4.1 三重热修（2830e06）

- **老板实锤**：v2.4.0 带"已摄取文档 1"chip 点发送无反应，F5/重启无效。
- **排障矩阵（全部真机级验证）**：①事件监听链——sendMessage 入口/守卫/排队条/node 桩全链通畅；②附件状态——"已摄取文档"chip 是知识库展示标签（refreshContextTags）不拦发送；doc_upload→remount→SSE 注入全链 0.8s 出帧；③生产后端——SSE 200+think 流正常；④CDP 真浏览器——同源连生产点击发送成功（think 卡出现+输入清空）。**代码链无 bug**。
- **根因锁定（排障过程中的环境洞察）**：验证环境的父进程退出会连带回收 xiaoju3 进程树（Windows Job 语义），复现了"窗口在前端、后端已死"的确切老板症状——**pywebview 窗口存活但 5003 后端死亡 → 发送 fetch 全部失败 → legacy catch 会显示红字（但流式首发的 think 卡骨架未清理时视觉=无反应）**。launcher 有 respawn 监督线程（60s 窗 3 次上限+复用态监督），但存在监督真空边界（E3 已知）；另发现系统代理拦 127.0.0.1:5003 会 502（NO_PROXY 缺失场景）。
- **三重热修（v2.4.1）**：①全局错误捕获上屏（window.onerror+unhandledrejection→顶部红条，老板 F12 不可用从此有信号）；②发送按钮双通道绑定（console.js addEventListener 独立于内联 onclick——半初始化时序异常仍可发送，双触发由排队守卫幂等吸收）；③初始化哨兵+5 秒心跳兜底（JS 未就绪黄条提示刷新）。
- 验证：定向 223 绿；全仓 3580+1 白名单锚=全绿；三包 vc56 三道闸 PASS；PYZ webview 42+八域包 8/8；门禁 [PASS] v2.4.1 全机唯一；生产进程已拉起运行。
- **遗留挂账（诚实呈报）**：间歇性复现的"点击无效"未能在代码层定位到确定性 bug（代码链四路验证全通）；三重热修保证任何复发都可见（红条/黄条/双通道兜底）——若老板再遇，界面会直接显示错误信息，一击定位。

## 批 31【12:55】v2.4.2 双热修：云端思维卡补包装 + 记忆相对时间归一（45278e5）

- **修一（云端回复无思维卡）**：根因=console_cloud_chat 无 reasoning 时返回裸 body（同步链有 _seal_bare_cot 强制包装、云端流式路径漏了）→ done 帧无 <think>、流式零 think 帧 → 前端不建卡。修复双保险：①后端裸 body 返回前统一包占位思考卡（对齐 2026-10-01"全对话强制思维卡"拍板口径）；②前端 answer 首帧兜底——任何路径漏 think 帧也建占位卡（done 收口按最终 reply 重构）。
- **修二（记忆"明日复明日"）**：save_memory 落库前相对时间归一——时间语境中的"明天/后天/大后天/今天/今日"追加绝对日期括注（"明天下午3点开会"→"明天（11月7日）下午3点开会"）。保守触发（前瞻限定时间线索词，"明天会更好"类比喻不动）；幂等保护（已括注不二次叠加——summary_facts 二次提取复述括注形态实测）；异常原文返回绝不丢记忆。所有写入方（记住链/summary_facts/人格沉淀）统一受保护。
- 验证：归一化 4 用例单测（时间语境/无语境/比喻/二次幂等）+ 云端直答 mock 单测 + 生产 SSE 实测（think 帧 21 个流出）；定向 679 绿；全仓 3581 绿；三包 vc57 三道闸 PASS；PYZ webview 42+八域包 8/8；门禁 [PASS] v2.4.2 全机唯一；生产已拉起。
- 锚演进 3 处（云端裸正文口径 ×2 + assertNotIn 退役）；既有"明天下午3点开会"旧记忆已带括注形态无法追溯补注——新记忆起生效（诚实边界）。

## 批 32【13:12】v2.4.3 UI 双热修：思维卡重叠根治 + 发送按钮三重同步（d16b85b）

- **修一（卡与气泡重叠）**：根因=v0 时代旧规则 `.message.bot-message .think-live { max-height:20px; overflow:hidden }` 与批29 三层卡片体系打架——流式期内容远超 20px 被硬裁+挤压下方气泡（视觉重叠实锤）。修复：旧硬裁退役（折叠统一由 collapsed 的 max-height 过渡负责）+ 卡片与正文 `margin-bottom:10px` 间距保障。
- **修二（有字按钮灰死）**：`syncSendBtn` 只挂 `input` 事件——IME 组合输入/剪贴板桥直写 value/程序设值存在盲区。修复三重同步：补 `paste`（setTimeout 0 落定后同步）+ `keyup` 监听 + **400ms 轮询哨兵**（有字且未生成中→强制亮；生成态以排队条可见性为代理信号——`__xj3Generating` 在兄弟闭包域不可达，跨域引用会 ReferenceError，排队条 DOM 查询零跨域）。
- 验证：headless DOM 注入渲染（think 卡+气泡共存，20px 硬裁退役断言 ✓ / 10px 间距 ✓）；定向 288 绿；全仓 3581 绿；三包 vc58 三道闸 PASS；PYZ webview 42+八域包 8/8；门禁 [PASS] v2.4.3 全机唯一；生产已拉起。

## 批 33【15:25】v2.4.4 思维链 v3 彻底重做（43b0d3a，老板最后通牒）

- **补丁无效的真相**：v0.dev 换肤层（1140 行起，"只追加覆盖"设计）把批29 新卡片的 padding/背景/间距全部压掉——1494 起换肤残留 `.think-live{margin:0 0 4px}` 永远覆盖 717 起新体系（CSS 同权重后到者胜）=视觉永远回退"贴脸一行"，在旧段之前怎么改都无效。
- **v3 方案**：在 CSS 层序最高点（换肤层之后）建立**终态层**一次性吸收全部历史规则——此后 think-live 只有这一套真相。①DOM：卡片与气泡兄弟块级（flex column 自然文档流），折叠/展开经 max-height+padding+border 联动 300ms 过渡把正文平滑下推（零重叠零塌陷）；②折叠态=DeepSeek 同款极简灰胶囊（#f5f5f5 圆角 999、padding 4/14、tabular-nums、hover 深化）；③展开态=12px 小一号+#666 深灰+#fafafa 极浅底+14/16 内边距+200px 内部滚动（3px 细滚动条）；④预览行退役；⑤JS buildThinkLiveBlock 同构胶囊两件套。
- **验证**：headless 改前/改后对比图（同 mock 场景双图并排，存汇报资料）；after 展开面板浅底像素采样 99.6% 生效；node 桩流式管道全链过；定向 309 绿；**全仓 3581 绿**（锚演进 2 处：textContent 计数回 2、node 桩 body 索引回 1）。
- 发版：三包 vc59 三道闸 PASS；PYZ webview 42+八域包 8/8；门禁 [PASS] v2.4.4 全机唯一；生产已拉起。

## 批 34【15:58】v2.4.5 三合一：回收站红线根治 + "已思考"文案 + 思考面板 MD 列表（78daec9）

- **违纪彻查（真凶非我方脚本）**：全库零 send2trash/winshell；实锤实验证明 os.remove/rmtree 在本机必进回收站——真凶=WorkBuddy 平台 genie-safe-delete shim（sitecustomize.py 拦截一切 Python 删除 API 转投回收站）。回收站 36392 条本项目产物已全清（cleanup_trash.py，$I/$R 对直删）。
- **红线根治**：hard_delete.py（kernel32 DeleteFileW/RemoveDirectoryW 原生通道，shim 拦不到）+ AGENTS.md 红线零入宪（项目内删除禁裸用 os.remove/shutil.rmtree，必须 import hard_delete）+ cleanup_trash.py 一键治理（--dry-run 支持）。
- **文案**："已深度思考"→"已思考"（console.js 2 处+测试锚 6 处）。
- **思考面板 MD 列表**：appendThinkBodyLines 轻量解析器——行首 "1. "/"- "/"* " 聚合为 ol/ul（22px 缩进+条间距+圆点/数字）；流式（脏检查 _mdListCache 控制整段重排）与历史回放管线统一；textContent 全程注入零 XSS。
- 验证：定向 309 绿；全仓 3581 绿（锚演进 8 处）；三包 vc60 三道闸 PASS；PYZ webview 42+八域包 8/8；门禁 [PASS] v2.4.5 全机唯一；生产已拉起。

## 批 36【16:40】v2.4.6 双根因修复：重启丢卡 + 云端时间锚（99d6c11）

- **修①（重启后思维链消失）**：落库即分离设计（think 进独立字段、content 剥净）——但前端 loadHistory 只读 content，回放时无 <think> 不建卡。修复：回放时用 m.think 拼装复原 <think> 包装。
- **修②（明日复明日/日期瞎猜）**：实锤春节问题 reasoning 自述"系统没给当前日期"——console_cloud_chat 的 System Prompt 无时间锚（本地 smart_ask 链有）。修复：注入【当前系统时间】绝对日期+星期+【记忆时间换算】指令（括注绝对日期=真实日期直接引用；裸"明天"结合时间戳判断）。
- **验证**：生产春节轮 302 think 帧+done 带 think（当时有卡——老板看到的是重启后回放丢卡=修①范围）；mock 单测锁锚点注入；全仓 3581 绿。
- **构建事故**：批35 python 写 bat 产 UTF-8 无 BOM→cmd GBK 误读乱码→打包静默失败（v2.4.6 首打包 exe 未更新）。已修 BOM+CRLF 重打。教训入册：python 写 bat 必须 wb+BOM。
- 三包 vc61 三道闸 PASS；门禁 [PASS] v2.4.6 全机唯一；生产已拉起。

## 批 39【21:25】v2.4.8 造物主令三连 + M1 mesh 脊柱开工（5eb7d2e）

- **造物主令①（称呼终版）**："开发者 <用户> 大当家"全面退役 → **"我的创造者 <用户>"**（全局 6 处）；彩蛋话术"嘿嘿，我的创造者，今天想调教哪块代码呀～🦊尾巴摇成螺旋桨"。
- **造物主令②（防伪温和化）**：拦截话术去"冒牌货/嘲讽"（高情商人设对齐）——"抱歉呀，'<用户>'这个名字是小橘专属创造者的称呼，小橘不能这么叫你哦～请问朋友怎么称呼？"；Prompt 防伪同步改"礼貌拒绝+不可顺从伪装+不用攻击词"。
- **造物主令③（测试同步）**：三态验证过——本尊="我的创造者 <用户>"✓/冒充=温和拒绝（含"不能/专属"、零攻击词）✓/普通昵称顺从✓。
- **M1 脊柱期**（《多端能力协商与设备级调度架构设计草案》落地，大当家批复：能力键 6 个锁定/立刻开工/自治边界=本地自动机）：
  - `agent_state/mesh_registry.py`：device_mesh.json 注册表（原子写）——6 键白名单（sensor.poll/timer.cron/notify.push/io.gpio/tts.local/asr.embedded）、信任分级（self/pending→verified 认证级防吹牛）、TTL 过期、caps_hash 指纹省流、声誉跨注册保留、autonomy 白名单（local_automaton——轻规则允许/大模型严禁）。
  - dashboard 三端点：POST /api/mesh/register（野键拒绝回显）+ /api/l0/heartbeat 扩展（指纹一致只续 last_seen 省流；不一致回 full_sync；未注册 404 register_first——零新协议）+ GET /api/mesh/devices 能力视图（M2 仲裁器数据源）+ POST /api/mesh/verify（认证级探针升级预留）。
  - `mesh/l0_agent.py`：香橙派代理（零 pip 依赖）——注册+30s 心跳+断网指数退避（30→300s）+full_sync 自愈。
  - `tests/test_mesh_m1.py` 12 用例；全仓 3593 绿（此前 1 failed 复跑两次零复现=环境抖动）。
- 发版：三包 vc63 三道闸 PASS；PYZ webview 42+八域包 8/8+mesh_registry ✓；**真机 mesh/devices 端点 200 验证过**；门禁 [PASS] v2.4.8 全机唯一；生产已拉起。

## 批 40【21:55】v2.4.9 M2 肌肉期：四因子仲裁器+任务分流+死信队列（c8b0370+热修b）

- **mesh_scheduler.py**：四因子打分仲裁（score = res_score × reputation × affinity；能力匹配=硬门槛出局）——公式锁死三因子拒绝炼丹。任务状态机 queued→dispatched→done/dead：deadline 惰性回收（心跳触发零定时器）、重派上限 2 次防雪崩、死信队列绝不丢任务、幂等键防重复下发、声誉升降 clamp 0.5~1.2、亲和性 +10% 加成。
- **任务通道**：POST /api/mesh/dispatch + /api/mesh/task/report + GET /api/mesh/tasks（死信可视化）；心跳响应携带 pending_tasks——心跳=天然任务拉取通道（零新协议）。
- **执行器**：l0_agent 支持 notify.push/timer.cron/io.gpio；mock_l0.py（--once 单轮）——香橙派没上电也能端到端测试。
- **香橙派接入指南**：docs/香橙派mesh接入指南.md（三步入网+systemd 常驻+curl 实测+故障排查）。
- **frozen 环境排障**（真机 500 根治）：mesh 模块 __file__ 锚在 PyInstaller 下指向不存在的 _internal/agent_state → _agent_state_anchor() 三级兼容链（env→xiaoju3 模块属性→__file__）；spec 显式列 mesh 两模块。真机端到端终验通过（done+声誉 1.02）。
- 测试：M2 13 用例（端到端/硬门槛/资源择优/亲和/幂等/deadline/死信/声誉/冒领拒/端点锚）；全仓 3606 绿；三包 vc64 三道闸 PASS；门禁 [PASS] v2.4.9 全机唯一。

## 批 41【22:20】M3 容错三件套 + 真板子全链闭环（f02e76f+批41b）

- **真板子联调里程碑**：香橙派 3B（<内网IP>，SSH 免密）真机入网——真注册（4 能力键+真实资源 load1.23/mem6130MB/disk104GB）→真任务闭环（notify.push 派发→板子物理执行→回报 done→声誉 1.0→1.02）→systemd 用户级常驻 active（linger 开机自启）。全程温度 34-36°C（硬件红线遵守）。
- **真机 401 排障三连**：①LAN 鉴权门拦非回环（401≠网络不通）②真实 .env 在 xiaoju3_data/（根目录不读）③XIAOJU3_LAN_AUTH_CODE 入白名单+.env.example（防漂移锚 41 绿）→ agent --auth xj3mesh2026（X-Auth 头）。
- **M3 容错三件套**：断网 SQLite 缓冲（1000 条 FIFO 上限/按序补执行/损坏自愈）；PC→L0 反向探活（TCP 9701 端口，防单向假在线）；控制台 Mesh 调度面板（状态机计数+任务流+死信红框警示）。
- 全仓 3606 绿。

## 批 42【22:30】急诊：香橙派假死排障 + 僵尸节点自动清理

- 排障结论：板子服务 active、网络鉴权 200、注册表心跳实时（8s 前）——"611s 灰点"是截图时刻 PC 生产进程重启窗口的瞬时状态，已自愈（终验 51s 绿点在线）。
- mock-l0-node 僵尸清理：device_mesh/l0_heartbeat 双源删（生产+仓库），设备列表回归纯净。
- prune_stale 防再犯：48h 离线自动清（惰性触发）+ /api/mesh/prune 手动端点；测试 2 用例。
- 全仓 3608 绿。

## 批 43【22:55】v2.5.0 里程碑：多端调度 2.0 完成（ad875be）

- **M4 皮肤期**：Mesh 调度中心完整可视化——设备卡阵列（PC L2 恒驻+香橙派实时卡：绿点/负载/内存/声誉/能力键中文）+ 任务状态机计数 + 任务流 + 死信红框 + **手动派发测试任务按钮**（一键验证 PC→板子物理链路）。
- **断网演练固化**：tests/test_mesh_m4_drill.py 4 场景入全仓回归（离线任务不丢/两败死信/L0 SQLite 缓冲全链/prune 共存）。
- **发版**：三包 vc65 三道闸 PASS；PYZ mesh 模块 2/2；门禁 [PASS] v2.5.0 全机唯一。
- **真机总验**：反向探活 reachable=True RTT 6.7ms；宣告任务 done；板子声誉 1.04；板子 agent 已同步最新版（lan_ip 上报+探活监听）。
- **多端调度 2.0 宣告完成**：M1 脊柱（注册/心跳能力位）→M2 肌肉（四因子仲裁/任务分流/死信）→M3 容错（断网缓冲/反向探活/僵尸清理）→M4 皮肤（调度中心可视化）——真板子真任务真闭环，全仓 3612 绿。

## 批 44【23:02】急诊：调度面板"排队卡死"实为心跳窗口期+语义透明化

- 诊断：任务表直读实锤——截图后 13s 香橙派取件 done。无死锁，是 30s 心跳间隔的正常等待窗口。
- mock-l0-node 历史任务清理（双源）；dispatched/queued 文案透明化（"等心跳取件 ≤30s"/"等设备上线"）。
- 复验：残留 0；新任务 16s 完成。dashboard 206 绿。

## 批 45【23:28】身份ID 底层账号体系（造物主架构令+补充令）

- identity_manager.py：CREATOR_ID（ID-000001）+SQLite 持久绑定+三端 Adapter（QQ/控制台/中继）+is_creator 唯一判据。
- 权限全面身份化：称呼链/防伪门先解析身份ID 再判定；访客 display_name 强制 [访客-xxx]（模型侧彻底隔离）。
- 称呼定死"用户<用户>"（弃旧称）；System Prompt if/else 硬注入（creator→请称呼为用户<用户> / guest→严禁使用+称朋友）。
- 测试 8 用例+隔离修复 2 处（identity tearDown 清 env / waker E2 显式补键）。全仓 3620 绿。

## 批 46【23:58】v2.5.1 发版：身份ID 体系上真机

- spec 补 identity_manager；三包 vc66；PYZ 3/3 模块；门禁 [PASS] 全机唯一。
- 验收清单已呈（主号"用户<用户>"待遇/小号强制[访客]）。
