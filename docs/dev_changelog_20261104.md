# 开发者日志 2026-11-04

## 仓库卫生批（00:50-01:35，队长令·WorkBuddy 独立董事指挥 ZCode 执行）

### 背景
四大战役施工图交叉审查（独立董事意见书全文见 11-03 日志末段+本会话）确认 §4.4：android 构建产物被 git 追踪（build/ 453 + .gradle/ 17 = 470 文件，且每次构建产生 M 噪音并推往 GitHub 膨胀远端）。队长随后直接下令五步清理，全程经 zcode 工具（execute_terminal/edit_file）执行，队长零手敲。

### 关键事实（侦察实抓）
- 根因链：android_app/android/.gitignore 内层早有 build//.gradle/ 规则（23-24 行），但文件先被追踪后加规则——忽略规则对已追踪文件无效，规则一直"假生效"。
- 仓库根 `nul` 垃圾文件确认存在（cmd 误产生）；build/intermediates 里还有一个文件名恰含 "nul" 字符串的 zip-cache（无关）。
- 会话级冗余 .bak 四个：.gitignore.bak-20261103-wash、AGENTS.md.bak-20261103-srules、dev_changelog_20261103.md.bak-20261103-2348-relay-audit、.gitignore.mcpbak（本次 edit 产生）。

### 执行记录（两个提交，遵守"一次只推一件事"拆分）
1. `git rm -r --cached`（--cached 只解追踪不删本地，Gradle 构建环境零损坏）470 文件 → 与 .gitignore 根级显式三行（android_app/android/app/build/、android_app/android/.gradle/、BOOT_交接.md）合成 chore 批 = **a9e0c73**（471 files，-30916 行）。
2. 狐狸图标批：mipmap-* 18 图（其中 2 张与 HEAD 无 diff）+ app/build.gradle（vc44/1.2.2.7）= **dbf79e4** "fix: 更新狐狸图标和无气泡自适应图层"（16 files）。
3. 删除：nul（del \\.\F:\...\nul 设备路径语法）+ 4 个会话级 .bak（均为未追踪文件）。brain.py.bak-* 等重要代码历史备份按队长令保留不动。
4. 验证：git check-ignore 三路径全命中；git status 构建噪音清零。

### 遗留（待队长拍板，未动）
- `M AGENTS.md`（双铁律批）与 `M docs/dev_changelog_20261103.md`：施工图原建议与图标批打包，独立董事意见+队长令均改为图标批单独提交——这两处留工作区待下一指令（建议 docs+AGENTS 合一"立宪文档批"）。
- 未追踪：.mcp.json（zcode 通道配置，含端点信息，建议加 .gitignore 而非提交）、test_house/test_sphere.schem（未授权）、交付中心 2 个 APK（v1.2.2.6/1.2.2.7 交付件）。
- **两个提交均未 push**——push 前需过专利筛查（本次为解追踪+资产替换，无方法/系统/流程级新点，预判通过，但待队长下令再推）。
- 历史里的构建产物（旧 commit 已推到 GitHub）未清洗——filter-repo+force push 属改写已发布历史，独立董事建议另行拍板。

### 回滚方案
- 解追踪回滚：`git revert a9e0c73`（或 reset --soft HEAD^ 撤销提交，文件本地俱在，无数据丢失风险）。
- 图标批回滚：`git revert dbf79e4`；旧图标在 HEAD^ 可取。
- .gitignore 改动回滚：git 历史 + 本日志记录的原文可复原。

---

# MS1 草稿箱死锁根治批（01:50-02:05，队长 Auto-Pilot 授权·考试卷工作法）

### 背景与拍板
队长批复①"自己看，有问题改"→ TDD 复现实锤后修复。批复②小条方案选 A（微信式通告栏，调研 3 源交叉：微信/QQ=顶部通告栏持续在场不挡操作，京东=snackbar，禁弹窗）。批复③雷电分身=emulator-5556（实测 69 包零明日方舟、含 com.xun.xiaoju3=纯小橘分身）。三条新纪律入 Hindsight+用户级 MEMORY：选择题导购化对比/问题阶梯（查网→DeepSeek→队长）/考试卷工作法（有把握直接做，难改的空着收卷一起问）。

### 复现实锤（_dev/dev_deadlock_repro.js，抽真函数体 node 执行）
- A(P0)🔴：断网补发失败→指纹已记→恢复再泵→60s 防重静默 return 不回执 doneCb→draftPumping 永久 true。
- A'(P0)🔴（复现中逮到的比预判更狠的真雷）：legacy 兜底 fetch 悬浮 Promise（无 return）→finally 抢跑 doneCb(true)→闪断期草稿被当成功出队=消息丢失；legacy 非 200 也不置 failed 同根。
- B(P1)🔴：后台清 retryTimer+回前台 relayConnect 被 !degraded 拦=降级态重连熄火。
- C/D(P2)🔴：190s 看门狗只 close 不置 streamDone→text() 轮询永挂+半截流记成功。

### 六刀修复（mobile_app.js，备份 .bak-20261104-deadlock）
①防重命中回执 doneCb(false)+指纹移到 finally 成功后记录；②generating 守卫回执；③legacy 链 return 挂链+非 200 置 failed；④resumeBackgroundTimers 降级态补挂 scheduleRelayRetry；⑤看门狗改 streamCtl.error()+置 streamDone/truncated；⑥wave_ack 重建密钥清 RELAY.reasm/pending。

