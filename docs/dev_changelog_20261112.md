# 开发者日志 2026-11-12

> 本日工作跨了 11-11 与 11-12 两份日志文件：批105/106 的批次段落在 `docs/dev_changelog_20261111.md` 尾部（当时按上一份文件续写），本文件收录 11-12 的四个案例复盘与秘书验收结论，不重复批次流水账。
> 记录标准：背景 / 候选与对比 / 拍板与原因 / 实证 / 教训 / 回滚锚。

---

## 案例一：假体检——「装完能点」和「点了真有结果」不是一回事

**背景**
批105 给出了安装完成页的「生成安装体检报告」复选框，会调 `install_gate` 并落 `install_selfcheck.txt`。包工头当批自测通过，报告也写了，看上去是个已完成的功能。

**问题怎么暴露的**
秘书复查时没看「有没有这个按钮」，而是按用户会怎么用去问：用户机器上有没有 python？会不会在仓库目录里点？于是把 PATH 收窄到 `C:\Windows\System32;C:\Windows`（`where python` 为空）、cwd 换到陌生目录 `F:\Temp\clean_probe_20261112`，再跑装好的 `xiaoju3.exe` 体检——结果是空的。

**根因**
体检逻辑当时是外挂的 `.bat`/`.ps1` 脚本，靠系统 python 跑，并且要读仓库里的 `install_gate.py`。**开发机上三样都在，用户机上三样都没有**——功能在开发环境永远绿，在用户机上永远空。

**候选与对比**
- A：把 bat/ps1 和 install_gate.py 一起塞进安装包 → 还是依赖系统 python，换个没装 python 的机器照旧空。否。
- B：bundled python 附在安装包 → 体积变大、又多一个要维护的运行时，且脚本仍有仓库路径假设。否。
- C：体检逻辑搬进应用本体，走 `xiaoju3.exe --install-check`，安装器只负责调用与展示。**选 C**——符合机箱原则（依赖、启动、配置全部内聚到主程序）。

**落地**
新建 `install_selfcheck.py`（复用 `install_gate` 的只读扫描与判定，随包常量做 expect，不读仓库 `repo_version`）；`desktop_launcher.py` 在 GUI/webview 初始化**之前**拦截 `--install-check`（绝不拉窗，exit 0/1 有意义）；控制台新增 `/api/selfcheck`；安装器勾选框改为直调本体并用记事本展示报告；bat/ps1 外挂硬删除退役。

**途中逮到的第二个 bug**
体检进程把**自己**计成「运行实例」，装机时点体检必假报「多开」。加自排除 + 防回流锚修掉。

**教训**
1. 「已完成」的判据不是功能存在，是**在用户环境里真跑出结果**。
2. 依赖清单里只要出现「用户手动 / 系统自带的某样东西」，功能就不算内聚（机箱原则每踩一次都疼）。

**回滚锚**：仓库根 `*.bak-20261112`；版本位回退 2.5.3.22。

---

## 案例二：召回虚高——判据错了，100% 命中也是假的

**背景**
Hindsight 长期记忆的代码早就接好，但生产开关 `XIAOJU3_HINDSIGHT_RAG` 一直关着。包工头做召回验收：抽 20 条真实记忆，每条人工改写提问，recall 实测 **20/20 = 100%**，报告「达标，等老板点头开开关」。

**问题怎么暴露的**
秘书没看「100%」这个数，而是按生产真实行为复算：生产注入 `_inject_hindsight_block` 只取**前 3 条**（`[:3]`），所以判据必须是「目标在不在这 3 条里」。按 `brain.py` 原样请求体重放那 3 条证据，目标记忆排在返回列表第 **13 / 26 / 17** 位；再翻那 20 条，**top1 与目标一致 0/20，却全标 `hit=True`**——判的是「45 条列表里有没有」，不是「注入了没有」。

