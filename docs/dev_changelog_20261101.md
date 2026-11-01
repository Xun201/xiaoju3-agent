# 开发者日志 2026-11-01

## 早段：M2 开跑+安全债清偿

- **M2 战役开工**（队长最高指令：全速推进+遇阻即停）：工作流 dwfrun-0bcf7f84 双工程师并行（PC 隧道客户端/mobile 中继模式），三硬前置（WASM 兜底/线程隔离/历史无缝同步）全部嵌入线缆契约与验收断言。
- **安全债①撤销 v2.2.0 空包 Release**（队长 GitHub 审查发现）：实锤 assets=[]（只有源码无安装包）→ gh release delete --yes+远程 tag 删除+本地 tag 删除，三重核验通过（release list 已无/ls-remote 零命中）。**新规入档：没有实质安装包产出（exe/apk），不许打 Release。**
- **安全债②main 分支保护开启**（防强推覆盖/误删主分支）：gh api PUT branches/main/protection（首次 422=-f 传字符串类型错，改 JSON 体成功）——allow_force_pushes=false+allow_deletions=false 已生效并 GET 核验（{"force":false,"del":false}）。

## 中段：M2 任务① PC 隧道守护客户端落地（隧道工程师回执）

- **背景**：M2 全速推进令——手机经云中继（RS1 车站 wss://198.18.6.73:8443）加密穿隧回 PC 本机 5003。本批=PC 侧应答方生产件（入仓库），线缆契约与 M1 实装严格同源（register/signal/relay_data 三帧族 + KEM-DEM + wave→wave_ack→key_delivery 时序）。
- **候选对比**：①aiohttp 装载时机——顶层 import（快但占主进程启动链 0.3s+，违反硬前置②）vs 工作线程内延迟 import（主进程零足迹）→ 取②，实抓证据：import tunnel_client 后 `'aiohttp' in sys.modules == False`、耗时 0.176s；②分片阈值——M1 的 16KB/片 vs 契约文书"">12KB 分片""→ 取 12KB 明文/片（保守侧，密文+b64 后单帧 ~21.9KB 居 WS 安全区，重组器对片数无感=两端互操作不受影响）；③本地桥接失败语义——沉默丢弃 vs status=0 帧回投 → 取 status=0（correlation=id 严格匹配前提下手机端 10s 窗口内必达，不留悬挂请求）。
- **拍板落地**：relay_crypto.py（KEM-DEM 最小面：身份持久化/SealedBox 封拆/XChaCha20-Poly1305-IETF 帧加解密/fingerprint + 显式 nonce 薄封装 dem_encrypt/dem_decrypt 供向量对齐）+ tunnel_client.py（start_background：daemon 线程跑私有 asyncio loop；XIAOJU3_TUNNEL_ENABLED=1 门缺省关对齐 BUS_ENABLED 先例；重连 5→10→…→60s 封顶+0~20% 抖动只在自己 loop 内；全部异常兜在线程内 print [tunnel] 前缀绝不抛主进程）。挂点 xiaoju3_dashboard.py serve() collab_hub 块后（try-import 静默模板同款，备份 .bak-20261101-m2）。xiaoju3.spec hiddenimports 补 tunnel_client/relay_crypto/aiohttp/nacl 四链（动态引用铁律）；requirements.txt 钉版 aiohttp==3.14.3+PyNaCl==1.6.2（本机均已装，实抓 python -c import 版本号）。
- **测试锚 15 只增不减**（tests/test_tunnel_client.py 全离线）：js-spike 向量逐字节对齐（内嵌防 _dev git 外依赖+dev 机原文件全量复核）/帧编解码往返/op 契约校验/op 超时 status=0/mock 5003(threading http.server)+FakeRelay(进程内手机+中继)全握手桥接往返（GET/POST/30KB 大响应三 op）/线程隔离锚（死端口下主线程 1s 内返回+线程活着+同窗口 mock 5003 请求不受影响）/分片重组边界/退避序列/token 口径钉死/身份持久化/缺省关门。15/15 绿；全仓回归 3049 过（test_mobile_netfix 3 锚失败=并行 mobile 中继批正在改 mobile.js，非本批文件，两次跑失败数 1→3 实锤文件被实时编辑）。

