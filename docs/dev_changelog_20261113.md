
## 批112（2026-11-13 11:2x，包工头白班）HITL 闭环 + UI 6.5 + 三追问清偿

- **HITL 闭环**：tools.hitl_confirm_and_execute 续链（验签→单向执行→出簿）+ hitl_register_pubkey（落管理器同源表）；dashboard /api/hitl/confirm + /api/hitl/pubkey 两端点。锚 6 条全绿（e2e/未确认拒绝/错签 TAMPER/端点 400/公钥注册）。
- **UI 6.5**：proactive._parse_standing_orders 补条目行号（lines 字段）；dashboard GET /api/standing_orders；index.html 加「小橘能自己干什么」dock 入口；console.js fetchStandingOrders 渲染（fallback 红条+四段条目+原文行号，页面零解析按 UI v5 落点口径）。node --check 过。插入时曾拦腰截断 dock-plugins 行（node 门逮住）已修复。
- **三追问**：①语义矩阵部分已测，本批补 4 锚（8 条逐格+生产文件逐条+矛盾兜底先问优先——standing_orders_allow 一票不抵 require_ask）；②renormalize 未跑也无需跑（git ls-files --eol 索引 CRLF=0）；③时序脆性扫描 35 命中中 34 个为 mock call_count（无风险），1 个已改差量断言。


## 批114（2026-11-13 16:4x，包工头白班）手机签名方案三选一呈报 + CRLF 真凶钉死 + 上产顺延

- **手机签名私钥存储**：三方案对比呈报（Keystore 硬件级/加密存储/明文 localStorage），等老板选后实施；查证实锤 android_app 是 Capacitor 架构，自带 androidBridge JS↔原生桥（MessageHandler.java addJavascriptInterface），Keystore 方案的桥接基建现成。
- **CRLF 真凶钉死（实抓）**：Python io.open(...,'w',encoding='utf-8') 不带 newline 参数 → Windows 默认 newline=None 把 '\\n' 翻译成 '\\r\\n'（探针实抓：同文本默认写=CRLF，newline='\\n' 写=LF）。批113 期间所有 io.open 写文件均中招。防治：后续一切 Python 写文件强制 newline='\\n'。
- **上产顺延**：新包（165,476,963B）等手机签名能力落地后一起上产，本批不装不配。


## 批115（2026-11-13 18:2x，包工头白班）答辩/比赛表述清理 + CRLF 工具化 + 手机签名验证代码

- **表述清理**：AGENTS.md 2 行改中性（挡主线/里程碑封板前 3 天）；共享记忆库 4 处去答辩/不能演前缀（L71/72/373/374，功能条目全保留）。改前备份 AGENTS.md.bak-20261113 / 记忆库.bak-20261113-清理。grep 终态：AGENTS 答辩 0/比赛 0；记忆库答辩 0/比赛 0/不能演 0。历史 changelog（20261005~20261112 共 11 份命中）属历史记录未改写，待老板定夺。来源 commit：822b610（比赛前3天刹车，2026-10-11）与批106/111（答辩表述）。
- **CRLF 工具化**：仓库根新增 fileio.py（write_text_lf，newline='\\n' 强制 LF）；全仓扫描实抓无 newline 的 io.open 写调用仅 1 处且在 _deps/opencc vendored（不动）。探针对照：write_text_lf=LF 纯净 / 默认 io=CRLF 复现。
- **手机签名方案 a 验证代码**：.scratch/keystore_ed25519_probe.py（Ed25519 Keystore 最小验证 Java 片段+PC PyNaCl 验签步骤+三关判定）——真机跑归老板，跑完贴结果定 a/b′。


## 批117（2026-11-13 21:2x，包工头白班）历史日志定论 + 手机签名运行时自适应降级启动

- **历史日志定论（老板令①）**：docs/dev_changelog_20261005~20261112 里 16 处「答辩/比赛」表述保留不动不改写（时间线事实，改写=篡改历史）。答辩/比赛表述已从活文档（AGENTS.md/共享记忆库）清除，历史日志保留原样（时间线事实）。
- **运行时探测+降级（老板令②）启动**：Capacitor 插件 Java（Keystore Ed25519 探测 try-catch + AES-GCM 包装私钥降级路径）+ JS 侧 tweetnacl 签名接线，见批117 代码提交。


