# Open DFW ADS-B Aviation Dataset (CC BY 4.0)

Live daily-synced airspace telemetry collected from a single-station **Raspberry Pi Zero + 1090 MHz ADS-B (`readsb`) receiver** in **Dallas–Fort Worth (DFW/DAL)**, processed on a self-hosted home server since **December 15, 2025**.

- **Live Radar Map:** https://www.samnet.dev/radar/
- **Stats Dashboard:** https://www.samnet.dev/radar/stats/
- **Public REST API:** https://www.samnet.dev/radar/api-docs/
- **License:** [CC BY 4.0](LICENSE-DATA.md) — **Attribution to SamNet Radar is required**

---

## Included Files (Auto-Updated Every 2 Weeks via GitHub Actions)

| File | Format | Description |
| :--- | :--- | :--- |
| `dfw_daily_traffic.csv` | CSV | Daily unique aircraft, 3-hour deduplicated sightings, and receiver snapshot counts (`2025-12-15` -> present). Older days beyond API's rolling 365-day query window are preserved automatically across syncs. |
| `dfw_daily_traffic.json` | JSON | Identical daily timeseries in structured JSON. |
| `dfw_insights.json` | JSON | Hall of Fame extremes, 13-month seasonal trends, Day-of-Week averages, Hourly Traffic Banks (CT), Fleet Loyalty tiers, 24-sector Polar RF reach, and Military/Heavy Vault counts. |
| `dfw_airlines.json` | JSON | Top 3-letter ICAO airline callsign prefixes (`today` & `lifetime`). |
| `dfw_aircraft_types.json` | JSON | Top clean ICAO aircraft type codes (`today` & `lifetime`). |
| `dfw_top_aircraft.csv` | CSV | Top 500 most frequently observed airframes in DFW (`rank`, `reg`, `type`, `hex`, `seen_count`, `first_seen`, `last_seen`). |
| `dfw_top_aircraft.json` | JSON | Full Top 500 repeat-visitor telemetry including recent callsigns. |
| `dfw_origins.json` | JSON | Country-of-registration breakdown across all seen airframes (`lifetime`, `daily`, and `snapshot`). |

---

## `dfw_daily_traffic.csv` Schema

| Column | Type | Meaning |
| :--- | :--- | :--- |
| `day` | `YYYY-MM-DD` | Local date (`America/Chicago`). |
| `unique_aircraft` | `integer` | Distinct aircraft registrations seen at least once that day. |
| `sightings` | `integer` | Unique tail appearances across 3-hour Central Time windows (`bucket_hours = 3`). |
| `snapshots` | `integer` | Number of 1-minute collector snapshots captured that day (`1440` = 100% uptime day). |

---

## Required Attribution & Citation

If you use these files or the live `/radar/api/` endpoints in a visualization, app, paper, or dataset, please credit us visibly:

**Markdown:**
```markdown
Data by [SamNet Radar](https://www.samnet.dev/radar/) ([GitHub](https://github.com/SamNet-dev/samnet-radar)), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
```

**BibTeX:**
```bibtex
@misc{samnet_radar_dfw,
  author       = {SamNet-dev},
  title        = {SamNet Radar Open DFW ADS-B Aviation Dataset},
  year         = {2026},
  howpublished = {\url{https://github.com/SamNet-dev/samnet-radar}},
  note         = {Live feed and dashboard at https://www.samnet.dev/radar/. Licensed under CC BY 4.0.}
}
```
