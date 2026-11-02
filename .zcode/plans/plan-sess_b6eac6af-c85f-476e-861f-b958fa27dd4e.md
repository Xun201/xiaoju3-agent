## MA2 移动端 API 接线 执行计划（含秘书复审两项前置）

### Context
MA1 骨架已过 12/12 真浏览器验收并部署（mobile.html/css/js 纯静态壳，零 API 调用）。MA2 目标=把消息流接活：流式对话+历史加载+HITL 确认卡+探活横幅，全程**桌面 console.js 零改动**（只读镜像）。同时纳入队长转达的秘书复审结论两项（desktop_tools 侧）：钩子存活自检+技能文件脱敏。

### 侦察结论（计划依据）
- 后端零改动即可用：`POST /api/chat/stream`（SSE 帧 `think{delta}/tool{delta,name}/answer{delta}/done{reply,source}/error{error}`，dashboard.py:2231）、`GET /api/history`（think 已剥、50 条，:726）、`GET /api/health`（探活）、`GET /api/events`（页面级 SSE 总线：collab_msg 含 m.hitl/summary/options 已由后端 parse_protocol_lines 解析好；bus_reply 总线异步结果）、`POST /api/collab/send`（HITL 裁决回写 TASK_BUS）。
- mobile 同源托管（/console/mobile.html）→ 相对路径零 CORS；APK file:// 场景留 MA3。
- console.js 可镜像实现已定位（拷贝+溯源注释策略）：sendMessageStream L5042/帧 pump L5227/handleEvent L5155/ensureThinkCard L5080/renderThinkProgressive L5110/splitThinkBlock L3640/renderRichTables L3579/escapeHtml/loadHistory L4852/probeBase L2687。
- mobile.js 现状：229 行 IIFE，stick-to-bottom/抽屉/viewport 兜底/setConnState 已就绪，sendMessage/探活/历史/HITL 全空壳；mobile.html 有演示静态气泡+演示 HITL 卡（将被 API 数据替代）。

### 一、API 对接路径（全部复用既有端点，后端 .py 零改动）
- API_BASE 单点：`window.__XJ3_MOBILE_BASE`（缺省 ''=同源相对路径，对齐 console.js 策略）；APK file:// 场景的候选切换留给 MA3（探活函数已按 base 参数化，直接扩展）。
- 对话：fetch POST `/api/chat/stream` body `{message}`（历史由后端管，不传 history——对齐 console.js 实发）。
- 历史：启动时 GET `/api/history` → 按 role 分派渲染（淡入）。
- 探活：启动+15s 周期 GET `${base}/api/health`，判 `status==='ok'`；失败→橙色横幅（复用 setConnState），恢复自动消失；MA2 只探当前 base（候选切换=MA3）。
- 事件总线：EventSource `/api/events` → `bus_reply`（渲染 bot 气泡）+ `collab_msg`（HITL 卡，见三）。

### 二、SSE 双帧流式渲染（think/answer）
- 帧解析：镜像 console.js pump——按 `\n\n` 切帧→`event:`/`data:` 行→JSON.parse；看门狗同款（首帧 30s/帧间 90s/总闸 190s AbortController）→ 超时走 error 路径；流式失败回退 POST `/api/chat` legacy 单帧。
- think：发送同 tick 乐观挂载 `.think-card`（骨架态 2 根骨架线→think delta 逐行→done 后标签"已思考(x 秒)"+自动折叠、点击展开）——DOM 复用 mobile.css 既有 .think-card，行为镜像 console.js ensureThinkCard/renderThinkProgressive。
- answer：`ensureAnswerEl` 流式 textContent 写入 `.bubble-content`；done 后 splitThinkBlock 收养 think 块+escapeHtml/renderRichTables 富化（表格气泡内横滑）。
- 滚动：全部渲染走既有 stick-to-bottom（贴底才跟随，流式不强制拉扯）。
- 演示静态内容（4 气泡+演示 think 卡）删除。

