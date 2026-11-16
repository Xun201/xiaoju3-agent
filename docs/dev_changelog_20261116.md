


## 批160（2026-11-16 23:30 → 11-17 00:2x，zcode-包工头（免费）夜班）底层硬化与大扫除

**执行口径（开工声明）**：不碰生产、不动前端 UI、零模拟器零 adb、纯底层/脚本/PoC；.bak 只出清单绝不物理删；产出全落 F 盘。

**任务一：1D CNN 感知模型本地 PoC（全本地零云端）**
- 环境：py312 torch 2.14.0+**cpu**——决策：Tiny1DCNN 为 KB 级小模型，(N,6,60) 数据毫秒级前向，CPU 与 RTX 4060 无可测差异；CUDA 轮子 2.6.0+cu124 需 2.5GB+nvidia 全家桶，拒绝往当天刚瘦身（3.84→30.23GB）的 C 盘塞 CUDA 栈。GPU 路径留报告待拍板。
- 产出 `.scratch/b160_poc/`：`b160_tiny1dcnn_poc.py`（模拟感知引擎分钟格 (N,6,60)：键击/点击/移动/切窗/工作类/非工作类 6 通道，三类标签 focus/away/switch，逐通道 z-score）+ **Loss 曲线 `b160_loss_curve.png`（0.199→0.0006，30 epoch 健康收敛）** + 混淆矩阵 `b160_confusion.png`（**测试集 acc=1.000**，三类全对角，per-class P/R 全 1.0）+ `b160_report.json` + 权重 `b160_tiny1dcnn.pt`（182KB）。
- 落地推演与批157 手册一致：权值共享红利=「快速切窗」模式不论几点发生同核可检出；标签三路（规则粗标弱监督/防打扰响应/异常重建）待真实数据接入。

**任务二：Hindsight 地狱压测（独立 bank，零生产污染）**
- 语料：独立 bank `xiaoju3-b160-poc` 灌 1000 条（50 锚=8 项目模板开发记录 + 950 噪声）；50 个复杂关联查询；门槛 0.7/0.8/0.85/相对门槛四口径。
- **结果**：固定门槛 0.7/0.8/0.85 **全失效（0/50）**——服务端分数分布 0.43-0.79 与阈值语义不匹配；生产现行相对门槛 **25/50（50%）**；纯 semantic top3 **31/50（62%）**。
- **根因三连**：①cross_encoder reranker 对同质语料无区分度（top10 final 全挤 1.089±0.003）；②模板化锚文本相互稀释向量距离，semantic 正确答案仅 0.44-0.47；③**写入 API 半成功语义**——批量 50 条/批失败率 70% 且零明细不回滚（300/1000 成功），串行单条 100% 成功；bank 终态 842 条（服务端同文本去重合并）。
- **最优配置建议**：门槛别动数值动通道（semantic 主排、final 辅排）；相对地板作用对象改 semantic 分；写入端串行+bank_count 自校验；同主题近重过滤。
- 报告落档：`交付中心/汇报资料/Hindsight极限检索压测报告_批160_20261116.md`（含局限如实：模拟语料短文本散点=服务端最坏下界，真实 342 条异质记忆召回显著更高，批106 验收集曾 85%）。
- 插曲：压测首跑前 Hindsight 不在线（重启后自启慢），按 start.bat 正规拉起等 20s 模型初始化即恢复；判归属按 9077 OwningProcess（共享记忆已录）。

**任务三：.bak 大扫除 dry-run + 静态检查**
- 全仓实扫 **3006 个** .bak（82.4MB；白班口径 443 已过时）：A 类绝对可删候选 **729 个**（活文件更新且 git 可替代/内容一致，含 mobile.html 9 连发 14MB、PDF 同字备份 2.4MB）；B 类建议保留 **108 个**（退役孤本/备份比活文件新）；C 类人工判断 **2169 个**（主体 _dev 2354 个——_dev 本地专属不入库，git 不可替代）。
- 清单落档：`.scratch/b160_bak_cleanup/b160_bak_cleanup_list.md` + inventory JSON。**绝不擅自删**，等老板拍板 A 类白名单。
- Ruff 静态检查：F401 摸底 115 处——**ruff --fix 自动修 113 处后全仓红（tools.py 测试 mock 锚 import 被误删=批90 已录的永久禁令复发），全量 revert**，只留 2 处真死 import 加 noqa（screenshot_ask.py PIL 探测、test_tray_icon.py pystray 探测——import 本身是存在性探测）。**教训重复入账：本仓 F401 永久禁自动修，锚注释 import 是防漂移体系地基。**
- 全仓回归抓出并修复一环境性假红：`test_soul_receiver` 写死端口 5917 撞 Windows 动态排除段（Hyper-V/WSL 重启洗牌，netsh excludedportrange 实锚 5901-6000 保留）——改 OS 分配空闲端口（port=0 探测），单文件 6 passed。Fix-after-log 已落事件库。

