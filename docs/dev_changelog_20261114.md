

## 批127（2026-11-14 09:4x，包工头白班接手）dex闸范围+Kotlin guard+控制字符检查工具+已知局限

- **dex闸扫描范围结论**：闸源=srcDir.eachFileRecurse 目录遍历（ile('src/androidTest')）按 .java 后缀过滤——非 gradle source set。当前无 exclude 规则、目录与 gradle 包含范围一致，无误报风险。若未来加 exclude 导致目录有但 gradle 不编，闸会误报 FAIL（safe-guard 行为，可接受）。
- **Kotlin guard（方案 a 工具强制）**：闸内新增 .kt 文件检测→抛 GradleException「闸未覆盖 Kotlin，需扩展扫描器」。当前 androidTest 无 .kt 文件，guard 静默不影响正常构建。
- **已知局限入账**：闸只验源码→dex 方向，反向残留不告警。
- **控制字符检查工具**：仓库根 check_control_chars.py——扫文件控制字符（\x00-\x08,\x0b,\x0c,\x0e-\x1f），有则报错 exit 1。实测正向 PASS / 反向 FAIL（\x0b+\x1f 精确定位）/ 缺失 SKIP。
- 长中文文本写入流程追加步骤：写完跑 python check_control_chars.py <file> 确认无控制字符。


## 批128（2026-11-14 12:2x，包工头白班）思维链 UI 侦查报告（只读，零代码改动）

- **侦查范围**：console.js L3772-5845 思维链全链（解析->渲染->流式->折叠->耗时），index.html CSS L722-765。
- **五条对照**：
  1. 自动展开最新行 = 部分有（流式全显 / done 后整卡折叠，无 per-line accordion）
  2. 延迟折叠+耗时 = 有（1s setTimeout + 已思考用时 N 秒）
  3. 摘要规则 = 部分有（流式期间 preview 最新段 fade-swap，无完整句子提取）
  4. 状态机 = 有（class toggle think-live-collapsed，等效 aria-expanded）
  5. 流式 MD = 部分有（ol/ul 列表有，bold/italic/code 无）
- **结论**：2/4/5 已有或差距小；1 差距最大（per-line accordion 重写，中等工作量）；3 小改（句子提取规则替换最新段）。
- 详细对照表与融合方案见群回执。



## 批128（2026-11-14 12:2x，包工头白班）七维度 UI 侦查报告（只读）

- 侦查范围：console.js + index.html + mobile.html + mobile_app.js，七维度逐条实抓。
- 完整报告落盘：交付中心/汇报资料/批128_UI七维度侦查报告_20261114.md
- 核心发现：滚动管理是 P0 唯一项（7 处无条件硬滚底）；工具调用三层渐进披露缺失（P1）；移动端适配最完整（无差距）。
- 参考组件评估：React 组件不可直接引入（原生 JS 无打包器），逻辑可读源码借鉴。

## 批131/133（2026-11-14 15:1x，包工头套餐白班）全端图标收尾闭环 + 批130 红灯修复

