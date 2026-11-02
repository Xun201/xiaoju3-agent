# API_REFERENCE.md — 小橘3号核心 API 参考（AI 开发者速查）

> 覆盖 20 个核心接口。所有响应统一格式 `{code, data?, error?}`（code=200 成功）。
> 基地址：生产 `http://127.0.0.1:5003`（本机） / `http://<LAN-IP>:5003`（手机）。
> 完整路由清单见 `xiaoju3_dashboard.py` 中 `@app.route` 装饰器（58 条）。

---

## 聊天核心

### POST /api/chat
同步聊天（非流式）。请求体 `{message: str, source?: str}`。返回 `{code:200, data:{reply, source}}`。自动落盘历史。

### POST /api/chat/stream
流式聊天（SSE）。请求体 `{message: str}`。事件序列 `think→answer→done`（SSE 帧 `event: <type>\ndata: {...}\n\n`）。done 含净化后完整 `reply`+`source`。前端通过 `XJ3Net.chatStream()` 消费。

### GET /api/history
返回 `{code:200, data:{messages:[{role,content,source?,ts?,think?,think_secs?}]}}`。默认保留最近 50 条。`think`/`think_secs` 为 M2.11.4 双字段（历史思考卡还原）。可选 `?source=terminal` 切终端通道。

### GET /api/status
系统状态。返回 `{code:200, data:{version, ...}}`。

## 待办管理

### GET /api/todos
`{code:200, data:{todos:[...], pending_count, done_count}}`。todo 字段：`id, content, status(pending/done), priority(P0-P3), created_at, done_at?, note?, pin`。

### POST /api/todos/<id>/done | /reopen | /pin | /note | /priority
单项操作。POST body 按操作类型（note=`{note}`, priority=`{priority}`）。

### DELETE /api/todos/<id>?ts=<unix_ts>
删除待办。`ts` 参数为 LWW 防覆盖时间戳（移动端必带）。

## 记忆

### GET /api/memory/list（内部入口——`state_manager.get_todos`）
列表接口见 `/api/todos`（长期记忆通过 sleep_log/memory_meta 表管理）。

### POST /api/memory/delete
删除记忆条目。请求体 `{id: int}`。

## 语音

### POST /api/stt/start | /api/stt/stop
开始/停止录音。start 返回 `{code:200}`；stop 返回 `{code:200, data:{duration}}`。

### POST /api/stt/transcribe
上传音频转写。multipart file。返回 `{code:200, data:{text}}`。

### POST /api/tts
文本转语音。GET `?text=...` 或 POST `{text}`。

## 附件与知识库

### POST /api/attach_upload
上传附件（multipart）。当前会话有效期（阅后即焚）。

### POST /api/doc_upload
知识库文档入库（切片+向量索引）。

### POST /api/knowledge/doc/remount | /api/knowledge/doc/delete
知识库文档重挂/删除。

## 桌面操控

### POST /api/desktop/record/start | /stop | GET /status
桌面操作录制三件套。

### GET /api/desktop/skills | POST /api/desktop/skills/run
技能列表/执行。

## 中继与配对

### GET /api/relay/pairing
获取配对信息 `{code:200, data:{account, device_id, fp, pair_code, token, url, v}}`。pair_code 6 位 TTL 300s 一次性。

### GET /api/pairing/info
配对二维码数据（双 IP 编入）。

## 插件与集成

### GET /api/plugins
已装载插件列表。

### POST /api/plugins/toggle
启停插件。body `{name: str}`。

### GET /api/ha/devices
Home Assistant 设备列表。

### GET /api/weather
天气（Open-Meteo 三态降级：真实/缓存/不可用）。

## OneBot（QQ 接入层）

### POST /onebot
NapCat webhook 入口。**不要直接调用**——由 QQ 客户端事件驱动。内部处理：消息路由→安全硬闸→意图路由→大脑→回复。

## 移动端专用

### GET /api/health
健康检查 `{device, status:"ok", ts}`——探活唯一真实来源。

### GET /api/events
SSE 长连接（ui_events 总线——气泡/事件实时推送）。

### GET /api/collab/history | POST /api/collab/send
协作面板（DeepSeek 秘书）历史/发送。

## 中继服务器（独立进程，端口 8443）

### GET /api/online
在线设备表（免鉴权）。

### GET /api/capabilities
M3 能力分级 `{ok, tier:"L2", caps:{cloud_relay, push, search}}`。

### GET /api/relay/pairing（生产 5003 代理）
配对信息（含 6 位一次性配对码）。
