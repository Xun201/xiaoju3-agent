# 开发者日志 2026-11-08 · 批59：PC 2.5.3.1 第四位补丁包发版

## 背景

老板 2026-11-08 13:42 立版本号新规：「前三位版本号谨慎动，可以加第四位版本号出个 2.5.3.1，第四位随便动」。此规直接关闭批58挂账问题②（PC 补丁定版 2.5.3.1，不升 2.5.4）。13:45 老板拍板「装，准许重启」→ 批59 全链执行。

## 候选对比与拍板

| 选项 | 说明 | 结果 |
|---|---|---|
| 升 2.5.4 | 前三位动，发版级 | 被老板新规否决 |
| **2.5.3.1 第四位补丁**（选C） | 前三位不动，内部补丁递增 | ✅ 拍板执行 |

## 四位号技术可行性核验（零改动支持）

- 唯一事实源 `xiaoju3.py:249 XIAOJU3_VERSION`，全仓仅此一处硬编码。
- `make_build_assets.py version_tuple` 天生支持四段（三段补0）。
- `install_gate.py` / `gen_fingerprint.py` 全部正则实抓不限段数。
- Inno `AppVersion={#AppVersion}` 直通字符串。
- 历史先例：早期 `1.0.5.1`（内部补丁不打 tag 传统）。
- 唯一需改：`test_install_gate` 三段锚 → 放宽 `^\d+\.\d+\.\d+(?:\.\d+)?$`（改名 test_repo_version_is_three_or_four_segments）。

## 执行链

1. 版本号改 2.5.3.1；规则三处入库（用户级记忆/共享记忆库铁律#13/Hindsight）。
2. 全仓回归：unittest discover 口径 3384 条 29 fail（28 条为 unittest 口径环境差异，pytest 全过）；**pytest 口径 3673 passed / 18 skipped / 229 subtests，唯一失败即版本锚，修复后定向 26/26 绿**。教训：全仓回归以 pytest 为准（conftest.py 在 tests/）。
3. `build_exe.bat` 出包 3m44s：`xiaoju3-2.5.3.1-setup.exe` 136,230,554 B / SHA `f20ee9ac…`；构建 exe PE=2.5.3.1 实锤（setup 包 PE=0.0.0 属 Inno 常态，与旧包一致，门禁只认安装后 exe）。
4. 归位交付中心 + backups/安装包备份 + SHA 清单更新。
5. 停机 → /VERYSILENT 安装 rc=0 → 生产 exe=2.5.3.1 → 任务计划拉起 3 进程 → `install_gate --check` **[PASS] 全机唯一**。
6. `POST /api/mesh/auto_dispatch` 生产实锤 200，人话回执正常（未学会句子不装懂乱派）——批58 自动派发规则层激活。
7. 提交 `ff8e1ae` 推 GitHub；cleanup_trash 已随构建自动跑。

## 铁律沉淀

- **版本号第四位补丁规**（老板令）：前三位谨慎动须拍板；第四位随便动，补丁一律第四位递增。
- 全仓回归标准口径 = `python -m pytest tests -q`（unittest discover 少收集 268 条且 28 条环境性假红）。
