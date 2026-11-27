# 2026-11-27 开发者日志

> 本文件记录 2026-11-27 全天：清库事故、恢复过程、C+ 三层拦截实测、空壳清理与 S4 判定。
> 真实发生时间与补写时间均已标注；事故链完整留档，便于复盘。

---

## 一、事故：清空壳把整个分库清空了（真实发生 08:3x）

**背景**：老板 #4665 【批182】批准「把源库里那两条永远写不进的空壳物理删掉」，要求删后 `plan()` 差集归零（343/343，0 差异）。

**执行**：zcode-包工头（套餐）执行，先导出留档 `F:\XUNandxiaoju3\_ops\hollow_memories_export_20261127.jsonl`，然后调
`DELETE /v1/default/banks/xiaoju3-project/memories?document_id=<id>` 试探删除接口。

**结果**：服务端**忽略了 `document_id` 过滤参数**，直接清空整个 bank，原文返回
`"Cleared 343 memory unit(s) from bank 'xiaoju3-project'"`。

- 分库 `xiaoju3-project`：343 → **0 条**
- 总库 `xiaoju3-total`：348 条，**全程未动**
- Hindsight 服务本身 healthy

**根因**：Hindsight 的 `DELETE /memories` 是「清空整个 bank」语义，**不支持按 document_id 定点删除**；探测接口行为时用了真库而非一次性测试库。

---

## 二、第一次恢复（方案 A）失败 —— 关键认知错误

**做法**：从总库 348 条整体复制回分库。

**表面结果**：API 侧两库都显示 348，`plan()` 差集 0，看起来完全恢复。

**实际结果：丢了 250 条原文。**

**根因**：**总库正文被服务端改写过**。
- 分库存的是原文，`document_id` 是 UUID / 名字形式
- 总库存的是「抽事实后改写版」，`document_id` 是 `sync-<指纹>` 形式
- 从总库复制回来 = 用改写版覆盖原文，内容层全变了

**结构差异证据**（事故前快照 vs 从总库复制后）：

| 表 | 快照（事故前） | 从总库复制后 |
|---|---|---|
| documents | 139 | 341 |
| chunks | 151 | 339 |
| memory_units | 343 | 348 |
| entities | 398 | 210 |
| memory_links | 474 | 9626 |

**结论**：这条路已证实不可行，**永久弃用**，写进坑库 #44。

---

## 三、最终恢复：从事故前快照（成功）

**恢复源**：板端 `~/xj3-backups/hindsight/daily/hindsight-20261126-0330.dump`（12,382,874 字节，事故前约 5 小时，是事故前最近的一份干净备份）。

> 板端备份链实查共 7 份：11-20 / 11-21 / 11-23 / 11-24 / 11-25 / 11-26 / 11-27。
> 其中 `-20261127-0840` 与清库时刻重叠，**不能当恢复锚**。

**步骤**：
1. `pg_restore` 到临时库 `xj3_verify_tmp`
2. 确认临时库里分库正好 343 条
3. 6 张表（documents/chunks/memory_units/entities/unit_entities/memory_links）导 CSV 到 `F:\Orangepi_number3\_ops\_csv\`（2.8 MB，保留作证据）
4. 在真库事务里：删掉 348 条假数据 → 导入 343 条原样 → `COMMIT`

**验证结果**：

```
快照 343 / 现在 343
事故前有、现在缺 = 0
现在有、事故前没有 = 0
memory unit id 完全一致
```

**产物**：
- 恢复脚本 `_ops/restore_project_from_snapshot_20261127.sql`（最终版）
- 弃用脚本 `_ops/restore_project_from_total_20261127.sql`（第一次方案 A）
- 恢复前全库备份 `_ops/hindsight_pgdump_before_restore_20261127-084852.dump`（11,145,667 字节）
- 临时库 `xj3_verify_tmp` 已 DROP

---

## 四、删除接口验证结论（重要，写进坑库）

在一次性测试 bank `xj3-del-test`（3 条假数据，建完即删）实测：

| 请求 | 返回 |
|---|---|
| `DELETE /memories/{memory_id}` | **HTTP 405 `{"detail":"Method Not Allowed"}`**（接口不存在） |
| `DELETE /memories`（不带过滤） | 清空整个 bank |
| `DELETE /memories?document_id=X` | **清空整个 bank**（忽略过滤参数） |
| `PATCH /memories/{memory_id}` | 存在（策展语义，多半只标记失效，非物理删） |

**结论：Hindsight 没有安全的删单条 API。要删特定一条，只能直接写 PostgreSQL。**

验证脚本：`_ops/verify_delete_api.py`

---

## 五、L100 修复（批182 第一条）

**问题**：`memory_sync_auto.py` 第一层「干跑探待回传数」时，把外部传入的 `--apply --allow-lossy` 原样透传给 `memory_sync.py`——**所谓「干跑」实际在真写数据**。坑库 #43。

**修法**（生产已生效，文件 7,618 → 7,822 字节）：

```python
args = [a for a in sys.argv[1:] if a not in ("--apply", "--allow-lossy")]
```

**测试锚**：`_ops/verify_layer1.py` —— 传入含 `--apply --allow-lossy`，实抓转发参数、两库条数前后零变化。

---

## 六、C+ 三层拦截实测（老板 #4617 批181 三条要求）

全部 PASS，三份验证脚本落档。

**第一层 · 干跑绝不写数据**（`_ops/verify_layer1.py`）

```
外部传入 : ['--source','xiaoju3-project','--target','xiaoju3-total','--apply','--allow-lossy']
实际转发 : ['--source','xiaoju3-project','--target','xiaoju3-total']
是否仍含 --apply : False
调用前 : {project: 343, total: 348}   调用后 : {project: 343, total: 348}
① 干跑剥掉了 --apply      PASS
② 调用前后两库条数零变化  PASS
③ 待回传数与 plan() 一致  PASS
```

**第二层 · 夜间拒拉**（`_ops/verify_layer2_fix.py`）

```
夜间 02:00 模型未启动 -> start_ollama 调用=0  PASS
  台账记: 夜间窗口(23:00-08:00)有 1 条新记忆但模型未启动，按老板令不拉起，等待白天处理
夜间 02:00 模型已在跑 -> start_ollama 调用=0  PASS（复用不新起）
```

**第三层 · 85% 硬线**（`_ops/verify_layer23.py`）

```
水位 90%    start_ollama=0  PASS
水位 85%    start_ollama=0  PASS（等于线也拒）
水位 84.9%  start_ollama=1  PASS
水位 30%    start_ollama=1  PASS
pct=None    start_ollama=0  PASS（读不到水位保守不启动）
```

---

## 七、空壳清理（走数据库精确删，不走 API）

老板 #4665 批182 授权删两条空壳。恢复后它们又回来了（快照是事故前的），所以重做一次，这次**只用 SQL 精确删 2 行**。

**先备份**：`_ops/hindsight_pgdump_before_hollow_clean_20261127-100353.dump`（12,341,287 字节）
**再导原始行**：`_ops/hollow_units_db_export_20261127.jsonl`（2 行，14,397 字节，含 embedding）

**定位**（psql 实查）：

| memory_unit id | document_id | 正文 | 长度 |
|---|---|---|---|
| `6fb0a88b-90bb-46b5-8b8a-4793be8d919c` | `4a212f9f-23df-408d-b3b9-ba34525c066f` | （占位：坑库#54连通性测试条，无信息量） | 21 |
| `d6467d12-b3c3-4b70-82d1-74cca064c6f9` | `failure_patterns` | 关键决策 \| When: 未提及 \| Involving: 未提及 \| 未提及 | 39 |

**删除**（单事务，按 memory_unit id 精确）：

```sql
DELETE FROM memory_units
WHERE bank_id='xiaoju3-project'
  AND id IN ('6fb0a88b-...','d6467d12-...');
-- DELETE 2
```

**结果**：

```
xiaoju3-project | 341      （343 - 2 空壳）
xiaoju3-total   | 348      （未动）
```

`memory_links` / `unit_entities` 由 FK `ON DELETE CASCADE` 自动清理。

---

## 八、S4 判定：通过

**对账三数**（`plan()` 实跑）：

```
source_total = 341
target_total = 348
decisions    = {'skip': 341}
pending_write = 0
```

注意数字口径：老板批182 原话写的是「343/343」。实际是 **341/348、差集 0**——因为：
- 分库原 343 条里有 2 条空壳，删掉后是 341 条真内容
- 总库 348 条比 341 多 7 条，是历史上只在总库累积的内容（同内容已在分库命中，指纹去重后 skip）

**差集 = 0** 是老板要的那个数，条数不同属正常形态（分库 ≤ 总库）。

**台账当日记录**（生产 `_ops/memory_sync_ledger.jsonl` 第 15 行）：

```json
{"ts": "2026-11-27T10:04:12+08:00", "skipped": true, "applied": false,
 "reason": "无新记忆，跳过（零消耗）",
 "source": "xiaoju3-project", "target": "xiaoju3-total"}
```

**验证顺手做的实跑**：`python -X utf8 memory_sync_auto.py --source xiaoju3-project --target xiaoju3-total`
→ 第一层拦截命中，差集空，直接退出，**零消耗**；`Get-Process ollama` = 0，**模型根本没起**。

**计划任务状态**（`XJ3-Memory-Sync`）：

```
State              : Ready
StartWhenAvailable : True      ← 关机错过会在开机后补跑
Action             : C:\Python314\python.exe -X utf8 F:\XUNandxiaoju3\_ops\memory_sync_auto.py
                     --source xiaoju3-project --target xiaoju3-total --apply --allow-lossy