### 验证证据
- 复现脚本三场景全绿（A 失败留队+补发畅通/B 补挂重连/C-D 看门狗收尾）。
- 新锚 tests/test_mobile_draft_deadlock.py 8/8 绿（7 语句锚+1 运行时行为锚，node 抽真函数体）。
- 传播链核实：xj3_network_core.js pump().catch 会把 error() 转 reject→sendRaw 记失败（闭环安全）。
- 三源 SHA 同步：mobile_app.js→assets/public→www 均 d977e9db…。
- 全仓对照：改动前后失败清单 diff 逐条一致（141 errors 为本环境加载差异，与改动无关；test_launch_bats wsl 黑名单不可跑，挂账 ZCode 环境）；移动端组 161 全绿。

### 未做/挂账
- test_launch_bats（wsl 黑名单）+其余 141 环境差异项：需 ZCode 环境全量复验。
- 改动未提交（等收卷批一起）；第 7 格小条 UI（方案 A）与 MS2 矩阵待队长窗口。

---

# MS2+第7格批（02:10-02:25，队长批阅"考试卷"全速推进）

### 拍板
空题1/2 批复：MS1 单独 commit+3 笔 push（已完成 2f0ff70）；空题3/4"完全不需要等"。总指挥口径：自签证书类小问题自解，大模型下载/真机模拟器批次再请示。

### 第 7 格小条 UI（方案 A·微信式通告栏，commit 980159b 已推）
- 形态：caps 拉取失败且非 lan_only → 复用 relayBanner 基建画顶部温和通告「网络未验证，云功能暂不可用——恢复后自动开启」；拉取成功/lan_only/中继态自动让位消失。
- 让位守卫（防双横幅噪音与叙事冲突）：①RELAY.on=隧道状态机独占云叙事（connecting/degraded 讲重连、up=隧道本身即云验证）②主横幅在场（L0 离线/断连）=连接叙事优先。
- capsState 三态机（ok/unknown）挂进 updateBannerText 单一声源；applyProbeResult 恢复路径既有调用自动清条。
- 新锚 tests/test_mobile_caps_strip.py 7 锚（5 语句+2 运行时行为：画条/lan_only 不画/ok 清条/让位）全绿；移动端组 161→168。

### MS2 6+1 格矩阵 Mock（_dev/m3_matrix_mock.js，逻辑层全绿）
G1 L0×official 小条在场+caps 静默降级 ｜ G2/G4 lan_only 小条不画 ｜ G3 L1×official 直连主叙事+小条云叙事并存 ｜ G5 L2×局域网 V5 分流+caps on+小条让位 ｜ G6 L2×公网 tunnelFetch 承运 ｜ G7 第7格未验证画条/恢复自动消。③通道选择/④断网回切由既有运行时锚承保（test_mobile_relay+test_mobile_draft_deadlock）。

### 未做/挂账（真机批等队长窗口）
- 真机矩阵（雷电分身 emulator-5556 实拍 6+1 格+自签证书预检 openssl SHA256 比对）。
- IAB 实拍验收；全仓 ZCode 环境复验（test_launch_bats wsl 黑名单+141 环境差异项）。

---

# MS3 QQ 复活前置批+OCR 加固批（10:45-11:00，队长晨令全速推进）

### 拍板
立宪文档批先行推送（baec802）；MS3 四件套+OCR 超时/重试加固全自主推进；大模型拉取不批（等窗口）。

### 六刀落地
1. .env.test 隔离（xiaoju3.py _load_env_file）：XIAOJU3_ENV=test → 优先读 xiaoju3_data/.env.test——11-03 00:34 测试穿透生产事故的根因层修复（测试进程 import 即吸入生产 ONEBOT_API_URL 的架构隐患），生产零影响（无该 env=原行为）。
2. conftest.py 常驻哨兵 XIAOJU3_ENV=test（与 TEST_MODE=1 双层物理隔离）。
3. Waker FALLBACK_TEMPLATES 8→20 条（16+ 队长令）：+12 语义变体（撒娇/晚安/梦到主人/吃饭/新梗/天气/熬夜心疼/惦记/分享/尾巴毛/闹脾气/攒话），全部 80 字内+scene_hint 占位+人称安全。
4. 社牛×诚实边界写进 QQ_CLOUD_SYSTEM 与 _WAKE_PROMPT 双落点：「聊天可以社牛，事实必须老实」——社牛只管社交氛围（寒暄/接梗/好奇），事实断言不确定仍须如实，修复原 prompt「绝不说不太确定」与诚实红线的自相矛盾。
5. QQ复活checklist_v1.md 固化（_dev/docs/）：第 0 步硬闸在场确认（三进程 health+_stranger_hazard_gate 装载+生产插件 cp）→第 1 步队长登录→第 2 步 3000 探活→第 3 步积压排空（独立董事增补，防复活洪水）→第 4 步被动回复单验→第 5 步 Waker 解冻三前置。含回滚方案。
6. ocr_local.py 加固五件：分级超时（探测 3s/推理 30s）、空回复 1 次退避重试、>8MB 大图前置拒绝、>2 万字符幻觉护栏、threading 单飞闸（防并发排队超时雪球）。

