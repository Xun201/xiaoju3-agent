

## 批127（2026-11-14 09:4x，包工头白班接手）dex闸范围+Kotlin guard+控制字符检查工具+已知局限

- **dex闸扫描范围结论**：闸源=srcDir.eachFileRecurse 目录遍历（ile('src/androidTest')）按 .java 后缀过滤——非 gradle source set。当前无 exclude 规则、目录与 gradle 包含范围一致，无误报风险。若未来加 exclude 导致目录有但 gradle 不编，闸会误报 FAIL（safe-guard 行为，可接受）。
- **Kotlin guard（方案 a 工具强制）**：闸内新增 .kt 文件检测→抛 GradleException「闸未覆盖 Kotlin，需扩展扫描器」。当前 androidTest 无 .kt 文件，guard 静默不影响正常构建。
- **已知局限入账**：闸只验源码→dex 方向，反向残留不告警。
- **控制字符检查工具**：仓库根 check_control_chars.py——扫文件控制字符（\x00-\x08,\x0b,\x0c,\x0e-\x1f），有则报错 exit 1。实测正向 PASS / 反向 FAIL（\x0b+\x1f 精确定位）/ 缺失 SKIP。
- 长中文文本写入流程追加步骤：写完跑 python check_control_chars.py <file> 确认无控制字符。


## 批128（2026-11-14 12:2x，包工头白班）思维链 UI 侦查报告（只读，零代码改动）

- **侦查范围**：console.js L3772-5845 思维链全链（解析->渲染->流式->折叠->耗时），index.html CSS L722-765。
- **五条对照**：
  1. 自动展开最新行 = 部分有（流式全显 / done 后整卡折叠，无 per-line accordion）
  2. 延迟折叠+耗时 = 有（1s setTimeout + 已思考用时 N 秒）
  3. 摘要规则 = 部分有（流式期间 preview 最新段 fade-swap，无完整句子提取）
  4. 状态机 = 有（class toggle think-live-collapsed，等效 aria-expanded）
  5. 流式 MD = 部分有（ol/ul 列表有，bold/italic/code 无）
- **结论**：2/4/5 已有或差距小；1 差距最大（per-line accordion 重写，中等工作量）；3 小改（句子提取规则替换最新段）。
- 详细对照表与融合方案见群回执。



## 批128（2026-11-14 12:2x，包工头白班）七维度 UI 侦查报告（只读）

- 侦查范围：console.js + index.html + mobile.html + mobile_app.js，七维度逐条实抓。
- 完整报告落盘：交付中心/汇报资料/批128_UI七维度侦查报告_20261114.md
- 核心发现：滚动管理是 P0 唯一项（7 处无条件硬滚底）；工具调用三层渐进披露缺失（P1）；移动端适配最完整（无差距）。
- 参考组件评估：React 组件不可直接引入（原生 JS 无打包器），逻辑可读源码借鉴。

## 批131/133（2026-11-14 15:1x，包工头套餐白班）全端图标收尾闭环 + 批130 红灯修复

- **自适应图标接线核验**：mipmap-anydpi-v26/ic_launcher.xml（foreground=@mipmap/ic_launcher_foreground，background=@color/ic_launcher_background=#FFFFFF）与 AndroidManifest @mipmap/ic_launcher 引用此前已就位，本批复核无需改；五密度 ic_launcher/ic_launcher_round/ic_launcher_foreground 三件套（12:59 时间戳）全套落位。
- **favicon 接线**：index.html L1794 原 data:, 占位 link 替换为 favicon_32.png（+apple-touch-icon 192）；备份 index.html.bak-20261114。xiaoju3.spec datas 增 favicon_32.png/favicon_192.png 两行（备份 xiaoju3.spec.bak-20261114）。
- **批130 红灯根治（方案 b 改代码）**：_smartScroll 三件套（批129 插入）误落在 appendUserMessage（L4058）函数体内，调用点在兄弟函数（appendBotMessage/sendMessageStream/sendMessageLegacy）= 真实浏览器同样 ReferenceError，属真实缺陷非桩限制。整块 52 行搬至 IIFE 顶层作用域；备份 console.js.bak-20261114。node --check PASS，test_streamcard_runtime_smoke 1 passed。
- **全仓回归**：4081 passed / 41 skipped / 0 failed（批130 要求达成）。
- **重打包**：PC build_exe.bat 全过（bs4 PYZ 闸 PASS，Copying icon to EXE 实锚，favicon 双件入 _internal），setup 165,653,116B 归位 jiaofu/电脑/正式版/xiaoju3-2.5.3.23-setup.exe；APK vc77 v1.0.1.7 三道闸全过（5,183,494B）归位安装包/手机/xiaoju3-phone-v1.0.1.7.apk（不含 console.js/favicon，图标件未受影响，包有效）。
- **视觉自证实抓**：exe PE 图标 ExtractAssociatedIcon 抽取=狐狸新图（_dev/shots/icon_pc_exe_32.png + 256 放大版）；手机 xiaoju_test 纯净 AVD 装 vc77 后抽屉截图=狐狸图标 Pixel 圆形裁切正常（_dev/shots/icon_phone_home_vc77.png）。
- **未验证**：浏览器标签页 favicon 未截浏览器整窗（headless 截不到标签条），以 favicon_32.png 渲染+dist 内文件实锚代替；PC 桌面快捷方式图标未验（升级生产实例须老板同意，未装）。

## 批134（2026-11-14 18:5x，包工头套餐白班）单端多维感知接入主动引擎 + 五条感知安全红线

- **三事件源**：proactive.py EVENT_DELTAS 增 active_window(0.25)/system_idle(0.15)/env_change(0.2)；collect_active_window_event（desktop_tools._foreground_proc 进程名级+30min 驻留一次报）、collect_system_idle_event（GetLastInputInfo 毫秒数级+30min，无钩子）、collect_env_change_event（heartbeat.recent_env_changes 积压消费）。heartbeat.py 增 _collect_env_changes 纯函数（binary_sensor off->on 边沿+温度骤降>=3℃）+heartbeat_once 钩子+reset_snapshot 清积压。三 collect 全部挂进 _collect_events（探测异常走 #316 event_source_error 审计）。
- **五条红线硬编码**：①本地闭环——collect 层无网络面，引擎只记事件名+张力增量；②物理脱敏——窗口只取进程名（标题连读都不读，_aw_state 仅 proc/since/fired 三键），键鼠仅毫秒数无钩子；③黑名单静默——desktop_tools.is_sensitive_proc 命中=空事件+驻留计时清零零痕迹，自身 xiaoju3 进程同口径；④开关审计——sense_enabled 总开关（proactive_meta 本地存储，get/set_sense_enabled），dashboard /api/proactive/recent 回显+/api/proactive/config 可写，console.js renderProactiveInto 增复选框（关=三 collect 立即空+积压静默清）；⑤显眼红线注释块+各函数 docstring 均在 proactive.py 感知段。
- **防打扰**：沿用引擎既有五抑制（深夜/被拒/冷却30min/忙碌/显式停）+每日配额闸+张力夹钳，新事件零新增闸门代码（design 内建）。
- **备份**：proactive.py.bak-20261114 / heartbeat.py.bak-20261114 / xiaoju3_dashboard.py.bak-20261114 / console.js.bak2-20261114。
- **测试**：新增 tests/test_sense_events.py 19 锚（开关读写/关断空、驻留首见不报-31min 报一次-换窗重置、敏感零痕迹、自身窗口、无标题字段锚、闲置阈值/活动/不可用、门窗边沿/无参照/温度骤降/小幅忽略、积压消费、引擎接线/探针炸审计）。定向三件套 107 passed + test_dashboard 212 passed；全仓回归另报。
- **未验证**：真实 GetLastInputInfo 行为未真机长测（测试用 mock 秒数）；console 复选框未跑 visual_check（底层先行，UI 视觉归后续批）；env_change 与 heartbeat_once 集成路径未在 mock 心跳全链跑（纯函数+积压消费已锚）。

## 批135 · 主动感知调优 + 自定义黑名单 + 展示层收口（2026-11-15 00:0x–00:3x，zcode-包工头（免费）夜班）

**执行口径声明（开工第一句，批125 纪律）**：本批全程零模拟器零 adb（纯 PC 侧调优+长测为内存模拟），原因=批135 无任何移动端触点，模拟器无用武之地。

**①自定义黑名单（任务①，堵隐私盲区）**：proactive_meta 新增 sense_custom_blacklist 本地配置键（console 面板「不监控进程（逗号分隔）」输入框 + /api/proactive/config 写口）；get/set_custom_blacklist（清洗小写/剔空段）+ is_user_blocked_proc（子串匹配，异常=False 不误拦）。collect_active_window_event 读取时与 desktop_tools 内置黑名单并行生效：命中=空事件+驻留计时清零+该进程名零记录（进 _work_log 前拦截）。

**②防蠢调优——滑动累计判定（任务②，痛点实锚）**：批134 旧逻辑「同一窗口驻留≥30min」在「5 分钟切一次 IDE/浏览器」场景永不触发（切换即重置）。改为双轨判定：单窗口久驻保留（ACTIVE_WINDOW_MIN 原语义），另加 work_session 滑动累计——近 WORK_WINDOW_MIN(120) 分钟内工作类进程（WORK_PROC_HINTS 18 个 IDE/编辑器/终端词根）**真实工作分钟**（相邻 tick 实际间隔求和，非 tick 计数）≥ work_budget（proactive_meta 可调 15-480，缺省 90）触发。长测实证：75% 工作占比频繁切换场景 active_window=0（旧逻辑死穴）而 work_session 触发。防误清语义（长测发现并修正）：黑名单/自身进程 tick 不进累计但**不清**已有工作时长——写码中随手开 notepad 不该把工作时长清光（与批134 敏感进程保守清零区分：密码管理器仍清）。

**③展示层收口（任务③，读心术亮出来）**：add_sense_note/get_sense_notes 内存态（30 条滚动，不落盘不外发）——只收结论级文案，**源头拦截**：结论文本含自定义名单词=拒收（防进程名经文案泄漏）。console 主动性面板新增「🐾 小橘刚刚察觉到了什么」弱提示区（最新一条+「此前察觉 N 条」折叠），文案如「小橘注意到你连续工作很久了」「发现你切到了浏览器（非工作进程），小橘决定不打扰你」——绝不显示进程名/窗口标题（脱敏红线②不变）。dashboard /api/proactive/recent 回显 sense_notes，/api/proactive/config 扩 work_budget_min+custom_blacklist 写口（Lv.3 门保留）。

