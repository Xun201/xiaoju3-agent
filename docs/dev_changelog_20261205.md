# 开发者日志 · 2026-12-05

> 本日多条线并行（手机连接甲/乙′、介绍片 v4、面板补位、待办依赖 UI）。本节只记
> **zcode-包工头（免费）** 这条线（传文件阶段二 + 记忆库白名单），其余见各自批次。

## 一、传文件阶段二（电脑 → 手机取回）· PC 端落地

- **背景**：阶段一（手机 → 电脑 `D:\XJ3_收件箱`）12-01 已通；阶段二「电脑 → 手机」一直空着。
  规格 `_dev/specs/spec_20261128_传文件安全规格.md`，落地单 `_dev/specs/spec_20261205_传文件阶段二落地单.md`。
- **新增后端两条接口**（`xiaoju3_dashboard.py`，改前 `.bak-20261205-fileget`）：
  - `GET /api/file_info?name=` → 名字/大小/SHA256/时间（手机下载后自己再算一遍比对，防假包）
  - `GET /api/file_get?name=` → 直传下载，`send_from_directory(conditional=True)` 支持 Range
    （断点续传/分块拉取都靠它；**不自造分片协议**——分片要自己处理序号/重传/重组，收益不抵风险）
- **门禁（第二道）**：新增 `_file_transfer_allowed()` / `_file_gate`，挂到 `file_drop`、`inbox/list`、
  `file_info`、`file_get` 四条路由。判据与全站鉴权门同源：回环（本机控制台）或「中继 × 已配对主设备
  （桥签已验）」，其余 403 fail-closed。**如实说明**：手机端「已配对」的凭据形态是桥签绑定的
  identity + 绑路径签名，不是另建一份 device_id/token 清单——本项目没有持久设备清单（共享记忆有这条事实）。
- **中继回程 50MB 上限**（`XIAOJU3_RELAY_FILE_MAX_MB` 可调）：超了回人话「这个文件 XMB，走外网超过
  50MB 上限传不了——回家在局域网里传」，不静默失败。
- **越界**：文件名取 basename 后 realpath 校验前缀必须等于收件箱根；`../`、反斜杠、绝对路径、盘符注入、
  URL 编码穿越全部落成 400/404。测试里专门在**收件箱外造了个同名文件**，验证它绝不被带出去。
- **测试**：`tests/test_file_get.py` 15 条 + 阶段一 `tests/test_file_drop.py` 8 条 = **23 passed**；
  连同 `tests/test_memory_scope.py` 一起跑 **37 passed / exit 0**。
- **没做（如实）**：手机端「收到并保存」没做。WebView 里 JS 拿到的是 Blob，`blob:` 地址 Android
  DownloadManager 不认，必须新建一个 ~60 行的 `FileSaverPlugin`（MediaStore 写系统「下载」目录）+
  `MainActivity` 注册 1 行 + `mobile_app.js` 加收件箱视图。**卡点**：`mobile_app.js`（19:18）与
  `MainActivity.java`（13:37）正被另一条线在改，同文件单人写纪律下不抢；新 Java 文件一旦进
  `app/src/main/java` 就会被 gradle 编译，不把未验证的编译单元塞进别人的构建链。

## 二、记忆整理「只动指定库」→ 配置强制

- **现状核查**：Hindsight `start.bat` 里 `ENABLE_AUTO_CONSOLIDATION=false`、`ENABLE_OBSERVATIONS=false`、
  `WORKER_ENABLED=false` —— 自动整理目前**全局关着**，不会碰任何库；但「只整理哪些库」此前靠人工纪律。
- **新增** `agent_state/memory_scope.py`（纯 stdlib）+ `agent_state/memory_scope.json`（白名单，默认
  `["xiaoju3-project"]`）：
  - 优先级 环境变量 `XIAOJU3_MEMORY_BANKS` > `memory_scope.json` > 内置默认；
  - **fail-closed**：配置坏（非法 JSON / 空列表 / 元素非字符串）一律回落内置默认，绝不因为读配置失败
    放开全部库；空库名/None 一律拒；
  - `require_bank(name)` 不在名单里抛 `MemoryScopeRefused`，异常文案是人话（含库名、允许列表、配置文件路径）；
  - 拒绝时写一条 `agent_events.jsonl`（action=`memory_scope_refused`），开关 `XIAOJU3_MEMORY_SCOPE_AUDIT=0` 可关（测试用）。