**顺带查实的第三件事**
Hindsight recall **不遵守 `limit`**：请求 3 条，实际返回 45/58/68 条。本地截断兜住了上下文，但这也说明「服务端返回什么就得是什么」的假设不成立。

**候选与对比（当时给的 a/b/c）**
- a 查询改写：把用户原话改写成记忆库语体再查。
- b 放宽注入预算：top-3 → top-5~8。
- c 召回后重排：对候选池做相关性重排取前 3。

**拍板：三条都不是第一修法。** 秘书做三方实验后定案——**候选池是对的，排序是坏的**：

| 排序依据 | top-3 命中 |
|---|---|
| 服务端返回顺序 | 3/20 = 15% |
| `scores.final`（服务端综合分） | 3/20 = 15% |
| `scores.semantic` 本地降序 | **17/20 = 85%** |

排序为什么坏：召回管线**两条臂没出分**——58 条候选里 `bm25_score` 全为 None、`cross_encoder_score` 全为 0.0（换个问题 41 条候选同样如此）。`final` 于是被一个近乎恒定的 activation/recency 项主导（头部全挤在 1.09 附近），目标条目 semantic 0.5768 **比排第一的 0.5485 还高**却排到 rrf_rank 29。

**落地**
`brain.py` 新增 `_semantic_rerank_texts`（`scores.semantic` 降序、缺分排最后、稳定排序），`_hindsight_recall` 返回前重排再截 `limit`；主注入链与 parallel 并发链共用该函数，单点修复双链。锚把「API 不遵守 limit、必须本地截断」钉进测试（假服务器返回 60 条乱序 → 恰好 3 条且等于 semantic top3）。

**验收**
验收集分离（另抽 20 条、与调参集零重叠、全新改写提问）：**17/20 = 85%**，过 70% 门槛。秘书独立重放复现 85%，逐条零分歧。

**教训**
1. 判据要按**消费端真实口径**写，不按数据长什么样写。「返回列表里有」和「注入进去了」是两件事。
2. 数字漂亮时先想「这个数是怎么算出来的」，再想「它说明了什么」。
3. 我自己也犯了同类错：用整键子串比较，被证据文件里被截断的 `target` 坑出两条假阴性（18/20），改正后 20/20。**同一类错误，写判据的人也会犯。**

---

## 案例三：注入凑数——三条里两条是陪跑，模型会把陪跑当真

**背景**
案例二之后加了事实级去重（同一条事实会以 5 个 fact_type 标签重复入库：环境事实/关键决策/工程规矩/项目状态变化/踩坑与修法，仅前缀不同、正文与日期相同），注入预算不再被同一事实的副本占满。去重后每轮恒注入 3 条。

**生产实抓暴露问题**
秘书在生产控制台问「视频剪辑的交接包做完了吗？什么时候完成的？」，模型答「11月10号就收工了」。而记忆库里这条事实写的是 **2026-10-13 完成**。用同一份代码同一份数据复现注入，实际注入了三条：

```
1. 工程规矩 | When: 2026-10-13 | 视频剪辑交接包完成        ← 正确事实
2. 项目交付完成，日期为2026年11月10日 | When: 2026-11-10   ← 无关，被凑进来
3. 插件总线一期部署+第一号正式插件 video_ingest | 2026-10-25 ← 无关
```

**根因**
去重把正确事实的 5 个副本收成 1 条，剩下 2 个名额从候选池更深处补——补进来的条目 semantic 0.55~0.56，与头名 0.66 有明显落差。**「恒 3 条」被当成了配额而不是上限**，凑数条目成了模型的素材，于是把另一件事的日期嫁接到这个问题上。

**待改（P1，未做）**
注入预算改为「上限 + 相对门槛」：只收 semantic ≥ 头名 × 0.85（或绝对地板 0.5）的条目，宁少勿凑，2 条甚至 1 条都比 3 条里混两条噪声强。当前绝对地板 `_HINDSIGHT_MIN_SEMANTIC = 0.35` 太低，拦不住这类陪跑项。

