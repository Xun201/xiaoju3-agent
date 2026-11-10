# 批63 开发者日志（2026-11-10 00:0x–00:4x，zcode-包工头当值）

【真实发生时间】2026-11-10 00:04–00:40（补写于同夜，双时间戳合规：本文档
随批次工作实时写入，无补写时滞）

## 一、指令背景（队长原话摘要）
- 23:35 五项指令：①全量回归+极端边缘用例补齐+高强度单测；②history 自动
  备份链开发与测试；③彻底修复 F5 刷新无效（前端拦截 keydown + 快照恢复）；
  ④前端 UI 去 AI 味/去廉价感规则全面落地；⑤代码重构优化性能，「3 亿免费
  额度烧干」。
- 23:5x 增补：开启并行模式；workBoddy 旁观不抢活。
- 上游语境：批62（23:2x）已收 PC v2.5.3.11 上产、P0 访客历史泄露修复、APK
  v1.0.1.5 出包；22:52 生产 history_console.json 被误清 50 条（批62 自认）。

## 二、候选方案对比（重大项）

### F5 刷新（老板点名方案=前端拦截+快照恢复，已采纳）
- 备选 A：壳层开 AreBrowserAcceleratorKeysEnabled——需改 pywebview 调用侧
  debug 旗标（desktop_launcher debug=dev 专用），生产开 debug 副作用大
  （DevTools/右键菜单/状态栏全开）→ 弃。
- 备选 B：pywebview 版本升级面——大动作，违反「不重复造轮子/最小改动」→ 弃。
- 采纳：前端 capture 相位拦截（壳层 WebView2 不处理加速键，capture 事件
  照常到达页面）+ localStorage 快照 + 手动 reload + 有界重试恢复。
  **老板指定方案，且改动面最小。**

### history 备份链（缺省全自动内聚，机箱原则）
- 备选 A：落盘前整文件复制 .bak 每次写盘 → 50 条滚动高频写，磁盘噪音大 → 弃。
- 备选 B：仅依赖人工备份纪律（批62 已证明不可靠——事故根因）→ 弃。
- 采纳：触发式快照（非空旧内容才备/清空立即备/指纹去重/300s 节流/keep=10
  轮换/hard_delete 真删合规/失败静默不挡落盘/env 开关逃生门）。
- 参考先例：xiaoju3.py CLI 原子写（tmp+os.replace）与 hard_delete.py 红线。

## 三、最终拍板与执行记录

1. **F5 修复**（console.js 头部模块 + `getActiveTab` 桥扩展）：
   - 拦截面：F5(key='F5'/keyCode=116) + Ctrl/Cmd+R(key r/R/keyCode=82)，
     capture 相位，preventDefault 后快照再 reload。
   - 快照：`xj3_page_state_v1` = {tab, draft, scrollTop, ts}，TTL 10s
     （陈旧不恢复——冷启动保护）。
   - 恢复：DOMContentLoaded+load 双挂载只跑一次；草稿/标签页立即回归；
     滚动位置 40×100ms 有界重试（等 /api/history 异步渲染撑高容器）。
   - 根因实锤：pywebview `platforms/edgechromium.py:287`
     `settings.AreBrowserAcceleratorKeysEnabled = _state['debug']`
     ——生产非 debug 态壳层不处理加速键，前端也无监听。
   - 三源同步：console.js → android_app/.../public/console.js（SHA256
     前 12 位 6292722B2095 双侧一致）。**按终端版本号互不相关纪律，
     未动手机 versionName/Code——下次打 APK 时三道铁闸会自然带上**。
2. **备份链**：新模块 `history_backup.py`（~200 行，stdlib-only）+
   `brain.save_memory` / `xiaoju3.save_memory` 双通道接线（try-import
   静默，备份失败绝不阻断落盘）。
3. **UI 规则落地**（UI_Design_Rules.md 铁律机检面）：
   - index.html 8 处：xj3-modal-card 20×50 大阴影→8×24 双层+纸色
     #fffdf9；主 composer 三层叠影→两层+纸色；focus 蓝影降档；加速球
     4×14→2×8；v0-disk-menu 8×30→4×14+纸色；v0 composer 4×20→2×10+
     纸色；dock 菜单 12×40→6×20+纸色。
   - 保留（语义渐变白名单）：进度条三档渐变（队长答辩微调）、思考指示
     线呼吸光、骨架屏 shimmer——各自有测试锚锁定，不属廉价装饰。
   - 保留（队长验收过的色块化设计）：resizer 热区纯白（蓝线贴线契约）、
     大面积白区（sidebar_resize/test_think_live 锚在案）。