- **接线** `hindsight_batch_import.py`（改前 `.bak-20261205-scope`）：`BANK_ID` 改为
  `memory_scope.primary_bank()`（默认值不变，零行为变化），`run()` 第一句 `require_bank(BANK_ID)`——
  不在名单里就 `{"ok": False, "未写库、未清池"}`，绝不悄悄写到别处。
- **测试**：`tests/test_memory_scope.py` 11 条（默认口径 4 / 配置 4 / 审计 2 / 灌库接线 2 等）全绿。
- **没做（如实）**：Hindsight 侧的 bank 级配置接口（`enable_auto_consolidation` 是 bank-configurable，
  可按库下发 false）没去动——改 `start.bat` 要重启 Hindsight（无停服接口），今晚不重启生产。
  现在是「全局关着 + 我们这侧白名单 fail-closed」两层，等哪天要开自动整理再走重启窗口。

## 三、环境观察（不归我改，报给排期）

- `console.js` **当前语法坏**：`node --check` 报 `console.js:3656 SyntaxError: Unexpected token 'const'`
  （待办依赖 UI 在途编辑中）。连带 6 条前端锚红（js 语法门 / 待办卡锚 / 流卡 runtime）。
- `tests/test_mobile_relay.py::...wave_keydelivery_op` 红：报「隧道未就绪（ws=open key=no）」——
  即已摊牌的 wave_ack→sessionKey 竞态，单跑也红，与本次改动无关。
- **注意**：`xiaoju3_dashboard.py` 里已有另一条线未提交的证书指纹改造（`relay_server_cert_fingerprint`），
  我的改动是**叠加在它工作副本之上**的独立区块（收件箱段），后续提交须把两块一起带上。

## 四、回滚锚

| 文件 | 回滚 |
|---|---|
| `xiaoju3_dashboard.py` | `.bak-20261205-fileget` |
| `hindsight_batch_import.py` | `.bak-20261205-scope` |
| `agent_state/memory_scope.json` | 删除即回内置默认（只放行 xiaoju3-project） |

## 五、电脑配置指南：更新机制修复 + 12 月行情补更（19:5x）

- **查证结论**：`交付中心/电脑配置/小橘3号开发与游戏双修主机配置指南_20261106.md` 自称由 Windows 计划任务
  `XiaoJu3_PC_Hardware_Update`（每月 1 号 09:00）自动更新——`schtasks /query /tn` 原文
  **「ERROR: The system cannot find the file specified.」**，全量任务列表里没有任何含 `XiaoJu3`/`小橘` 的任务，
  仓库里也没有创建它的脚本（该名字只出现在文档正文）。**判定：这个任务从未真正建立过**（不是被删、不是路径失效、不是运行失败），
  12-01 缺席即此原因；文档那句「由 WorkBuddy 自动更新」此前是把计划当成事实写了。
- **新机制**：改建为 DSH 月度定时任务 `schedule-da4de1a8-4d37-4add-945c-2c2d3a724890`
  「每月1号更新电脑配置指南行情」，RRULE 每月 1 号 09:00（Asia/Shanghai），**下次触发 2027-01-01 09:00**，
  每次开新会话让 Bot 真检索行情、按明细重算、重写文件并在群里报结论。选它而不是 Windows 任务的理由：
  Windows 任务只能拉起外部程序，做不到「检索 → 改文档」；DSH 任务本身就是让 Agent 干活。
  代价如实：需要电脑当天开机且 DS Bot 在跑，错过会在下次开机补跑最近一次。
