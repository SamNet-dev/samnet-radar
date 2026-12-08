# 6. Open Data Sync & Troubleshooting

## How the Automatic GitHub Open-Data Pipeline Works

You never have to manually upload CSVs to GitHub:

1. Your Raspberry Pi Zero + server collect minute-by-minute ADS-B data into SQLite.
2. Every 2 weeks (`1st` & `15th` at `06:15 UTC`), GitHub Actions runs **`.github/workflows/sync-open-data.yml`**.
3. Inside GitHub Actions, `scripts/sync_open_data.py` fetches clean public summary endpoints from `/radar/api/v1/`:
   - `daily?days=365` → `data/dfw_daily_traffic.csv` & `.json` (preserving older >365-day rows already in Git!)
   - `insights` → `data/dfw_insights.json`
   - `airlines` → `data/dfw_airlines.json`
   - `types` → `data/dfw_aircraft_types.json`
   - `leaderboard?limit=500` → `data/dfw_top_aircraft.csv` & `.json`
   - `origins` → `data/dfw_origins.json`
4. `scripts/verify_sanitized.py` and `examples/analyze_csv_pandas.py` validate data safety and schema integrity before committing to `main`.

If you fork this repo for your own radar station, set `RADAR_API_BASE` in your fork's workflow environment to `https://yourdomain.com/radar/api/v1` and GitHub Actions will maintain your station's open dataset automatically!

---

## Common Issues & Quick Fixes

### 1. Map loads, but shows `0` planes
- Test `curl -s https://yourdomain.com/radar-data/aircraft.json` from another computer.
- If it returns `404` or `502`, check your Nginx `proxy_pass` URL pointing to your Pi Zero and confirm `curl -s http://<PI-ZERO-IP>/tar1090/data/aircraft.json` works from the server.

### 2. Stats page shows old numbers or `sqlite3.OperationalError: database is locked`
- Make sure cron uses **`flock -n /run/samnet-radar-stats.lock`** so overlapping runs cannot collide.
- Make sure both cron (`radar_stats.py`) and Uvicorn (`samnet-radar-api.service`) run as the **same user (`www-data`)** or have read/write permissions on `radar_stats.sqlite3-wal` and `-shm`.

### 3. API returns `502 Bad Gateway`
- Check backend status & logs:
  ```bash
  sudo systemctl status samnet-radar-api
  sudo journalctl -u samnet-radar-api -n 50 --no-pager
  ```

### 4. Requests get HTTP `429 Too Many Requests`
- That is Nginx protecting your server (`5 req/sec`, burst `15`, max `10` connections per IP). Slow down polling to `5–15 seconds`, or download the pre-synced CSV/JSON files in [`data/`](../../data/).

---

Back to **[Home](Home.md)**