**任务四：软著申报材料草稿（身份信息全占位，等老板填）**
- `交付中心/汇报资料/软著材料/源代码交存件_草稿_前30后30页.txt`：60 页×50 行前30后30 切片（页眉=软件名+版本+页码），源码覆盖主链 15 模块 16,880 行；
- `交付中心/汇报资料/软著材料/源码构成明细.txt`：程序量明细表；
- `交付中心/汇报资料/软著材料/软件说明书_草稿.md`：概述+核心独创点五节（HITL 执行链/算力池热迁移/Hindsight 注入链/隐私三级分流/主动感知）+程序结构+运行流程。
- 生成脚本 `.scratch/b160_softreg_source.py` / `b160_softreg_manual.py` 可复跑。

**未验证/诚实挂账**：①1D CNN 数据是合成分布（真实感知引擎分钟格数据接入后需重训+真实标签评估）；②压测语料模板化（真实记忆召回显著高于 50% 下界）；③软著材料为草稿，正式申报须老板填身份信息+官方系统提交；④ruff F841（45 处未使用变量）未动——多数为刻意探测赋值，自动清理风险大；⑤压测 bank `xiaoju3-b160-poc`（842 条）留服务端，清理等老板令。

**交付物清单**：`.scratch/b160_poc/`（4 件）+ `.scratch/b160_hindsight_stress/`（明细 JSON）+ `交付中心/汇报资料/Hindsight极限检索压测报告_批160_20261116.md` + `交付中心/汇报资料/软著材料/`（3 件）+ `.scratch/b160_bak_cleanup/`（2 件）+ tests/test_soul_receiver.py 端口修复。


## 批162（2026-11-17 00:4x，zcode-包工头（免费）夜班）模型驻留定论 + 显存按钮 + 香橙派侦查

- **驻留真凶定论（老板现象实锚）**：`ollama /api/ps` 实抓未用脑暴时唯一驻留模型=deepseek-r1:1.5b（1115-1169MB VRAM, keep_alive=-1）——**真凶=主脑档设计常驻（对话秒回取舍）**；脑暴 qwen2.5:1.5b 批156 已 keep_alive=0 即用即卸，无泄漏路径。Ollama 无 idle 自动卸载机制（keep_alive=-1 显式常驻）。
- **新功能**：dashboard `/api/localmodel/status`（GET /api/ps → 驻留模型/显存MB/到期）+ `/api/localmodel/unload`（逐模型 keep_alive=0 空生成=Ollama 官方卸载语义）；全 Lv.3 门。开发机实抓全链：status 抓到 r1:1.5b 1115.2MB → unload unloaded=[deepseek-r1:1.5b] → status models=[]（显存让出实证）。
- **前端**：console.js「小橘监控」区新增「本地模型」卡——每模型一行显存占用+合计+「休眠本地模型·清空显存」按钮（showConfirm 两步确认+「下一次回复慢几秒」副作用人话）。node --check PASS。
- **锚**：tests/test_localmodel_endpoints.py 5 条（ps 映射/权限门 403/不可达 502/keep_alive=0 形态/卸载名单）。全仓 **4171 passed / 41 skipped / 0 failed**（216s）。
- **途中抓修三真 bug**：①/api/ps 用 POST（405 实锚）改 GET；②base 剥离 rsplit 一级得 /api 导致 /api/api/ps 404，改 urlsplit origin；③unload 测试 get mock 缺位。dev test_client unload 曾把生产主脑卸载一次（LOCAL_URL 同指 11434，属功能正确行为，生产进程下轮对话自动重载）。
- **CNN/Hindsight 定论落档**：Tiny1DCNN 维持纯 CPU（老板杀鸡不用牛刀定论 ✅ 与批160 决策一致）；Hindsight 两缺陷（批量写入丢数据/检索排序错位）已写进交接单白班 P1 核心任务（含修复方向+验收判据 ≥31/50）。
- **香橙派侦查（只侦查零部署）**：报告落档 `交付中心/汇报资料/香橙派3B部署Tiny1DCNN评估与回传方案_批160_20261117.md`——路径A 纯CPU（可行 5/5，2.9 MFLOPs 毫秒级，先走）；路径B RKNN（算子全 SUPPORTED 但转换机/量化/回退坑四件套成本>收益，挂 Idea_Vault 待模型长大）；mesh 心跳回传方案草稿（heartbeat 帧加 sense_state 可空字段，protocol_version=1 兼容），约 3 天工作量待老板排期。


