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

## 1. One-Click Start on macOS (Lightweight)

Double-click **`Start IRCTC Bot.command`** in Finder:
- Creates an isolated `.venv` inside the folder on first run (no global Python changes).
- Prompts you right in Terminal for `TELEGRAM_BOT_TOKEN` if `.env` is not configured yet.
- Runs at low CPU priority (`nice -n 10`) with `PYTHONDONTWRITEBYTECODE=1`; close the window or press `Ctrl+C` anytime to stop cleanly.
- To store alert data **outside your laptop** (zero local DB storage), set `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` in `.env`.

### Manual Start / Background Scripts
```bash
# If dependencies are not already installed:
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Configure .env (if not already present)
cp .env.example .env
# Paste your TELEGRAM_BOT_TOKEN in .env

# Run automated tests
python3 -m pytest -v

# Start the bot in foreground (Ctrl+C to stop)
python3 -m app.main
```

### Background Start / Stop on Your Laptop
```bash
./start.sh    # Start bot in background (logs -> data/bot.log)
./status.sh   # Check running status & recent logs
./stop.sh     # Stop the bot cleanly
```

---

## 2. Optional Cloud / VPS Deployment

- **Docker / VPS:** Use `Dockerfile` and `docker-compose.yml` (`docker compose up -d --build`).
- **Linux `systemd`:** Use `deploy/irctc-chart-bot.service`.
- **Render / Railway:** Use `deploy/render.yaml` or `deploy/railway.toml`.
