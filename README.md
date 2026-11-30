# IRCTC Chart Alert Telegram Bot

Automated Indian Railways (IRCTC) train reservation chart preparation monitor and Telegram alert bot with smart priority scheduling (~90% polling allocation to trains closest to their charting time) and persistent SQLite storage.

---

## Features

- **5 Main Menu Buttons**:
  1. **Alerts** — 5-digit train lookup -> live route boarding stations -> button-based date selection (`Yesterday`, `Today`, `Tomorrow`, + upcoming dates) -> immediate IRCTC chart check -> `Vacant Seat` link if prepared, or `Add to Alert` (`Input Charting Time` in 30-min intervals reusing the selected date, `Find Chart Time & Station` via LastBerth & TravelAdda, or `Continue Without Time`).
  2. **Tracking Management** — View saved/active/paused trackers with inline **Pause**, **Resume**, and **Delete** controls.
  3. **Vacant Seat** — Redirects to `https://www.trainticketdatecalculator.in/vacant-seat-finder` and **GapSeat** (`https://gapseat.in/`).
  4. **Chart Time & Station** — Redirects to **LastBerth** (`https://lastberth.com`) and **TravelAdda** (`https://traveladda.in/rail/chart-time`).
  5. **Train Details** — Redirects to `https://railradar.in/`.
- **Anti-Detect & Resilient IRCTC Polling**:
  - Browser TLS/HTTP2 impersonation (`curl_cffi`), session cookie warmup, realistic headers, jittered exponential backoff, and optional proxy pool rotation (`IRCTC_PROXY_URL`).
- **Smart Priority Queue (~90% Allocation)**:
  - Allocates ~90% of polling slots to trains closest to their selected charting timestamp while maintaining lightweight background polling for unscheduled trackers.

---

## 1. Local Setup & Testing

```bash
# 1. Create virtual environment & install dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. Configure .env
cp .env.example .env
# Edit .env and paste your TELEGRAM_BOT_TOKEN from @BotFather

# 3. Run automated verification suite
pytest -v

# 4. Run the bot locally
python -m app.main
```

---

## 2. 24/7 Cloud Deployment Options

### Option A: Docker / Docker Compose (Any VPS: AWS EC2, DigitalOcean, Hetzner, Oracle Cloud, etc.)

```bash
# On your Linux server:
git clone <your-repo-url> irctc-chart-alert-bot
cd irctc-chart-alert-bot
cp .env.example .env
nano .env   # Paste TELEGRAM_BOT_TOKEN (and optional IRCTC_PROXY_URL if datacenter IP is rate-limited)

docker compose up -d --build
docker compose logs -f
```

SQLite state persists in `./data/chart_alerts.db` across container restarts.

### Option B: Linux `systemd` Service (Ubuntu / Debian VPS without Docker)

```bash
sudo mkdir -p /opt/irctc-chart-alert-bot
sudo cp -r . /opt/irctc-chart-alert-bot
cd /opt/irctc-chart-alert-bot

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
nano .env   # Paste TELEGRAM_BOT_TOKEN

sudo cp deploy/irctc-chart-bot.service /etc/systemd/system/irctc-chart-bot.service
sudo systemctl daemon-reload
sudo systemctl enable --now irctc-chart-bot
sudo journalctl -u irctc-chart-bot -f
```

### Option C: Render Free + Turso Cloud SQLite (Zero Card, Persistent 24/7)

`app/main.py` automatically starts a lightweight HTTP `/health` endpoint whenever `PORT` is set, and `app/database.py` automatically uses **Turso Cloud SQLite** whenever `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` are set:

1. Create a free database at [turso.tech](https://turso.tech) (no credit card required) and copy its `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN`.
2. Push this repository to a **private** GitHub repository (`.gitignore` excludes `.env` and `data/`).
3. In [render.com](https://render.com) (no credit card required), deploy `deploy/render.yaml` (`type: web`, `plan: free`) and set `TELEGRAM_BOT_TOKEN`, `TURSO_DATABASE_URL`, and `TURSO_AUTH_TOKEN` in **Environment**.
4. Create a free HTTP monitor on [uptimerobot.com](https://uptimerobot.com) to ping `https://<your-app>.onrender.com/health` every **5 minutes** so Render never sleeps.

### Option D: Oracle Cloud Always Free VPS (Best Truly-Free 24/7 + India IP)

1. Create an **Oracle Cloud Free Tier** account and pick **Mumbai (`ap-mumbai-1`)** or **Hyderabad (`ap-hyderabad-1`)** as your home region (Indian IPs are much less likely to be blocked by IRCTC than US/EU datacenter IPs).
2. Launch an **Always Free** Ubuntu VM (AMD `VM.Standard.E2.1.Micro` or ARM `VM.Standard.A1.Flex`), then follow **Option A (Docker)** or **Option B (`systemd`)** above for 100% persistent SQLite storage and zero sleep.

### Option E: Railway

1. Push this repository to GitHub and create a new Railway project from the repo (`deploy/railway.toml` uses `Dockerfile`).
2. Add environment variable `TELEGRAM_BOT_TOKEN` (and `SQLITE_DB_PATH=/app/data/chart_alerts.db`).
3. Attach a Railway Volume mounted at `/app/data` for persistent SQLite storage.

> **Note on Datacenter IPs & IRCTC:** IRCTC's CDN may occasionally rate-limit shared cloud datacenter IP addresses. If you deploy on a cloud VPS/PaaS and see frequent timeouts or HTTP 403/429 responses in logs, set `IRCTC_PROXY_URL` in `.env` (supports single proxy or comma-separated rotating residential/Indian proxies).