4. **测试**：新增 `tests/test_history_backup_chain.py`（23 条：触发条件
   异常/清空立即留底/指纹键序无关/节流/轮换真删/开关/畸形输入/相对路径/
   大体积 Unicode 往返/双通道接线/备份失败不挡落盘）、
   `tests/test_f5_refresh_fix.py`（11 条：静态锚+node 真跑行为链+
   localStorage 配额炸仍重载）、`tests/test_ui_design_rules_guard.py`
   （8 条：廉价阴影正则禁入/浮层纸色/composer 层数/渐变白名单锁定/
   蓝线契约不回退/UI 规则文件绑定）。

## 四、顺手根治的存量雷（缺陷纪律：看到 bug 就修）

1. **test_terminal_history tmp 残留锚**：备份链产生合法 .snap-*.json，
   旧锚 `listdir == [主文件]` 过窄 → 收窄为「除主文件与合法快照外零残留」
   （.tmp 半成品仍清零，原意保留）。
2. **test_brain LocationAskTests 潜伏假红（顺序依赖）**：setUpModule 的
   fake 包 `__path__=[]` 挡死 `from agent_state import identity_manager`
   ——单独跑必挂、全量跑靠随机序侥幸（别的模块先把真模块灌进
   sys.modules）。A/B stash 实锤：撤掉批63 全部改动照样红=存量雷。
   修法同 state_manager 先例：setUpClass 直载真 identity_manager，
   _sm_ctx 成对 patch。修后单跑 12 过/全文件 285 过。

## 五、重要发现（待队长/秘书拍板）

**备份链首日立功+暴露测试隔离窟窿**：00:23:38 备份链在真实
`agent_state/history_console.json` 被覆写前自动留底 7463B 快照，内容
实锤为测试数据（含 conftest 隔离层「127.0.0.1:1 连接失败」串、ts 与
测试运行时刻吻合）——**有测试链路在写真实生产历史文件**（违反隔离区
红线，与 test_brain 的 fake 注入意图相悖）。该快照同时证明：若无备份链，
此类覆写将再次无声丢生产数据。另案挂账，建议下批排查污染源测试文件。

## 六、回归基线

- 23:35 改动前全量：3704 passed / 4 failed（4 条全是批62 已挂账的环境
  假红：2×bash -n 不识 F 盘、2×安装器临时目录占用）。
- 受影响面定向（20 文件）：1087 passed / 2 failed → 2 条当场处置
  （1 锚收窄、1 存量假红根治）后全绿。
- 00:41 首轮全量：3745 passed / 5 failed——新增的「相对路径」用例在全量
  上下文被历史 chdir 泄漏污染（单独跑绿）→ 用例自管 cwd 根治。
- 00:5x 终验（`-k "not test_scripts"`，剔除 4 条已知环境假红所在文件）：
  **3707 passed / 16 skipped / 0 failed / exit 0**。基线→终验净增 41 条
  锚（23 备份链 + 11 F5 + 8 UI 守卫），0 新增失败。
- 专利筛查：本批无方法/系统/流程级新点（前端按键接管、覆写前快照轮换、
  CSS 令牌收敛均为常规工程实现）→ 视为已授权，commit 等队长拍板。
- 回滚锚：console.js.bak-20261109-235746-f5 / brain.py.bak-20261109-235746-
  backupchain / index.html.bak-20261109-235746-uirules（项目根，git 恢复
  亦可：三文件改动均为纯增量，`git checkout -- <file>` 即回退）。


## 七、批64 追加：测试隔离洞根治（2026-11-10 01:0x，秘书 audit hook 实锤后接令）

- **秘书定位实锤**：test_dashboard.py 打 /api/chat 的用例未 patch
  dashboard.HISTORY_FILE → api_chat(L3748/3783)/流式 generate(L4023/4087)
  → _append_console_history(L1658) → brain.save_memory 直写真实
  agent_state/history_console.json（audit hook 抓到 5 次写，mtime 00:51
  两次变动）；QQ 通道同病（真实 history_qq.json 混入带 127.0.0.1:1 指纹
  的测试条目）。属存量隔离洞，非批63 引入。
- **修法（秘书指名：conftest 一处根治，禁逐例补丁）**：conftest 新增
  autouse fixture _isolate_history_files——dashboard.HISTORY_FILE /
  TERMINAL_HISTORY_FILE + main.MEMORY_FILE_WEB/QQ + xiaoju3.CLI_MEMORY_FILE
  五个模块级路径常量每测试重定向独立 tmp；未装载模块零动作；用例/基类
  自管同名 patch 自然分层覆盖（HistoryApiTestsBase 等先例零冲突）；
  @pytest.mark.no_history_isolation 标记仅供只读路径契约锚豁免
  （test_terminal_history 契约锚挂标记，原意保留）。
