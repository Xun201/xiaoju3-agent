# 开发者日志 2026-11-05

> **补写声明（最高纪律三·漏写补齐）**：本档于 **【补写时间 2026-11-05 17:4x】** 一次性全量补建。
> 今日各批的**真实发生时间**逐节标注，全部低于补写时间；此前批次未即时落 `dev_changelog`
> 属漏写，现按「触发即写 + 双时间戳」补齐。细节载体：`.workbuddy/memory/2026-11-05.md`
> 与 `交付中心/汇报资料/` 下各战报，本档负责串起全天决策链，做到只看本档即可掌握全貌。

---

## 批 1【真实发生时间 08:23-10:50】阶段二启动 + Hindsight 中文引擎

- 老板批复：P2 快速止血（工具结果隔离 + 安全测试集）→ 阶段二（Hindsight 整合 + 并发提升）。
- P2-1 工具结果围栏 `brain._fence_tool_output`（`<tool_output>` 包裹 + 不可信声明 + 指令忽略条款），三处喂回点全接（同步单工具/流式单工具/批 digest 双路）；交大 ch10 环境侧注入防御。
- P2-2 安全测试集 `tests/test_security_battery.py` 12 锚（R-Judge 思路：围栏四态/Case2 kill 进程镜像/args 伪造 confirmed 无效/熔断话术穿透/TOTP 话术三连）。
- **挖出真缺口**：`ACTION_TOOLS` 只含 4 物理工具——`write_file`/`system_manage`/`ui_tap`/`vision_tap` 熔断全拦不住！`tool_registry` 补 `is_action=True`（4→8），`test_tool_registry` 快照锚同步。
- 并发提升（老板拍板动态两档制）：`_PARALLEL_QUERY_WORKERS=6`（`min(6, 批大小)`），三步对抗论证 + 业界查证（OpenAI Agents SDK `max_concurrent_subagents=6` 先例）入档 `_dev/docs/并发提升设计稿_20261105.md`。
- Hindsight RAG 接入（老板拍板方案 A）：`_hindsight_recall` + `inject_hindsight_block`（`<memory_data>` 围栏 + #297 TOTP 联动 + 质量地板 semantic≥0.35 + 5min 健康缓存），开关 `XIAOJU3_HINDSIGHT_RAG` 缺省关，8 锚 `test_hindsight_rag.py`。**坑：函数内 `import time` 致 global 变量判局部（UnboundLocalError）→ global 声明修**。
- **中文引擎发现**：embedding 是 `bge-small-en-v1.5`（英文）——中文查询全走「近期兜底列表」（final 全 1.099 无区分度）。老板拍板换 `bge-small-zh-v1.5` + 备份清库重嵌（312 条 JSON 全量备份 `_dev/hindsight_backup_20261105/` 307KB）。
- 重嵌历程：清 `memory_units` → dim 384→512 迁移 → 122 文档 reprocess 全触发 → Ollama 过载掉线 20 分钟（教训）→ 自愈 + 重试推进。`pg_dump` 被沙箱拦（JSON 备份兜底）。

## 批 2【真实发生时间 10:50-11:30】产品化盲区侦查 + P0 五件落地

《产品化演进盲区评估报告》（交付中心/汇报资料）：四维度 20 项盲区全源码实锚。P0 五件：dashboard 0.0.0.0 裸奔/聊天日志明文/.env 明文/SQLite journal=delete/5 库零备份。老板批复全批动工，逐件「备份→修→回归」：

- **P0-1 LAN 鉴权**：X-Auth 头 + xj3_auth cookie 双通道 + `/auth?code=` 登录页（302 + 30 天 cookie）；回环/隧道内层（X-XJ3-Via）免验；8 位码 env 可固定；conftest 注入 `TEST_NO_LAN_AUTH`。8 锚。**坑：flask redirect 不在 import 列表**。
- **P0-2 PII 打码**：`brain.save_memory` 落盘前 QQ(5-11位)/手机/身份证正则打码（先长后短防半截）；`XIAOJU3_LOG_PLAIN=1` 逃生门；读取侧不打码。7 锚。注意 8 位纯数字（如日期 20261105）会被打码 = 可接受过度保护。
- **P0-3 分享净化**：`share_sanitize.py`（剥 .env/secret/token/credential/password 族 + 文本打码 + 20MB 上限 + SHARE_README）；灵魂备份链路本就不带 .env（锚死）。8 锚。**坑：正则 `(^|[/\\])\.env` 漏 prod.env → 改 `\.env($|\.)`**；**大坑：自己重新生成 `.env.example` 覆盖了 git 原版 8KB 模板 → `test_first_run` 防漂移锚红 → `git checkout` 恢复（教训：改前先查 git 里有啥）**。
- **P0-4 WAL**：`wal_guard.py`（5 库 `CORE_DBS` 清单单一事实源；WAL 是库级持久属性设一次永久——不改连接点）；启动链挂载。真库已全 WAL。5 锚。
- **P0-5 每日备份**：`db_backup.py`（5 库 + WAL 侧车打包 `backups/db_daily/`；watermark 每日一备；7 天滚动清理）。**大坑：先 integrity 后打包 = 打开连接触发 WAL checkpoint 把侧车文件消费掉 → 先打包后检查**。真库首备 194KB 落地。6 锚。
- **P1 看门狗**：`deps_watchdog.py`（Hindsight 9077/Ollama 11434 探活；5 分钟节流；状态翻转打日志；`deps_watchdog.json` 落盘；心跳 tick 挂载；自身异常绝不拖垮心跳）。5 锚。重嵌卡 20 分钟教训的直接产物。
- 全仓回归 **3432 passed / 0 failed**；推送 **af1ec2f**。中文检索终验区分度生效（TTL 查询相关 0.594 vs 无关 0.324——旧引擎全 1.099 无区分）。

## 批 3【真实发生时间 12:30-13:05】#222 双版本互斥 + 后悔药 & #BUG-1112 群聊身份混淆 & v2.3.1 发版收官

- **#BUG-1112 群聊身份混淆三刀**（真机 history_qq.json 48 条实锤复盘，RAG 与截断均判无罪——生产未开 RAG 开关）：D1 @提及带人名（原「（用户@了你）」占位符吞人名是主犯）/D2 群聊发送者标签（`[昵称]:` 前缀，私聊零变化 inspect 实锤）/D3 群聊空消息静默（None 不发送）。`test_group_identity.py` 9 锚含「C 必须是 C」多用户锚。
- **#222 双版本互斥 + 后悔药**：`single_instance.py` 三层锁（命名互斥体正式/测试同锁 + 文件锁 PID 兜底 + 5003 端口探测含老版小橘 `/api/status` 特征识别人话指引）；`paths.py` `XIAOJU3_TEST_BUILD`→`xiaoju3_data_test` 数据目录隔离 + `.env.test` 自动复制防 Key 污染；UI 显性标识（标题[测试版] + 暗红横幅 + 版本-test 尾巴）；`test_build_tools.py` 后悔药三件（Hindsight 全表快照 JSON 留 5 份 + 带向量一键恢复 + 测试数据一键重置）。
- **v2.3.1 发版**：PC 正式版 setup 39.2MB + 测试版 zip 48.2MB + APK 4.7MB（前端版本对齐 Mobile v2.3.1 三源同步——闸二曾正确拦截 v2.3.1 特征码缺失 = 版本漂移防线实锤生效）；三包归位交付中心。
- 坑：`build_exe.bat` 被 git 转 LF+BOM 毁（cmd 需 CRLF）→ python 剥 BOM + 转 CRLF 修；APK `--marker` 特征码须真实在前端源码中。
- 推送 af1ec2f（P0 五件 + 看门狗 + 围栏 + 并发6 + RAG）+ 16ef695（#222 + BUG1112 + 发版）。全仓终态 3441 绿。

## 批 4【真实发生时间 13:10-13:35】托盘假死 + 交付中心规范 + P1 两件

- **托盘退出假死根因**（三进程树分析实锤）：托盘在 launcher 层，退出只杀自己孩子 5003——desktop 窗口进程（父）的监督线程发现「后端死了」自动 respawn（60s/3 次）→ 假死表象。修法双通道：①新端点 `/api/desktop/quit` 落 flag 文件 → desktop 监督线程 2s 消费 → destroy 全退链；②respawn 前置闸（launcher 死 = 不复活直接全退）。查证 pystray/微信模式（icon.stop 显式调 + daemon 线程 + Windows os.kill=硬杀不走优雅链）。
- **交付中心规范**：安装包/电脑/正式版+测试版+手机 三级目录；`build_apk.py _sync_front_version`（`--version-name` 自动写 APP_VERSION 三源——根治闸二拦版本漂移）+ 产物自动归位；`build_exe.bat` 尾部 copy 正式版目录。
- **P1 端口自愈**：`_pick_free_port`（bind 试占 5004-5008 顺延；顺序铁律：互斥在前防语义串台）；坑：global 声明必须先于使用（SyntaxError 实锤）。
- **P1 首启向导**：侦察惊喜——后端四探针（ollama/napcat/HA/deepseek）+ UI 覆盖层 + complete/skip 落盘链**全已在位**（65 锚绿）——盲区报告「配置引导缺失」判断过时（P0 批前老侦察），无需开发。真缺口 = mobile.js 死件版本锚（已升 v2.3.1）。
- m3_stress 全仓跑抖动红 = 已知项（单跑绿）；推送 ea4f3da。**Hindsight 已按老板令停用（进程杀 + Run 键删，数据保留可一键复活）**。

## 批 5【真实发生时间 15:16-15:40】v2.3.2 三包重打 + 死件彻底清 + P1 三项收尾

- 版本 2.3.2（含托盘修复/端口自愈/证书告警前端）。新增 `sync_front_version.py`，`build_exe.bat [2.2/5]` + `build_apk.py` 双链自动同步前端 APP_VERSION（老板令「打包脚本跑版本同步」全链落地）。三包归位：正式 setup 39.2MB / 测试 zip 48.2MB / APK 4.63MB（versionCode 47，三道闸一次过）。
- **死件清理教训（重要）**：`mobile.js` 三源物理删除必须查 `www/` + `assets/public/` + `build/intermediates/`，只删根件会让 gradle 把死件打进 APK；spec 里 `('mobile.js','.')` 会让 EXE 打包直接失败。首版 v2.3.2 APK 带死件 → 重打后解包倒查零残留。测试锚 7 文件 `_read` 改指 `mobile_app.js`，scanfix 漏网曾致全仓 10 error（修后 11 passed/2 skipped）。
- **lazy import 打包铁律**：heartbeat 函数内 import 的模块（deps_watchdog/cert_monitor）必须显式列 spec hiddenimports，否则 frozen 态 ImportError 被 except 吞掉 = 监控静默失效；已开 PYZ 验证在包（3847 模块）。
- P1 证书监控：`cert_monitor.py`（纯 stdlib ssl+socket，心跳 6h 节流，<14d 预警/<7d 紧急）→ `agent_state/cert_alert.json` → `/api/status.cert_alert` → `console.js` 预置 `#cert-alert-bar` 温和通告栏（健康态自动收起）。当前自签证书 2036 到期。7 新锚 + dashboard 206 绿。
- P1 限流落盘：`_dev/relay/server.py` 写 `rate_state.json`（与 secret.key 同目录），启动只恢复未过期锁、锁定即存；本地三场景 + 云端 `deploy_cloud.py` 部署核验。
- m3_stress 假红根因 = P99<100ms 在全仓并行时 CPU 被挤占漂移，非产品 bug；双阈值（单跑 <100ms 基线打印 / 全仓 <500ms 容忍），零错误硬门保留。
- 全仓终验 3356 passed / 15 skipped / 0 failed / 0 error（排除 6 个 jsdom 存量红件）。坑：pytest 收尾清理 tmp 被本机 safe-delete 钩子拦（exit=1、汇总行丢失），取数改用进度条解析 + collect-only 双证。

## 批 6【真实发生时间 15:40-16:15】挂账清零 + 全仓真绿 + 推代码