- **12 月行情补更**（改前 `.bak-20261205`）：两档按 12-01~12-05 实价逐项重算——
  **档一 ≈¥13,100**（原 11 月明细 12,130）、**档二 ≈¥23,000**（原 11 月明细 22,650）。
  **同时更正一个既有对账错误**：原文档头写的「≈¥10,100 / ≈¥15,400」与它自己列的明细差 2,030 / 7,250，
  不是本期行情涨出来的，是原文件合计算错。据此新增两节「预算 1 万/1.5 万现在实际能买到什么」（各给 3 条/2 条
  真实可下单组合），并如实列出 12 月未复核项（档二主板、电源、散热、机箱、TiPlus7100 硬盘）。
- **来源**：12 篇（硬件大盘日报、区代报价表、内存周报、致态新品稿等），全部带日期与链接列进文档第八章；
  凡查不到可靠报价的一律标「未复核」，没有编数。

## 六、按老板口径出「最具性价比 / 极限」两套整机单（19:5x 起，20:1x 定稿改口）

- 老板口径三次变化：先「1 万一套、1.5 万一套」→ 再「1 万到 1.5 万之间挑最具性价比的一套」→ 最终
  「**出两套：一套最具性价比、一套最极限，最极限不超 15,000**」。
- 定稿文件 `交付中心/电脑配置/20261205_买电脑两套配置_1万和1.5万.md`（改前 `.bak-20261205`；原配置指南另行维护，未被覆盖）：
  - **第一套·最具性价比 ¥11,311**：9700X 1,309 + 迫击炮 999 + **5060 Ti 16GB 5,025** + 32GB 2,600
    + TiPlus7100 1TB 529 + 750W 479 + 双塔 170 + 网面机箱 200。自营版（显卡 5,600）≈11,886。
  - **第二套·极限版 ¥15,285（超 15,000 共 285 元，如实写）**：9700X 1,309 + **同款迫击炮 999** + **5070 Ti 16GB 8,999**
    + 32GB 2,600 + 1TB 529 + 750W 479 + 双塔 170 + 机箱 200。自营版（9,999）≈16,285。
  - **老板纠正（20:0x）**：「不许为了压进 15,000 把好件换低一档」——上一版为挤 300 元把主板换 ¥699 的 PRO B650M-E
    （只有 2 条内存槽、16×2 占满不能再加）已**撤销**，改回迫击炮 ¥999；超出的 285 元**不是物料涨，是保主板不降档**，
    已在文中写清。同时新增「要压到 15,000 只能动哪些件」六选项对照表（各标降多少/代价/算不算降档），
    结论：**没有一件不降档能省下 285**；真要压只选 CPU→7500F（−744 → 14,541，一件解决），最不该选内存→16GB（砍掉 32B 能力）。
  - **差价 3,974 全部在显卡**（其余七件两套完全相同），换来 32B Q4 能跑（慢）+ 4K 光追。
  - **老板口径补充（20:0x）**：这份东西性质是「每月 1 号更新一次的对比材料」，**不是采购单**，价格仅供参照——
    已在文件开头加定位段；数据源新增「慢慢买」（`tool.manmanbuy.com/HistoryLowest.aspx` 查 30/60/180 天走势与历史低价），
    以后每期挑 2~3 个关键件给「当前价 vs 历史低价 / 近 3 个月走势」判断。**本期如实补记：12 月这期还没逐件过慢慢买，
    从 2027-01-01 那期起进对比表。** 改前 `.bak-20261205-3`。
  - **月度定时任务 prompt 同步改写**（`schedule-da4de1a8…`）：产出格式固定为「本月 vs 上月对比表」、数据源必须含慢慢买、
    并补上「需电脑当天开机且 DS Bot 在运行，错过在下次开机补跑最近一期」的前提（原先 prompt 里没写这条，只有文档里写过）。
  - **老板再补最高判据（20:0x）**：「都按这个预算卡死，但是有些东西能更新、有些会换掉，有些能换更好、有些换的不好」——
    落成三条硬规则：①**预算卡死**（第一套天花板 11,311 / 第二套 15,285，不许往上突破）②**零件可换**（降价更划算就换、
    同价更强新型号就换；换了会变差的不换——迫击炮→699 双槽板、32GB→16GB、8 核→6 核 三个已踩过的例子写死）③**只许换得更好，
    不许为了凑数换得更差**。文件新增「每月更新的换件规则」小节；定时任务 prompt 的对比表加列「本月是否有更优替代（换／不换＋原因）」，
    收尾必须报「换了哪件 / 没换哪件 / 为什么 + 换完合计不超天花板（超顶就写因超顶未换）」。另在第三节加提示：第二套天花板已定为
    15,285，不再强求压进 15,000。改前 `.bak-20261205-4`。
