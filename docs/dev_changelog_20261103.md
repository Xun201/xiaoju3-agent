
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