**教训**
去重解决了「同一个事实占满预算」，却把「用噪声填满预算」暴露出来。指标（恒 3 条）本身会诱导系统做错事——凡是被当成 KPI 的数字，都要问一句「为了满足它，系统会怎么作弊」。

---

## 案例四：点火未接线——开关开了，注入一次没跑

**背景**
老板拍板开启长期记忆。开关写进生产 `xiaoju3_data/.env`（`XIAOJU3_HINDSIGHT_RAG=1`），重启实例，`/api/status` 正常，包工头报「点火成功」。

**问题怎么暴露的**
秘书不去看配置和日志，而是**像用户一样问**：生产 `/api/chat` 发三条有明确答案的工程问题，回复全是「记忆里只有一条组会」「10月25号的事不知道」。生产日志里也没有任何注入痕迹。

**根因（代码结构级）**
控制台闲聊在 `XIAOJU3_QQ_CLOUD_TAKEOVER=1`（缺省）时直接走 `main.console_cloud_chat` —— 一条**绕过 `brain.smart_ask`** 的云端快路。而 Hindsight 注入挂在 `_inject_memory_context` 里，只有 `smart_ask` / `smart_ask_stream` 会调它。`main.py` 全文除一条批量导入注释外没有任何 Hindsight 引用。真正带电的只有 QQ 通道。

**第二版踩坑（包工头记）**
把注入调用加进 `console_cloud_chat` 后仍然不通：第一版插在 **user 消息入列之前**，而 `_inject_hindsight_block` 取「末条用户消息」当召回 query，拿到空串直接静默 return。排查路径很值得记：psutil 读运行进程 env（排除开关没生效）→ CArchive 开包验符号（排除没上包）→ 日志零命中 → 才定位到调用点位置。

**落地**
`console_cloud_chat` 在 user 消息入列**之后**调 `brain._inject_hindsight_block(msgs)`（该函数自带开关判断，关闭时立即 return，零副作用；控制台与流式共用此单点，改一处两路生效）；注入日志改纯 ASCII `[Hindsight] 工程记忆注入 N 条`（emoji 在 GBK stdout 下写不进去，会把证据静默丢掉）。

**最终实抓证据**
- 生产 `/api/chat` 五轮，日志 `[Hindsight] 工程记忆注入 3 条` × 5，接线前一份日志 0 命中；
- 「历史污染根治是哪天的事」→ 答 **2026-10-27**（记忆库事实日期一致）；
- 「10 月 25 号深夜二轮终验过了没有」→ 答 **PASS**（记忆库事实一致）；
- install_gate `[PASS]` 全机唯一，版本 2.5.3.23。

**教训**
1. 开关是配置，接线是代码。**「开关开了」不等于「功能生效」**，验收必须从用户入口实抓。
2. 静默失败的功能最贵：`return` 一行不报错，谁看代码都以为通了。凡是静默兜底，都要配一条可观测的痕迹。
3. 我在批105 也犯过反向的错——按旧档案判定「首次启动向导缺失」，实际四端点与前端覆盖层都在（包工头侦察后当场更正）。**验收要实抓，不能引档案。**

---

## 本日状态（收盘）

- 生产：小橘3号 **v2.5.3.23**，`install_gate --check --expect 2.5.3.23` = `[PASS]` 全机唯一，3 进程同根。
- 开关：`XIAOJU3_HINDSIGHT_RAG=1` 已在生产环境生效，控制台链路实抓 `[Hindsight] 工程记忆注入 3 条`；`XIAOJU3_EMOTION_RAG=1` 照旧。
- 全仓：4077 passed / 18 skipped / 0 failed（秘书独立跑）。
- 提交：`df69ef6`（假体检根治 + 2.5.3.23 上产）→ `264f748`（semantic 本地重排）→ `fc02fc2`+`0d56886`（事实级去重）→ `22c81ef`（控制台快路接线）。
- 回滚锚：生产 `.env.bak-20261112-hindsight-on`（关开关）；`brain.py.bak-20261112*`、`main.py.bak-20261112-rag`；版本位回退 2.5.3.22。
- 挂账：注入凑数改「上限 + 相对门槛」（P1）；Hindsight 两条臂（bm25/cross_encoder）为何全空属服务端部署侧问题（P2，独立治）。