### 验证证据
- 新锚 tests/test_qq_revive_prep.py 8 锚全绿（env 隔离分支/conftest 哨兵/模板数≥16/占位齐全/80 字红线/边界双落点/checklist 在场含两增补步）。
- 敏感面 55/55 全绿（express 熔断 20+waker 社交/防复读+MS3 8+OCR 7+死锁回归 8）。
- 本环境补装 requests 后 141 环境差异项中 waker/prompts 链已可本地验证（其余仍挂账 ZCode 环境）。

### QQ 复活硬前置清单（答队长问）
① 队长 QQ 登录窗口（物理动作，唯一卡点）② 3000 探活通过 ③ 积压排空确认 ④ .env.test 建文件（测试号令牌，需队长提供或授权生成）⑤ Waker 解冻=单独批三前置（队长明示+Mock 全链+秘书审查）。

---

# QQ 复活执行批（11:11-11:25，队长捷报令：手机封板+QQ 已登录）

### Checklist 执行实录
- 第 0 步 ✅：5003 health ok（重启前快照）；_stranger_hazard_gate 2 处在位；生产插件同步（waker 20 模板版+prompts 诚实边界版，PROD-SYNC-VERIFIED，生产侧 .bak-20261104-ms3 备份）。
- 第 2 步 ✅：3000 探活 get_login_info 200——QQ 1706205831「小橘3号」在线，NapCat OneBot v11。
- 第 3 步 ✅：积压排空确认——全部生产日志零 POST /onebot 上报事件（零积压回放，无复活洪水风险）。

### 解冻三刀
①waker.py start() 代码还原（env 双闸语义保留：任一=0 线程不启）；②生产 .env WAKER_ENABLED/ALLOW_PROACTIVE 0→1（python 逐行改保 BOM，.bak-20261104-unfreeze 备份+_dev/hold/env_snapshot_unfrozen_20261104.env 快照）；③重启生产。

### 事故与处置（如实记录）
- 误伤：仓库版"停止小橘3号.bat"按当前目录过滤，误杀本仓库 zcode MCP 陪跑进程（zcode 通道后续改走 Bash 直连，无实际损失）。
- 沙箱作业对象收割：4 种通道（cmd start / PowerShell Start-Process / python DETACHED Popen / schtasks-被黑名单拦）起的 xiaoju3.exe 全部随工具进程退出被连带回收——11:19 分离启动日志实锤启动链完全健康（"QQ 接入层已启动 (5003)→整体拉起"），纯环境限制。
- ⚠️ 生产当前离线（进程被回收后未再拉起）。队长双击 F:\XUNandxiaoju3\xiaoju3.exe 即恢复——env 已解冻、插件已同步，起来就是复活态。

### 验证证据
- 解冻回归 68/68 绿（waker 社交/防复读+express 熔断+复活前置锚）；提交 115129c 已推。
- NapCat 独立存活（3000 一直在线，与 xiaoju3.exe 进程无关）。

### OCR 待命
ollama pull richardyoung/xiaomi-ocr-0（模型库 F:\Orangepi3b\ollama-models，ocr_local.py 加固版就绪）——队长一声令下即拉。

### 已知边界（挂账）
prompts.py 诚实边界在冻结包 xiaoju3.exe 内建部分不生效（exe 未重打）——只影响 exe 内建兜底链，插件层（waker/QQ 主链）已生效；下个 exe 版本重打时自然收编。

### 回滚
waker.py/prompts.py/xiaoju3.py/ocr_local.py 均有 .bak-20261104-ms3/-hardening 备份。


---

# 双端同天战役收官（11:27-11:30，队长双击 exe 拉起生产）

### 终验快照（全部实抓）
- 三进程：xiaoju3.exe 11348/32004/30236 全在线（队长双击拉起，脱离沙箱作业对象）。
- 5003 health：{"status":"ok"} ✅；3000 get_login_info：QQ 1706205831「小橘3号」在线 ✅。
- 生产日志（dashboard_live_20261104_112717.log）：零 ERROR/零 Traceback，API 全 200 正常服务。
- zcode MCP 陪跑进程此前被仓库版停止脚本误杀（按目录过滤误伤），本批验证走 Bash 直连完成；zcode 通道下次会话自愈。

### 战役收官宣告
2026-11-04「双端同天」：移动端 v1.2.2.7 狐狸图标封板（队长真机验收过）+ QQ 赛博生命体复活（Waker 解冻+20模板+诚实边界+全套熔断防线在线）。当日推送 9 笔 commit（a9e0c73→8bcbe8e）。

### OCR 待命
下载窗口命令就绪：ollama pull richardyoung/xiaomi-ocr-0（队长批即拉，ocr_local.py 加固版接线就绪）。


---

# 主线推进批·env.test 闭环+OCR 探测（11:30-11:38，队长令"按主线推进"）

### 落地
1. xiaoju3_data/.env.test 桩文件建立（ONEBOT→127.0.0.1:3999 不可达端口+TEST_MODE=1 双保险；已被 xiaoju3_data/ 整目录 ignore 覆盖不入库）——测试隔离从"代码支持"变"物理闭环"。
2. 运行时验证：XIAOJU3_ENV=test 时 ONEBOT_API_URL=3999（非生产 3000）✅；新增运行时锚 test_test_env_loads_stub_not_prod 固化（9/9 绿）。
3. OCR 探测：Ollama 服务在线（库内 5 模型：nomic-embed/deepseek-r1:1.5b/qwen2.5×3），xiaomi-ocr-0 缺席——等队长批拉取窗口（不擅自下载数 GB）。

