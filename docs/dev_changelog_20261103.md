
# 2026-11-03 开发日志（M3 批 1：能力分级落地）

## M3 批 1：capabilities 端点+手机端消费+#330 防吹牛

### 讨论背景
计划书 M3 批 1 开工（M2 收官后）。三件：①relay server `/api/capabilities` 端点（A 方案承载）②手机端消费→`data-caps-cloud` 标记驱动 `[data-needs-cloud]` 显隐（与 needs-server 正交）③#330 防吹牛（QQ 通道 Prompt 红线）。

### 落地
1. `_dev/relay/server.py`：`api_capabilities` 处理器+路由注册——契约 `{ok, service, tier:"L2", caps:{cloud_relay:true, push:false, search:false}}`（push=RS3 前置 false，落地翻 true；search=本服务器不代理搜索）
2. `mobile_app.js`：`fetchCapabilities()`（幂等一次性、4s 超时、失败静默=增强信息不阻塞）→ `body[data-caps-cloud=on/off]`
3. `mobile.html` CSS：`body[data-caps-cloud='off'] [data-needs-cloud] { opacity:0.45; pointer-events:none }`（云能力关闭=置灰禁点，与 needs-server 的探活口径正交）
4. `prompts.py` QQ_CLOUD_SYSTEM：#330 防吹牛红线（做不了直接说做不了+严禁将来时承诺+引导话术"主人可以在电脑端让我做哦"）

### 测试
- `tests/test_m3_capabilities.py` 5 锚（处理器/路由/契约/手机消费/needs-cloud 标记）
- `tests/test_waker_antirepeat.py` +锚⑤ #330（共 10）
- relay 54 全绿

### 部署注记
relay server.py 需同步云端（scp）才生效——与待办 #374 一键部署同批。手机端下次打包生效。

## 通宵收尾补遗（03:3x）
- **golden 排序修正×2**：share_link 纯 URL 样本实锤——硬闸的报备回绝顶掉了待办提取链的权限回执。修=URL 走确定性管道（内含 Lv.2 权限门），硬闸只物理拦文件/语音。security gate 测试升级 onebot_event 集成锚（URL 零回绝+文件必回绝）。
- **硬编码/死角审计**：裸 except=0；requests 全带 timeout；硬编码 IP 全部是 env 可覆盖的缺省值（正确模式）；JS 空 catch 9 处（均为热路径防御性忽略，加日志反而刷屏——保留）。
- **全仓 3267 passed / 0 failed**（基线 3204 → 3267，+63）。

## 极限压榨批（03:4x-04:1x，通宵狂欢终段）

### Voxel-CAD 纵深
①蓝图导出器 `voxel_cad_export.py`（Sponge Schematic v2 NBT 序列化手写最小子集+gzip——零第三方依赖，WorldEdit 直接导入）②RCON 建造模块 `voxel_cad_rcon.py`（Source RCON 协议手写：login/command/build_blocks/空心球+max_commands 限流防失控）③复杂结构测试 8 锚（空心球几何连续性/带门房子门洞贯穿/材质清单/RCON setblock 序列/限流）。
**坑**：①io.open 写含 \x00 转义的 Python 源文件会物理写坏（null bytes 实锤——改用 Write 工具）②FakeSock mock socket 流层不如 mock _recv_packet 协议解析层可靠（recv 分帧语义 mock 容易踩）。

### Super-Agent 全链预埋
①`install_superagent.ps1`（WSL2+Node24+pnpm+tmux+dsh-superagent+xiaoju3-agent clone+.env.agent 模板+Prompt 模板——一键管理员运行）②`start_patrol.bat`（香橙派巡检 SSH 触发器）。

### M3 压测
capabilities 并发压测（100 并发×10 轮=1000 请求）：零错误+P99 <100ms+JSON 契约 100% 一致（无脏数据竞态）。

### 全仓终态
**3291 passed / 0 failed**（基线 3204 → 3291，+87）。

---

# 新开局终验批（2026-11-03 晚，本会话）

### 讨论背景
新对话框按启动清单验收：读全量状态档 → 确认 BOOT 覆盖 → 复跑测试基线 → 核查 QQ 恢复。发现两个红测试 + 一个 P0 级红线事故。