## 晚段：M2.1 真机紧急补丁（M21 补丁工程师回执，队长两截图实锤）

- **背景**：队长真机验收 v2.4.0-m2 两处实锤——①扫码是居中小白框 Modal（队长原话"扫码必须全屏，体验像微信/支付宝"）；②中继配置路径埋三层（暂不连接→抽屉→连接设置→中继卡），出门在外根本找不到入口。
- **任务①扫码全屏重构**：废弃小白框——全屏黑底（.pair-scan position:fixed/inset:0/z-index:99999）+video object-fit:cover 铺满+顶部居中白字"对准二维码"+右上角 X（40px 触控目标）+四角取景框（26px L 形白角+框外 box-shadow 压暗+扫描线动画，prefers-reduced-motion 关动画）。🔴红线守住：识别层（onDecode+run：getUserMedia 后摄/BarcodeDetector qr_code/180ms 逐帧）与 git HEAD:mobile.js 逐字节全等（测试锚 test_recognition_region_byte_equal_to_head 钉死）；只动 UI 容器结构与关闭交互（X 关闭回配对门，门不再自毁）。
- **任务②配对门直连中继入口**：第四钮【配置公网中继（出门在外用）】直接在门内渲染 renderRelaySection(true)——考古确认该函数只依赖 el()+RELAY 模块态、无主界面 DOM 闭包依赖，复用零障碍（未触发 BLOCKER）。inGate 形态=预填 wss://198.18.6.73:8443+令牌框（写 xj3_relay_token，register 帧同键）+本机编号；无参调用=抽屉原卡逐字节同形（队长令"抽屉原卡保留不动"守住）。L2：中继连上（wave_ack→state=up）→pairGateCloseOnRelayUp() 自动关门进主界面（幂等，无门无操作）。
- **顺手修的 bug（缺陷纪律）**：mobile.css 源件漏了 .conn-banner--relay（M2 批只写进 mobile.html 内联段，源件漂移 193 字节）→ m2_build_mobile.py 增补段3：mobile.css 为唯一权威，内联段重建+www+assets 同步纳入构建链（css 四处逐字节全等测试锚钉死），漂移根治。
- **版本与交付**：versionCode 8 / versionName 2.4.1-m2fix；gradlew assembleDebug BUILD SUCCESSFUL；APK 4.36MB 双位置：dist/phone/xiaoju3-phone-v2.4.1-m2fix.apk + 桌面「小橘手机端_2.4.1-m2fix.apk」；APK 内实抓核验（二进制清单 UTF-16LE 含 2.4.1-m2fix 不含 2.4.0-m2+output-metadata versionCode=8+assets/public/mobile.html 八锚全 PASS）。
- **验证链**：node --check 全过；IAB 412×915 真渲染三截图 _dev/shots/m21_*.png（①门四钮齐 ②门内中继卡：开关+预填地址+令牌框+本机编号（启用时生成）③全屏扫码器 computed：position=fixed/inset 四向 0px/z-index=99999/object-fit=cover/4 角/扫描线/X 关闭回门）；烟雾服 5077 用完即关+netstat 复核清场。测试：新锚 18 只（tests/test_mobile_m21_gate.py：门四钮/复用断言/令牌框 gate 专属/预填地址/L2 自动关门/全屏样式类四处全等/识别层 HEAD 零 diff+契约语句/版本三件套/APK 交付位），test_mobile_relay.py 三锚随签名/版本同步迁移；全仓 3092 passed+5 skipped（3074→3092 只增不减）。
- **候选取舍**：扫码器容器样式走 CSS 类（.pair-scan*）而非内联 cssText——可锚可验（computed 可查），代价=mobile.css 进入构建链（顺势根治源件漂移）；门内中继视图用视图切换（mainView/relayView）而非长卡片堆叠——小屏不裁底（卡片另加 max-height+overflow-y 兜底）。

## 中段【事故复盘】：M2.1 假打包事故（队长真机实锤）——入口件双源漂移

