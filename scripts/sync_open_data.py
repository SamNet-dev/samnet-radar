"""Fetch daily public DFW ADS-B telemetry from SamNet Radar API and export open data files."""
from __future__ import annotations

import csv
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = os.environ.get("RADAR_API_BASE", "https://www.samnet.dev/radar/api/v1").rstrip("/")
DATA_DIR = Path(__file__).resolve().parent.parent / "data"
USER_AGENT = "samnet-radar-open-data-sync/1.0 (+https://github.com/SamNet-dev/samnet-radar)"
ATTRIBUTION = {
    "source": "SamNet Radar (https://www.samnet.dev/radar/)",
    "repository": "https://github.com/SamNet-dev/samnet-radar",
    "license": "CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)",
}


def fetch_json(endpoint: str) -> dict:
    url = f"{BASE_URL}/{endpoint.lstrip('/')}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Unexpected HTTP {resp.status} for {url}")
        return json.loads(resp.read().decode("utf-8"))


def write_json(path: Path, payload: dict | list) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    synced_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    csv_path = DATA_DIR / "dfw_daily_traffic.csv"
    merged_by_day: dict[str, dict] = {}
    if csv_path.exists():
        with csv_path.open("r", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                merged_by_day[str(r["day"])] = {
                    "day": str(r["day"]),
                    "unique_aircraft": int(r["unique_aircraft"]),
                    "sightings": int(r["sightings"]),
                    "snapshots": int(r["snapshots"]),
                }

    daily_raw = fetch_json("daily?days=365")
    rows = daily_raw.get("data", [])
    if len(rows) < 30:
        raise RuntimeError(f"Refusing export: expected >=30 daily rows, got {len(rows)}")

    for r in rows:
        day = str(r["day"])
        merged_by_day[day] = {
            "day": day,
            "unique_aircraft": int(r["unique_aircraft"]),
            "sightings": int(r["sightings"]),
            "snapshots": int(r["snapshots"]),
        }

    clean_rows = [merged_by_day[d] for d in sorted(merged_by_day)]
    with csv_path.open("w", encoding="utf-8", newline="\n") as f:
        writer = csv.DictWriter(f, fieldnames=["day", "unique_aircraft", "sightings", "snapshots"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(clean_rows)

    write_json(
        DATA_DIR / "dfw_daily_traffic.json",
        {
            "attribution": ATTRIBUTION,
            "synced_at_utc": synced_at,
            "count": len(clean_rows),
            "first_day": clean_rows[0]["day"],
            "last_day": clean_rows[-1]["day"],
            "data": clean_rows,
        },
    )

    insights = fetch_json("insights")
    insights["attribution"] = ATTRIBUTION
    insights["synced_at_utc"] = synced_at
    write_json(DATA_DIR / "dfw_insights.json", insights)

    airlines_life = fetch_json("airlines?scope=lifetime")
    airlines_today = fetch_json("airlines?scope=today")
    write_json(
        DATA_DIR / "dfw_airlines.json",
        {
            "attribution": ATTRIBUTION,
            "synced_at_utc": synced_at,
            "lifetime": airlines_life.get("airlines", []),
            "today": airlines_today.get("airlines", []),
        },
    )

    types_life = fetch_json("types?scope=lifetime")
    types_today = fetch_json("types?scope=today")
    write_json(
        DATA_DIR / "dfw_aircraft_types.json",
        {
            "attribution": ATTRIBUTION,
            "synced_at_utc": synced_at,
            "lifetime": types_life.get("types", []),
            "today": types_today.get("types", []),
        },
    )

    leaderboard_raw = fetch_json("leaderboard?limit=500")
    top_aircraft = leaderboard_raw.get("aircraft", [])
    top_fields = ["rank", "reg", "type", "hex", "seen_count", "seen_buckets", "first_seen", "last_seen", "is_new"]
    with (DATA_DIR / "dfw_top_aircraft.csv").open("w", encoding="utf-8", newline="\n") as f:
        writer = csv.DictWriter(f, fieldnames=top_fields, lineterminator="\n")
        writer.writeheader()
        for ac in top_aircraft:
            writer.writerow({k: ac.get(k, "") for k in top_fields})

    write_json(
        DATA_DIR / "dfw_top_aircraft.json",
        {
            "attribution": ATTRIBUTION,
            "synced_at_utc": synced_at,
            "count": len(top_aircraft),
            "aircraft": top_aircraft,
        },
    )

    origins_raw = fetch_json("origins")
    origins_raw["attribution"] = ATTRIBUTION
    origins_raw["synced_at_utc"] = synced_at
    write_json(DATA_DIR / "dfw_origins.json", origins_raw)

    print(
        f"Synced {len(clean_rows)} days ({clean_rows[0]['day']} -> {clean_rows[-1]['day']}), "
        f"{len(airlines_life.get('airlines', []))} lifetime airlines, "
        f"{len(types_life.get('types', []))} lifetime types, "
        f"{len(top_aircraft)} top aircraft, "
        f"{len(origins_raw.get('lifetime', []))} registration countries into {DATA_DIR}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
