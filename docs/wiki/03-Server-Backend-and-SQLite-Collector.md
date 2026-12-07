# 3. Server Backend & SQLite Collector

Once your Pi is producing `aircraft.json`, the next step is saving snapshots into a durable **SQLite archive** and generating static JSON summaries every minute.

You can run this on the **same Raspberry Pi (Pi 4/5)** or on a **separate Linux home server / VM** on your local network.

---

## Step 1: Clone SamNet Radar & Create Python Venv

```bash
sudo mkdir -p /opt/samnet-radar /var/www/html/radar/stats/data /var/backups/samnet-radar
sudo chown -R $USER:$USER /opt/samnet-radar
sudo touch /var/log/samnet-radar-stats.log
sudo chown www-data:www-data /var/log/samnet-radar-stats.log /var/backups/samnet-radar

git clone https://github.com/SamNet-dev/samnet-radar.git /opt/samnet-radar
cd /opt/samnet-radar

python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r backend/requirements.txt
```

Make sure SQLite CLI is installed for safe hot backups:

```bash
sudo apt install -y sqlite3
```

---

## Step 2: Configure `.env`

Copy `.env.example` to `.env`:

```bash
cp .env.example .env
nano .env
```

Fill in the key values for your station:

```ini
# Where aircraft.json lives (local IP of your Pi Zero, or 127.0.0.1 if same machine)
AIRCRAFT_URL=http://<PI-ZERO-IP>/tar1090/data/aircraft.json
LAN_STATS_URL=http://<PI-ZERO-IP>/tar1090/data/stats.json

# Your station coordinates & timezone
RADAR_LAT=32.8998
RADAR_LON=-97.0403
TZ_NAME=America/Chicago

# Keep archive forever (0 = never prune daily history)
BUCKET_HOURS=3
KEEP_DAYS=0

# Storage locations
DB_PATH=/opt/samnet-radar/data/radar_stats.sqlite3
METRICS_DB=/opt/samnet-radar/data/api_metrics.sqlite3
OUT_DIR=/var/www/html/radar/stats/data
```

---

## Step 3: Run Your First Manual Sync

Test `radar_stats.py` once before putting it in cron:

```bash
set -a && source /opt/samnet-radar/.env && set +a
/opt/samnet-radar/venv/bin/python /opt/samnet-radar/backend/radar_stats.py
ls -lh /opt/samnet-radar/data/ /var/www/html/radar/stats/data/
```

If everything worked cleanly:
- `/opt/samnet-radar/data/radar_stats.sqlite3` is created in **WAL mode**.
- `/var/www/html/radar/stats/data/` contains `meta.json`, `daily.json`, `leaderboard.json`, `top500.json`, `types.json`, `origins.json`, `callsigns.json`, `activity.json`, `new.json`, and `insights.json`.

---

## Step 4: Automate Every Minute + Daily Hot Backup

Look at `deploy/crontab.example` and install it into `/etc/cron.d/samnet-radar` (running as `www-data` so both the cron collector and API service share SQLite WAL permissions seamlessly):

```ini
* * * * * www-data flock -n /run/samnet-radar-stats.lock bash -c 'set -a && source /opt/samnet-radar/.env && set +a && /opt/samnet-radar/venv/bin/python /opt/samnet-radar/backend/radar_stats.py >> /var/log/samnet-radar-stats.log 2>&1'
15 3 * * * www-data sqlite3 /opt/samnet-radar/data/radar_stats.sqlite3 ".backup '/var/backups/samnet-radar/radar_stats-$(date +\%F).sqlite3'" && find /var/backups/samnet-radar -name '*.sqlite3' -mtime +14 -delete
```

**Why `flock -n` matters:** If an SD card hiccups or your Pi takes 65 seconds once, `flock` prevents two cron jobs from piling up and locking SQLite.

**Why `.backup` instead of `cp`:** SQLite WAL mode writes updates to `-wal` first; `.backup` safely snapshots a consistent database even while it's actively receiving traffic!

---

Next: **[4. Public REST API & Nginx Rate Limiting](04-Public-API-and-Nginx-Proxy.md)**
