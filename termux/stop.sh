#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="$PROJECT_DIR/data/bot.pid"

if [ -f "$PID_FILE" ]; then
  PID="$(cat "$PID_FILE")"
  if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
    kill "$PID"
    for _ in 1 2 3 4 5; do
      if ! kill -0 "$PID" 2>/dev/null; then
        break
      fi
      sleep 1
    done
    if kill -0 "$PID" 2>/dev/null; then
      kill -9 "$PID" || true
    fi
    echo "IRCTC Chart Bot STOPPED (PID: $PID)."
  else
    echo "Bot process was not running."
  fi
  rm -f "$PID_FILE"
else
  echo "IRCTC Chart Bot is already stopped."
fi

# Release wake-lock so Android returns to normal battery-saving sleep
if command -v termux-wake-unlock >/dev/null 2>&1; then
  termux-wake-unlock || true
fi
