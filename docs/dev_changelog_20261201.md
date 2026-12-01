# 开发者日志 · 2026-12-01（演示剧本入库 + 2.5.4.1 统一发版包 + 板子上手机推送 + 弹窗事故根治）

> 铁律三口径：核心事实以 `_dev/agent_events.jsonl` 为准，本文件为人话叙事。
> 当日主叙事：上午把「比赛演示剧本」重写成 3–5 分钟现场剧本并入库；
> 中午弹窗事故查实是**回归测试真起 ollama**（不是 Hindsight）；
> 下午打 2.5.4.1 统一发版包装进生产，实测冷启动耗时并顺手修掉拉起器 8 秒超时的坑；
> 板子侧的「接管→手机推送」用既有 ntfy 通道接通并实测 200。

---

## 一、三大主线文档对齐（上午，已推 `10bbb2e`）

- 仓库根旧三份（架构 22,918 B / 功能 15,613 B / UI 13,786 B，2026-10-31 v2 审计版）→ 全部改名加 `_legacy` 留底，
  文首加「旧版留底、以新版为准」。
- 交付中心重制版以标准名入仓库根：架构 47,351 B（v5）/ 功能 13,277 B（v5）/ UI 18,694 B（v4）。
- 匿名读线上验证：三份新版 HTTP 200；README 三条链接指向标准名，自然指到新版。
- 补 `docs/dev_changelog_20261130.md`；`_dev/TASK_BUS.md` + `_dev/SYNC_DEEPSEEK.md` 刷到当日；交接单第二节恢复有内容。

## 二、演示剧本重写并入库（`7b6757b`）

- 老板令：推翻旧的「四大创新点演示包」，改写成 3–5 分钟现场剧本，技术底稿不当场念。
- 新剧本三场景：①拔网线（断网接管）②关电脑（板子值班）③会拒绝你也会忘记你（HITL + 遗忘权）。
  每场景写死「怎么操作 / 评委看到什么 / 惊叹点 / 成色 / 兜底」，另附一页纸「锅与锅盖」架构图（文字版 + Mermaid）。
- 老板批复：锅与锅盖理解正确，批准入库。

## 三、弹窗事故：不是 Hindsight，是回归测试真起 ollama（12:01–12:03）

- **现象**：老板报「hindsight 疯狂弹窗」。
- **实抓**：`ollama.exe serve`（pid 28464）的父进程就是 pytest 本身（pid 3500），12:01:35 起反复被拉起。
- **链路**：测试层 `TEST_ISOLATION` 把 `CLOUD_URL` 黑洞化成 `127.0.0.1:1` → `brain._cloud_reachable()` 判云端不可达
  → `_probe_local_with_launch()` 走真实拉起分支 → `local_model_launcher._start_ollama()` 真起 ollama。
- **处置**：杀掉 pytest 与该 ollama；20 秒瞬时进程扫描零新增；Hindsight 全程未重启（pid 27140，`/health` 200）。
- **根治**：`tests/conftest.py` 新增第 9 条 autouse 夹具 `_forbid_real_ollama_launch`——漏 mock 的用例会
  当场红并点名，而不是静默在桌面上开模型（拉起器自身单测放行，因为它用 mock Popen 验隐藏参数）。
  带护栏全仓回归：**4625 passed / 0 failed / 43 skipped**，全程零 ollama 拉起。

## 四、统一发版包 2.5.4.1（装机成功）

- **版本口径**：正式版三段、快照四段 → 本次为 **2.5.4.1**（`xiaoju3.py:289`）。
- **打包含四项**：四合一重负载避让（`heavy_load.py`）、按需拉起器（`local_model_launcher.py`）、
  拖拽条 300 ms 防误触（前端）、聊天正文回填（前端）。