- **验收（秘书指名口径）**：test_dashboard.py 单跑 210 passed，真实
  history_console.json mtime 逐位不变（修复前单跑必写）；QQ/流式/CLI/
  备份链 250 passed 三真实文件 mtime 不动；全量终验 3746 passed /
  4 failed（全为 test_scripts 已知环境假红）零新增失败。
- **数据收尾**（01:04 秘书验收后补清订正）：真实 history_console.json
  共清理 16 条测试垃圾条目——首轮 11 条（❌ 大脑连接失败/闲聊/模型回复，
  备份 .pre-clean-20261110-005914）+ 补清 5 条漏网设备控制 mock
  （「已为你打开客厅灯 ✅」，00:44-00:52 两轮全量写入，秘书验收实抓，
  备份 .pre-clean2-20261110-010429），终态 **34 条真实条目，全形态复核
  零残留**。QQ 通道无需清理（0 条测试垃圾），其备份
  history_qq.json.pre-clean-20261110-005914（490B）仅为留痕——此前
  「备份双份在案」措辞按实订正：console 备份
  一份、qq 备份一份，各通道一份。补清后复跑 test_dashboard 210 passed，
  真实文件 mtime 停在补清时刻——零再污染。
- 边界如实声明：本批修复的是「测试不再污染生产」；生产侧真实对话在
  22:52 已丢失的部分与本次无关（批62 已定案不可找回）。


## 八、批65：v2.5.3.12 生产发布（2026-11-10 05:4x-06:0x，老板三连拍板执行）

- **老板令**：①打包 2.5.3.12 静默安装（授权重启生产）②手机包保留提醒真机装 ③专利筛查+commit+push。
- **版本链**：xiaoju3.py 2.5.3.11→2.5.3.12（单一事实源）。
- **打包**：build_exe.bat 全链 PASS——前置坑一次：make_build_assets.py print ✅ 在
  GBK 管道下 UnicodeEncodeError 抓版本失败（.bat 无 PYTHONUTF8），set
  PYTHONUTF8=1 重跑通过；此坑是打包链 P0（版本抓不到不出包），暂以 env
  修复，根治挂账（.bat 内加 chcp/或 make_build_assets 输出 ASCII 化）。
- **验包三层**：①bs4 PYZ 闸 PASS（6107 模块）；②PYZ 验尸（官方
  CArchiveReader/ZlibArchiveReader）：history_backup 模块+清空留底文案+开关
  常量全在包，brain/xiaoju3 co_names 含 history_backup 接线符号，版本常量
  2.5.3.12 在包；③F5 前端特征 xj3_page_state_v1 在 dist console.js 且
  SHA 同源 6292722b2095。探针留档 .scratch/pyz_probe_v3.py。
- **安装序**（老板授权重启生产）：备份旧 exe（102B5F7B127B9EEF）→ 全停
  （0 残留）→ /VERYSILENT /DIR=F:/XUNandxiaoju3 rc=0 → install_gate
  [PASS] 全机唯一 → HKCU Run 唯一指向 → 重启 3 进程（5:54:22-29 父链）
  → 5003 health ok → 门禁 PASS 复核。
- **commit/push**：专利筛查通过（无方法/系统/流程级新点，记录
  .scratch/patent_screening_20261110.md）→ 双 commit **745df4b**（24 文件
  +1793/-86）+ **6bff215**（changelog 2 文件）→ push origin/main
  b206309..6bff215 EXIT=0。
- **待办移交**：手机 v1.0.1.5 真机装机归老板（vc74 及更早已废勿装）。


## 九、批65 续：打包链编码 P0 根治（2026-11-10 06:0x，全速主线令）

- **根因**（05:49 实锤）：make_build_assets.py 的 ✅ Emoji print 排在
  VERSION= 机器行之前——GBK 子进程管道下 UnicodeEncodeError rc=1 连坐，
  build_exe.bat 版本抓不到 → [FAIL] 不出包（批65 首跑即炸，env 临时绕过）。
- **产品级根治（两层）**：①build_exe.bat 版本抓取前 set PYTHONUTF8=1 +
  PYTHONIO_ENCODING=utf-8（stdio env，比 chcp 65001 可靠——后者只管控制台
  显示不管 stdio 编码）；②make_build_assets.py 机器行最先直写 stdout
  buffer（先于一切人类可读输出），human 行 UnicodeEncodeError 降级 ASCII
  输出绝不阻断 rc=0。GBK 环境真跑复验：rc=0 / VERSION=2.5.3.12 在管。