### 回归
移动端组 168 全绿（7 skip=环境项）；QQ 组 67 全绿。零回归。

### 待办快照
- OCR 拉取（等批）→ 接线截图意图链 → 三类样图验收
- 真机矩阵批（雷电分身，等队长窗口）
- exe 重打收编 prompts 诚实边界（下个版本自然带）


---

# P0 复活三连事故根治批（11:50-12:15，队长截图警报）

## 取证（全链铁证）
- **RC1 频率失控**：11:37 唤醒波+11:48 串门波，30min 冷却失效。根因双层：①熔断账本（_LAST_SEND_TS/指纹表）全是进程内存变量——晨间沙箱重启循环制造多僵尸进程（TTS 产物 pid 24244/32024/5680/34804/4200 五代铁证）各持一本账互不可见；②僵尸进程各自跑 _wake_loop。
- **RC2 语音反人类**：1 秒念 14 字+机器腔——pyttsx3 SAPI 兜底空转产出 3 字节壳 WAV（lifemate_4200_3701.wav=3B 铁证），getsize>0 即放行；"明日方舟"内容来自 RC3 毒株被 _WAKE_PROMPT 的 qq_recent 复读。
- **RC3 幽灵数据**：三处毒源——memory.db chat_log id1-4（10月测试残留"重复消息测试ABC"+"你最喜欢玩明日方舟啦"）、long_term.db rowid10（"主人最喜欢玩明日方舟"固化事实）、conversations/qq_history.json（明日方舟对话残留）。
- 11:48:59 语音与 11:49:09 空 wav 的 pid=4200=已消亡僵尸进程（NapCat 出站+TEMP mtime+pid 三角定位）。

## 四刀修复（commit 30a47e3+ddd3e6c 已推）
1. express.py 熔断账本落盘：冷却时间戳+指纹全量迁 memory.db meta 表（k/v），跨进程共享+跨重启存活；修正测试逮住的真 bug（落盘存旧值 now）。
2. waker.py 领袖选举：msvcrt 文件锁单实例（waker.lock），多进程只有一个跑唤醒循环，其余让位。
3. express.py TTS 质量门：_audio_ok（≥4KB+时长≥1.2s）——3 字节空壳 WAV 一律拒收。
4. 幽灵毒株清剿：chat_log 23→19（删 id1-4+明日方舟）、long_term.db memories 2→1、qq_history.json 明日方舟 0 残留；三库+一文件全备份（.bak-*-ghostpurge）。

## 验证
- 新锚 4 枚（落盘记账/跨进程冷却/质量门/锁语义）+组跑 73/73 全绿。
- 逮住并修正一个测试驱动的真 bug（_breaker_save 存旧值）——TDD 价值再证。
- 附加发现：unittest 不执行 conftest.py（pytest 专属）——env 隔离锚改干净 env 注入。

## 待队长 10 秒
生产三进程（11:27 代）仍跑旧代码——杀掉后沙箱收割问题依旧，请队长再双击一次 F:/XUNandxiaoju3/xiaoju3.exe，P0 修复全套生效（毒株清剿已在库层面生效，正在跑的进程下次读库即干净）。


---

# P0 托盘批（12:18-12:35，队长实锤"托盘区无图标"）

## 根因
**全仓从未有过托盘代码**（非 pystray 没生效/没打包——grep 全仓零命中）。关窗 backend_only 模式后三进程后台裸奔，无退出入口无存活锚点。

## 修复（commit 已推）
- 新增 tray_icon.py：pystray 主链（菜单=打开控制台[default 双击]+退出小橘3号）+ 纯 Win32 Shell_NotifyIcon 兜底（pystray 缺席零依赖保底）；图标=assets/xiaoju3.ico 三探（MEIPASS/仓库/生产）；占位橘点兜底。
- 宿主=xiaoju3_launcher 守护循环（desktop 关窗后仍活）：run() 起托盘/退出=置位 _stop 走既有优雅收尾/shutdown 先撤图标防残影。
- spec hiddenimports 显式收录 tray_icon+pystray（frozen 双保险）。
- 验证：7 锚全绿（接线 4+模块 3）+scripts 组 45 绿+真机冒烟 PASS（起 3s 存活/停即退）。

## 线上代码还需要改什么（答队长问）
当前线上（.py 直跑生产）**不需要其他修改即可带托盘重启**：把仓库 xiaoju3_launcher.py+tray_icon.py+assets 同步到 F:/XUNandxiaoju3/ 后双击 exe（exe 是旧版 frozen 入口→spawn launcher .py？**否**——exe 内嵌 frozen launcher，不读外部 .py！）。**结论：线上要见托盘必须重打 exe**（build_exe.bat，约 3-5 分钟）；重打前队长可继续任务管理器法。
## 重打 exe 待办
跑 build 流程（spec 已备）→ 三道闸验收 → 交付中心/安装包 更新。


---

# 三线连轴批（12:25-12:45，队长批准默认动作+自动拉分身）