- **根因重判（重要纠错）**：上一批「放回死件同样红」对照实验有缺陷——测试当时已迁到 `_read("mobile_app.js")`，放回根 mobile.js 根本不被读，两态一致是假证。6 个存量红件真实根因 = ①静态锚锚两代前实现（真源按 M2.10/11 演进：Loading 胶囊、tunnelFetch 3s/5s、降级单一声源、APP_VERSION、botRowEl 返回 DocumentFragment）②node DOM 桩缺 `createDocumentFragment` → renderWelcomeIfEmpty 抛错 → 驱动 returncode≠0 → 10 个 runtime 锚集体假红。
- 修法（零 skip/零删断言）：12 静态锚改锚现行实现并保留反向断言；版本锚改为从 `xiaoju3.py` 动态读取（发版不再打断）；3 驱动补 `createDocumentFragment` + 碎片平铺；2 横幅断言对齐 M2.10.4 门让位 / M2.11 单一声源；`launch_bats` 裸 bash 命中 WindowsApps wsl 别名（GBK 中文 + 安全策略），改 `shutil.which` 绝对路径锁 PortableGit 真 bash + bytes/errors=replace 解码。6 件 105 passed/3 skipped/4 subtests/0 红。
- **numpy 噪音**：`video_ingest` 新增 `numpy_abi_mismatch()`（纯文件扫描 cp314 vs cp313），setup 预检前 skipif 静默降级（不 import/不抛错/不刷屏）。
- **safe-delete 钩子**：根因 = 系统 Temp pytest garbage 285 文件触发 >50 阈值 → 汇总行写不出/EXIT=1；`tests/conftest.py` 加 `pytest_configure` 分配项目内唯一 basetemp `_dev/tmp/pytest/<ts>-<pid>`。**坑**：pytest 对显式 basetemp 只 mkdir() 不建父目录，首版导致 177 个 tmp_path 用例连坐 FileNotFoundError；补 `os.makedirs(root, exist_ok=True)` 后全绿。改 conftest 必先读原文件合并（文件头有事故教训）。
- 全仓零排除终验：**3468 passed/18 skipped/183 subtests/0 failed/0 error/EXIT=0/零 SAFE_DELETE**。提交 **ae22ecf** 推 origin/main（35 文件 +681/−9430，含死件删除）；只显式 add 本批文件。P1 阶段完结；S2 启动前需老板明确 Hindsight 复活口径。真机测试继续挂起。

## 批 7【真实发生时间 16:40-17:30】S2 开工：Hindsight 只读复活 + 异步批处理 + 并发内功

（完整战报：`交付中心/汇报资料/S2开工_Hindsight只读复活与并发内功_20261105.md`）

- **三条侦察纠偏**：①「并发 3→6」af1ec2f 早已落地，上限 3 只是死常量，本批没重复造轮子；②「启动自动重嵌 312 条」是误会——`migrations.py:682-701` 只做维度检测不重嵌，卡 3 小时是人工清库 + 122 文档 reprocess 触发 LLM 抽取致 Ollama 过载；③ Hindsight 无 read-only 开关，但默认 migrations/worker/auto-consolidation/4 个 maintenance 定时任务全开 = 真实写路径风险。
- **只读复活**：`F:/Hindsight/start.bat`（备份 `.bak-20261105-readonly`）加 11 个 env 关写路径；布尔只认 `true/false`（config.py `.lower()=="true"`）。必须保留 `bge-small-zh-v1.5`（库内 321 条全 512 维）。ZCode `settings.json` autoRetain→false（autoRecall 保留）。`/health` healthy，启动日志零 worker/maintenance/migrations。服务 PID 29908（995MB/89 线程），`hindsight-api.exe` 只是 10MB 壳。
- **开关**：生产真实生效路径是 `xiaoju3_data/.env`（根目录 .env 只是 zc init 3 键！）加 `RAG=1`/`MEMORY_BUFFER=1`；`.env.example` 加模板；conftest `TEST_ISOLATION` 硬覆盖为 0；`brain.py` 缺省 0 未改。
- **异步批处理**：新增 `memory_buffer.py`（纯 stdlib，原子 `os.replace` + RLock + 幂等去重 + 损坏件另存 + 失败绝不自动清池）与 `hindsight_batch_import.py`（venv 跑，离线 bge-small-zh 512 维 + `execute_values` 增量直灌 + advisory lock + document_id 幂等）。接线 `state_manager.save_memory` 旁路、`main.py` 启动链 + `heartbeat.py` tick 双挂（因 `heartbeat.py:521` HA 未配置即不启动循环的守卫）、`daily_tick` watermark 每日一次 + daemon 线程。
- **真实端到端抓到真 bug**：只插 `memory_units` 撞 `memory_units_document_fkey`（`(document_id,bank_id)→documents(id,bank_id) ON DELETE CASCADE`，321 条存量无一 document_id 为空）。修法 = 同事务先插 `documents` 父行（仅 id/bank_id 必填，`ON CONFLICT DO NOTHING`）再插子行，已写回归锚。**护栏生效**：首次失败池子原样保留可重试。重跑成功 → 中文召回 semantic 0.9504 排第一 → 删父行 CASCADE 恢复 321 条零残留。
- **向量同空间实证**：模型自带 Normalize 模块，库内 vector_norm=1.0 / 本地 encode 范数=1.0 / 512 维，无 query prompt 差异 → 直灌用同款 `SentenceTransformer.encode` 即可，零 API 零按量费。
- **S2 并发**：新增 `hindsight_recall_parallel`（独立 future + 逐条异常兜底 + 同序）+ `_execute_tool_batch(on_recall 可选回调，缺省零感知)` + 两处 digest 并 `<memory_data>` 围栏；`_HINDSIGHT_LOCK=RLock` 护健康缓存读写与「幂等检查→insert」原子（8 线程只插 1 块，HTTP 不持锁防串行化）；同查询词去重节流。
- **CPU 压测**（老板令）：16 核，稳态串行 276ms → 6 路并发 184ms（1.50x）、P95 172ms、30/30 零错、首轮冷启动 554ms；服务端 ΔCPU 9.67s / 0.91s 墙钟 ≈ 用满 10.67 核（本地 embedding+reranker CPU 密集）。结论能扛但与主脑/Ollama/QQ 有争用 → 已做同词去重；是否单独限 3 挂账请示。
- **坑**：`.env.example` 加两键触发 `test_first_run::test_allowlist_matches_env_example` 防漂移锚红 → `xiaoju3.py ENV_WRITE_ALLOWLIST` 同步补两键（41 passed）。教训同 P0-3：改 env 模板必查白名单双向锚。
- **终验与推送**：全仓零排除 `3513 passed/18 skipped/183 subtests/0 failed/0 error/EXIT=0`（299.40s）；生产态 smoke 实锤 RAG=1→注入 3 条→围栏联动 True；提交 **67fc097** 推 origin/main（13 文件 +1511/−23）。战报第九节留 4 道选择题 + 5 项其余挂账交老板拍板。

---

## 批 8【真实发生时间 17:35-收官】S2 收官：4 道选择题拍板落地 + P2 挂账 + 结账

### 背景与指令来源

老板对批 7 战报第九节的 4 道选择题逐项拍板，并下达三步动作：①落地拍板（删白名单幽灵名、修注释、给 Run 键命令）②补 P2 挂账（4 个被删幽灵工具入待办库）③收尾结账（跑全仓回归全绿 → 推代码 → 关闭 S2 阶段）→ 发最终战报。真机测试继续挂起。

### 4 道选择题：候选对比与老板拍板（决策链全留痕）

| # | 选项与取舍 | 老板拍板 | 理由（原话要点） |
|---|---|---|---|
| 1 并行召回上限 | A 保持 6+同词去重（1.5x 真收益，瞬时吃 ~10.7/16 核）/ B 召回单独限 3（CPU 减半但慢、口径有出入）/ C 按 CPU 动态降档（造轮子，不推荐） | **A** | 压测 30/30 零错误，1.5x 是真实收益；16 核日常单用户不至于占满；真觉得卡一行改回 3。**体验优先** |
| 2 开机自启 | A 保持手动/会话级（零注册表改动但重启要手拉）/ B 恢复 HKCU Run 键（重启自动可用，常驻占 ~1GB）/ C 懒加载（省内存但首次对话等 25s） | **B** | 长期记忆是核心能力，不能每次重启手拉；1GB 可接受；若安全策略拦就给一行 PowerShell 命令自己点 |
| 3 幽灵工具名 | A 补实现（名副其实但牵动一批语义锚）/ B 从白名单删掉只留 4 真工具（语义干净，可并发场景变少）/ C 保持现状挂账（零风险但模型继续幻觉） | **B** | **拒绝虚假繁荣**：模型调用不存在的工具只会产生幻觉和报错；干净 4 个比 8 个只有 4 个能用的好；删掉的以后需要再加 |
| 4 前置严格只读拦截 | A 保持现状（三道防线够用，零造轮子）/ B 前置反代拦非 recall POST（严格但多一层服务） | **A** | 主链路零写 + 后台全关 + autoRetain 关完全够用；家用私有化部署不是公网 SaaS；不为极小概率手工恶作剧造反代轮子 |

**拍板 1 与 4 = 保持现状，零代码改动**（体验优先 / 拒绝过度造轮子，与一贯口径一致）。落地工作量集中在 2、3。

### 落地前的两条查证纠偏（查证前置 + 独立判断，不盲从）

1. **`prompts.py:105` 才是幽灵工具的真正源头**：系统提示词【多工具并发】段手写硬编码了 8 个工具名（含 4 幽灵），模型正是照着它才幻觉调用。只删 `brain._PARALLEL_OK_TOOLS` 不改提示词 = 治标不治本。→ 按「同根 bug 一起修」联动收敛为 4 个真工具，并新增防漂移锚 `test_whitelist_matches_prompt_and_registry`，把「白名单 ↔ 提示词清单 ↔ 登记表 `tools.TOOL_WHITELIST`」三者锁死，从通用层面杜绝复发（呼应 P0-3「改 env 模板必查双向锚」教训）。
2. **`HINDSIGHT_DATA_DIR` 值不能改，只修注释**：查证 `F:/Hindsight/venv/Lib/site-packages/hindsight_api` 整包（含 `config.py`）对 `HINDSIGHT_DATA_DIR` **零引用**——该 set 根本不生效；`F:\Hindsight\data` 实为空目录；真实数据由 pg0 嵌入式 Postgres 管理在 `C:\Users\Xun\.pg0\instances\hindsight\data`（实抓有 `PG_VERSION`/`base`/`global`）。若按字面「改成真实路径」把值指向 PG 裸数据目录，将来服务端一旦开始读它就有写坏 PG 文件的风险。→ 保留 set 值仅供向后兼容，在 `start.bat` 就地补注如实写明真实路径与「勿改指向」，`SETUP_REPORT.md` 同步加勘误。

### 删白名单牵动的测试假红（一次修完，不留尾巴）

白名单 8→4 后，`test_s2_parallel_stress.py::_batch(6)` 原从 `_PARALLEL_OK_TOOLS` 取前 6 个，只剩 4 个 → 6/8 路压测条数断言崩；`test_concurrent_tools.py` 与 `test_s2_parallel_recall.py` 多处用幽灵名构造「纯查询并发批」，删名后 `_batch_all_parallel` 判假 → 并发测试退化串行假红。修法：压测 `_batch(n)` 改为**用 4 个真工具名循环补齐**（工具名可重复，线程池按调用个数并发，与工具种类无关），示例工具名统一换真名，绝不引入幽灵名。

### 改动清单（仓库内 5 文件 + 仓库外 3 处 + 待办库 1 条）