- **事故**：队长装 v2.4.1-m2fix 实测零变化（扫码仍旧白框/无中继入口）。解包自证坐实：APK 入口 index.html（108,690B，mtime 10-31 20:42 netfix 陈货）特征码零命中——**M2 与 M2.1 两批的同步链都漏了"内联组装入口件"这一步**（只同步了源件+assets/mobile.js，而 Capacitor 默认加载 index.html 且其为全内联页不引用外部 js）。
- **验收门设计罪**：IAB 验的是仓库 mobile.html（新）、APK 跑的是 index.html（旧）——双源漂移，坑库"APK 真源=assets/public"警告的重演。
- **修复（v2.4.2-syncfix/versionCode 9）**：入口三源强同步（mobile.html→assets/public/index.html+www/index.html，SHA 三合一实证）+重打 4.86MB（比假包+500KB=真入口进包）。**验收升级为解包级**：unzip 新包→入口特征码（配置公网中继×2/inset×7/sodium×34）+Chrome headless dump-dom 渲染级证明（解包件真渲染 DOM 含新按钮×2）+首屏截图 _dev/shots/v242_entry_gate.png。
- **防复发锚**：tests/test_apk_entry_sync.py 2 锚——三源 sha256 必须相等+入口必含中继特征码（漂移即红）。
- **坑入档**：改移动端源件后的同步清单必须含"重建入口 index.html"；APK 交付验收必须 grep 解包后入口件，禁止只验仓库源。

## 中段二：三道铁闸立宪（build_apk.py + AGENTS.md）

- **build_apk.py 闸机脚本**（队长三道闸原样落地）：闸一入口唯一化（mobile.html 物理覆盖 assets/www 入口，三源 SHA256 打印比对，不一致即中断）；闸二解包倒查（zipfile 提取 APK 内入口 grep 特征码，缺一即 die 禁止交付，**绝不 grep 仓库源**）；闸三真实产物渲染（解包件上临时 http.server+Chrome headless dump-dom 必须命中+截图落盘 _dev/shots/gate_render_proof.png）。用法：--verify-apk 校验既有包 / --build --version-code --version-name 全流程。
- **对 v2.4.2-syncfix 复检 [PASS]**：三源+APK 内入口四点同指纹 a2046d7a…，配置公网中继 DOM×2+inset×5+截图 5681B——100% 彻底修复实证。
- AGENTS.md 开发纪律新增"APK 打包三道铁闸"节（移动端交付必须走 build_apk.py，禁手工 gradlew 直包）；tests/test_apk_entry_sync.py www 检查改条件式（www 为 gitignore 构建缓存，fresh clone 无此目录）。
- 坑：Python 3.14 subprocess text 管道默认 GBK，chrome 输出 UTF-8 必炸读线程（stdout=None）——subprocess 必须 encoding="utf-8", errors="replace"。

## M2.2 任务②：手机端"扫一扫绑定中继"+反人类 UI 清理（2026-11-01 上午，v2.4.3-qrpair/v10）