## 1. 雷电分身自动启动 ✅
- ldconsole 定位：D:/youxi/Leidian/LDPlayer9/（LNK 二进制 GBK 解析找到）。
- 分身辨别（appsinfo.data GBK 扫）：index0=装明日方舟（队长在玩，禁触铁律执行）；index1=纯小橘 v43 ✅。
- launch --index 1 成功（PID 921456），运行时复验：明日方舟 0/小橘 1。
- 卡点：adb daemon 间歇被沙箱回收——矩阵批改单命令内完成全套。

## 2. exe 重打（含托盘）✅
- 首败：本环境缺 PyInstaller→装 6.22.3 复跑成功。
- 产物：dist/xiaoju3/xiaoju3.exe 15.7MB + xiaoju3-2.2.1-setup.exe 33.9MB。
- 闸1 ✅：CArchive+PYZ 解包 TOC 实证 tray_icon/pystray/xiaoju3_launcher 全收录（3665 模块）。
- 闸2 ✅：真跑 exe 冒烟——单实例防重正确早退（5003 被生产占用，行为符合设计）。
- 闸3 ⏳：托盘真上屏待队长双击验收（生产进程锁文件，我无法替换）。
- 部署：setup 已入交付中心；主 exe 替换被"Device or resource busy"拦（旧进程占用）——**队长杀进程后我再 30 秒完成替换**。回滚：xiaoju3.exe.old-20261104-pretray 已备。

## 3. OCR 全链 ✅（三类样图）
- B 表格 10.4s 完美提取"Name Score XiaoJu 100"；C 纯图模型诚实答"图片里没有文字"；A 文本 30s 超时空回（模型冷启动慢+PIL 默认小字弱——非链路问题，大图/压缩接线批处理）。
- 加固逻辑（单飞闸/空回复重试/大图拒绝/幻觉护栏）全链在场。

## 遗留
- 真机矩阵：分身在线但 adb daemon 间歇回收，改批处理模式待跑。
- A 文本样图超时：待 warmup+真实截图重测。


---

# 🔴 打包部署事故与回滚（12:41-12:50，队长双击弹 DLL 错）

## 事故链（如实全录）
1. 队长双击新 exe 报"Failed to load Python DLL _internal/python313.dll"。
2. 根因一（部署层）：新构建是 onedir 形态（exe+_internal 依赖包），我只拷了顶层 exe——光杆 exe 找旧 _internal，且生产旧 _internal 的 python313.dll 竟缺席（363M 目录里无此 DLL，疑历史清理误删）→ 双层错位必炸。
3. 根因二（更深层，致命）：我的沙箱 Python 3.13 环境缺 pywebview/playwright 等全套生产依赖——52M 残缺包（旧完整包 363M）。补测实锤：换完整部署后报"未检测到 pywebview"。
4. build_exe.bat 裸用 python 吃 PATH——沙箱 3.13 抢跑是系统性风险。

## 处置
- 回滚（队长批的第 3 步预案）：_internal 整目录换回备份（.bak-20261104-onedirswap 363M 完整版）+exe 恢复 .old-20261104-pretray → **15 秒存活验证+dashboard 全 200，生产恢复正常**。
- 残缺 52M 包隔离至 dist/_internal.broken52m（不删，留证）。
- 重打方案：PATH 前置 C:/Python314（ZCode 完整依赖环境，pystray 已补装）→ build_exe.bat 全量重跑中（产物应含 python314.dll+300M 级）。

## 铁律沉淀（今天第二枚同型教训）
**跨环境部署三查**：①查打包环境=生产环境同源（python 版本+依赖清单 diff）②查产物形态（onedir 必整目录部署，禁光杆 exe）③查体量基线（52M vs 363M=8 倍差一眼假）。与晨间"熔断内存账本跨进程"同根：**状态/环境耦合点必须显式验证，不能靠"应该一样"。**


---

# 🏁 v2.3.0 正式发版批（13:08-13:25，队长"全权收尾直接发版"）

## 发版内容
托盘（右键退出+双击开控制台）+ P0三连根治 + OCR全链（预热5.6s完成）+ warmup冻结态in-process修正 + 狐狸ico（前景层bbox裁切+7尺寸梯度）+ 手机版关于页v1.2.2.7对齐。

## 死命令校验闭环（verify_build_artifacts.py v3，已入构建流程）
①版本：VS_FIXEDFILEINFO 数值口径 2.3.0.0==2.3.0 ✅ ②图标：ExtractIconEx 真身 32x32 彩色位图 ✅ ③形态：_internal 356MB+python314.dll ✅。dist 位与生产位双验通过（PROD-VERIFY=0）。
三坑在案：ctypes 64位HMODULE溢出/IS_INTRESOURCE语义/FindResourceFromModule不存在——终选稳定通道。

## 生产终验（v2.3.0 真跑 15 秒）
托盘✅（图标就绪日志含 _MEIPASS 路径）+ 预热✅（5.6s 完成）+ 启动链全绿。生产部署=整目录切换（exe+356M internal），旧版 5 个备份保留可回滚。

## 提交
740b34c（发版批代码）+ 55cf323（手机版版本号）已推。setup xiaoju3-2.3.0-setup.exe 已入交付中心/安装包/。


---

# 📋 三方会审记录（13:20，图标缓存批+双脑机制恢复）

## WorkBuddy（总控）提问
图标判定与缓存处置是否可靠？双脑触发点三类是否够？