---

## 补记：共享记忆库与 AGENTS.md 补写 + 并行写去重（2026-11-12 17:5x-18:0x）

- **背景**：老板批「补写稿 A1-A5 / B1-B2 全要」。套装包与秘书**同轮各自执行同一批补写**，导致记忆库出现四组重复（挂账 7-10、铁律 #22、工具地图 4 行、十二节 ⑨-⑫），且其中两组插错位置（工具地图行落在表头之上、⑨-⑫ 落在章节标题之下）。
- **处置**：秘书 17:56 去重——每组保留内容更完整的一份（秘书版），删除错位/较简的那份，共删 4+1+4+4 行；脚本逐行比对旧版：**旧文 321 行只有 1 行（头部时间戳）被原位改写，其余全部保留**。去重后 392 行，六处新增各 1 处。
- **备份时点（重要，回滚锚）**：
  - `小橘3号_共享记忆库.md.bak-20261112`（17:33:40，39,034 B，321 行，sha256 `7a1720905601…`）= **补写前**版本（无 A1-A5，无重复）；同内容的 `*.bak-20261112-补写` 由套装包另存。
  - `小橘3号_共享记忆库.md.bak-20261112-dedup`（18:04:42，52,465 B，392 行，sha256 `6f9c52167965…`）= **去重后干净版**（与当次文件一致）。
  - 中间态（含四组重复的 405 行版本）**没有单独备份**——重复段是当场删的，如需复现＝补写前版本 + 各新增块原文（两份新增稿在对话与本文档中均有记录）。
- **另一处口径修正**：战果链里「批103/104 不存在」改为「**编号跳号，无独立提交**」，避免后人误读为漏记。
- **收口**：`.scratch/patch_shared_memory.py` 在干净备份确认在位后按老板批准用 `hard_delete.hard_remove` 删除（不进回收站）。


## 补录（2026-11-12 18:3x，包工头执行老板 5 项拍板）

- **去重中间态说明**：18:04 去重中间态（约 405 行含四组重复）未单独备份，以去重后 392 行版为准（sha 6f9c5216…）；补写前版 321 行 sha 7a172090… 在位。
- **夜间排班拍板**：免费包+workBoddy 双额度耗尽，老板拍板今夜（11-12 23:00）空档、明天白班补，不启用「谁有额度谁上」兜底。
- **#369 口径钉死（三端实抓）**：PC 控制台语音输入=有（xiaoju3_dashboard.py L2852 起，sounddevice+faster-whisper 本地转写）；移动端语音输入=有（mobile_app.js L3836-3878，MA2.1 麦克风 getUserMedia+MediaRecorder→POST /api/stt/transcribe——此前两轮包工头/秘书均误判「未见」，实为已落地）；移动端相册发图=无（相册仅二维码识别兜底，L671-754，非发图给模型）。待办库维持 pending 合理，建议 note 补「语音输入双端已完成，余相册发图」。


## 补录2（2026-11-12 18:5x，req_lock 闭包补全）

- **口径钉死**：删除前记 ~38MB 系低报（把 playwright 单包 38,606,082B 当总量）；实抓删除前应为 42,472,894B = playwright 38,606,082B + 其余 12 包约 3.87MB。恢复后 req_lock 13 wheel / 42,472,894B 对账无误。
- **闭包补全**：.scratch/req_lock_full/ 55 wheel（54 闭包 + setuptools），requirements-locked.txt 哈希模式未钉传递依赖（blinker 等）致 -r 直装必炸——**已知缺陷**：真断网装须用「显式 13 顶层钉版 + --find-links req_lock_full」姿势（已验证 Successfully installed 55 包），或待 lock 文件钉全传递依赖后修根。.scratch/req_lock/ 列入保留白名单——以后清理 .scratch 时此目录不许删，要删先问老板。


