# CONTRIBUTING.md — AI 全自动开发规范（生存手册）

> **本文档是给 AI 开发者（ZCode / Super-Agent / 未来的任何 Agent）看的。
> 人类开发者也可以看，但假设读者是"刚拿到仓库、需要 10 分钟内产出第一个
> 合格 PR 的 AI"。每一条都是踩过坑的教训，不是风格建议。**

---

## 0. 仓库速览

- 仓库：`Xun201/xiaoju3-agent`
- 产品：小橘3号——Windows AI 桌宠（QQ 聊天 + 控制台 + 手机端 APP）
- 语言：Python 3.14（后端）+ JavaScript ES5 风格（移动端 WebView）
- 测试：`python -m pytest tests/ -q` → **3291+ passed / 0 failed 是基线**
- 生产：`F:\XUNandxiaoju3\xiaoju3.exe`（PyInstaller onedir）

## 1. 领任务

### 1.1 来源
- `_dev/TASK_BUS.md` 的 `## [指令]` 节（秘书写）+ `## [老板拍板]` 节（队长写）
- GitHub Issue（如启用 Super-Agent）

### 1.2 开工前必读（按序）
1. 本文档全文（10 分钟）
2. `_dev/BOOT.md` 状态快照段（当前进度 + 待办）
3. `_dev/SYNC_DEEPSEEK.md` 最新段（秘书审查意见）
4. `docs/dev_changelog_YYYYMMDD.md`（当天日志——防重复劳动）

### 1.3 红线（违反=PR 直接驳回）
- 🚫 `git add -A` / `git add .`——永久禁用（曾有 470 私有文件误推事故）
- 🚫 `git push` 到 `main`（Super-Agent 只开分支提 PR）
- 🚫 触碰 `agent_state/plugins/` 下的生产插件（除非指令明确要求）
- 🚫 修改 `.env` 任何行（凭据区——除非指令明确列出键名）
- 🚫 在 QQ / NapCat 端口（3000/6099）上发任何真实消息
- 🚫 在 C 盘写任何文件（一切产出走 `F:/Orangepi_number3/交付中心/`）
- 🚫 pip install 未报备的新依赖（必须走审批）

## 2. 建分支

```bash
git checkout -b <type>/<short-desc>
# type: fix / feat / docs / refactor / test
# 例：git checkout -b fix/draft-strip-visibility
```

**命名纪律**：一分支一件事。不做"顺手修"——发现别的 Bug 记到 `_dev/TASK_BUS.md` 或待办库。

## 3. 写代码

### 3.1 Python（后端）
- 模块头注释必须写"为什么存在"（不是"是什么"——AI 能看懂是什么）
- 所有 `requests.post/get` **必须带 `timeout=`**（生产事故教训）
- 所有 `except` **必须带日志或至少注释说明为什么吞**（裸 except = PR 驳回）
- 环境变量读取统一走 `os.environ.get(KEY, default)`——禁止 `os.environ[KEY]`（KeyError 炸生产）
- 写含 `\x00` 转义或反斜杠路径的 Python 源文件**必须用 Write 工具**（`io.open` 写会物理写坏 null bytes——实锤）

### 3.2 JavaScript（移动端）
- ES5 风格（`var` / `function`——WebView Android 9 兼容）
- **三源同步纪律**：改 `mobile_app.js` / `mobile.html` / `mobile.css` 后必须同步到
  `android_app/android/app/src/main/assets/public/` 和 `android_app/www/`
  （共 5 个文件——漏一个=APK 打旧包）
- 所有 UI 改动**必须过视觉裁判副代理**（`documents:visual-judge`）——DOM 断言不够，人眼必须看
- 考虑 Android 9 WebView（Chromium 91）兼容性——禁用 ES6+ 语法

### 3.3 测试
- 每个新功能必须带测试（基线 3291+ 只增不减）
- **涉 QQ/外发的测试必须设 `XIAOJU3_TEST_MODE=1`**（conftest autouse 已设——
  手动跑单文件时也要 `os.environ["XIAOJU3_TEST_MODE"]="1"`）
- **mock 外发的层级必须到 `requests.post`**——只 mock 上层封装会穿透生产（P0 事故教训）
- 测试锚写法：`assertIn("<特征语句>", source)`——锚语句形态，不锚普通文本子串

### 3.4 部署纪律
- **代码文件和 .env 开关必须绝对同步**——只改代码不改开关（或反之）=配置漂移=生产事故
- 生产部署走 `python _dev/deploy_shutil.py`（自动跳过数据目录+日志）
- 部署后必须跑 `curl http://127.0.0.1:5003/api/health` 确认 200

## 4. 跑测试