### 三、HITL 确认卡（移动端=老板手机审批面）
- 来源：/api/events 的 `collab_msg` 事件（后端已解析 hitl/summary/options，缺省四选项）——**无需前端解析协议行**。
- 渲染：消息流内 .hitl-card（📋摘要行+选项按钮纵排全宽 ≥44px+自定义输入框，复用 mHitlInput 与 mobile.css 既有样式）。
- 交互：点选项→`POST /api/collab/send`（body 镜像桌面 sendCollab："选择了：X — 摘要"）→卡片置灰防重入；自定义输入→"自定义指令：…"。老板在手机上即可批 HITL（写回 TASK_BUS [老板拍板]）。
- 桌面协作面板（完整 UI）仍为桌面专属，移动端只做审批卡——与功能文档对照表一致（协作面板❌/HITL卡✅）。

### 四、自测方案（无真机，三层）
1. 静态门：node --check mobile.js；grep 断言（?v= 版本参数仍在/interactive-widget 仍在/无 Emoji 图标）。
2. 真链路浏览器模拟：CDP 设备模拟 412×915 + dev 后端 5077（DASHBOARD_PORT env+测试哨兵，真实云端流式），断言链：①发"你好"→think 骨架→think 帧→answer 流式→done 折叠②刷新→历史 50 条加载③HITL：后端注入一条测试 collab_msg→卡渲染→点"同意"→断言 TASK_BUS 追加 [老板拍板]→卡置灰④探活：kill 后端→横幅出现→重启→自动消失⑤断言桌面 index.html 宽视口不受影响（文件级零 diff 即可，不动它）。截图 3 张（流式中/完成态/HITL 卡）供队长目检。
3. 收尾回归：全仓 pytest；重建 exe（mobile.* 为 spec datas）+换装部署+生产 `/console/mobile.html` 200 验活。

### 五、改动范围（明确清单）
| 文件 | 动作 | 说明 |
|---|---|---|
| mobile.js | 大改（+~400 行） | 网络层/流式/HITL/探活/历史，全部带 console.js@ee66ef0 溯源注释 |
| mobile.html | 小改 | 删演示静态内容；其余不动 |
| mobile.css | 微调 | 流式 think/answer 态若现有样式有缺口才补 |
| desktop_tools.py | 中改 | 秘书复审两项（见下） |
| tests/test_desktop_tools.py | 追加 | 脱敏/进程回放锚 |
| _dev/mobile_sync_checklist.md | 新建 | 拷贝函数溯源清单（防漂移三重约束之一） |
| **console.js / index.html / 后端 .py** | **零改动** | 硬保证（index.html 连 ?v= 都不动） |

### 六、秘书复审两项（随批前置，属于 DA1 收尾）
1. **钩子存活自检+入队非阻塞**：录制会话内每 10s 自检（钩子句柄非空+钩子线程 alive+事件队列消费在动），失效→自动 stop+诚实回执；_push 改 `SimpleQueue.put_nowait`（满即丢弃+计数，绝不阻塞钩子回调）。
2. **技能文件脱敏（明文标题禁令）**：技能 schema version 2——窗口标题不再明文落盘，改存 `proc`（进程名）+`title_hash`（sha256 前 12 位）；回放窗口查找升级两段式：先按 proc 列候选→再按 title_hash 校验锁定（同进程多窗口也能精确定位且不落明文）；version 1 旧技能兼容读（无 hash 则仅按 proc 匹配+审计标注 legacy）；E2E 断言同步更新。

### 七、验证与交付
- 全仓 pytest 全绿（+脱敏/进程回放新锚）→ E2E 三层自测过 → 重建+部署+生产验活 → 刷 SYNC（含秘书复审执行记录）→ 三张截图+改动四段战报交队长。MA1 工作流模式不再重复（本次改动面小、单文件主战，主会话直做+探针驱动）。