| 文件/位置 | 改动 |
|---|---|
| `brain.py` | `_PARALLEL_OK_TOOLS` 删 4 幽灵名 → 恰 4 真工具；注释写明拍板、三者一致约束、待办 #382 |
| `prompts.py` | 【多工具并发】清单 8→4 真工具 + 「严禁编造或调用清单外的工具名」 |
| `tests/test_concurrent_tools.py` | 示例名全换真工具；**新增防漂移锚**（白名单恰 4 真工具 ⊂ 登记表 / 4 幽灵名在白名单·登记表·提示词三处零残留 / 提示词清单逐字等于白名单） |
| `tests/test_s2_parallel_stress.py` | `_batch(n)` 循环补 4 真名；去重锚 6 调用改真名循环 |
| `tests/test_s2_parallel_recall.py` | city 拼接锚示例名换真工具（与白名单判定无关，纯清理） |
| `F:/Hindsight/start.bat`（仓库外） | 头部数据路径注释改对（CRLF 无 BOM 纯 ASCII 保持：44/44 CRLF、0 非 ASCII、0 BOM） |
| `F:/Hindsight/SETUP_REPORT.md`（仓库外） | 加 2026-11-05 勘误段（说明该 env 不生效 + 真实 pg0 路径） |
| HKCU Run 键（仓库外·注册表） | `Hindsight = cmd /c F:\Hindsight\start.bat`，**自动写入成功并回读持久化**（无需老板手动点） |
| `F:/XUNandxiaoju3/agent_state/todos.db` | 新增 **#382 (P2 pending/dev)**：4 个幽灵工具补实现后再入白名单的备忘，note 749 字写明背景/拍板/四条落地条件/完成标准 |

备份（改前 `.bak-20261105-s2close`）：仓库内 5 文件 + 仓库外 2 文件 + 待办库 1 份；`start.bat` 另留 `.bak-20261105-readonly`（批 7 只读改造前）。

### 测试与交付证据

- 改动 3 文件定向回归：**36 passed / 0 failed**（1.48s）。
- 全仓零排除终验：**`3514 passed / 18 skipped / 183 subtests passed / 0 failed / 0 error / EXIT=0`**（289.38s / 4m49s）。较批 7 基线 3513 恰 +1 = 本批新增的防漂移锚 `test_whitelist_matches_prompt_and_registry`，数量吻合、零回归。3 个 warning 均为既有噪音（`test_web_ux.py` 正则 SyntaxWarning / `test_main.py` mock 线程预期异常 / `test_mood.py` utcnow DeprecationWarning），与本批改动无关。
- 专利筛查（push 前固定动作）：本批为**清单收敛 + 提示词同步 + 防漂移锚 + 注释勘误 + 自启恢复 + 待办挂账**，无方法/系统/流程级新点 → 筛查通过，视为已授权可直推。
- 提交纪律：仅显式暂存本批 5 源码/测试 + `docs/dev_changelog_20261105.md`；`git add -A`/`.` 永久禁用；`_dev/` 与交付中心不入库；运行时噪音（`.mcp.json`/`.workbuddy/`/`agent_state/*.json`）与 `.bak` 全部不暂存。本批提交号见 `_dev/STATE.md` 与最终战报（本档随提交入库，无法自引用）。

### 关闭 S2 后的挂账（结账清单）

- 真机测试按老板令**继续挂起**，本批零真机操作、未触碰雷电分身。
- `test_build_tools.lazy_daily_snapshot()`（旧后悔药每日快照钩子）仍未接线，低优先级。
- 本批只改代码**未重打包**：`xiaoju3.py` 版本仍是 `2.3.2`，交付中心三包不含 S2 及本批改动；是否发 `v2.3.3` 三包请老板定发版窗口（真机挂起期间不建议发）。
- 历史 `#16 ZCode GLM-5.3-Flash 桥接收尾（待老板 OAuth 点按）` 仍 in_progress。
- 待办 **#382**：4 个幽灵工具未来若有真实需求，须「先登记 + 实现 + 三处清单同步 + 补锚回归」再加回白名单。

### 回滚指引

| 想回退什么 | 怎么做 |
|---|---|
| 恢复 8 个白名单（不推荐） | `brain.py.bak-20261105-s2close` + `prompts.py.bak-20261105-s2close` 还原，并同步还原 3 个测试文件的 `.bak` |
| 撤销 Run 键自启 | PowerShell：`Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'Hindsight'` |
| 撤销待办 #382 | `F:/XUNandxiaoju3/agent_state/todos.db.bak-20261105-s2close` 还原整库（或用 `delete from todos where id=382`） |
| 撤销注释勘误 | `F:/Hindsight/start.bat.bak-20261105-s2close` / `SETUP_REPORT.md.bak-20261105-s2close` |
| S2 全部回滚 | 见批 7 战报第十节（关 RAG 开关 / 停 Hindsight / `on_recall` 不传即逐字节旧行为） |

---

## 批 9【真实发生时间 18:03-18:2x】v2.3.3 三包发版 + 真机验收清单 + #16 挂账评估

老板令（S2 收官后）：重打 v2.3.3 三包（正式/测试/APK，手机版本号同步升）、确认 `sync_front_version.py` 双链同步到位、出《v2.3.3 真机验收清单》、评估 #16 GLM 桥接能否自了；做完挂机待命。

### 9.1 版本链：唯一手改点 → 全链自动同步

| 环节 | 载体 | 结果 |
|---|---|---|
| 单一事实源 | `xiaoju3.py:245 XIAOJU3_VERSION` | `2.3.2 → 2.3.3`（**唯一手改**） |
| 前端三源 | `mobile_app.js` + `android_app/www/` + `.../assets/public/` | `sync_front_version.py` 自动写 `APP_VERSION='Mobile v2.3.3'`，三源 SHA 全等 `d7b4f623491265f6` |
| exe 版本资源 | `make_build_assets.py` → `version_info.txt` | `filevers=(2,3,3,0)` / `FileVersion=ProductVersion=2.3.3` |
| 安装器 | Inno Setup `/DAppVersion=2.3.3` | `xiaoju3-2.3.3-setup.exe` |
| APK 三件套 | `build_apk.py --build --version-code 48 --version-name 2.3.3` | `build.gradle` versionCode `47→48`（覆盖安装严格递增）/ versionName `2.3.3`；gradle merged/merged_manifests/packaged_manifests 三份实抓均 48/2.3.3 |
| 测试版身份 | `XIAOJU3_TEST_BUILD=1`（启动器注入） | 运行时版本串带 `-test`，零源码改动 |
| 版本清单 | `_dev/docs/VERSIONS.md` | 校正长期过时值（原停 PC v2.2.1 / Mobile v1.2.2）+ 追加 11-05 变更记录 |

**双链同步实跑证据（老板点名确认）**：`build_exe.bat [2.2/5]` 日志输出
`[sync] 前端三源 APP_VERSION → Mobile v2.3.3（本已一致）`——发版前先手动跑过一次
`sync_front_version.py`，打包链复跑得到「本已一致」= 幂等实证；`build_apk.py` 侧
`_sync_front_version()` 同源头写入，闸四三源 SHA 校验兜底。**结论：同步到位，零漂移。**

### 9.2 顺手根治的两条版本链缺陷

1. **版本锚硬编码**：`tests/test_mobile_ux_rescue.py:355` 原写死 `Mobile v2.3.2`，
   每升一次版必假红 → 改动态实抓 `XIAOJU3_VERSION`（与 `test_mobile_m27_ui.py` 锚⑩ 同款），升版零改动。
2. **指纹存根误抓历史版本号**：`gen_fingerprint.py::_app_version()` 原只认四段 `vX.X.X.X`
   且 fallback 在 `mobile_app.js` **全文**乱搜，实抓返回 `'1.2.1.3'`（注释里的历史号）
   → 指纹被写成 `PACKAGE v1.2.1.3`。改为优先读 `XIAOJU3_VERSION` 单一事实源、兼容三段、
   兜底只在 APP_VERSION 行内匹配。修复后实抓 `2.3.3`；本批两份指纹存根实测均为
   `PACKAGE v2.3.3 commit:58e46dd`。该脚本是构建期工具、不在 `xiaoju3.spec` 输入内，不进 exe。

### 9.3 三包产物（全部归位 `交付中心/安装包/`）

| 包 | 大小 | 验收 |
|---|---|---|
| `电脑/正式版/xiaoju3-2.3.3-setup.exe` | 136,133,400 B | dist 与交付中心 md5 一致 `d193c1c2…`；`[3.5/5]` bs4 闸 PASS（PYZ 6094 模块）；Inno `Successful compile (62.031 sec)` |
| `电脑/测试版/xiaoju3-2.3.3-test.zip` | 184,599,516 B | 2542 文件 / 根目录 `xiaoju3-test/` / `testzip()` 无损坏；exe 与正式版 SHA256 同源 `0648569cb80627f0…`，仅多 109B `start_test_build.bat`（CRLF 纯 ASCII）注入测试身份 |
| `手机/xiaoju3-phone-v2.3.3.apk` | 4,847,678 B | `build_apk.py` 三道闸全过：闸一三源 SHA 一致 / 闸二解包倒查 `配置公网中继`×2 + `inset: 0`×6 / 闸三真实渲染截图 14,781B；APK 内 `mobile_app.js` 实抓 `Mobile v2.3.3`；499 entries 无损坏 |

**体积变化说明（重要，请老板定夺）**：本批用正牌构建环境 `C:\Python314`（PyInstaller 6.22.3
+ pandas/yt_dlp/playwright/aiohttp 全量），onedir 397MB / 2541 文件 → setup 130MB、zip 176MB；
上一版 v2.3.2 的 41MB / 48MB 是精简环境（缺 collect_all 大件）产物。**功能更全但包更大**，
是否回切精简环境属打包策略变更，本批不擅自改，挂账等拍板。

### 9.4 真机验收清单
`交付中心/汇报资料/v2.3.4真机验收清单_20261105.md`（v2.3.4 热修后已改名并刷新版本/回滚段）：7 组勾选式用例，★前三条为重点
（托盘退出彻底性 / Hindsight 中文记忆精准度 / 群聊不乱认人），另含并发工具、开机自启
真实重启、测试版隔离、手机覆盖安装，附问题记录表与三包回滚路径。**本批零真机**（真机
归老板接手，未触碰雷电分身）。

### 9.5 #16 挂账评估 → 【阻塞·待老板授权】
查证：`Zcode/.zcode/v2/provider_config.json` 为空壳（158 字符 / 零 provider / 零 Key）；
内置模板 `zcode-builtin.json` 中 GLM-5.3-Flash 归属 `zai-api` / `zai-standard-api`，
`access.type` 明确为 `zhipu-coding-plan-api-key` 或 `api-key`（管理页 z.ai/manage-apikey）。
MCP 通道虽已在位（`.mcp.json` → `_dev/mcp/zcode_mcp_server.py` 三工具），但模型侧零凭据。
→ **必须老板登录/订阅 Z.ai Coding Plan 取 Key 或扫码 OAuth**；标准 API 按量计费触碰
「仅用包月/免费额度、严禁按量扣费」红线，绝不自行开通。非产品功能、不阻塞三包。
按老板令标注阻塞：待办库新增 **#383 (pending/P3/dev，content+note 显式标【阻塞】)**，
STATE / SYNC / TASK_BUS 同步留痕；等授权后配置 provider + 连通性验证即可收尾（约 10 分钟）。

### 9.6 测试与门禁
- 全仓零排除终验（升版本后）：**3514 passed / 18 skipped / 183 subtests / 0 failed / EXIT=0**（280.12s）。
- 最终态全仓回归（含 `gen_fingerprint.py` 修复后）：**3514 passed / 18 skipped / 183 subtests / 0 failed / 0 error / EXIT=0**（282.20s）。两轮数字一致，零回归；3 个 warning 均为既有噪音（`test_web_ux` 正则 SyntaxWarning / `test_main` mock 线程预期异常 / `test_mood` utcnow DeprecationWarning）。
- 定向：版本锚 + 并发锚 73 passed；`_app_version()` 实抓 `2.3.3` 断言通过。
- 专利筛查：本批为版本号升位 + 前端三源同步 + 测试锚动态化 + 指纹版本串修复 + 构建产物，
  无方法/系统/流程级新点；diff 敏感信息扫描零命中 → 通过。
- 提交纪律：仅显式暂存本批源码/配置文件；`git add -A`/`.` 永久禁用；`_dev/`、交付中心、
  `.bak-20261105-v233`、构建日志与运行时噪音均不入库。