### 落地
1. **BOOT 补齐**：狐狸图标 mipmap（a9a0cd0）+v1.2.2.6 正式版（6b29e77，SHA 1ffc0dfc/vc43 交付中心实核）批次行补入状态快照；推送状态核实（origin/main=73b9091 已推平，6b29e77/a9a0cd0 均在远程）。
2. **两红根治**（Fix-after-log 已落事件库，修前 fixing/修后 success 双条目）：
   - test_bash_syntax：反斜杠路径被 MSYS bash 吃转义+`which("bash")` 命中 System32 WSL bash（看不见盘符路径）——历史"全绿"实为环境无 bash 时静默 skip。修=stdin 喂脚本（`bash -n < file`），任何 bash 通用。
   - test_ocr_local 三测试 isfile 门假绿（success 红是同一根因；上批提交归因"mock 上下文管理器"=误诊）——修=真实临时文件走完整链（isfile→open→b64→mock→解析）。
   - 终验 **3280 passed / 0 failed / 13 skipped**（4:32）。注：与昨晚记录 3291 差 11——环境相关差异如实记录，以本机实测为准。
3. **🔴 P0 红线事故发现**：origin/main=**PUBLIC** 且远程树含 _dev **3716 文件**（e0a3525 于 11-02 重入库——4303 文件 +107 万行的巨型批量 add 连带，此后各批持续提交）。10-27「_dev 永不入库」红线击穿。泄漏面=`.soul_token_tmp`（44B 真令牌，b3 脚本用）+设备拓扑（Tailscale/LAN IP、QQ 号）+napcat 日志+agent_events+协作档；**sk- 形态云 API Key 扫描零命中**（DeepSeek Key 在生产 .env 未入库）。处置选项（前向清洗/历史清洗/转私/令牌轮换）已列 SYNC §C 等队长拍板，未动。
4. **QQ 半启动核查**：NapCat 17:09 重启后进程在+WebUI 6099 在，**OneBot HTTP 3000 未监听**（被动回复仍断）；NapCat 配置完好未动（onebot11_1706205831.json 3000 enable=true，10-02 旧文件）——疑 QQ 未完成登录（OneBot 服务器登录后才起），等队长看 QQ 窗口。

### 坑（新入）
- 🔴 `shutil.which("bash")` 在装了 WSL 的 Windows 上命中 System32 WSL bash.exe——对 `F:/...` 盘符路径不可见；跨环境 bash 调用一律 stdin 喂脚本或先做路径翻译。
- 🔴 「传不存在文件」的 mock 测试会在首道守卫早退=后面全部 mock 形同虚设（假红/假绿）——mock 测试必须让真实前置链走通。
- 🔴 filter-repo 清洗过的目录，一旦被再次批量 add 会整树回流；文件被跟踪后 .git/info/exclude 即失效。防复发体检=每批提交后 `git ls-files _dev/ | wc -l`（应为 0）。

### 挂账
- 提交/推送挂起：两红修复+BOOT/SYNC/changelog 更新在工作区，等队长对红线事故拍板后一并处理（纪律：筛查发现红线问题，停下问用户再推）。

---

# WSL 急救批 + 历史清洗执行批（2026-11-03 晚二段，队长双最高指令）

## 批 A：WSL 急救（Ubuntu 已存在死锁）

### 根因（三层洋葱）
1. **表因**：`wsl --install -d Ubuntu-24.04` 报 ERROR_ALREADY_EXISTS——队长已手动初始化 Ubuntu-24.04（用户 xun），脚本重复安装。
2. **中因**：ps1 [2/6] 其实写了 `wsl --list --quiet` 检查，但 **wsl.exe 列表输出是 UTF-16LE（字符间夹 NUL）**，PowerShell 5.1 拿到 `U\0b\0u\0n\0t\0u\0`，`-notmatch "Ubuntu-24.04"` 恒真→永远进 install 分支。
3. **深因（clone 失败链）**：ZCode 的 Git Bash 调 wsl 时把 `/mnt/f/...` 参数翻译成 `D:/learn and work/Git/mnt/f/...`（MSYS 路径转换，`MSYS_NO_PATHCONV=1` 治）；WSL 内直连 github.com = TCP 通但 TLS 握手死（SNI 阻断）——**Windows hosts 8+ 条 github.com→127.0.0.1（Watt Toolkit steamcommunity_302 劫持，#S302 标记）+ WSL DNS 隧道继承 Windows 解析**；Watt 只监听 127.0.0.1:443，WSL 够不着。

