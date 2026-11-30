#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="$PROJECT_DIR/data/bot.pid"
LOG_FILE="$PROJECT_DIR/data/bot.log"

if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "Status: RUNNING (PID: $(cat "$PID_FILE"))"
else
  echo "Status: STOPPED"
fi

if [ -f "$LOG_FILE" ]; then
  echo "--- Last 10 log lines ---"
  tail -n 10 "$LOG_FILE"
fi