- **背景（队长令）**：中继卡手输四件套（地址/令牌/账号/本机编号）对普通用户是灾难——扫码绑定为主路径，手输全部收进高级折叠；另拆除真机 4G 隐雷：WebView 连 wss://198.18.6.73:8443 被系统 CA 拒（自签证书）。
- **二维码载荷契约 v1**（电脑签发/手机领养）：JSON {"v":1,"type":"xj3relay",url,account,device_id,token,fp}；fp=证书 SHA256 指纹 FD:1A:B7:69:…:3D:6D（openssl 实抓与 _dev/relay/cloud/relay_cert.pem 一致）。
- **实现（mobile.js→m2_build_mobile.py 内联重建→三处同步，识别层零改动）**：①parseRelayPayload/adoptRelayPayload（硬校验 wss?://+device+token，非中继码不误吞；领养=写四键+xj3_relay_on=1+toast'中继已配置，正在连接'+0.8s 后整体重生，零断层规则沿用）；②onDecode 派发层只加中继码优先分支——识别层（getUserMedia+BarcodeDetector 180ms 轮询）与 xiaoju3://connect 局域网码分支一行不动；③renderRelaySection 重构：顶部【扫一扫绑定中继】大按钮（复用 M2.1 全屏扫码组件）+状态行+开关（语义改'启用中继（扫码绑定后自动开启）'）；地址/令牌/账号/本机编号全收进 <details>『高级（开发者选项）』默认折叠小字灰显；④__xj3Mobile 增 parseRelayPayload/adoptRelayPayload 验收钩。
- **证书信任（Android 标准解法，官方口径查证）**：res/xml/network_security_config.xml（base-config cleartextTrafficPermitted=true——NSC 存在时 manifest usesCleartextTraffic 被覆盖，不清真文本=LAN 直连 http 断；trust-anchors=system+@raw/relay_cert 双信任）+res/raw/relay_cert.pem（PEM 原样，与云上签发件逐字节一致）+Manifest application android:networkSecurityConfig 引用。NSC 对 WebView 生效=API 24+（minSdk 22 老设备不读 NSC，行为同旧包无回归）。查证来源：developer.android.com/privacy-and-security/security-config（官方：PEM/DER @raw 支持、cleartext 覆盖关系、WebView API24+ 生效）。
- **打包**：python build_apk.py --build --version-code 10 --version-name 2.4.3-qrpair --marker 扫一扫绑定中继 --marker 高级（开发者选项） --marker adoptRelayPayload——三道闸全过（闸一三源 SHA 977a22e7 同指纹；闸二 APK 内入口 5 特征码全命中；闸三 headless 渲染 DOM 全命中+截图 5681B）；APK 内 aapt xmltree 实抓 android:networkSecurityConfig=@0x7f110002+res/raw/relay_cert.pem 进包。交付双位置：dist/phone/xiaoju3-phone-v2.4.3-qrpair.apk + 桌面「小橘手机端_2.4.3-扫码中继.apk」（均 4,865,765B）。
- **测试**：tests/test_mobile_relay.py 增 QrPairAnchorTests 5 锚（xj3relay 解析/领养四键 node 真跑+扫码派发/识别层零改动+高级收纳+证书配置三件套）；test_mobile_m21_gate.py 两锚随 M2.2 设计更新（令牌框两宿主同源进高级折叠；识别层字节全等锚收窄至 run() 区域——派发层锚移驻 relay 套件）+版本陈锚矫正（M2.1 批漏更新致 8/2.4.1 陈锚失守，本批钉 10/2.4.3-qrpair）。全仓 3108 passed+5 skipped 零失败（较 M2 批 3079 只增不减）。
- **备份**：.bak-20261101-m22 六件（mobile.js/mobile.html/mobile.css/tests 两件/manifest/build.gradle）。

## 午段：M2.2 扫码一键中继（ToDesk 式体验重构）+生产部署

- **决策背景**：队长真机怒批手输令牌反人类（"做这个软件的初衷就是为了方便"）+编号勾选前不可见（懒加载写死 mobile.js:1047+无刷新缺陷，如实认罪）——按米家/ToDesk 业界标准重构为电脑出码手机一扫。
- **鸡生蛋设计决断**：token=SHA256(secret+device_id) 而手机编号随机——解法=**电脑签发编号**（二维码载荷含 device_id+为其算好的 token，手机扫码领养），幂等可重复出码。
- **主机端**：GET /api/relay/pairing（token 只在后端算，密钥绝不进前端；载荷 v1={v,type:xj3relay,url,account,device_id,token,fp}）+console.js 连接手机弹窗新增中继二维码区（复用 vendored QR 库）。
- **手机端**：【扫一扫绑定中继】大按钮（复用 M2.1 全屏扫码，识别层零改动）→xj3relay 载荷自动写入四键+自动开启+toast；编号/令牌/账号手输框全收进"高级（开发者选项）"折叠；**自签证书信任落地**（networkSecurityConfig+res/raw/relay_cert.pem——排掉手机 WebView 连自签 wss 被系统 CA 拒的隐藏地雷）。
- **验收六条 PASS**（决定性=扫码领养 token 真注册进 server.py 并打穿 op:http /api/health）；APK v2.4.3-qrpair/versionCode 10 经 build_apk.py 三道闸出厂（自定义 marker：扫一扫绑定中继/高级折叠/adoptRelayPayload）。
- **生产已部署**：exe 重建+重启+health+端点实测吐真载荷（PHONE-81C0+指纹吻合）——队长桌面控制台即刻可出码。
- 全仓 3108+5（+34 锚）。手输令牌时代结束；待队长真机 4G 终验（装 v2.4.3+电脑出码扫一扫）。