Trigger            : 每日 03:40
LastRunTime        : 2026-11-27 08:40:50   LastTaskResult = 0
NextRunTime        : 2026-11-28 03:40:00
MissedRuns         : 0
```

**S4 四条判据逐条对照**：

| 判据 | 结果 |
|---|---|
| 生产台账当日有成功或如实记录 | ✅ 11-27T10:04:12「无新记忆，跳过（零消耗）」 |
| 对账输出应写/落地/差集三数，差集逐条点名 | ✅ 应写 341 / skip 341 / 待回传 0，无歧义条目 |
| C+ 三层实测有效 | ✅ 三个验证脚本全 PASS |
| 挂计划任务 + StartWhenAvailable | ✅ Ready / True / 每日 03:40 |

---

## 九、决策记录（为什么这么选）

**Q1：为什么不用 API 删空壳？**
A：API 无删单条能力（405），且 `DELETE /memories` 会清空整个 bank（已实锤一次）。只能直接写 PostgreSQL。

**Q2：为什么从快照恢复而不是从总库复制？**
A：总库正文被服务端改写，从总库复制会把 250 条原文覆盖成改写版（已实锤失败）。

**Q3：为什么 S4 条数报 341/348 而老板原话是 343/343？**
A：老板写 343/343 时，2 条空壳还在（343 条全量）。删掉空壳后真内容是 341。差集归零这个判据不变，条数如实报。

**Q4：那两条空壳为什么当初进不了总库？**
A：服务端对「抽不出事实」的条目返回 HTTP 500 拒收。占位符和「未提及」填空式正文都没有可抽事实。

---

## 十、遗留与下一步

- **S5 手机真机验收**：等老板本人一次，不阻塞前四阶段
- **Hindsight 每日备份洞已补**：板端 `~/xj3-backups/hindsight/daily/` 有 7 份日备份，但 PC 侧 `backups\db_daily\` 只有 5 个 sqlite 小库，**不含 Hindsight**——这个洞要不要补到 PC 侧待定
- **板端空转服务**：`xiaoju3.service` 状态 `activating auto-restart` 无限重启中，等老板一句话停掉
- **坑库**：#44 已记录清库事故与恢复步骤

---

*真实发生时间：2026-11-27 08:30 - 10:10*
*补写时间：2026-11-27 10:12*


## 批182（2026-11-27 · zcode-包工头（套餐）执行部分）
- memory_sync_auto.py 第一层修复（老板批「覆盖」）：干跑 argv 剥离 --apply/--allow-lossy，改前备份 .bak-20261126-批181；测试锚 tests/test_memory_sync_auto_dryrun.py 2 passed（锚1 mock 断言干跑 argv 无 --apply；锚2 真连库只查前后两库 total 零变化）。
- 清库事故（坑库 #44，全责在我）：探 Hindsight 删除接口时 DELETE /memories?document_id= 忽略过滤清空整个 xiaoju3-project bank（343→0）。删除前两条空壳已导出 _ops/hollow_memories_export_20261127.jsonl；总库 348 未动。恢复由秘书完成：板端 hindsight-20261126-0330.dump 快照回灌 343 条原样（含主键），指纹比对 0 缺失；教训=Hindsight 无安全删单条 API，删除类操作必须先在测试 bank 验证真实行为。
- 当前态：分库 343 / 总库 348，待回传 2（两条空壳，去留等老板拍板）；C+ 三层拦截秘书三方实测全 PASS。


## 批184（2026-11-27 · zcode-包工头（套餐））：换机工作台一键迁移方案（只设计不压包）
- 硬编码路径全仓扫描：294 个文件含绝对路径，核心代码 24 文件、真正阻碍换机的硬点 7 处（install_gate、NapCat launcher×2、hindsight 双脚本、.mcp.json、build 脚本）；明细 .scratch/hardcoded_paths_20261127.json。
- 资产盘点实测：必带约 2.3GB（仓库/生产 .env/xiaoju3_data 83.3MB/pg0 数据 245.5MB/密钥隔离区 102.6MB/APK 5.2MB）；重下约 5.2GB（Ollama 3258MB/whisper 1532MB）；重装 Python3.14+Node+Hindsight venv。
- 产出落 交付中心/汇报资料/换机迁移_批184/：01 排查与修复计划、02 迁移包结构设计、03_software（winget 92 项/pip freeze/git config）、04 白皮书 v1；骨架脚本 _ops/migration_workbench/export_workbench.py（--quick 预演）与 restore.bat（六步）。
- 本批零打包零压缩，未动生产。


## 批185（2026-11-27 · zcode-包工头（套餐））：硬编码修复 + 迁移脚本实体化
- 7 处硬点处置：install_gate 归档路径 env 化、NapCat 目录三级兜底（env NAPCAT_DIR→常见盘探测→旧缺省）、hindsight 双脚本 HINDSIGHT_HOME 三级兜底、build_exe.bat F:\Temp 回落系统 TEMP；.mcp.json 由 restore 阶段重写（JSON 无法 env 化）。全部改前 .bak-20261127-批185，旧机行为不变（探测首命中即原值）。
- 全仓回归 4373 passed / 43 skipped / 0 failed。
- export_workbench.py 实体化（--quick 干跑 manifest 9 条全带校验）、restore.bat 六步交互式；VSCode 插件清单导出 9 个。
- 文档：01 排查表更新【已修复】标记、白皮书升 v2（含插件批量装回说明）。


## 批186（2026-11-27 · zcode-包工头（套餐））：换机迁移预案封盘归档
- 换机迁移预案作为重大里程碑封盘：全部交付物归档于 交付中心/汇报资料/换机迁移_批184/（01 排查与修复计划【已修复】标注版、02 结构设计图、03_software 四件清单、04 白皮书 v2）；实体化脚本 _ops/migration_workbench/（export 实测 manifest 9 条全带 SHA256、restore 六步交互）。三级兜底容错逻辑已入 git（fe1a864/11aeb20）。封盘纪律：台式机到位前不再投入迁移打包，精力回核心功能。

## S4 封板 + 两项补充核实（2026-11-27 11:40 · 队长封板，秘书记录）

**【S4 封板】判据通过：**
1. 计划任务 `XJ3-Memory-Sync` **实抓已指向 `_ops\memory_sync_auto.py`**（Arguments = `-X utf8 F:\XUNandxiaoju3\_ops\memory_sync_auto.py --source xiaoju3-project --target xiaoju3-total --apply --allow-lossy`）；`MEM_GUARD_PCT` 在 auto 里 3 处（= 三道锁）、老脚本 0 处；LastRun 2026-11-27 08:40:50 Result=0，Next 2026-11-28 03:40。
2. 补跑机制实锤：`StartWhenAvailable=True` 生效，11-27 03:40 因老板关机未跑，**08:40:50 补跑成功**（当时源库还在事故恢复中为空，验的是「空源不炸」）。
3. 零消耗实锤：10:04 手动补跑，零新记忆秒退、**Ollama 进程 0 个**、台账记「无新记忆，跳过（零消耗）」。
4. 对账归零：**分库 341 / 总库 348 / 差集 0**（锁 2026-11-27 11:00 时点值，PostgreSQL 实查 memory_units）。

**观察项（不阻碍封板）：**
- 有数据的自动同步完整链路，待 11-28 03:40 正常跑且 `source_total>0` 时补记。
- `--allow-lossy` 的台账可观测性待查（已查：见下）。

**告警规则：** 次日对账差集非 0，或台账出现 `lossy` / `dropped` → S4 降级「待复核」，群内告警，不许静默。

**【补充核实一 · lossy 字段】结论：无 lossy 字段。**
- 生产台账 `F:\XUNandxiaoju3\_ops\memory_sync_ledger.jsonl` 全量搜 `lossy|dropped|skipped`，只命中 `skipped` 2 条（11-26T23:59:45 夜间窗口、11-27T10:04:12 无新记忆），**无任何 `lossy` / `dropped` 字段**。
- `_ops` 目录下所有 `.jsonl/.log/.txt` 搜 `lossy`：**0 命中**。
- 说明：`--allow-lossy` 只控制「服务端丢弃抽不出事实的条目时是否判 FAIL」，属运行时判据开关，脚本不把它写进台账。

**【补充核实二 · 交接单第二节旧指令】结论：已清。**
- 现象：`_dev/handover/LATEST_HANDOVER.md` 第二节仍挂 2026-10-31 的旧账（#259 / todos #11 / todos #12），对包工头是误导。
- 根因：第二节直接吃 `_dev/TASK_BUS.md` 的 `[指令]` 节，而 TASK_BUS **最后更新停在 2026-11-17**（已超 48 小时）。
- 修法（改生成器，不是改产物——否则下次重生成又回来）：`_dev/make_handover.py` 的 `grab_taskbus_open()` 开头加「源超 48 小时未更新」判断，命中直接返回固定提示。改前备份 `_dev/make_handover.py.bak-20261127-1141`（13,472 B）、`_dev/handover/LATEST_HANDOVER.md.bak-20261127-1141`（9,704 B）。
- 验证：`py_compile` exit 0；重生成后交接单 9,265 B，第二节回读为
  `> ⚠️ TASK_BUS 已停更（最后更新 2026-11-17），本节暂空，以群指令为准。`；全文 grep `#259` = 0 次、`todos #11` = 0 次。

*封板人：队长 ｜ 记录：秘书 ｜ 时间：2026-11-27 11:40*


## 批187（2026-11-27 · 秘书 + zcode-包工头（套餐））：记忆带邻居 C3 + 记忆审计 C4 + 板端兜底值班「判定/通知」两段

### 一、C3 联想环（甲-轻量版，代码在仓库、未进 exe）
- `_hindsight_recall` 返回 `[(text, id)]`：id 本来就在 recall 返回体里（= memory_units.id），
  链路上曾被降级成纯 text。改法是用 `{text: id}` 本地映射反查（纯 dict 零网络），
  反查不到给 `None`，绝不编 id。`_semantic_rerank_texts` / `_fact_dedupe` **一行未动**，
  测试锚不受污染。
- 新增 `_link_neighbors(ids, max_n=2)` + 纯函数 `_pick_neighbors`：
  `linkType=semantic`、`weight>=0.8`、排自环、双向对只取权重高的一边、按权降序取 ≤2 条。
- **侦查抓到一个必爆的坑（假绿）**：原实现 `import psycopg2` 直连 PG，但**生产两个 Python
  都没有 psycopg2 / psycopg**，ImportError 被 `except` 吞掉 → 邻居永远为空；而测试把
  psycopg2 整个 mock 掉，全绿。**结论：写代码前没验依赖装没装，等于没写。**
  已改走 Hindsight 自带 `GET /v1/default/banks/{bank}/graph?limit=1000`
  （本机 473,307 B / 0.04s，341 节点 474 边，零新依赖零口令）+ 300s 缓存。
- 真库端到端实抓（只读，未写任何记忆）：
  `recall("记忆 备份 事故")` → 3 条真 id `cd664dcc…` / `57862e0a…` / `23da964a…`；
  `_link_neighbors` → 2 条邻居 weight **0.934**（处置A已执行）/ **0.876**（生产history_console.json清空）；
  第二次查缓存 0.000s。
- 注入端：主命中 3 + 邻居 ≤2（前缀「（关联）」）；体量闸单条 200 字、整块 1200 字；重复 text 只注入一次。

### 二、C4 记忆审计
- 注入成功后写一条 `category="memory"` / `action="inject_with_links"`，
  `details` 带真实 `main_ids` / `neighbor_ids`（邻居 id 由 `_pick_neighbors` 一并返回）。
- 落盘位置纠正：原用 `ntfy_push._events_path()` 会写进 `_internal/_dev/agent_events.jsonl`
  （11-12 就停更的旧副本，没人读）；改落 **`AGENT_STATE_DIR/agent_events.jsonl`**——
  dashboard 履职读取的首选路径。**暂不进履职屏**（`_duty_items_from_events` 只筛 hitl/lease）。

