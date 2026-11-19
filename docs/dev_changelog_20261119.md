# 开发者日志 2026-11-19

## 批171 · Grill 拷问模式第一阶段落地（zcode-包工头（套餐））

**背景**：老板发现 Matt Pocock 的 `grilling` 技能契合开发流程，批170 出设计方案
（`交付中心/汇报资料/批170_GrillMe模式集成设计方案_20261119.md`，含原文实抓与
"一次一题是误传、实为一次一轮问满前沿"的考证纠偏），老板拍板拆两批落地。本批
=第一阶段（状态机+提示词+触发打断+Spec 落盘），第二阶段（Hindsight 过滤+UI
自动补全）挂账。

**改了什么**：
1. `prompts.py`：新增 `GRILL_MODE_SECTION` 常量（六条拷问纪律：设计树前沿/
   一轮全问带推荐/事实自查/一轮一停/打断词降级/零云端）。非常驻，仅拷问会话
   生效时拼入（锚：test_prompts_grill_section_exists 断言不混入 SYSTEM_PROMPT）。
   备份 `prompts.py.bak-20261119-grill`。
2. `plugins/grill_mode.py`（新增）：纯函数状态机 IDLE→TREE_BUILD→ASK_FRONTIER
   ⇄RESOLVE→SPEC_DRAFT→CONFIRM_WAIT→closed。会话全局单实例（拷问=控制台专注
   模式）。预算上限 4 轮 / 12 题（防原版 relentless 变折磨，批170 设计定稿）；
   打断词（直接做/打断/够了/直接出方案）任意状态本地直答退出、未决项按推荐值
   降级；规格书检测到特征头即落 `_dev/specs/spec_<时间戳>_<slug>.md`
   （fileio.write_text_lf LF 写入，_dev 不入库）。零依赖、零云端。
3. `main.py`：`console_cloud_chat` 三处接线——①入口拦截（触发词建会话/生效中
   打断与共识确认本地直答，不进云端）；②系统提示注入 GRILL_MODE_SECTION +
   session_context（轮次/题数/最近已决摘要）；③回复出口过 note_reply 计数推进
   （预算到顶转 SPEC_DRAFT、规格书落盘路径告知）。备份 `main.py.bak-20261119-grill`。
   仪表盘/手机端零改动（双端共用 console_cloud_chat）。
4. `tests/test_grill_mode.py`（新增）：14 锚——正常流（触发/注入/计数/落盘/
   共识）、打断（四词全覆盖+IDLE 不误伤）、上限（12 题与 4 轮双路径转规格书、
   SPEC_DRAFT 未出规格书不收口）、提示词归属、console_cloud_chat 接线
   （拦截先于云端、注入实抓 msgs[0]）。

**过程中修的两个 bug**（Fix-after-log）：
- 问题计数正则 `(?:❓|\bQ\d+\b)` 双计（❓ **Q1** 两形态并存）→ 改按题号去重、
  无题号退回数 ❓（`_count_questions`）。
- 规格书只在 SPEC_DRAFT 分支识别 → ASK_FRONTIER 前沿提前清空时模型直接出
  规格书的路径漏掉 → 两分支都先查特征头。
- 顺手还债（非本批引入）：`tests/conftest.py` TEST_ISOLATION 补
  `XIAOJU3_BRAINSTORM_URL` 黑洞映射（板端部署批往生产 .env 加的键漏同步，
  coverage 防漂移锚必红；备份 conftest.py.bak-20261119-grill）。修后
  test_env_isolation 4 passed。

**怎么验证的**：
- 定向：test_grill_mode.py 14 passed；受影响链 test_dashboard + test_identity +
  test_console_persona_fix + test_chat_stream 共 249 passed。
- 全仓回归：后台跑（约 4 分钟），结果见回执（本日志落档时以实抓为准）。

**没验证的（诚实挂账）**：
- 未在真机控制台 UI 端到端跑过一轮真实云端拷问对话（本批无 CLOUD_KEY 实测，
  测试全走 mock/纯函数）；真机体验（含打断词是否误伤日常用语，如"够了"）
  待老板下次开控制台实试。
- 第二阶段（Hindsight 过滤、`#` 前缀自动补全）本批未做。

**回滚**：`copy main.py.bak-20261119-grill main.py` + `copy prompts.py.bak-20261119-grill prompts.py`
+ 删 `plugins/grill_mode.py`、`tests/test_grill_mode.py` 即回到批171 前状态。

**同日秘书初审修订（已实施）**：deepseek包工头秘书两条——①记忆库写入边界红线化
（拷问模式零 Hindsight 写入，仅落 _dev/specs/ 文件；未来回写必须独立 bank+老板
拍板）；②默认预算 4轮/12题 → **2轮/6题**（老板节奏优先），MAX_ROUNDS/MAX_QUESTIONS
改值、测试锚同步（14 passed 实抓）。设计文档已补【秘书初审修订】节。

## 同日其他批次（秘书线：板端记忆库 ①版本对齐→②接管演练→③手机中继搬板，
哨兵满窗必崩根治 label 终验通过——由对应会话各自落档，此处不重复。）

## 批171·板端主线（秘书线）：①版本对齐 ②接管演练 ③手机端中继搬板（2026-11-19 12:15~13:10）