- **守卫锚**：tests/test_build_chain_utf8.py 3 条（bat env 在位+顺序 /
  GBK 管道真跑 VERSION= 存活 / 版本单一事实源现值 2.5.3.12 防误回退）；
  定向 19 passed（含 install_gate 11 锚）。
- **VERSIONS.md** 变更记录补 v2.5.3.12 / v2.5.3.11 两条（此前停更在
  v2.4.0，与「版本清单单一事实源」铁律不符，本批刷新）。
- 生产不受影响：本批只动打包链与测试锚，已装的 2.5.3.12 无需重装。

- **根治终局实锤（06:1x 后台复跑）**：清空 PYTHONUTF8/PYTHONIO_ENCODING
  后整链复跑 build_exe.bat → **BUILD_EXIT=0**（Inno 58.8s，setup
  136209332B 归位交付中心，与首跑包同为 2.5.3.12 功能同源）——05:49
  事故场景不复现，根治闭合。此复跑包覆盖交付目录同名安装包（exe SHA
  随构建时间戳漂移属预期，版本/功能同源）。


## 十、批67：子智能体编队首战 + #359 全案收口（2026-11-10 06:4x-07:1x）

- **解锁实录（老板令「砸锁」）**：ds-bot/src/host/tools.js 双处补丁
  （L25 掩蔽组移除 DELEGATION_TOOLS + L1039 guard 拒绝改放行），备份
  tools.js.bak-20261110-0645，node --check 过，重启后 spawn_teammate
  实测通——Team Lead 形态可按需分裂子智能体。官方 Agent Teams 包
  （dsh-experimental-agent-team-profile 0.2.2-rc.1）先行安装就位。
- **编队首战三线并行**：
  - sticker-tester：#359 补货引擎 11 条锚全绿（47+142 只增不减），
    mock 纪律+焚件路径覆盖到位；docstring 表述差异裁定=并入顺手件。
  - todo-auditor：113 pending 分层战报（字节级快照+ro 模式零接触生产
    库）；增值发现 effective_priority 全线失真 94/113、#299/#357 疑似
    滞后结账、P5 #350 垃圾条目。
  - ntfy-researcher：#370 方案草案（8 来源查证/latin-1 header 块实抓/
    fire-and-forget 挂接点/约 1 工作日），探针 hard_delete 真删，
    待三文档确认后动工。
- **#359 全案收口**：后半=表情包缺货自动囤货引擎（THIN_STOCK=5+种子
  词+qa 闸+waker 日限 3 张节流）commit **217594d** 已推。图库导入链
  （install_sticker_pack.py）现成，素材来源待老板给包（素材过目铁律）。
- **新开工**：tunnel-bundler 子智能体推 #373（隧道三件套随包分发，
  机箱铁律直系+#368 前置）。


## 十一、批68：#373 隧道三件套随包分发——secret 停改 + 三级解析落地（2026-11-10 07:0x-07:4x，tunnel-bundler 子智能体）

- **任务与背景**：待办 #373（机箱铁律审计六项之首，#368 云端一键部署前置）——
  生产 .env 实锤硬编码开发仓库绝对路径（XIAOJU3_TUNNEL_SECRET/CAFILE/IDENTITY
  全指向 F:/Orangepi_number3/_dev/relay/...），新机器装包后三件套必然失效=外接显卡。
- **侦察事实**：①iss [Files] 只装三件（dist/.env.example/QUICKSTART），三件套零随包；
  ②desktop_launcher.py 零 tunnel 引用（启动链=xiaoju3_dashboard.py:4420 延迟 import
  tunnel_client.start_background）；③生产 F:/XUNandxiaoju3/xiaoju3_data/relay 目录
  不存在——「打包时从生产复制」前提不成立；④relay_cert.pem=纯公钥证书（BEGIN
  CERTIFICATE）随包无风险；identity 生成逻辑 relay_crypto.load_or_create_identity
  已存在且幂等（tunnel_client.py 首启自动调用）。
- **🔴 触发任务书⑥停止条件**：secret.key=云中继 master_secret（64hex，配对
  token/身份签名根密钥），进安装包=进公开 GitHub Release=任何下载者可推导全部
  设备 token 接管注册通道——按令立即停下，改走「cert 随包 + identity 首启自动
  生成 + secret 专用安全渠道待老板拍板」。