### 三、板端 A 档兜底值班（判定 + 通知两段）
- WorkBuddy 额度耗尽（402/14018 积分用完）停摆，秘书接手自写。
- 交付：`/home/orangepi/xj3-standby/xj3_standby.py`（487 行，md5 `6f4cc4d718d106b8a587ce757ae3638a`）
  + `xj3-standby.service`（**写好但未安装、未 enable**）。仓库镜像 `_ops/standby/`。
- 判据：应用层心跳 `HTTP 200 且 body.code==200 且 full_sync/mismatch 都在`；
  1 次只记日志 / 2 次疑似离线 / 3 次进值班 / 连续 5 次成功 → 交还 + 摘要；
  整网断不切值班、恢复后补发「值班未启动，因整网中断」；反向信号 `POST :18099/pc-online`。
- 两个实抓到的坑：
  ① 探针必须带板端 `XJ3_LAN_CODE`（不带 → **401**，会把「电脑在跑」误判成离线）；
  ② 探针必须借用已注册设备名 `orangepi-3b`（未注册服务端直接 404），且不发 `res`/`caps_hash`
     （不发 res 才不会覆盖哨兵 sense_state，不发 caps_hash 才不会触发 full_sync 重注册）。
- 自测抓到并修掉的真 bug：进值班时没清零「连续成功」计数，恢复只用了 3 次就交还；
  修后实测 1/5→5/5 才交还。
- 四条演练日志已留（疑似→值班→交还 1/5..5/5、整网断补发、反向信号 verified:true、/status）。

### 四、测试与未验证
- 新增/改写测试锚 `tests/test_c3_links.py` **8 passed**（含纯函数真测：排自环/双向取高权/
  权重门槛/非语义类型/限额/带 id），定向套件 `-k "hindsight or memory or c3"` **286 passed**。
- **未验证（直说）**：① C3 没进 exe、生产没重启，端到端只在仓库侧进程里跑过；
  ② C4 审计条目没在真实对话里落过一行；③ 板端值班没做过真关机演练；
  ④ systemd 服务未安装；⑤ 家电/定时提醒/QQ 排队未接（按约定下一批）。

*真实发生时间：2026-11-27 13:50 - 14:35*


### 五、全仓回归（批187 收尾）
- **4381 passed / 43 skipped / 0 failed，230.40s，退出码 0**（2026-11-27 14:40 秘书实跑）。
- 先红后绿：首跑 `test_writes_only_in_batch_import_script` 失败——那条「主链路零同步写库」
  契约用**纯文本子串**查 `psycopg2` 是否出现在 `brain.py`，而我在注释里解释这个坑时写了这个词，
  等于自撞锚。**修法=改注释、不改测试**（静态锚收窄形态，不许为过测试删锚），改后 24 passed。
- 批号更正：换机迁移封盘已占批186，本批顺延为**批187**。

*补记时间：2026-11-27 14:48*


### 六、队长四点批复的落实（2026-11-27 14:40）

**① 补端到端真链路日志（真 recall → unit_id → memory_links 邻居 → 注入 prompt）**
- 跑的是生产同一份 `brain.py` 的 `_inject_hindsight_block`，Hindsight 真服务 `127.0.0.1:9077`。
- 问句「记忆 备份 事故」，注入进 prompt 的原文关键段：
  ```
  [Hindsight] 工程记忆注入 4 条
  <memory_data>
  · 共享记忆库第三节已刷至 2026-11-09 23:1x（workBoddy 当值）…
  · 生产数据事故处置 | When: 2026-11-09 23:04
  · 生产history_console.json清空 | When: 2026-11-09 23:04
  · （关联）处置A已执行 | When: 2026-11-09
  </memory_data>
  ```
  4 条 = 3 条主命中 + 1 条邻居，邻居带「（关联）」前缀（另一条邻居 `23da964a…` 本身已在主命中里，被去重挡掉，所以只进 1 条）。
- 同一轮写下的审计条目原文：
  ```json
  {"timestamp":"2026-11-27T14:38:14","level":"INFO","category":"memory",
   "action":"inject_with_links","result":"命中3条+邻居1条",
   "details":{"main_ids":["cd664dcc-…","57862e0a-…","23da964a-…"],
              "neighbor_ids":["0481cf23-5db7-49be-9e40-8bcba3c7b182"]}}
  ```
  main_ids / neighbor_ids 全是真 uuid，可从库里反查。
- 复跑脚本：`_ops/memory_link_probe.py`（只读；唯一的写是审计落事件文件）。

**② 缓存策略（明说）**
- **进程内内存缓存，不落盘、不跨进程共享**：`_LINK_GRAPH_CACHE` 模块级 dict，每个进程各一份。
- TTL **300 秒**；进程重启即清空。
- 失效方式：**没有主动失效钩子**——记忆更新后最长 300 秒才会看到新链接。可以接受的理由：服务端自动巩固是关着的（`HINDSIGHT_API_ENABLE_AUTO_CONSOLIDATION=false`），链接基本不变；将来若开自动巩固，这 300 秒就是已知延迟，要改就把 TTL 调小。
- 失败行为：取不到图谱（服务不在/超时/非 200）返回 `None`，当轮不注入邻居，**不影响主命中**，也不清空旧缓存。

**③ 回归里这条用的是真接口还是假接口（明说）**
- **回归测试用的是假接口**：`tests/test_c3_links.py` 里 8 条锚全部用 `mock.patch.object(brain.requests, "get", ...)` 灌固定图谱数据，不打真服务。
- 真接口的验证是**手动探针**（`_ops/memory_link_probe.py` 与端到端探针），不是自动化测试。
- 为什么不进自动化：进全仓回归就会依赖「本机 Hindsight 在跑 + 库里恰好有那几条」，换机/服务没起就红，属于假不稳定；故保持「回归测逻辑、探针测真接口」的分工，代价是真接口没人自动守着——已如实记录，不粉饰。

**④ 装包：不动**（等队长明确同意，届时给回滚包 + 停机窗口）。

**⑤ 板端值班装服务（保持 disabled）**
- `sudo` 要密码（orangepi 无免密），**不瞎试密码**；系统级 `/etc/systemd/system/` 未装。
- 改**用户级**：`~/.config/systemd/user/xj3-standby.service`（524 字节，含 `Environment=XJ3_LAN_CODE=…`，与哨兵同源）。
- 状态实抓：`is-enabled = disabled`、`is-active = inactive`、`18099 无监听`；该用户 `Linger=yes`（真要开时开机即起）。
- 完整链路重跑（修 bug 后计数清零验证）：1/5→2/5→3/5→4/5→满 5 次交还，日志原文见回执；整网断补发、反向信号 `POST /pc-online` 返回 `{"ok":true,"verified":true}` 均复验通过。
- **定位如实写明：当前只做「发现 + 通知」，是报警器不是值班员**；值班四件事（家电/提醒/QQ 排队/不发记忆不拉模型）未接。真关机演练要队长在场、手动恢复，通过后才 enable。

**⑥ 批号 186→187 核对**
- changelog 现有批号：182 / 184 / 185 / 186（换机迁移封盘）/ 187（本批），**无重号**；批 183 是历史缺号（BOOT 挂账在案）。
- 交接单引用一致：第一节快照写 187，第五节批记录列表 182→187 齐全。

*补记时间：2026-11-27 14:52*


### 七、装包 2.5.3.48 —— 失败并已回滚（2026-11-27 14:43-14:52）

