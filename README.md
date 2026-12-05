# IRCTC Chart Alert Telegram Bot

Automated Indian Railways (IRCTC) train reservation chart preparation monitor and Telegram alert bot built for **one-click local execution on macOS & Windows** with persistent SQLite storage (`data/chart_alerts.db`), smart priority scheduling, and instant Telegram notifications.

---

## Features

- **5 Main Menu Buttons**:
  1. **Alerts** — 5-digit train lookup -> live route boarding stations -> button-based boarding date (`Yesterday`, `Today`, `Tomorrow`, + upcoming dates) -> immediate IRCTC chart check -> **Vacant Seat** & **GapSeat** links if prepared, or **Add to Alert** (**Input Charting Time** with separate chart prep date + 30-min intervals, **Find Chart Time & Station** via LastBerth & TravelAdda, or **Continue Without Time**).
  2. **Tracking Management** — View saved/active/paused trackers with inline **Pause**, **Resume**, and **Delete** controls.
  3. **Vacant Seat** — Redirects to `https://www.trainticketdatecalculator.in/vacant-seat-finder` and **GapSeat** (`https://gapseat.in/`).
  4. **Chart Time & Station** — Redirects to **LastBerth** (`https://lastberth.com`) and **TravelAdda** (`https://traveladda.in/rail/chart-time`).
  5. **Train Details** — Redirects to `https://railradar.in/`.
- **Anti-Detect & Resilient IRCTC Polling**:
  - Browser TLS/HTTP2 impersonation (`curl_cffi`), session cookie warmup, isolated high-priority UI lane (manual checks never wait behind background polling), jittered exponential backoff, and optional proxy rotation (`IRCTC_PROXY_URL`).
- **Smart Multi-Priority Queue (`75%` Priority / `25%` Background)**:
  - Allocates `75%` of polling slots across scheduled trackers using Smooth Weighted Round-Robin by proximity to chart prep time, and `25%` to unscheduled background trackers.

---

## Prerequisites

- **Python 3.10+**
  - **macOS:** Built-in `/usr/bin/python3` may be 3.9 — install via `brew install python@3.12` or [python.org](https://www.python.org/downloads/).
  - **Windows:** Install from [python.org](https://www.python.org/downloads/) and check **"Add Python to PATH"** during setup.
- A **Telegram Bot Token** from [@BotFather](https://t.me/BotFather) (see [How to Get a Telegram Bot Token](#how-to-get-a-telegram-bot-token)).

---

## 1. Quick Start on macOS (One-Click App)

### Option A: Clone & Install to Applications / Desktop (Recommended)
```bash
git clone https://github.com/luckykumar-hit/IRCTC-CHARTING-TIME-ALERT.git
cd IRCTC-CHARTING-TIME-ALERT
open "Install Mac App.command"
```
Or open the folder in Finder and double-click **`Install Mac App.command`**. It will:
1. Install **`IRCTC Chart Alert.app`** into `/Applications` (or `~/Applications`) so you can launch it anytime from **Spotlight**, **Launchpad**, or **Applications**.
2. Optionally create a **Desktop shortcut**.
3. Create an isolated `.venv` inside the folder, prompt for your `TELEGRAM_BOT_TOKEN` on first launch, and start the bot at low CPU priority (`nice -n 10`).

### Option B: Run Directly Inside the Folder
Double-click **`IRCTC Chart Alert.app`** (or **`Start IRCTC Bot.command`**) right inside the repository folder.

> **Downloaded as a ZIP instead of `git clone`?**
> macOS Gatekeeper may block unsigned downloaded scripts/apps from ZIP archives. To allow them once, **Right-click → Open** on `Install Mac App.command`, or run inside the folder in Terminal:
> ```bash
> xattr -dr com.apple.quarantine . && chmod +x "Install Mac App.command" "Start IRCTC Bot.command" "IRCTC Chart Alert.app/Contents/MacOS/IRCTC Chart Alert"
> ```

---

## 2. Quick Start on Windows (One-Click App)

### Option A: Install to Start Menu & Desktop (Recommended)
1. Clone or download & extract the repository ZIP:
   ```cmd
   git clone https://github.com/luckykumar-hit/IRCTC-CHARTING-TIME-ALERT.git
   ```
2. Open the folder in File Explorer and double-click **`Install Windows App.bat`**.
3. It will:
   - Unblock extracted ZIP files automatically.
   - Install an **`IRCTC Chart Alert`** shortcut in your **Start Menu** (with the custom app icon) and optionally on your **Desktop**.
   - Create an isolated `.venv`, prompt for your `TELEGRAM_BOT_TOKEN` on first run, and start the bot.

### Option B: Run Directly Inside the Folder
Double-click **`Start IRCTC Bot.bat`** inside the repository folder.

> **Windows SmartScreen notice (ZIP downloads):**
> If Windows Defender SmartScreen shows *"Windows protected your PC"*, click **More info → Run anyway** (or run `Install Windows App.bat`, which unblocks the extracted folder automatically).

---

## How to Get a Telegram Bot Token

1. Open Telegram and search for **`@BotFather`** (verified blue check).
2. Send `/newbot` and follow the prompts to pick a name and username (ending in `bot`).
3. Copy the HTTP API token (looks like `123456789:ABCdef...`).
4. Paste it when the launcher prompts for `TELEGRAM_BOT_TOKEN` (saved locally in `.env`, which is git-ignored).
5. Open your new bot in Telegram and send `/start`.

---

## 3. Manual Terminal Setup (macOS / Windows / Linux)

```bash
git clone https://github.com/luckykumar-hit/IRCTC-CHARTING-TIME-ALERT.git
cd IRCTC-CHARTING-TIME-ALERT

python -m venv .venv
# macOS / Linux: source .venv/bin/activate
# Windows:       .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env and set TELEGRAM_BOT_TOKEN="..."

python -m app.main
```

---

## 4. Configuration Notes (`.env`)

All settings live in `.env` (created automatically from [`.env.example`](.env.example) on first run):

| Variable | Default | Purpose |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | *(required)* | Bot token from `@BotFather` |
| `SQLITE_DB_PATH` | `data/chart_alerts.db` | Local SQLite database path |
| `TURSO_DATABASE_URL` | `""` | Optional Turso cloud SQLite URL |
| `TURSO_AUTH_TOKEN` | `""` | Optional Turso auth token |
| `APP_TIMEZONE` | `Asia/Kolkata` | Timezone for chart times and schedules |
| `POLL_INTERVAL_SECONDS` | `10` | Seconds between background IRCTC checks (`>= 3`) |
| `PRIORITY_ALLOCATION_RATIO` | `0.75` | Share of polling slots given to scheduled priority trackers |
| `IRCTC_PROXY_URL` | `""` | Optional HTTP/SOCKS proxy or comma-separated proxy pool |
| `LOG_LEVEL` | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`) |

---

## 5. Running Tests & Troubleshooting

```bash
python -m pytest -v
```

- **`Conflict: terminated by other getUpdates request`**: Another copy of the bot is already running with the same token. Close the other window before starting again.
- **`Python 3.10 or newer is required`**: Install Python 3.12 (`brew install python@3.12` on macOS, or [python.org](https://www.python.org/downloads/) with *"Add Python to PATH"* on Windows).
- **Reset dependencies**: Delete the `.venv` folder and re-run `Start IRCTC Bot.command` (macOS) or `Start IRCTC Bot.bat` (Windows). Your saved alerts in `data/chart_alerts.db` and `.env` remain untouched.
