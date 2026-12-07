<div align="center">

# 📡 SamNet Radar

**Real-Time ADS-B Airspace Map, Historical Aviation Analytics Dashboard, Public REST API & Daily Open DFW Flight Dataset**

[![Live Radar Map](https://img.shields.io/badge/Live_Radar-samnet.dev%2Fradar-0ea5e9?style=for-the-badge&logo=radar&logoColor=white)](https://www.samnet.dev/radar/)
[![Analytics Dashboard](https://img.shields.io/badge/Stats_%26_Insights-Dashboard-22c55e?style=for-the-badge&logo=chartdotjs&logoColor=white)](https://www.samnet.dev/radar/stats/)
[![Public API Docs](https://img.shields.io/badge/REST_API-Docs_%26_Playground-f59e0b?style=for-the-badge&logo=fastapi&logoColor=white)](https://www.samnet.dev/radar/api-docs/)
[![Code License: Apache-2.0](https://img.shields.io/badge/Code-Apache_2.0-blue?style=for-the-badge)](LICENSE)
[![Data License: CC BY 4.0](https://img.shields.io/badge/Open_Data-CC_BY_4.0-purple?style=for-the-badge)](data/LICENSE-DATA.md)

</div>

---

**SamNet Radar** is a lightweight, self-hosted ADS-B aviation telemetry platform powered by a single-station **1090 MHz SDR receiver (Raspberry Pi Zero + `readsb`)** in the **Dallas–Fort Worth (DFW / DAL)** metroplex, continuously recording aircraft telemetry since **December 15, 2025**.

It pairs a fast dark-mode radar map (`tar1090`-inspired custom UI) with a **SQLite WAL longitudinal archive** (`40,951+` unique airframes and `485,000+` minute snapshots), a multi-chart **Stats & Insights Dashboard**, a rate-limited **FastAPI JSON API**, and an **auto-updating Open DFW Aviation Dataset** committed daily via GitHub Actions.

> [!NOTE]
> **Live Project Pages:**
> - 🗺️ **Live Radar Map:** [https://www.samnet.dev/radar/](https://www.samnet.dev/radar/)
> - 📊 **Stats & Analytics Dashboard:** [https://www.samnet.dev/radar/stats/](https://www.samnet.dev/radar/stats/)
> - ⚡ **Interactive REST API Docs:** [https://www.samnet.dev/radar/api-docs/](https://www.samnet.dev/radar/api-docs/)

---

## 📸 Visual Tour — Finished UI

### 1. Live Radar Map (`/radar/`)
Dark-themed interactive airspace view with altitude-coded aircraft markers, flight tracks, quick receiver counters, and one-click navigation to **Stats & API** and **Home**.

![SamNet Radar Live Map](docs/screenshots/radar-map.png)

### 2. Traffic Overview & Fleet Mix (`/radar/stats/`)
Real-time KPI cards, 3-hour deduplicated daily airframe activity timeline (`2025-12-15` to present), and aircraft type breakdowns.

![SamNet Radar Stats Overview](docs/screenshots/stats-overview.png)

### 3. Deep Airspace Insights, Winds Aloft & 360° Polar Reach (`/radar/stats/`)
Hall of Fame extremes (`3,319` single-day peak on `2026-03-26`), Fleet Loyalty tiers (One-Time Visitors vs. Frequent Locals), Day-of-Week seasonality, Central Time Traffic Banks, Military/Heavy Spotter Log, ADS-B derived Upper-Air Winds (`TAS` vs `GS` vectors), 24-sector Polar RF reception envelope, Airline Market Share, and a 365-day activity heatmap.

![SamNet Radar Insights and Polar Reach](docs/screenshots/stats-insights.png)

### 4. Built-In API Access & Live Request Playground (`/radar/stats/` → API Tab & `/radar/api-docs/`)
Embedded interactive endpoint explorer, copy-ready `curl` / Python / JavaScript snippets, live JSON tester, and real-time API traffic telemetry.

![SamNet Radar Stats API Tab](docs/screenshots/stats-api-tab.png)

![SamNet Radar Standalone API Docs](docs/screenshots/api-docs.png)

---

## 🏗️ System Architecture

```mermaid
flowchart LR
    SDR["1090 MHz Antenna + SDR<br/>Raspberry Pi Zero (readsb)"] -->|aircraft.json| COLLECT["radar_stats.py<br/>1-min cron + flock<br/>3h bucket deduplication"]
    COLLECT -->|WAL Writes| DB[("SQLite Archive<br/>radar_stats.sqlite3<br/>Since 2025-12-15")]
    COLLECT -->|Static JSON Snapshots| WEB["Nginx Static Assets<br/>/radar/ + /radar/stats/"]
    DB --> API["FastAPI Service (Uvicorn)<br/>backend/radar_api.py<br/>127.0.0.1:8099"]
    API -->|Rate-Limited Proxy<br/>5 req/s + 10 conn/IP| NGINX["Nginx Edge + HTTP 429"]
    NGINX -->|HTTPS| USERS["Browsers, Scripts & Apps"]
    NGINX -->|Daily 06:15 UTC| GHA["GitHub Actions<br/>scripts/sync_open_data.py"]
    GHA -->|CSV + JSON Commits| REPO["data/ Open DFW Dataset<br/>(CC BY 4.0)"]
```

---

## 📊 Open DFW Aviation Dataset (`data/`)

If you want historical Dallas–Fort Worth airspace data **without calling any live API**, use the curated CSV & JSON exports directly in [`data/`](data/), refreshed automatically twice daily (`06:15 UTC` & `18:15 UTC`) by [`.github/workflows/sync-open-data.yml`](.github/workflows/sync-open-data.yml):

| File | Description |
| :--- | :--- |
| [`data/dfw_daily_traffic.csv`](data/dfw_daily_traffic.csv) | Daily unique aircraft, 3-hour deduplicated sightings, and collector snapshots (`2025-12-15` → present; preserves >365-day archive). |
| [`data/dfw_daily_traffic.json`](data/dfw_daily_traffic.json) | Same daily time series in structured JSON with metadata. |
| [`data/dfw_insights.json`](data/dfw_insights.json) | Hall of Fame records, Day-of-Week averages, Hourly Traffic Banks, Fleet Loyalty distribution, 12+ month trends, 24-sector Polar RF reach, and Rare/Military vault counts. |
| [`data/dfw_airlines.json`](data/dfw_airlines.json) | Top ICAO 3-letter airline callsign counts (`lifetime` & `today`). |
| [`data/dfw_aircraft_types.json`](data/dfw_aircraft_types.json) | Top ICAO aircraft type codes (`lifetime` & `today`). |
| [`data/dfw_top_aircraft.csv`](data/dfw_top_aircraft.csv) | Top 500 most frequently spotted DFW tails (`reg`, `type`, `hex`, `seen_count`, first/last seen). |
| [`data/dfw_top_aircraft.json`](data/dfw_top_aircraft.json) | Full Top 500 leaderboard JSON including recent flight callsigns. |
| [`data/dfw_origins.json`](data/dfw_origins.json) | Aircraft country-of-registration breakdown (`lifetime`, `daily`, and `snapshot`). |

Run the zero-dependency Python analyzer directly on the checked-in CSV:

```bash
python examples/analyze_csv_pandas.py
```

Detailed column schemas and BibTeX citation formatting are in [`data/README.md`](data/README.md).

---

## ⚡ Public REST API Reference

**Base URL:** `https://www.samnet.dev/radar/api`  
**Interactive Explorer:** [https://www.samnet.dev/radar/api-docs/](https://www.samnet.dev/radar/api-docs/)

No API key is required for polite read-only use.

### Quick Test

```bash
curl -s https://www.samnet.dev/radar/api/v1/stats | jq '.meta'
```

### Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/radar/api/health` | Health check (`ok`, UTC timestamp, DB status). |
| `GET` | `/radar/api/v1/stats` | Overview metadata, top repeat tails, top types today, and detected route origins. |
| `GET` | `/radar/api/v1/live` | Live overhead aircraft with optional filters (`type`, `callsign`, `min_alt`, `airborne_only`, `limit` `1..250`). |
| `GET` | `/radar/api/v1/aircraft` | Search historical fleet DB (`q`, `type`, `limit` `1..100`). |
| `GET` | `/radar/api/v1/aircraft/{ident}` | Detailed profile for a specific ICAO hex, tail registration, or callsign (`days_seen`, `sightings`, max altitude/speed/range). |
| `GET` | `/radar/api/v1/daily?days=365` | Daily unique airframes, 3-hour sightings, and snapshot uptime (`days` `1..365`). |
| `GET` | `/radar/api/v1/leaderboard?limit=50` | Top repeat tails seen across DFW (`limit` `1..500`). |
| `GET` | `/radar/api/v1/airlines?scope=lifetime` | Top ICAO airline prefixes (`scope`: `lifetime` or `today`). |
| `GET` | `/radar/api/v1/types?scope=lifetime` | Top ICAO aircraft types (`scope`: `lifetime` or `today`). |
| `GET` | `/radar/api/v1/origins` | Recent observed origin/destination airports. |
| `GET` | `/radar/api/v1/insights` | Aggregated long-term metrics (Hall of Fame, Day-of-Week, Hourly Banks, Loyalty, Polar Reach, Rare Vault). |
| `GET` | `/radar/api/v1/winds` | Live upper-air wind speed & direction vectors inferred from ADS-B `TAS` vs `GS` triangles across altitude bands. |
| `GET` | `/radar/api/v1/rare-random` | Surprise military, heavy, or rare airframe spot from the vault. |
| `GET` | `/radar/api/v1/usage` | Live 24h & lifetime API request counters (internal vs. external consumers). |

### Rate Limits & Etiquette

- **Per-IP Rate Limit:** `5 requests/sec` sustained (`burst=15 nodelay`)
- **Concurrent Connections:** Max `10` simultaneous connections per IP
- **Exceeded Limit Response:** HTTP `429 Too Many Requests` JSON with `Retry-After: 5`
- For bulk historical analysis or automated pipelines, please download [`data/`](data/) from GitHub rather than polling `/v1/daily` or `/v1/aircraft/{ident}` in tight loops.

---

## 🧩 Ready-to-Run Examples (`examples/`)

| File | Stack | Purpose |
| :--- | :--- | :--- |
| [`examples/analyze_csv_pandas.py`](examples/analyze_csv_pandas.py) | Python stdlib | Computes DFW busiest/quietest full days and day-of-week averages directly from `data/dfw_daily_traffic.csv`. |
| [`examples/python_heavy_spotter.py`](examples/python_heavy_spotter.py) | Python | Polls `/v1/live` and alerts on military, heavy widebody, or high-altitude flights overhead. |
| [`examples/browser_overhead_widget.js`](examples/browser_overhead_widget.js) | Vanilla JS / HTML | Drop-in browser snippet to display nearest airborne aircraft count and top live flight on any webpage. |
| [`examples/home_assistant_sensors.yaml`](examples/home_assistant_sensors.yaml) | Home Assistant | REST sensor definitions to track overhead DFW aircraft, top daily type, and daily totals in Home Assistant. |

---

## 🛠️ Self-Hosting Guide

Want to run **SamNet Radar** on your own `readsb` / `dump1090-fa` / `tar1090` ADS-B station?

### 1. Clone & Configure

```bash
git clone https://github.com/SamNet-dev/samnet-radar.git /opt/samnet-radar
cd /opt/samnet-radar
python3 -m venv venv
./venv/bin/pip install -r backend/requirements.txt
cp .env.example .env
```

Edit `.env` with your local `readsb` / `tar1090` `aircraft.json` URL, station latitude/longitude (`RADAR_LAT`, `RADAR_LON`), timezone (`TZ_NAME`), and storage paths. No hardcoded private IPs or domains exist in the codebase.

### 2. Deploy Static UI & Services

1. Copy [`web/radar/`](web/radar/), [`web/stats/`](web/stats/), and [`web/api-docs/`](web/api-docs/) to `/var/www/html/radar/`.
2. Install the systemd unit [`deploy/systemd/samnet-radar-api.service`](deploy/systemd/samnet-radar-api.service):
   ```bash
   sudo cp deploy/systemd/samnet-radar-api.service /etc/systemd/system/
   sudo systemctl daemon-reload && sudo systemctl enable --now samnet-radar-api
   ```
3. Configure your cron collector & daily SQLite hot backup using [`deploy/crontab.example`](deploy/crontab.example).
4. Add nginx reverse proxy & rate limiting from [`deploy/nginx-radar.conf`](deploy/nginx-radar.conf) and reload nginx.

> [!TIP]
> **Full Ground-Up Beginner Guide:** Read our step-by-step walkthrough — from Raspberry Pi Zero parts & `readsb` setup to SQLite, FastAPI, Nginx, UI customization, and GitHub Actions automation — in the **[SamNet Radar Wiki](https://github.com/SamNet-dev/samnet-radar/wiki)** (also mirrored in [`docs/wiki/Home.md`](docs/wiki/Home.md)). Want to contribute? See [`CONTRIBUTING.md`](CONTRIBUTING.md).

---

## 📜 Licensing & Mandatory Attribution

We gladly share both the software stack and open DFW airspace dataset so builders, aviation enthusiasts, and researchers can learn and build cool tools — **just give proper credit**.

| Asset | License | Requirement |
| :--- | :--- | :--- |
| **Source Code & Web UI** (`backend/`, `web/`, `scripts/`, `examples/`, `deploy/`) | [**Apache License 2.0**](LICENSE) + [`NOTICE`](NOTICE) | Commercial/private use, modification, and redistribution permitted. **You must preserve copyright notices and include visible attribution from [`NOTICE`](NOTICE) crediting SamNet Radar (`https://www.samnet.dev/radar/` & `https://github.com/SamNet-dev/samnet-radar`).** |
| **Open DFW Dataset & Public API Output** (`data/` & `/radar/api/v1/*`) | [**CC BY 4.0**](data/LICENSE-DATA.md) | Free to share and adapt for any purpose, **provided you include clear visible credit + link to SamNet Radar** (see [`data/README.md`](data/README.md) for copy-paste Markdown/BibTeX citations). |

---

## ⚠️ Best-Effort Hardware & Service Notice

This project’s live telemetry feed and public API are hosted `"AS IS"` on a single-antenna **Raspberry Pi Zero** receiver and home server with **no SLA or uptime guarantee**. Data may pause briefly during maintenance, weather outages, or ISP disruptions. Designed for hobbyist aviation visualization, education, and open data research — **never for safety-critical or air navigation use**.

---

<div align="center">

Built with ❤️ in Dallas–Fort Worth by **[SamNet-dev](https://github.com/SamNet-dev)** · Live at **[samnet.dev/radar](https://www.samnet.dev/radar/)**

</div>