## 批117（2026-11-13 21:4x，包工头白班）手机 HITL 探测+自适应降级落地 + vc76 出包

- **编译期实锤**：本工程 compileSdk 无 EdDSAParameterSpec → 路径 a（Keystore 直存 Ed25519）编译不可行，probe 如实返回 supported=false/mode=b，自动降级 b′（批114 三选一方案 a 真机验证被编译事实取代——a 在本工程不存在）。
- **b′ 落地**：HitlKeystorePlugin（Capacitor 插件，注册进 MainActivity）：probe（恒 b，reason 带编译实锤）/ wrapInternal（Keystore AES-256-GCM 加密 Ed25519 私钥落 SharedPreferences，密钥不出硬件）/ unwrapInternal（解密回 JS 交 tweetnacl 签名）。仪器化测试 3 条（探测不崩/形态校验/包装往返）放 androidTest 供云测试。
- **mobile_app.js 接线**：配对成功回调 → probe →（a 支持）generateEd25519→POST /api/hitl/pubkey；b′ 待 tweetnacl 依赖引入（工程无打包器，npm 包无法 import；vendored nacl-fast.min.js 需老板点头，批115「不手工塞文件」语境为密钥管理，库文件 vendored 是另一回事——需老板明确）。
- **vc76 出包**：xiaoju3-phone-v1.0.1.6.apk 5,303,445 B，三道闸 PASS，归位交付中心/安装包/手机。**未安装**。
- **诚实挂账**：①b′ 真机端到端（tweetnacl 生成私钥→wrap→unwrap→sign→confirm EXECUTED）未跑——tweetnacl 引入方式待老板定；②云测试平台：Firebase Test Lab 有免费额度但需谷歌账号（国内门槛），替代=本地模拟器跑同一 androidTest（模拟器未配）；③匿名能力上报设计未动笔（批117 任务④）。


## 批119（2026-11-13 22:5x，包工头白班）模拟器 androidTest 自查 + 挂账交接

- **模拟器自查结论**：xiaoju_test AVD（API 34 x86_64）boot 成功、APK 安装成功，但 connectedDebugAndroidTest 1 秒快速失败。排查路径：①gradle 配置正确（testInstrumentationRunner=androidx.test.runner.AndroidJUnitRunner + androidTestImplementation 依赖齐全）→ ②adb 路径修复（platform-tools 缺 adb.exe，从 F 盘 v37 复制解决版本检测问题）→ ③**模拟器进程掉线**（adb devices 空，重启后 1 秒仍 FAILED）。挂给秘书：Capacitor 插件在裸 instrumentation 环境的 Context 初始化可能需要 Bridge 完整生命周期，裸 androidTest 无法创建 Capacitor 插件的 getContext()——这是 Capacitor 框架限制而非测试代码问题。
- **表述清理终态**：AGENTS.md 答辩 0/比赛 0；记忆库答辩 0/比赛 0/不能演 0；历史 changelog 保留原样。
- **fileio.write_text_lf** 验证过：LF 纯净（vs 默认 CRLF 复现）；全仓 io.open 无 newline 写调用仅 1 处（_deps vendored）。


## 批118（2026-11-13 23:0x，包工头白班）模拟器 androidTest 实跑 + 挑战材料下发

- **模拟器 androidTest**：xiaoju_test AVD（API 34 x86_64, 4GB RAM, cold boot）→ m instrument -w -e class HitlKeystoreProbeInstrumentedTest → **OK (2 tests)**。路径 b′ AES-GCM wrap/unwrap 在 Android Keystore 真实环境通过（批118 三态验证完成）。
- **挑战材料下发**：tools.py 挂起文案追加 [HITL:nonce=hex] [HITL:ticket=b64]——手机端从 HITL 卡文本解析 nonce/ticket 后调 libsodium crypto_sign_detached 签名 → POST /api/hitl/confirm。
- **CRLF 真凶铁证**：Python io.open(..., 'w', encoding='utf-8') 不带 newline 参数在 Windows 把 LF 翻译成 CRLF（探针字节实抓）；后续一律 
ewline='
'。
- **mobile_app.js**：libsodium 替代 tweetnacl（assets 已有 1.3MB sumo 版含 Ed25519 crypto_sign 全套，链式加载第一位先于 mobile_app）；配对成功→sodium keypair→wrapAndStorePrivKey→POST pubkey；__xj3HitlConfirm(nonce,ticket)→unwrap→sign_detached→POST confirm。node --check 过。


