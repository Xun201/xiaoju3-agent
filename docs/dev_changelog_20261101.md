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
