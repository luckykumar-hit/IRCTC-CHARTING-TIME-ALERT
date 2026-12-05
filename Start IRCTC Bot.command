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

if [ ! -d ".venv" ]; then
  echo "First-time setup: creating isolated .venv and installing dependencies..."
  python3 -m venv .venv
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
  echo "Get your bot token from @BotFather on Telegram and paste it below:"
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