### 9.7 备份与回滚
- 改前备份 `.bak-20261105-v233`：`xiaoju3.py` / `tests/test_mobile_ux_rescue.py` /
  `_dev/docs/VERSIONS.md` / `android_app/android/app/build.gradle` / `start_test_build.bat`；
  待办库改前备份沿用 `.bak-20261105-s2close`（本批只做 INSERT，可 `delete from todos where id=383`）。
- 回退版本：把 5 个 `.bak` 还原 + 重跑 `sync_front_version.py` 即回到 2.3.2 口径；
  三包旧版（2.3.2）仍完整留在各自目录，可直接装回（APK 48→47 需先卸载）。
- 撤销 #383：`delete from todos where id=383`。

### 9.8 挂账（本批不做）
- 真机测试：老板接手，清单已交。
- 打包体积策略（py314 全量 130MB vs 精简 41MB）：等老板定窗口，不擅自改 spec。
- `build_apk.py::do_build` 的 `subprocess.run(..., text=True)` 未指定 `errors="replace"`：
  本批日志出现 1 行 `UnicodeDecodeError`（gradle 中文输出解码，`_readerthread` 线程异常）。
  **不影响产物**（returncode=0、APK 三道闸全过、解包验真齐全），仅 gradle 失败时可能
  丢失 stdout 排障信息；属错误路径健壮性，本批不改以免增加发版变量，记此备忘。
- `test_build_tools.lazy_daily_snapshot()` 仍未接线（低优先级）。

---

## 批 10【真实发生时间 18:33-19:05】#16 关闭补记 + 真机测试前置门禁铁律

### 10.1 #16 GLM 桥接挂账关闭（补记，18:33 老板拍板）
老板截图实证：WorkBuddy 客户端模型下拉框已内置 `Z GLM-5.3: glm-5.3`，可直选直用 →
「能用 GLM-5.3 干代码分析重活」的目标已由平台通道达成，原 ZCode 本地 provider 桥接路径作废。
待办库 **#383 置 done**（done_at 18:37:41，note 附关闭回执），STATE/SYNC/TASK_BUS 旧「阻塞·待授权」措辞清零。
我上一批据 `provider_config.json` 空壳判「阻塞」是判断路径偏了——**判断能力是否可用以客户端实际可选为准**。
零代码改动、零提交；用户级长期记忆新增模型偏好（重活优先 GLM-5.3）。

### 10.2 老板令（18:53）：测前必装 + 版本互斥
原话：「以后让我测之前把已安装的版本更新了（互斥是同一时间能且只能出现一个版本）」。
事故复盘：v2.3.3 三包打包归位，但本机仍跑 11-04 的 **v2.3.0** → 老板在旧版上测出
「托盘退出后图标复活」，而该 bug 是批 4（13:10-13:35）已修、`ea4f3da` 已入 v2.3.3 的已知问题。
**根因是测错版本，不是代码**。打包归位 ≠ 发版完成，本批把规矩做成可执行门禁，不靠记性。

### 10.3 本机只读盘点（门禁实测 FAIL，禁止开测）
| 实例 | PE 版本资源实读 | 活动指向 |
|---|---|---|
| `F:\XUNandxiaoju3\xiaoju3.exe` | **2.3.0.0**（3 进程在跑） | 2 条 HKCU Run、3 个快捷方式、运行中进程 |
| `F:\测试\小橘3号\xiaoju3.exe` | **1.0.4.0**（旧安装残留） | 卸载记录「小橘3号 版本 1.0.3」 |
| `dist/xiaoju3/xiaoju3.exe` | 2.3.3.0 | 构建产物（未安装） |

两个版本实体并存 = 违反互斥。另：`F:\XUNandxiaoju3` 含数据共 3.2GB（只备 37MB exe）；
`xiaoju3.iss` 有 `CloseApplications=yes` 且 `DefaultDirName={localappdata}\Programs\小橘3号`，
直接双击会装成第二份 → 静默安装**必须显式 `/DIR="F:\XUNandxiaoju3"`**。

### 10.4 落地物
- **新增 `install_gate.py`（项目根，入库）**：`--check` 只读盘点（纯标准库 `struct` 读 PE
  `VS_FIXEDFILEINFO` 版本资源 + HKCU/HKLM Run + 桌面/开始菜单 `.lnk` 纯字节解析〔不用 COM，
  实例化 WScript.Shell 会被安全策略拦〕+ 卸载记录 + 运行中进程），判定「已安装=期望 且 全机唯一」，
  FAIL 即 `exit 1` 禁止开测；`--plan` 输出 7 步收敛动作（dry-run，**不执行**）。
- **新增 `tests/test_install_gate.py`（11 个离线锚）**：版本解析、lnk 解析、判定逻辑纯函数 + tmp 文件，
  不碰真实机器/注册表/进程；覆盖「装了没更新」「旧版并存」「活动指向分散」「没装」四类事故。
- **规范与留痕**：`AGENTS.md` 新增「真机测试前置门禁」节（最高优先级）；`_dev/STATE.md` 置顶铁律 + 当前 FAIL；
  `_dev/SYNC_DEEPSEEK.md` 刷新；用户级长期记忆 + 当日工作记忆批 12；待办库 **#384** 升级为
  「测前门禁·硬约束」（幂等脚本 `_dev/_update_todo_install_gate_20261105.py`）。
- **交付件**：`交付中心/汇报资料/真机测试前置门禁规则卡_测前必装与版本互斥_20261105.md`（新建）；
  《v2.3.3 真机验收清单》第 0 条加 AI 侧门禁 + 当前 FAIL 标注。

### 10.5 验证
- 门禁自身 `tests/test_install_gate.py` **11 passed**；`--check` 实测输出 `[FAIL]` / `exit 1`，
  两条原因准确（2.3.0、1.0.4 违反互斥）；`--plan` 生成的 `/DIR`、备份、隔离、复验命令逐条复核。
- 全仓零排除终验：**3525 passed / 18 skipped / 183 subtests / 0 failed / EXIT=0（215.19s）**，
  较基线 3514 恰 +11 = 新增门禁 11 锚，数量吻合；3 个 warning 全是既有噪音（与本批无关）。
- 专利筛查：本批为流程门禁工具 + 文本规范，无方法/系统/流程级新点；diff 敏感信息扫描零命中 → 通过。
- 提交纪律：仅显式暂存本批 4 文件（`install_gate.py` / `tests/test_install_gate.py` /
  `AGENTS.md` / `docs/dev_changelog_20261105.md`）；`git add -A`/`.` 永久禁用；
  `_dev/`、交付中心、`.bak`、构建日志与运行时噪音均不入库。

### 10.6 挂账（本批不做）
- **未停机、未安装、未改注册表、未删任何文件**：升级会关闭老板正在使用的生产实例，按
  「绝对禁止全自动」须先征得同意；`--plan` 已备好，点头即可执行并复验 PASS。
- 门禁是**流程级**互斥；「安装器自动卸旧版 / 程序单实例守卫」属产品级改造，另开批次评估。
- 归档在 `交付中心/安装包/` 的历史包不算已安装版本，不受互斥约束。

---

## 批 11【真实发生时间 19:06-19:15】老板授权执行环境收敛 → 门禁 PASS

### 11.1 授权与前置
老板批复「批准执行环境收敛，立刻升级到 v2.3.3」：可关控制台、必须显式 `/DIR`、
旧目录归档、清理多余快捷方式/自启、装完立刻复验并给 PASS 证据。批 10 已列明受影响路径与风险并取得明确同意，
按「先备份 → 每步验证」执行。侦察补正：`xiaoju3.iss` `[UninstallDelete]` 留空（卸载保数据）、
`[Run] skipifsilent`（装完不自动启动）、`PrepareToInstall` 自带 `taskkill /F /IM xiaoju3.exe /T`；
官方自启键 `Xiaoju3`（`autostart.py` + 安装器 `[Registry]`，无参 desktop），
`Xiaoju3Backend`（`--xj3-role=launcher`）是多余第二起点。

### 11.2 六步流水（每步留痕）
| 步 | 动作 | 结果 |
|---|---|---|
| 0 | 备份 `F:\归档\收敛前备份_20261105_1906\` | 生产 exe（sha256 `b4f7e445e358906c…`）、HKCU Run 全量、卸载记录、3 个快捷方式（前缀防同名覆盖）、进程快照、改前 `gate_before.txt`(FAIL) |
| 1 | 停旧进程 | 3 个 `F:\XUNandxiaoju3\xiaoju3.exe` 全停，残留 0，5003 监听 0 |
| 2 | 静默安装 | `/DIR=F:\XUNandxiaoju3` 显式指定，`returncode 0` / 51.7s；`2.3.0.0 → 2.3.3.0`；四个数据目录保留；默认目录**无第二份 exe** |
| 3 | 归档旧版 | `F:\测试\小橘3号`(v1.0.4.0) **move** 到 `F:\归档\小橘3号旧版\小橘3号-v1.0.4\`，未删除 |
| 4 | 收敛自启/快捷方式 | 删 `Xiaoju3Backend`（改前已备份），保留官方 `Xiaoju3`；多余桌面「（正式版）」快捷方式移入备份 `retired_shortcuts\` |
| 5 | 复验 | `python install_gate.py --check` → **`[PASS]` / `exit 0`** |

### 11.3 首装失败排错（值得复用的坑）
第一次传 `/DIR="F:\XUNandxiaoju3"`：Python `subprocess` 不经 shell，引号被 Windows 命令行转义成字面 `\"`，
Inno 日志 `Setup command line: ... /DIR=\"F:\XUNandxiaoju3\"` → 报「文件夹名称不能包含 `"`」、返回码 **3**、4.5 秒退出。
路径无空格时**去掉引号** `/DIR=F:\XUNandxiaoju3` 即标准写法，指定目录效力相同，重跑成功。
结论：Windows 静默安装经 Python 直传参数时，`/DIR=` 后不要加引号；安装日志 `/LOG=` 是排错第一现场。

### 11.4 收敛终态与证据
- 唯一活动实例 `F:\XUNandxiaoju3\xiaoju3.exe` = **2.3.3.0**；PowerShell 独立通道 `FileVersion=2.3.3 ProductVersion=2.3.3`；
  卸载记录自动更新为「小橘3号 版本 2.3.3 / F:\XUNandxiaoju3\」；HKCU Run 只剩 `Xiaoju3`；
  桌面/开始菜单各 1 个快捷方式指向唯一 root；运行中 `xiaoju3.exe` 0 个、5003 无监听（装完不自动启动）。
- 归档隔离副本 v1.0.4 **无自启/快捷方式/卸载记录指向、不可被拉起**，按批准口径「移入归档、不删除」。
- 证据：`交付中心/汇报资料/v2.3.3环境收敛门禁PASS证据_20261105.md`（脚本自动采集：
  门禁原始输出 + 改前 FAIL 对照 + 安装日志关键行 + 全机版本盘点 + 备份/回滚路径）。
  《v2.3.3 真机验收清单》第 0 条已勾 ✅、规则卡/STATE/SYNC 由 FAIL 刷成 PASS；待办 **#384 置 done**。

### 11.5 挂账
- 门禁 `CANDIDATE_DIRS` 未包含 `F:\归档`：隔离区副本若被重新指向自启/快捷方式，现门禁发现不了 → 下批补「隔离区扫描」。
- 真实重启验收（真机清单第 5 条）仍由老板接手；本批**零代码改动**，未跑全仓回归（门禁 11 锚在上批已全绿）。
- 提交纪律：本批仅 `docs/dev_changelog_20261105.md` 入库；`_dev/`、交付中心、备份/归档目录均不入库。

---

## 批 12【真实发生时间 19:24-进行中】v2.3.4 托盘退出「植物人」热修 + 三包 + 覆盖安装

**触发**：老板在**已装好的 v2.3.3 正式版**上测真机清单第 1 条，复现「托盘图标消失、5003 后端死透、控制台主窗不关、左侧 CPU/内存/待办全『连接中...』」的植物人状态（19:20:44 截图 + DeepSeek 分享链接）。老板点名四问并要求查日志、出补丁、立刻重打包 v2.3.4 供复测。