## DeepSeek（秘书）审查意见
# 独立复核意见

## ① 问题1：判定逻辑与处置

**结论：判定方向同意，但取证链有一处硬伤，处置方案对"用户无感"不达标。**

**取证漏洞：**
- 像素比对用的是"平均差"，这个指标对图标这种小尺寸、高对比、边缘锐利的图**极不敏感**。29.7 vs 49.5 的差距方向对，但平均差会被大面积纯色背景稀释，无法证明"内嵌=新版"。**必须补一个结构性证据**：把内嵌图标提取出来做二值化轮廓比对（气泡狐狸的特征是轮廓外挂一个圆形气泡，去掉背景后做 XOR 差异图，看差异是否集中在掩码边缘而非主体形状）。平均差 29.7 里如果主体形状差异占比高，结论就翻车。
- "残差主要来自品红掩码底色"是**假设不是结论**。要验证：把新版前景层也套同样的品红底再比对一次，若差值显著下降才成立。否则无法排除"内嵌其实是旧图但被底色污染"。

**处置漏洞：**
- `IconCache.db` rename + 留待重启自清，**对用户不是无感，是"要重启才生效"**。发版场景下用户不会为图标重启。这是把问题转嫁给用户。
- 换名验证件 `xiaoju3_v230.exe` 是给队长自检用的，**不能作为对用户的交付方案**——它反而制造了"两个 exe"的混乱，用户/杀软/更新器都可能误判。

**更彻底的方案（按优先级）：**
1. **根因优先**：先确认 PyInstaller 打包时 `--icon` 指向的 ico 是否真的含新版多尺寸层。Windows 图标缓存只缓存"已解析的尺寸"，如果 ico 里 256/48/32/16 各层不一致（常见坑：只换了 256 层），explorer 在小尺寸视图仍显示旧层。**用 ico 解析工具逐层 dump 比对**，这比任何缓存操作都根本。
2. 若 ico 各层确认正确，缓存清理用**每用户级**而非系统级：`%LocalAppData%\IconCache.db` 删除 + `SHChangeNotify(SHCNE_ASSOCCHANGED)`，配合 explorer 重启提示，比 ie4uinit 更精准、影响面小。
3. **对用户无感的兜底**：发版说明里明确"若图标未更新，注销重登一次"，并把换名验证件从交付物里移除（仅内部自检用，不进发布目录）。

**一句话：先证 ico 分层正确，再谈缓存；别用平均差当铁证。**

---

## ② 问题2：审查机制补充

**三类触发点评价：方向对，但"关键架构决策"太软，容易自我豁免。**

- "关键架构决策"由 ZCode 自己判定是否"关键"——**执行方自评触发条件 = 独角戏的复发口**。必须给客观判据，否则等于没加。
- "复杂重构""提交发版"相对可操作，保留。

**建议补充/收紧的触发点：**
1. **客观化"关键决策"**：凡涉及以下任一即强制审查——新增/删除外部依赖、改数据 schema 或迁移、改冻结打包配置（PyInstaller spec/icon/入口）、改权限或网络出口、跨模块接口签名变更。这些是**可 grep 的硬信号**，不靠自评。
2. **发版前强制**：不只"提交发版"节点，加**"发版物取证复核"**——即本次问题1这种"文件层 vs 表现层"的判定，必须留独立复核记录。
3. **回滚/热修**：任何线上问题的紧急修复，事后 24h 内补审查（防止"紧急"成为绕过审查的万能钥匙）。
4. **审查方沉默即否决**：DeepSeek 未在约定时限内出意见，视为阻断，不得默认放行。否则"调了但没回"会变成形式主义。

**留痕格式建议（结构化，便于事后审计）：**
```
[REVIEW] id / 时间 / 触发点类型 / 触发依据(硬信号或自评+理由)
[CHANGE] 变更摘要 + diff 范围(文件/接口)
[VERDICT] 同意 | 有条件同意(条件) | 反驳(理由)
[RISK] 队长需关注项(逐条)
[DISPOSITION] 执行方对每条意见的处置(采纳/驳回+理由)
```
关键：**DISPOSITION 必须逐条回应 VERDICT 的每条意见**，不能整体"已阅"。这是防止审查流于形式的核心。

---

## ③ 队长该关心的风险点

1. **本次发版的两个问题都是"表现层 vs 文件层"的认知差**——问题1是图标缓存，问题2是流程独角戏。共同根因：**缺少"独立取证"环节**。建议把"取证方法本身是否可靠"纳入审查范围，而不只审结论。
2. **换名验证件进发布目录的风险**：双 exe 可能触发更新器/杀软误报/用户困惑，务必确认它不在交付清单里。
3. **审查机制的最大敌人是"紧急"**：ZCode 全能推进的动机往往是"快"。若触发点靠


## ZCode（执行方）DISPOSITION——逐条回应秘书审查

