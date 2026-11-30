#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

echo "=== 1/4 Installing Termux system packages ==="
pkg update -y
pkg install -y python git curl

echo "=== 2/4 Installing prebuilt curl-cffi for Android Termux ==="
if ! python -c "import curl_cffi" 2>/dev/null; then
  curl -sL https://twilight0.github.io/termux-repo/install.sh | bash || true
  pkg update -y || true
  pkg install -y curl-cffi || echo "Note: curl-cffi prebuilt repo unavailable; continuing."
fi

echo "=== 3/4 Creating lightweight Python virtual environment ==="
if [ ! -d ".venv" ]; then
  python -m venv --system-site-packages .venv
fi
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements-termux.txt

echo "=== 4/4 Configuring .env and 1-tap Start/Stop commands ==="
if [ ! -f ".env" ]; then
  cp .env.example .env
  # Mobile-friendly defaults: local SQLite (zero idle network) & 15s polling
  sed -i 's/^POLL_INTERVAL_SECONDS=.*/POLL_INTERVAL_SECONDS=15/' .env
  echo ""
  read -r -p "Paste your TELEGRAM_BOT_TOKEN (or press Enter to edit .env later): " BOT_TOKEN
  if [ -n "$BOT_TOKEN" ]; then
    sed -i "s|^TELEGRAM_BOT_TOKEN=.*|TELEGRAM_BOT_TOKEN=\"$BOT_TOKEN\"|" .env
  fi
fi

chmod +x "$PROJECT_DIR/termux/start.sh" "$PROJECT_DIR/termux/stop.sh" "$PROJECT_DIR/termux/status.sh"

# Add simple terminal aliases: start-bot, stop-bot, bot-status
if ! grep -q "IRCTC_BOT_ALIASES" "$HOME/.bashrc" 2>/dev/null; then
  cat >> "$HOME/.bashrc" <<EOF

# IRCTC_BOT_ALIASES
alias start-bot='bash "$PROJECT_DIR/termux/start.sh"'
alias stop-bot='bash "$PROJECT_DIR/termux/stop.sh"'
alias bot-status='bash "$PROJECT_DIR/termux/status.sh"'
EOF
fi

# Create Termux:Widget home-screen 1-tap shortcuts if user installs Termux:Widget
mkdir -p "$HOME/.shortcuts"
cat > "$HOME/.shortcuts/Start Chart Bot" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
bash "$PROJECT_DIR/termux/start.sh"
sleep 2
EOF
cat > "$HOME/.shortcuts/Stop Chart Bot" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
bash "$PROJECT_DIR/termux/stop.sh"
sleep 2
EOF
cat > "$HOME/.shortcuts/Chart Bot Status" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
bash "$PROJECT_DIR/termux/status.sh"
read -r -p "Press Enter to close..."
EOF
chmod +x "$HOME/.shortcuts/Start Chart Bot" "$HOME/.shortcuts/Stop Chart Bot" "$HOME/.shortcuts/Chart Bot Status"

echo ""
echo "Setup complete!"
echo "Commands:  start-bot   |   stop-bot   |   bot-status"
echo "Home-screen widgets ready in ~/.shortcuts/ (works with Termux:Widget from F-Droid)."
