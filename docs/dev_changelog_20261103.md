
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
