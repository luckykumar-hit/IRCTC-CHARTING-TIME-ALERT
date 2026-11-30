#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$PROJECT_DIR/data/bot.pid"
LOG_FILE="$PROJECT_DIR/data/bot.log"

mkdir -p "$PROJECT_DIR/data"

if [ -f "$PID_FILE" ]; then
  OLD_PID="$(cat "$PID_FILE")"
  if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
    echo "IRCTC Chart Bot is ALREADY running (PID: $OLD_PID)."
    exit 0
  fi
  rm -f "$PID_FILE"
fi

if [ ! -f "$PROJECT_DIR/.env" ]; then
  echo "Missing .env file. Copy .env.example to .env and add TELEGRAM_BOT_TOKEN."
  exit 1
fi

if [ -x "$PROJECT_DIR/.venv/bin/python" ]; then
  PYTHON_BIN="$PROJECT_DIR/.venv/bin/python"
else
  PYTHON_BIN="$(command -v python3)"
fi

cd "$PROJECT_DIR"
nohup "$PYTHON_BIN" -m app.main > "$LOG_FILE" 2>&1 &
NEW_PID=$!
echo "$NEW_PID" > "$PID_FILE"

echo "IRCTC Chart Bot STARTED locally (PID: $NEW_PID)."
echo "Logs: $LOG_FILE"
echo "Stop anytime with: ./stop.sh"