- **验包**：PYZ 实开 6,793 个模块，`heavy_load` / `local_model_launcher` / `hindsight_tray` / `brain` 全在包；
  bs4 闸、包洁净闸全过；setup 产物 **179,878,935 字节**，已落 `交付中心\安装包\电脑\正式版\`。
- **回滚锚**：上一版 `xiaoju3-2.5.4-setup.exe`（179,786,048 字节，SHA256 `caaa0acc…`）仍在交付中心。
- **装机**：停三进程（7972/25876/28624）→ 静默装 `/DIR=F:\XUNandxiaoju3`（退出码 0）→ 拉起三进程
  （32140 → 7928 → 11280）。
- **回读**：PE 实读 `FileVersion 2.5.4.1`、`/api/status` 回 `2.5.4.1`、5003 在听、
  `install_gate.py --check --expect 2.5.4.1` → **[PASS] 已安装版本 = v2.5.4.1 且全机唯一**。

## 五、冷启动实测 + 拉起器 8 秒超时的坑（真 bug）

- **实测（本机 RTX 4060，deepseek-r1:1.5b）**：
  - 冷启动到可用：**17.2 秒** = 拉起 ollama **11.88 秒** + 首次加载并作答 **5.34 秒**；
  - 已加载（热态）每句：**0.31 秒**；闲置 60 秒自动卸载。
- **踩到的坑**：拉起器 `READY_TIMEOUT` 原为 **8 秒**，而 ollama 冷启实测要 ~9 秒才监听 11434 →
  「其实已经起来了」被判「起不来」（第一次真机实测就复现）。
- **修法**：默认放宽到 **20 秒**，仍可用 `XIAOJU3_LAUNCH_READY_TIMEOUT` 覆盖（`local_model_launcher.py:24`）。
- **剧本同步改口径**：不吹「秒回」——写死「拔线前先预热一句 → 0.3 秒级；完全冷启动约 17 秒」。

## 六、板子 → 手机：接管通知接通（ntfy 通道，实测 200）

- **老板令（剧本场景二）**：板子接管时手机必须真收到一条「电脑离线，我接管了」。
- **选路**：复用既有 ntfy 推送通道（与 `ntfy_push.py` 同一公共入口 ntfy.sh）——板子出网即可发，
  **不依赖电脑在场**（电脑这时正好是关着的）。
- **实现**：`_ops/standby/xj3_standby.py` 新增 `ntfy_publish()`，接进 `Notifier.send`：
  配了 `XJ3_NTFY_TOPIC` 就推，失败只记日志不影响值班判定；新增 CLI `--ntfy-topic/--ntfy-base/--ntfy-token`。
- **部署**：已推板子 `/home/orangepi/xj3-standby/xj3_standby.py`（762 行，旧版留 `.bak-20261201`）。
- **实测（板子上真跑演练）**：`--fast --ip 127.0.0.1`（模拟电脑不可达）→
  第 2 次失败发 `suspect`、**HTTP 200 推达**；第 3 次进值班发 `standby_enter`、**HTTP 200 推达**；
  另单独真发一条随机 topic 也回 200。
- **手机端准备**：装 ntfy 官方 app、订阅同一 topic（剧本检查清单已写）。
- **口径**：板端「定时提醒」接管仍是老能力（落本地日志 + QQ 排队），本轮只补手机通知这一环。

## 七、演示专用数据（绝不碰真实数据）

- 记忆：`F:\XUNandxiaoju3\agent_state\long_term.db` 种入 2 条 `[演示]` 记忆（id **15 / 16**，category=演示），
  种前整库 `.bak-20261201-1245`（49,152 字节）。遗忘权删过会说「写入不足 60 分钟，拒删」——比赛日早已过期，可正常删。
- 设备：`device_mesh.json` 里 `orangepi-3b` 在册（4 项能力，含 `notify.push`）。
- **如实缺口**：系统里**没有「传文件设备白名单」这个东西**——那是传文件功能的前置项，功能本身暂缓，白名单无从种起。

## 八、记忆管理面板设计稿（主线选中项）

- 落盘 `_dev/specs/spec_20261201_1240_记忆管理面板设计.md`。
- 一屏四块：记忆家底 / 最近召回 / 遗忘痕迹 / 健康灯；数据来源逐项对到代码（`/api/memory/list`、
  `/api/duty/today`、`/api/memory/sync/status`、`agent_events.jsonl`、`memory_tombstones`、Hindsight `/health`）。
- 唯一新增后端：一个只读汇总接口 `GET /api/memory/overview`；**零写入路径、零新增依赖、不给直删按钮**。
- 等老板拍板三件：页签位置、是否显示拒绝记录、演示哪两块。

## 九、提交与挂账

- 待提交：`xiaoju3.py`（版本 2.5.4.1）、`local_model_launcher.py`（超时 20 秒）、`tests/conftest.py`（ollama 护栏）、
  `docs/DEMO_PACK.md`（剧本实测数字与缺口更新）、本 changelog。
- **不入库**：`_ops/standby/xj3_standby.py`（`_ops/` 按公开仓库纪律不入库），改动只在本地与板子上。
- 挂账：①板子 systemd 用户级服务已装未 enabled（长期要开机自启，等拍板）②手机 ntfy app 订阅待老板现场装
  ③记忆面板设计稿待拍板后动工 ④传文件功能仍暂缓（前置白名单未建）。
