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

## M2.3 紧急修复：队长真机两码全灭——扫码识别层根修（2026-11-01 午后，v2.4.4-scanfix/v11）

- **背景（队长令）**：真机扫局域网码+中继码都卡在识别阶段——"老的小载荷局域网码也失败=不止载荷密度问题"，判定 M2.1 全屏重构后解码管线错位；识别层开放重修（M2.1"识别层零改动"红线解除），但 BarcodeDetector/jsQR 双引擎结构保留。
- **根因定位（行号级，三因叠加）**：①mobile.js:467-488（修复前）识别层只挂 BarcodeDetector 单引擎——无 GMS 的国产 WebView `window.BarcodeDetector` 常缺席，缺席即弹"此 WebView 不支持扫码识别"整链死；jsQR 兜底在 M2 换壳时未回迁（旧注释自认"jsQR 逐帧兜底未回迁"，console.js:2587-2622 老实现有完整 canvas+jsQR 双引擎）；②mobile.js:459-460 getUserMedia 裸约束 `{facingMode:'environment'}` 无分辨率请求——WebView 默认 640x480 级低清流，密集中继 JSON 码模块糊成一团（这解释"两码都死"：单引擎缺席是全灭主因，低清流是密度雪上加霜）；③console.js renderPairQr 纠错 M+静区 2+盒 240px，容错与物理尺寸双低。CSS 裁剪不是元凶：旧代码 detect(video) 直喂视频元素本就无坐标参与，重修后画布路径与 CSS 几何显式解耦。
- **修复四件**：①jsQR 1.4.0 内联回迁——console.js vendored 段逐字节提取为 _dev/js/jsQR.js，m2_build_mobile.py 增设"段0.5"（与 libsodium 同模式，插入核心段之前；全内联零外链纪律不变）；②识别层重写——decodeCanvas 双引擎统一入口（BarcodeDetector 有则先 detect(canvas)，同帧必试 jsQR 兜底，谁先命中谁出货）；getUserMedia 升格 `width{min:1280,ideal:1920}+height{min:720,ideal:1080}`+后摄，两级放宽（后摄裸约束→video:true）防过约束直接失败；解码画布=视频原生帧整帧（SCAN_MAX_EDGE=1280 长边只降不升），循环零 UI 几何参与（与 object-fit:cover 解耦），180ms 节奏不变；③相册兜底（微信同款）——全屏扫码右下角【相册】钮（.pair-scan__album，触控≥44px）→ 隐藏 input[type=file][accept=image/*] → createObjectURL→Image→同一 cap1280 画布→同一 decodeCanvas 双引擎→命中走既有 onDecode 分发（xj3relay/xiaoju3://connect 两分支零改动）；④console.js renderPairQr 强化——纠错 M→H（qrcode-generator 原生支持 L/M/Q/H 无需换库）+静区 margin 2→4 模块（QR 规范）+两卡盒 240→320px。
- **自验（无真机相机的诚实替代，全过）**：a) 解码往返——Chrome headless 真浏览器加载 vendored 库（console.js 头段原样），用强化后同款参数（qrcode(0,'H')+createSvgTag margin4+320px 盒×dpr1/2/3）产出两张真 PNG（局域网载荷=真端点 /api/pairing/info 数据；中继载荷=真端点 /api/relay/pairing 抓包 JSON），手机同款解码形态 jsQR 直解：png-direct（lan/relay 双绿，hit-dpr=[1,2,3]）+camera-1280-frame（560px 缩贴 1280x720 暗背景=解码画布整帧路径，双绿）；b) 相册路径模拟——PNG bytes→new File()→objectURL→Image→cap1280 画布→jsQR（mobile.js decodeImageFile 同语句链）双绿；c) 落 _dev/shots/m23_roundtrip_{lan,relay}.png。**教训留档**：自造 fillRect 合成光栅在 640/1280px 整数倍 pitch 上 jsQR 会翻车（其局部自适应二值化在完美脆合成图上退化）——改用真渲染件（SVG→Image→canvas）后全绿；真屏幕照片/截图天然带重采样噪声不受此影响。
- **生产部署**：部署态实锤=队长扫的码出自 F:\XUNandxiaoju3\_internal\console.js（onedir _MEIPASS，M2.2 期陈本）——改后 console.js 三位同步（repo/生产 _internal/dist 输出件 SHA 同指纹 43e81369…），curl 实抓 :5003 /console/console.js 命中 `qrcode(0,'H')`×1+`width:320px`×2（Flask send_from_directory 按请求读盘+mtime ?v 防缓存，免重启即生效）；exe 本体未重建（静态资产热更已够，若后续重建 exe 以 dist 输出件为基线已是新版）。
- **打包**：python build_apk.py --build --version-code 11 --version-name 2.4.4-scanfix --marker pair-scan__album --marker "SCAN_MAX_EDGE = 1280"——三道闸全过（闸一三源 SHA ad0104f3 同指纹；闸二 APK 内入口 4 特征码全命中含默认'配置公网中继'×2；闸三 headless 渲染 DOM 全命中+截图 5681B）；APK 4,972,186B 双位置交付：dist/phone/xiaoju3-phone-v2.4.4-scanfix.apk + 桌面「小橘手机端_2.4.4-扫码修复.apk」（SHA b5f2a112 一致）。
- **测试**：新增 tests/test_mobile_scanfix.py 14 锚（相机约束/整帧画布 cap1280/双引擎/循环解耦/jsQR 三源内联+与 console 同源/相册按钮+file input+同引擎同分发/桌面 QR 强化三锚）；test_mobile_m21_gate.py 识别层红线锚随 M2.3 队长令降格为结构契约锚（双引擎保留+180ms+派发层零改动）；test_mobile_relay.py+test_web_ux.py 版本/参数陈锚随批钉牢（v11/2.4.4-scanfix、margin 4+'H'）。node --check mobile.js/console.js 过。全仓 3121 passed+5 skipped 零失败（较 M2.2 批 3108 只增不减）。
- **备份**：.bak-20261101-m23 十件（mobile.js/mobile.html/mobile.css/console.js/_dev/m2_build_mobile.py/tests 三件/生产 _internal/console.js/changelog）。
- **未验证挂账（诚实口径）**：真机相机实扫（需队长装 v2.4.4 真机验：出码→扫一扫→相册兜底各一遍）；相册 file input 在本 Capacitor 6 WebView 的 onShowFileChooser 行为（Capacitor core SystemWebViewChromeClient 原生支持，未真机点过）。

## 午后段【里程碑】：M2 真机终验通过——跨公网加密隧道 4G 实测贯通 🏆

- **14:40 排障链**：队长 4G 手填凭证报"中继不可达"→三层扒底（云日志实锤=WS 连接建立 peer=198.18.5.131+AUTH_FAILED 三连=网络/TLS/证书全通，纯令牌不匹配）→根因=高级模式无"编号输入框"（M2.2 收纳时只剩只读显示行），队长无法填入 PHONE-4G001，APP 用自身随机编号+错配令牌→读屏取真实编号 PHONE-04M→配对令牌 fd7be866…发放→**连接成功（约 15:0x，队长原话"这是历史性的时刻，我们连接成功了"）**。
- **M2 里程碑达成判定**：队长 4G 外网+手机 APP+公网加密隧道+家里电脑全链通——"你在外面用 4G，手机直连家里电脑发消息"验收通过。盲中继+E2EE+TLS 三层在真实公网环境齐活。
- **排障副产**：云端 404 浏览器测试法（证 TLS/网络通）；APP 编号只读无输入框=手填路径断点（M2.4 六位码将根治此类）；误部署事故一笔（scp 抢跑推了 M2.4 工作副本上云，认证路径实测无损）。
- 队长随即提出两项体验迭代：①思维链呈现学 DeepSeek 形式 ②待办面板乱（无分类/折叠）——待方案确认后开工。

## 午后二段：版本治理三权分立立宪（队长令）

- **背景**：一天连打 4 包（2.4.1~2.4.4）+主程序与 APP 共用版本号=不可持续。
- **定案**：三轨独立（PC v2.x.x / Mobile v1.x.x genesis≡2.4.6 / Relay v0.1.x）+PROTOCOL_VERSION=1 进 WSS 握手（不匹配显式报"版本不兼容"绝不静默）+发版节奏（里程碑/致命 bug 才发包，versionCode 机械递增与展示版本解耦）。
- **落档**：AGENTS.md 版本治理节+_dev/docs/VERSIONS.md 单一事实源+计划书同步。
- **实施排序（防撞）**：协议版本代码改动排 M2.4（server.py 施工中）落地后、随 M2.6 批上车（Mobile v1.1.0 首发）——避免同文件三写手竞态（当日 server.py 抢跑事故教训）。

## 午后三段：AI 原生结构化事件流立宪（队长令）

- **决策**：日志体系从线性叙事升级为结构化数据库——_dev/agent_events.jsonl（JSONL 七字段）+Fix-after-log 硬纪律（修 Bug 前必先写 bug_fix 条目：symptom/cause/fix）+_dev/tools/query_events.py 检索工具（category/level/keyword/result/since 五维）。
- **回灌示范**：当日 5 条关键事件结构化入库（假打包/AUTH_FAILED 错配/扫码管线三 bug_fix+手输令牌判死 user_correction+三道闸 best_practice）——检索实测双绿（bug_fix 类目+假打包关键词）。
- **双轨定位**：changelog=人类叙事摘要；agent_events.jsonl=核心事实源；动工前排雷先查库入纪律。

## 午后四段【战略转向】：底层冻结令+应用层全力（秘书警告，队长批准）

- **决策背景**：秘书指出过度工程化倾向——家庭生活助手不该为完美底层协议耗尽资源。队长批准全盘执行。
- **四令**：①**底层架构冻结**——M2.6（协议版本）收尾后，停止一切底层通信/日志/重构开发②移动端操作效率——待办抽屉后加左滑删除/右滑完成手势；100+条长列表千元机滑动卡顿即优化 DOM③**数据冲突 P0 预防**——agent_events 已记 best_practice：多端并发写同条待办存在覆盖风险，下一批时间戳 last-write-wins+409 防静默覆盖④**回归核心演示**——UI 包后交付真实场景：4G 语音"帮我记一下下午买牛奶"→家里电脑桌面弹待办提醒+手机即时见状态。
- **验收哲学（队长原话）**：滑起来卡、操作别扭=垃圾；不再提高级协议与加密握手。

## 午后五段【深水区排雷】：安全与极限防御五雷纳入排片（秘书令，队长批准）

- **五雷清单（M2.7 防御批全量吸收，并入 Mobile v1.1.0）**：①设备吊销——PC「中继设备管理」面板（在线列表+一键踢出/吊销 Token，手机遗失可物理断连）②草稿箱限流——断网重连后队列式逐条发送（上一条回执到再发下一条，防雪崩打挂云端/触发风控）③公网高危强制审批——中继模式下高危工具指令（DA 桌面自动化/删文件等）强制转 HITL 卡片确认禁止直执④移动端惰性加载——历史/待办只载最近 50 条+分页/虚拟列表（防内存溢出防卡顿）⑤三端同步兼容纪律——**已入 agent_events**（改协议三端同批出包+版本递增+显式不兼容提示）。
- **排片更新**：M2.4→M2.5→M2.6（底层绝唱）→**冻结线**→M2.7=防御+效率批（五雷+手势+渲染压测+时间戳防冲突）→Mobile v1.1.0→生活场景演示。

## 午后六段：防御批确定项+待定项方案呈报

- **确定项（M2.7 执行）**：V3 全新 master_secret 轮换（旧 token 全废，含聊天泄漏面；轮换后手机重配对走六位码）/V4 分型心跳（手机 30s 主动 ping+Phone 超时 90s+PC 维持 15s）/V5 局域网优先（0.5s 探活直连，不通再中继）。agent_events decision 条目入库。
- **待定项（呈方案待队长选，不代决）**：V1 零鉴权暴露四级方案（桥接白名单/会话 capability/网关二次因子/5003 全面鉴权）+V2 限流三级方案（Python 原生/Nginx 前置/fail2ban）——详见会话呈报表。
- 时序：V3/V4/V5 随 M2.7 实施流水线清场后串行（同文件纪律）。

## 傍晚一段：M2.5 双特性实装（思维链三态 + 待办三组抽屉，v2.4.6-ui25/v13）

- **背景与目标**：队长产品红线双特性——A 思维链 DeepSeek 风格（流式灰字不跳版/0.8s 自动折叠"已深度思考·用时X.X秒"/手风琴布局流展开绝不遮挡/绝对禁止强制滚动）；B 待办治乱（105 条未完成 → 今天/进行中/已完成三组抽屉+数量徽标+勾选掉落动画+100+条不卡顿）。
- **候选取舍**：手风琴实现三选一——max-height 过渡（需量高，内容变即失准）/@keyframes 撑高（不可中断）/grid-template-rows 0fr→1fr 过渡（Chrome 107+ 原生插值，免量高）→ 取 grid 方案，Chromium 实测 computed 收起=0px/展开=内容高，旧 WebView 不支持则瞬时跳变（布局流仍正确，可接受降级）。流式出字两选一——逐行 li append（旧形态，40 行截断=整块重排跳动源）vs 单容器 pre-wrap 文本节点 append（只增不重排）→ 取后者，斩掉截断循环。
- **实装要点**：①ensureLiveThink 全形态重写（🧠 思考中…+浅灰 12px #94a3b8 直出；done 原位转正不移除重建——旧"移除+插静态卡"正是 done 瞬间跳动源）②stick 红线=nearBottom(px) 参数化，思维链 40px 紧口径（普通流 80px 不变），上滑后新字静默追加 ③THINK_COLLAPSE_MS=800 ④待办分组纯函数 groupTodos（created_at=UTC 补 Z 换算本地日；schema 无到期字段，"今日到期"口径挂账）⑤三组抽屉 DocumentFragment 整组挂载+收起组零 DOM（展开才建）+is-dropping/is-landing 300ms 动画+三色徽标（橙红/蓝/灰）。
- **排雷两枚（IAB 抓获）**：①流式卡漏 setOpen(true)（展开态从未生效）②挪窝复用旧行=带旧组 key 闭包，再点一次同根重复完成（done 徽标 31→32 实锤）——修为落位件 todoRowEl 重建绑定目标组闭包，立锚 9 防回潮。
- **工具坑**：Git Bash grep 模式以 "</script>" 起头被 MSYS 路径转换吞匹配（python count 实锤 5 处）——判文件完整性勿信单工具，双工具口径核对。M2.4 遗留：mobile.html 尾部 </script> 丢 4 空格缩进打断 m2_build_mobile.py 抽取锚——补缩进后内联链恢复全绿。
- **验收**：IAB 真渲染 26 断言全 PASS（三态截图×3+滚动红线 scrollTop 恒 0+120 条种子 4.6ms+徽标 8/82/30+勾选掉落+reopen 回流）；三道闸 [PASS]（三源 SHA 15e61ae6…+APK 内特征码 已深度思考×7/todo-group-head×4/性能标记×1+DOM 命中+截图）；全仓 3149+5 全绿（新锚 14：增量 append/手风琴布局流/stick40/三态时序/纯逻辑×2 node 真执行/徽标/零 DOM/动画类/挪窝重建/灰字样式/内联同步/纯度）。
- **交付**：dist/phone/xiaoju3-phone-v2.4.6-ui25.apk（4.99MB）+桌面「小橘手机端_2.4.6-交互升级.apk」；.bak-20261101-m25 四件（mobile.js/html/css+tests）。
- **挂账（诚实清单）**：①真机 WebView 手风琴动画平滑度未验（headless Chromium 已验机制）②"今日到期"分组待 todos schema 增到期字段后并入 ③批量操作/左滑手势属 M2.7 批不越界 ④压缩包内 xj3-m25-perf 标记对 gate2/3 的长期语义=打包特征码，非运行时开关。

## 晚段：V1/V2 榫卯裁决落档（队长拍板，M2.7 施工单定稿）

- **V1 五刀**：X-XJ3-Via 打标（唯一新增，手机物理不可伪造）→before_request 识别→**提权指令族对中继一律 403（中继只能聊天绝不能提权）**→20 裸奔端点补挂 get_level 装饰器→高危词族复用儿童锁挂起+/approve。
- **V2**：aiohttp middleware+复用 in_cooldown/backoff_hours 形态 30 行固定窗（单 IP 失败 5 次锁定+/pair 限频）。
- **流水线整编**：M2.6 协议版本并入 M2.7 同批（三端同步纪律），Mobile v1.1.0 一次出货；M2.5 包（2.4.6-交互升级）桌面已就位待队长验收 UI。

## 晚段二：M2.7 移动批（Mobile v1.1.0 / versionCode 14，九特性一次出货）

- **背景**：M2.7 后端批（V1 五刀/V2 限流/协议版本/V4 分型心跳/ts LWW）已落仓；本批=SPEC 的 mobile 侧九特性 + 队长真机两截图急修（思维链骨架屏误呈现/配对码行被挤细条，agent_events 两条 bug_fix 已翻 success）。
- **候选取舍**：①V5 分流实现两选——双链路并行探活择优（复杂+双倍流量）vs 单一 lanAlive 状态+路由序判定（lanAlive→直连，否则隧道/直连兜底）→ 取后者，每轮 15s 探活 0.5s 快探局域网，到家自动切换零配置；探针强制走 __xj3NativeFetch（不经隧道包装，防隧道假阳性）。②手势与点击互斥——busy 记行 vs 记包装层 → 双查（row.dataset.busy || wrap.dataset.busy），杜绝右滑完成后立刻左滑删除的双动作竞态。③流式收起过渡——done 瞬间换卡（跳动）vs 灰字停留 0.8s 后原位 replaceChild 换手风琴 → 取后者（队长令的字面口径）。
- **实装要点**：①register 帧带 protocol_version:1（三端同批，server PROTOCOL_CLOSE_CODE=4002）；不匹配=双横幅显式"版本不兼容，请升级电脑端/手机端"+停重连（对齐 PC tunnel_client stop 语义）②lanProbeFast 500ms AbortController 快探+LINK.lanAlive 三态+installTransportFetch 路由序（lanAlive 先于 relayUsable）③PHONE_PING_MS=30000 主动 ping（服务端 Phone 型 90s 超时配套）④flushDrafts 重写为回执驱动泵：draftPumping 单飞闸门+ok 才 shift 出队+中途断线停泵留队+用户消息在途 800ms 重试（旧形态多触发源并发会静默卡队）⑤HIST_PAGE_SIZE=50 惰性首屏+「加载更早（还有 N 条）」分页 prepend+scrollTop 高度增量补偿锚定+翻完按钮整行退役（IAB 抓获并修复标签 bug：余量=start 非 n-start，120 条首屏按钮误显 50→70 实锤）⑥todo-swipe 包装层（红删/绿完双 hint 垫底+行跟手 translateX 阻尼 120px 封顶+60px 提交阈值+10px 死区防竖滚误触）⑦todoPost body {ts:Date.now()}+todoDelete ?ts=（服务端 LWW 409 配套）⑧ensureLiveThink 全形态重写：.think-live 浅灰小字（#9ca3af 13px）逐字直出消息流，流式期零骨架/零占位/零折叠容器（M2.5 骨架形态彻底删除，CSS 整块退役）；done 0.8s 后原位 replaceChild 收起手风琴⑨配对码行 width:80px+flex-shrink:0 覆盖 .panel-btn width:100% 挤压根源⑩APP_VERSION='Mobile v1.1.0' 关于页双路径展示（离线兜底）。
- **验收**：IAB 20/20 PASS（_dev/m27_iab/，四场景四页：直连主流程 14 锚/协议不匹配 WS 桩 3 锚/V5 直连分支/V5 隧道分支——WS 桩在页面内真实完成 register_ack→wave_ack→key_delivery SealedBox 拆封→XChaCha20 op:http 代理→分片回传，零 mock 加密；V5-B 用 route 拦死直连 /api/health 仅放行桩代理（?via=stub-tunnel 标记），实证服务端只见隧道流量+页面升 l2）；手势为合成 TouchEvent 真分发（touchstart/move/end+passive:false 锁竖滚）；截图×10 落 _dev/shots/。三道闸 [PASS]（三源 SHA e5fb732a 同指纹；APK 内入口 7 特征码全命中含 PROTOCOL_MISMATCH×4/think-live×6/todo-swipe×22/加载更早×6/Mobile v1.1.0×2；headless 渲染 DOM 全命中）。全仓 3186+5（后端批基线 3163+5 → 新锚 23 只增不减；m25 超期锚 4 处随新形态更新+netfix 锚 1 处随 historyLoading 守卫更新）。
- **交付**：dist/phone/xiaoju3-phone-v1.1.0.apk（5,020,471B）+桌面「小橘手机端_v1.1.0.apk」（SHA256 903c304c 一致）；build.gradle versionCode 14/versionName "1.1.0"；APK 内 AndroidManifest 字符串池实证含 1.1.0。
- **挂账（诚实清单）**：①中继隧道态左滑删除受 op 契约 GET/POST 限制——如实 toast"中继隧道暂不支持删除（连局域网即可删）"；扩 DELETE 属 PC 端 tunnel_client.py 契约改造，三端同批纪律，建议随下批 ②云端 server.py（限流+protocol 校验）仍未部署，须与 Mobile v1.1.0 同窗口（先部署会拒掉旧 2.4.6 手机——PROTOCOL_MISMATCH 显式报错属预期防护非事故）③真机手势手感/思维链流畅度目检待队长 ④待办删除无二次确认（左滑 60px 阈值+红色 hint 已是防误触层，桌面端有 confirm——移动端口径待队长拍板）。

## 晚二段【总收官】：M2.7 终极防御批+Mobile v1.1.0 发布 🏆

- **V1 榫卯五刀全落地**：X-XJ3-Via 打标（手机不可伪造）+before_request 识别+提权指令族对中继一律 403（中继只能聊天绝不能提权）+20 裸奔端点补挂权限装饰器+高危词族复用儿童锁挂起队列+/approve 裁决。
- **V2 限流**：aiohttp middleware 固定窗（单 IP 失败 5 次指数锁定+/pair 每 IP 每分钟 5 次+全局 WS 上限 200+429 Retry-After）+build_app 工厂测试同挂。
- **M2.6 并入**：PROTOCOL_VERSION=1 三端 register 帧+不匹配显式'版本不兼容'绝不静默；V3 轮换已执行（新 secret 上云+PC，旧 token 全废）；V4 分型心跳（Phone 90s/PC 15s/手机 30s 主动）；V5 局域网优先 0.5s。
- **五雷应用层**：草稿逐条队列（回执驱动）/惰性 50 条+分页/左滑删右滑完成/时间戳 last-write-wins+409。
- **队长两急修**：思维链删骨架屏逐字直出（浅灰 13px 流式期零占位结构，done 0.8s 收起）/配对码行 flex:1+80px 固定钮并排——agent_events 已回填 success。
- **红队八攻八防全过**：伪造头/隧道提权/直调高危/爆破/错码锁定/降版本/旧 token/旧时间戳——全防住（HTTP 状态码级断言）。
- **发布**：Mobile v1.1.0（versionCode 14）三道闸出厂，桌面+dist/phone 双位置；云端+生产 exe 已部署（health+429 快测+伪造头自测过）。全仓 3186+5（+32 锚）。
- **队长升级指引**：装 v1.1.0 → V3 轮换后旧配对作废（预期）→ 配对门六位码重新绑定 → 4G 验通 → 验思维链直出+配对码行+待办抽屉+手势。

## 深夜终段【闭关连环修】：v1.2.1.4 秒弹门测试版

- **今晚修复链**（v1.2.1.1→.4 四版测试包，每版根治一层）：
  - .1 废除 linkCheck 跳过+fetch 挂起（死锁根治）
  - .2 超时分级 3s/5s+发送前置检查+历史 fire-and-forget（64s Pending 根治）
  - .3 去掉 .then(tunnelResponse) 二次包装（Response 流消耗根治——200 数据在手却白屏的真凶）
  - .4 首败即弹配对门+2s 兜底+双横幅互斥（30s 白屏等门根治）
- **四级版本号已立宪**：主.次.修订.构建；第四位=测试；封板须全绿+队长真机验收零复发
- vConsole 诊断面板（腾讯开源 3.15.1）已集成——连点 7 次版本号开启

## 深夜归档段：今晚连环四雷全量血泪（坑库+事件库双入库）

### 四雷根因链（每版修一层暴露下一层）
1. **死锁雷**（v1.2.1.1 修）：linkCheck/fetch 在"隧道未就绪"时跳过/挂起→永不探活→永不 up→白屏死锁
2. **超时雷**（v1.2.1.2 修）：tunnelFetch 统一 10s 超时+无发送前置检查→隧道发不了也等 10s→6 轮×10s=64s Pending
3. **Response 雷**（v1.2.1.3 修）：`.then(tunnelResponse)` 把流式 Response 二次包装→读不存在的 body_b64→空数据→json("") 解析失败→catch 静默吞→200 在手却白屏
4. **配对门雷**（v1.2.1.4 修）：`failStreak === 3` 才弹门（3×15s=45s）→无兜底定时器→30 秒白屏等门

### 五条铁律入坑库
- 🔴 严禁对 fetch Response 二次包装——流式 body 只能消费一次
- 🔴 配对门弹出时机=体验生命线——首败即弹+2s 兜底
- 🔴 所有 fetch 必须分级超时+发送前置检查
- 🔴 状态机 skip 逻辑=死锁温床
- 🔴 双横幅必须互斥

### 附加交付
- vConsole 诊断面板（腾讯 3.15.1）已集成（连点 7 次版本号开启）
- 四级版本号已立宪（主.次.修订.构建）
- 云端 CORS 中间件已部署

## 深夜收兵归档（2026-11-02 00:15）

- **今晚总战果**（v1.2.1.1→.6 六版测试包连环修）：
  - .1 废除 linkCheck/fetch 死锁
  - .2 超时分级 3s/5s+发送前置检查
  - .3 去掉 .then(tunnelResponse) Response 二次包装（200 白屏真凶）
  - .4 首败即弹配对门+2s 兜底+双横幅互斥
  - .5 wave 持续重试+等待主机横幅+PC 隧道重启
  - .6 5 层渲染日志+暴力 innerHTML 兜底+门不秒关+watchdog 改 Python
- **明早一键启动**：`_dev/morning_boot.bat`（生产 exe→隧道→watchdog→health 核验）
- **PC 隧道 watchdog**：`_dev/tunnel_watchdog.py`（pythonw 静默，60s 周期，日志到文件）
- **坑库新增**：Response 二次包装吞流/配对门弹出时机/PC 隧道单点故障/bat timeout 跨平台语法
- **交付中心**：v1.2.0 保底 + v1.2.1.6 最新测试版
