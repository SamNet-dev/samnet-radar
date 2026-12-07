"""Analyze SamNet Radar's open DFW CSV dataset directly using Python standard library."""
import csv
from collections import defaultdict
from datetime import datetime
from pathlib import Path

CSV_PATH = Path(__file__).resolve().parent.parent / "data" / "dfw_daily_traffic.csv"

with CSV_PATH.open("r", encoding="utf-8") as f:
    rows = [
        {
            "day": r["day"],
            "unique": int(r["unique_aircraft"]),
            "sightings": int(r["sightings"]),
            "snapshots": int(r["snapshots"]),
        }
        for r in csv.DictReader(f)
    ]

full_days = [r for r in rows if r["snapshots"] >= 1200]
busiest = max(rows, key=lambda x: x["unique"])
quietest = min(full_days, key=lambda x: x["unique"])

by_dow = defaultdict(list)
for r in full_days:
    dow = datetime.strptime(r["day"], "%Y-%m-%d").strftime("%a")
    by_dow[dow].append(r["unique"])

print(f"Loaded {len(rows)} days ({len(full_days)} full >=1200-snapshot days)")
print(f"Busiest day:  {busiest['day']} ({busiest['unique']:,} tails, {busiest['sightings']:,} sightings)")
print(f"Quietest day: {quietest['day']} ({quietest['unique']:,} tails)")
print("Day-of-week averages:")
for d in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"):
    vals = by_dow[d]
    print(f"  {d}: {round(sum(vals)/len(vals)):,} avg tails ({len(vals)} days)")