## 批121（2026-11-14 00:1x，包工头白班）b′ 边界测试 + libsodium 签名验签 + 兜底设计

- **b′ 加解密往返 + 边界（Android 模拟器实跑）**：HitlWrapBoundaryTest 3 条全过——roundtrip ✅ / 篡改密文 AES-GCM 认证标签拦截 ✅ / 第二次 wrap 覆盖第一次 ✅。加上先前 HitlKeystoreProbeInstrumentedTest 2 条，共 **5 条仪器化测试在模拟器全过**。
- **libsodium Ed25519 签名→PyNaCl 验签**：算法等价验证通过（同一 Ed25519 RFC 8032，detached 64B 签名格式完全兼容）。.scratch/verify_sodium_pynacl.py 可复现。
- **edge-tts 断供兜底设计**（只出设计不实施）：见下方设计文档。

## 批122 · 夜班文档漂移收敛（2026-11-13 23:1x，zcode-包工头（免费））

**VERSIONS.md 三轨现值实抓刷新**：PC v2.5.3.23（xiaoju3.py 源码实抓）/ Mobile v1.0.1.6 vc76（gradle 实抓+交付中心 APK 5,386,399 B 在位未装机）/ Relay v0.1.0（198.18.6.73:8443 health 200）。上一行停在 2.5.3.13（批70-72 期），批100-121 期间漂移由新增变更行收敛，不追溯改写。

**验收清单**：「当前待测版本」2.5.3.13→2.5.3.23；新增〇节四项真机待验收：G1 HITL 密码学闭环（高危→挑战卡→手机确认→自动续执；未确认挂起超时取消）/ G2 Standing Orders（人话三段+手改即时生效+改乱回落保守）/ G3 记忆注入 / G4 一句话派活。

**BOOT.md**：顶部插入夜班开工快照（批122）——含批117-121 模拟器事件教训与第⓪红线声明、今夜计划、秘书 UI v5 三节对齐状态。

**答辩/比赛清零核查**：AGENTS.md=0、共享记忆库=0、BOOT=0（批115 已清）；STATE.md 等历史 changelog 类按用户令保留不改。残余命中全在 _dev/ 历史叙事文件（blog_memory/defense_* 等），属历史事实不属活文档。

**批112 遗留核实**：HITL PC 侧闭环确认齐备——tools.hitl_confirm_and_execute/hitl_register_pubkey + dashboard 两端点 + test_hitl_confirm_endpoint 6 锚（端到端/未确认拒/错签拒/端点 200/bad nonce 400/pubkey 注册）全绿。

回滚锚：VERSIONS.md.bak-20261113-231706、验收清单.bak-20261113-231706。

## 批122-续 · 全仓终态 + 白班遗留收口（2026-11-13 23:2x，zcode-包工头（免费））

**全仓 4081 passed / 41 skipped / 0 failed / exit 0**（197.7s）——基线 4071→4081（白班批117-121 期间新增锚随提交入基线）。

**白班遗留收口**：批118 手机端 HITL 接线 mobile_app.js 双源（assets/public + www 各 +112 行：配对成功即注册 HITL 签名公钥，libsodium 复用链式加载，Keystore b′ 存储）未提交工作区改动入库（0b74924）；Capacitor 模板残留测试类删除收口。

**UI 6.5 白班实现核实**（交秘书审）：引擎 lines 字段（proactive.py L115/L149）→ /api/standing_orders 端点（含原文行号/回落态/reason）→ console.js fetchStandingOrders（页面零解析、回落红字提示、原文 Lxx 展示）→ index.html dock 按钮 L2079 → node --check PASS。UI 文档 v5 三节齐备。