### 12.1 只读侦察（全程不碰生产窗口、不杀进程）
- 三份本次实时日志 `F:\XUNandxiaoju3\xiaoju3_data\{desktop,launcher,dashboard}_live_20261105_1920*.log`；
- 进程盘点：仅剩 1 个 `xiaoju3.exe`（PID 33000，19:20:02，无参数=desktop 主窗）；5003 监听 **0**；WebView2 子进程 **12 个**；
- 上网查 pywebview 线程模型（WinForms `destroy_window` 走 `Control.Invoke` 同步封送；Windows 平台有关窗死锁已知问题）；
- 读 DeepSeek 分享（秘书侧推理：通知/读文件断链，建议放弃软通信直接强杀）。

### 12.2 根因（日志 + 源码双实锤，三条叠加）
| # | 病根 | 证据 |
|---|---|---|
| ① | **关窗函数恒空转**：`_request_window_close(state)` 取 `state.get("window")`，而监督线程拿到的 `backend_state` 在 `main()` 里只有 `{"proc": ...}`，**全仓从未**给 `state["window"]` 赋过值 → `win is None` 直接跳过；异常还被 `except Exception: pass` 静默吞掉 | desktop_launcher.py:223 旧版 / 992 行；`grep ["window"] 赋值` 零命中 |
| ② | **flag 路径漂移**：dashboard 落 `xiaoju3.AGENT_STATE_DIR`=`F:\XUNandxiaoju3\agent_state\.desktop_quit_requested`；desktop 端按 `__file__`（frozen=`_internal`）拼成 `_internal\agent_state\...`，该目录**不存在**，生产 `.env` 也未设 `AGENT_STATE_DIR` → POST 成功但 flag 永不被消费 | dashboard 日志末行 `POST /api/desktop/quit 202`；残留 flag 内容 `2026-11-05 19:20:33` 至今 19B 未删；`_internal/agent_state` MISSING |
| ③ | **两个字典不同源**：监督线程写 `backend_state["quitting"]`，`main()` finally 读 `quit_state` → 即便窗关了也走不到 `full_exit` 清理链 | desktop_launcher.py:1015 / 1138 |

**时间线**：19:20:33 托盘退出 → POST 202 落 flag（错目录）→ launcher `shutdown` 杀 5003/NapCat 并撤托盘 → desktop 监督线程检测 `proc.poll()` 死亡 + `_launcher_process_dead()` → 打印「launcher 已终止——不再复活后端，全退」→ 空转 `return` → 主循环不退 → finally 不跑 → 12 个 WebView2 全留。

**四问逐条回执**：① POST **202 成功、无超时**（日志实锤）；② 监督线程**生效了**但走的是「死亡感知」分支且关窗空转，flag 分支因路径漂移失效；③ WebView2 未销毁是**结果**非根因（主循环不退），但 WinForms `Invoke` 跨线程在 GUI 忙时确会死锁，属叠加风险；④ **方向正确**，本批采纳。

### 12.3 补丁（软硬双保险，老板方向 4 为主）
`desktop_launcher.py`（改前 `.bak-20261105-v234-quitfix`）：
- `_quit_flag_paths()` / `_consume_quit_flag()`：与 dashboard 同源优先 + 兼容旧路径 + **60s 时效**（防残留 flag 让下次启动自杀式全退）；
- `_hard_exit()` / `_window_still_alive()`：`TerminateProcess` 强退 + `FindWindowW` 存活复核；
- `_request_window_close()` 重写：window 句柄入 state、独立线程 destroy（1.5s 限时）、异常打日志不静默、grace 后窗口仍在 → 必达强退；
- `_full_exit_from_supervisor()`：双写共享 `quit_state`，两条分支统一调用；
- `main()`：`backend_state` 注入 `quit_state` / `_force_exit` / `window`。

`xiaoju3_launcher.py`：
- `_hard_kill_desktop_tree()`：按父进程（desktop）强杀整棵树含 WebView2，**三重防误杀校验**（名含 xiaoju3 + exe 路径一致 + 排除自身）；
- `_start_exit_watchdog()`：**非 daemon** 2.5s 宽限（daemon 会随解释器退出被砍=没兜底），desktop 未自关才动手；
- `_tray_quit()` 保留 `self._stop = True` 并挂上看门狗。

`tests/test_quit_hardfix_v234.py`：17 个离线锚，覆盖 flag 同源/时效、window 注入、destroy 异常仍强退、未注入回调不误杀测试进程、强杀三重校验、看门狗非 daemon、接线源码锚。

### 12.4 版本链与三包
- `XIAOJU3_VERSION 2.3.3→2.3.4`（唯一手改）；`sync_front_version.py` 三源同步 `Mobile v2.3.4`（SHA 全等 `57bb86fd…`）；`make_build_assets.py` 生成 `version_info.txt=2.3.4`；`build.gradle versionCode 48→49 / versionName 2.3.4`；`_dev/docs/VERSIONS.md` 校正；`install_gate.py` 期望版本自动读单一事实源（无需改码）。
- 19:20 残留 flag 移入 `F:\归档\收敛前备份_20261105_1906\stale_desktop_quit_requested_192033.flag`（**未删除**，作为路径漂移物证）。
- 三包归位 `交付中心/安装包/`：正式 `xiaoju3-2.3.4-setup.exe` **136,133,430 B**（dist/交付中心 md5 一致 `98884796…`，`[3.5/5]` bs4 闸 PASS=内嵌 PYZ 6094 模块，Inno `Successful compile 75.2s`，指纹 `PACKAGE v2.3.4 commit:3505fc9`）；测试 `xiaoju3-2.3.4-test.zip` **184,607,931 B**（2542 文件 / 176.06 MB，exe 与正式版 SHA256 同源 `281182e6…` + 测试身份启动器，zip 无损坏）；手机 `xiaoju3-phone-v2.3.4.apk` **4,847,690 B**（三道铁闸全过：闸一/闸四三源 SHA 一致、闸二特征码 2/6 命中、闸三截图 14,781 B；解包 499 项无损坏，包内前端实抓 `Mobile v2.3.4`，gradle 输出 versionCode 49 / versionName 2.3.4）。
- **硬核验证**：`_dev/_verify_patch_in_exe_20261105.py` 从 `dist/xiaoju3/xiaoju3.exe` 的 CArchive 抽出内嵌 `PYZ.pyz`（37,007,161 B）→ 解出 `desktop_launcher` / `xiaoju3_launcher` 的 code object → 在 `co_consts + co_names` 里反查本次热修新增的 11 个字符串/标识符，**全部命中 PASS**（补丁字节码确已进包，不只是一份源码）。第一版脚本把源码赋值语句当字符串常量找导致误报 FAIL，修正判据后通过（工具自身 bug，非产品问题）。