**① 板端记忆服务对齐到 1.0.0（与 PC 同版本）**
- 镜像 `xj3-hindsight-api:1.0.0-full`（2.85GB）。过程：先建 `hindsight-api-slim==1.0.0`（1.73GB）起不来——缺
  `sentence-transformers`（PC 装的是完整版）；补层前误把 CUDA 轮子拉进镜像（483MB + 595MB），发现后中止，
  改用 `--index-url https://download.pytorch.org/whl/cpu` 装 CPU 版 torch（170.7MB），省下近 5GB。
- 容器沿用只读 env（关 migration/worker/consolidation/observation/retention/operation-cleanup），
  向量 dim=512，重排 `cross-encoder/ms-marco-MiniLM-L-6-v2`。
- 验收：`/health` 200；20 问比对 **top1 20/20、top3 20/20**（1.2.1 时 16/20）；日志
  `banks_with_attachments_in_window` 计数 0（旧告警消失）；日志无任何删除/维护行。
- 复核：zcode-包工头（套餐）只读实抓 5/5 通过（版本、health、三行镜像、告警计数 0、检索前三 id+分数）。

**② 接管演练（PC → 板端）**
- 步骤：停 PC 记忆服务（实测 `PORT_9077_FREE`）→ PC 本机 9077 经 SSH 本地转发指向板端 → 验 → 回滚。
- 结果：health 正常，`db_acquire_ms=4.4`（本地 0.6，说明确实走网络）；20 问 **top1 20/20** 与基线一致；
  回滚后 `db_acquire_ms=0.7`、再测 20 问仍 20/20；单实例，无并存。

**③ 手机端中继搬板（进行中）**
- 实证约束：APK 把中继自签证书写进信任锚（`res/xml/network_security_config.xml` + `@raw/relay_cert`，
  CN=198.18.6.73，2036 年到期），换服务器地址必须重打包。
- 板端已完成：镜像 `xj3-relay:1`（python:3.11-slim + aiohttp 3.14.5 + pynacl 1.6.2，与云端文件 md5 同源）；
  新自签证书 `CN=xiaoju3-relay`（SAN=IP:198.18.31.0,IP:198.18.6.73）；容器 `xj3-relay` 以 8443 对局域网开放；
  反向隧道常驻 `systemctl --user xj3-relay-tunnel`（Restart=always，board linger=yes），云端 `127.0.0.1:18543`
  实测能拿到板端 `/health`。
- 手机端改动：`mobile_app.js` 增板端回退（`xj3_relay_lan_url`，缺省 `wss://198.18.31.0:8443`；仅当云端一次都没
  连上时试一次、成功沿用、失败回原降级路径，`opened` 标志区分"从没连上"与"连上后掉线"）；
  `network_security_config.xml` 增 `@raw/relay_cert_lan`（旧证书保留，云端入口不受影响）。
- 出包：`xiaoju3-phone-v1.0.1.8.apk`（5,185,606B，SHA256 `641699d1…4ae4c0b9`），`[PASS] 三道闸全过`，
  特征码 `xj3_relay_lan_url` 命中 1；包内实抓 `res/raw/relay_cert.pem` + `res/raw/relay_cert_lan.pem` 两张都在。
- 定向测试：`test_mobile_relay / netfix / m21_gate / m27_ui / paircode / caps_strip` = **95 passed / 4 skipped**。
- 踩坑：把 `network_security_config.xml.bak-*` 备份放进了 `res/xml/`，gradle `mergeDebugResources` 直接报
  "file name must end with .xml" 构建失败；已移到 `_ops/apk_backups_20261119/`。
- 未完成：云端 8443 入口切换需要 root（`deploy` 在 sudo 组但 sudo 要密码）；切换/回滚脚本已放云端
  `/tmp/switch_relay_to_board.sh`、`/tmp/rollback_relay.sh`。
- 未验证（诚实挂账）：真机 LAN 直连未测（老板未装新包）；电脑端尚未改指向——改则当前旧包手机将连不到 PC，
  故等新包装机后再切。

**回滚锚**
- 板端记忆服务回 1.2.1：`_ops/hs_run3_readonly.sh`（1.2.1 镜像仍在板上）。
- 手机端：`_ops/apk_backups_20261119/`（NSC 原样）、`mobile_app.js` 走 git 回溯。
- 中继：云端 `xiaoju-relay` 全程未停（`systemctl is-active` = active）；板端 `docker rm -f xj3-relay` 即撤。


## 批172 · 拷问模式第二阶段（上）：Hindsight 过滤链（zcode-包工头（套餐））

【真实发生时间】2026-11-19 18:10 前后。改动：plugins/grill_mode.py 新增
memory_context()——拷问会话激活时把需求原文+最近已答摘要丢给
brain._hindsight_recall（本地、零云端、异常静默返回空串），检索命中以
「已知事实（不要问老板）」块注入 session_context；会话内缓存按
(需求, 已答数) 失效重取。测试 14→18 锚（命中注入/异常降级/缓存失效/
IDLE 空串），全绿实抓。push 1cb21ad（%G? 待查，见下）。
未做：控制台 # 前缀自动补全（console.js 现为秘书单人写文件，待协调交接后再动）。
