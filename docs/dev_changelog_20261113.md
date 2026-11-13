
## 批112（2026-11-13 11:2x，包工头白班）HITL 闭环 + UI 6.5 + 三追问清偿

- **HITL 闭环**：tools.hitl_confirm_and_execute 续链（验签→单向执行→出簿）+ hitl_register_pubkey（落管理器同源表）；dashboard /api/hitl/confirm + /api/hitl/pubkey 两端点。锚 6 条全绿（e2e/未确认拒绝/错签 TAMPER/端点 400/公钥注册）。
- **UI 6.5**：proactive._parse_standing_orders 补条目行号（lines 字段）；dashboard GET /api/standing_orders；index.html 加「小橘能自己干什么」dock 入口；console.js fetchStandingOrders 渲染（fallback 红条+四段条目+原文行号，页面零解析按 UI v5 落点口径）。node --check 过。插入时曾拦腰截断 dock-plugins 行（node 门逮住）已修复。
- **三追问**：①语义矩阵部分已测，本批补 4 锚（8 条逐格+生产文件逐条+矛盾兜底先问优先——standing_orders_allow 一票不抵 require_ask）；②renormalize 未跑也无需跑（git ls-files --eol 索引 CRLF=0）；③时序脆性扫描 35 命中中 34 个为 mock call_count（无风险），1 个已改差量断言。