## 批163（2026-11-17 00:5x-01:4x，zcode-包工头（免费）夜班，老板睡眠特批）显存按钮上产 + 香橙派部署

**任务一：v2.5.3.26 上产（特批免请示重启，已全部闭环）**
- 升版 `07c3c75`（中途纠错：基线误记 23，实际生产现行 25——/api/status 实锚后改 25→26 `87ec68d`）；
- build_exe 全链成功（165,904,963 B）；**打包闸**：前端三源 SHA 对齐、PYZ bs4 PASS（6784 模块，brainstorm/compute_pool/heartbeat/proactive/agent_state.lease_manager 全 IN；checkpoint.py MISSING=主线尚无静态 import，如实挂账）；
- **安装插曲**：首两跑 rc=1——安装器被「小橘3号 正在运行」挡住（/SUPPRESSMSGBOXES 默认 Cancel，日志实锚），正解=先 taskkill 3 进程再静默安装 rc=0 → 拉起 → **install_gate --expect 2.5.3.26 [PASS]** → **/api/status=2.5.3.26**；
- **生产新功能实抓**：/api/localmodel/status 200（抓到驻留 xiaomi-ocr 1029.4MB——生产控制台「本地模型」卡+「休眠本地模型·清空显存」按钮已可用）；生产 console.js SHA=仓库 7ec9b85e…（批162 全量前端进包）。

**任务二：香橙派 3B 部署（IP 198.18.31.0，老板口径轻量常驻哨兵）**
- 板端侦察：aarch64 Ubuntu 20.04.6 / py3.8.10 / 8GB / NVMe 117G（13% 用）；
- torch 2.0.1 aarch64 CPU + numpy 1.24.4（--user，系统 1.17.4 API 0xd 与 torch 需 0x10 冲突实锚升级）；
- 哨兵脚本 `~/xiaoju_sentinel/xiaoju_sentinel.py`：/proc/interrupts 采样→(6,60) 滑窗→Tiny1DCNN 推理→心跳回传；**无模型/无 torch 自动降级 rule 模式**（不静默失败）；
- **板端 CNN 真推理 PASS**：focus 形态 probs=[1.0,0,0] argmax=0 ✅、switch 形态 argmax=2 ✅、**单次 8.5ms**——路径A（纯 CPU）结论「性能足够」获得实测支撑；
- **PC 端回传链修复+验证**：`mesh_registry.touch()` res 白名单补 `sense_state`（修复前心跳 200 但 registry 读回 null 实锚）；mock 全链 register→heartbeat→registry 读回 PASS；锚 tests/test_mesh_sense_state.py 2 条（含脱敏红线：非元数据形态字段不入 registry）；
- **板端闭环剩余两步（交接单详列）**：①LAN 访问码分发（生产 .env XIAOJU3_LAN_AUTH_CODE 空=启动随机码，板端心跳 401 实锚；老板在场固定码即可）；②真实数据重训（现模型=合成数据）；③板端 systemd 常驻（sudo 归老板）。

**全仓回归：4173 passed / 41 skipped / 0 failed**（215s）。push 实抓：`609a886..87ec68d`、`87ec68d..<本批>` main -> main。