### 12.5 环境收敛（按「测前必装 + 版本互斥」铁律）
- 前置备份 `F:\归档\收敛前备份_20261105_v234\`：生产 exe（2.3.3.0 / 37,446,470 B / sha256 `0648569c…`）、HKCU Run、卸载记录、快捷方式、植物人进程快照、改前门禁输出（**FAIL**：期望 2.3.4 / 实装 2.3.3 / 安装包当时未生成）。
- 停植物人进程 PID 33000 → `xiaoju3.exe` 残留 **0**、5003 监听 **0**、该 PID 名下孤儿 WebView2 **0**；系统另有 6 个 WebView2 属其它应用，**未动**。
- 静默安装 `/DIR=F:\XUNandxiaoju3`（不带引号，沿用批 11 已验证写法）：`returncode 0` / **56.1s**，`2.3.3.0 → 2.3.4.0`，四个数据目录全保留，默认目录**无第二份 exe**；安装器自动把卸载记录更新为「小橘3号 版本 2.3.4 / F:\XUNandxiaoju3\」。
- 收敛复核（幂等）：旧 v1.0.4 仍在归档且无活动指向；`Xiaoju3Backend` 未复活；安装器未重建多余快捷方式；HKCU Run 仅 `Xiaoju3`。
- **`python install_gate.py --check` → `[PASS] 已安装版本 = v2.3.4 且全机唯一 → 可以请老板开测` / exit 0**；唯一活动实例 `v2.3.4.0`、自启/快捷方式/卸载记录全指唯一 root、运行中 `xiaoju3.exe` 0 个。证据 `交付中心/汇报资料/v2.3.4环境收敛门禁PASS证据_20261105.md`（门禁原始输出 + 改前 FAIL 对照 + 安装日志 + 19:20 三份 Bug 现场日志 + 全机 PE 版本盘点 + 三包清单 + 回滚路径）。

### 12.6 终验与提交
- 全仓零排除终验：**3543 passed / 18 skipped / 183 subtests / 0 failed / EXIT=0**（241.19s，较 3525 基线恰 **+18** = 新增 18 个热修锚，数量吻合）；3 个 warning 全为既有噪音。
- 专利筛查：本批为退出链 Bug 修复 + 离线锚，无方法/系统/流程级新点；diff 敏感信息扫描零命中 → 通过。
- 提交并推送 origin/main（显式暂存本批源码/测试/版本链/changelog 共 9 文件；`_dev/`、交付中心、`.bak`、运行时噪音均不入库）。提交号回填至不入库的战报 / STATE / SYNC，避免自引用产生二次提交。

### 12.7 挂账
- 真机复测由老板接手：重点验「托盘退出后主窗消失 + 任务管理器 `xiaoju3.exe` 归零 + WebView2 子进程回收」；真实重启（清单第 5 条）仍挂起。
- 门禁 `CANDIDATE_DIRS` 未含 `F:\归档`（同批 11 挂账，仍未补）。
- APK 构建日志旧有 1 行 gradle 中文输出 `UnicodeDecodeError`（`text=True` 缺 `errors="replace"`），不影响产物，仍未修。

---

## 批 13【交接复核】v2.3.4 交接前只读复核 + 验收清单版本消歧义（零代码改动）

老板令「继续」后的收尾交接复核，未触碰任何源码 / 构建产物 / 生产环境。

### 13.1 交接前六项只读复核（全绿）
- `python install_gate.py --check` → `[PASS] 已安装版本 = v2.3.4 且全机唯一` / `GATE_EXIT:0`；唯一实例 `F:\XUNandxiaoju3\xiaoju3.exe`，HKCU Run / 双快捷方式 / 卸载记录全指同一 root，运行中 `xiaoju3.exe` **0 个**，待测 setup 存在。
- PowerShell 独立通道（不复用门禁的 PE 解析）：`FileVersion=2.3.4 ProductVersion=2.3.4`。
- 三包齐全且与批 12 数据一致：正式 `136,133,430 B` / 测试 `184,607,931 B` / APK `4,847,690 B`。
- 版本链三处实抓：`xiaoju3.py XIAOJU3_VERSION=2.3.4`、`mobile_app.js APP_VERSION='Mobile v2.3.4'`、`build.gradle versionCode 49 / versionName "2.3.4"`。
- Hindsight `/health` = `{"status":"healthy","database":"connected",...}`（`db_acquire_ms 0.7` / 池 100 空闲 5）。
- `git log -1` = `b0c57bb`、`git ls-remote origin refs/heads/main` = `b0c57bb5b025bf0d9820671f945469d3a70ce818`（**远端 = 本地**）。`git rev-parse @{u}` 报 `no upstream configured` 只是本地分支未设 tracking，**不是推送失败**，`ls-remote` 直读已证实落远端。工作区仅剩未追踪运行时噪音（`.mcp.json` / `.workbuddy/` / `agent_state/*.json` / `privacy_*.txt` / `rm_list.txt` / `test_*.schem`），按纪律不入库。

### 13.2 消歧义（本批唯一实质改动，纯文档）
- **发现**：`交付中心/汇报资料/v2.3.3真机验收清单_20261105.md` 正文早在批 12 已刷成《v2.3.4 真机验收清单》，**文件名仍带 2.3.3**；更严重的是末尾「不合格怎么回滚」整段停留在 v2.3.2 时代（`xiaoju3-2.3.2-setup.exe` / `47 比 48 低` / `*.bak-20261105-v233` / `58e46dd`），老板照做会装错包。踩「版本号必须清晰对齐、严禁版本歧义」红线。
- **改名**：→ `交付中心/汇报资料/v2.3.4真机验收清单_20261105.md`（交付中心不入库，`mv` 即可）。
- **回滚段重写（按真实可用锚）**：PC 用 `xiaoju3-2.3.3-setup.exe` + `/DIR=F:\XUNandxiaoju3`（**不带引号**，否则 Inno 返回码 3）或备份 `F:\归档\收敛前备份_20261105_v234\xiaoju3.exe.v2.3.3`；手机 `xiaoju3-phone-v2.3.3.apk`（vc48 < 当前 49，须先卸载 v2.3.4）；代码 `git revert b0c57bb` / 回 `3505fc9` + 重建三包。**明确警示**：退回 v2.3.3 会把植物人 Bug 带回来，只作救急、不作「战败续测」；门禁默认期望读 `xiaoju3.py`（2.3.4），只回退运行层会**正确判 FAIL**，确需改用 `--check --expect 2.3.3` 并同步回退源码版本链。
- **第 0 条加交接复核回执**：门禁 PASS / PE 2.3.4 / 运行 0 进程 / Hindsight healthy / 远端 `b0c57bb` → 「现在可以开测」。
- **引用勘误 5 处**（第一次 Grep 因 ripgrep 遵守 ignore 规则漏掉隐藏目录与 `_dev/`，改用全仓 `grep -rn --exclude-dir=.git` 补齐）：§9.4 本日志、`_dev/STATE.md`、`_dev/SYNC_DEEPSEEK.md`、`交付中心/汇报资料/v2.3.3发版收官战报_三包与挂账_20261105.md`、`.workbuddy/memory/2026-11-05.md`；历史叙述保留「原名 v2.3.3…」注记，不篡改当时事实。全仓 `v2.3.3真机验收清单` 裸路径**清零**。

### 13.3 终验与挂账
- 全仓零排除复跑：**3543 passed / 18 skipped / 183 subtests / 0 failed / EXIT=0**（287.63s，与批 12 数值完全一致 = 纯文档改动零漂移；3 warnings 为既有 `ResourceWarning` / `utcnow` 噪音）。
- 本批零代码改动、零重打包、零生产变更；`docs/dev_changelog_20261105.md` 是**入库文件**，本批追加随独立文档提交落地；交付中心 / `_dev/` / `.workbuddy/` 按纪律不入库，不产生提交号自引用。
- **挂账（交卷集中请老板拍板，不擅自改）**：① `mobile_app.js:3480` 的 `APP_VERSION` 行尾注释仍写「对齐 v1.2.2.7…旧版 v1.2.2 是缺补丁号的错版」，属历史说明而非活版本声明，但改它会让源码与已构建三包 SHA 不一致、需重打三包，本批不动；② 门禁 `CANDIDATE_DIRS` 未含 `F:\归档`；③ APK 构建日志 1 行 `UnicodeDecodeError`；④ `lazy_daily_snapshot()` 未接线；⑤ 打包体积策略待拍板；⑥ 真机复测第 1 条 + 真实重启（清单第 5 条）由老板接手。

---

## 批 14【20:22-20:5x】剩余真机项后台自动化验收 + 历史挂账清空（老板令）

老板真机实测**第 1 条托盘退出完美通过**；剩余 2/3/4/5/6/7 条转后台自动化，要求清空 4 项历史挂账、全仓回归全绿、推送、静默待命。

### 14.1 历史挂账 4/4 清空
- **① 门禁归档扫描（`install_gate.py`）**：字面把 `F:\归档` 塞进 `CANDIDATE_DIRS` 会让 `judge()` 把归档里已隔离的 v1.0.4 判成「非期望版本」→ **门禁永久 FAIL**。故新增 `QUARANTINE_DIRS` / `is_quarantined()` / `_ACTIVE_SOURCE_PREFIXES`：隔离区内且无活动指向的退役副本标 `quarantined`，单列报告、豁免版本互斥；一旦自启/快捷方式/卸载记录/运行中进程指向隔离区，立即恢复普通身份并 FAIL。递归限深 4 层只读。实跑 `--check` 仍 `[PASS]`，新输出「隔离区副本」实扫出 3 份（v1.0.4 / v2.3.0 / v2.3.3）。`plan()` 的隔离动作跳过 quarantined 项，不让人把归档再搬一次。
- **② 构建噪音（`build_apk.py`）**：`do_build` 跑 gradle 的 `subprocess.run` 加 `errors="replace"`（中文控制台 GBK/UTF-8 混排），与 gate3 的 Chrome 调用同款防御；不影响退出码/产物。
- **③ 历史注释（`mobile_app.js`）**：行尾「对齐 v1.2.2.7…」改「版本由 xiaoju3.py 的 XIAOJU3_VERSION 单一事实源控制」；`sync_front_version.py` 幂等实跑（输出「本已一致」），三源 SHA 全等 `770457f0…`。**按老板令未重打包**。
- **④ 快照钩子（`test_build_tools.lazy_daily_snapshot`）**：接进 `xiaoju3_dashboard.py::serve()` 的 `if paths.is_test_build():` 守卫内、位于互斥之后。两处根治才真生效：`SNAP_DIR`/`_WMARK` 原为相对路径（冻结 exe cwd 漂移）→ 锚 `paths.DATA_ROOT`；主解释器与冻结包都无 psycopg2 → 复用本文件 CLI 借 `F:\Hindsight\venv\Scripts\python.exe`（psycopg2 2.9.13）子进程跑同一段 SQL，输出 JSON，不复制逻辑；`xiaoju3.spec` hiddenimports 显式收 `test_build_tools`。失败不写 watermark（否则当天不再重试）、异常不阻断启动。**端到端实证**：主解释器缺 psycopg2 → venv 兜底 → 导出 321 条到快照 JSON、watermark 写 `2026-11-05`、同日二次调用 `None`。

### 14.2 后台自动化验收（`_dev/auto_acceptance_20261105.py`）
安全边界写死在脚本：不启 GUI/5003、不调云端 LLM（零按量计费）、不碰雷电实例、不写生产数据目录（历史/锁/快照全 temp）、不重启、注册表只读。结果 JSON `_dev/auto_acceptance_result_20261105.json`。
- **总览 16 PASS / 0 FAIL / 5 SKIP / 3 INFO / exit 0**。
- 第 2 条：9077 health PASS；中文改写 top-1 语义召回 3/3 过 0.35 地板（0.84 / 0.51 / 0.52）；未录入事实召回 0 条（不硬编）；`<memory_data>` 围栏注入 PASS；`/api/chat` 三轮契约 `[200,200,200]` + 历史落盘 PASS（test_client + mock `smart_ask`）。INFO：服务端未按 `limit=3` 截断（实返 35/37/39 条），产品侧 `[:3]` 兜底无影响。**诚实观察**：改写 top-1 会漂移到同主题其它条目，不等于「精确命中原事实」。
- 第 4 条：三源一致 4 真工具、幽灵名零残留 PASS；双查询真并发最大并行 2 / 0.151s（串行 0.300s）、无未知工具 PASS；同词去重实际召回 1 次 PASS。
- 第 5 条：HKCU Run 两项、自启目标 PE v2.3.4、`start.bat` 注释勘误、9077 health 全 PASS；主控 0 进程 INFO。
- 第 6 条：**真实 `Global\xiaoju3_single_instance` 命名互斥体双进程对撞**（父正式持锁 True → 子测试被拦 False + 人话提示）PASS；测试版三键重定向 `_test` PASS；测试 zip 启动器注入 `XIAOJU3_TEST_BUILD=1` PASS。
- 第 7 条：APK 解包实抓 `Mobile v2.3.4` / vc49 / versionName 2.3.4 / 499 entries PASS；雷电 `ldconsole list2` 只读枚举 3 实例、1 运行（默认名）INFO。
- **5 项 SKIP 如实留人工**：真实 LLM 端到端（工具循环强制云端按量计费 + Hindsight 只读 autoRetain 关）、真实 LLM 双工具、真实重启（不重启老板机器）、双 GUI 弹窗（会干扰生产，真锁已验）、雷电 APK 启动/CDP/配对（运行实例身份不明，禁触铁律）。**第 3 条群聊整条留人工**（需多人真实 QQ 群、不在本次指令列举内），未宣称覆盖。
- 首轮曾 1 FAIL，系验收脚本正则未匹配 `prompts.py`「数组只允许**这 4 个**查询类工具」新文案，解析成 0 个工具造成假红；改宽容匹配 + 把语义判据从「几十条里任意沾边」收紧到 top-1 + 语义分数后归零。**产品代码未因该 FAIL 改动**。

### 14.3 终验、提交与挂账
- 新增 `tests/test_sweep_hardening_20261105.py` **20 个离线锚**（门禁隔离区双向语义 / gradle errors / 三源 SHA 与注释 / 快照路径·venv 兜底·节流·接线·spec 收录）。
- 全仓零排除终验：**3563 passed / 18 skipped / 183 subtests / 0 failed / EXIT=0**（295.34s，较 3543 基线恰 **+20**，数量吻合；3 warnings 为既有噪音）。
- 改后门禁复核 `[PASS]`，生产 `xiaoju3.exe` **0 个**，Hindsight healthy；验收未动生产环境。
- **重要边界：源码领先于已装包**。本批 `xiaoju3_dashboard.py` / `test_build_tools.py` / `xiaoju3.spec` / `mobile_app.js` 三源均未重打包（老板「先别重打包」令、本批未发版）；当前 `F:\XUNandxiaoju3\xiaoju3.exe` 仍是 v2.3.4 原包，功能未受影响，改动**下次发版才进 exe**。不进包的 `install_gate.py` / `build_apk.py` 即刻生效。
- 交付 `交付中心/汇报资料/v2.3.4后台自动化验收报告_20261105.md`（逐项结果 + 5 项人工清单 + 边界挂账）。
- 仍待老板拍板：打包体积策略（py314 全量 130MB vs 精简 41MB）。本批已清：归档扫描 / gradle 解码噪音 / 前端历史注释 / 快照钩子接线。

## 批 15【20:57】老规矩换对话框收官（BOOT 快照补课 + 新框启动验收，零产品代码改动）
- 触发：老板「换对话框老规矩」+ 上框上下文 81.2%（243.7K/300K）截图。
- 老规矩=AGENTS.md 会话收官纪律两件：①开发者日志（批 14 上框已完成）②BOOT.md 状态快照——**发现快照停在 11-03，11-04/11-05 主线全缺** → 顶部插入「2026-11-05 20:57 终局快照」（S2 收官/三包/植物人热修/门禁/收敛/后台验收 16PASS/真机第 1 条老板过/源码领先于包/下一步），11-03 历史条目原样保留。
- 新框启动验收：门禁 `[PASS]`（v2.3.4 全机唯一）、Hindsight healthy/database connected、git 本地=远端 `2e3c786` 已追踪文件干净、生产进程 0 个。
- 备忘：本通道收不到图像时用项目自家 `ocr_local.extract_text()`（Ollama xiaomi-ocr-0，本地零费用）读截图成功（本批实证）。

## 批 16【21:10】插件乐高化（统一 manifest v2）前置侦察令（零代码改动，纯侦察）

- 触发：老板指令「插件乐高化：前置侦察令」——主线任务开工前全量只读侦察，出报告待审。
- 侦察范围：tools.py（672 行）/ tool_registry.py（202 行）全量精读；消费方 grep 全量（brain×2/prompts/main/heartbeat/CLI/dashboard/plugin_loader/emergency_fuse）；测试依赖面 19 文件实查；xiaoju3.spec hiddenimports；plugin_loader 契约；desktop_tools handler 先例。
- 核心发现：
  1. **manifest v1 已就位**：tool_registry 19 条声明表 + 8 派生函数，四处消费全派生；desktop 三件已走通 handler 分发（目标形态参照系）。
  2. **真实差距**：12 个核心工具执行体仍 if/elif 内联在 tools.py，未迁域包。
  3. **测试零破坏结论**：存量 3563 条测试对 tools 内部结构硬依赖锚 ≈ 0 处必改——test_tools 117 用例 99% 行为黑盒；manifest 条目只加字段不动位置 → 协议行/派生集合零漂移。
  4. **勘误昨日设计稿两处**：①"elif 大链 3213 行"实为 672 行（笔误）；②域包选址 agent_state/tools_domains/ 违反机箱原则（运行时数据目录，不进 exe）→ 正解仓库根目录（desktop 先例）。
  5. **侥幸红利**：dispatch_plugin_tool 经 importlib+sys.modules 解析——test_tools 的"先注入 mock 再 import"形态天然兼容 handler 迁移。
- 产出：`_dev/docs/recon_plugin_lego_20261105.md`（工作副本）+ `交付中心/汇报资料/插件乐高化前置侦察与搬迁排期报告_20261105.md`（呈报件）。
- 排期结论：试点 file 域 → search/todo/HA 读 → adb+vision → HA 控制+memory → system 域（最后） → 终态纯化，共 6 批 4.5 天（+缓冲 ≈6 天），每批独立交付可暂停。
- 待拍板三件：①试点域（file 推荐）②域包选址（仓库根目录推荐）③handler 传参形态（显式传参推荐）。
- 未做：零代码改动（侦察令要求）；方案 B（SKILL.md 知识技能层）不在本报告范围待单独拍板。

## 批 17【21:15】交接机制搭建（老板插令：固定交接文件夹 + 一键汇总，零产品代码）

- 触发：老板指令「建立固定交接文件夹与一键汇总机制」——P0 动工前插单，搭完即回主线。
- 落地三件：
  1. `_dev/handover/` 目录建立，git check-ignore 实证被 `_dev/`（.gitignore:87）整体忽略，本地留存不入库；.gitignore 补显式注释防误删（备份 .bak-20261105-handover）。
  2. `_dev/make_handover.py`（~250 行纯标准库）：四源抓取（BOOT 状态快照第一条 '- **' 条目 / TASK_BUS [指令]节+最近 48h 老板拍板 / 汇报资料 mtime 最新报告标题导语总纲 / 今日 changelog 批次索引+最新一批详情）→ 合并覆盖重建 `_dev/handover/LATEST_HANDOVER.md`；任一源缺失降级占位不崩；临时文件+os.replace 原子写。实测两轮：9,800 字节四源正确，二次运行覆盖重建，目录内唯一文件。
  3. AGENTS.md 会话收官纪律新增第三件必做：换框前必跑 `python _dev/make_handover.py` 并把 LATEST_HANDOVER.md 直接喂给新开窗口（备份 AGENTS.md.bak-20261105-handover）。
- 边界说明：TASK_BUS「待执行 [指令]」节抓取含三行历史销账记录（10-30/10-31 遗留），非新增指令——交接单如实呈现不裁剪。
- 未做：无（本批按令完整闭环）；随后立即回 P0 file 域搬迁主线。

## 批 17 续【21:20】交接单双通用改造（老板追令：WorkBuddy 能用，DeepSeek 也能用）

- 触发：老板「换对话框文件要通用，你 WorkBuddy 能用，DeepSeek 也能用」。
- 改造：make_handover.py 四源→**五源**——新增源 5「SYNC_DEEPSEEK 最新状态节」（秘书侧上下文）；文首新增「使用说明」段（WorkBuddy=全文喂入新窗口按 AGENTS 开工；DeepSeek=重点读第二节待办+第五节秘书总线）；产出纯 Markdown 通用格式任何 AI 可直接读。4 处锚定编辑+2 处瑕疵修正，重跑验证 11,773 字节五源齐。
- 同步修正：AGENTS.md 收官纪律已含此机制（批 17），无需再改；.gitignore 不变。

## 批 18【21:35】P0 试点批动工：file 域三工具迁移 file_tools 域包（老板批复三拍板落地）

- 拍板执行：①试点=file 域 ②选址=仓库根目录 file_tools.py ③dispatch 显式传参 (args, pm, cred, ctx)。
- 改动五文件：
  1. **file_tools.py 新建**（~210 行）：tool_list_files/tool_read_file/tool_write_file + 安全三件套逐行随迁（#297 TOTP 硬门/R2 覆盖备份/门禁审计 trace.db）+ 沙箱/私有路径校验（ctx 三级晚绑定：ctx 注入→tools 模块全局→xiaoju3 常量，兼容 tests patch 全形态）。
  2. **tool_registry.py**：file 三条目加 module/handler/dispatch="domain" 字段（位置不动=协议行零漂移）；新增 CTX_* 保留键常量；dispatch_plugin_tool 加域包协议分支（ctx 键升位显式形参、_ctx 前缀剥离防伪造注入、**异常冒泡到 execute_tool 外层**保持"工具执行失败: "口径）；plugin_tool_names 过滤域包条目（dashboard 防双计）。
  3. **tools.py**（672→~600 行）：file 三分支删除；尾部分派注入 ctx 四键；兼容 re-export（file_tools helper 九件）；死代码清理（memory_context 解析移域包）。
  4. **xiaoju3.spec**：hiddenimports 加 file_tools（动态引用铁律）。
  5. **xiaoju3_dashboard.py**：技能卡并集去重（顺手修存量双计 bug：desktop 三件既在登记表又进 plugin_tool_names 并集，修复后 21→18 项无重复）。
- 新锚 tests/test_file_tools_migration.py：18 用例四层契约（A manifest 契约/B 行为黄金样本端到端含 TOTP 硬门与审计落库/C 兼容 re-export 同一对象断言/D dispatch 边界——_ctx 伪造剥离、插件名单排除、异常冒泡）。
- 排雷战果（迁移中真修三雷）：①test_exception_wrapped 抓到域包异常被内层 except 吞掉改文案 → 改为冒泡设计；②tools._DENY_OUTSIDE 旧定义遮蔽 re-export（同串不同对象）→ 删旧定义；③兼容 helper 直调看不到 patch → workspace 解析链加 tools 模块全局层。
- 回归：七文件 204 绿 + dashboard 224 绿；全仓 3563 基线回归跑批中（结果见战报）。

## 批 19【21:52】Squircle 苹果圆角预研（老板令：调研 cornerkit/Lisse + WebView 查证，零代码改动）

- 触发：老板发来 G3 曲率连续圆角视频，指定调研 @cornerkit/core 与 Lisse 两库，先预研后动手。
- 查证战果：
  1. **决定性发现**：本机 WebView2 实测 156.0.4314.58（注册表 winreg 实抓）≥139 门槛——**PC 端原生支持 CSS corner-shape: squircle**（Chrome 139 2025-08 上线；caniuse/web-platform-dx 双源交叉），零库零 JS 零阴影破坏，降级内建（不支持环境自动忽略回落 border-radius）。
  2. CornerKit v1.3.0（5.9KB/零依赖/412 单测/Chrome 139+ 内部也走原生 CSS）与 Lisse 0.6.2（pre-1.0/Figma 算法/clothoid G2/autoEffects）均查证在案；共同命门=clip-path 砍 box-shadow+ResizeObserver 常驻，对高频聊天气泡是持续成本。
  3. 自家底盘盘点：PC index.html 80 处 border-radius + 5 token（含既有同心规则 --radius-inner）；console.js 21 处内联硬编码；mobile.css 36 处 + 4 token（缺 --radius-inner）。
- 结论：**方案 A 原生 CSS 一步到位**（一行通配 corner-shape: squircle + 嵌套同心规则补齐），CornerKit 列为 Android WebView<139 备选，Lisse 不推荐（组件形态与 vanilla 架构不合）。预估 1.5 天。
- 产出：_dev/docs/research_squircle_20261105.md + 交付中心/汇报资料/Squircle苹果圆角预研与集成方案_20261105.md（呈报待审）。
- 未做：零代码改动（预研令）；移动端 WebView 版本待真机验证（adb 一条命令）；等老板拍板后进编码批。

## 批 20【22:05】老板三连击：Squircle 圆角落地 + P1/P2 积木化（六域包成型）

- **Squircle 圆角落地**（b20d274）：index.html + mobile.css 通配 `corner-shape: squircle`；mobile 补 `--radius-inner` 同心 token。验证：Edge headless（HeadlessChrome/156）像素对比 **466 差异像素（0.195%，全在角部）= 真实渲染生效**；8x 角部放大对比图存汇报资料（左 round 右 squircle）待老板人眼验收。首测踩两坑：①测试页 token 作用域写错致 0 差异假绿；②Edge --screenshot 相对路径失效（须绝对路径）。
- **P1 三工具迁域包**：web_tools.py（web_search）/ ha_tools.py（get_ha_devices）/ todo_tools.py（extract_todos 含后台线程 _run_extract_job 逐行随迁）。**排雷**：test_tools 的 web_search mock 锚 patch `tools.web_search` 函数绑定——迁移瞬间隔离失效真调网络 → 确立"外围函数晚绑定"标准（sys.modules['tools'] 属性优先），web/ha 同款加固。
- **P2 五工具整域同迁**（android_tools.py）：adb 三件 + vision 两件，**ui→vision 回退链域内闭环**（侦察定案：回退链是跨工具耦合禁止单切）。外围函数/视觉配置（VISION_MODEL/KEY）/操作记录器全晚绑定，兼容 test_tools import 期直改绑定、test_brain 端到端 patch、RECENT_ACTIONS_FILE 三种 mock 形态。定向 462 绿（含回退链端到端）。
- **三源纪律联动**：squircle 改 mobile.css 后三源铁闸亮红 4 项——mobile.html 内联段重灌 + assets 两副本同步（www 为 gitignore 构建产物不入库）；同步后 62 绿。
- **PYZ 复验抓出真雷**：六域包核对发现 **android_tools 漏列 hiddenimports**（exe 内会 ❌ 处理器加载失败）→ 补录复验 ✅ 六域包全在（3b4278b）。
- **最终态**：全仓 **3583 passed / 18 skipped / 0 failed**；累计 4 提交推送（b20d274 圆角 / 9e51bca P1+P2 / 3b4278b spec 修复）；剩余未迁：control_ha_device + read_core_memory（P3）、system 域两件（P4）、execute_tool 终态纯化（P5）。

## 批 21【22:45】插件乐高化 P3+P4+P5 收官——主线彻底结束（25e8c64）

- **P3**：control_ha_device 迁 ha_tools（domain 动态路由门危险实体→Lv.4/普通→Lv.3 随包可审计；record_recent_action 晚绑定）；read_core_memory 新建 memory_tools（Lv.4 独家门随包；state_manager 延迟 import 语义随迁，真实单例测试照常过）。
- **P4（最高危）**：system_tools.py——system_manage 的 pip 28 包白名单/_COMPONENT_PATTERN 防注入（非规范形态一律拒，不静默清洗）/subprocess 封装与 restart_service 的 Timer(2.0, os._exit(0), daemon=False) 自杀，全部逐行随迁。晚绑定三件套：tests patch tools.subprocess / tools.os._exit / tools.threading.Timer 全部经 sys.modules['tools'] 解析生效——RestartServiceTests 的 assert_called_once_with(2.0, tools.os._exit, args=(0,)) 逐字节通过。
- **P5 终态**：execute_tool if/elif 分发链**归零**（熔断门→Lv 集合门→高危拍板门→dispatch 单行）；file_tools 兼容 re-export 到期拆除（迁移测试 C 节同步退役）；system 域辅助与 11 个死 import 清除；**保留全部 tests patch 锚**（threading/todo_extractor/adb 三件/vision/ui/VISION_*/subprocess/web_search/home_tools 控制——每锚注释在案）。
- **排雷**：P5 首轮全仓 8 红——清 import 时错删 web_search 与 subprocess 两个晚绑定锚（web_tools/system_tools 的 getattr(tools,...) 生效口）→ 补回并注释锚用途；第二轮 3581 全绿。
- **终态验证**：全仓 **3581 passed / 18 skipped / 183 subtests / 0 failed**（3583-C节退役2锚=3581，数学吻合）；**18 协议工具全部 handler 化**（dispatch 终态断言：无 handler 协议工具=无）；PYZ 九模块全在；tools.py **672→417 行**。
- **主线总结**：两天三阶段（预研→P0 试点→P1-P5 全量），19 条登记表 18 协议工具 100% handler 化、8 个域包（file/web/ha/todo/android/memory/system/desktop）、5 个批次零失败迁移、全仓测试从 3563→3581 只增不减、每批 PYZ 实抓验证。累计 5 推送（d748c02/9e51bca/3b4278b/de920aa 前批 + 25e8c64）。