## 补录3（2026-11-12 19:1x，req_lock 治根两件）

- **lock 治根**：requirements-locked.txt 用 pip-tools 7.6.2 pip-compile requirements.txt --generate-hashes --allow-unsafe 重生成（54 包全钉版 + 1417 条 sha256 hash，blinker 等传递依赖全钉死）；改前备份 requirements-locked.txt.bak-20261112。验证：全新 venv 一条命令 pip install -r requirements-locked.txt --no-index --find-links .scratch/req_lock_full 直装成功（Successfully installed 54 包，哈希全过，无需补 wheel）。
- **一键离线装脚本**：仓库根新增 install_offline.py（自定位 lock 与 req_lock_full、缺文件人话报错、GBK 控制台安全 ASCII 前缀）；干净 venv 实跑 python install_offline.py 成功（Successfully installed 54 包 + [OK] 收尾）。脚本首版收尾 ✅ emoji 在 GBK 控制台 UnicodeEncodeError——今日第二次踩同一坑，已改 ASCII 前缀。
- **诚实边界**：新 lock 解析版本与 req_lock_full 既有 wheel 完全一致（直装零补 wheel 即证）；与生产 exe 冻结环境的一致性未逐包比对（生产 exe 打包走构建 venv，独立链路）。


## 补录4（2026-11-12 19:4x，包工头）

- **pip-tools 依赖提醒**：重新生成 lock 需先 pip install pip-tools（未进 req_lock 闭包），换机断网时先从 req_lock_full 装或联网补。
- **soupsieve 跨版本挂账**：soupsieve 生产 2.10 vs lock 4.1 跨两个大版本，bs4 4.15.0 无版本约束故 pip 不报错；CSS 选择器行为差异待真机验（消费方 akshare 等），挂账。
- **AGENTS.md 同步**：「开发纪律」运维脚本条补「Python 脚本 print 输出禁 emoji（GBK 控制台 UnicodeEncodeError，2026-11-12 一日两踩）」。


## 批107（2026-11-12 20:1x，包工头）P1 止血：三插件依赖显式声明进 spec

- **根因**：生产 PYZ 实锤 faster_whisper/sounddevice/akshare MISSING（语音转写/录音/选股三插件换机静默失效，与假体检同类病）；pandas/lxml 靠 import 图碰巧拉到未显式声明。修复走 B：spec 收包，不动 _deps。
- **落法**：构建环境补装 faster-whisper 1.2.1 + sounddevice 0.5.6（akshare 1.20.1 已在）；xiaoju3.spec hiddenimports 显式加 faster_whisper/sounddevice/akshare/pandas/lxml（备份 xiaoju3.spec.bak-20261112）。
- **验证（核心）**：重打包后新 PYZ（7180 模块）五模块逐个实抓全 IN；产物 dist/xiaoju3-2.5.3.23-setup.exe 166,994,344 B 备好待上产（未安装、未停生产实例——上产属拍板范围）。
- **表一重列**：13 行收敛为 11 行运行时包（av/numpy/cryptography/comtypes/pystray/uiautomation/yt-dlp/pyautogui/pyttsx3/akshare/pillow），移出 paramiko/pymupdf/reportlab 入 build 表、mcp 降表三 B 类；新增 faster_whisper/sounddevice（import 实证 dashboard L2960/L3011）。
- **表三收敛**：A 类 4（pandas/lxml/openpyxl/curl_cffi，靠 _deps 副本，待真机验）；B 类 17 历史遗留待定；GitPython 判假阳性（subprocess git 字符串命中）。
- **requirements-build.txt**：仓库根新建 819B / 15 包生产版本钉版（打包链+测试+部署运维脚本专用），与生产 freeze 不一致项 0。
- **挂账**：上产待老板发话；_deps 灰区（deploy_shutil 称不同步、安装器无接线）待方案；A 类 4 包换机依赖 _deps 完整性未验。