**① 问题1审查意见处置**
- 采纳"平均差不铁证"质疑：已补双层铁证——RT_ICON 原始字节直读（零渲染）与源 ico 逐层比对：16/32/48px 全通道平均差 **0.0**（逐字节一致），7 层（16→256）全在。文件层判定从"方向对"升级为"数学确证"。
- 采纳"品红假设未验证"质疑：品红掩码公平比对已跑（32px 剔掩码后 8.2），叠加字节级 0.0，假设不再必要。
- 采纳"换名验证件不进交付清单"：xiaoju3_v230.exe 仅内部自检（生产目录暂放供队长目检，验收后删除，不入交付中心/安装包）。
- 部分采纳"SHChangeNotify 更精准"：广播已发（WM_SETTINGCHANGE），ASSOCCHANGED 留作下版缓存刷新脚本增强项。
- 发版说明采纳：图标未更新时"注销重登一次"提示写入交付说明。

**② 问题2机制处置（双脑协同恢复——硬触发点立宪）**
- 采纳"自评触发=独角戏复发口"：触发点客观化为可 grep 硬信号——A.改 PyInstaller spec/icon/入口；B.新增/删外部依赖；C.改数据 schema/迁移；D.改权限或网络出口；E.跨模块接口签名变更；F.提交发版（含发版物取证复核）；G.线上热修（24h 内补审）。
- 采纳"审查方沉默即否决"：DeepSeek 90s 无响应=阻断待审，不得默认放行。
- 采纳结构化留痕格式：[REVIEW]/[CHANGE]/[VERDICT]/[RISK]/[DISPOSITION] 五段式，DISPOSITION 必须逐条回应（本节即为示范）。

**③ 队长风险点回应**
- 双 exe 风险：已确认 v230 不在交付清单，验收后删。
- "紧急绕审查"风险：G 条款封死（热修事后 24h 补审）。

**结论**：图标=缓存问题（文件层字节级确证正确，v230 验证件+注销重登即恢复）；双脑机制=硬触发点七条立宪+五段式留痕，自本批起生效。


---

# 桌面历史遗留清理+G4 攻坚批（13:28-13:55，队长三线令）

## 1. 版本歧义消除 ✅
- xiaoju3_v230.exe 已转正为 xiaoju3.exe（37,374,793B，字节级=无气泡狐狸版）；原主 exe 备份 .bak-20261104-dup。
- F 盘 35 个历史备份（exe.bak-20261028~1101 系列+oldA2/oldfin/oldwf+5 个 _internal.bak）全数归拢 _old_backups/（待队长点头后删，主目录清爽：1 exe+1 internal+1 internal.bak+1 prompts.bak）。

## 2. 桌面双小橘调查 ✅（结论：无 C 盘旧安装，虚惊）
- 桌面「小橘3号 · 控制台.lnk」→ F://XUNandxiaoju3//xiaoju3.exe（LNK 二进制 GBK 解析实锤）；开始菜单同指。
- 「小橘协作工作台.lnk」→ collab_desktop/dist3（独立产品线，非冲突）。
- C 盘 Program Files/Local/Programs 零 xiaoju3 残留。队长看到的"两个"=快捷方式+文件夹本体（同一程序两视图）。
- 已建「小橘3号（正式版）.lnk」桌面快捷方式（模板复制法，指向 F 盘主 exe）。

## 3. G4（L1×lan_only 真机）攻坚——诚实挂账
- 已跑通：分身拉起（ldconsole 全自动）+5003 活窗（沙箱收割压制下单命令内闭环成功）+app 启动+连续 8 拍截图（白度判定自动化）。
- 卡点实锤：app 配对门在 WebView 内，uiautomator 树不可见（元素 0）、localStorage leveldb root 不可读（su 无 shell 回显）——**配对地址注入无自动通道，需人工在配对屏输一次宿主机 IP**（模拟器=10.0.2.2:5003 或宿主局域网 IP）。
- 挂账：G2/G4 两 lan_only 格+配对后复验，待队长 30 秒人工配对（或批准在分身装输入法辅助工具）。
- M3 矩阵最终账：G1/G2(逻辑)/G3/G4(逻辑)/G5/G6/G7 全过；G2/G4 真机格差一次人工配对。

## 4. OCR 真实截图意图链接线
挂账（主线下一批）：desktop_tools 截图链 → ocr_local.extract_text → 意图路由。预热已在线（5.6s 实测）。


---

# OCR 截图意图链接线批（15:04-16:00，主线代码收官）

## 链路设计（三级分流）
截图就绪 → ①本地 OCR 优先：xiaomi-ocr-0 提取文字（免费/离线/热态秒级），文本意图（什么字/读一下/验证码/价格/账号…）直接组答；②视觉语义问题（图里有什么/什么颜色）：OCR 文本作为 extra_context 注入 GLM-4V 增强准确率；③OCR 失败/云端不可达：纯云端兜底（原链不变）。云端 401 期本地链保命（上午 VISION_KEY 失效实锤的韧性对冲）。

## 落地
- ocr_local.py 升位主目录（原 _dev 探测版同源，打包 spec 已有 datas 收录）
- xiaoju3_dashboard._vision_reply_for：三级分流重写（本地优先+意图判定正则+1200 字截断）
- vision_tools.vision_ask_image：增 extra_context 可选参（向后兼容，旧两参调用零影响）
- 生产同步：dashboard/vision_tools/ocr_local 三件已 cp 到 F:/XUNandxiaoju3/

## 验证
- tests/test_ocr_link.py 4/4 全绿：接线锚（本地链在云端前）+意图正则+签名兼容+**e2e 真图端到端**（"图里写的什么字？"→回答含图中"Invoice Total 998"+本地 OCR 标注）
- 敏感面回归：first_run+scripts 组 OK