- **落地改动**：
  1. xiaoju3.iss：[Files] 加 relay_cert.pem → {app}\\xiaoju3_data\\relay 随包行 +
     头部铁律注释更新三件套去向（edit 工具剥 BOM 实锤后字节级补回，B3 锚防回归）；
  2. tunnel_client.py：新增 resolve_master_secret_path / resolve_cafile_path
     三级解析（显式配置=唯一事实源，缺失报错绝不静默换文件 > 随包 xiaoju3_data/
     relay/ > 开发仓库 _dev/relay/），_build_config 两处接线，docstring 同步；
  3. xiaoju3_dashboard.py：_m4_secret / api_relay_pairing / _push_pair_code_to_cloud
     三处裸拼仓库路径改走解析函数。
- **测试锚**：新建 tests/test_tunnel_bundling.py 19 锚（iss 随包段/secret 永禁随包
  反向锚/BOM+CRLF/三级解析顺序/损坏不瞎兜底/显式缺失停机/随包 cert 真建 ssl_ctx/
  身份首启生成幂等/dashboard 接线切片锚），19 全绿。
- **回归**：定向 test_tunnel_client+test_relay_pairing+test_m4_identity_bridge+
  test_installer_script+test_contract_anchor 68+1skip 绿；相邻面 test_env_isolation+
  test_wal_guard+test_s11_ttl_auth+test_m27_security 33 绿；py_compile 三文件过。
- **备份**：tunnel_client.py / xiaoju3_dashboard.py / xiaoju3.iss 三件
  .bak-20261110-373。
- **待拍板**：master_secret 安全分发渠道（方案：a.安装器向导粘贴 secret+本地生成
  secret.key；b.首启引导用户经仪表盘扫码配对签发设备 token 免 master_secret；
  c.加密附件定向分发不入公开 Release——已列战报呈队长）。

## 批：effective_priority 治理最小集（2026-11-10 08:00-08:20，todo-auditor 治理线）

- **背景**：待办库战报红旗①→根因分析（106/113 pending eff 列污染：94+ 假升档 P0 死水区 + 直写脚本同档签名）→ 修复设计稿 8 条。老板拍板最小集：②修#274 + ①重置基线（热改授权）+ ⑤backlog 打 pin；③⑥暂缓、④⑦⑧不做。全权授权，热改不停车。
- **改动**（commit 12a8269，3 文件 +101-5）：
  1. plugins/todo_extractor.py：+AGING_BLOCK_HINT_RE 词表（24 词条单源：赛后/比赛后/远期/观望/backlog/挂账/等拍板/等到货/等窗口/三块完成等）；build_aging_prompt 加硬性规则5「外部阻塞/纯挂账不升档」；PRIORITY_CRITERIA 单源不动（提炼链零影响）。
  2. plugins/todo_aging.py：+_blocked_by_hint 代码闸（content+note 前 400 字扫词表），位于 pin 豁免后、满 N 天前；docstring 同步。误伤方向=漏升（保持原档可手动改），安全侧设计。
  3. tests/test_todo_aging.py：+3 锚（闸拒绝含 note 单独命中/「等待」负例不误伤/规则5+词表同源防漂移）。
- **测试**：test_todo_aging 10/10 绿（7 旧+3 新）；定向回归 test_todo_aging+test_todo_extractor+test_todo_text+test_todos_db+test_todo_note 70 绿。
- **数据层动作**（生产库，老板授权）：①热改重置——106 行污染 eff 先落 JSON 回滚锚（.scratch/eff_polluted_103_20261110.json）+ 整库热备份（todos.db.bak-20261110-effreset）→ UPDATE 113 行 pending eff=NULL → 清零验证（P0 桶 94→4 回归真实口径，done 行 17 条痕迹保留）；⑤41 条挂账条走 set_todo_pin 合法 API 打 pin（脚本进程内 env 显式指生产库，防 dev 分叉库误伤——设计稿⑦预警当场实锤一次：不设 env 时 state_manager 缺省落 long_term.db）。
- **验证**：dry-run 三连——A 副本激进 mock（113 条全推 P0 最坏情况）闸零泄漏；B 副本重放重置+联合验证 pin/词表/递补全 0 泄漏；C 真实云端跑生产老化链（AI 新 prompt 下建议 25 条活跃条 P2→P1 全部合法过闸，P1 桶 9 条零推 P0，递补仅 1 组 P5→P4 真空档，闸违规 0）。终态：pending eff 非空 26（全部=C 轮真实老化痕迹）、P0 桶 4、aging_last_date 自然回归 2026-11-10。
- **完结**：#274 走 complete_todo API 完结（done_at=2026-11-10）；事件日志 2 条（bug_fix started/success）落 agent_events.jsonl。
- **备份/回滚**：代码 .bak-20261110-080312-eff274 ×3；数据 bak-20261110-effreset 整库 + 106 行 JSON 锚。
- **没做**（拍板范围外）：③递补封顶 P2、⑥失效告警、④直写规范+硬闸、⑦dev 单库化（dry-run 中已实锤分叉风险，等后续批次）、⑧结账搭车件；#251/#266/#270/#299/#329/#330/#351 等 P2 活跃修复项未 pin（闸管即可，不钉死）。