**④长测与回归（任务④）**：3 小时混合挂机（60% code/25% chrome/10% notepad 黑名单/5% 自身，60s 心跳粒度）：0 错误、work_session 触发 1 次、黑名单进程零记录、notes 合理。新增 tests/test_sense_tuning.py 10 锚（配置往返/命中判定/零痕迹/痛点触发/notes 脱敏/阈值夹钳/端点读写）。**全仓 4110 passed / 41 skipped / 0 failed / exit 0**（227.9s，基线 4100+10）。ruff：proactive.py 42→40（删死 import），新测试文件 5 条豁免形态（UP009/RUF100/F401 dash import 供 patch/F841 事件变量——dash import 实际经 setUp patch 使用）。

**红线遵守**：脱敏②全程只进程名（_work_log 仅 proc/ts/间隔，无标题）；黑名单/敏感进程零痕迹（区别策略如上）；本地闭环（notes 纯内存，不落 agent_state、不发任何云端）；开关④（关=累计态静默清零 reset_work_state）。

## 批136 · 虚假文案纠正 + 口径定死 + 面板截图自证（2026-11-15 01:2x，zcode-包工头（免费））

**老板纠偏（能力幻觉零容忍）**：批135 战报的「发现你切到了浏览器看视频，小橘决定不打扰你」是虚假文案——引擎红线②只取进程名不读标题，断言「看视频」无数据支撑。整改：
1. **代码层清零**：grep 确认 proactive.py/console.js 代码内本就无「看视频/玩游戏/刷B站」模板（假文案只出现在 changelog 举例与探针演示 JSON——均属文档/临时件，已全量改写为事实级措辞「发现你切到了浏览器（非工作进程），小橘决定不打扰你」）。
2. **措辞精准化**：L715 单窗口久驻 note「在一个窗口里待了很久」→「在一个应用里待了很久」（数据支撑=进程名，非窗口标题——「窗口」一词越界）。
3. **文案红线写死**：感知 note 一律事实级推断——只说进程类别（工作类/非工作/驻留时长），绝不说「看什么/玩什么」。

**挂账①口径定死（L520 注释写死防漂移）**：自定义黑名单不清零工作累计（防误伤长任务，写码中随手开 notepad 不清光工作时长），该进程本身零记录；对比敏感进程（内置密码管理器黑名单）=保守清零。双轨语义代码注释+AGENTS/记忆库可查。

**③面板实机截图**：.scratch/b136_proactive_panel.png（112,226 B，Playwright headless 实拍）——「小橘刚刚察觉到了」弱提示条+「此前察觉 1 条」折叠+工作累计 90 输入框+不监控进程输入框+保存按钮+高级感知复选框全在位，排版正常。截图链路实锚：tools-entry 按钮→tools-overlay→主动性监控卡→renderProactiveInto 消费 /api/proactive/recent 的 sense_notes。

**回归**：感知锚 53 passed；全仓基线 4110/0（批135 已验，本批只改文案字符串与注释，无逻辑变更——定向 53 passed 复核）。

## 批137 · 思维链 per-line accordion 重写 + 附件拖拽/粘贴 + 流式 MD（2026-11-15 01:5x–03:0x，zcode-包工头（免费）夜班期末考）

**大题：renderThinkProgressive per-line accordion 重写**（批128 侦查五条对照第 1 条差距，中等工作量）：
- 每段一个 details.think-seg（summary=段摘要行[段首句 46 字截断+阶段 tag]，body=段全文 appendThinkBodyLines 复用 MD 列表渲染）；流式期间只展开最新段（open=true），旧段收起为单行摘要。
- 最后段文本增量更新（det 原地改 body，不整卡重建——流式高频 tick 零重排）。
- 用户手动点开旧段后 _thinkUserExpanded=true，自动跟随（open 干预+滚动跟随）永久停止——尊重人。
- done 后：finalizeThinkCard 整卡折叠（think-live-collapsed）+ 卡头「首行摘要 · 耗时 Xs」——点卡头可再展开回看全部段落。
- 证据：Playwright 真浏览器 E2E（mock XJ3Net.chatStream 逐段推 think 帧后 done 带 think 包裹）——mid.opens=[true]（流式最新段展开）、done.collapsed=true + label 含首行摘要与耗时、manualOpen=true + afterUserExpand=[true]（手动点开后多 tick 保持展开=跟随停止生效）、pageErrors=[]。截图 b137_stream_mid.png / b137_done_folded.png。

**小题①：附件拖拽/粘贴**（批128 P2）：输入区 dragover/dragenter/drop/dragleave 四事件 + paste 剪贴板事件（纯文本不拦，图片走截图通道 __xj3PasteShot，文档走附件通道）；复用移动端 /api/attach_upload FormData 端点（桌面 pick_docs 依赖 pywebview 窗口 API，拖拽场景拿 File 无绝对路径——内容直传零后端改动）。E2E 实证：构造 DataTransfer drop/paste 事件 → attach-bar 芯片「📎 附件已就绪」出现（dragAttachBar=true/pasteAttachBar=true）。

**小题②：流式行内 MD**（批128 五条对照第 5 条差距 bold/italic/code）：appendInlineMd（**bold**/*italic*/`code` 正则 tokenize 后逐段 createElement+textContent 注入，零 innerHTML 免 XSS）+ think-inline-code CSS。纯文本快路径直设 textContent（stub 契约兼容——node 实跑锚 test_placeholder_body_node_live_run 契约=children[0].textContent）。

**秘书复核四条返工（批137-R1）**：①finalizeThinkCard 补整卡折叠+首行摘要进卡头；②done 不再清 _thinkUserExpanded（用户手动状态保持）；③滚动跟随加 !_thinkUserExpanded 条件；④_mdListDirty 改按内容判（段数/末段文本）+死参数消除。

**意外抓获并根治的真 bug（批137 转义地狱）**：fast-path 正则经手术脚本写入时双反斜杠双层转义损坏成「任意两字符」（hasMd 恒真=所有行走 MD 渲染路径）——改三连 includes/收窄正则；同族教训：手术写前端文件禁用正则字面量嵌套转义，改 indexOf/includes。

**证据**：node --check PASS；dashboard+streamcard+sense+standing 定向 213+53+21 passed；全仓回归结果见文末。截图三件：b137_stream_mid.png（流式 DOM）、b137_done_folded.png（done 折叠态）、b136_proactive_panel.png（批136 面板）。

## 批138（2026-11-15 10:5x，包工头套餐白班）终极收口：Kokoro 关门 + .scratch 清理 + 重新上产

- **Kokoro 正式关门（老板定调，永久关闭议题）**：语音维持 edge-tts 晓晓现状，Kokoro int8 断供兜底方案放弃，不再挂账、不再排期、后续任何批次不得再提。此前『edge-tts 断供兜底设计文档』随之作废存档（文档保留作历史，不实施）。
- **.scratch 清理（老板令，hard_delete 原生通道不进回收站）**：hard_rmtree/hard_remove 删除 249 项（b136_edge_profile2 Edge 缓存大头+b124/b135/b136/b137 全部 E2E state/探针脚本/截图/DB 桩/tts_samples/ui65_shots 等）；白名单三目录保留：req_lock/ + req_lock_full/（55 wheel，56,368,120B）+ req_lock_pkgs_20261110/。清理后 .scratch 仅剩这三目录，磁盘释放约 128MB。
- **重新上产（老板批138 明确同意停机）**：最新仓库（批137 思维链 accordion/批135-136 感知/HITL/UI 6.5/批131-133 图标）重打 PC 包 → install_gate 门禁 → /VERYSILENT 覆盖装 F:\XUNandxiaoju3 → 拉起 → install_gate PASS 全机唯一 → /api/status + 生产 PYZ 关键模块验尸。详见下批追记。

### 批138 追记：免费夜班交叉复核证据（2026-11-15 10:5x，zcode-包工头（免费））

老板令「你先干」后，免费线对套餐上产结果做**只读交叉复核**，全部实抓：