- **167MB 体积**：老板确认 167MB 安装包体积可接受。

## 批109 · 全仓回归 + 语音 B 方案侦察（2026-11-13 00:3x，zcode-包工头（免费）夜班）

**一、全仓回归 13 红定位与修复**（首跑 4050/13/41 → 修后重跑见后台）：
- test_f5_refresh_fix 9 条：node 驱动用 LF needle 找 F5 模块段落，工作区 console.js 被 core.autocrlf=true checkout 成 CRLF（9206 处）→ indexOf 必 -1。批84~106 时代磁盘 LF 故绿；批108 触碰后 checkout 形态显形，**非批108 内容问题**。处置：console.js 工作区 LF 归一（git diff 守恒 5 行不变，16 passed 实证）。
- test_hindsight_rag 3 条：批106-R5 相对门槛（缺 scores.semantic 的条目宁少勿凑出局）落地时，旧锚 mock 数据没带 scores 字段→全被拒。处置：旧锚 mock 数据补 scores（锚语义不变：TTL/并发拍板仍过门槛、空白仍被滤），另补 R5 门槛专项锚 test_relative_floor_drops_laggards（0.55<0.561 出局）。12/12 绿。
- test_intent_router 1 条：数据驱动表结构契约要求 patterns>0，批108 老板拍板挂起清空 patterns。处置：结构锚加挂起豁免（stock_screen 空 patterns 反向锚防回流，非挂起条目仍强制 >0）。
- 备份：tests\*.bak-20261113-005254 ×3。
- 教训（铁律二查证前置延伸）：落地「行为变更」批次时，grep 全部消费该行为的既有锚并同步口径——批106-R5/批108 都漏了这步，13 红里 4 条是同根。

**二、语音 B 方案侦察**（见战报对比表，附来源链接）。
**三、回归终态**：修后全仓 **4064 passed / 41 skipped / 0 failed / exit 0**（196.8s）——4064=4050+9（F5 修回）+3（hindsight 修回）+1（intent 修回）+1（新增 R5 门槛锚）；41 skip 含批108 挂起标记 26 条。

## 批110 · 语音关门落档 + ABCD 大盘点启动（2026-11-13 01:3x，zcode-包工头（免费））

**老板拍板三项**：①语音维持 edge-tts 晓晓，B 方案（本地开源 TTS）放弃——包体积代价过大（模型 2-4GB vs 安装包 165MB），语音非重点；后续重心转主体软件与各系统软件。**永久禁止克隆老板音色——老板隐私红线，任何 AI 不得提议或实施。**②ABCD 四方向全要。③大盘点主题=三大结构文档（架构/功能/UI 重制版 v1，交付中心/汇报资料/）的目标=三大护城河。

**批110 上产实抓**（2026-11-13 01:4x）：2.5.3.23（批108 产物 165,476,963 B）停生产→/VERYSILENT /DIR=F:\XUNandxiaoju3 rc=0/19s→install_gate --check --expect 2.5.3.23 [PASS] 全机唯一→任务计划拉起 3 进程（PID 26560/26692/36188）→/api/status version=2.5.3.23→生产 PYZ 实抓八符号：akshare=MISSING/stock_assistant=MISSING（批108 挂起双 MISSING 达标）+faster_whisper/sounddevice/pandas/lxml/bs4/agent_state.lease_manager 全 IN。事件库 deploy 条目同录。

## 批110 续 · ABCD 大盘点完成（2026-11-13 01:5x，zcode-包工头（免费））

