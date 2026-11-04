#!/usr/bin/env bash
# 小橘3号 · Linux 启动脚本（T-03 批 2026-11-04）
# 用法：
#   bash start_linux.sh            # Web 模式（5003 全家桶，headless 可跑）
#   bash start_linux.sh --cli      # CLI 终端对话模式
#   bash start_linux.sh --desktop  # 桌面壳（需 pywebview+GTK3，缺库自动降级 Web）
# 守护：首次运行自动建 venv；异常退出 2s 自动拉起（对齐 start.sh 语义）
set -u
cd "$(dirname "$0")"

PY=".venv/bin/python"
if [ ! -x "$PY" ]; then
    echo "[setup] 首次运行：创建 venv 并安装依赖…"
    python3 -m venv .venv || { echo "❌ python3-venv 缺失（apt install python3-venv）"; exit 1; }
    "$PY" -m pip install -q -r requirements-linux.txt || exit 1
fi

MODE="${1:-web}"
case "$MODE" in
  --cli)
    exec "$PY" cli_chat.py ;;
  --desktop)
    # pywebview 缺席时降级 Web 模式（人话提示）
    "$PY" -c "import webview" 2>/dev/null || {
      echo "⚠️ 未装 pywebview/GTK——降级 Web 模式（浏览器访问 http://127.0.0.1:5003）"
      MODE=web ;;
  esac
esac

# Web 模式：守护循环（异常 2s 拉起）
while true; do
  "$PY" xiaoju3_dashboard.py
  rc=$?
  [ $rc -eq 0 ] && break   # 正常退出（如收到 SIGTERM）不重启
  echo "⚠️ 进程异常退出（rc=$rc），2 秒后自动拉起…"
  sleep 2
done