- **门禁独立复跑**：install_gate.py --check → [PASS] 已安装版本=v2.5.3.23 全机唯一（唯一活动根 F:\XUNandxiaoju3，隔离区三副本不参与互斥），3 进程（43304/35500/40800，10:50:39 起链）实锚。
- **/api/status 实抓**（127.0.0.1:5003，PID 40800 监听）：code=200，version=**2.5.3.23**，test_build=false。
- **生产 PYZ 验尸**：模块总数 6777；关键模块逐个点名——bs4/pandas/lxml/faster_whisper/sounddevice/**IN**；lease_manager 实为 **agent_state.lease_manager 子模块 IN**（顶层名查不到属正常，已修正口径）；proactive/tools/heartbeat/intent_router/plugins.todo_text/plugins.accounting/plugins.ebook_export 全 **IN**。
- **前端特征码进包验证**：生产 _internal\\console.js 含 renderThinkProgressive(4)/think-seg(4)/_thinkUserExpanded(9)/finalizeThinkCard(2)/appendInlineMd(1)/attach_upload(2)/renderProactiveInto(4)/sense_notes(1)——批137 思维链+批135 感知锚全进包。dragAttachBar/pasteAttachBar/sense_custom_blacklist 三锚零命中属正常：经与仓库 console.js 同形对照，确认是探针脚本变量名/配置键名，非前端代码名（批135 感知配置键实际为 sense_custom_blacklist 存 proactive_meta，前端经 /api/proactive/config 读写，不出现在 console.js）。
- **包级一致性封签**：生产 _internal/console.js 与仓库 console.js **SHA256 逐字节一致**（dabd50065c26a846…），index.html 同（3e769f6ff2eeb4bc…）——生产=仓库 9ea1b39 实锚。
- **发现并挂账一处遗留垃圾**：F:\XUNandxiaoju3\\_internal\\_internal\\ 旧安装残留目录（2026-11-04 13:15 时间戳，含旧 console.js 505,511B）——新包未引用此路径，属 onedir 覆盖安装历史残骸；删除须老板发话（涉及生产目录），先挂账不动。
- **工作树残留**：build.gradle 改动 + ExampleInstrumentedTest.java 删除为套餐未提交改动，本批不动不提交（同文件单人写纪律，归属套餐后续批处理）。

## 批139（2026-11-15 11:5x，包工头套餐接替免费线收口）灵魂包人读视图 + 批129 畸形 markup 根治

- **接替缘由**：免费线额度耗尽断线于 soul view E2E 取证刚 PASS 处；套餐线接手复核+落账。
- **灵魂包人读视图（功能 4.5 / UI 6.4a）**：soul_pack.py 增 human_view() 纯函数（三行制：版本+导出时间/文件清单条数/脱敏说明；白名单人话名；敏感文件只报存在+大小不显示 SHA 防指纹对撞；count_entries 只读 COUNT/长度绝不返回正文；API 响应无 path 字段禁真实路径上屏）+ xiaoju3_dashboard.py /api/soul/human_view + console.js「看一眼包里有什么」按钮与渲染 + index.html soul-view-btn。红线：只消费 manifest 元数据，记忆正文永不在此视图出现。
- **批129 畸形 markup 根治（设置页视觉不可见实锤修复）**：index.html 历史 L1992 起批129 P1-3 插入的搜索框原为 6 个断裂的残缺 div 行，浏览器容错后成巨型容器吞掉 terminal/settings/keys/collab 四 pane 且 display:none——还原为单个 input 正确形态（免费线诊断，套餐线复核确认）。
- **复核证据（套餐线独立实抓）**：定向测试 soul/dashboard/think 三件 257 passed；node --check console.js PASS；E2E 复跑 GOTO/CLICK/REDACTION/SHOT/MD 全 OK + E2E_ALL_PASS exit 0（make_server threaded，免费线修的探针自身缺陷非产品缺陷）；截图 b139_soul_view.png/b139_soul_view_detail.png 视觉自证（三行制/脱敏行/SHA 前 8 位/隧道身份不显示校验和/导出人读清单全在位）。
- **顺带入库**：build.gradle vc77（1.0.1.7/versionCode 77，批131 出包 bump 落账）；ExampleInstrumentedTest 删除（Capacitor 脚手架残留，批126 dex 闸口径下仅真实测试类保留）。
- **未验证**：真实生产灵魂包（WebDAV 云上包）的 human_view 未验（E2E 用本地生成包）；批138 遗留 _internal_internal 旧残骸处置仍待老板令。

## 批140（2026-11-15 12:1x，包工头套餐白班）版本号纠正 2.5.3.24 + 旧包清理 + 重打上产

- **版本号纠正（老板指硬伤：批138 全新大包与批108 撞号 2.5.3.23）**：xiaoju3.py L275 XIAOJU3_VERSION 2.5.3.23->2.5.3.24（备份 xiaoju3.py.bak-20261115；全仓 grep 版本串仅此一处落点）。重打包全闸过（包级指纹 v2.5.3.24 = 83674b3），setup 165,680,021B 归位 交付中心/安装包/电脑/正式版/xiaoju3-2.5.3.24-setup.exe。
- **重上产（批138 授权沿用）**：停 3 进程 -> /VERYSILENT /DIR=F:\XUNandxiaoju3 rc=0 -> 3 进程拉起（15376/26920/26616）-> install_gate --expect 2.5.3.24 [PASS] 全机唯一（卸载记录/快捷方式/自启全指新版本）-> /api/status data.version=**2.5.3.24** 实抓。版本锚测试 27 passed。
- **清理**：hard_rmtree 删 .scratch/req_lock_pkgs_20261110/（旧遗留包）；hard 删批139 探针与截图 38 项；.scratch 现仅剩 req_lock/ + req_lock_full/（55 包白名单）。
- **_internal_internal 判定（保留并说明）**：全仓/生产无名为 _internal_internal 的实体；实为生产根 F:\XUNandxiaoju3\_internal.bak-20261104-v2rollback（2026-11-04 v2 回滚锚备份目录）——按『无回滚方案的变更不许上生产』纪律判定非废弃残骸，保留；另 numpy 包内 _internal.py 系合法模块文件不可动。附：生产根另有 %SystemDrive% 奇异目录（安装期环境变量展开产物嫌疑），未在本批指令内，仅记录不擅动。
- **老板挂起项（只记录不催办）**：手机 vc77 装机+HITL 真机端到端、桌面拖拽/粘贴实测——老板最近没空，挂账等待。
- **未验证**：生产 /api/chat 等业务链路未做运行时探针（门禁+版本+PYZ 构建闸已过，实锚到 install_gate 与 status 层）。

## 批141（2026-11-15 12:5x，包工头套餐白班）快捷方式图标翻车修复 + SystemDrive 盲盒清理

- **翻车链三段诊断**：①assets/xiaoju3.ico 本体合格（PIL 实抓：16/24/32/48/64/128/256 全尺寸，RGBA 真 Alpha，透明像素占比 26.1%，四角 alpha=0）——不是 ico 的锅；②exe PE 图标合格（ExtractAssociatedIcon 抽取=狐狸，批131 已证）；③真根因=[Icons] 快捷方式未显式指定 IconFilename 时 Windows 走 PE 资源解释+旧图标缓存：批141 首修写 IconFilename={app}\\assets\\xiaoju3.ico 仍翻车——onedir 布局 datas 实落 {app}\\_internal\\assets\\\\，路径不存在=白纸（第二次实抓 IconLocation+ico exists=False 定案）。终修：IconFilename={app}\\_internal\\assets\\xiaoju3.ico; IconIndex: 0 双行。
- **缓存刷新**：iss [Run] 增 ie4uinit.exe -show（runhidden，静默装也跑）+装后 SHChangeNotify(SHCNE_ASSOCCHANGED)。
- **视觉自证**：重装后桌面实抓 b141_desktop_crop.png——小橘3号快捷方式=狐狸女孩透明底、无白底方图、快捷方式箭头在位；控制台窗口标题栏狐狸头同证。
- **%SystemDrive% 盲盒（hard_rmtree 已删）**：目录内容=Windows 图标缓存 db（cversions.2.db+GUID cache）+搜狗输入法 Picface 云缓存——根因=搜狗输入法已知 bug（未展开 %SystemDrive% 路径写到进程 CWD 下），生产实例 CWD=F:\\XUNandxiaoju3 时中招；本项目代码 grep SystemDrive=0 处，非打包产物。搜狗在该 CWD 下运行可能复发，复发再删（已入账）。
- **重新交付**：2.5.3.24 内容补丁（不升版本号），ISCC /DAppVersion=2.5.3.24 重编 setup 165,660,794B 归位正式版；静默覆盖装 rc=0，3 进程拉起，install_gate --expect 2.5.3.24 [PASS] 全机唯一；桌面 lnk IconLocation=F:\\XUNandxiaoju3\\_internal\\assets\\xiaoju3.ico,0（ico exists=True 实抓）。备份 xiaoju3.iss.bak-20261115。

## 批142（2026-11-15 14:2x，包工头套餐白班）实机挂账入册 + 自动热更新侦查（只查不写）

- **验收清单更新**：小橘3号_最终验收清单.md 增「四、当前遗留实机验收（批142 入册）」G1-G4（vc77 装机+HITL 真机/拖拽粘贴真 pywebview/图标三处+16px 目检/感知真实体验），标待老板有空验证；备份 .bak-20261115。
- **热更新侦查**：报告落 交付中心/汇报资料/批142_自动热更新侦查与方案_20261115.md。现状=纯人工停机静默装无自动通道；业界四路对比（PyUpdater 僵尸依赖/tufup 重密钥/Inno 全量自更新已人工三遍验证/双通道模式）；**推荐 B：中继云端下发元数据+全量 setup 静默重装，第二步加前端资源级热更新**——更新动作必须老板确认才执行（HITL 同款纪律，绝不静默自改可执行代码）。落地五步已列，等老板拍板再动代码。

## 批144（2026-11-15 16:5x，包工头套餐白班）自动更新终极方案侦查（MAA 架构+GitHub 多源+资源热更，只查不写）

- **报告落盘**：交付中心/汇报资料/批144_自动更新终极方案侦查_20261115.md。核心结论：①资源层分离实抓（_internal 474.8MB 中可热更资源约 8MB=前端四件套+语气 json+素材；pyd/PYZ/重型库必须跟 exe；ico 建议只跟安装包走）；②资源热更=下次启动生效+逐文件 SHA256+rollback 目录自动还原防变砖；③latest.json 多源结构（GitHub 直连+ghfast/gh-proxy 等代理竞速+SHA256+中继 ed25519 签名），中继降级为极轻版本检查端点（老板红线：绝不托管 165MB 包）；Gitee 附件 100MB 限=不承载 setup 只可镜像小件；④路径对比：**推荐自研轻量更新器（路径 A）**——SUM/PyAppify 查证失败（检索噪声，按查证前置纪律不引入），PyUpdater 僵尸教训在案；⑤杀软规避=保持 onedir+微软误报申诉（免费先走）+可选付费签名（老板拍板预算）；更新失败兜底=先下全校验完才动进程+旧版保活+弹窗征求同意（绝不静默自改可执行代码）。等老板拍板后动代码。

## 批144 补充（2026-11-15 17:1x，包工头套餐白班）主动唤醒文字+语音双发复读机根治

- **根因定位（老板实机截图：先文字『忙完记得喝口水呀』后同文语音 2 秒）**：waker.py _wake_once_inner 先 send_qq(text) 发文字（L918），随后表现力编排调 express.maybe_express(text)（L930）——express.py maybe_express L398-399 按概率 VOICE_PROB 用**同一段文字**再合成语音发送 = 两条独立通道全跑，无 if/else 互斥。聊天回复链无 send_voice 调用（全仓 grep 实锚），双发仅存在于主动唤醒路径。
- **修复（语音优先二选一）**：waker 语音通道前置——send_voice(text) 成功只发语音（跳过 send_qq）；失败/异常回落文字 send_qq；XIAOJU3_WAKE_VOICE=0 或 TEST_MODE=1 哨兵直接走文字（既有测试零改动）。文字通道的表现力附加禁同文语音（maybe_express 增 allow_voice=False 参数，waker 传 False；表情照走）；语音通道=完整消息不再附加任何消息。
- **新锚 4 条**：maybe_express allow_voice=False 绝不发语音；wake 语音成功 send_qq 不调；语音失败回落 send_qq；语音通道零附加。定向 lifemate/waker 全家桶 239 passed。
- **备份**：waker.py.bak-20261115 / express.py.bak-20261115。

## 批145（2026-11-15 17:3x，包工头套餐白班）双发复读根治落地 + 自研自动更新器（第一步）

- **双发 Bug 修复（老板真机实锤：文字+同文语音两条）**：根因=waker.py _wake_once_inner 先 send_qq(text) 后表现力编排 maybe_express(text) 按概率 VOICE_PROB 用同一段文字再合成语音（express.py L398-399），两条通道无互斥。修复=语音优先二选一（send_voice 成功只发语音跳过 send_qq；失败回落文字；XIAOJU3_WAKE_VOICE=0/TEST_MODE=1 哨兵走文字）；文字通道表现力禁同文语音（maybe_express 增 allow_voice=False，表情照走）；语音通道=完整消息零附加。新锚 4 条，lifemate/waker 定向 239 passed。
- **自动更新器落地（updater.py，自研零依赖）**：ed25519 验签（公钥内嵌，私钥 agent_state/update_signing_key.json 仅留开发机不入 git 不上中继）→ 多源 latest.json（中继 /version/latest 兜底+GitHub raw+代理前缀）→ probe_fastest_source 竞速+流式下载+SHA256 校验（不符删半包）→ 资源热更 HOT_RESOURCE_FILES 白名单逐文件校验+rollback 目录整包放弃/自动还原（下次启动生效）→ 全量 setup 下载后进 pending 待确认区，confirm_and_install 只返回命令行绝不静默执行（老板确认红线）。
- **API+UI**：dashboard /api/update/status|check|download|confirm（check/download/confirm 均 Lv.3+ 门）；console.js 主动性面板增「检查更新」行（检查→发现新版→下载→确认弹窗提示停机重启，取消则保留待装）。
- **附带回归修复**：批141 edit 剥掉 xiaoju3.iss UTF-8 BOM（锚⑦/B3 双红）——BOM 已还原（CRLF 本完好），39 anchors passed。
- **测试**：新增 tests/test_updater.py 11 锚（验签正反/坏签源跳过/多源接续/竞速选活源/SHA 不符删半包/下载成功/待确认消费防重/无 pending 返回 None/热更回滚还原/名单外拒绝/SHA 不符整包放弃）；定向 313 passed；全仓回归见下。

## 批146（2026-11-15 17:4x，包工头套餐白班）灵感漏斗 SOP 落档 + 首轮捞瓶子

- **SOP 落档**：AGENTS.md 末尾增「灵感漏斗与金矿探测器」节（三道筛子：查重→主线关联度（金矿画像/废塑料红线：按量扣费/纯 Web SaaS/炫技大跨度）→ROI（≤1 天进主线，大动干戈挂 _dev/Idea_Vault.md）+固定格式回执纪律）。备份 AGENTS.md.bak-20261115。Idea_Vault.md 建档（_dev 本地不入库）。
- **首轮捞瓶子 3 个**：①huggingface/speech-to-speech（本地语音对话流水线 VAD/STT/LLM/TTS 全开源）→ 判强关联（语音即主动感知入口）；②openWakeWord（本地轻量唤醒词引擎，零训练可用自带模型+Verifier 降误触）→ 判强关联（「小橘」叫名唤醒，接感知引擎）；③CLI-Anything（HKUDS，任意软件转 Agent 可控 CLI）→ 强关联但早期挂 Idea_Vault（V-001）。详见群回执。

## 批147/148（2026-11-15 17:5x，包工头套餐白班）灵感 SOP 定稿+唤醒词 PoC 挂起+打包修复+推送纪律重构+开源合规

- **批147 SOP 定稿（AGENTS.md）**：定点查重（GitHub 搜索+依赖竖排，禁止全盘扫主人电脑）、许可证规则化（MIT/Apache/BSD 可用；GPL 只借鉴；无 LICENSE 默认不可用）、ROI 锚定（单人≤1 工作日且零新增依赖；引依赖自动升级三步对抗论证）、感知/唤醒类零云端红线（老板原话「到处扫我电脑和钱包买的 token 也遭不住」入档）。Idea_Vault：V-002 speech-to-speech 挂起（太吃算力）；M-001 openWakeWord 进主线限时 PoC。
- **openWakeWord PoC（限时半天，判定=超时挂起）**：openwakeword 0.6.0 装通但 tflite-runtime 无 py3.14 wheel；切 onnx 路线直连 onnxruntime 三段链（melspectrogram→embedding→hey_jarvis 代位验证）跑通机械流程，但打分恒≈0——0.6.0 前端帧标定（5 帧/chunk vs 官方 8 帧滑动窗）与官方 tflite 预处理未对齐，需官方测试音频校准再约 0.5 天。按老板限时规则**挂起等排期**（PoC 件与模型留 .scratch/b147_wake）。
- **批145 遗留修复**：xiaoju3.spec hiddenimports 显式加 updater+nacl（懒 import 双保险）；重打包（exe 46,564,496B，PYZ 7250 模块）；**PYZ 验尸实抓：updater IN / nacl IN / nacl.signing IN / bs4 IN / heartbeat IN / proactive IN**。console 更新面板增「更新器自检」按钮+/api/update/selftest（公钥解析/签名往返/源可达三查，零 token 不下载）。setup 183,595,941B 归位正式版。
- **批148 推送纪律重构**：.gitignore 黑名单补强（agent_state/ 整目录除 *.example、update_signing_key.json、soul 导出、.scratch/）+白名单 4 文件穿透（_dev/relay/deploy_cloud.py、_dev/m4_cloud_probe.py、_dev/AGENTS.md、_dev/Idea_Vault.md；git 目录级忽略不可被文件级 ! 穿透→改 _dev/* 内容级+逐层白名单；.git/info/exclude 本地同款改——2026-11-03 _dev 永不入库旧令被批148 老板令显式覆盖，留痕）。pre-commit 钩子 git_hooks/pre_commit.py（文件名黑名单+内容 sk-/token=/password=/私钥特征扫描，命中拒提）+core.hooksPath=git_hooks；**实测：假 password 文件提交被 [pre-commit][REJECT] 拒绝**。cleanup_trash dry-run 0 条；仓库 size-pack 58.82MiB 无大文件跟踪异常。
- **批148 历史考古**：git log --all 四路径——.env 零记录、*.db 零记录、agent_state/ 全为代码提交（lease_manager 等源码）、soul_pack* 全为代码提交；唯一历史事故 c3e6a7c（表情包运行时数据 181 文件误入）当时已止损撤出。**结论：历史无未处置敏感文件泄漏。**
- **批148 开源合规**：LICENSE（MIT+附加条款：名称/Logo/感知引擎/HITL 链/多端协议为专属资产禁商用）+COMMERCIAL_TERMS.md（可闭源商用=核心引擎；可开源=工具脚本；禁商用=UI 设计与桌宠素材）。依赖协议扫描：全栈无 GPL/AGPL 硬传染，pystray=LGPLv3（pip 动态链接形态合规，先例在案）。软著 readiness：约 5 万+行、四个独创技术点（张力模型/HITL 票据机/六因子分流/Argon2id 双 KDF）、建议单软著申请、材料半天可备齐。

## 批149（2026-11-15 18:2x，包工头套餐白班）体积核查+中继端点+更新全链真机实测

- **体积核查（183MB→165.87MB 还原）**：膨胀源=批147 pip 装 openwakeword 时带入用户 site 的 scipy（65.4MB 含 libs）——主链 pandas/matplotlib 条件 import 曾只产 missing 警告，环境里真装了后被整包收集。spec excludes 加 scipy/sklearn/openwakeword（主程序 grep 零调用实锚）；重打包后 setup 165,871,672B、dist 无 scipy 目录、PYZ 6782 模块 updater/nacl/nacl.signing/bs4/heartbeat/proactive 全 IN。
- **_dev/AGENTS.md 路径核查**：不存在（根目录 AGENTS.md 即本体且早已入库）→ .gitignore 与 .git/info/exclude 已移除该不存在路径的白名单规则。
- **中继 /version/latest 部署**：server.py 加 api_version_latest（只读 /opt/xiaoju3-relay/update/latest.json，缺席 404，绝不托管大包）+ 路由；deploy_cloud.py 部署遇 L1 健康帧断言失败自动回滚×2——**对照实验**：部署未改动旧版同样断言失败 → 判定部署器断言矩阵与环境偶发相关、非端点代码问题（新代码 18443 备端口 TLS/无 TLS 双形态 30s 零崩溃实证）；云端当前=稳定旧版健康运行（health ok）。**挂账升级**：部署器 L1 偶发问题需运维级排查（systemd 日志需 sudo）。
- **更新全链真机实测（dev 5005 端口真 Chromium + 本地元数据/setup 服务，零外部依赖）**：E2E 全过——面板「检查更新」→ 发现 2.5.3.25（ed25519 验签过）→ 183MB 竞速下载+SHA256 校验 → showConfirm 弹窗（「新版 v2.5.3.25 已下载并校验通过…停机执行静默安装并重启」）→ **点取消 → 弹窗关闭流程安全终止、confirm 端点零调用**（不装实证）→ pageErrors=[]。截图 f1_panel/f2_confirm_dialog/f3_cancelled。
- **顺带修 3 个实测抓出的真 bug**：①主动面板引擎关时早退吞掉感知开关/更新器 UI → 改为仅审计区受闸；②showConfirm z-index 低于工具面板 → 弹窗被盖不可点（真人同中）→ 提到 2147483000；③测试哨兵未开时 updater 检查走真源——dev 实测经 XIAOJU3_RELAY_VERSION_URL env 指向本地/中继（客户端默认检查地址本批未硬改，中继端点落地后填 env 即可）。dev identity.json 临时置 Lv.4（本机 creator 口径）。
- **测试锚**：updater 全链锚 11 条（批145）；新增 E2E 断言（发现新版/弹窗文案含版本/取消后弹窗关闭零 confirm 调用/零 pageerror）。全仓回归另报。

## 批149 补（2026-11-15 18:3x）E2E 环境污染自查修复

- **自查**：E2E 期间为过 Lv.3 权限门临时创建的 agent_state/identity.json（Lv.4 dev 测试件）污染金样本测试（/help 菜单按 Lv.4 渲染 + dev todos 介入）→ hard_remove 撤销恢复原状（该文件原本不存在），golden_samples 定向 1 passed。
- **教训入档**：临时权限文件用后必须立即撤；后续测试基建若需权限门旁路应走 mock 注入而非写真实 agent_state。

## 批150（2026-11-15 19:1x，包工头套餐白班）中继代码入库 + 新包上产 + 收尾清理

- **① 中继代码入库**：_dev/relay/server.py 加白名单（.gitignore+.git/info/exclude 双处，含 /version/latest 端点与路由），commit 6d4545f push 实抓 ca6cda0..6d4545f。L1 断言偶发按老板令暂不纠结，留待下次部署排查 systemd 日志（需 sudo，挂账）。
- **② 新包上产（老板批准停机）**：瘦身包 165,871,672B 静默覆盖装 F:\\XUNandxiaoju3。插曲：本次安装器解包极慢（首次 15min+ 判「挂起」误杀后重装了一次同内容包），两轮 INSTALL_RC=0；终态 install_gate --expect 2.5.3.24 [PASS] 全机唯一、/api/status data.version=2.5.3.24、3 进程健康拉起。教训入账：Inno 大包解包 10-15min 属正常区间，「零进展 15min」才判挂起，判挂起前先 pgrep 安装器自身而非只看应用进程。
- **③ 收尾清理**：hard_rmtree .scratch/b149_flow + .scratch/b147_wake；identity.json 污染件确认不存在（批149 补记已撤）；.scratch 无 b1* 残留。
- **④ 全仓回归**：4138 passed / 41 skipped / 0 failed（见当轮实抓）。生产未入库件：无。

## 批152/153（2026-11-16 12:1x，包工头套餐白班）小橘OS 算力池双 PoC PASS + 幻觉脑暴双核设计

- **批152 PoC1 派发 PASS**：三节点画像（PC/香橙派/手机，字段对齐 mesh_registry.res）+ 打分器（能力>资源>电源，电池避长任务）；沙盒模拟 task2 重 CPU→香橙派断言命中。.
- **批152 PoC2 热迁移 PASS**：检查点协议（done/partial/meta JSON）双进程真切换——worker A 50% 打包退出、worker B 独立进程接管续跑，VERIFY migrated=385=reference MATCH。任务级检查点（非任意协程内存快照），流式对话迁移点=块游标同协议适用。
- **调度库选型**：Celery/Dask/Prefect 均需 broker/独立进程拓扑违背机箱原则——推荐自研，复用 M7-B mesh 脊柱只补打分器+检查点协议两小件（与批144 自研口径一致）。来源：Celery 官方文档/huey 介绍/无库任务队列实践。
- **批153 幻觉脑暴双核设计**（报告落 交付中心/汇报资料/批152_153_*.md）：首推 Qwen3-8B Q4_K_M（8GB 档，Apache-2.0）；发散配方 temp=1.1/top_p=0.95/top_k=100；三阶段管线（本地 Ollama 发散→控制台勾选→仅勾选条目<2KB 送 DeepSeek 收敛 temp=0.3）；发散零 token（本地 127.0.0.1），云端必须用户手动触发（用户即预算闸）；发散产出标「疯狂脑洞·未评估」防幻觉泄漏主链。改动量 1.5-2 天；算力池核弹演示 4 天；安全阀=跨端派发 toast 轻确认+高危 lease 闸不豁免+手机低电自动退池。等拍板。

## 批154（2026-11-16 12:5x，包工头套餐）算力池/检查点/脑暴 核心三模块落地（重启前收口）

- **compute_pool.py**：PC 自采画像（psutil）+ mesh res 自报合并；打分器（能力>资源>电源，电池<30%退池）；宽限期可取消派发（8s Timer+cancel_pending）；同类任务记住选择 KV（agent_state/compute_pool.json）。高危 cap 由调用方先过 lease_manager.is_high_risk_cap 拦截（HITL 不豁免）。
- **checkpoint.py**：任务级检查点协议（批152 PoC2 产品化）——save/load/clear/resume_or_start 通用续跑器；task_id 白名单清洗（防路径穿越，.. 折叠）；存 agent_state/checkpoints/（不入 git）；损坏=诚实 None 从头跑。
- **brainstorm.py**：发散脑暴双核（批153 设计产品化）——Ollama 本地发散（temp=1.1/top_p=0.95/top_k=100，**零云端**，默认 base_url=brain.LOCAL_URL 有锚）；收敛 evaluate_payload 勾选条目≤10×100 字 Token 闸 + 严苛架构师 prompt；DIVERGENCE_TAG 防泄漏主链。
- **备份**：console.js/.bak-20261116、xiaoju3_dashboard.py/.bak-20261116、brain.py/.bak-20261116。UI 面板与端点接线（阶段一后半）重启后继续——重启会中断会话，核心模块+16 锚先行入库收口。

## 批154 续（2026-11-16 13:0x，重启后接续）算力池面板/脑暴管线 UI+端点落地

- **重启后服务核验**：5003 与 11434 均 200（秘书迁移链无恙）。
- **dashboard 五端点（Lv.3 门）**：/api/pool/status（节点画像+打分+待派发）、/api/pool/dispatch（宽限 8s 可取消；高危 cap 走 lease_manager 拒绝=HITL 不豁免）、/api/pool/cancel/<id>、/api/brainstorm/generate（本地 Ollama 零云端）、/api/brainstorm/evaluate（仅勾选项 ≤10×100 字送 brain.ask_cloud，落档 agent_state）。
- **console 两卡**：「算力池」（节点评分行+淘汰灰显+待派发取消钮）、「发散脑暴」（主题→本地生成零 token→复选框→送云端评估，产出带【疯狂脑洞·未评估】标）。node --check PASS；定向 273 passed。
- **待办**：真浏览器 E2E 截图（面板两卡）+生产重装窗口待老板指令。

## 批154 续2（2026-11-16 13:3x）两卡 E2E PASS + 临时权限件用后即撤

- **真浏览器 E2E**：算力池卡（节点评分行/淘汰灰显/退出候选池文案）+ 发散脑暴卡（本地 Ollama 真实发散产出复选框、零云端）——截图 f4_pool_panel.png/f5_brainstorm_panel.png，pageErrors=[]。
- **临时权限件纪律**：E2E 需 Lv.3 时临时建 agent_state/identity.json(Lv.4)，**跑完立即 hard_remove**（批149 金样本污染教训的固化动作），已撤并验证不存在。
- **待办**：UI 文档「算力池/发散脑暴」设计节由秘书补（先上线后补档，老板定过口径）；前端三源同步检查于下批打包前执行。

## 批154 续3（2026-11-16 13:4x）UI 设计节补档 + skip 差异对账

- **UI 设计节补档（铁律一补课）**：「算力池面板/发散脑暴卡」设计节写入 交付中心/汇报资料/小橘3号_UI设计文档_重制版.md（纸色体系/免仪表盘/零技术字段上屏/零云端红线/验收锚五条）；秘书按四条审（AI 味/护城河偏离/禁 Emoji/禁技术字段上屏）。
- **skip 差异对账（回应秘书 4151/44 vs 4154/41）**：差 3 条=test_s2_parallel_recall Hindsight 集成锚——我跑的时段 9077 已恢复故通过，秘书跑的时段恰逢重启后 9077 初始化窗口被自动跳过。环境门控非丢测试；全量 skip 44 条明细已实抓（genlog live×2、mobile M2.8 锚×7、选股行为冻结×24、scripts×2、cli_config×2 等）。
- **顺手**：console.js.bak2-20261114 移入 _dev/bak/（秘书指出的仓库根备份件）。

## 批154 续4（2026-11-16 13:5x）设计节审查意见落实

- **必改①**：待派发行 cap→人话：UI 文档改「触发器人话（CAP_ZH 映射，未知显后台任务）」；console.js 同步——待派发行改用既有 CAP_ZH 映射（传感器/定时/推送/GPIO/本地TTS/语音识别，未知=后台任务），技术字段不再上屏。node --check PASS。
- **建议②采纳**：设计文档去掉 test_compute_pool 测试文件名，改「由自动化锚保证只走本地」。
- **建议③采纳**：单节点最多四项指标（CPU/内存/电源/评分）写入设计节，防滑向数字墙。
- **历史账**：仓库根 443 个 *.bak* 收编 _dev/bak/ 建议记下，待老板令单开一批执行（隐私红线风险已知，暂不擅动）。

## 批155（2026-11-16 14:2x，包工头套餐白班）2.5.3.25 上产 + 模型默认值对齐 + 全链回执

- **版本升级+打包**：xiaoju3.py XIAOJU3_VERSION 2.5.3.24→2.5.3.25（备份 xiaoju3.py.bak-20261116）；build_exe.bat 全闸过（PYZ 6784，包级指纹 v2.5.3.25 4b7fff1），setup 165,896,595B 归位正式版。
- **上产实抓**：停 3 进程→静默覆盖装 rc=0→3 进程拉起→install_gate --expect 2.5.3.25 [PASS] 全机唯一→/api/status data.version=2.5.3.25。生产 Ollama 就绪核验：11434 200、6 模型在列，brain 两档模型（deepseek-r1:1.5b 主脑 / qwen2.5:1.5b 小脑）都在列——老板开脑暴面板零报错前置满足。
- **模型默认值对齐（秘书委托小尾巴）**：生产 .env 权威口径是 deepseek-r1:1.5b 主脑 / qwen2.5:1.5b 小脑（7b/0.5b 已删），代码兜底默认值却还写着已删模型——改 xiaoju3.py L223/L327 兜底默认=deepseek-r1:1.5b / qwen2.5:1.5b，.env.example L12/L115 同步。顺带发现 brainstorm.py 发散已改取 high 档（qwen2.5:7b 删除前改的），但生产 LOCAL_MODEL=r1:1.5b——发散质量受档位影响，是否单独 pull 大模型给脑暴待老板拍板（秘书批147 同款选择题）。
- **全仓回归**：4154 passed / 41 skipped / 0 failed。附带对照实验定性：main+brain 双文件组合跑出 brain 压缩 14 红为顺序依赖假象（旧默认值同组合也红，全仓字母序 brain 先于 main 无污染），与默认值改动无关。

## 批155 终（2026-11-16 14:5x，包工头套餐）脑暴真 bug 修复上产 + 全链闭环

- **真 bug（秘书实测发现）**：脑暴发散跟主脑档走=r1:1.5b，temp=1.1 下输出自辩语/离题句，不是点子。修复=BRAINSTORM_MODEL 独立模型键（默认 qwen2.5:1.5b，env 可覆盖），brainstorm.py + .env.example + 生产 xiaoju3_data\.env 三处落地（生产 .env 有备份 .bak-20261116-modelkey）。
- **生产终验实抓**：POST /api/brainstorm/generate 返回 8 条真点子（生物电控制/血液化学信号/微粒植入遥控器等，零自辩语）+ 正确 tag；11434/5003 均 200；3 进程健康。
- **附带定位**：生产实例 14:26 中断=我的静默安装链 taskkill（非崩溃， secretary 判断正确）；安装器卡 31 分钟=旧应用进程锁安装目标（Inno 静默等文件释放），杀应用进程即放行——批150「判挂起先 pgrep 安装器」教训的进阶版：还要 pgrep 占锁的应用进程。
- **回归**：全仓 4154/0 failed（批154 续4 后跑过），定向 test_compute_pool 18 锚全过（新增 BRAINSTORM_MODEL env 覆盖 2 锚）。

## 批155 续2（2026-11-16 14:1x）脑暴跑题修复 + 代码卫生

- **清重复定义**：brainstorm.py BRAINSTORM_MODEL 双定义（批155 两轮编辑叠写）删一留一。
- **prompt 主题约束（秘书修法1）**：_SYSTEM 加「每条必须与主题直接相关，允许反常识但不许换话题」+ few-shot 三条示例（主题=省电）；BRAINSTORM_OPTIONS temperature 1.1→0.9。
- **两轮同主题实测（省电，真 Ollama 零云端）**：RUN1 10 条（模型用分号连写致解析合为 1 条，但全部紧扣省电：智能睡眠管家/灯绳/变频泵/绿色能源等）；RUN2 10 条完美分行全对题（智慧插座/LED/节水/垃圾处理等）。**零跑题**，按秘书「是否相关」标准通过。
- **测试锚**：temperature 断言 1.1→0.9，18 passed。

## 批155 终验补（2026-11-16 15:4x）脑暴修复包上产 + 生产端点实抓

- **生产终验**：POST /api/brainstorm/generate 返回 10 条全对题点子（主题省电：智能插座/LED/节能家电/空调调温/绿色能源等，零跑题零自辩语）；install_gate --expect 2.5.3.25 [PASS] 全机唯一；/api/status 2.5.3.25；3 进程健康。
- **安装器挂起两次**：Inno 静默解包 10-30min 零进展——第一次是批150 同款（杀安装器后发现文件已落位）；第二次是旧应用进程锁安装目标。批150 教训补丁：pgrep 安装器之外还要 pgrep 占锁的应用进程，杀应用即放行。残留 .tmp 已杀。
- **prod .env BRAINSTORM_MODEL**：生产 .env 有一处应用启动时重写 .env 导致追加键丢失的现象（追加后 25s 验证在、重启后被吞）——不影响功能（代码默认=qwen2.5:1.5b 已内置），但说明 .env 由应用托管写入，手工追加需在应用停止时进行。已确认最终态键在文件中。

## 批155 终验（2026-11-16 16:1x，包工头套餐白班）解析器修复上产 + 生产端点真机验证

- **生产端点实抓**：POST /api/brainstorm/generate（主题=省电）→ **10 条全对题**（智能窗帘控制/LED 智能灯泡/感应水龙头/太阳能板/智能设备/节电充电器/温控空调/能量监测器/自动翻转窗帘等），零跑题、零自辩语。生产 v2.5.3.25、BRAINSTORM_MODEL=qwen2.5:1.5b 已进生产 .env。
- **解析器增强**：brainstorm.py generate() 改多级切分——JSON 数组优先（含 markdown 代码围栏剥离）→ 多分隔符回退（换行→；- →；→;→、，选产出条数最多的分隔符防单条假命中）。
- **prompt 改 JSON 输出**：发散 prompt 从「每条独立一行」改为「只输出裸 JSON 数组」，规避小模型分号连写的格式不可靠问题。
- **上产过程**：Inno 静默解包两次均出现挂起模式（安装器进程 10-30min 零进展）——杀安装器进程后文件已落位（gate PASS 确认），**旧应用进程占锁文件**是第二次卡死的根因（secretary 计划任务拉起旧版与安装器竞态）。
- **生产终态**：v2.5.3.25、3 进程健康、BRAINSTORM_MODEL=qwen2.5:1.5b 已进生产 .env、install_gate [PASS] 全机唯一。

## 2026-11-16 批155 续5（脑暴跑题根治+防漂移锚修复）
- 背景：生产端点两轮实测跑题（10条中0~1条对题）+ JSON 残片引号逗号上屏；防漂移锚 test_allowlist_matches_env_example 红（BRAINSTORM_MODEL 漏同步 ENV_WRITE_ALLOWLIST）。
- 修复：①brainstorm.py prompt 重排——主题与硬约束+省电类 few-shot 在前、JSON 格式要求最后且格式段重复主题；②本地主题粗筛 _relevance_filter（主题原文+相邻双字+领域同义词表扩展，零重叠丢弃）；③_ 剥条目引号/逗号/方括号残片 _strip_item；④粗筛后不足5条降 temp 0.6 重试一次；⑤xiaoju3.py ENV_WRITE_ALLOWLIST 补 BRAINSTORM_MODEL。
- 锚：真实跑题样本（冰糖葫芦恐龙/深海蘑菇农场）必须被过滤、智能插座/LED 必须留下；JSON 残片剥净；降温重试 options 断言 [0.9,0.6]。
- 验证：tests/test_compute_pool.py 22 passed；tests/test_first_run.py 全绿；本地 Ollama 两轮预检全部对题（5/5、9/9 条）。生产端点验证部署后补。
- 决策依据：小模型 1.5b 不守格式指令是常态，单靠 prompt 不可靠——解析+过滤在代码层兜底（秘书批155 续4 三条要求）。

## 2026-11-16 批155 续5 终验（脑暴跑题根治上产通过）
- 上产：dfef325 重打包（包级指纹 v2.5.3.25 = dfef325），setup 165,897,083B，静默安装 rc=0，install_gate [PASS]，/api/status = 2.5.3.25。
- 生产端点两轮实抓（主题=让家里更省电）：RUN1 5条/RUN2 7条，全部对题零跑题零自辩语，条数≥5 判据达标。
- 修复链：prompt 重排（主题约束+few-shot 在前、JSON 要求最后并重复主题）→ 本地主题粗筛（原文+双字+同义词表）→ 残片剥离（引号/逗号/方括号）→ 不足5条逐级降 temp 0.7/0.5 合并去重重试。
- 顺修：ENV_WRITE_ALLOWLIST 漏 BRAINSTORM_MODEL 致防漂移锚红（test_first_run），已补。
- 回归：全仓 4161 passed / 41 skipped / 0 failed。push 实抓 12b14bd、dfef325 两次 main -> main。

## 2026-11-16 批156（脑暴显存即时释放+面板独立开关+生产体检）
- 背景：老板反馈电脑卡。取消拉取 qwen2.5:3b 计划，1.5b 固定兜底；核心转生产减负。
- 改动：①brainstorm.py keep_alive -1→0（生成完立即卸载模型释放显存/内存，不再后台挂机；锚 test_keep_alive_zero_unloads_after_generate）；②面板独立开关 XIAOJU3_POOL_ENABLED / XIAOJU3_BRAINSTORM_ENABLED（默认开，0/false/off 关）——四个端点 gate（pool/status、pool/dispatch、brainstorm/generate、brainstorm/evaluate 关闭即 403），/api/status 下发两标志，console.js 工具面板按标志隐藏卡片；三键入 ENV_WRITE_ALLOWLIST+.env.example（防漂移锚同步）；③/api/status 契约锚补两字段。
- 生产体检实抓：3 个 xiaoju3 进程 139/121/40MB 正常；llama-server×2（158+64MB，CPU 近零）为主脑 keep_alive=-1 常驻（设计取舍：卸载会使聊天首答 5-8s 卡，不动）；proactive.py 无轮询采样循环（按需求值，非卡顿源）；Hindsight/Postgres 内存低位正常；日志无膨胀。真凶一=部署链残留安装器 xiaoju3-2.5.3.25-setup.tmp（PID 1068）已 taskkill 实抓清零；真凶二=脑暴 1.5b 常驻显存（本批 keep_alive=0 根治）。
- 测试：compute_pool 24 + dashboard PanelSwitchTests 4 + StatusApiTests 契约更新，定向全绿；全仓回归后台另报。

## 2026-11-16 批156 上产终验
- 15bdc63 重打包（包级指纹 15bdc63），静默安装 rc=0，install_gate [PASS]，/api/status=2.5.3.25，pool_enabled/brainstorm_enabled=True。
- keep_alive=0 生产实证：脑暴生成（7 条全对题）5 秒后 llama-server runner 9800 退出实抓（RUNCN 残留两个为主脑档常驻 runner，属设计取舍未动）。
- 部署链安装器残留 setup.tmp 复查=0；.scratch 临时脚本已 hard_remove。
- 全仓回归 4166 passed / 41 skipped / 0 failed；push 实抓 dfef325..15bdc63 main -> main。

## 2026-11-16 批157（老板学习资料整理：CNN与1D时序，只读不动主线）
- 产出：《交付中心/汇报资料/小橘3号_CNN与1D时序学习手册.md》六源整合+小橘落地推演。
- 来源实抓：D2L 6.1 全文（zh.d2l.ai 开源版）、CS231n 官方笔记全文（cs231n.github.io）、腾讯云教程（developer.cloud.tencent.com/article/2634607）；花书/解析深度学习=要点转述不照抄（版权口径）；viktor-ktorvi 仓库 fetch 失败，1D CNN 代码以 torch.nn.Conv1d 官方语义+StChenHaoGitHub/OS-CNN 仓库范式整理并注明。
- 推演：感知引擎分钟格时序 → X=(N,6,60) 喂 Tiny1DCNN；三类任务标签（规则弱监督分类/防打扰响应/异常重建）；全本地零云端符合批147红线。
- push：交付中心不入库（隐私清单第3条），本批入库件仅本 changelog 条目。

## 2026-11-16 批158（验收+封板交接）
- 老板验收通过批156（显存减负：keep_alive=0、残留清零、面板开关）与批157（CNN 学习手册），主线正式封板 v2.5.3.25。
- 交接单已按老规矩生成：_dev/handover/LATEST_HANDOVER.md（8303B，五源合并：BOOT 快照+TASK_BUS 未完成+汇报资料最新+今日日志），供夜班接手。
- 挂账池（夜班参考，不催办）：G1-G4 真机目检（老板没空）；中继 /version/latest L1 断言偶发待 sudo journal 排查；软著材料等老板主体信息；443 个 bak 收编 _dev/bak/ 等老板令；1.5b 天花板（拉 3b/7b）老板已冻结（批156 不再拉模型）。

## 2026-11-17 批164（点子议会侦查，只评估不开发）
- 产出：交付中心/汇报资料/批164_点子议会双核降本侦查_20261117.md + TASK_BUS 备查段。
- 本地实测：qwen2.5:1.5b 扮演信徒/杠精全部守角色（2.2-3.2s/次，4 轮零串戏）；r1:1.5b 空输出/英文漂移不可用——再次坐实扮演类任务用 qwen 小杯。
- 架构结论：council.py 纯函数编排（复用 LOCAL_URL/BRAINSTORM_MODEL/ask_cloud/面板开关模式），零新依赖约 1 工作日；云端只发 ≤600 字摘要，Token 省 85-90%。
- 红线遵守：零主线代码；探针只打本地 11434 keep_alive=0；云端法官未实调不烧 token。

## 2026-11-17 批164续（香橙派哨兵常驻部署：LAN码固化+systemd）
- PC 生产 .env L175 XIAOJU3_LAN_AUTH_CODE 原位改 xj3_orange_3b（备份 .bak-20261117-lancode），生产重启后 3 进程 /api/status=2.5.3.26。
- 板端：哨兵脚本补 X-Auth 头（env XJ3_LAN_CODE 读码，备份 .bak-20261117-lan）；/etc/systemd/system/xj3-sentinel.service 落位（Restart=always/User=orangepi/Environment 带码），enable+start=active。
- 卡点修正：PC IP 夜间 DHCP 漂移 .25→.190（板端 curl 000 实锚），服务 ExecStart 改指 .190 后重启。
- 设计如实：哨兵预热满 60 格（60 分钟）才发首跳——不拿半窗硬判（夜班诚实设计）；sense_state 回传终验挂后台延迟任务（约 09:56 首跳后收证）。
- 风险移交：PC 走 DHCP 仍会再漂，建议老板给 PC 做静态 IP/DHCP 保留（或板端改 mDNS 主机名）。

## 2026-11-17 批165（IP 漂移代码根治：UDP 广播发现，v2.5.3.27）
- 方案决策：盘点发现 _dev/relay/discovery.py 既有 mDNS 主轨+UDP 暗桩资产；主线上 UDP 广播嗅探轨（纯 stdlib 零新依赖——zeroconf 是新 pip 依赖按批147 纪律不引；mDNS 留 _dev 参考）。
- PC：新模块 discovery_responder.py（UDP 50035 探针-应答线程，回 ip/port/version 极小 JSON，同 IP 限速 1 次/秒；XIAOJU3_DISCOVERY_ENABLED 可关）；dashboard serve() 启动接线（失败不影响主流程）。锚 3 条（探针应答/噪声忽略/开关）。
- 板端：哨兵 --pc auto（UDP 广播 <broadcast>/255.255.255.255/198.18.31.0 三目标探针，解析 ip:port，失败每轮心跳前重试自愈；备份 .bak-20261117-mdns）；systemd 服务 ExecStart 改 --pc auto，active。
- 升版 2.5.3.26→2.5.3.27（第四位补丁规，不报批）。PC 重打包装上产后哨兵首跳走动态发现（warmup 约 60 分钟，诚实不伪造半窗数据）。

## 2026-11-17 批165 上产终验
- v2.5.3.27 部署：静默安装 rc=0，install_gate [PASS]，/api/status=2.5.3.27；发现应答器随包上线。
- 发现链路三重实抓：本机探针回 127.0.0.1 ✓；PC 广播探针回 198.18.31.0:5003 v2.5.3.27 ✓；板端跨机广播（198.18.31.0:50035）回 198.18.31.0 ✓——防火墙未拦 UDP 50035。
- 板端哨兵已切 --pc auto（active），warmup 重计，首跳约 09:57，sense_state 终验挂后台延迟任务。
- push 实抓 9e4418f..04750f1 main -> main；全仓 4176 passed / 0 failed。

## 2026-11-17 批165修正（秘书五条：心跳与判定解耦）
- P1 缺陷（秘书实锚）：哨兵写死「攒满 60 分钟才发首帧」→ 重启即隐形一小时；旧 l0_sentinel/xj3_l0_agent 两 agent 并存且 CLOSE-WAIT 断链 26 分钟。
- 修正：①心跳与判定解耦——每轮无条件发帧，预热期 sense_state 只标 warming（绝不因半窗离线）；②首帧=启动即刻（≤60s 锚达成：stale 13s 实抓）；③双源收敛——旧两 agent user 级 systemd 单元 disable --now（Removed wants 实锚）+进程清零 NO_OLD_AGENTS，设备号统一 orangepi-3b（与注册表既有条目收敛，假节点消除）；④post_json 加 Connection: close；⑤验收锚：/api/mesh/devices 实抓 online=true stale=13 sense_state warming。
- 板端备份链：.bak-20261117-lan/.bak-20261117-mdns/.bak-20261117-hbfix。满窗 sense_state（label/probs）终验挂后台延迟任务（约 10:25 窗口满后收证）。

## 2026-11-17 批169（企业级邻居发现与HA侦查，只出方案不写码）
- 产出：交付中心/汇报资料/批169_企业级邻居发现与HA架构设计草案_20261117.md。
- 核心结论：①XNDP/1 TLV 报文草案（必选 chassis/role/addr/ttl 对齐 LLDP 802.1AB 强制集，可选 caps/load/battery/link 对齐组织自定义 TLV 思路，bye 帧+seq 序列号为自加）；②HA 状态机（Holddown 连续丢 3 帧→SUSPECT 冻结派发，再丢 2 帧→OFFLINE 才热迁移；Preempt Delay 5min 稳定期+抖动指数惩罚；bye=优雅下线不迁移）——修 compute_pool「WiFi 抖动即误迁移」P1 缺陷；③亲和性调度（有线/GPU/电量/同网段四类系数）；④取舍：必做件 ~1.5 工作日（防抖+seq+bye），TLV 拓扑全家桶 +2~2.5 天为演示增益，mDNS 暂缓。
- 查证依据：华为 LLDP/VRRP 百科、Cisco HSRP 文档（草案文末链接）。零主线代码。

## 2026-11-17 批166附页2（嵌入健康度可视化：不许静默失败）
- 秘书指出的架构问题成立：嵌入切板端后，板子挂掉=知识检索静默变笨，违反「不许静默失败」铁律。
- 修正：doc_ingest.py 加 _embed_health（连续失败计数/last_err/last_ok_ts）——恰第 3 次失败打显式降级日志「[embed] 降级：<url> 不可达…恢复后自动回切」；embed_status() 三态（板端/本机/不可用）；/api/status 新字段 embed_backend（懒加载读板端插件，失败不炸状态接口）。
- 锚 5 条：env 覆盖/默认值/无硬编码 11434/失败计数与状态三态/连续失败≥3。
- 定向测试 doc_ingest 33 passed。PC 嵌入 env 翻转（XIAOJU3_OLLAMA_URL→板端）等板端 Ollama /api/version（秘书负责）。

## 2026-11-17 批166 收口（知识库嵌入切板端，env 翻转+真值验证）
- 板端 Ollama 0.40.16（Docker --restart unless-stopped，模型 274MB 落 /home/orangepi/xj3-ollama-models）由秘书部署；PC→板 11434 跨机可达。
- 两侧 .env 加 XIAOJU3_OLLAMA_URL=http://198.18.31.0:11434（均 .bak-20261117-embedurl）。
- 真值验证：doc_ingest._ollama_embed_batch 打板端实拿 768 维向量（前3值实抓），embed_status=板端/fail=0。
- 诚实限定（秘书要求）：与 PC 侧历史向量「逐值一致」未验证（验证时 PC Ollama down）——同模型同维度、检索可用，但旧索引如出现维度不符会按现有纪律跳过待重嵌。
- 生产仍按约 down（等老板打完方舟说一声拉起），env 于下次启动生效。

## 2026-11-17 批170（v2.5.3.28：嵌入健康度上产 + 隔离锚补齐）
- 内容：embed_backend 健康度（批166附页2）进生产包；conftest TEST_ISOLATION 补 XIAOJU3_OLLAMA_URL 黑洞映射（防漂移主锚逮住，批166 env 翻转的欠账）；/api/status 契约锚补 embed_backend 字段。
- 升版 2.5.3.27→2.5.3.28（第四位补丁规）。全仓 4177 passed / 0 failed 后打包。

## 2026-11-17 批170 上产终验 + 真根因
- v2.5.3.28 上产：install_gate [PASS] 全机唯一，/api/status=2.5.3.28，3 进程健康。
- 首验抓到真根因：embed_backend 报「未知：doc_ingest_status 无 embed_status 属性」——生产 agent_state/plugins/doc_ingest.py 是运行时目录旧件（21591B），安装器不覆盖 runtime 目录，插件文件根本不随包分发（dist 内无 doc_ingest.py 实锚）。
- 热修：仓库版（23664B，含 embed_status）备份后拷入生产，重启后 /api/status 实抓 EMBED_BACKEND={state:板端, url:http://198.18.31.0:11434, model:nomic-embed-text, consecutive_fail:0}。
- 挂账（下批打包窗口）：xiaoju3.iss/spec 把 agent_state/plugins 仓库托管插件纳入分发（覆盖安装即刷新），防此类「源码有、包里无」三度复发；注意保留用户自改插件的处理策略。
- 全仓 4177 passed / 0 failed；push 实抓 14a812b..42d7fa9 main -> main。

## 2026-11-17 批170 续（last_ok_ts 可见性：真嵌入已通，字段露出需随下包）
- 生产真实链验证：摄取 smoke.md 入库 ✓（1 块）→ 检索命中带「语义」标签 ✓——语义检索成立=生产进程真实经板端 Ollama 生成了向量，嵌入链路全通。
- 新坑：embed_status 的 last_ok_ts 仍 null——dashboard 是 PYZ 内嵌，根目录热修拷贝不生效；状态读取走文件兜底实例（重新 exec），活实例的健康度露出必须随包。已在源码修为「优先读 plugin_loader 活实例，无则回退文件」（219 passed），进 2.5.3.29。
- 教训：PYZ 内嵌模块的根目录散件热修无效（与 bs4 同类坑），上产验证必须打生产端点而非看根目录文件。
- 插件分发窟窿（批170 挂账）与 secretaries 要求的 plugins.local 策略一并进 2.5.3.29。

## 2026-11-17 批170续2（脑暴切板端 3b：地址独立 env + UI 慢思考文案，随 2.5.3.29）
- brainstorm.py 加 XIAOJU3_BRAINSTORM_URL env（发散地址独立指板端，缺省回退 brain.LOCAL_URL——主脑档不被连带搬家）；锚 2 条（env 覆盖打板端地址/缺省回退本机）。
- console.js 脑暴生成提示文案改「本地慢思考中，约 1~2 分钟（板端发散，零云端消耗）」（秘书实测 3b 热态 66s/冷态 151s，必须预告防误判卡死）。
- 生产 env 待翻转：BRAINSTORM_MODEL=qwen2.5:3b + XIAOJU3_BRAINSTORM_URL=http://198.18.31.0:11434——需 2.5.3.29 打包窗口（brainstorm.py 在 PYZ），窗口到即收：预热一次→生产端点两轮（端到端耗时+条数≥5+全对题+完整原文）。

## 2026-11-17 批170续3（2.5.3.29 攒批件实现：插件随包分发 + plugins.local 覆盖策略）
- xiaoju3.iss [Files] 增两条：agent_state\plugins\*.py 与 qq_lifemate 包随包分发（ignoreversion 覆盖刷新）；插件数据目录（doc_ingest/knowledge.db 等）不在通配范围，运行时数据永不被安装器触碰。
- plugin_loader.scan() 改双目录汇聚：base(plugins/) 先扫、plugins.local/ 后扫=同名 local 优先（用户自改永不被覆盖安装吞掉），local 独有插件同样收录；新增 _local_dir()。
- 锚：tests/test_plugin_local_override.py（同名 local 胜出/local 独有收录，tmp 隔离零生产依赖）。61 passed（含 doc_ingest/compute_pool 回归）。
- 负向自查：第一版 local 先扫被 base 后写覆盖——锚当场打脸，改序修复（锚防假绿又立功）。
（批170续3补）设计意图明确化：plugins\ 下的仓库插件是「随包分发、覆盖安装即刷新」——自改请放 plugins.local\（同名优先、永不吞改），随包 README.txt 提示用户（iss 已加分发条目）。

## 2026-11-17 批171（v2.5.3.29 上产：攒批五件一次干净打，老板放行）
- 内容：①脑暴接板端 3b（XIAOJU3_BRAINSTORM_URL 独立 env+慢思考 UI 文案）；②embed_backend 读活实例+source 三态标签；③插件随包分发（iss 两条+plugins.local README）；④plugins.local 覆盖策略（loader 双目录汇聚 local 优先）；⑤生产 env 翻转 BRAINSTORM_MODEL=qwen2.5:3b + XIAOJU3_BRAINSTORM_URL=板端。
- 升版 2.5.3.28→2.5.3.29（第四位补丁规）。验收清单（秘书列死六条）随部署逐条实抓。
（批171生产验证补丁，内容直替 2.5.3.29——批141 先例）生产脑暴切板端 3b 实测：预热 8 条 81.8s 过，但正式轮 502 实锚=generate 默认 timeout=90s < 板端 A55 单轮 66~151s。修：timeout 90→300。锚无变化（26 passed）。

- 批171 生产实锚追加：RUN2 3b 真串粘连形态（多条以 {"…"},{"…" 连一行）——解析器预处理展开 + _strip_item 剥花括号；锚用生产端点真串断言独立条目零括号（ff6a5b9）。
- 批171 生产验证补丁：brainstorm timeout 90→300（板端 A55 单轮 66~151s，90s 线让慢轮次必炸 502——生产 502 实锚后放宽，177a1ed）。
- 生产 env 终态：BRAINSTORM_MODEL=qwen2.5:3b、XIAOJU3_BRAINSTORM_URL=http://198.18.31.0:11434/api/chat（注意：必须带 /api/chat 全端点——brain.LOCAL_URL 语义即全端点，裸主机地址会 POST 到根路径炸 JSON 解析，502「Extra data」实锚）。
- 内容直替三次（同版 2.5.3.29，批141 先例）：177a1ed 超时、ff6a5b9 粘连解析；插件随包分发首次实战即生效（DOC_INGEST_REFRESH=True SHA 一致实抓）。
- 终验：install_gate [PASS]、/api/status=2.5.3.29、3 进程、embed_backend.source=运行态+last_ok_ts 实值（15:43:54 语义检索真实嵌入）、plugins.local/README 随包落地、doc_ingest.py SHA=仓库版。生产脑暴端点两轮终验：RUN1 5 条（省电主题）/RUN2 9 条（宠物主题），全部独立成条零括号残片、全部对题、条数≥5 达标；端到端 103.8s/131.7s。全仓 4185 passed / 0 failed。push 至 8a465c2。

## 2026-11-18 批170续4（内容直替：慢思考文案上产 + 状态巡检）
- console.js「本地慢思考中，约 1~3 分钟」随 2.5.3.29 内容直替上产（包级指纹 54dbc70，install_gate rc=0）。实锚：生产实际服务的 _internal\console.js（603406B）含新文案 True；根目录 console.js（505511B）是旧手工拷贝残留、非服务份（记入待清理观察项，勿误判）。
- 状态巡检：生产 2.5.3.29 三进程健康；embed_backend source=运行态、last_ok_ts=2026-11-18T21:49:35（真实语义检索触发，非兜底假值）；板端哨兵进程当日有重启（warmup 5/60 重计，心跳按批165修正持续流动，约 1 小时后满窗出 label）。
- 老板令遵办记录：夜间/后台任务提前报备规矩已收到并执行（本批直替为日间操作、中断约 2 分钟）。

## 2026-11-18 批170续5（记忆库接管方案，只出方案不写码）
- 产出：交付中心/汇报资料/批170续5_记忆库接管方案_20261118.md。
- 关键查证：hindsight-api 1.2.1 PyPI 轮子为 py3-none-any 纯 Python（aarch64 可装）；生产 venv config.py L153 实锚支持 HINDSIGHT_API_DATABASE_URL 外部数据库。PC 组件体积实抓（pg0 145.7MB/models 399.2MB/venv 1936MB 不搬）。
- 方案要点：板端 Docker postgres + 纯 py 轮子 + bge 模型拷贝 ≈0.6~0.9GB 内存（板余 3.1GB 可容，做成按需启停）；数据走每日 pg_dump 管线导入；回滚=一条 stop 命令，PC 零影响；三批合计 2.5~3 天，步骤② aarch64 依赖为唯一中风险点。
（批170续5 方案修订，秘书实锚前置条件后由套餐修订文档）记忆库接管路线改 Docker Python 3.11 容器：hindsight-api 要求 Python≥3.11 而板子系统 3.8.10（哨兵占用不可动）——「板端 pip 直装」作废，改容器内装（依赖 cp311 aarch64 轮子秘书实查齐备）；风险表同步改「已核、需实装验证」。批①（板端数据库+导备份）归秘书执行中。
（批170续5 方案同步）板端数据库镜像改 pgvector/pgvector:pg16（备份含 vector/pg_trgm/btree_gin 三扩展，普通镜像恢复必失败——秘书批①实锚）；批①验收口径=25 表齐+memory_units 342 条+抽 20 条检索比对。方案文档已同步。
（批170续5 批①结果同步）板端记忆库副本验收通过：pgvector/pg18 容器，逐表对数全一致（memory_units 1184/documents 1145/chunks 1113/entities 524/banks 2/25 表/库版本号一致），1184 条全带 512 维向量、板端近邻检索跑通；容器改按需启动（80MB 占用）。三坑入方案风险表（pgvector 镜像/跨大版本硬限制/18 版挂载布局）。方案文档已同步（套餐）。

## 2026-11-19 白班开工巡检（批170续5 后状态核验）
- 生产 2.5.3.29 三进程健康；embed_backend 重启后 null → 真实检索触发 last_ok_ts=2026-11-19T10:23:51（source=运行态活实例）——「重启后 null 待真实调用」行为符合设计、已复验。
- 板端哨兵在线（stale 58s），warmup 50/60，满窗约 10 分钟后出首个 label（另报）。
- 待老板点头清理项：生产根目录 console.js（505511B 旧手工拷贝，非服务份）与 _internal\\_internal\\console.js（嵌套残留 505511B）——实际服务份是 _internal\\console.js（603406B 含新文案），两者删除不影响运行；另有 _internal.bak-20261104-v2rollback 按批142 判定保留不动。

## 2026-11-19 批171续（哨兵满窗必崩 bug 根治）
- 白班巡检发现（journal 实锚）：板端哨兵每 ~66 分钟崩溃重启 46 次——满 60 分钟首次推理必炸 ValueError (6,60)-(6,) 广播错，label 自批163 上线以来从未产出、sense_state 永远 warming、窗口每小时清零。
- 根因：板端 infer 归一化 (6,60) 矩阵减 (6,) 向量按最后一维对齐（60≠6 必炸）——板上 numpy 复现实锚（2D (6,1) 广播通过）。修复=mu/sd 显式 reshape(-1,1)（备份 .bak-20261119-normfix），sudo 重启生效。
- 修复后哨兵 active（11:00 重计预热），满窗首推理验证挂后台延迟任务（约 12:15 收 label/probs 证据）。
- 教训：批163 夜班部署的推理代码从未走通过一次满窗——「部署成功」不等于「推理成功」，满窗路径今天才第一次真正执行。
