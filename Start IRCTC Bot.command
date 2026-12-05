#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

export PYTHONDONTWRITEBYTECODE=1

cleanup_pause() {
  local code=$?
  if [ "$code" -ne 0 ]; then
    echo ""
    echo "Bot stopped with error (exit code $code)."
    read -r -p "Press Enter to close this window..." _
  fi
}
trap cleanup_pause EXIT

find_python310_plus() {
  local candidates=(
    "python3.13"
    "python3.12"
    "python3.11"
    "python3.10"
    "/opt/homebrew/bin/python3.13"
    "/opt/homebrew/bin/python3.12"
    "/opt/homebrew/bin/python3.11"
    "/opt/homebrew/bin/python3.10"
    "/opt/homebrew/bin/python3"
    "/usr/local/bin/python3"
    "/Library/Frameworks/Python.framework/Versions/Current/bin/python3"
    "python3"
  )
  local cmd
  for cmd in "${candidates[@]}"; do
    if command -v "$cmd" >/dev/null 2>&1; then
      if "$cmd" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
        command -v "$cmd"
        return 0
      fi
    fi
  done
  return 1
}

PID_FILE="data/bot.pid"
if [ -f "$PID_FILE" ]; then
  EXISTING_PID="$(tr -d '[:space:]' < "$PID_FILE" || true)"
  if [ -n "$EXISTING_PID" ] && kill -0 "$EXISTING_PID" 2>/dev/null; then
    echo "IRCTC Chart Alert Bot is already running in the background (PID: $EXISTING_PID)."
    echo "Run ./stop.sh first if you want to restart it in this window."
    read -r -p "Press Enter to close this window..." _
    exit 0
  fi
  rm -f "$PID_FILE"
fi

if [ ! -x ".venv/bin/python" ] || ! .venv/bin/python -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
  PYTHON_BIN="$(find_python310_plus || true)"
  if [ -z "$PYTHON_BIN" ]; then
    echo ""
    echo "Python 3.10 or newer is required to run IRCTC Chart Alert Bot."
    echo "Install it via Homebrew:  brew install python@3.12"
    echo "Or download from:         https://www.python.org/downloads/"
    exit 1
  fi
  echo "First-time setup: creating isolated .venv using $PYTHON_BIN..."
  rm -rf ".venv"
  "$PYTHON_BIN" -m venv .venv
  .venv/bin/pip install --quiet --upgrade pip
  .venv/bin/pip install --quiet -r requirements.txt
elif ! .venv/bin/python -c "import telegram, curl_cffi, httpx, dotenv, pydantic, bs4, pytz" 2>/dev/null; then
  echo "Installing missing Python dependencies into .venv..."
  .venv/bin/pip install --quiet --upgrade pip
  .venv/bin/pip install --quiet -r requirements.txt
fi

if [ ! -f ".env" ]; then
  cp .env.example .env
fi

TOKEN="$(grep -E '^TELEGRAM_BOT_TOKEN=' .env | head -n 1 | cut -d'=' -f2- | tr -d '"' | tr -d "'" | xargs || true)"
if [ -z "$TOKEN" ]; then
  echo ""
  echo "TELEGRAM_BOT_TOKEN is not set yet."
  echo "1. Open Telegram and message @BotFather -> send /newbot"
  echo "2. Copy the bot token and paste it below:"
  read -r -p "TELEGRAM_BOT_TOKEN: " INPUT_TOKEN
  INPUT_TOKEN="$(printf '%s' "$INPUT_TOKEN" | xargs)"
  if [ -z "$INPUT_TOKEN" ]; then
    echo "No token entered."
    exit 1
  fi
  .venv/bin/python -c '
from pathlib import Path
import sys
p = Path(".env")
token = sys.argv[1]
lines = p.read_text().splitlines()
out = []
replaced = False
for line in lines:
    if line.startswith("TELEGRAM_BOT_TOKEN="):
        out.append(f"TELEGRAM_BOT_TOKEN=\"{token}\"")
        replaced = True
    else:
        out.append(line)
if not replaced:
    out.insert(0, f"TELEGRAM_BOT_TOKEN=\"{token}\"")
p.write_text("\n".join(out) + "\n")
' "$INPUT_TOKEN"
  echo "Saved TELEGRAM_BOT_TOKEN to .env."
fi

echo ""
echo "Starting IRCTC Chart Alert Bot (low CPU priority)..."
echo "You can minimize this window. Close it or press Ctrl+C anytime to stop."
nice -n 10 .venv/bin/python -m app.main
