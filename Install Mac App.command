#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_NAME="IRCTC Chart Alert.app"
SOURCE_APP="$REPO_DIR/$APP_NAME"
USER_CONFIG_FILE="$HOME/.config/irctc-chart-alert/repo_path"

echo "=========================================="
echo "  IRCTC Chart Alert — macOS App Installer"
echo "=========================================="
echo ""
echo "Project folder: $REPO_DIR"

if [ ! -d "$SOURCE_APP" ]; then
  echo "Error: '$APP_NAME' was not found in $REPO_DIR"
  read -r -p "Press Enter to close..." _
  exit 1
fi

# Clear macOS Gatekeeper quarantine attributes if downloaded as a ZIP
xattr -dr com.apple.quarantine "$REPO_DIR" 2>/dev/null || true

# Ensure scripts and app launcher are executable
chmod +x \
  "$REPO_DIR/Start IRCTC Bot.command" \
  "$REPO_DIR/Install Mac App.command" \
  "$REPO_DIR/start.sh" \
  "$REPO_DIR/status.sh" \
  "$REPO_DIR/stop.sh" \
  "$SOURCE_APP/Contents/MacOS/IRCTC Chart Alert" 2>/dev/null || true

# Remember this repository location for the launcher
mkdir -p "$(dirname "$USER_CONFIG_FILE")"
printf '%s\n' "$REPO_DIR" > "$USER_CONFIG_FILE"

# Install into /Applications if writable, otherwise ~/Applications
if [ -w "/Applications" ]; then
  INSTALL_DIR="/Applications"
else
  INSTALL_DIR="$HOME/Applications"
  mkdir -p "$INSTALL_DIR"
fi

TARGET_APP="$INSTALL_DIR/$APP_NAME"
rm -rf "$TARGET_APP"
ditto "$SOURCE_APP" "$TARGET_APP"
printf '%s\n' "$REPO_DIR" > "$TARGET_APP/Contents/Resources/repo_path.txt"
chmod +x "$TARGET_APP/Contents/MacOS/IRCTC Chart Alert" 2>/dev/null || true
xattr -dr com.apple.quarantine "$TARGET_APP" 2>/dev/null || true

echo "Installed app to: $TARGET_APP"
echo "You can now launch 'IRCTC Chart Alert' from Spotlight, Launchpad, or Applications."
echo ""

read -r -p "Also create an alias on your Desktop? [y/N]: " MAKE_DESKTOP
if [[ "${MAKE_DESKTOP:-}" =~ ^[Yy]$ ]]; then
  DESKTOP_ALIAS="$HOME/Desktop/IRCTC Chart Alert"
  if [ -e "$DESKTOP_ALIAS" ]; then
    echo "Desktop item already exists at $DESKTOP_ALIAS (skipping)."
  else
    osascript -e "tell application \"Finder\" to make alias file to POSIX file \"$TARGET_APP\" at POSIX file \"$HOME/Desktop\"" >/dev/null 2>&1 || ln -s "$TARGET_APP" "$HOME/Desktop/$APP_NAME"
    echo "Created Desktop shortcut for IRCTC Chart Alert."
  fi
fi

echo ""
read -r -p "Run first-time setup and start the bot now? [Y/n]: " RUN_NOW
if [[ ! "${RUN_NOW:-}" =~ ^[Nn]$ ]]; then
  exec "$REPO_DIR/Start IRCTC Bot.command"
fi

echo ""
echo "Done! Double-click 'IRCTC Chart Alert' anytime to start the bot."
read -r -p "Press Enter to close..." _
