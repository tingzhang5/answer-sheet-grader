#!/usr/bin/env bash
set -euo pipefail

export PATH="${HOME}/.local/bin:${PATH}"

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [ ! -d ".venv" ]; then
  echo "未检测到 .venv，请先运行：python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi

if [ ! -f "frontend/dist/index.html" ]; then
  echo "正在构建前端页面..."
  (cd frontend && npm run build)
fi

PORT="${PORT:-8000}"
SKIP_BROWSER="${SKIP_BROWSER:-0}"
LAN_IP="$(.venv/bin/python -c 'from backend.config import get_lan_ip; print(get_lan_ip())')"

open_browser() {
  local url="$1"
  if [ "$SKIP_BROWSER" = "1" ]; then
    return 0
  fi
  if command -v xdg-open >/dev/null 2>&1; then
    nohup xdg-open "$url" >/dev/null 2>&1 &
  fi
}

is_our_app_running() {
  .venv/bin/python - "$1" <<'PY' >/dev/null 2>&1
import json, sys, urllib.request
port = int(sys.argv[1])
with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.0) as resp:
    data = json.loads(resp.read().decode("utf-8"))
sys.exit(0 if data.get("status") == "ok" else 1)
PY
}

find_free_port() {
  .venv/bin/python - "$1" <<'PY'
import socket, sys
start = int(sys.argv[1])
for p in range(start, start + 21):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("0.0.0.0", p))
            print(p)
            sys.exit(0)
        except OSError:
            continue
sys.exit(1)
PY
}

if is_our_app_running "$PORT"; then
  echo "=========================================="
  echo " 智阅卡已在运行中，无需重复启动"
  echo " 电脑访问：http://127.0.0.1:${PORT}"
  echo " 手机扫码/局域网：http://${LAN_IP}:${PORT}"
  echo " 如需停止服务，请运行：.venv/bin/python -m backend.run --stop"
  echo "=========================================="
  open_browser "http://127.0.0.1:${PORT}"
  exit 0
fi

FREE_PORT="$(find_free_port "$PORT" || true)"
if [ -z "$FREE_PORT" ]; then
  echo "错误：端口 ${PORT}..$((PORT + 20)) 均被其他程序占用。"
  exit 1
fi
if [ "$FREE_PORT" != "$PORT" ]; then
  echo "提示：端口 ${PORT} 已被其他程序占用，自动改用端口 ${FREE_PORT}。"
  PORT="$FREE_PORT"
fi

echo "=========================================="
echo " 智阅卡 · 答题卡自动批阅工作台正在启动"
echo " 电脑访问：http://127.0.0.1:${PORT}"
echo " 手机扫码/局域网：http://${LAN_IP}:${PORT}"
echo " 按 Ctrl+C 或运行 .venv/bin/python -m backend.run --stop 停止服务"
echo "=========================================="

(
  for _ in $(seq 1 30); do
    if is_our_app_running "$PORT"; then
      open_browser "http://127.0.0.1:${PORT}"
      break
    fi
    sleep 0.3
  done
) &

exec .venv/bin/python -m uvicorn backend.main:app --host 0.0.0.0 --port "${PORT}"