```bash
# 全仓（必须全绿才能提 PR）
python -m pytest tests/ -q --tb=no
# 期望输出：3291+ passed, 0 failed

# 单文件（开发时快速反馈）
python -m pytest tests/test_xxx.py -q

# 移动端三源一致性
python -m pytest tests/test_mobile_ux_rescue.py tests/test_mobile_m27_ui.py -q
```

**纪律**：
- 基线 **3204+ passed / 0 failed**（2026-11-03 快照：3291）——掉了必须修
- golden_samples 在全仓里偶发 flaky（单跑通过=环境隔离问题，conftest 已修）
- 新增锚用 `tests/test_mobile_ux_rescue.py` 的类结构（序号+中文说明）

## 5. 移动端自动化验收（雷电模拟器）

### 5.1 环境就绪
```bash
# 连接
adb connect 127.0.0.1:5555
# 确认
adb devices  # 127.0.0.1:5555 device
```

### 5.2 CDP 驱动（DOM 级断言）
```bash
# 找 WebView 调试口（app 重启后 socket 名带新 PID，需重新 forward）
NEWSOCK=$(adb -s 127.0.0.1:5555 shell cat /proc/net/unix | grep -o "webview_devtools_remote_[0-9]*" | head -1)
adb -s 127.0.0.1:5555 forward tcp:9222 localabstract:$NEWSOCK
# 驱动
node _dev/ldp_cdp_eval.js "JSON.stringify({caps: document.body.getAttribute('data-caps')})"
```

### 5.3 剧本模板（出包前必跑）
1. **装机** → 启动 → 等 `data-caps=l2`（连接成功）
2. **发长文本** → 断言 1 条 AI 回复（非 2-3 条）+ 排版正常
3. **切后台**（`input keyevent 3`）→ 等 10-180s → 切回 → 断言无黄条卡死
4. **断网发消息** → 断言 📦 提示条出现 + 抽屉可开
5. **恢复网络** → 断言草稿自动发送 + 提示条消失
6. **logcat 扫描** → `grep -c "FATAL" = 0`

### 5.4 截图自证
```bash
adb -s 127.0.0.1:5555 exec-out screencap -p > _dev/shots/<name>.png
```
**截图必须用视觉裁判副代理（documents:visual-judge）看一遍**——DOM 断言
测不出排版崩坏（真实教训：CDP 断言全过但气泡碎成每字一行）。

## 6. 一键打 APK 包

```bash
python build_apk.py --build --version-code <N+1> --version-name <X.Y.Z.N>
```

**三道闸自动执行**：
1. 闸一：三源入口 SHA256 一致（mobile.html = assets = www）
2. 闸二：解包倒查特征码（配置公网中继/inset:0 等 ≥1 命中）
3. 闸三：Chrome headless 渲染截图（DOM 命中特征码+截图落盘）

**纪律**：
- APK 产出自动在 `dist/phone/xiaoju3-phone-v<X.Y.Z.N>.apk`
- 交付 = 复制到 `F:/Orangepi_number3/交付中心/安装包/手机/` + SHA256 报告
- **绝不交付未经雷电靶场+视觉裁判的包**

## 7. 自检特征码（出包前最后一步）

```bash
# 解包 APK 验证特征码（build_apk.py 已自动执行闸二——手动复核用）
rm -rf _dev/apk_verify && mkdir _dev/apk_verify
cd _dev/apk_verify
unzip -o -q ../../dist/phone/xiaoju3-phone-v<X.Y.Z.N>.apk "assets/public/index.html" "assets/public/mobile_app.js"
grep -c "特征码" assets/public/mobile_app.js
cd ../.. && rm -rf _dev/apk_verify
```

**闸门规则**：特征码命中数 = 0 → 构建链路打旧包 → **禁止交付**。

## 8. 提交 PR

```bash
# 暂存（明确列文件，禁 add -A）
git add <file1> <file2> ...
git commit -m "fix/feat(描述)——详细改动列表+验证证据"

# 推送分支
git push origin <branch-name>

# 开 PR
gh pr create --title "fix(描述)" --body "改动+验证证据+回滚方式"
```

**PR 必须包含**：
1. 改了什么（文件+行数）
2. 怎么验证的（测试结果原样+靶场截图）
3. 什么没做（诚实挂账）
4. 回滚方式（git revert SHA 或 .bak 路径）

## 9. 事故应急

| 症状 | 第一步 | 文档 |
|---|---|---|
| 生产 5003 无响应 | `tasklist \| grep xiaoju3` 查进程 | BOOT.md |
| QQ 疯狂发消息 | `.env` 设 `XIAOJU3_ALLOW_PROACTIVE=0` + 杀 NapCat | 事件库 security 条目 |
| 手机端白屏 | CDP 看 `data-caps` + `mBoot` 遮罩 | test_mobile_ux_rescue.py |
| 探活死循环 | 查 `linkCheck` 超时+`_recentSendTs` 防重 | dev_changelog_20261102.md |