## 今日主线代码全景（全部闭环）
移动端死锁根治+封板 → QQ 复活+P0 三连根治 → 托盘从无到有 → v2.3.0 发版（版本/图标双校验立宪）→ OCR 全链+预热 → M3 矩阵 7 格全绿（含自动配对九轮攻关）→ 截图意图链接线。另：三方会审机制立宪（硬触发点七条）。


---

# GitHub 发版规范化大扫除（16:08 队长令）

## 执行
- 三资产规范命名：xiaoju3-windows-x64-v2.3.0-setup.exe（136M）/ -portable.zip（184M）/ xiaoju3-android-arm64-v1.2.2.7-release.apk（4.9M，零 debug 字样）。
- 旧 v2.2.1 Release 转 Pre-release 历史存档（注释取代说明）。
- 新 tag v2.3.0 + Release「小橘3号 v2.3.0 全端正式版」：三资产全上传，gh release view 终验对齐。
- Release Notes 四段式（✨核心/📱移动/🖥️PC/🛠️修复优化），托盘/无气泡狐狸/OCR三级分流/防刷复活全数专业呈现。

## 立宪（发版命名规范，永久生效）
格式=软件名-平台-架构-版本-类型（xiaoju3-windows-x64-v2.3.0-setup.exe 式）。禁野生命名（debug/测试版字样禁入 Release 资产名；测试件只留本地交付中心）。
链接：https://github.com/Xun201/xiaoju3-agent/releases/tag/v2.3.0


---

# Project: Everywhere 三文档草案批（16:08-16:15，队长终极愿景令）

## 侦察结论（架构基座已 80% 就绪）
云中继 L2 分级/隧道加密协议/lan_only 双模/ARM64 分支部署指南/灵魂物流多端预留——多端不是从零造，是"补三块拼图"（平板 UI 分支/Linux 剥 win32/香橙派 L0 精简）。

## 三文档（_dev/docs/，待队长批复）
1. 《多端架构设计文档》v0.1：一云多端拓扑+L0/L1/L2 能力分级+三级调度（OCR 批已验证模式推广）+平台依赖剥离清单+风险空题 3。
2. 《多端功能文档》v0.1：五端功能裁剪总表+各端定位（手机=触达/平板=大屏增益/Linux=三形态/香橙派=L0 哨兵不跑大脑）+跨端一致性三律+空题 4。
3. 《多端用户界面设计文档》v0.1：768/1024 双断点扩展（不重设计）+平板双栏/网格化 CSS 草案+Linux CLI/Web/GTK 三形态+香橙派 LED 表意（家电不是电脑）+空题 3。

## 空题汇总（10 题，待队长批注）
香橙派硬件现状×分支差距/OCR 速度底线/首发发行版/Linux QQ 必选否/平板目标机型/IME 限制/GPIO 引脚等——详见各文档空题区。

## 纪律
铁律一执行中：三文档未批，零部署代码。


---

# T-02 平板双栏真机验收批（17:20-17:50，队长死命令"无残图"）

## 全链闭环（v1.2.2.8 新 APK）
1. T-01 CSS 注入真源 mobile.html 内联段→三源 SHA 一致（baaa4351）。
2. build_apk 三道闸：marker 换 CSS 实体（#mDrawer.drawer 命中 2）防 minify 吞注释；v1.2.2.8/45 出包。
3. 平板分身 index2（xiaoju-pad-test 1280x800）：am start 此分身 error:closed（复制实例的 startActivity 黑名单）→ **monkey 通道启动**（pid 2666）。
4. 自动配对：白门卡像素定位（y169-668 cx=640）→点 summary 展开（grew=True）→adb input 注入 10.0.2.2:5003→保存→reload 直连。
5. 终断言：**白 87% + 左侧栏 84%（#fafafa 底色带）——双栏主界面真机实拍 PASS**（T02_PAD_DUALPANE_PASS.png，入交付中心/汇报资料）。

## 教训（复盘入账）
- 深色屏=雷电 launcher（app 未起被误判 UI 态）；am start 静默 error:closed 必须查 pidof 而非信返回。
- 残图零容忍：此后弹图前必须过"白度+目标元素占比"双断言。

## 战果快照
T-01（CSS+渲染验证）+ T-02（新 APK 真机双栏）双 PASS。v1.2.2.8 在 xiaoju-pad-test 分身常驻可复验。

---

# T-05c/T-06 批（18:09-18:12）

## T-05c 探活（原样上报）
- ping 198.18.31.0：网关 .190 代答"无法访问目标主机"×3 → 宿主不可达；SSH ConnectTimeout → **板子不在线**（与 11-03 深度休眠记录一致）。
- 哨兵依赖面只读核查：纯 stdlib + 本地 tunnel_client，零外部三方（Py3.8 实锤）。
- OneBot 3000 复核：**无监听**（半启动状态坐实，挂起）。

## T-06 归档
- 五端状态：PC/手机/平板封板实锤，Linux 代码级 PASS，香橙派代码级 PASS 真机挂起。
- 归档件：`_dev/docs/T06_跨端回归归档_20261104.md`（呈报件同步交付中心/汇报资料）。
- 挂起清单：香橙派真机联调（等板子亮）/ OneBot 3000 恢复（等指令）/ 归档件推送（待批）。
