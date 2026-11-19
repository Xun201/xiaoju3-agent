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

## 同日其他批次（秘书线：板端记忆库 ①版本对齐→②接管演练→③手机中继搬板，
哨兵满窗必崩根治 label 终验通过——由对应会话各自落档，此处不重复。）