## 十二、批69：#373 secret 渠道拍板落地——Windows 凭据管理器存储通道（2026-11-10 07:5x-09:0x，secret-vault 团队成员）

- **拍板**：老板定案 #373 secret 渠道=Windows Credential Manager（安全第一绝不明文存储）；机箱原则零新依赖（不引入 keyring）。指令经 lead 派发给团队成员 secret-vault 执行。
- **侦察**（改前定形态）：tunnel-bundler 批68 落的三级解析 resolve_master_secret_path（commit 7b72d0b）返回**路径**；实际读取形态=read_master_secret_file(path)（64hex→bytes，ValueError 口径；任务书所写 _load_master_secret 并不存在）；3 调用点（隧道 _build_config/dashboard _m4_secret/api_relay_pairing）全是「resolve→read」两步 → 最小改动方案=vault 命中时 resolve 返回 vault:// 令牌、读取函数内分支，3 调用点零改动。
- **改动**（6 文件，新增 3 + 修改 3）：
  1. secret_vault.py（新）：ctypes 直调 advapi32 CredWriteW/CredReadW/CredDeleteW（WINFUNCTYPE 原型 + use_last_error），General 类型、凭据名 xiaoju3/relay/master_secret、Persist=LOCAL_MACHINE；secret 落 32B Blob（绝不进 UserName/Comment 文本字段）；VaultError⊂ValueError（调用方既有口径零改动）；读后 CredFree 必调；失败带 Win32 原码人话报错绝不瞎兜底；has_credential 探测函数绝不抛。
  2. tunnel_client.py：解析链插凭据管理器级成四级（显式配置 > 凭据管理器 > 随包 > 开发仓库）——命中返回 vault:// 令牌；read_master_secret_file 加令牌分支（VaultError→ValueError 转译口径人话）；运行时开关 XIAOJU3_TUNNEL_SECRET_VAULT（缺省开，空串/"0"=关）；SECRET_VAULT_SCHEME 进 __all__；探测失败=该级未命中降文件链，绝不抛。
  3. scripts/relay_secret_vault.py（新）：set/get/delete 三动作 CLI；set 走 getpass 隐读 stdin（secret 绝不进命令行历史）；get 只报在位+长度+SHA256 指纹前 16 位（secret 绝不回显不落文件）；delete 删不存在=VaultError 透传。
  4. tests/test_secret_vault.py（新，30 锚）：W1-W3 写入参数/失败/校验、R1-R5 读取返回/1168 人话/错码/Blob 损坏/非 Windows、D1-D3 删除参数/漂移报错/探测、V1a-V1f 解析链四级插入点+开关+异常降级、V2-V4 读取接线/_build_config 全链集成/语句形态防回退、C1-C4 CLI 四动作、X1-X3 conftest 隔离层/spec 收录/环境态锚。
  5. tests/conftest.py：+第 7 层 autouse 隔离层 _isolate_secret_vault（测试态全局硬置 XIAOJU3_TUNNEL_SECRET_VAULT=""——真机已灌真凭据也不许 hermetic 测试命中真库，append-only 合并纪律遵守）。
  6. xiaoju3.spec：hiddenimports 显式列 secret_vault（tunnel_client 函数内延迟 import 对 PyInstaller 静态分析不可见，动态引用铁律同源）。