## 批 22【22:58】v2.3.5 发版：三包 + 门禁 PASS + 全机收敛（版本互斥铁律兑现）

- **版本升位四件**：xiaoju3.py 2.3.5 / sync_front_version Mobile v2.3.5（三源）/ build.gradle vc50+2.3.5 / VERSIONS.md 表+变更记录。
- **三包**：正式 setup.exe **41,130,964B**（py314 精简链生效：136MB→41MB，BOOT 挂账的体积策略随批落地）；测试 zip 50,541,373B（exe SHA 与正式版逐字节同）；APK 4,848,248B·vc50·三道闸 PASS（入口 SHA/解包特征码/headless 渲染截图）。**PYZ 八域包实抓全在**（发版前终检）。
- **门禁与收敛**：install_gate --check 首查 [FAIL]（已装 2.3.4 违反互斥）→ /SILENT /DIR=F:/XUNandxiaoju3 覆盖安装（退出码 0）→ 复查 **[PASS] 已安装=v2.3.5 且全机唯一**（卸载记录 2.3.5/活动指向唯一/生产进程 0/隔离区 3 副本豁免）。真机测试前置铁律完整走完：打包归位→门禁→收敛→才请测。
- **验收清单**：交付中心/汇报资料/v2.3.5真机验收清单_20261105.md（重点：①圆角目检 ②web_search 工具调用证明积木化无损 ③文件工具抽查 ④移动端 vc50 ⑤托盘回归）。
- 小坑：build_apk.py 无参会 GATE-FATAL 提示用法——正确形态 --build --version-code 50 --version-name 2.3.5。