- 新增 12 月主板实价：微星 PRO B650M-E DDR5 ¥699（太平洋 B650 价格升序档）；同价备选昂达 魔固 B650M-B ¥699
  （官方页明示 2×M.2、9 相、支持 9000 系）。散热器/机箱 12 月无可靠报价，沿用 11 月并标「未复核」。




## 批204（2026-12-05 21:40 · zcode-包工头（套餐））——在家直连中继＋安装器防火墙放行

**背景**：真机验证时手机连不上，靠老板手敲 New-NetFirewallRule 才通；秘书令把这两步做成用户零操作。

**① 安装器自动放行防火墙（xiaoju3.iss）**
- 新增「管理员权限说明」向导页（iss:296 区）——老板令「装的时候告诉人家」
- CurStepChanged(ssPostInstall)（iss:300）：ShellExec runas 提权执行
  netsh advfirewall firewall add rule name="小橘3号局域网连接" dir=in action=allow protocol=TCP localport=18443 profile=private
  （拒绝 UAC=非致命，安装照常）；CurUninstallStepChanged(usUninstall)（iss:364）：提权删除同名规则，不留垃圾
- 只读校验脚本 _dev/tools/check_fw_rule.py（netsh show + 当前网络配置文件附带显示）
- 如实偏离：本安装器 PrivilegesRequired=lowest，秘书「安装器本身就要管理员权限」前提不成立——改用一次 UAC 提权方案；profile=private 在 NIC 被判 Public 时不生效（校验脚本会显示网络类别）

**② 控制台一键起中继＋二维码**
- 新产品模块 lan_relay.py（aiohttp WebSocket 服务端，进程内线程，零新依赖——websockets 未入锁定依赖，用已有 aiohttp 承担服务端）
- dashboard 三端点：/api/lan_relay/start|stop|status（dashboard:1074/1149/1169）——起中继＋隧道重指向本机（全量 env 快照仅覆盖 URL/CAFILE/ENABLED 三键）＋签发在家配对载荷（与 /api/relay/pairing 同口径）；停止按 .env 原样恢复隧道
- console.js 配对弹窗加卡③「在家直连」（console:9367 起）：开始/停止按钮＋QR＋人话；重开弹窗回填运行态
- xiaoju3.spec hiddenimports 增 lan_relay（动态引用显式列铁律）

**验证**：tests/test_lan_relay.py 10/10（证书 SAN/指纹复用、ws 契约闭环真跑真端口、validator 三档、端点桩测、iss 静态锚）；八文件连锁回归 352 passed；真实起停 Get-NetTCPConnection 实证 0.0.0.0 Listen→停止 PORT-RELEASED；node --check/py_compile 全过。

**挂账（如实）**：①iss 无法编译验证（ISCC 不在标准路径）②防火墙规则实际生效未验（需管理员+真机）③手机端 TOFU 弹窗连本机中继未真机验 ④console.js 改前 .bak 漏做（违规如实交代；回滚锚=git HEAD 或手工撤三处）⑤assets/public/console.js 打包副本未随本批同步（属打包链，下批统一）

## 批204b（2026-12-05 21:55 · zcode-包工头（套餐））——云中继一键部署（最小可用版）

**背景**：二选一说明书中「云服务器一键安装还没做成」挂账，秘书令做成最小可用版：控制台点「部署中继」自动装到用户自己的 Ubuntu 服务器。