- **mock 形态教训**：ctypes 函数指针的 byref 出参无法用 MagicMock 写回（首版 8 败同根）——改用 WINFUNCTYPE 真回调+FakeDLL 整体替换 _advapi32（真 marshalling、ppcred[0]=pointer(cred) 真指针写穿，探针预验证）；锚到的是真实调用参数与真实返回形态，杜绝假绿。
- **测试真抓到 2 个实弹 bug（修真实逻辑非迁就测试）**：①write_secret 成功路径漏 return True（隐式 None）；②VaultError 首版继承 Exception 未兑现「⊂ValueError」承诺——均已修，30/30 绿。
- **测试**：python -m pytest tests/test_secret_vault.py tests/test_tunnel_bundling.py tests/test_tunnel_client.py -q → **66 passed**（30 新+36 既有零破坏）；test_env_isolation 4 passed（conftest 波及面安全）；py_compile 五文件全过；CLI 无参冒烟 exit 2 打印用法。
- **纪律**：改前备份 tunnel_client.py.bak-20261110-083449；测试全程 mock ctypes 层绝不真读写本机凭据管理器（FakeCredAPI 假 DLL）；secret 测试值=22*32 假 hex 非真钥；conftest 修改走读原文 append-only。
- **没做**：①生产机真灌凭据+真机隧道联调（需管理员手工灌钥：python scripts/relay_secret_vault.py set——涉及真 secret，属人工物理动作）；②xiaoju3.iss 安装器无需改动（secret 渠道=凭据管理器后，随包文件链只是兜底，cert 随包段不受影响）；③git commit 未做（提交纪律：一次只推一件事，待 lead 汇总统一提交或单独指令）。
- **备份/回滚**：tunnel_client.py.bak-20261110-083449（41435B）；其余改动文件均新增或本批自建，直接还原即回滚。


## 十三、批70 / 批70续：全链路体检三线审计锚 + F1 中风险根治（2026-11-10 10:3x-11:5x，audit-auth 编队交付）

【真实发生时间】以 git log 实抓为准：批70=`b639102` 2026-11-10 10:39，批70续=`bfafede` 2026-11-10 11:53（本段补写于 13:3x，doc-scribe 文档补齐批73，双时间戳合规）。

- **批70（`b639102`）全链路体检三线审计锚入库**（audit 编队交付）：m27 补 8 锚（LAN 访客×四端点矩阵 5 + 伪造身份头攻击面 3，**F1 中风险 LAN 直连伪造默认 creator ID 越权实锤入档**）+ f5 补 5 条边缘锚（损坏JSON/读被拒/双挂载幂等/桥缺席/字段门控）；基线锚只增不减，合并终验 204 passed。
- **批70续（`bfafede`）F1 中风险根治（老板拍板拔根）**：
  - **根因**：`_lan_auth_guard` LAN 分支曾消费明文 `XIAOJU3_CREATOR_ID` Header 作为凭证 fallback——CREATOR_ID 默认值 ID-000001 静态可猜（.env.example 公开样例值），LAN 内任何人发同名头即越权 creator。
  - **修法**：LAN 分支整体摘除明文凭证 fallback → `resolve_internal("")` 黑洞 fail-closed（xiaoju3_dashboard.py L310-319 修复注释在案）；查证全仓**零合法发送方**（console.js/mobile_app.js 零引用，l0_agent 只发 X-Auth，手机走四头 HMAC 通道，回环走 elif 恒 creator）——纯攻击面通道；合法 creator-over-LAN 仍走四头 HMAC 签名分支，零改动。
  - **顺手修**：批69 NTFY 4 键漏同步 ENV_WRITE_ALLOWLIST 存量漂移（xiaoju3.py 白名单 + XIAOJU3_NTFY_ENABLED/BASE_URL/TOPIC/TOKEN 四键，与 test_allowlist_matches_env_example 防漂移锚对齐）。
  - **验证**：审计探针实弹复验——LAN 码门内伪造 creator ID → guest（黑洞生效）；m27 新增 6 锚（默认值打不穿/读面不泄露/写面 403/四头对照未焊死/回环语义零变化/语句形态防回退）；身份/鉴权面 254 passed + 全仓 3863 passed（4 失败=已知环境假红）；audit-auth 编队交付、lead 实弹独立复验。


## 十四、批71：v2.5.3.13 版本源递增上产（2026-11-10 13:01，`44e6863`）

- **拍板**：老板批准上产——F1 根治+NTFY 键同步修复进生产包。
- **版本链**：xiaoju3.py `XIAOJU3_VERSION` 2.5.3.12→**2.5.3.13**（单一事实源，L254 实抓）。
- **安装归位**：交付中心\安装包\电脑\正式版\xiaoju3-2.5.3.13-setup.exe（136232548B，12:58:32 实抓）；install_gate PASS 全机唯一（提交信息口径）。
- 命名纪律批72 随后覆盖版本展示面（见下），本批版本功能面不变。


## 十五、批72：队长最终命名纪律落地（2026-11-10 13:29，`b628a31`）