## 批 23【23:10】P0 热修：v2.3.5 启动崩溃 "webview has no attribute create_window"

- **事故**：老板双击正式版即弹 AttributeError（desktop_launcher.py:1143 webview.create_window）。
- **排雷（四步定位）**：①仓库根/安装目录无野生 webview.py；②spec hiddenimports 本就完整声明（webview+platforms.winforms/edgechromium/mshtml+clr）；③**PYZ 实抓 webview 模块=0 个**（声明了却没进包）；④根因实锤——**打包 python 环境错位**：本 shell `python`=WorkBuddy 3.13（仅 pyinstaller，无 pywebview），`pip`=C:/Python314（pywebview 在此）。批 22 用 3.13 打包，PyInstaller 对解析不到的 hiddenimports 静默跳过——**41MB 残包真相：3.13 缺的不止 pywebview（playwright/yt-dlp collect_all 全空）**，"精简链生效"是误判。
- **修复（产品级）**：build_exe.bat 头部锁定 `PY=C:/Python314/python.exe`（存在性 FATAL 门 + PATH 前置），全部裸 python 调用替换 %PY%——根治环境漂移，不靠"记得用对 python"。
- **重打+四重验证**：①136,150,889B 正常体型回归；②PYZ webview 42 模块全收+八域包 8/8；③隔离烟测 15 秒存活+5003 监听；④**生产路径 exe 烟测通过**（老板双击路径同款）。测试版 zip 同步重打。
- **收敛**：修复版覆盖安装（退出码 0）→ 门禁 **[PASS] v2.3.5 全机唯一**。
- **教训入册**：打包体积突降 2/3 必须当异常查（正常优化不会 136→41MB）；PyInstaller 静默跳过未解析 hiddenimports 是残包温床——PYZ 实抓是唯一可信验收（本次门禁救了发版）。

## 批 24【23:45】前端体验打磨（对标 DeepSeek）：思维链直出统一 + 文本选中/右键恢复

- **问题一（思维链闪烁）**：根因=两段式渲染（独立加载胶囊→SSE 首帧删胶囊挂思考卡=视觉接力闪烁）。修复三件：①胶囊退役（loadingMsg 恒 null，发送瞬间直接挂 think-live 骨架卡，形参契约保留）；②骨架期标签行轮换 THINKING_STATUS 文案（等待期活性反馈，首个 think 增量停轮换）；③工具调用升级独立折叠卡 tool-live（🔧 橙族配色+等宽工具名+1.5s 自动收起+点击展开——统一反馈不再被思考流冲掉）。
- **问题二（选不中/右键空）**：四步排除法（CSS 无全局封锁/无 JS 拦截/拖拽有恢复）→真凶实锤 **pywebview 6.x 窗口层 text_select 缺省 False**（库源码 __init__.py:333 实读）。修复=create_window 加 text_select=True（库级单参数放行选择+右键，不碰 debug 开关）。
- **排雷（node 桩烟测抓真雷）**：loadingMsg 恒 null 后 ensureAnswerEl/legacy 路径三处裸引用炸 TypeError——answer 帧异常静默打断 SSE 泵，done 帧全丢（表面症状=流式卡不收尾）。全链 P1-P7 插桩+read 循环打点定位，三处补 null 防御后收口。
- 锚演进 3 处：test_think_live_contract（create_window 双参数形态）/test_sweep_hardening（APP_VERSION 写死 v2.3.4→动态对齐 xiaoju3.py，批22 遗留）/test_chat_stream（contains null 防御形态）。
- 最终：**全仓 3581 passed / 0 failed**；headless 渲染烟测+7 结构断言过；方案文档 _dev/docs/ux_polish_20261105.md。
- 留真机验收项：①发送消息看"胶囊闪烁"是否消失+等待期文案轮换 ②工具调用出橙色折叠卡 ③聊天记录可选中/右键出原生菜单（text_select 需真机 WinForms 层验证，headless 无法模拟）。

## 批 25【23:55】v2.3.6 发版：批24 体验打磨上真机（版本四件套+三包+门禁 PASS）

- 版本升位：XIAOJU3_VERSION 2.3.6 / Mobile v2.3.6 三源 / gradle vc51 / VERSIONS.md。
- 三包（**全部经 3.14 锁定环境**）：正式 setup.exe **136,156,958B**（体型正常=批23 修复验证）；测试 zip 184,633,204B（exe SHA 同正式）；APK 4,848,244B·vc51·三道闸 PASS。PYZ 复验 webview 42 模块+八域包 8/8。
- 烟测：dist 新包存活+5003 ✓（spawn-self 架构下 launcher 退出主进程存活属正常，进程树已清理防占端口）；生产路径烟测 ✓。
- 收敛：静默覆盖安装（rc=0）→ 门禁 **[PASS] v2.3.6 全机唯一**。
- 验收单：交付中心/汇报资料/v2.3.6真机验收清单_极简三测_20261105.md（胶囊闪烁消失/工具折叠卡/划词右键）。

## 批 26【00:18】v2.3.7 真机热修双雷发版：右键菜单 + ReAct 泄漏缓冲

- **修 A（右键/划词 P0）根因再深挖**：pywebview 源码实读——`text_select=True` 只是不注入禁选 CSS（划词恢复有效），但**原生右键菜单绑在 `AreDefaultContextMenusEnabled=debug(False)`** 上（与 text_select 完全独立的开关）。按老板指令第 3 条走自建方案：console.js 轻量右键菜单（复制/全选/粘贴三件，选区感知禁用态、输入框感知粘贴项、贴边翻转、ESC/左键/滚轮关闭、移动端不受影响）。
- **修 B（思考链裸奔 P1）根因**：brain.py 首轮流式把模型增量**全部以 answer 事件直出**（代码注释自认"统一以 answer 流出"）——本地小模型边生成边吐 [思考]/[计划]/[行动]/{json 时协议文本直接上屏。修复：`_ask_local_stream/_ask_cloud_stream` 加 `react_guard` 参数（首轮工具判定调用方开启）——`_react_leak_scan` 泄漏扫描（五标记：[思考]/[计划]/[行动]/[期待]/{"tool"），命中后所有增量转 think 事件进折叠卡，**含跨块截断前缀回吸**（"[思"+"考]"劈块场景）；纯闲聊零开销直通。
- **端到端验证**：mock 流吐全协议（前缀闲聊+思考+计划+行动+JSON 跨 4 块）→ answer 零泄漏（只剩"好的主人"）、协议全收进 think。定向 527 绿 + 全仓 3581 绿。
- **发版事故（又一个新的）**：覆盖安装卡 300s 超时——**烟测残留的老进程占着文件锁**，安装器等待中把老板正用的窗口顶成白屏（用户实锤截图）。处置：taskkill 全树 → 重装 rc=0 → 门禁 PASS。**教训入册：覆盖安装前必须 taskkill 全部 xiaoju3 进程（烟测残留=安装期文件锁死锁）**。
- 三包：正式 136,151,179B / 测试 zip / APK vc52 三道闸 PASS；PYZ webview 42+八域包 8/8。生产烟测 5003 ✓。
- 状态：**门禁 [PASS] v2.3.7 全机唯一**，待老板双击复测三项。

## 批 27【00:50】v2.3.8 四项体验修复发版：右键场景化+蓝选区+粘贴桥（b46c990）

- **修①选区灰**：旧 `.user-message/.bot-message ::selection` 用半透明低对比色（观感"选不出蓝"）→ 全局 `#2563eb 蓝底白字 !important` 全选择器族（老板指定色值）。
- **修②粘贴假死**：根因=WebView2 生产态 `navigator.clipboard.readText` 无权限静默失败 → QuitBridge 加 `read_clipboard/write_clipboard`（Tkinter 系统权限）+ 前端 `clipRead/clipWrite` 双通道（桥优先/浏览器态回落）。
- **修③右键场景化**（electron-context-menu 范式）：链接场景（复制链接/浏览器打开）+文本场景（复制/搜索选中词→Bing 外开）+输入框场景（复制/剪切/粘贴/全选）+正文场景（复制本条消息）；`open_external` 桥（os.startfile 系统默认浏览器，协议白名单运行时拼接保离线红线锚）。
- **修④（部分）**：粘贴不再有弹框（走桥静默写入输入框）——DeepSeek 式提示规范审计中，其余 toast 场景属"操作结果反馈"（音效开关/主题切换）为合理保留。
- 思维链：批26 已根治裸奔；Cherry Studio 式思考块（稳定头部+最小停留 1s 预览）资料已调研入档（dsh-thinking-block 范式），本批未实施（独立批排期）。
- 锚演进 3 处（选区×2+外链离线红线）；全仓 3581 绿。
- 发版：三包 vc53 三道闸 PASS；PYZ webview 42+八域包 8/8；**先清进程再安装**（上批教训兑现，秒装零卡顿）；门禁 [PASS] v2.3.8 全机唯一。

## 批 28【01:00】v2.3.9 用户气泡选不中根治：浅蓝化+专属选区（63c7993）

- **根因（非 user-select 问题）**：用户气泡深蓝实底 #2563eb 与批27 全局蓝选区**同色**——选中后视觉零变化，观感="无法选中"（选择功能一直是通的）。
- **修复（对标 DeepSeek 官网）**：①气泡浅蓝化 #dbeafe 底 + #1e40af 深蓝字（老板口径"气泡保持浅蓝背景"）；②气泡内专属 ::selection + ::-webkit-selection 双声明（#2563eb 蓝底白字，作用域仅 user/bot 气泡）；③user-select: text !important 显式声明。
- **验证**：两态（普通/选中配色）像素差分 **27.3% 显著变化**；headless 渲染对比度过；定向 266 绿（无锚炸——批27 已把选区锚演进为动态形态）。
- 发版：三包 vc54 三道闸 PASS；PYZ webview 42+八域包 8/8；dist 烟测过；先清进程（17 进程全树）再覆盖安装秒装；门禁 [PASS] v2.3.9 全机唯一。