**实现**
- 新模块 relay_deploy.py：九步编排（连接/查环境/装依赖/传程序/证书/systemd 自启/ufw/健康检查/完成）+ DeployError 步骤号定位 + 服务已配置后的失败自动回滚；SSH 执行器可注入（ParamikoExecutor 生产 / FakeExecutor 单测）；依赖走 apt python3-aiohttp 系统包（不建 venv，不走 pip 镜像）
- 随包：spec datas 增 _dev/relay/server.py+auth.py（_MEIPASS 解析，无副本漂移）；dashboard 三端点 /api/relay_cloud/deploy|status|pairing（后台线程+轮询；密码只进 SSH 连接参数，绝不进命令/日志/进度/返回体，用完即清输入框）
- 配对签发抽公共助手 _relay_pairing_payload（家中继/云中继双端点共用，防口径漂移）
- console.js 设置页新增「我的云中继服务器」卡（地址/用户名/SSH端口/服务端口/密码/密钥；九步人话进度；成功出「生成配对码」+二维码；失败显示卡在哪一步+原文错误）

**验证**：tests/test_relay_deploy.py 11/11（九步成功、依赖失败无回滚、健康检查失败必回滚、非 Ubuntu 拒绝、密码卫生四查、随包件与 _dev 一致、端点生命周期+token 同源）；六文件连锁回归 90 passed。

**挂账（如实）**：真实云服务器端到端未实测（无测试服务器凭据；boss 服务器不在范围）；paramiko 真实连接未跑（单测全桩）；说明书挂账已改「已做成」并保留真机端到端提示。

## 批204c（2026-12-05 22:05 · zcode-包工头（套餐））——中继踢设备持久化：验证＋修缺＋上云实证

**背景**：杂改完 revoked.json 持久化后模型断线撂挑，缺 .bak/测试/部署/实证，接手收口。

**安全定性**：云端取回改前基线（server_cloud_pre_revoked.py）与本地改动做全量 diff——hunk 归属全部落在 __init__/_revoked_load/_revoked_save/admin_revoked_*/_rate_save/批149版本端点；register/wave/key_delivery/relay_data 协议逻辑零触碰。
**双备份**：server.py.bak-20261205-revoked（秘书要的当前版）+ server.py.pre-revoked-20261205.bak（云端基线=真回滚锚）。
**修两处缺**：①_revoked_save 补原子写（.tmp + os.replace）②_revoked_load 形状加固（device_ids 为字符串时 set() 拆成字符集的真 bug → 非法形状一律空表）。
**测试**：tests/test_relay_revoked_persist.py 5/5（重启回归/损坏空表/形状异常/增删落盘/原子写断言）；中继连锁 55 passed。
**上云实证**（deploy_cloud.py 全闸过 + SSH 全程留痕 .scratch/vibe/revoked_cloud_log.txt）：吊销 PHONE-TEST-REVOKE → 磁盘 revoked.json 落盘 → pkill 重启（systemd 拉回新 PID）→ 名单仍含该 id（持久化实锤）→ DELETE → 名单与磁盘双清空 → 健康 ok:true devices:0。
**顺带修正**：云端旧版限流封顶 1800s 随本次部署回到批183 老板口径 120s（旧部署基线滞后）。

## 批204d（2026-12-05 22:15 · zcode-包工头（套餐））——TOFU 等待期保护（点信任后卡好久根治）

**根因（真机实锤+代码行号）**：relayConnect 的 failTimer 3000ms 强杀（mobile_app.js 旧 2105 行）vs RelayBridgePlugin.openTlsWithTofu 最长等用户点信任 120s——弹窗期间回环 ws 一直 CONNECTING，3 秒被 JS 掐死且 BRIDGE.fails++；满 3 次直接关桥回退直连（自签=系统必拒）→ 永久卡死。这同时解释了今晚两症状：点完信任卡 30s+（3s 掐死后等 30s 退避重连）与上一轮「清数据后才弹信任」（桥被自动关死）。

**修法（最小改动，不动状态机）**：桥开启时 3s 超时先查原生 trustState（RelayBridgePlugin 新增方法：pending=弹窗未决/known=已信任）——弹窗未决=不掐 ws 不计失败，转 800ms 轮询等待（上限 130s）；信任保存后同一条 ws 即刻通（3s 兜底原地重连防 socket 已废）；横幅等待期说人话「首次连接：请在手机弹窗里点「信任」——点完就自动连上」；真失败路径原样保留（3s 快速失败、fails>=3 关桥语义不丢）。

