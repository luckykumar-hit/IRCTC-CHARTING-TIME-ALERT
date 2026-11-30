#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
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
  echo "Missing .env file. Run termux/setup.sh or copy .env.example to .env first."
  exit 1
fi

# Prevent Android Doze from killing active chart polling while server is running
if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock || true
fi

cd "$PROJECT_DIR"
source "$PROJECT_DIR/.venv/bin/activate"
nohup python -m app.main > "$LOG_FILE" 2>&1 &
NEW_PID=$!
echo "$NEW_PID" > "$PID_FILE"

echo "IRCTC Chart Bot STARTED (PID: $NEW_PID)."
echo "Logs: $LOG_FILE"
echo "Run 'stop-bot' anytime to stop it and release wake-lock."