---

## 11. Super-Agent 协作边界（ZCode 审查方 vs Super-Agent 开发方）

### 11.1 角色分工

| 角色 | 职责 |
|---|---|
| **ZCode（当前环境）** | 生产热修、真机部署、底层联调、PR 审查、紧急止损 |
| **Super-Agent** | 离线重代码量任务（大规模 UI 重构、补测试、修历史深层 Bug） |

### 11.2 Super-Agent 禁止触碰

- `agent_state/plugins/`（生产插件——PYZ 打包+热部署有特殊纪律）
- `.env` 及任何密钥文件
- `F:/` 路径硬编码（Agent 在 WSL/Linux 内工作，不碰 Windows 生产路径）
- `C:\Users\Xun\`（隐私区域）

### 11.3 Super-Agent Delivery Prompt 模板

每次派发任务时，将以下内容作为 system prompt 或首条 user 消息注入：

```
你是小橘3号项目的外包开发者。仓库=Xun201/xiaoju3-agent。

### 硬规则（违反=PR 驳回）
1. 禁 git add -A / git add . / git push 到 main
2. 禁触碰 agent_state/plugins/ / .env / C:\Users\Xun\
3. 每次只做一件事，一分支一 PR
4. 测试基线 3291+ passed / 0 failed 必须保持
5. 涉 QQ/外发的测试必须设 XIAOJU3_TEST_MODE=1（conftest autouse 已设）
6. 严禁 pip install 未报备的依赖

### Delivery 格式
#### 改了什么
- file:line — description
#### 怎么验证的
- pytest output (pasted raw)
#### 什么没做
- honest deferred list
#### 回滚方式
- git revert <SHA>

### 红线参考
先读 CONTRIBUTING.md 全文——每一条都是踩过坑的教训。
```

### 11.4 ZCode 审查 Super-Agent PR 的检查清单

| # | 检查项 | 通过标准 |
|---|---|---|
| 1 | 全仓测试 | 3291+ passed / 0 failed（`python -m pytest tests/ -q --tb=no`） |
| 2 | 禁止目录 | `git diff --name-only main...branch` 无 `agent_state/plugins/` / `.env` |
| 3 | 测试证据 | PR 正文含 pytest 原样输出（非截图） |
| 4 | 依赖 | 无未报备的新 pip/npm 依赖 |
| 5 | 三源同步 | mobile JS/HTML/CSS 改动五处全同步（root+assets+www） |
| 6 | 版本号 | versionCode 递增+versionName 四级格式 |
| 7 | 安全红线 | 无硬编码密码/无裸 except/无 QQ 发送路径 |
| 8 | 视觉裁判 | UI 改动必须附视觉裁判 PASS（非 DOM-only 断言） |

### 11.5 可选增强（不阻塞主线）

如果 dsh-zcode-connector 或 dsh-codex-bridge 在 WSL 内稳定运行，可配置 Super-Agent 的 Router 直接向 ZCode 的审查通道（MCP）发请求。但先跑通独立工作流再说。

**铁律**：遇到连续 2 次修不好 → 停下查 `_dev/agent_events.jsonl` 同类症状 → 还不行就问秘书/队长，绝不瞎猜。

## 10. 坑库速查（血泪教训——违反=重复踩坑）

| # | 坑 | 一句话 |
|---|---|---|
| 1 | FGS 契约 | startForegroundService 启动的服务必须 startForeground，停止只许 stopService |
| 2 | printf 反斜杠 | 写含 `\r` `\t` 的路径配置必须 Write 工具（printf 转义毁路径） |
| 3 | 管道退出码 | `pytest \| tail` 的退出码=tail 的——看输出原文判成败 |
| 4 | 测试环境耦合 | `_load_env` 类设计会被真身 .env 打穿——测试必须 monkeypatch 配置路径 |
| 5 | 兄弟 IIFE | 跨 IIFE 调用被 typeof 守卫静默吞——必须显式桥接 |
| 6 | 动态面板绑定 | 一律事件委托，一次性 MutationObserver 对后渲染面板永不生效 |
| 7 | 控制台弹窗 | 非控制台父进程拉控制台程序=每进程一窗——用 pythonw/共享控制台 |
| 8 | WebView 调试 | uiautomator 抓不到 WebView 文本——用 CDP（devtools socket） |
| 9 | null bytes | io.open 写含 \x00 转义的 py 源文件=物理写坏——用 Write 工具 |
| 10 | 死值锚 | 四级版本号时代 versionCode 锚必须活锚（只升不降+格式） |
