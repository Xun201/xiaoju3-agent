

## 批178（2026-11-25 晚 · zcode-包工头（套餐）执行）
- ONEBOT 缺省端口矛盾统一：main.py 兜底 3000→3001，与 xiaoju3.py 单一配置源对齐（改前备份 main.py.bak-20261125-2239；tests/test_main.py 183 passed）。
- _dev 白名单外 3 个遗留跟踪文件剔除（cap_check_result.json / relay/auth.py / test_f5_reload.py），远端 HEAD 6efdfdc；git 历史中仍留有旧版本，彻底抹除需 filter-repo（未做，破坏性操作待拍板）。
- 全仓回归 4370 passed / 43 skipped / 0 failed（exit 0）；已推送 2e58bde..6efdfdc。
- 云端 SSH 加固指引落档：交付中心/汇报资料/云端SSH安全加固指引_批178.md（老板本人操作安全组+fail2ban）。
- 板端防火墙（11434/9443/9100 限源 198.18.31.0）未执行：板端 sudo 需密码，套餐无凭证；命令已备好交秘书/老板执行。
- NapCat 排查：容器 Up 3 天，卡在 QQ 登录等扫码（二维码链接已交老板），登录后 3000 端口才会监听。