- **自适应图标接线核验**：mipmap-anydpi-v26/ic_launcher.xml（foreground=@mipmap/ic_launcher_foreground，background=@color/ic_launcher_background=#FFFFFF）与 AndroidManifest @mipmap/ic_launcher 引用此前已就位，本批复核无需改；五密度 ic_launcher/ic_launcher_round/ic_launcher_foreground 三件套（12:59 时间戳）全套落位。
- **favicon 接线**：index.html L1794 原 data:, 占位 link 替换为 favicon_32.png（+apple-touch-icon 192）；备份 index.html.bak-20261114。xiaoju3.spec datas 增 favicon_32.png/favicon_192.png 两行（备份 xiaoju3.spec.bak-20261114）。
- **批130 红灯根治（方案 b 改代码）**：_smartScroll 三件套（批129 插入）误落在 appendUserMessage（L4058）函数体内，调用点在兄弟函数（appendBotMessage/sendMessageStream/sendMessageLegacy）= 真实浏览器同样 ReferenceError，属真实缺陷非桩限制。整块 52 行搬至 IIFE 顶层作用域；备份 console.js.bak-20261114。node --check PASS，test_streamcard_runtime_smoke 1 passed。
- **全仓回归**：4081 passed / 41 skipped / 0 failed（批130 要求达成）。
- **重打包**：PC build_exe.bat 全过（bs4 PYZ 闸 PASS，Copying icon to EXE 实锚，favicon 双件入 _internal），setup 165,653,116B 归位 jiaofu/电脑/正式版/xiaoju3-2.5.3.23-setup.exe；APK vc77 v1.0.1.7 三道闸全过（5,183,494B）归位安装包/手机/xiaoju3-phone-v1.0.1.7.apk（不含 console.js/favicon，图标件未受影响，包有效）。
- **视觉自证实抓**：exe PE 图标 ExtractAssociatedIcon 抽取=狐狸新图（_dev/shots/icon_pc_exe_32.png + 256 放大版）；手机 xiaoju_test 纯净 AVD 装 vc77 后抽屉截图=狐狸图标 Pixel 圆形裁切正常（_dev/shots/icon_phone_home_vc77.png）。
- **未验证**：浏览器标签页 favicon 未截浏览器整窗（headless 截不到标签条），以 favicon_32.png 渲染+dist 内文件实锚代替；PC 桌面快捷方式图标未验（升级生产实例须老板同意，未装）。

## 批134（2026-11-14 18:5x，包工头套餐白班）单端多维感知接入主动引擎 + 五条感知安全红线

- **三事件源**：proactive.py EVENT_DELTAS 增 active_window(0.25)/system_idle(0.15)/env_change(0.2)；collect_active_window_event（desktop_tools._foreground_proc 进程名级+30min 驻留一次报）、collect_system_idle_event（GetLastInputInfo 毫秒数级+30min，无钩子）、collect_env_change_event（heartbeat.recent_env_changes 积压消费）。heartbeat.py 增 _collect_env_changes 纯函数（binary_sensor off->on 边沿+温度骤降>=3℃）+heartbeat_once 钩子+reset_snapshot 清积压。三 collect 全部挂进 _collect_events（探测异常走 #316 event_source_error 审计）。
- **五条红线硬编码**：①本地闭环——collect 层无网络面，引擎只记事件名+张力增量；②物理脱敏——窗口只取进程名（标题连读都不读，_aw_state 仅 proc/since/fired 三键），键鼠仅毫秒数无钩子；③黑名单静默——desktop_tools.is_sensitive_proc 命中=空事件+驻留计时清零零痕迹，自身 xiaoju3 进程同口径；④开关审计——sense_enabled 总开关（proactive_meta 本地存储，get/set_sense_enabled），dashboard /api/proactive/recent 回显+/api/proactive/config 可写，console.js renderProactiveInto 增复选框（关=三 collect 立即空+积压静默清）；⑤显眼红线注释块+各函数 docstring 均在 proactive.py 感知段。
- **防打扰**：沿用引擎既有五抑制（深夜/被拒/冷却30min/忙碌/显式停）+每日配额闸+张力夹钳，新事件零新增闸门代码（design 内建）。
- **备份**：proactive.py.bak-20261114 / heartbeat.py.bak-20261114 / xiaoju3_dashboard.py.bak-20261114 / console.js.bak2-20261114。
- **测试**：新增 tests/test_sense_events.py 19 锚（开关读写/关断空、驻留首见不报-31min 报一次-换窗重置、敏感零痕迹、自身窗口、无标题字段锚、闲置阈值/活动/不可用、门窗边沿/无参照/温度骤降/小幅忽略、积压消费、引擎接线/探针炸审计）。定向三件套 107 passed + test_dashboard 212 passed；全仓回归另报。
- **未验证**：真实 GetLastInputInfo 行为未真机长测（测试用 mock 秒数）；console 复选框未跑 visual_check（底层先行，UI 视觉归后续批）；env_change 与 heartbeat_once 集成路径未在 mock 心跳全链跑（纯函数+积压消费已锚）。