**语音漏点一结论**：B 方案正式关门（TTS 子代理三路查证：①<500MB 模型最接近真人者 Kokoro int8 140MB，但无证据超过 edge-tts premium 音色；②免费云无更优非按量选项，gTTS 更差、百度/讯飞/阿里全是额度型转收费；③按需下载只是物流手段不改变音质上限）。唯一相邻发现（另一目标非"更像真人"）：按需下载 Kokoro int8 做「断网本地兜底+联网走 edge-tts」双模引擎可消灭断供风险（edge-tts 2026 年已 3 次 403 断供实锤），是否做取决于老板要"更像真人"（关门）还是"更稳"（有路），待拍板。

**上产实抓**（2026-11-13 01:4x）：2.5.3.23 批108 包 rc=0/19s，install_gate [PASS] 全机唯一，3 进程（26560/26692/36188），/api/status=2.5.3.23，生产 PYZ 八符号：akshare+stock_assistant 双 MISSING、faster_whisper/sounddevice/pandas/lxml/bs4/agent_state.lease_manager 全 IN。

**ABCD 差距表**：见群战报（护城河目标条目由子代理从三文档 v1 全量提取，代码现状由包工头逐条实抓对照）。盘点完停，等老板拍板排期。

## 批111 · Standing Orders 引擎侧 + HITL 密码学接线（2026-11-13 01:5x，zcode-包工头（免费）夜班）

**P0-1 Standing Orders 引擎**（UI 6.5 按铁律一拆给秘书 UI 文档节后另批实施，本批只做引擎侧）：
- 新建 agent_state/standing_orders.md（四段结构：可以自己干/必须先问/什么时候不打扰/什么算例外；「必须先问」段含工具名直配条款 system_manage/adb_tap/desktop_run_skill/restart_service）。
- proactive.py 加读取器：_standing_orders_path（xiaoju3 锚）+ load_standing_orders（mtime 缓存失效——老板改完下一次判定立即生效不重启）+ _parse_standing_orders（四段缺任一=文件无效）+ 保守回落（缺失/解析异常/段落不全 → reason=「规则没读懂，先按最保守的来：凡事先问你」，绝不允许按全部自主运行）。
- 判定口：_so_rule_hits（规则整句按「、：；」切动作关键词，任一≥2 字命中即中；工具名单独直配）+ standing_orders_allow（免审批）/ standing_orders_require_ask（HITL 门）。
- 语义矩阵实测：删库/动钱/覆盖生产文件/卸载程序/改注册表/ADB 全 True；查天气 False；后台信息整理/传感器采样 allow True；文件破坏后 require_ask 恒 True、allow 恒 False。
- 秘书 UI v5 落点口径采纳：页面不自己解析只消费引擎结果——load_standing_orders 返回 valid/sections/reason 即她的字段需求（条目列表+生效状态+是否回落），「原文行号」引擎侧后续按 UI 实施批补。

**P0-2 HITL 密码学票据接 tools.py**（答辩不能演头号）：
- tools._deny_high_risk 接线：standing_orders 有效且命中「必须先问」→ hitl_token.HitlManager.reserve 预留票据（上锁不执行）+ _HITL_PENDING 会话簿，返回挑战等待老板手机端确认；文件无效/未命中 → 维持协作台请示卡旧链（保守回落）；预留异常也回落旧链不阻断。
- 红线锚：未确认预留 execute 必拒（确认权只认私钥签名，同意文本不是凭据）。
- 秘书落点口径对齐：确认链后续走 dashboard /api/hitl/confirm→execute（下一批接线，预留会话簿本批已建）。

**证据**：新锚 tests/test_standing_orders.py 7 passed（四段解析/缺失回落/段落不全回落/mtime 即时生效/HITL 预留/回落旧卡/未确认不可执行）；定向回归 proactive+tools+hitl 169 passed；全仓回归后台跑（结果补记）。备份 proactive.py/tools.py.bak-20261113-015753。

**批110-续2 全仓终态**：4071 passed / 41 skipped / 0 failed / exit 0（202s）。CRLF 根治=.gitattributes（LF 入库）；HITL 测试改差量断言。批111 两条 P0 全落地。
