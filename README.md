# IRCTC Chart Alert Telegram Bot

Automated Indian Railways (IRCTC) train reservation chart preparation monitor and Telegram alert bot built for **local laptop execution** with persistent SQLite storage (`data/chart_alerts.db`), smart priority scheduling, and instant Telegram notifications.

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

## 1. Quick Start on macOS (One-Click App)

### Prerequisites
- **macOS** with **Python 3.10+** installed (macOS built-in `/usr/bin/python3` may be 3.9 — if needed, install via `brew install python@3.12` or [python.org](https://www.python.org/downloads/)).
- A **Telegram Bot Token** from [@BotFather](https://t.me/BotFather) (see [Step-by-step Bot Token guide](#how-to-get-a-telegram-bot-token) below).

### Option A: Clone & Install to Applications / Desktop (Recommended)
```bash
git clone https://github.com/luckykumar-hit/IRCTC-CHARTING-TIME-ALERT.git
cd IRCTC-CHARTING-TIME-ALERT
open "Install Mac App.command"
```
Or open the folder in Finder and double-click **`Install Mac App.command`**. It will:
1. Install **`IRCTC Chart Alert.app`** into `/Applications` (or `~/Applications`) so you can launch it anytime from **Spotlight**, **Launchpad**, or **Applications**.
2. Optionally create a **Desktop shortcut**.
3. Create an isolated `.venv` inside the repo (no global Python packages touched), prompt for your `TELEGRAM_BOT_TOKEN` on first launch, and start the bot at low CPU priority (`nice -n 10`).

### Option B: Run Directly Inside the Folder
Double-click **`IRCTC Chart Alert.app`** (or **`Start IRCTC Bot.command`**) right inside the downloaded repository folder.

> **Downloaded as a ZIP instead of `git clone`?**
> macOS Gatekeeper may block unsigned downloaded scripts/apps from ZIP archives. To allow them once, either:
> - **Right-click → Open** on `Install Mac App.command` (or `IRCTC Chart Alert.app`), **or**
> - Run inside the folder in Terminal:
>   ```bash
>   xattr -dr com.apple.quarantine . && chmod +x "Install Mac App.command" "Start IRCTC Bot.command" start.sh status.sh stop.sh "IRCTC Chart Alert.app/Contents/MacOS/IRCTC Chart Alert"
>   ```

---

## How to Get a Telegram Bot Token

1. Open Telegram and search for **`@BotFather`** (verified blue check).
2. Send `/newbot` and follow the prompts to pick a name and username (ending in `bot`).
3. Copy the HTTP API token (looks like `123456789:ABCdef...`).
4. Paste it when the launcher prompts for `TELEGRAM_BOT_TOKEN` (it is saved locally in `.env`, which is git-ignored).
5. Open your new bot in Telegram and send `/start`.

---

## 2. Manual Terminal / Linux Setup

### Foreground Run
```bash
git clone https://github.com/luckykumar-hit/IRCTC-CHARTING-TIME-ALERT.git
cd IRCTC-CHARTING-TIME-ALERT

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Edit .env and set TELEGRAM_BOT_TOKEN="..."

python3 -m app.main
```

### Background Run (macOS / Linux)
```bash
./start.sh    # Start bot in background (logs -> data/bot.log)
./status.sh   # Check running status & recent logs
./stop.sh     # Stop the bot cleanly
```

---

## 3. Configuration Notes (`.env`)

All configuration lives in `.env` (copied automatically from [`.env.example`](.env.example) on first run):

| Variable | Default | Purpose |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | *(required)* | Bot token from `@BotFather` |
| `SQLITE_DB_PATH` | `data/chart_alerts.db` | Local SQLite database path |
| `TURSO_DATABASE_URL` | `""` | Optional Turso cloud SQLite URL (zero local DB storage) |
| `TURSO_AUTH_TOKEN` | `""` | Optional Turso auth token |
| `APP_TIMEZONE` | `Asia/Kolkata` | Timezone for chart times and schedules |
| `POLL_INTERVAL_SECONDS` | `10` | Seconds between background IRCTC checks (`>= 3`) |
| `PRIORITY_ALLOCATION_RATIO` | `0.75` | Share of polling slots given to scheduled priority trackers |
| `IRCTC_PROXY_URL` | `""` | Optional HTTP/SOCKS proxy or comma-separated proxy pool |
| `LOG_LEVEL` | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`) |

---

## 4. Running Tests & Troubleshooting

```bash
source .venv/bin/activate
python3 -m pytest -v
```

- **Bot says `Conflict: terminated by other getUpdates request`**: Another copy of the bot is already running with the same token (e.g., started via `./start.sh` or another Terminal window). Run `./stop.sh` or close the other window before starting again.
- **`Python 3.10 or newer is required`**: Install Python 3.12 (`brew install python@3.12` on macOS) and re-run `Start IRCTC Bot.command`.
- **Reset local setup**: Delete `.venv` and re-run `Start IRCTC Bot.command` (your saved alerts in `data/chart_alerts.db` and `.env` remain untouched).

---

## 5. Optional Cloud / VPS Deployment

- **Docker / VPS:** Use `Dockerfile` and `docker-compose.yml` (`docker compose up -d --build`).
- **Linux `systemd`:** Use `deploy/irctc-chart-bot.service`.
- **Render / Railway:** Use `deploy/render.yaml` or `deploy/railway.toml`.