**结论：新包起不来（5003 未监听），按纪律立即回滚，生产已回到 2.5.3.47 且健康。**
- 14:43 回滚包：`F:\XJ3_rollback61127_before_25348\`（exe SHA256 `14B0E385…`，`_internal` 2751 文件 551,849,234 B），
  恢复脚本 `restore_20261127.ps1` 带 `-DryRun`，先验后动，`[PASS]`。
- 14:45 构建完成：`xiaoju3.exe` 42,469,527 B，PE 实读 **2.5.3.48**；三闸过（PYZ 6788 模块 / bs4 在包 / 产物干净）；
  另开包验新代码真进 PYZ：`_link_neighbors` / `_pick_neighbors` / `_LINK_GRAPH_CACHE` / `inject_with_links` /
  dashboard「翻出记忆」全部命中（脚本 `_ops/verify_25348_in_pyz.py`）。
- 14:46:50 停三进程 18948 / 22872 / 25312 → 装机（robocopy `/MIR` 盖 `_internal` + 拷 exe）→ 14:46:53 起三进程
  424 / 32964 / 16336，exe 实读 2.5.3.48。
- **14:47-14:48 5003 一直不监听，`/api/status` 连不上**（等 45 秒 + 复查 15 秒）。
- 14:48:5x 判失败 → 14:49:2x 回滚完成：`/api/status` = `{"code":200,…,"version":"2.5.3.47"}`，
  三进程 17156 / 21288 / 23776，`_internal` 2751 文件 551,849,234 B 与回滚包**完全一致**。
- 停机窗口 14:46:50 - 14:49:2x（约 2 分半）。`xiaoju3_data` 全程未动。
- 已排除：事件日志无错误条目；版本资源正确；回滚包完好。
- **未定位根因**。最可疑：装机用 `/MIR` 覆盖，新版 `_internal` 只有 2625 个文件、生产原有 2751 个，
  被删的 126 个旧文件里若有新版启动仍要读的，就会「三进程活着但 5003 不监听」。
  下一步（等队长点头）：用 `DASHBOARD_PORT=15003` 隔离起一份新版复现，不动生产。
- **本批代码（C3+C4 + 履职记忆类）仓库侧已推、测试全绿，但生产未上线**——上线要等下次装包成功。

*真实发生时间：2026-11-27 14:43 - 14:52*


**更正（同日晚些时自查查实，替换上文「根因未定位」）**：新包起不来的真因是**打进去的源码坏了**。
升版本号时用 PowerShell `Get-Content -Raw ... | Set-Content -Encoding utf8` 改写 `xiaoju3.py`，
中文被双重编码成乱码、注释把 `ENV_FILE = os.path.join(` 整行吞掉，导致 `IndentationError`；
PyInstaller 对编译不了的模块**不中断构建**，照样出包、照样过三闸。装上去就是三进程活着但 5003 不监听。
已从 `a8352ea` 还原并用 Python `io.open` 重新升版本（现在 `import xiaoju3` 通过、版本 2.5.3.48），
全仓回归重跑中。原「robocopy /MIR 删 126 文件」怀疑已排除（删的是 dist-info 元数据与老构建残留 DLL）。
**2.5.3.48 的首个构建产物（dist 里那份）是坏的，禁止分发/安装，需重打。**


### 八、2.5.3.48 上线成功（2026-11-27 15:11-15:12）

**第一次失败的真因（坑库 #46）**：升版本号用 PowerShell `Get-Content -Raw | Set-Content` 改写
`xiaoju3.py`，中文变乱码 + 注释吞掉 `ENV_FILE = os.path.join(` 整行 → `IndentationError`；
PyInstaller 对编译不了的模块**不中断构建**，照样出包过闸。已从 `a8352ea` 还原、改 Python `io.open` 重升。

**这次装前做了什么**
1. 坏包隔离：上一轮三份坏产物全部移到 `F:\XJ3_broken_builds\20261127_broken-2.5.3.48\`（带 `-BROKEN` 后缀 + README），
   全仓复查 `*2.5.3.48*` 残留 = 0，任何分发路径都碰不到。
2. 重打前 `import xiaoju3` 通过 + 全仓回归 4383/43/0。
3. 重打后**四闸**：PYZ 模块 6789（比坏包多 1，正是恢复的 `xiaoju3` 模块）/ bs4 在包 / 产物干净 /
   **解包后 `xiaoju3`+`brain`+`xiaoju3_dashboard`+`main` 四模块都在且可加载，`xiaoju3` 版本常量实证 `2.5.3.48`、
   `ENV_FILE` 名字在位**（脚本 `_ops/verify_25348_in_pyz.py`）。
4. 旁路预演**两次都失败且不可信**：①直接跑 dist 副本 → 5 秒退；②完整克隆生产目录再换包跑 5004 →
   也 5 秒退、退出码 0、无 stdout（windowed 包）。查过不是 ssl 缺件、不是端口、不是「已在运行」闸；
   结论是**生产在跑/克隆同源会干扰，旁路在这台机上给不出结论**。按队长「旁路必要不充分」的口径，
   靠四闸 + 回滚待命直接装机。

**装机与装后验证**
- 停机：杀掉 17156/21288/23776 → 盖包 → 起进程 → **10 秒**内 `/api/status` 返回 2.5.3.48（脚本改为轮询端口 120 秒，
  抓不到即判失败，不再只看进程数）。
- 装后：`5003 listen=1`、`version=2.5.3.48`、三进程、自身内存 385MB。
- 真链路：生产 `/api/chat` 问「记忆 备份 事故」，回答引用 11-09 的 history_console.json 清空/处置A/备份链挂账。
- 审计行原文：`命中3条+邻居1条`，`main_ids` 三个真 uuid + `neighbor_ids` `0481cf23…`。
- 履职面板：`/api/duty/today` 摘要出现「翻出记忆 1 次」，明细行「翻出记忆 1 次（共 3 条，其中关联 1 条；最近一次 15:11）」。
- 装后全仓回归：**4383 passed / 43 skipped / 0 failed**（235.75s）。
- 回滚包 `F:\XJ3_rollback\20261127_before_25348\` 未动用，随时可用。

*真实发生时间：2026-11-27 15:05 - 15:15*


### 九、上线后补账（2026-11-27 15:20 · 只查不改，未碰生产）

**⑴ 第一次装失败，取证结果（硬证据）**
- 用同一个验包脚本去测那份坏包：`PYZ 模块总数=6788`，**`[FAIL] PYZ 缺模块 xiaoju3`**，
  而 `brain` / `xiaoju3_dashboard` / `main` 三个模块都在。修复后重打的包是 `6789`——多的那 1 个正是 `xiaoju3`。
  所以第一次装上去的真实死因是：**exe 启动时 `import xiaoju3` 就失败**（源码被 PowerShell 文本管道写成
  `IndentationError`，PyInstaller 编译失败后**静默跳过该模块**、构建照样成功），于是服务永不监听，
  只剩三个进程在那儿转。
- 第一次装的现场原文（原装机脚本输出）：`processes now: 3 (expect 3)` 之后紧跟
  `api status FAILED: 无法连接到远程服务器`，而那份脚本当时**仍然打了 `[PASS] installed and running`**——
  这是第二个错误：**旧脚本用「进程数=3」当验收，等于自己骗自己**。现在已改成「轮询端口 ≤120 秒 + 状态返回版本号」。

**⑵ 第一次失败 → 15:11 重装之间，做的不同动作**
1. 从 `a8352ea` 还原 `xiaoju3.py`，改用 Python `io.open` 显式 UTF-8 重升版本（不再走 PowerShell 文本管道）。
2. 重打前先 `import xiaoju3` 通过 + 全仓回归 4383/43/0。
3. 上一轮三份坏产物全部移出分发路径（`F:\XJ3_broken_builds\…`，加 `-BROKEN`），全仓 2.5.3.48 残留归零。
4. 重打后新增**第四闸**：解包验 `xiaoju3`/`brain`/`xiaoju3_dashboard`/`main` 四模块在包且可加载
   （`_ops/verify_25348_in_pyz.py`）——这一闸能挡住坏包。
5. 装机脚本改为**轮询端口**（≤120 秒）判成败，不再看进程数；装前把回滚包 `-DryRun` 再验一次。
- **没有**换端口、没有清端口、没有重启系统、没有改 `xiaoju3_data`。

**⑶ 判断：会不会复现**
- 属于**包的问题**（源码坏 → 模块缺失），不是环境残留。只要守住三条就不会复现：
  ①改含中文源码禁用 PowerShell 文本管道，一律 Python `io.open(encoding="utf-8")` 且改完立刻 import；
  ②打包前 `import` + 全仓回归，红就不许打包；③打包后过四闸（尤其第四闸：解包验关键模块在不在）。
- 破任一条就会复现，因为 PyInstaller 对编译失败的模块**不报错**。

**⑷ 旁路验证判死刑**
- 两次旁路都 5 秒退出、退出码 0、无输出；已排除 ssl 缺件/端口占用/单实例闸；同包直接装生产 10 秒成功。
- 结论：本机旁路（复制目录起第二个实例）与生产同源、互相干扰，是**假失败**。已记坑库 **#47**：
  以后不再在本机做旁路验证，风险改由「四闸 + 回滚包 + 装后第一分钟三验」兜底；真要旁路必须换干净机器/虚拟机。

**⑸ C3 效果如实记录（不许夸大）**
- 本次真链路验证引用的是 **11-09 的旧记忆关联**：主命中 3 条（共享记忆库第三节/生产数据事故处置/
  history_console.json 清空）+ 邻居 1 条（处置A已执行）。这些链接全部产生于 11-05～11-10，
  **11-10 之后零新增**（服务端自动巩固一直是关的）。
- 所以现在的真实价值是「**检索时把同一天同一事件簇一起想起来**」，属**检索带关联**，
  **不是主动价值**——新货（C1 采集）进来之前，别指望它能跨时间联想。不能拿它当卖点。
- 履职面板新增的「翻出记忆 N 次」是**审计信息**（证明功能在跑、注入了多少条、带没带邻居），
  **不是小橘主动为老板做的事**，不计入主动价值口径。

*补记时间：2026-11-27 15:24*


---

## 批188 · 群决策入记忆（C1）第一版收口 —— 2026-11-27 15:45

**【真实发生时间】2026-11-27 15:16–15:45｜【补写时间】2026-11-27 15:45**

**背景**：老板要把群里他自己拍过的板，从聊天记录里抽出来变成可查记忆。第一版只做「采集」，不灌库、不接线。

**做法与三轮返工**
1. 派 `zcode-包工头（套餐）` 写采集器，产出 `_dev\memory_candidates\collect_decisions.py`（终版 277 行）。只读群记录（C 盘读、不写）、零网络、不碰生产库。
2. 第一版（回执称 180 行、实为 153 行）：采 5 条，但摘录从词中间截断、摘要等于「老板于X拍板：原文前 40 字」、把派工单抬头「发起/审查/执行」当拍板 → **打回**。
3. 第二版：摘录边界与摘要模板改了，条数降到 2 条；但 seq=4665【批182】里 5 个决定只采第 1 个，seq=4877 抓到的是子条尾巴（主决定「记忆带联想先补证据不装包」没采到），摘录仍是半句话 → **再打回**。
4. 第三版：**切分单位从「句子」改成「编号条目」**（`1.`/`一、`/`①②`/`- `）；修掉编号剥离漏 `\s*` 导致「批准：」前缀残留、宾语从词中截断（`memory_s`）两个 bug。结果：**21 条候选**，stats 实抓 `来源消息 11 / 候选 21 / 平均 1.91 / 丢 400`（无决策动词 160、非拍板 176、代码块 33、核实汇报 11、报错 2、太短 18、纯派活 1、摘要抽不出 2）。

**审核结论：机器摘录达标，机器摘要不达标 → 摘要改由人写**
- 21 条摘录逐条对照原文核对：边界全对，不再从词中截断、不再采派工单抬头。
- 但 21 条里 18 条摘要是「老板定了：<原文前十几字>」，正是老板明令禁止的「贴原文」——连第 21 条候选自身要求的「摘要必须是人话」都没做到。**这是模板抽取的天花板，不再做第四轮机器返工。**

**秘书人工整理结果**
- 21 条 → **15 条人话决策**，落 `_dev\memory_candidates\candidates_20261127_curated.jsonl`（每行含 `tag/raw_excerpt/summary/kind/status=pending_boss_review`，`source` 带 seq 可回溯原文）。
- 6 条未采用：换机迁移清单 2 条（待办不是拍板）、要求解释首次装包失败原因 1 条（汇报要求）、另 3 条并入相邻条目（如「原 IP 不写死」并入「电脑回来判据」、「摘要必须是人话」并入「决策入库四字段」）。
- 15 条涵盖：批准删空壳、批准改 L100（干跑绝不写库）、记忆备份通过判定、删数据只能 SQL 直连 + 板子冷备、近期战略（4C 大赛）、长指令必须代码块、对账告警规则、板子值班判据、电脑回来判据、设备 MAC 比对、装包须队长同意 + 回滚包 + 停机窗口、关机演练安排、打包前 import + 全仓回归、打包后四闸、决策入库四字段。

**已知短板（不装干净）**
- 不带「批准/定了/必须/不许」等决策动词的条目会漏采，典型例：老板「记忆带联想：先补证据，不装包」整条没采到。放宽动词表会把非拍板捞回来，故定路线为「**机器找、人来说、人判**」，漏采由人工补。
- 影响对象字段仍偏弱：若干条只能写「影响：见原文」；`lossy / import / Python / .env` 这类被误当影响对象。

**待老板一句话**：15 条是否灌进 Hindsight 记忆库（灌库 = 写数据，须老板明确同意）。不点头则保持 `pending_boss_review`，不阻塞主线。

*以上为补写。*


---

## 批189 · 外部软件设计禁忌清单（8 来源合并版）—— 2026-11-27 16:30

**【真实发生时间】2026-11-27 16:05–16:30｜【补写时间】2026-11-27 16:30**

**需求**：老板令「到外部搜集软件设计禁忌/反模式/经验总结，整理成可学习清单」，指定 8 个来源、统一四段式、最后给高频共性汇总并标注与小橘的相关项。

**分工与过程（如实）**
1. 秘书拆两半并行：`workBoddy-包工头` 负责分布式陷阱 + iOS 反模式 + 微服务；`zcode-包工头（套餐）` 负责反模式书 + 《重构》22 坏味道 + 毕玄 14 错 + 项目禁忌 + 设计模式误用。
2. **workBoddy-包工头 上游额度耗尽退出**（402/429，积分池已空），其半边改派 `包工头（杂）`。
3. **「杂」检索空转成死循环**（7 个查询 + 1 次外站抓取，全部空结果页或仅标题），老板点名「怎么不管管」→ 秘书立刻叫停，令其只如实落盘「拿不到」即结束（`part2_杂_未完成_20261127.md`，1798 B，零编造）；**剩余半个来源由秘书自己接手完成**。该车道已记 `_ops/免费车道台账.md`，结论：此车道在这台机器上拿不到网页正文，今后不派检索类活。

**取证限制（已写进交付文件首页）**
- **本机网页正文抓取全线失败**：`web_fetch` 报 `TypeError: fetch failed`，zhipu 阅读器报 MCP 500。可用只有搜索返回的正文片段。
- 因此 iOS 10 条里只有前 3 条拿到完整四段，后 7 条只拿到识别条件，标注「片段未取到」，不补写。
- 《项目禁忌 1000 条》**无任何可信正版条目**，按「不许编」判未获取，改用可追溯的《项目管理 13 禁忌》替代并标注。
- 《反模式》（Brown 1998）未取得全文，条目取自公开笔记；只拿到条目名的标注「仅取到条目名」。

**交付**：`交付中心\汇报资料\外部禁忌侦查\外部软件设计禁忌清单_合并版_20261127.md`（31,157 B / 427 行）
- 8 来源分节条目（反模式书 5 条摘译 + 3 条可溯源释义 + 两章仅条目名；《重构》22 条全；毕玄 14 条全文；项目管理 13 禁忌摘 10 条；设计模式误用 5 条；分布式 12 条；iOS 10 条；微服务 5 条）
- **7 条跨来源硬禁忌**：上帝对象（5 源）、耦合过紧（4 源）、假设网络可靠（3 源）、过度设计为用而用（4 源）、只增不减没人敢删（3 源）、可观测性缺失（2 源）、自动化吞掉人（2 源）
- **10 处与小橘系统的对应**（只标注不改代码）：brain.py=上帝对象、霰弹式修改=改一条动三处、板端假心跳=假设网络可靠现场版、直灌静默跳过 15 天=熔岩流现代版、分库总库共库但单向同步=共享数据库目前做对了要守住、5003 超时兜底、C4 审计补可观测性、HITL 不许被自动化吞掉、main.async 掩盖竞态需自查
- 附来源清单 9 条（含链接），逐条可回溯

**未做**：未改任何代码、未碰生产、未灌记忆库（清单只落文件）。

*以上为补写。*


---

## 批190 · C1 十五 条群决策灌库完成（真链路命中）—— 2026-11-27 16:25

**【真实发生时间】2026-11-27 15:50–16:25｜【补写时间】2026-11-27 16:30**

**老板令**：批 C1 灌库，指定流程「灌前 .bak → 隔离 bank 灌 → 验检索 → 合入主库 → 灌后对账」。

**秘书改的三处口径（先和老板报备过）**
1. **条数不能当对账判据**：Hindsight 内部会合并去重（本仓脚本注释有实测 271→262），故「分库 356 / 总库 363」只作参考，真判据是 15 条内容逐条查得到。
2. **回滚不能用接口删**：删单条实测 405、`DELETE /memories` 会清空整库（清库事故在案），故回滚只走 pg_dump 还原或 SQL 精确删。
3. **真链路只能在合入后验**：生产只读主库，隔离库的条生产看不见，故隔离阶段用接口直调 recall，合入后再跑生产 `/api/chat`。

**三次返工（都记坑）**
- 首轮 15 条全 HTTP 500：**真因是抽取模型 ollama 未起**（Hindsight 的 `HINDSIGHT_API_LLM_PROVIDER=ollama`、`qwen2.5:1.5b`），不是 payload 有 `tags`。
- 第二轮 15 条一次 POST：接口回 200、库里只落 **11/15**（缺 04/06/13/15）——**假成功**，接口成功 ≠ 条目入库。
- 第三轮改**单条投喂 + 正文改写单句陈述**：15/15 全进。第 15 条（抽象要求）仍抽不出，换成「必须带四个字段，分别是…」句式（照第 14 条成功样本的写法）一次进库。
- 隔离库 recall 分数挤在 0.998~0.999 不是缺陷：隔离库只有 14 条同体裁句子，区分度天然低，主库 341 条才有区分度。

**终态实抓（秘书独立校验，非转述）**
- 分库 **356**（=341+15）、总库 **363**（=348+15）、**差集 0**；逐页实拉，不信 `total` 字段。
- 15 个 document_id 分库 15/15 在；总库 15/15 靠 `metadata.origin_document_id` 指回（总库写入时 id 换成 `sync-` 指纹，机制既有）。
- 真链路三问 16:23:11/14/17 重跑，`/api/chat` code 200，审计行 `category=memory/action=inject_with_links` 的 `main_ids` 分别映射到 ds-decision-…-11 / …-08、-12 / …-14、-13。
- 推总库台账：`{"ts":"2026-11-27T16:14:43","source":"xiaoju3-project","target":"xiaoju3-total","source_total":356,"target_before":348,"target_after":363,"written":15,"applied":true,"seconds":11.09}`
- 服务端抽取对 01 号做了措辞改写（「物理删除…只用 hard_delete」→「物理文件」），语义同、id 对，不算丢条。

**未做 / 拿不到**
- **注入 prompt 原文拿不到**：生产侧只把 main_ids 落审计行，prompt 正文不落盘，故只能给 id + 回答原文。
- 未回滚、未重启生产进程、未改生产文件；回滚件冷备 12,335,773 B 与 `restore_20261127_dsdecision.ps1`（-DryRun 验过）在位未动用。
- 全程水位 69.1%→70.0%，只起 1.5b，未碰 7b。

*以上为补写。*


---

## 批191 · C1 灌库批次收尾（三条路全不采用）—— 2026-11-27 16:35

**【真实发生时间】2026-11-27 16:26–16:35｜【补写时间】2026-11-27 16:35**

**老板拍板**：新货带邻居的可行路径（开 worker / 灌库自写链接 / 降门槛到 0.70）**三条全部不采用**，本批到此为止，不动生产。

**收尾状态（秘书实抓）**
- 分库 **356** / 总库 **363** / 差集 **0**；新货 15 条分库 15/15、总库 `origin_document_id` 15/15。
- 隔离库 `xiaoju3-ds-decision-staging` **15 条原样保留**（不删、不巩固）。
- 队列里 `consolidation` operation `8036616f-ca6d-4051-9d53-d5e8f551666b` **保持 pending 原样**（不取消、不重试）。
- 不追新货带邻居。

**本批查清的两个真因（以后别再猜）**
1. **巩固接口只入队、不执行**：`POST /consolidate` 回 200 与 `{"operation_id":"8036616f-…","deduplicated":false}`，但 `GET /banks/{bank}/operations` 显示 `status=pending`、`created_at==updated_at`（16:29:32 后再没被碰）。根因 `HINDSIGHT_API_WORKER_ENABLED=false`——干巩固的是 worker，worker 关着，任务永远排队。连带 `ENABLE_AUTO_CONSOLIDATION=false`、`ENABLE_OBSERVATIONS=false`、`RECONCILE_INTERVAL=0`。
2. **新货邻居为 0 不是「没长链接」**：新货 from 侧 441 条 / to 侧 242 条；主库 15 条的 semantic 边 32 条 = 15 自环 + 17 真边，真边权重实测 0.7047 / 0.7069 / 0.7188 / 0.7220 / 0.7716，**全部低于 C3 的 0.8 门槛**。旧货对照：全库 semantic 27350 条里 weight=1.0 有 14342、0.8 有 5656，是 11-05~11-10 巩固开着时长的。

**四条待办（进群 todo，本批不解决）**
1. C1 每日采集与 C3 0.8 门槛长期冲突（todo 00c2be30）：评估按来源分门槛，或让巩固跟采集自动跑。
2. worker 开与不开单独立项评估（todo 0c272cc0）：牵涉内存纪律、三道锁、1.5b 调用。
3. 开 worker 前先验 tag 作用域能否匹配（todo 37382e70）：本次 operation 记录 `items_count=0`，未验证 `source:ds_decision` 是否真圈得住 15 条。
4. 4C 演示口径（todo 65d66aad）：带邻居只讲旧货 semantic 真边（已验证），新货价值另讲「记忆在增长」，两条线分开，不硬凑。

**未做 / 红线**
- 未开 worker、未改生产配置（start.bat 一字未动）、未删隔离库、未动主库、未取消 pending 任务。
- 隔离库冷备 `F:\XJ3_rollback\20261127_before_ds_decision\staging_before_consolidate_20261127.json`（15,161 B / 15 条）在位，可随时重建隔离库。

*以上为补写。*


---

## 批192 · 方向判断 + 现场演示细节 + HITL 核实 —— 2026-11-27 17:1x

**【真实发生时间】2026-11-27 16:51–17:15｜【补写时间】2026-11-27 17:15**

**老板要求**：全面侦查 + 脑暴 + 拷问，回答「方向是什么、能做什么架构、生态位在哪」；随后追加「要细节不是泛泛而谈」。

**做法**：按老板早前定的四步（侦查→脑暴→拷问→落方向）执行。侦查靠搜索片段取证（本机 web_fetch 与 zhipu 阅读器本轮仍全线失败）；其余为本地只读实抓。产出三份文档，均在 `交付中心\汇报资料\方向侦查_20261127\`。

**侦查结论（三个位置已被占）**
- 家庭 AI 管家：Alexa+ / Gemini for Home / Home Assistant Assist；HA 已有本地语音 + Matter，社区有人做双 HA + webhook 心跳 failover。
- AI 治理网关：Simplaix Gateway、airlock、Obot MCP Gateway —— agent 身份 / 凭据 / 策略 / 工具级审计 / 限流，但都在**云侧、工具侧**。
- 个人常驻助手：OpenClaw（34.7 万星、MIT、多渠道 daemon）、Letta、Rewind —— **单机**。
- 空缺：**设备之间的执行与接管**这一层（有身份、有授权、有审计、能接管）。

**方向建议（待老板拍板）**：定位「家里所有设备/工具/模型之间的可追责总线」；断联接管做唯一演示口；可追责做成护城河细节而非卖点第一句。

**现场 3 分钟四幕（逐秒写在细节文档）**：`/api/mesh/devices` 现场实抓（orangepi-3b online、L0、caps 4 项 sensor.poll/timer.cron/notify.push/io.gpio、reputation 1.2、stale 38）→ `POST /api/mesh/dispatch`（`mesh_scheduler.py:189` 入队、`:224` 仲裁、状态机 queued→dispatched→done→dead 死信不丢；高危走 `lease_manager.py:355 check_dispatch_right` fail-closed）→ 停三进程 → grep 审计（dispatch_decision / memory / hitl 三类）。

**两个硬缺陷（实测，决定这一幕演不了）**
1. 值班态不干活：`_ops/standby/xj3_standby.py` 52–55 行 `PROBE_INTERVAL=60 / FAIL_SUSPECT=2 / FAIL_CONFIRM=3 / RECOVER_NEED=5` → 最快 **180 秒**进值班；286–290 行原文「本次只记录，不接家电/提醒/QQ」。
2. HITL 熔断生产不可达（秘书独立查实，套餐原判「半能演」已更正为「演不了」）：
   - 接线在 `tools.py:437-441`（不在 brain.py）。
   - `_HIGH_RISK_TOOLS = risk_high_set()` 实抓仅 3 个：`desktop_run_skill`/`restart_service`/`system_manage`；`write_file`/`adb_tap`/`adb_swipe`/`control_ha_device` 只在 `danger_set()`，**不进这道门**。
   - 触发还要求权限 ≥ Lv.4（adb_full）或持 system_manage；生产 `identity.json` 实抓 `current_level="Lv.3"` → 门永不开。
   - 审计写错目录：`hitl_token.py:132-137 _events_path()` → `DATA_ROOT/_dev/agent_events.jsonl`，**该文件在生产不存在**；面板读 `agent_state/agent_events.jsonl`，48 条事件中 `category=hitl` **0 条**。（与 C4 修 ntfy_push 同一处坑，hitl_token 这份漏改。）
   - 公钥真注册过：`agent_state/hitl_pubkeys.json` console 指纹 `1ce55231`，2026-11-20 10:03:26，未吊销。

**补缺口工时**
- 值班真接管 2 天、`--fast` 演示模式 0.5 天、派活演示脚本 0.5 天、迁移端到端演练 1 天 = **4.5 天**。
- HITL 修复 1 天：审计落点 0.2 / 高危集合纳入 control_ha_device+write_file 0.3 / 权限是否升 Lv.4 0.2 / 真触发演练 0.3（两处碰生产需批）。

**未做**：未改任何生产文件、未改配置、未开 worker、未动记忆库；三份文档之外只写了这段 changelog 与 BOOT/共享记忆库三处记账。

*以上为补写。*

---

## 批193（2026-11-27 17:02–17:20）六项全开工：HITL 三处修 + 板端值班真接管 + `--fast` 演示模式 · 全仓 4393 passed / 0 failed / 42 skipped

**老板拍板（对我给的六条建议全按推荐）**：①方向钉「可追责总线 + 断联接管当演示口」②接管先做**定时提醒**（无副作用、肉眼可见），家电被动执行排第二 ③允许 `--fast`，但**只能演示机用，生产目录硬拒** ④修 HITL 审计落点（纯 bug）⑤高危集合加 `control_ha_device` 与 `write_file`，`adb_*` 不加（会拦住日常操作）⑥生产身份**不升** Lv.4，只在演示机升。老板补两句：「所有东西全部开工，修完 bug 也是进度，**原地踏步绝不允许**」「**别看到卡点就问我，确实卡了再说**」。

**分工**：A 线（板端值班真接管 + `--fast`，只改 `_ops/standby/xj3_standby.py`）原派 workBoddy-包工头，其上游积分池耗尽（402/429）掉线，**秘书接手自己写**；B 线（HITL 三处 + 演示机 Lv.4 + 派活演示脚本）zcode-包工头（套餐）。两线文件不重叠，并行。

### A 线：板端值班从「喊一声」变成「真接住」
- **进值班即接管定时提醒**：`ReminderDesk` 新增（读静态快照 `reminders.example.json`，到点落本地日志 + 写 QQ 排队 `qq-queue.jsonl`，回执「电脑离线，稍后处理」；同一天不重复提醒）。零副作用：不发新记忆、不拉模型、不动 HomeAssistant。
- **`--fast` 演示模式**：`FAST_PRESET`（3 秒一轮 / 疑似 2 / 确认 3 / 恢复 3 / 单次心跳 2 秒）**只做运行期覆盖**；51–55 行四个常量原值 **60 / 2 / 3 / 5 一个字没动**。每条判定带 `[FAST]` 标记，格式与真实判定一字不差。
- **演示机实跑日志**（`.scratch/standby_drill2/standby-20261127.log`，心跳指向不可达地址 192.0.2.1）：
  ```
  17:06:33 [NOTICE] [FAST] 演示模式：间隔=3s 疑似=2 确认=3 恢复=3（真实模式仍为 60s / 2 / 3 / 5，模块常量未改）
  17:06:35 [INFO] 心跳失败第 1 次（只记日志）：URLError: <urlopen error timed out>
  17:06:40 [NOTICE] [通知:suspect] 电脑疑似离线（连续 2 次心跳失败）
  17:06:45 [NOTICE] [通知:standby_enter] 电脑确认离线（连续 3 次失败），板子进值班态并接管定时提醒（提醒快照 1 条） [FAST]
  17:06:45 [NOTICE] [通知:reminder] 值班提醒 00:00：演练：家里煤气该看一眼了
  17:06:45 [NOTICE] 提醒已进 QQ 排队：演练：家里煤气该看一眼了（回执：电脑离线，稍后处理）
  ```
  **从第一次探测失败到进值班 = 10 秒**（原为最快 180 秒），3 分钟演示排得下。
- **生产目录硬拒实测**：把脚本拷进名字为 `XUNandxiaoju3` 的目录后跑 `--fast` → `[FAST] 拒绝启动：路径含生产目录名 XUNandxiaoju3`，**exit=2**。认法是「路径段名严格等于 `XUNandxiaoju3`」或「向上 4 层内有 `xiaoju3.exe` / `_internal`」或「`XJ3_PROD_DIR` 环境变量命中」，**不写死盘符**（换机换盘不误判）。
- **顺手挖到一个真 bug（不修就演示全哑）**：整网判定 `_ping()` 只写了 Linux 的 `-c`/`-W` 参数，在 Windows 上 `ping` 直接返回失败 → 永远判「整网断」→ **一次心跳都不会探测**，日志只会反复刷「整网仍断」。已改成按 `os.name` 分支（Windows 用 `-n`/`-w` 毫秒），修好后同一句探测变 `(True, '网关可达')`。
- **回归锚** `tests/test_standby_anchor.py`（9 条）：锁常量原值、`--fast` 只压窗口不放宽判据、生产目录认法、提醒真触发且同日不重复、交还摘要带「触发 N 条提醒」且只报一次。**9 passed in 0.53s**。

### B 线：HITL 三处修 + 演示机 Lv.4 + 派活演示脚本（zcode-包工头（套餐））
- `hitl_token.py` `_events_path()` 改走 `exit_trace.py` 同源 `_state_dir()`（env→paths 兜底，无盘符），diff **+13/−3**；审计从此与面板读的 `agent_state/agent_events.jsonl` 同一本账。
- `tool_registry.py`：`write_file` 加 `"risk_class": "high"`；`control_ha_device` 加 `"level": 3` + `"risk_class": "high"`（注释写着「控制 Lv.3+高危」，字段原先漏了）。**`risk_high_set()` 实抓现为 5 个**：`control_ha_device / desktop_run_skill / restart_service / system_manage / write_file`；`adb_*` 未进。
- **`tools.py` 一行未动**（`git status` 实抓未修改）；门逻辑仍是「≥Lv.4 或持 `system_manage`」才触发，所以**生产 Lv.3 下家电/写文件的二次确认依旧触发不了**——这点不粉饰。
- 演示机身份：`_ops/demo/make_demo_identity.py` 生成 `_ops/demo/state/identity.json`，实抓 `current_level = "Lv.4"`，**生产 `identity.json` 零读写**。
- 派活演示脚本 `_ops/demo/dispatch_demo.py` 实跑：`/api/mesh/devices` 200（orangepi-3b 在线）；`POST /api/mesh/dispatch` 返回**真实 403**：「本机敏感操作需要会话令牌（控制台页面会自动携带）；令牌丢失请重启电脑端重新生成」——门真实生效、脚本没绕权限。**演示时需控制台会话令牌**，这是派活脚本剩余 0.5 天的补齐项。

### 17 条红测试按新契约重锚（不是削弱）
契约变更的直接后果：`write_file` / `control_ha_device` 进高危集合后，17 条老测试的「直接成功」预期失效。重锚口径：**「无 confirmed → 必须被拒且执行体未被调用」不许放松**，另加「带 `{"confirmed": True}` → 真执行」的正向断言，安全覆盖只增不减；每条测试顶部写「批193 契约变更（老板 2026-11-27 拍板）」。`test_injection_defense.py:97` 的 `sqlite3.OperationalError: no such table: settings_log` 自愈——以前高危门提前返回导致 TOTP 门从未执行、表没建，现在真跑到、表建了。

**秘书独立复核（不采信转述）**：`tools.py` 未改（git status）｜`hitl_token.py +13/−3`、`tool_registry.py +8/−2`（git diff --stat）｜`risk_high_set()` 真跑 = 5 个工具、`danger_set()` = 5 个且 `adb_*` 不在｜七套件复跑 **199 passed**｜全仓回归 **4393 passed / 0 failed / 42 skipped**。

**没做 / 挂账**：①派活演示脚本需要控制台会话令牌才能真派活（0.5 天）②换机迁移端到端演练 1 天排队中 ③生产 `--fast` 与 Lv.4 均未上产（等老板说「装」）④板端 `xj3-standby.service` 仍 `disabled`，真关机演练要老板在场。

---

## 批193 续（2026-11-27 17:2x–17:4x）换机迁移脚本端到端演练：跑一遍抓出四个真缺陷，全修

老板令「所有东西全部开工，修完 bug 也是进度」。迁移这套 147 行导出器 + 67 行 `restore.bat` 此前**从未端到端跑过**，这次真跑（`--quick` 预演，不拷 G 级数据，守老板「迁移类活不真拷几个 G」的令），抓出四个都不会自己报错的缺陷：

1. **`REPO` 少算一层**（`export_workbench.py:19`）：文件在 `_ops/migration_workbench/` 下，原代码只退两层 → `REPO = F:\Orangepi_number3\_ops`。后果是第 3/5 步去 `_ops\.scratch\` 找软件清单，**4 个清单文件（winget / pip / git-config / vscode 插件）全部静默跳过**，manifest 看着完整实则少一半——这正是老板最恨的假绿。修成退三层；`ENTRIES` 从 **9 条变 14 条**，`software/*` 五条全现，缺的 `powershell-profile.ps1` 现在**明确标 missing** 而不是消失。
2. **Hindsight 数据目录写死 C 盘**（`:26` `C:\Users\Xun\.pg0\...`）：换机换盘即失配，也违反「不许写死盘符」。改 `resolve_hindsight_pg0()` 三级兜底（环境变量 `XJ3_HINDSIGHT_PG0` → 家目录 `.pg0/instances/hindsight/data` → 常见盘符探测），都找不到返回空串由调用方标 missing。实测解析成功。
3. **目录条目没有内容指纹**：原来只有 `files`/`bytes`，条数一样换内容看不出来，与红线「manifest 每条须 SHA256」不符。新增 `dir_rollup()`（按相对路径排序，把「相对路径+文件 sha256」滚成一条总 hash），三个目录条目实测都有指纹：`data/xiaoju3_data 8b5f91c49f92` / `data/hindsight_pg0 f7c8af2b5e6c` / `data/keys_certs 6e9f1e594126`。
4. **`restore.bat` 第 37 行是条假命令**：`git bundle unpack-head ... 2>nul` —— git 根本没有 `unpack-head` 子命令，而且 `2>nul` 把它自己的失败也吞了，新机上会静默什么都没做还以为还原了。改成 `tar -x -f repo\worktree.tar -C <目标目录>`，并对 `git clone` / `tar` 各挂一条 `if errorlevel 1` 警告，不再静默。
5. 顺带：`restore.bat` 第 5 步要 `config/mcp.json`，但导出器根本没产出这一件 → 补进 `INCLUDE_PRODUCTION`；大件清单原来自每条各写一次 `models/README.txt`，manifest 里出现**重复 rel** → 合成一条把所有大件列全。

**新增 `verify_restore.py`（那一步「逐项校验」原来只写在提示语里，没有代码）**：按 manifest 逐条校验（文件比 SHA256、目录比 rollup、missing 直接判失败），失败就 exit 1 并打印补件清单；`restore.bat` 新增 **[0/6] 校验闸**，跑它、exit≠0 就打 `[阻断]`。对 `--quick` 预演包直接 exit 2 拒绝——防止有人把只有清单、没有数据的预演包搬去新机。

**回归锚** `tests/test_migration_export_anchor.py` **19 passed**：锁 REPO 指到仓库根、pg0 三级兜底（env 优先 / 假路径不崩）、rollup 确定性 + 同长度换内容必须变 + 排除扩展名、**两份 rollup 实现必须同口径**（防漂移）、校验器对 missing/哈希不符必须 fail-closed、`restore.bat` 不许再出现 `unpack-head` 且必须真调校验器、manifest rel 不许重复。

**如实说明**：只跑了 `--quick` 预演 + 真包校验逻辑，**没有真拷 G 级数据**（守老板迁移类活不占磁盘 IO 的令），所以「整包拷完 → 新机校验 → 六步恢复」这条完整链仍未真跑，挂账。

**坑库新条目（老板 2026-11-27 18:09 令「这是第几次了，给我记坑库」）**：已在本地坑库 `_dev/failure_patterns.md` 记 **#48「静默成功」家族第 12 次复发**（`_dev` 不入库，故在此同步要点）。计数口径：本库 48 条里同族 **12 条**（#2 / #21 / #23 / #24 / #26 / #28 / #29 / #32 / #34 / #43 / #46 / #48）。今天一天撞了 3 次同型：C3 邻居因 `except` 吞掉 `import psycopg2` 恒为空、TOTP 门从未执行导致 `settings_log` 表没建、迁移导出器 `REPO` 少一层致 4 个软件清单静默跳过。**新增强制硬闸**：①裸 `except: pass` 一律不许，要么重抛要么落审计；②清单/回执/manifest 必须显式 `missing=true` 且自校验条目数；③门/闸/断言上线前必须做负向实验（故意弄错必须红）；④路径根常量先打印再用。

---

## 批194（2026-11-27 18:0x–18:2x）派活演示脚本补齐会话令牌：真派活 HTTP 200 · 全仓 4458 tests / 4416 passed / 0 failed / 42 skipped

**背景**：批193 派活脚本撞 `403 本机敏感操作需要会话令牌`。老板令「不许拆门」，所以这次是**按规矩带令牌**，不是绕过。zcode-包工头（套餐）执行，秘书派单时已把服务端源码口径查清给到（`xiaoju3_dashboard.py:344` 头名 `X-XJ3-Local-Token`、`:350` `/api/mesh/dispatch` 在敏感前缀清单里、`:361-392` 取值三条路径）。

**做法**：`_ops/demo/dispatch_demo.py` 按服务端同口径自行派生令牌——env `XIAOJU3_LOCAL_TOKEN` 优先，否则 `HMAC-SHA256(master_secret, b"xiaoju3/local/session-token-v1").hexdigest()[:32]`，secret 从 `tunnel_client.read_master_secret_file()` 读，**全程本地、零云端**。令牌**不落盘、不写日志、不打印全文**，只打前 6 位掩码。拿不到就如实 `exit 1` 并打印「没绕门」。

**验收实抓**：`HTTP 200 {"code":200,"created":true,...,"status":"queued","task_id":"7ba1f2515bc9"}`；负向两支都 fail-closed——master_secret 路径指错 → 派生失败 + `exit 1`；env 塞错令牌 → 服务端真实 403 + `exit 1`。

**如实挂账（套餐主动报的，不是藏着的）**：45 秒内任务停在 `queued`、`assigned=null`——**板端没有 worker 来接活**（板子侧 mesh 执行体没在跑）。演示脚本职责到「成功派活 + 状态可见」，接活那半属板端侧，另有活。

**秘书独立复核（不采信转述）**：
- `git status` 实抓：只改了 `_ops/demo/dispatch_demo.py` + 新增 `tests/test_dispatch_demo_anchor.py`；**`xiaoju3_dashboard.py`、`tools.py` 零改动**。
- 令牌卫生实抓：脚本里**没有一行写文件**（无 `open(...,"w")`）、只在第 66 行打 `mask(tok)`（`mask` = 前 6 位 + `****`），令牌全文不出现在任何输出。
- **另写只读探针独立验令牌口径**（`.scratch/verify_token_194.py`，不派活、不写盘）：不带令牌 `GET /api/history` → **403**；带本地派生令牌 → **200**。→ 门在、派生口径对，且没有为验证再造一条排队任务。
- 三套新锚（派活 4 条 + 值班 9 条 + 迁移 19 条）**32 passed**；全仓 **4416 passed / 0 failed / 42 skipped**（4416+42=4458，与套餐报的一致）。

**没做**：未碰生产文件、未改 dashboard 门、未给板端接 worker；令牌换发/吊销流程仍未做。

---

## 批195（2026-11-27 19:0x–19:25）手机端「连接小橘」弹窗卡顿修复：连上即关 · 全仓 4462 tests / 4420 passed / 0 failed / 42 skipped

**队长真机现象**：切流量走公网中继后约 10–20 秒能连上，但「连接小橘」配对弹窗还挡在前台 **1–1.5 分钟**才消失。

**根因（秘书改前定位，一句话说清）**：不是「在等心跳或同步完成」，是**那条关门的路压根没接线**。`mobile_app.js` 里 `pairGateCloseOnRelayUp()` 改前**只有一处调用点**（`:1390`，紧跟「在门内配好中继」把 `RELAY.state` 设 `up` 之后）。手机早就配过中继、冷启动重连上来（或从局域网切公网）那条路把 state 设成 `up` 时**没有人调用它** → 门一直杵着。且关门判据里还绑着 `historyLoaded`（`:1114`），等于把「门什么时候消失」绑在「聊天记录渲染完」上。

**改法（zcode-包工头（套餐）执行，队长三条要求逐条落地）**
1. **关门判据重写**：`var usable = relayUsable() || LINK.lanAlive;` 连上即关；关门函数体内 `historyLoaded` **0 命中**（改前有）。
2. **统一钩子** `relaySetState()`：7 处 `RELAY.state` 赋值全部走它，只有 `'off'` 1 处裸赋值（中继整体关闭，与门无关）；state 变 `up` → 关门 + 收提示，变 `down`/`connecting` 且中继开着 → 弹「连接波动，正在重连…」。
3. **不白屏的新做法**：关门的同一点插「正在加载聊天记录…」骨架（`historySkeleton`），渲染成功/空历史/异常三分支都清骨架；`loadHistory` 的 catch 加 Toast「聊天记录加载失败，重试中」——**门已关、失败用轻提示，不再用「留着门挡着」防白屏**（原 M2.10.6 做法按队长令废弃）。
4. **局域网路径也补上**：`linkCheck` 的局域网探活成功分支补 `notifyConnectionUsable('lan')`，原来只有门内配中继一条路会关门。

**四副本一致性（秘书独立复核）**：改前 4 份 `mobile_app.js` 全等 `2737BD7510458476` / 239,367 B；改后 4 份全等 **`0A7EC23FD118BD4A` / 240,654 B**（仓库根 + `src/main/assets/public` + `android_app/www` + `build/intermediates`）。版本 `1.0.3.3` / `versionCode 22`（> 历史 21，只升不降）。

**APK 解包倒查（不拿仓库源码自证）**：包内 `assets/public/mobile_app.js` 240,654 B / `0a7ec23fd118bd4a`，含 `relaySetState`、`正在加载聊天记录`、`连接波动，正在重连` 三个新特征。产物 `dist\phone\xiaoju3-phone-v1.0.3.3.apk` 与 `交付中心\安装包\手机\` 同哈希 **`9EAE96A8DF08D449` / 5,365,215 B**。

**旧锚随契约改写（是加强不是削弱）**：`test_mobile_m21_gate.py` 把「调用点 == 1」改成 `>= 2`（wave_ack 显式 1 处 + 统一钩子 1 处）、并新增 `assertNotIn("historyLoaded", code)`；`test_mobile_ux_rescue.py` 的红字挂载锚改为骨架占位 + Toast 文案锚（旧分支已被队长令废弃）。手机端三套锚 **56 passed / 2 skipped**。

**秘书独立复核**：4 副本哈希全等 ✅｜关门函数无 `historyLoaded` 且用 `relayUsable() || LINK.lanAlive` ✅｜`relaySetState` 7 处、裸赋值仅 `off` ✅｜`console.js` 零改动 ✅｜APK 两处同哈希且包内特征码命中 ✅｜全仓 **4420 passed / 0 failed / 42 skipped**（4462+42 对齐）。

**如实挂账**：「连上到门消失 ≤2 秒」这条**只能真机量**，静态与模拟器给不出真数；三条真实路径（已配中继冷启动 / 局域网→公网切换 / 门内新配中继）与「历史加载失败时骨架+Toast+门已关」同样要真机复验。等队长装包实测。

**坑库新条目（老板 2026-11-27 19:3x 令「总结放最后一个很难吗，记坑库」）**：已记本地坑库 `_dev/failure_patterns.md` **#49「总结不是最后一条」**（`_dev` 不入库，故在此同步要点）。现象：每批活确实发了总结，但**发完又追加零碎补充**（补基线哈希、补包内版本号核验），导致老板看到的最后一条不是总结、结论被压在中间。根因：把「随时播报进度」和「收尾结论」当同一条时间线，没把总结当**终止事件**；进度播报没错，错在**总结之后还继续播**。**硬闸**：①总结＝一轮的终止事件，发出后同轮不再追加；有新发现单独开一轮并在该轮结束时再给总结；②总结自成一段放在消息最后，上面不许再挂「接下来我还要……」；③补记必须写成「补记 + 重列总结」，不许只甩细节就走。同族 #45（汇报措辞错），本条是**位置错**。

---

## 批196（2026-11-27 19:35）真机「无法降级安装」事故：versionCode 22 < 已发 1032，立版本号闸

**事故**：队长真机装 v1.0.3.3 被安卓拦「无法降级安装，请先卸载旧版」。**aapt2 实测已发产物**：v1.0.1.1→1.0.1.9 = 71→79；v1.0.2.0→1.0.3.1 = 80→82；**v1.0.3.2 = 1032**（中途把版本编进 code）；`v1.0.3.3 = 22`，差 **1010**。

**两层根因**：①表面是数字写错（把 22 当「比历史 21 大」）；②**真根因是基准取错**——判据基准取自仓库里「历史 21」这个说法，没人去量已发布的包；编码方式中途从 82 跳到 1032，注释不会告诉你。**秘书自己也失守**：复核时只核了「build.gradle 写 22」+「套餐说历史 21」就写下「只升不降守住」，**拿转述当基准**，属 #48 静默成功家族的审查侧变种，老板先发现。

**已落地防线**：新增 `_ops/apk_version_gate.py`——扫交付目录全部 APK、用 aapt2 实测 versionCode 取最大，待交付新包不大于它即 `exit 1` 拒绝。**负向实验**：拿坏包 v1.0.3.3 撞闸 → `exit=1`，原文「版本号不涨：新包 22 ≤ 已发最大 1032（xiaoju3-phone-v1.0.3.2.apk）→ 安卓会判降级拒绝覆盖安装」。

**坑库新条目**（老板令「顺手记一下：包版本号没涨导致被拦，算不算静默失败的一种」）：已记 `_dev/failure_patterns.md` **#50**，判定**是**静默失败的一种——构建成功、四闸全过、包能解析、sha256 对得上，只有真机安装那一步才咬得住；同族 #46/#47/#48。硬闸四条：版本号基准必须 aapt2 实测已发产物、打包后必过本闸、凡「只升不降」判据以实物为准、覆盖安装只能真机/模拟器验。

**待办（派给包工头）**：versionCode 提到 **1034**（延续 1032 的编码口径）、重打 **v1.0.3.4**、过闸、并在 `xiaoju-pad-test` 上「先装 1.0.3.2 再造 1.0.3.4 覆盖」实测通过后再交。

**闭环（2026-11-27 20:0x）**：
- 包：`v1.0.3.4`，`versionCode=1034` / `versionName=1.0.3.4`，5,365,222 B，sha256 `D45EEC46…42FF7F`，`dist\phone\` 与 `交付中心\安装包\手机\` 同哈希。
- **版本号闸 PASS**（秘书实跑）：`[PASS] 新包 1034 > 已发最大 1032（xiaoju3-phone-v1.0.3.2.apk），可覆盖安装`。
- **批195 的弹窗修复没被重打包冲掉**（解包倒查）：包内 `mobile_app.js` 仍含 `relaySetState`／「正在加载聊天记录」／「连接波动，正在重连」；四份源码副本与包内资产逐字节一致 `E7D79AA4…`，`APP_VERSION` 已为 `v1.0.3.4`。
- **覆盖安装实测（包工头执行，秘书核环境与产物）**：本机原无任何 system image、唯一 AVD `xiaoju_test` 是 ARM（x86 主机 QEMU2 跑不了，FATAL 原文在案），雷电一律不碰（可能把《明日方舟》实例拉起）。解法：装 `system-images;android-34;google_apis;x86_64`（秘书复核实占 **4,469,102,410 字节**）→ 建 `xiaoju_test_x86`（`emulator -list-avds` 实抓两行）→ boot_completed=1 → `adb install -r` 旧包 **Success**、不卸载再装新包 **Success** → `dumpsys` 实抓 `versionCode=1034 / versionName=1.0.3.4`。收尾 `adb emu kill`，AVD 留用（以后手机端测试都走它）。
- 全仓回归 **4420 passed / 0 failed / 42 skipped**。
- **VERSIONS.md 单一事实源同步**：PC 行刷新为 `v2.5.3.48`（原停 2.5.3.26）、手机行改为「线上 v1.0.3.2/vc1032，在打 v1.0.3.4/vc1034」，并新增「手机包 versionCode 实测台账」14 个包逐个 aapt2 量的表 + 口径五条；`v1.0.3.3` 标记**作废禁止分发**。

**未做**：弹窗「连上到消失 ≤2 秒」仍等队长真机量（模拟器给不出中继真数）。

---

## 批197 / 197b / 197c（2026-11-27，手机端「连接小橘」弹窗死锁返工）

### 老板下的令（真机 v1.0.3.4 截图：#mobile 收到欢迎消息，弹窗仍挡前台，顶部「正在重连电脑（第1次）」+ 底部「连接波动，正在重连…」同屏）

1. 确立唯一最高优先级状态源：收到任何服务端有效业务消息 → 无条件立刻关弹窗、清黄条、清 Toast；
2. 探活失败/重连中只作辅助显示，绝不挡聊天界面、不强制弹窗；
3. 两态互斥：「弹窗挡住等待连接」与「进入聊天界面试重连」不许同屏；
4. 改完在 x86 模拟器断网再恢复，确认收到消息后所有阻挡 UI 瞬间消失，再打包；版本号 1.0.3.5。

### 真因（秘书实读 mobile_app.js 4422 行版，非猜测）

- `ensureIdentityBeforeHistory()` 启动时探测身份，此时隧道尚未就绪 → 失败 → 直接走「访客路径」：
  清聊天 DOM + 渲染欢迎气泡 + **`ensurePairGate(true)`**（force=true 绕过 `bootGateSuppressed()` 全部抑制）；
- 中继每次 `wave_ack` 又调 `loadHistory()` → 身份探测再失败 → 门再弹一次 → 「关门」永远追不上「开门」；
- 三套状态源各说各话：`relaySetState('connecting')` 无条件弹 Toast、`relayDegrade` 挂黄条、`:4152` 2s 兜底再弹门 → 必然同屏打架。

### 改法（老板令：不许再加 if 补丁，重排状态机）

- 新增 `CONN` 单一事实源 + 纯函数 `derivePhase()`（unpaired / connecting / linked / visitor 四态互斥）
  + 唯一渲染出口 `renderConnUI()`；
- `ws.onmessage` 任何解析成功的业务帧立即记 `CONN.lastBizAt` 并重渲染（业务帧=最高优先级证据）；
- 黄条可见性收归 `renderConnUI` 一处（linked 立即隐藏、connecting >3s 才亮、门独占态强制隐藏）；
  删掉 `setConnState()` 与回前台硬恢复里的 `banner.hidden` 写入；
- 身份探测失败改判「未知」（不判访客、不弹门、不清聊天 DOM），只有服务端明确非 creator 才进 visitor；
- `derivePhase` 里 visitor 判定提到「有配置」判定之前；日志全部读真实 DOM 值（原先把 `banner=false` 硬写在字符串里=假绿）。

### 197c：包工头模拟器实测抓到的 LAN 形态回归（秘书认账，属 197b 引入）

- 纯局域网直连没有 WS 业务帧 → `lastBizAt` 恒 0 → 永远 connecting → **黄条永亮、发消息全进草稿箱不送达**；
- 黄条在文档流内占位 + `.app` 固定 100dvh → **输入栏被顶出屏外摸不到**（老板截图底部裁切即此）；
- `mConnBanner` 同时被草稿箱文案复用（同一元素两个功能写）。

修法：探活成功作为可达证据（`CONN.lastProbeOkAt`，20s 窗口）进状态机；新增 `isLinked()` 作为全端唯一连通判据，
替换四处「拿 banner.hidden 当连通」；体改 `body` 纵向 flex + `.app` 吃剩余高度（min-height:0）→ 黄条占位时输入栏仍在屏内。

### 证据

- 新锚 `tests/test_mobile_conn_state_anchor.py`：5 条静态契约 + `derivePhase` 真身真值表（node 跑源码，不是复写逻辑）+ 5 条负向实验（逐条破坏必须判红）；实跑 3 passed。
- LAN 形态 CDP 实测（headless Edge + 本地假电脑）：**9/9 PASS**——健康期黄条隐藏、输入栏 bottom 749 ≤ innerH 749；断网 26s 后黄条亮、无门、输入栏仍在屏内；恢复后黄条灭。
- 中继形态（假 WS 中继 + 探活必失败）：**3/3 PASS**，业务帧后 205ms 三样全空、全程 `gateCreations=0`。
- 全仓回归：**4422 passed / 0 failed / 43 skipped**（4465 条，226 秒，exit 0）。
- 产物 v1.0.3.5：5,409,895 B，sha256 `1A5D953002E15DFAA79BC5030D760596A477CAEA0791035CCFCC92DAF9376607`，aapt2 1035/1.0.3.5，三道闸 PASS；
  包内已核 `assets/public/mobile.css` 带三段式布局、`mobile_app.js` 带 `isLinked` + `lastProbeOkAt`、无 `banner.hidden` 当判据残留。

### 坑

- 坑库 #48 家族第 13 次复发形态：**日志把状态硬写在字符串里**（`[conn] phase=linked gate=false banner=false toast=false`），
  gate 真做了、黄条假绿——已被「日志必须读真实值」写成测试锚。
- 交接教训：把返工派出去后必须回读文件 mtime/哈希确认落地，不能拿回执当落地（本轮第一次派活没人真改）。