**验证**：node --check 过；三源同步一致；tests/test_tofu_wait_anchor.py 8/8（防回流锚：等待期不掐 ws/信任后原地重连/横幅人话/真失败路径保留/onopen+onclose+轮询三处清态）；手机端相关套件 145 passed；出包 v1.0.4.10（四闸+闸五 PASS，sha256 c3597fc9…c56108，解包 trustState 进 dex＋JS 四特征码命中）。

**挂账（如实）**：真机效果需老板装 v1.0.4.10（覆盖安装 versionCode 1050）再验一次：首连弹信任→横幅应显示「等待点信任」人话→点完信任秒级连上（不再卡 30s+）→ 杀 App 重开自动连。若还慢，下一嫌疑=桥 start() 到回环监听的建桥耗时（本轮未动）。

## 批204e（2026-12-05 22:30 · zcode-包工头（套餐））——扫码到弹信任卡很久根治（领养不再整页 reload）

**根因（行号）**：adoptRelayPayload 成功后 setTimeout 800ms → window.location.reload()（旧 2379 行）——reload 重跑 CHAIN 串行加载（libsodium.js 1.3MB 解析＋jsQR＋core＋mobile_app.js）＋全套初始化，然后才开始 relayInit→bridgeEnsure→连接→TLS→弹信任。中端机全程十几秒（「黄花菜都凉了」）。服务端日志已证连接后全程快，慢全在 reload+初始化。

**修法（最小改动）**：领养成功就地灌配置（RELAY.on/url/deviceId/accountId 六字段＋清 degraded/reconnectFails/lastErr/protoMismatch＋BRIDGE.loopBase=null 失效重建旧桥）→ relayInit() 立即连。凭证函数（relayToken/relayTtl/identityCred）本就即时读 localStorage，零缓存障碍；首次配对本就未连接，批197 零断层规则不适用。顺带修 rcFailOld 加 RELAY.ws!==ws 守卫（旧连接残留 failTimer 不许污染新连接失败计数）。

**验证**：node --check 过；三源＋intermediates 四份一致；新增锚 2 条（领养禁 reload+就地 relayInit+旧桥失效；残留定时器守卫）；配对门锚/TOFU 锚/手机端全量复跑绿。出包 v1.0.4.11（四闸＋闸五 PASS，sha256 见回执，解包确认 reload 已移除+就地领养在包）。

**挂账（如实）**：真机效果需老板装 v1.0.4.11 再验：扫码→弹信任应秒级（不再十几秒）；点信任→秒连（批204c 修复已在本包）。若弹信任前仍有秒级等待，剩余耗时=页面首次 CHAIN 加载（属 App 启动固有，非配对流程）。

## 批204f（2026-12-05 22:45 · zcode-包工头（套餐））——重连可操作提示＋启动提速（一次改全，v1.0.4.12）

**① 重连横幅可操作（老板令：不许只给文字让他进设置）**
- 横幅常显「立即重连」按钮（重连/断连态出现；版本不匹配/等待信任态不给——重连无意义）：点击清退避立即试＋后续 15s 快梯
- 连接状态本就常显于聊天页顶部横幅＋状态灯，本轮补上「可操作」半边

**② 启动提速三刀**
- 加载链重排：core(7KB)+mobile_app(274KB) 先行=界面秒活；libsodium(1.3MB 解析最重)+jsQR(扫码才用) 后台加载（mobile.html CHAIN＋__XJ3_BOOT_PENDING_SODIUM 信号旗）
- relayInit 等待环：sodium 未就绪时 300ms×133 轮询等待，不再永久停用中继
- TOFU 预热：扫码领养后立刻开一条裸 ws 触发原生「信任」弹窗（弹窗在 TLS 层不需要加密库），sodium 解析与用户点信任并行走；真连接 onopen 时关探针
- 实测（本机 Chrome headless A/B，各 3 次取最优）：UI 就绪（mobile_app.js 执行完成）60ms→38ms；手机上 libsodium 数秒级解析被移到「界面已就绪、用户正在看横幅/点信任」期间，体感差=启动可见等待整段消失（真机数字如实挂账）

