# 香橙派 mesh 接入指南（M2 版，2026-11-06）

> 三步入网：插电 → 跑一条命令 → PC 上看到设备上线。
> 全程无需在香橙派装任何 pip 包（纯 Python 标准库）。

## 前置条件

| 项 | 要求 |
|---|---|
| 香橙派 | Orange Pi 3B（其他型号同理），已刷系统（Ubuntu/Debian 皆可），能与 PC 同局域网 |
| PC | 小橘3号 v2.4.9+ 已运行（5003 端口在线） |
| 找到 PC 的局域网 IP | PC 控制台「设备页」或 `ipconfig` 看 IPv4（如 `192.168.1.100`） |

## 第一步：把 agent 拷到香橙派

在**PC**上执行（把文件传过去，U 盘/scp 均可）：

```bash
scp F:\Orangepi_number3\mesh\l0_agent.py 用户名@香橙派IP:~/
```

只有一个文件，零依赖。

## 第二步：香橙派上启动

在**香橙派**上：

```bash
python3 ~/l0_agent.py --pc http://192.168.1.100:5003 --device orangepi-3b
```

看到这两行就是成功了：

```
[L0] 启动：pc=http://192.168.1.100:5003 device=orangepi-3b caps=['sensor.poll', 'timer.cron', 'notify.push', 'io.gpio'] autonomy=local_automaton
[L0] 注册成功 caps_hash=xxxxxxxxxxxx
[L0] 心跳 OK
```

## 第三步：PC 上验证入网

浏览器开 `http://127.0.0.1:5003/api/mesh/devices`，能看到：

```json
{"device": "orangepi-3b", "online": true, "caps_effective": ["sensor.poll", "timer.cron", "notify.push", "io.gpio"], "autonomy": "local_automaton"}
```

`online: true` = 入网完成。设备页（`/api/devices`）也会出现"香橙派哨兵"。

## 常驻（可选，推荐）

systemd 开机自启，断电重启自动回网：

```bash
sudo tee /etc/systemd/system/xj3-l0.service << 'EOF'
[Unit]
Description=XiaoJu3 L0 Mesh Agent
After=network-online.target

[Service]
ExecStart=/usr/bin/python3 /home/你的用户名/l0_agent.py --pc http://192.168.1.100:5003 --device orangepi-3b
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl enable --now xj3-l0
journalctl -u xj3-l0 -f   # 看日志
```

## 测试任务下发（PC 上验证闭环）

```bash
# 让香橙派推送一条提醒（它终端会打印 [🔔 推送]）
curl -X POST http://127.0.0.1:5003/api/mesh/dispatch -H "Content-Type: application/json" -d "{\"cap\": \"notify.push\", \"payload\": {\"text\": \"香橙派入网首测！\"}, \"idempotency_key\": \"pi-first-1\"}"

# 看任务状态（等香橙派下轮心跳取走执行 → 变 done）
curl http://127.0.0.1:5003/api/mesh/tasks
```

## 故障排查

| 症状 | 原因与解法 |
|---|---|
| `[L0] 连不上 PC` | ①PC 的 5003 没起（看小橘是否运行）②IP 写错 ③防火墙拦 5003（Windows 防火墙放行或专用网络） |
| 心跳返回 404 register_first | 正常自愈流程（agent 会自动重注册），无需处理 |
| 注册返回 rejected_caps | agent 声明的能力键不在白名单——升级 PC 端小橘版本或改 agent 的 CAPS |
| `/api/mesh/devices` 里 online: false | 心跳断了 >90s——查香橙派网络或 agent 进程（`journalctl -u xj3-l0`） |

## 边界说明（大当家令）

香橙派在网内是**本地自动机**：接 `notify.push`（推送打印）/`timer.cron`（到点触发）/`io.gpio`（继电器蜂鸣）等轻任务；
**断网时绝不调用大模型、不生成新任务**——这条边界已焊死在 PC 端注册表白名单里（`autonomy` 只认 `local_automaton`/`none`）。
