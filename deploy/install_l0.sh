#!/usr/bin/env bash
# S1-3 一键安装：投送 + systemd 启用（板上执行，幂等可重跑）
# 用法：bash install_l0.sh [主控URL]   （默认 http://198.18.31.0:5003）
set -euo pipefail

MASTER_URL="${1:-http://198.18.31.0:5003}"
AGENT_DIR="$HOME/xiaoju3-agent"
SERVICE_NAME="l0-sentinel"

echo "==> [1/5] 部署目录 $AGENT_DIR"
mkdir -p "$AGENT_DIR"

echo "==> [2/5] 投送哨兵三件套（l0_sentinel/tunnel_client/relay_crypto）"
# 文件由主控端 scp 预先放到 /tmp；此处仅在位校验后安装
for f in l0_sentinel.py tunnel_client.py relay_crypto.py; do
  if [ -f "/tmp/$f" ]; then
    cp "/tmp/$f" "$AGENT_DIR/$f"
  elif [ -f "$AGENT_DIR/$f" ]; then
    echo "    $f 已在位（保留现版）"
  else
    echo "❌ 缺 $f（/tmp 与 $AGENT_DIR 均无）——先由主控 scp 投送" >&2
    exit 1
  fi
done

echo "==> [3/5] 安装 systemd 单元"
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/${SERVICE_NAME}.service <<EOF
[Unit]
Description=XiaoJu3 L0 Sentinel (heartbeat + net probe)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$AGENT_DIR
Environment=XJ3_MASTER_URL=${MASTER_URL}
Environment=XJ3_L0_INTERVAL=30
Environment=XJ3_L0_MAX_BACKOFF=600
ExecStart=/usr/bin/python3 -u $AGENT_DIR/l0_sentinel.py
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal
SyslogIdentifier=l0-sentinel

[Install]
WantedBy=default.target
EOF

echo "==> [4/5] 启用用户级服务（免 sudo， lingering 保开机自启）"
systemctl --user daemon-reload
systemctl --user enable ${SERVICE_NAME}.service
systemctl --user restart ${SERVICE_NAME}.service
# lingering：用户不登录也跑服务（等价系统级自启，免 root）
mkdir -p ~/.config/systemd/user/default.target.wants 2>/dev/null || true
if command -v loginctl >/dev/null 2>&1; then
  loginctl enable-linger "$USER" 2>/dev/null \
    || echo "⚠️ enable-linger 需管理员执行一次：sudo loginctl enable-linger $USER"
fi

echo "==> [5/5] 状态核验"
sleep 3
systemctl --user --no-pager --lines=8 status ${SERVICE_NAME}.service || true
echo
echo "✅ 安装完成。常用命令："
echo "   journalctl --user -u ${SERVICE_NAME} -f        # 跟日志"
echo "   systemctl --user restart ${SERVICE_NAME}      # 重启"
echo "   systemctl --user disable ${SERVICE_NAME}      # 停用"
