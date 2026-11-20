
## 批177·总库灾备方案A落地（2026-11-20 16:1x-16:2x，zcode-包工头（套餐））
- 老板拍板板端走 A 冷备份。产出三件（.scratch，成对可复跑）：
  1) export_total_backup.py：xiaoju3-total 全量只读分页导出（接口键名实抓纠正 results→items）→ 346 行/337 唯一 document_id（服务端一文档拆多条，PIT-002 口径），gz 60,777 字节，SHA256 f8d2a2d99817fb15edcf3cfe9da312d6a5887e485dfd5e1b3cabb1ca04b6d9b9。
  2) 推送板端：orangepi@198.18.31.0 免密通道实测可用（xun/root/pi 均拒，逐一实测非猜测），落 ~/xiaoju3_backup/，板端 sha256sum 与本地逐字一致。
  3) restore_total_backup.py 恢复框架：报文形状 422 实测纠正（须为 {items:[{content,document_id,context,metadata}],async:false} 与 memory_sync.py 同形）；对账不数行数、只比唯一 document_id；失败必报 ok:false 退出 2（堵「写 0 算成功」坑）。
- 恢复演练（独立库 xiaoju3-restore-poc，未碰真库）：幂等重跑两轮，334/337 落地，缺 3 条已逐条点名（工程规矩壳条/二轮上车/v2.2.1 封存——服务端抽事实静默丢弃，与 11-19 已知丢弃行为同源）。结论：备份文件是权威副本（337 全）；恢复通道有损，差集必须逐条点名，不许报「全部恢复」。
- 标准口径：板端只存 gz 冷备，不做板端热检索；恢复=restore 脚本灌独立库先演练再切真。
