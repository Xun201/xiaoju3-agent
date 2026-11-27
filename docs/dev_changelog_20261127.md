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
