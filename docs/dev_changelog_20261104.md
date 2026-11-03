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