### 修复与跑通
- ps1 [2/6] 重写：剥 `\x00` + `[regex]::Escape` + `wsl -d $DISTRO -- true` 探活双保险（验证件实测：列表剥 NUL=[Ubuntu-24.04]、探活码 0、判定 True、SYNTAX_OK）。备份 .bak-20261103-wslfix。
- 依赖：root 跑 wsl_deps.sh 一次通（node v24.21.0 / pnpm 12.16.1（原生 Linux 版，顶掉 Windows interop 穿透版）/ tmux 3.4 / git 2.43 / build-essential 全家）。
- clone：Windows 侧经 Watt 代理 `git clone --depth 1`（两次 502 瞬时抽风，重试即通——顺带实录"管道吃退出码"坑再现：`clone | tail` 让 || fallback 没触发）→ WSL 内 `git clone /mnt/d/... ~/dsh-superagent` 本地化 → `npm_config_registry=https://registry.npmmirror.com pnpm install` 23.3s 全绿（jsdom/react/vitest 等）。
- xiaoju3-agent：**不走网络**——历史清洗完成后直接 `git clone /mnt/f/Orangepi_number3 ~/src/xiaoju3-agent`（洗好的本地仓库，HEAD=4513d9e，418 文件）+ .env.agent 模板落位。
- **队长手动路径备查**（PowerShell 直接跑，跳过 ps1）：
  - 依赖：`wsl -d Ubuntu-24.04 -u root bash /mnt/f/Orangepi_number3/_dev/wsl_deps.sh`
  - clone+pnpm：`wsl -d Ubuntu-24.04 bash /mnt/f/Orangepi_number3/_dev/wsl_setup.sh`（本机 github 直连不通时走本文档 Windows 侧 clone→WSL 本地 clone 路线）

## 批 B：git 历史清洗（_dev 3716 文件 PUBLIC 泄漏灾后重建）

### 执行序列（队长最高指令，全程留痕）
1. 物理备份：robocopy 全仓→`F:/Orangepi_number3_prewash_backup_20261103`（22,083 文件/3.226GB/0 失败，.git+agent_events 抽检 OK）——**唯一携带脏历史的载体，严禁推往任何远程**
2. 停靠：提交 a0bea7a（两红修复+ps1 NUL 坑+状态档，7 文件 +86/-12，走暂存区明确清单）+ checkout 运行时噪声（agent_state DB/napcat 日志/voxel 挂起件）+ 保险分支
3. 清洗：`python -m git_filter_repo --path _dev --invert-paths --force`（10-27 already_ran 标记二次确认喂 y；673 提交重写 0.52s+repack 5.37s）
4. 前向防御：.gitignore 追加 `_dev/` 整目录规则（此前只有 4 条散件）+提交
5. 推送：删 main 分支保护（先存档配置）→ 强推 main（73b9091→**4513d9e**）+ release/arm64-py38 + tags → 复原保护（allow_force_pushes=false/allow_deletions=false 原样）
6. **远程验证全绿**：远程树 _dev=404｜`commits?path=_dev`=空[]｜soul_token 全史 `-S` 扫描=0｜sk- 扫描=0｜tag v2.2.1 本地=远程（1862535d）｜Release 五单全在+v2.2.1 三资产完好

### 残留与注意事项（如实挂账）
- 🔴 **旧脏 SHA 在 GitHub 服务器缓存仍可达**（e0a3525 探针 200）——force-push 后的已知行为，需 **GitHub Support 工单**请求 GC 清除 dangling commits（敏感信息移除官方渠道）
- 🔴 **所有 fork/本地 clone 必须重建**（xetq 同学重新 fork；任何旧 clone 一旦 push 会把脏历史带回）
- 物理备份含全部脏历史：只存本地 F 盘，若确认无需回滚建议择日加密归档或销毁
- 本地 backup-pre-wash 分支也被 filter-repo 一并重写（--all refs 默认全洗）——名称留作纪念，脏历史只在物理备份里
- Watt 加速器的 502 是瞬时的；github 加速对 git 端点时好时坏，WSL 侧长期方案=改用 SSH over 443 或配固定代理端口（待 Super-Agent 实际需要 push 时再定）

---

# Super-Agent 上线批（2026-11-03 晚三段，队长最高指令）

### 链路（全自动化跑通）
生产 .env 的 DEEPSEEK_API_KEY 经临时 bash 脚本注入 WSL `~/src/xiaoju3-agent/.env.agent`（密钥零打印，脚本用后即焚）→ `npm install -g @deepseek-ai/dsh@0.2.1-rc.3`（npmmirror）→ `pnpm build`（693.5kB，2.6s）→ `dsh superagent --from-default-profile web` 建 profile → `dsh plugin --profile superagent add link:$HOME/dsh-superagent` 挂 bundle → cordis.patch.yml（webserver 127.0.0.1:3082 + stateDir=/home/xun/.dsh/state/superagent）→ tmux 会话 `dsh-superagent` 带 Key 启动。

### 模型提供方实锤
`agent-default-model` → provider=deepseek-official（映射 @deepseek-ai/dsh-llm-deepseek-api-key 插件）+ `apiKeyEnv` 缺省=`DEEPSEEK_API_KEY` 环境变量 + model=deepseek-flash——export 进 tmux 即通。