**验证**：node --check 过；三源+intermediates 同步；tests/test_tofu_wait_anchor.py 增 6 锚共 14 全绿；手机端全量 164 passed；出包 v1.0.4.12 四闸＋闸五 PASS（sha256 8d59dd00…4a5ec2，解包确认新链序/横幅钮/等待环/预热全在包）。

**挂账（如实）**：真机端到端数字未测（需老板装 v1.0.4.12 验一次：开 App 界面应立即出现；断连横幅上应有点了就走的「立即重连」；扫码→弹信任应在 1-2 秒级）。桌面计时数字偏小是本机 SSD+桌面 CPU 所致，手机差距会放大。

## 批204g（2026-12-05 22:55 · zcode-包工头（套餐））——桥 wsBase http→ws 致命 bug（秘书 CDP 实锤）

**根因**：RelayBridgePlugin.java:138 返回 wsBase=http://127.0.0.1:<port>（违反同文件 80 行注释契约），mobile_app.js:2103 只换 https:→ws: —— new WebSocket('http://…') 构造器直接抛异常 → 桥从未成功过一次 → TOFU 弹窗永不触发 → 3 次失败自动关桥回退直连 → 自签被拒 → 「一直重连不弹窗卡很久」全部说通。
**修**：①Java wsBase 改 ws://127.0.0.1:<port>（:138）②JS 抽 normalizeWsUrl 纯函数（http/https 都归一 ws:+尾斜杠剥离），relayConnect 与 TOFU 预热探针两处调用点全改用＋挂 __xj3Mobile 导出。
**锚**：tests/test_bridge_ws_url.py 5/5（Java ws:// 形态/旧 http 形态绝迹/两调用点/导出在位/node 桩四输入归一化断言）；领养链运行时锚按 204e 新语义更新（reload==0＋register 帧真发出，harness 补 sodium/WS 桩）；手机端全量 203 passed。
**出包**：v1.0.4.13 四闸＋闸五 PASS（sha256 5f1d6d04…df00280）；解包 dex 实锤 ws://127.0.0.1: 在、http 残留无；JS/HTML 十项特征码全中（含 204e/204f 全部改动）。
**挂账（如实）**：真机上「确实见过 TOFU 弹窗」与「桥从未成功」存在张力——疑为回退直连在特定机型的行为或更早版本的直接路径，秘书将在模拟器用修复版复测给出定论；真机最终体验仍需一次验证。

## 批204h（2026-12-05 23:05 · zcode-包工头（套餐））——桥异步启动时序竞态修复（第三个根因，v1.0.4.14）

**根因（模拟器 CDP 实锤）**：bridgeEnsure 同步调 start 不等 Promise；relayConnect 也不等——领养/冷启动后的首次连接必走直连，被自签证书拒 → fails++ → 3 次关桥 → 永久卡死。桥本身（RelayBridge.start 单调）是好的，只是连接没等它。
**修**：①bridgeEnsure 改返回 Promise（已有 loopBase 直接 resolve；并发去重走 BRIDGE.starting）②relayConnect 重构：bridge 开启且 loopBase 空时先等 bridgeEnsure（2.5s 兜底超时=走直连并如实报错「桥启动超时」），socket 打开逻辑抽 rcOpenSocket(bridgeLoop)③领养路径 bridgeEnsure().then(relayInit)——就绪后才连，首连即走桥弹信任。
**测试**：tests/test_bridge_ws_url.py 7/7（新增 BridgeTimingAnchors：静态锚＋node 桩场景——Capacitor 桩 200ms 异步启动，断言首连 url[0]=ws://127.0.0.1:17613/ws、全程零直连尝试、桥未被关死 xj3_bridge=1）；手机端全量 216 passed。诊断过程踩坑两条已记录：extra_footer 在脚本装载期立即执行（快照须包 setTimeout）、driver 拼进 prefix 会在 HARNESS 前执行。
**出包**：v1.0.4.14 四闸＋闸五 PASS（sha256 见回执；解包 dex ws:// 在、rcOpenSocket/超时文案/领养等待环全在包内）。