- **纪律内容**：版本展示统一「**小橘3号 v[版本]**」（PC）/「**小橘3号手机端 v[版本]**」（手机），**严禁拼接词后缀**。
- **改动三处**：①console.js 关于卡版本行改写（L7604 `ver.textContent = verText ? ('小橘3号 v' + verText) : '小橘3号 v1.0.4'`，实抓）；②mobile_app.js APP_VERSION 常量+暗门匹配串改写（实抓 `var APP_VERSION = '小橘3号手机端 v1.0.1.5'`）+ build_apk.py `_sync_front_version` 改写规则同步；③三源（root/www/assets）同步 SHA 一致。
- **锚随纪律演进**：三条版本锚随纪律演进（锚语义不变，字面量跟随）；版本面回归 114 passed + node --check PASS。
- **文档补齐（本批73，doc-scribe 当值）**：共享记忆库第三节刷至 2.5.3.13 现状 + VERSIONS.md 头表/2.5.3.13 变更记录行补齐 + 本日志批70-72 三段补写。

## 十六、批73：M5-1 退避白名单+三层预算+预砍降级（2026-11-10 16:2x-17:2x，audit-auth 编队交付 t8）

【真实发生时间】2026-11-10 16:28-17:2x（随批次工作实时写入，无补写时滞）

- **拍板**：三文档重制版 v1 获老板全票通过（代码停工解除），M5 第一刀=退避白名单+三层预算（架构 3.4a/3.6/8.2①），audit-auth 编队领 t8 施工。
- **①事件分类表（架构 3.4a 实现约束落地）**：ntfy_push.py 新增 EVENT_CLASSES 四类映射——care（闲聊/关怀/重复确认，✅可退避）/reminder（轻提醒，✅）/alert（熔断/失败/安全告警，❌永不退避）/receipt（老板交办回执，❌必达）；判定只读 class 不读内容；未登记事件=care（防「全标高优」退化）；body 新增 class 字段随体下发。t9 已追加的 hitl_confirm/hitl_timeout 按 M5-2 口径归 alert（不占预算）。
- **②响应率自适应退避（waker.py）**：esponse_rate()（近 5 次推送回应率，meta wake_resp_log 滚动窗落账，账本损坏 fail-open=1.0）+ daptive_backoff_hours()（<20% ×2、<50% ×1.5、≥50% ×1）；既有 1d→2d→4d 指数链保留作 96h 封顶；should_wake 新增 db 可选参数，db=None 时旧语义逐字节一致（既有锚零回退）。
- **③学习静默窗（waker.py）**：learned_quiet_window()——todos.created_at 本地小时直方图找连续低活跃区间，活跃首末各外扩 2h；样本 <3 天/库损坏/全天活跃=回落固定 23-8（绝不瞎学）；in_learned_quiet_hour 消费学习窗。
- **④专注期禁推（proactive.py）**：user_busy 占位升级真判定——控制台 history_console.json 近 FOCUS_WINDOW_MIN=15 分钟活跃=禁推；文件缺失 fail-open=False。
- **⑤三层预算+人话回执（ntfy_push.py）**：日预算 240（<250 ntfy.sh 免费限额留 10 缓冲）+小时预算 30+队列 32；alert/receipt 不占预算（必达红线）；care/reminder 耗尽→审计 
tfy_budget/exhausted 人话回执。
- **⑥预砍功能降级（mobile_app.js）**：快捷指令面板撤「帮我选股」「掷骰子」chips（低频娱乐类撤一级入口），保留记个待办/系统自检两高频项；面板加语音可达人话提示（链路未删零功能损失）；sync_front_version 三源 SHA 对齐。
- **锚**：新建 tests/test_m51_backoff_budget.py 23 锚（A 响应率 9+B 静默窗 5+C 专注窗 3+E 预砍 5+三源同步 1）；test_ntfy_push.py 只增不减 +12 锚（EVENT_CLASSES 表/未登记=care/class 随体/预算 5/WorkerTests body 契约随 class 字段演进）。
- **验证**：后端受影响面 297 passed（m51+ntfy+lifemate 三文件+waker 三件+proactive+熔断+边界+复活前置）+ 移动/前端 267 passed 7 skipped + t9 hitl_token 21 passed + env/proactive/dashboard 238 passed = 全绿零回归。
- **没做**：小时代码 phone 侧真机目检（纯源码锚已断言）；「重复确认」类事件当前总线无对应事件源（表已登记，事件源 Phase 2 接）；不 commit（提交纪律归 lead）。
- **备份/回滚**：waker.py.bak-20261110-170303、proactive.py.bak-20261110-170303、ntfy_push.py.bak-20261110-170303、mobile_app.js.bak-20261110-170303（四件，还原即回滚）。