### 验证（双截图留档 ZCode 会话）
Windows 侧 curl 3082=401（localhost 转发通，等 token）→带 token 303→IAB 浏览器实开面板：DeepSeek Harness 主界面+侧边栏「Superagent」入口+六页签（概览/来源/触发/评估/执行/设置）；系统问题 2 条=预期态（GitHub 来源未配监听仓库+名单为空——本阶段按队长令跳过 GITHUB_TOKEN）。`scripts/dsh-superagent status` 退出码 0=服务健康。预览版弹窗经 evaluate 直点关闭（Playwright 可操作性检查被遮罩挡，两连失败换路径——纪律执行）。

### 关键修正与坑
- **Panel 端口=3082**（SETUP.md 缺省），不是 18080/REBOOT_CHECKLIST 猜测值
- DSH 内嵌 @anthropic-ai/sdk 当 LLM 客户端；provider 走 apiKeyEnv 凭证引用
- `dsh` CLI=/usr/bin/dsh（root 全局装）；bundle=link 安装（非复制）
- 首启"健康检查超时"=启动脚本探针过严，服务实际健康（status 0 实证）
- gh 2.45.0 已装（官方要求 2.48+，GitHub 接线前须升级；本阶段只装不认证）

### 交接
- 队长验证：浏览器开 `http://127.0.0.1:3082/?token=<token 见 ~/.artifacts/*.log>`（本会话 token=5v9VH-jBm_KBG_QvW1cZ0AnuE3EcDhRVZ9DEXpR9J6Y）
- WSL 重启后恢复：`~/start_superagent.sh`（自动带 Key）
- 下一批=GitHub 接线（gh 升级+gh-agent 包装器+来源配仓库+名单——等 GITHUB_TOKEN/bot 号拍板）

---

# 止损令+主线回归批（2026-11-03 深夜，队长最终裁决）

## 一、Super-Agent 止损（队长看透流程悖论）
- **裁决**：「如果还要自己去 GitHub 发 Issue 拍门，为什么不直接在对话框里让你改代码？」——通知驱动的接单流程与自动化初衷相悖，废弃。单账号通知死结（GitHub 不通知自己）也不再绕。
- **处置**：WSL 服务挂起不拆（tmux 留 3082 回环无害，`~/start_superagent.sh` 留档备查）；bot 号注册流程作废；未来自动纠错走**实用主义路线**入待办库 #381（定时任务+Ruff/ESLint+通知队长一键同意修复，不引重型 Agent）。
- **遗产保留**：gh 2.103.3+Xun201 双认证、gh-agent 包装器、deepseek 通道、面板全配——哪天重启这条线，全部资产即插即用。

## 二、M3 尾巴推平：#374 前半（云端一键部署+capabilities 上云）
### 侦察
- 云端通道=_dev/relay/cloud/deploy_ed25519（deploy 用户）→ /opt/xiaoju3-relay/（server.py+venv+certs+secret.key）
- 服务单元 xiaoju-relay.service：**User=deploy + Restart=always → 杀进程即自动重启=免 sudo 部署的架构依据**
- server.py 只依赖 aiohttp+本地 auth.py（md5 比对一致 c34f9759——单文件部署即可）

### 落地（_dev/relay/deploy_cloud.py，幂等可复跑+失败自回滚）
备份（server.py.bak-<ts>）→ 上传临时名 → 原子落位+AST 语法校验 → 杀进程 → **健康等待循环**（第 3 次命中，~15s）→ 契约断言。

### 坑（本批三杀，全部脚本内根治）
1. 🔴 pkill -f 自匹配自杀：远端 bash 自己的命令行含模式串→会话自断。修=`[s]erver\.py` 括号戏法防自匹配。
2. 🔴 systemd RestartSec=5+aiohttp 启动实测 ~15s——杀完立刻 curl=静默空手。修=30s 健康重试循环。
3. 🔴 Windows subprocess text=True 缺省 GBK 解远端 UTF-8 输出→读线程 UnicodeDecodeError 炸掉回传。修=encoding='utf-8', errors='replace'（伴随坑：远端回传输出避免中文，或必须 UTF-8 解码）。

### 验证（全绿）
- 本机自检：/health ok + /api/capabilities **L2 契约精确匹配**（cloud_relay:true/push:false/search:false）
- **Windows 外网断言**：capabilities+health 双 200 契约一致
- **现网回归**：PC-XIAOJU 隧道在两次重启后 1 分钟内自动重连（connected_at 20:31:09，devices:1）——secret.key 未动，现网零中断
- 全仓测试 3280 绿（2:31）

## 三、待办库记账
- #374 note 增补（前半落地证据）；新入 **#381 P2** 实用主义自动纠错（定时 lint+通知+一键同意）

## 四、挂账
- M3 验收剩余：完整断言矩阵（L0/L1/L2×局域网/云）+IAB 实拍——等移动端验收窗口
- QQ：3000 仍未监听（NapCat 半启动等队长看 QQ 窗口，全天未解）
- Super-Agent 若复活：bot 号流程已写好（见上批），随时可续
