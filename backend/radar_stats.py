#!/usr/bin/env python3
"""
SamNet Radar Stats backend (Chicago time + 3-hour dedupe buckets)

Env:
  AIRCRAFT_URL      default http://127.0.0.1/tar1090/data/aircraft.json
  DB_PATH           default ./data/radar_stats.sqlite3
  OUT_DIR           default ./web/stats/data
  TZ_NAME           default America/Chicago
  BUCKET_HOURS      default 3
  KEEP_DAYS         default 365
  FETCH_TIMEOUT     default 8
  SQLITE_TIMEOUT    default 10
  REBUILD           if "1", rebuild aggregates from bucket_seen and re-sync seen_hours counts
"""
import json
import math
import os
import re
import sqlite3
import time
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

# ================== CONFIG ==================
VERSION        = "3.0.1"
AIRCRAFT_URL     = os.getenv("AIRCRAFT_URL", "http://127.0.0.1/tar1090/data/aircraft.json")
LAN_AIRCRAFT_URL = os.getenv("LAN_AIRCRAFT_URL", "")
DB_PATH        = os.getenv("DB_PATH", "./data/radar_stats.sqlite3")
OUT_DIR        = os.getenv("OUT_DIR", "./web/stats/data")

TZ_NAME        = os.getenv("TZ_NAME", "America/Chicago")
BUCKET_HOURS   = max(1, int(os.getenv("BUCKET_HOURS", "3")))
BUCKET_SECONDS = BUCKET_HOURS * 3600

KEEP_DAYS      = int(os.getenv("KEEP_DAYS", "0"))  # 0 = keep historical archive forever
TIMEOUT_SEC    = int(os.getenv("FETCH_TIMEOUT", "8"))
SQLITE_TIMEOUT = int(os.getenv("SQLITE_TIMEOUT", "10"))
DO_REBUILD     = os.getenv("REBUILD", "0") == "1"

# Leaderboard history retention (hours)
LEADERBOARD_HISTORY_HOURS = int(os.getenv("LEADERBOARD_HISTORY_HOURS", "24"))
# ============================================

TZ = ZoneInfo(TZ_NAME)
UTC = ZoneInfo("UTC")
DFW_LAT = float(os.getenv("RADAR_LAT", "32.8998"))
DFW_LON = float(os.getenv("RADAR_LON", "-97.0403"))
MIL_PREFIXES = ("RCH", "REACH", "EVAC", "CNV", "NAVY", "SAM", "SPAR", "PAT", "ARMY", "MARNS", "VIPER", "BONE", "DUKE", "KING", "JOLLY", "GUARD")
MIL_TYPES = {"F15", "F16", "F18", "F22", "F35", "T6", "T38", "T45", "C130", "C17", "C5M", "K35R", "KC135", "E3CF", "E6", "P8", "V22", "B52", "B1", "C30J", "C40", "C32", "C37"}
HEAVY_TYPES = {"B744", "B748", "A388", "B77W", "B77L", "B772", "B788", "B789", "B78X", "A359", "A35K", "A332", "A333", "A339", "A343", "A346", "MD11", "DC10", "AN124"}


def haversine_nm_bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> tuple[float, float]:
    r_nm = 3440.065
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dl / 2) ** 2
    dist_nm = 2 * r_nm * math.asin(min(1.0, math.sqrt(a)))
    y = math.sin(dl) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dl)
    brg = (math.degrees(math.atan2(y, x)) + 360.0) % 360.0
    return dist_nm, brg


def classify_special(ac: dict, typ: str, call: str) -> list[str]:
    reasons = []
    sq = safe_str(ac.get("squawk"))
    if sq in ("7700", "7600", "7500"):
        reasons.append(f"EMERG_{sq}")
    flags = int(ac.get("dbFlags") or 0)
    cu = (call or "").upper()
    tu = (typ or "").upper()
    if (flags & 1) or tu in MIL_TYPES or any(cu.startswith(px) for px in MIL_PREFIXES):
        reasons.append("MILITARY")
    cat = safe_str(ac.get("category")).upper()
    if cat == "A5" or tu in HEAVY_TYPES:
        reasons.append("HEAVY_A5")
    return reasons

def safe_str(v) -> str:
    return (v or "").strip()

def get_reg(ac: dict) -> str:
    return safe_str(ac.get("r") or ac.get("reg") or ac.get("registration") or ac.get("tail")).upper()

BAD_AIRCRAFT_TYPES = set(('ADSB_ICAO', 'ADSB_ICAO_NT', 'ADSB_OTHER', 'ADSR', 'ADSR_ICAO', 'TISB', 'TISB_ICAO', 'TISB_OTHER', 'TISB_TRACKFILE', 'MLAT', 'MODE_S', 'MODE_AC', 'OTHER'))


def get_type(ac: dict) -> str:
    val = safe_str(ac.get("t") or ac.get("icao_type") or ac.get("icaoType") or ac.get("type")).upper()
    return "" if val in BAD_AIRCRAFT_TYPES else val

def get_hex(ac: dict) -> str:
    return safe_str(ac.get("hex") or ac.get("icao") or ac.get("icao24")).lower()

def get_callsign(ac: dict) -> str:
    return safe_str(ac.get("flight") or ac.get("callsign"))

def dt_local(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, tz=TZ)

def iso_local(ts: int) -> str:
    return dt_local(ts).isoformat()

def iso_utc(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).isoformat()

def day_str_local(ts: int) -> str:
    return dt_local(ts).date().isoformat()

def day_bounds_ts_local(ts: int) -> tuple[int, int]:
    d = dt_local(ts)
    start = d.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    return int(start.timestamp()), int(end.timestamp())

def hour_start_ts_local(ts: int) -> int:
    """Get the start of the current hour in local time."""
    d = dt_local(ts)
    d0 = d.replace(minute=0, second=0, microsecond=0)
    return int(d0.timestamp())

def bucket_start_ts_local(ts: int) -> int:
    d = dt_local(ts)
    bucket_hour = (d.hour // BUCKET_HOURS) * BUCKET_HOURS
    d0 = d.replace(hour=bucket_hour, minute=0, second=0, microsecond=0)
    return int(d0.timestamp())

def get_country(reg: str) -> str:
    """Determine country of registration from aircraft registration prefix."""
    r = (reg or "").upper().replace("-", "").replace(" ", "")
    if not r:
        return "Intl"

    # North America (civil N-numbers + USAF YY-NNNN & USN/USMC 15xxxx-17xxxx serials)
    if r.startswith("N"):
        return "USA"
    raw_u = (reg or "").upper().strip()
    if re.match(r"^\d{2}-\d{3,5}$", raw_u) or re.match(r"^1[567]\d{4}$", raw_u):
        return "USA"
    if r.startswith("C") and len(r) >= 2 and r[1] in "FG":
        return "Canada"
    if r.startswith("XA") or r.startswith("XB") or r.startswith("XC"):
        return "Mexico"

    # Western Europe
    if r.startswith("G"):
        return "UK"
    if r.startswith("EI"):
        return "Ireland"
    if r.startswith("F") and not r.startswith("FO"):
        return "France"
    if r.startswith("D"):
        return "Germany"
    if r.startswith("PH"):
        return "Netherlands"
    if r.startswith("EC"):
        return "Spain"
    if r.startswith("I"):
        return "Italy"
    if r.startswith("HB"):
        return "Switzerland"
    if r.startswith("OE"):
        return "Austria"
    if r.startswith("OO"):
        return "Belgium"
    if r.startswith("LX"):
        return "Luxembourg"
    if r.startswith("CS"):
        return "Portugal"
    if r.startswith("SX"):
        return "Greece"

    # Scandinavia
    if r.startswith("OY"):
        return "Denmark"
    if r.startswith("LN"):
        return "Norway"
    if r.startswith("SE"):
        return "Sweden"
    if r.startswith("OH"):
        return "Finland"
    if r.startswith("TF"):
        return "Iceland"

    # Eastern Europe
    if r.startswith("SP"):
        return "Poland"
    if r.startswith("OK"):
        return "Czech Republic"
    if r.startswith("OM"):
        return "Slovakia"
    if r.startswith("HA"):
        return "Hungary"
    if r.startswith("YR"):
        return "Romania"
    if r.startswith("LZ"):
        return "Bulgaria"
    if r.startswith("UR") or r.startswith("UK"):
        return "Ukraine"
    if r.startswith("RA") or r.startswith("RF"):
        return "Russia"
    if r.startswith("EW"):
        return "Belarus"
    if r.startswith("ES"):
        return "Estonia"
    if r.startswith("YL"):
        return "Latvia"
    if r.startswith("LY"):
        return "Lithuania"
    if r.startswith("9A"):
        return "Croatia"
    if r.startswith("S5"):
        return "Slovenia"
    if r.startswith("YU"):
        return "Serbia"

    # Middle East
    if r.startswith("A6"):
        return "UAE"
    if r.startswith("A7"):
        return "Qatar"
    if r.startswith("HZ"):
        return "Saudi Arabia"
    if r.startswith("9K"):
        return "Kuwait"
    if r.startswith("A9C"):
        return "Bahrain"
    if r.startswith("A4O"):
        return "Oman"
    if r.startswith("JY"):
        return "Jordan"
    if r.startswith("OD"):
        return "Lebanon"
    if r.startswith("EP"):
        return "Iran"
    if r.startswith("YI"):
        return "Iraq"

    # Asia-Pacific
    if r.startswith("JA"):
        return "Japan"
    if r.startswith("HL"):
        return "South Korea"
    if r.startswith("VT"):
        return "India"
    if r.startswith("9V"):
        return "Singapore"
    if r.startswith("VH"):
        return "Australia"
    if r.startswith("ZK"):
        return "New Zealand"
    if r.startswith("9M"):
        return "Malaysia"
    if r.startswith("HS"):
        return "Thailand"
    if r.startswith("PK"):
        return "Indonesia"
    if r.startswith("RP"):
        return "Philippines"
    if r.startswith("VN"):
        return "Vietnam"
    if r.startswith("AP"):
        return "Pakistan"
    if r.startswith("4R"):
        return "Sri Lanka"
    if r.startswith("S2"):
        return "Bangladesh"

    # China / Taiwan / Hong Kong / Macau
    if r.startswith("BH") or r.startswith("BL"):
        return "Hong Kong"
    if r.startswith("BM"):
        return "Macau"
    if r.startswith("B"):
        return "China"

    # Latin America
    if r.startswith("PT") or r.startswith("PR") or r.startswith("PP"):
        return "Brazil"
    if r.startswith("HK"):
        return "Colombia"
    if r.startswith("LV"):
        return "Argentina"
    if r.startswith("CC"):
        return "Chile"
    if r.startswith("OB"):
        return "Peru"
    if r.startswith("HC"):
        return "Ecuador"
    if r.startswith("CX"):
        return "Uruguay"
    if r.startswith("CP"):
        return "Bolivia"
    if r.startswith("YV"):
        return "Venezuela"

    # Central America & Caribbean
    if r.startswith("HP"):
        return "Panama"
    if r.startswith("TI"):
        return "Costa Rica"
    if r.startswith("HR"):
        return "Honduras"
    if r.startswith("TG"):
        return "Guatemala"
    if r.startswith("YS"):
        return "El Salvador"
    if r.startswith("AN"):
        return "Nicaragua"
    if r.startswith("C6"):
        return "Bahamas"
    if r.startswith("VP"):
        return "Jamaica"
    if r.startswith("8P"):
        return "Barbados"
    if r.startswith("9Y"):
        return "Trinidad"
    if r.startswith("HI"):
        return "Dominican Rep"
    if r.startswith("PJ"):
        return "Curaçao"
    if r.startswith("P4"):
        return "Aruba"

    # Africa
    if r.startswith("ZS") or r.startswith("ZT") or r.startswith("ZU"):
        return "South Africa"
    if r.startswith("SU"):
        return "Egypt"
    if r.startswith("CN"):
        return "Morocco"
    if r.startswith("5N"):
        return "Nigeria"
    if r.startswith("5H"):
        return "Tanzania"
    if r.startswith("5Y"):
        return "Kenya"
    if r.startswith("ET"):
        return "Ethiopia"
    if r.startswith("7T"):
        return "Algeria"
    if r.startswith("TS"):
        return "Tunisia"

    # Offshore registries
    if r.startswith("VPB") or r.startswith("VQB"):
        return "Bermuda"
    if r.startswith("VPC"):
        return "Cayman Islands"
    if r.startswith("M") and len(r) >= 4:
        return "Isle of Man"
    if r.startswith("2"):
        return "Guernsey"
    if r.startswith("ZJ"):
        return "Jersey"
    if r.startswith("OY"):
        return "Denmark"
    if r.startswith("A5"):
        return "Bhutan"

    # Turkey / Israel
    if r.startswith("TC"):
        return "Turkey"
    if r.startswith("4X"):
        return "Israel"

    return "Intl"

def atomic_write_json(path: str, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
    os.replace(tmp, path)

def fetch_payload() -> dict:
    headers = {"User-Agent": f"samnet-radar-stats/{VERSION}"}
    urls = [u for u in (LAN_AIRCRAFT_URL, AIRCRAFT_URL) if u]
    last_err = None
    for idx, url in enumerate(urls):
        try:
            timeout = min(3, TIMEOUT_SEC) if idx == 0 and len(urls) > 1 else TIMEOUT_SEC
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
        except Exception as e:
            last_err = e
    raise last_err

def fetch_aircraft() -> tuple[list[dict], int, int]:
    payload = fetch_payload()
    now_ts = int(payload.get("now") or time.time())
    return payload.get("aircraft", []) or [], now_ts, int(payload.get("messages") or 0)

def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None

def _cols(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}

def _ensure_column(conn: sqlite3.Connection, table: str, col: str, ddl_fragment: str):
    if col not in _cols(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl_fragment}")

def init_db(conn: sqlite3.Connection):
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute("PRAGMA busy_timeout=5000;")

    conn.execute("""
    CREATE TABLE IF NOT EXISTS aircraft (
      reg        TEXT PRIMARY KEY,
      first_seen INTEGER NOT NULL,
      last_seen  INTEGER NOT NULL,
      seen_hours INTEGER NOT NULL DEFAULT 0, -- now means "seen buckets"
      last_type  TEXT,
      last_hex   TEXT,
      last_call  TEXT
    )
    """)

    conn.execute("""
    CREATE TABLE IF NOT EXISTS bucket_seen (
      bucket_ts INTEGER NOT NULL,
      reg       TEXT NOT NULL,
      PRIMARY KEY (bucket_ts, reg)
    )
    """)

    conn.execute("""
    CREATE TABLE IF NOT EXISTS daily_unique (
      day TEXT NOT NULL,
      reg TEXT NOT NULL,
      PRIMARY KEY (day, reg)
    )
    """)

    # IMPORTANT: keep hour_sightings column name (your DB already uses it)
    conn.execute("""
    CREATE TABLE IF NOT EXISTS daily_totals (
      day TEXT PRIMARY KEY,
      snapshots INTEGER NOT NULL DEFAULT 0,
      aircraft_in_snapshots INTEGER NOT NULL DEFAULT 0,
      hour_sightings INTEGER NOT NULL DEFAULT 0
    )
    """)

    # NEW: Hourly aircraft persistence table
    conn.execute("""
    CREATE TABLE IF NOT EXISTS hourly_aircraft (
      hour_ts INTEGER NOT NULL,
      reg TEXT NOT NULL,
      type TEXT,
      hex TEXT,
      PRIMARY KEY (hour_ts, reg)
    )
    """)

    # NEW: Aircraft origins - lifetime and daily aggregation
    conn.execute("""
    CREATE TABLE IF NOT EXISTS aircraft_origins (
      country TEXT PRIMARY KEY,
      lifetime_count INTEGER NOT NULL DEFAULT 0,
      daily_count INTEGER NOT NULL DEFAULT 0,
      daily_date TEXT
    )
    """)

    # NEW: Snapshot origins - per-snapshot country counts
    conn.execute("""
    CREATE TABLE IF NOT EXISTS snapshot_origins (
      snapshot_ts INTEGER NOT NULL,
      country TEXT NOT NULL,
      count INTEGER NOT NULL,
      PRIMARY KEY (snapshot_ts, country)
    )
    """)

    # NEW: Leaderboard history for rank tracking
    conn.execute("""
    CREATE TABLE IF NOT EXISTS leaderboard_history (
      snapshot_ts INTEGER NOT NULL,
      reg TEXT NOT NULL,
      rank INTEGER NOT NULL,
      seen_hours INTEGER NOT NULL,
      PRIMARY KEY (snapshot_ts, reg)
    )
    """)

    # NEW: Bucket-based callsign tracking (3-hour deduplication like aircraft)
    conn.execute("""
    CREATE TABLE IF NOT EXISTS bucket_callsigns (
      bucket_ts INTEGER NOT NULL,
      callsign TEXT NOT NULL,
      PRIMARY KEY (bucket_ts, callsign)
    )
    """)

    # NEW: Daily callsigns for efficient "today" queries
    conn.execute("""
    CREATE TABLE IF NOT EXISTS daily_callsigns (
      day TEXT NOT NULL,
      callsign TEXT NOT NULL,
      PRIMARY KEY (day, callsign)
    )
    """)

    # NEW: Bucket-based type tracking (3-hour deduplication)
    # Tracks unique aircraft per type per bucket
    conn.execute("""
    CREATE TABLE IF NOT EXISTS bucket_types (
      bucket_ts INTEGER NOT NULL,
      type TEXT NOT NULL,
      reg TEXT NOT NULL,
      PRIMARY KEY (bucket_ts, type, reg)
    )
    """)

    # migrations
    _ensure_column(conn, "aircraft", "seen_hours", "seen_hours INTEGER NOT NULL DEFAULT 0")
    _ensure_column(conn, "aircraft", "last_type",  "last_type TEXT")
    _ensure_column(conn, "aircraft", "last_hex",   "last_hex TEXT")
    _ensure_column(conn, "aircraft", "last_call",  "last_call TEXT")
    _ensure_column(conn, "aircraft", "last_flags", "last_flags INTEGER NOT NULL DEFAULT 0")
    _ensure_column(conn, "aircraft", "last_cat",   "last_cat TEXT")

    conn.execute("""
    CREATE TABLE IF NOT EXISTS special_sightings (
      day TEXT NOT NULL,
      hex TEXT NOT NULL,
      reason TEXT NOT NULL,
      seen_ts INTEGER NOT NULL,
      reg TEXT,
      type TEXT,
      callsign TEXT,
      alt_baro INTEGER,
      gs_kt REAL,
      PRIMARY KEY (day, hex, reason)
    )""")

    conn.execute("""
    CREATE TABLE IF NOT EXISTS coverage_sectors (
      sector INTEGER PRIMARY KEY,
      bearing_deg INTEGER NOT NULL,
      max_nm REAL NOT NULL DEFAULT 0,
      best_reg TEXT,
      best_alt INTEGER,
      updated_ts INTEGER NOT NULL DEFAULT 0
    )""")

    # if an older daily_totals exists without hour_sightings, add it
    if "hour_sightings" not in _cols(conn, "daily_totals"):
        _ensure_column(conn, "daily_totals", "hour_sightings", "hour_sightings INTEGER NOT NULL DEFAULT 0")

    # migrate legacy hourly_seen -> bucket_seen (safe no-op)
    if _table_exists(conn, "hourly_seen"):
        conn.execute("INSERT OR IGNORE INTO bucket_seen(bucket_ts, reg) SELECT hour_ts, reg FROM hourly_seen")

    conn.execute("CREATE INDEX IF NOT EXISTS idx_aircraft_last_seen ON aircraft(last_seen)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_bucket_seen_ts ON bucket_seen(bucket_ts)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_daily_unique_day ON daily_unique(day)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_hourly_aircraft_ts ON hourly_aircraft(hour_ts)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_snapshot_origins_ts ON snapshot_origins(snapshot_ts)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_leaderboard_history_ts ON leaderboard_history(snapshot_ts)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_bucket_callsigns_ts ON bucket_callsigns(bucket_ts)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_daily_callsigns_day ON daily_callsigns(day)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_bucket_types_ts ON bucket_types(bucket_ts)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_aircraft_hex ON aircraft(last_hex)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_aircraft_type ON aircraft(last_type)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_special_seen ON special_sightings(seen_ts DESC)")
    conn.commit()
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")

def prune_old(conn: sqlite3.Connection, now_ts: int):
    # Permanent archival mode (KEEP_DAYS <= 0): never delete aircraft, daily_unique,
    # daily_totals, bucket_seen, bucket_callsigns, daily_callsigns, bucket_types,
    # special_sightings, or coverage_sectors.
    if KEEP_DAYS > 0:
        cutoff_dt = dt_local(now_ts) - timedelta(days=KEEP_DAYS)
        cutoff_day = cutoff_dt.date().isoformat()
        cutoff_bucket_ts = bucket_start_ts_local(int(cutoff_dt.timestamp()))
        conn.execute("DELETE FROM daily_unique WHERE day < ?", (cutoff_day,))
        conn.execute("DELETE FROM daily_totals WHERE day < ?", (cutoff_day,))
        conn.execute("DELETE FROM bucket_seen  WHERE bucket_ts < ?", (cutoff_bucket_ts,))
        conn.execute("DELETE FROM bucket_callsigns WHERE bucket_ts < ?", (cutoff_bucket_ts,))
        conn.execute("DELETE FROM daily_callsigns WHERE day < ?", (cutoff_day,))
        conn.execute("DELETE FROM bucket_types WHERE bucket_ts < ?", (cutoff_bucket_ts,))
        sp_cutoff = (dt_local(now_ts) - timedelta(days=KEEP_DAYS)).date().isoformat()
        conn.execute("DELETE FROM special_sightings WHERE day < ?", (sp_cutoff,))

    # High-churn ephemeral buffers only (30d hourly bank resolution, 2d snapshot-only cache, 24h rank deltas)
    hourly_keep = now_ts - (30 * 86400)
    snap_keep = now_ts - (2 * 86400)
    lb_cutoff = now_ts - (LEADERBOARD_HISTORY_HOURS * 3600)
    conn.execute("DELETE FROM hourly_aircraft WHERE hour_ts < ?", (hourly_keep,))
    conn.execute("DELETE FROM snapshot_origins WHERE snapshot_ts < ?", (snap_keep,))
    conn.execute("DELETE FROM leaderboard_history WHERE snapshot_ts < ?", (lb_cutoff,))
    conn.commit()

def drop_future_days(conn: sqlite3.Connection, now_ts: int):
    """Remove bad rows created by old UTC-day logic (e.g., 'tomorrow' local)."""
    today = day_str_local(now_ts)
    conn.execute("DELETE FROM daily_unique WHERE day > ?", (today,))
    conn.execute("DELETE FROM daily_totals WHERE day > ?", (today,))
    conn.commit()

def rebuild_from_bucket_seen(conn: sqlite3.Connection, now_ts: int):
    """
    Rebuild daily_unique + daily_totals (hour_sightings only) from bucket_seen by converting
    bucket_ts -> local day string (TZ_NAME). This fixes the "tomorrow" day issue.

    Also re-sync aircraft.seen_hours to actual bucket_seen counts.
    """
    print("REBUILD: rebuilding daily aggregates from bucket_seen (Chicago time)...")
    conn.execute("BEGIN;")
    conn.execute("DELETE FROM daily_unique;")
    conn.execute("DELETE FROM daily_totals;")
    conn.commit()

    # Stream bucket_seen rows in chunks to avoid RAM blowups
    cur = conn.execute("SELECT bucket_ts, reg FROM bucket_seen ORDER BY bucket_ts ASC")
    batch_du = []
    batch_dt = []
    batch_size = 5000

    def flush():
        nonlocal batch_du, batch_dt
        if batch_du:
            conn.executemany("INSERT OR IGNORE INTO daily_unique(day, reg) VALUES (?, ?)", batch_du)
            batch_du = []
        if batch_dt:
            # increment hour_sightings per day
            conn.executemany("""
              INSERT INTO daily_totals(day, snapshots, aircraft_in_snapshots, hour_sightings)
              VALUES (?, 0, 0, 1)
              ON CONFLICT(day) DO UPDATE SET hour_sightings = hour_sightings + 1
            """, batch_dt)
            batch_dt = []

    while True:
        rows = cur.fetchmany(batch_size)
        if not rows:
            break
        for bucket_ts, reg in rows:
            day = day_str_local(int(bucket_ts))
            batch_du.append((day, reg))
            batch_dt.append((day,))
        conn.execute("BEGIN;")
        flush()
        conn.commit()

    # Re-sync seen_hours counts using a temp table (fast)
    conn.execute("BEGIN;")
    conn.execute("DROP TABLE IF EXISTS reg_counts;")
    conn.execute("CREATE TEMP TABLE reg_counts (reg TEXT PRIMARY KEY, c INTEGER NOT NULL);")
    conn.execute("INSERT INTO reg_counts(reg, c) SELECT reg, COUNT(*) FROM bucket_seen GROUP BY reg;")
    conn.execute("""
      UPDATE aircraft
      SET seen_hours = COALESCE((SELECT c FROM reg_counts WHERE reg=aircraft.reg), 0)
    """)
    conn.commit()

    prune_old(conn, now_ts)
    drop_future_days(conn, now_ts)
    print("REBUILD: done.")

def update_origins(conn: sqlite3.Connection, now_ts: int, aircraft_list: list[dict], day: str):
    """
    Update aircraft origins tables with current snapshot data.
    - Snapshot: count aircraft in current snapshot by country
    - Lifetime/Daily are computed at output time from aircraft/daily_unique tables
    """
    # Calculate country counts for current snapshot only
    snapshot_countries = {}
    seen_regs = set()  # Dedupe within snapshot
    for ac in aircraft_list:
        reg = get_reg(ac)
        if not reg or reg in seen_regs:
            continue
        seen_regs.add(reg)
        country = get_country(reg)
        snapshot_countries[country] = snapshot_countries.get(country, 0) + 1
    
    # Store snapshot origins (unique per snapshot)
    for country, count in snapshot_countries.items():
        conn.execute("""
          INSERT INTO snapshot_origins(snapshot_ts, country, count)
          VALUES (?, ?, ?)
          ON CONFLICT(snapshot_ts, country) DO UPDATE SET count = excluded.count
        """, (now_ts, country, count))

def get_previous_ranks(conn: sqlite3.Connection, now_ts: int) -> dict:
    """Get previous ranks from the most recent leaderboard history snapshot."""
    # Find the most recent snapshot before this one
    row = conn.execute("""
      SELECT snapshot_ts FROM leaderboard_history 
      WHERE snapshot_ts < ? 
      ORDER BY snapshot_ts DESC LIMIT 1
    """, (now_ts,)).fetchone()
    
    if not row:
        return {}
    
    prev_ts = row[0]
    rows = conn.execute("""
      SELECT reg, rank FROM leaderboard_history WHERE snapshot_ts = ?
    """, (prev_ts,)).fetchall()
    
    return {reg: rank for reg, rank in rows}

def save_leaderboard_history(conn: sqlite3.Connection, now_ts: int, leaderboard: list[tuple]):
    """Save current leaderboard ranks to history."""
    for i, row in enumerate(leaderboard[:100]):  # Top 100
        reg = row[0]
        seen_hours = int(row[6] or 0)
        rank = i + 1
        conn.execute("""
          INSERT OR REPLACE INTO leaderboard_history(snapshot_ts, reg, rank, seen_hours)
          VALUES (?, ?, ?, ?)
        """, (now_ts, reg, rank, seen_hours))

def generate_outputs(conn: sqlite3.Connection, now_ts: int, stats: dict):
    today = day_str_local(now_ts)
    today_start, today_end = day_bounds_ts_local(now_ts)

    unique_today = conn.execute("SELECT COUNT(*) FROM daily_unique WHERE day=?", (today,)).fetchone()[0]
    unique_lifetime = conn.execute("SELECT COUNT(*) FROM aircraft").fetchone()[0]

    # daily rows (latest 365 days in ascending order for chart)
    daily_rows = conn.execute("""
      SELECT day, unique_aircraft, hour_sightings, snapshots
      FROM (
        SELECT dt.day,
               (SELECT COUNT(*) FROM daily_unique du WHERE du.day = dt.day) AS unique_aircraft,
               dt.hour_sightings,
               dt.snapshots
        FROM daily_totals dt
        ORDER BY dt.day DESC
        LIMIT 3650
      )
      ORDER BY day ASC
    """).fetchall()

    daily_out = []
    for day, unique_aircraft, bucket_sightings, snapshots in daily_rows:
        # Use noon UTC as stable timestamp for JS charts (avoids date shift)
        y, m, d = (int(x) for x in day.split("-"))
        day_ts_noon_utc = int(datetime(y, m, d, 12, 0, 0, tzinfo=UTC).timestamp())
        daily_out.append({
            "day": day,
            "date": day,
            "day_ts": day_ts_noon_utc,
            # UI-friendly + legacy keys
            "unique_aircraft": int(unique_aircraft or 0),
            "unique": int(unique_aircraft or 0),
            "count": int(unique_aircraft or 0),   # some UIs use count
            "sightings": int(bucket_sightings or 0),
            "snapshots": int(snapshots or 0),
        })

    # Get previous ranks for delta calculation
    prev_ranks = get_previous_ranks(conn, now_ts)

    # leaderboard (top 500 for extended directory; UIs may slice)
    leaderboard = conn.execute("""
      SELECT reg, COALESCE(last_type,''), COALESCE(last_hex,''), COALESCE(last_call,''),
             first_seen, last_seen, seen_hours
      FROM aircraft
      ORDER BY seen_hours DESC, last_seen DESC
      LIMIT 500
    """).fetchall()

    # Save current ranks to history
    save_leaderboard_history(conn, now_ts, leaderboard)

    lb_out = []
    for i, (reg, typ, hx, call, first_seen, last_seen, seen_buckets) in enumerate(leaderboard):
        seen_buckets = int(seen_buckets or 0)
        current_rank = i + 1
        prev_rank = prev_ranks.get(reg)
        
        # Calculate rank delta
        if prev_rank is None:
            rank_delta = None  # NEW entry
            is_new = True
        else:
            rank_delta = prev_rank - current_rank  # Positive = moved up
            is_new = False
        
        lb_out.append({
            "reg": reg,
            "type": typ,
            "hex": hx,
            "callsign_note": call,
            "first_seen": iso_local(int(first_seen)),
            "last_seen":  iso_local(int(last_seen)),
            # legacy/UI compatibility
            "seen_hours": seen_buckets,
            "seen_buckets": seen_buckets,
            "seen_count": seen_buckets,
            "bucket_hours": BUCKET_HOURS,
            # NEW: rank tracking
            "rank": current_rank,
            "prev_rank": prev_rank,
            "rank_delta": rank_delta,
            "is_new": is_new,
        })

    # ============ TYPES DATA (Bucket-based with fallback) ============
    # Using bucket_types for proper 3-hour deduplication
    # Each entry in bucket_types is (bucket_ts, type, reg) - unique aircraft per type per bucket
    today_start, today_end = day_bounds_ts_local(now_ts)
    
    # Check if bucket_types has any data
    bucket_types_count = conn.execute("SELECT COUNT(*) FROM bucket_types").fetchone()[0]
    
    if bucket_types_count > 0:
        # NEW: Use bucket_types table for proper bucket-based counting
        types_lifetime_rows = conn.execute("""
          SELECT type, COUNT(*) as sighting_count 
          FROM bucket_types 
          GROUP BY type 
          ORDER BY sighting_count DESC 
          LIMIT 80
        """).fetchall()
        
        types_lifetime = [{"type": t, "count": int(c or 0), "total": int(c or 0)} for (t, c) in types_lifetime_rows]
        
        types_today_rows = conn.execute("""
          SELECT type, COUNT(*) as sighting_count 
          FROM bucket_types 
          WHERE bucket_ts >= ? AND bucket_ts < ?
          GROUP BY type 
          ORDER BY sighting_count DESC 
          LIMIT 80
        """, (today_start, today_end)).fetchall()
        
        types_today = [{"type": t, "count": int(c or 0), "total": int(c or 0)} for (t, c) in types_today_rows]
    else:
        # FALLBACK: Use old aircraft.seen_hours based counting when bucket_types is empty
        types_lifetime_rows = conn.execute("""
          SELECT COALESCE(last_type,'UNKNOWN') AS type, SUM(seen_hours) AS total
          FROM aircraft
          GROUP BY type
          ORDER BY total DESC
          LIMIT 80
        """).fetchall()
        types_lifetime = [{"type": t, "count": int(total or 0), "total": int(total or 0)} for (t, total) in types_lifetime_rows]
        
        # Today: count from daily_unique joined with aircraft types
        types_today_rows = conn.execute("""
          SELECT COALESCE(a.last_type,'UNKNOWN') AS type, COUNT(*) AS cnt
          FROM daily_unique du
          JOIN aircraft a ON du.reg = a.reg
          WHERE du.day = ?
          GROUP BY type
          ORDER BY cnt DESC
          LIMIT 80
        """, (today,)).fetchall()
        types_today = [{"type": t, "count": int(c or 0), "total": int(c or 0)} for (t, c) in types_today_rows]
    
    # Combined output with both views
    types_out = {
        "lifetime": types_lifetime,
        "today": types_today,
        "generated_at": iso_local(now_ts),
        "today_date": today
    }
    
    # Legacy compatibility - keep simple array format
    types_array = types_lifetime
    types_map = {t["type"]: t["count"] for t in types_lifetime}

    # new today (local)
    newest_today = conn.execute("""
      SELECT reg, COALESCE(last_type,''), COALESCE(last_hex,''), COALESCE(last_call,''),
             first_seen, last_seen, seen_hours
      FROM aircraft
      WHERE first_seen >= ? AND first_seen < ?
      ORDER BY first_seen DESC
      LIMIT 50
    """, (today_start, today_end)).fetchall()

    new_out = []
    for reg, typ, hx, call, first_seen, last_seen, seen_buckets in newest_today:
        seen_buckets = int(seen_buckets or 0)
        new_out.append({
            "reg": reg,
            "type": typ,
            "hex": hx,
            "callsign_note": call,
            "first_seen": iso_local(int(first_seen)),
            "last_seen":  iso_local(int(last_seen)),
            "seen_hours": seen_buckets,
            "seen_buckets": seen_buckets,
            "seen_count": seen_buckets,
            "bucket_hours": BUCKET_HOURS,
        })

    # top100 table (same schema as leaderboard, but explicitly top100.json)
    top_out = lb_out[:100]

    # ============ ORIGINS DATA ============
    # Lifetime: count unique registrations from aircraft table by country
    lifetime_regs = conn.execute("SELECT reg FROM aircraft").fetchall()
    lifetime_countries = {}
    for (reg,) in lifetime_regs:
        country = get_country(reg)
        lifetime_countries[country] = lifetime_countries.get(country, 0) + 1
    
    lifetime_total = sum(lifetime_countries.values()) or 1
    lifetime_sorted = sorted(lifetime_countries.items(), key=lambda x: x[1], reverse=True)
    lifetime_out = [
        {"country": country, "count": count, "pct": round(count / lifetime_total * 100, 1)}
        for country, count in lifetime_sorted
    ]
    
    # Daily: count unique registrations from daily_unique for today (Central time)
    daily_regs = conn.execute(
        "SELECT reg FROM daily_unique WHERE day = ?", (today,)
    ).fetchall()
    daily_countries = {}
    for (reg,) in daily_regs:
        country = get_country(reg)
        daily_countries[country] = daily_countries.get(country, 0) + 1
    
    daily_total = sum(daily_countries.values()) or 1
    daily_sorted = sorted(daily_countries.items(), key=lambda x: x[1], reverse=True)
    daily_origins_out = [
        {"country": country, "count": count, "pct": round(count / daily_total * 100, 1)}
        for country, count in daily_sorted
    ]
    
    # Snapshot: unique aircraft in current snapshot by country
    snapshot_origins = conn.execute("""
      SELECT country, count FROM snapshot_origins
      WHERE snapshot_ts = ?
      ORDER BY count DESC
    """, (now_ts,)).fetchall()
    
    snapshot_total = sum(c for _, c in snapshot_origins) or 1
    snapshot_out = [
        {"country": country, "count": count, "pct": round(count / snapshot_total * 100, 1)}
        for country, count in snapshot_origins
    ]
    
    origins_out = {
        "lifetime": lifetime_out,
        "daily": daily_origins_out,
        "snapshot": snapshot_out,
        "generated_at": iso_local(now_ts),
        "today": today,
        "lifetime_unique": lifetime_total,
        "daily_unique": daily_total,
        "snapshot_unique": snapshot_total
    }

    # ============ CALLSIGN LEADERS DATA ============
    # Using bucket-based callsign tracking for proper 3-hour deduplication
    # - Lifetime: Count of 3-hour buckets each callsign has been seen in (all time)
    # - Today: Count of 3-hour buckets each callsign has been seen in (today only)
    # This ensures lifetime >= today always
    
    # Get today's bucket boundaries
    today_start, today_end = day_bounds_ts_local(now_ts)
    
    # LIFETIME: Count buckets per callsign from bucket_callsigns table
    lifetime_rows = conn.execute("""
        SELECT callsign, COUNT(*) as bucket_count 
        FROM bucket_callsigns 
        GROUP BY callsign 
        ORDER BY bucket_count DESC 
        LIMIT 50
    """).fetchall()
    
    # Build O(1) callsign -> primary_type lookup from a single scan (replaces 100 LIKE scans)
    callsign_type_map = {}
    for lc, lt in conn.execute("""
        SELECT last_call, last_type FROM aircraft
        WHERE last_call IS NOT NULL AND last_call != ''
          AND last_type IS NOT NULL AND last_type != ''
        ORDER BY seen_hours DESC
    """):
        for token in lc.upper().split():
            if token not in callsign_type_map:
                callsign_type_map[token] = lt

    callsign_leaders_lifetime = [
        {"callsign": cs, "count": int(cnt), "primary_type": callsign_type_map.get(cs.upper(), "UNK")}
        for cs, cnt in lifetime_rows
    ]

    # TODAY: Count buckets per callsign from bucket_callsigns for today only
    today_rows = conn.execute("""
        SELECT callsign, COUNT(*) as bucket_count 
        FROM bucket_callsigns 
        WHERE bucket_ts >= ? AND bucket_ts < ?
        GROUP BY callsign 
        ORDER BY bucket_count DESC 
        LIMIT 50
    """, (today_start, today_end)).fetchall()

    callsign_leaders_today = [
        {"callsign": cs, "count": int(cnt), "primary_type": callsign_type_map.get(cs.upper(), "UNK")}
        for cs, cnt in today_rows
    ]
    
    callsign_leaders_out = {
        "lifetime": callsign_leaders_lifetime,
        "today": callsign_leaders_today,
        "generated_at": iso_local(now_ts),
        "today_date": today
    }
    
    # ============ TOP AIRLINES DATA (Aggregated by ICAO prefix) ============
    # Aggregate callsigns by their 3-letter ICAO airline prefix (e.g., AAL, UAL, SWA)
    # This counts ALL flights per airline, not just top 50 individual callsigns
    
    # LIFETIME: Count total bucket appearances per airline prefix
    airlines_lifetime_rows = conn.execute("""
        SELECT UPPER(SUBSTR(callsign, 1, 3)) as airline_prefix, 
               COUNT(*) as total_flights,
               COUNT(DISTINCT callsign) as unique_callsigns
        FROM bucket_callsigns 
        WHERE callsign GLOB '[A-Za-z][A-Za-z][A-Za-z]*'
        GROUP BY airline_prefix 
        ORDER BY total_flights DESC 
        LIMIT 100
    """).fetchall()
    
    airlines_lifetime = []
    for prefix, total_flights, unique_callsigns in airlines_lifetime_rows:
        airlines_lifetime.append({
            "prefix": prefix,
            "count": int(total_flights),
            "unique_callsigns": int(unique_callsigns)
        })
    
    # TODAY: Count total bucket appearances per airline prefix for today
    airlines_today_rows = conn.execute("""
        SELECT UPPER(SUBSTR(callsign, 1, 3)) as airline_prefix, 
               COUNT(*) as total_flights,
               COUNT(DISTINCT callsign) as unique_callsigns
        FROM bucket_callsigns 
        WHERE bucket_ts >= ? AND bucket_ts < ?
          AND callsign GLOB '[A-Za-z][A-Za-z][A-Za-z]*'
        GROUP BY airline_prefix 
        ORDER BY total_flights DESC 
        LIMIT 100
    """, (today_start, today_end)).fetchall()
    
    airlines_today = []
    for prefix, total_flights, unique_callsigns in airlines_today_rows:
        airlines_today.append({
            "prefix": prefix,
            "count": int(total_flights),
            "unique_callsigns": int(unique_callsigns)
        })
    
    airlines_out = {
        "lifetime": airlines_lifetime,
        "today": airlines_today,
        "generated_at": iso_local(now_ts),
        "today_date": today
    }

    # ============ HOURLY ACTIVITY DATA (24 hours) ============
    # Get counts of unique aircraft per hour for the past 24 hours
    current_hour_ts = hour_start_ts_local(now_ts)
    hourly_data = []
    
    for i in range(24):
        # Go back i hours from current hour
        hour_ts = current_hour_ts - (i * 3600)
        count = conn.execute(
            "SELECT COUNT(*) FROM hourly_aircraft WHERE hour_ts = ?", 
            (hour_ts,)
        ).fetchone()[0]
        
        hour_dt = dt_local(hour_ts)
        hourly_data.append({
            "hour_ts": hour_ts,
            "hour": hour_dt.hour,
            "hour_label": hour_dt.strftime("%I %p").lstrip("0"),  # e.g., "3 PM"
            "date": hour_dt.strftime("%Y-%m-%d"),
            "datetime": iso_local(hour_ts),
            "count": int(count or 0)
        })
    
    # Reverse to have oldest first (chronological order)
    hourly_data.reverse()
    
    # ============ DAILY/WEEKLY/MONTHLY/QUARTERLY ACTIVITY DATA ============
    # Get unique aircraft counts from daily_unique for different time windows
    
    # Weekly: last 7 days
    weekly_data = []
    for i in range(7):
        day_offset = dt_local(now_ts) - timedelta(days=i)
        day_str = day_offset.date().isoformat()
        count = conn.execute(
            "SELECT COUNT(*) FROM daily_unique WHERE day = ?",
            (day_str,)
        ).fetchone()[0]
        weekly_data.append({
            "date": day_str,
            "day_label": day_offset.strftime("%a"),  # e.g., "Mon"
            "count": int(count or 0)
        })
    weekly_data.reverse()
    
    # Monthly: last 30 days
    monthly_data = []
    for i in range(30):
        day_offset = dt_local(now_ts) - timedelta(days=i)
        day_str = day_offset.date().isoformat()
        count = conn.execute(
            "SELECT COUNT(*) FROM daily_unique WHERE day = ?",
            (day_str,)
        ).fetchone()[0]
        monthly_data.append({
            "date": day_str,
            "day_label": day_offset.strftime("%m/%d"),  # e.g., "12/15"
            "count": int(count or 0)
        })
    monthly_data.reverse()
    
    # Quarterly: last 90 days
    quarterly_data = []
    for i in range(90):
        day_offset = dt_local(now_ts) - timedelta(days=i)
        day_str = day_offset.date().isoformat()
        count = conn.execute(
            "SELECT COUNT(*) FROM daily_unique WHERE day = ?",
            (day_str,)
        ).fetchone()[0]
        quarterly_data.append({
            "date": day_str,
            "day_label": day_offset.strftime("%m/%d"),  # e.g., "12/15"
            "count": int(count or 0)
        })
    quarterly_data.reverse()
    
    activity_out = {
        "hourly": hourly_data,
        "weekly": weekly_data,
        "monthly": monthly_data,
        "quarterly": quarterly_data,
        "generated_at": iso_local(now_ts),
        "current_hour": current_hour_ts,
        "timezone": TZ_NAME
    }

    # Get today's snapshots count
    today_snapshots = conn.execute(
        "SELECT snapshots FROM daily_totals WHERE day = ?", (today,)
    ).fetchone()
    snapshots_today = int(today_snapshots[0]) if today_snapshots else 0

    meta_out = {
        "version": VERSION,
        "generated_at": iso_local(now_ts),
        "timezone": TZ_NAME,
        "bucket_hours": BUCKET_HOURS,
        "today": today,
        "unique_today": int(unique_today),
        "unique_lifetime": int(unique_lifetime),
        "snapshots_today": snapshots_today,
        "keep_days": KEEP_DAYS if KEEP_DAYS > 0 else "forever",
        "counting": f"once_per_{BUCKET_HOURS}_hours_per_tail ({TZ_NAME} buckets)",
        "source_url": AIRCRAFT_URL,
        "feed_now_epoch": int(stats.get("feed_now_epoch", now_ts)),
        "feed_messages": int(stats.get("feed_messages", 0)),
        "snapshot_aircraft": int(stats.get("snapshot_aircraft", 0)),
        "processed": int(stats.get("processed", 0)),
        "new_bucket_sightings": int(stats.get("new_bucket_sightings", 0)),
        "skipped_no_reg": int(stats.get("skipped_no_reg", 0)),
    }

    # ============ FULL AIRCRAFT DATABASE EXPORT (hourly throttle to save SSD I/O) ============
    db_json_path = os.path.join(OUT_DIR, "aircraft_database.json")
    should_write_db_json = (not os.path.exists(db_json_path)) or (time.time() - os.path.getmtime(db_json_path) >= 3600)
    aircraft_db_out = None
    if should_write_db_json:
        all_aircraft = conn.execute("""
          SELECT reg, COALESCE(last_type,'') as type, COALESCE(last_hex,'') as hex, 
                 COALESCE(last_call,'') as callsign, first_seen, last_seen, seen_hours
          FROM aircraft
          ORDER BY seen_hours DESC, last_seen DESC
        """).fetchall()
        aircraft_db_out = {
            "generated_at": iso_local(now_ts),
            "total_count": len(all_aircraft),
            "aircraft": [
                {
                    "reg": reg,
                    "type": typ,
                    "hex": hx,
                    "callsign": call,
                    "country": get_country(reg),
                    "first_seen": iso_local(int(first_seen)),
                    "last_seen": iso_local(int(last_seen)),
                    "sightings": int(seen_buckets or 0),
                    "bucket_hours": BUCKET_HOURS,
                }
                for reg, typ, hx, call, first_seen, last_seen, seen_buckets in all_aircraft
            ],
        }

    atomic_write_json(os.path.join(OUT_DIR, "daily.json"), daily_out)
    atomic_write_json(os.path.join(OUT_DIR, "leaderboard.json"), lb_out[:20])   # keep smaller for UI load
    atomic_write_json(os.path.join(OUT_DIR, "top500.json"), lb_out[:500])       # Extended directory (500 results)
    atomic_write_json(os.path.join(OUT_DIR, "top100.json"), top_out)            # Legacy compatibility
    atomic_write_json(os.path.join(OUT_DIR, "types.json"), types_out)           # New format with lifetime/today
    atomic_write_json(os.path.join(OUT_DIR, "types_map.json"), types_map)       # optional compatibility
    atomic_write_json(os.path.join(OUT_DIR, "new.json"), new_out)
    atomic_write_json(os.path.join(OUT_DIR, "meta.json"), meta_out)
    atomic_write_json(os.path.join(OUT_DIR, "origins.json"), origins_out)
    atomic_write_json(os.path.join(OUT_DIR, "callsigns.json"), callsign_leaders_out)
    atomic_write_json(os.path.join(OUT_DIR, "activity.json"), activity_out)     # Combined activity data
    atomic_write_json(os.path.join(OUT_DIR, "airlines.json"), airlines_out)     # Top airlines by ICAO prefix
    if aircraft_db_out is not None:
        atomic_write_json(db_json_path, aircraft_db_out)

    # ============ DFW INSIGHTS (Hall of Fame, Loyalty, Banks, Military/Rare, Polar RF Coverage) ============
    insights_path = os.path.join(OUT_DIR, "insights.json")
    should_write_insights = (not os.path.exists(insights_path)) or (time.time() - os.path.getmtime(insights_path) >= 120)
    if should_write_insights:
        # Hall of Fame & Day-of-Week from daily_out (filtering >= 1200 snapshots for fair full-day DoW averages)
        best_unique = max(daily_out, key=lambda x: x["unique_aircraft"], default=None)
        best_sight = max(daily_out, key=lambda x: x["sightings"], default=None)
        full_days = [x for x in daily_out if x["snapshots"] >= 1200]
        quiet_full = min(full_days, key=lambda x: x["unique_aircraft"], default=None)
        dow_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        dow_buckets = {i: [] for i in range(7)}
        for drow in full_days:
            dt_obj = datetime.strptime(drow["day"], "%Y-%m-%d")
            dow_buckets[dt_obj.weekday()].append(drow["unique_aircraft"])
        day_of_week = [
            {
                "dow": dow_names[i],
                "avg_unique": round(sum(dow_buckets[i]) / len(dow_buckets[i])) if dow_buckets[i] else 0,
                "days_sampled": len(dow_buckets[i]),
            }
            for i in range(7)
        ]

        month_buckets = {}
        for drow in full_days:
            mo = drow["day"][:7]
            month_buckets.setdefault(mo, []).append(drow["unique_aircraft"])
        monthly_trends = [
            {
                "month": mo,
                "avg_unique": round(sum(vals) / len(vals)),
                "max_unique": max(vals),
                "days_sampled": len(vals),
            }
            for mo, vals in sorted(month_buckets.items())
        ]

        # Hour-of-Day average (complete hours across hourly_aircraft, excluding current partial hour)
        cur_hr_start = hour_start_ts_local(now_ts)
        hr_rows = conn.execute(
            "SELECT hour_ts, COUNT(*) FROM hourly_aircraft WHERE hour_ts < ? GROUP BY hour_ts",
            (cur_hr_start,),
        ).fetchall()
        hr_buckets = {h: [] for h in range(24)}
        for hts, cnt in hr_rows:
            hr_buckets[dt_local(int(hts)).hour].append(int(cnt))
        hour_of_day = [
            {
                "hour": h,
                "label": datetime(2026, 1, 1, h, 0).strftime("%I %p").lstrip("0"),
                "avg_unique": round(sum(hr_buckets[h]) / len(hr_buckets[h])) if hr_buckets[h] else 0,
                "hours_sampled": len(hr_buckets[h]),
            }
            for h in range(24)
        ]
        peak_hr = max(hour_of_day, key=lambda x: x["avg_unique"], default=None)

        # Fleet loyalty breakdown (exact sum == aircraft COUNT(*))
        loy = conn.execute("""
          SELECT
            SUM(CASE WHEN seen_hours <= 1 THEN 1 ELSE 0 END),
            SUM(CASE WHEN seen_hours BETWEEN 2 AND 10 THEN 1 ELSE 0 END),
            SUM(CASE WHEN seen_hours BETWEEN 11 AND 50 THEN 1 ELSE 0 END),
            SUM(CASE WHEN seen_hours > 50 THEN 1 ELSE 0 END)
          FROM aircraft
        """).fetchone()
        loyalty = {
            "one_time": int(loy[0] or 0),
            "occasional": int(loy[1] or 0),
            "regular": int(loy[2] or 0),
            "frequent_locals": int(loy[3] or 0),
        }

        # Special sightings (Military, Heavy A5, Emergency squawks)
        sp_rows = conn.execute("""
          SELECT day, seen_ts, COALESCE(reg,''), hex, COALESCE(type,''), COALESCE(callsign,''), reason, alt_baro, gs_kt
          FROM special_sightings
          ORDER BY seen_ts DESC
          LIMIT 50
        """).fetchall()
        special_log = [
            {
                "day": r[0],
                "seen_at": iso_local(int(r[1])),
                "reg": r[2],
                "hex": r[3],
                "type": r[4],
                "callsign": r[5],
                "reason": r[6],
                "alt_baro": r[7],
                "gs_kt": r[8],
            }
            for r in sp_rows
        ]

        # Polar 24-sector max reception range (nm)
        sec_map = {
            int(s): {"sector": int(s), "bearing_deg": int(b), "max_nm": round(float(m), 1), "best_reg": br or "", "best_alt": ba}
            for s, b, m, br, ba in conn.execute("SELECT sector, bearing_deg, max_nm, best_reg, best_alt FROM coverage_sectors").fetchall()
        }
        coverage_polar = [
            sec_map.get(i, {"sector": i, "bearing_deg": i * 15, "max_nm": 0.0, "best_reg": "", "best_alt": None})
            for i in range(24)
        ]

        all_totals = conn.execute("SELECT MIN(day), COUNT(*), COALESCE(SUM(snapshots),0) FROM daily_totals").fetchone()
        insights_out = {
            "generated_at": iso_local(now_ts),
            "timezone": TZ_NAME,
            "hall_of_fame": {
                "tracking_since": all_totals[0],
                "days_logged": int(all_totals[1] or 0),
                "total_snapshots": int(all_totals[2] or 0),
                "total_aircraft": int(unique_lifetime),
                "busiest_day": {"day": best_unique["day"], "unique_aircraft": best_unique["unique_aircraft"], "sightings": best_unique["sightings"]} if best_unique else None,
                "most_sightings_day": {"day": best_sight["day"], "sightings": best_sight["sightings"], "unique_aircraft": best_sight["unique_aircraft"]} if best_sight else None,
                "quietest_full_day": {"day": quiet_full["day"], "unique_aircraft": quiet_full["unique_aircraft"]} if quiet_full else None,
                "peak_hour_ct": peak_hr,
            },
            "fleet_loyalty": loyalty,
            "day_of_week": day_of_week,
            "monthly_trends": monthly_trends,
            "hour_of_day": hour_of_day,
            "special_sightings": special_log,
            "coverage_polar": coverage_polar,
            "rare_vault": [
                {"type": tp, "label": lbl, "unique_tails": int(cnt)}
                for tp, lbl in [
                    ("T38", "T-38 Talon"), ("C17", "C-17 Globemaster"), ("K35R", "KC-135 Tanker"),
                    ("B744", "Boeing 747-400"), ("B748", "Boeing 747-8"), ("C130", "C-130 Hercules"),
                    ("A35K", "Airbus A350-1000"), ("A388", "Airbus A380"), ("C5M", "C-5M Super Galaxy"),
                    ("V22", "V-22 Osprey"), ("F16", "F-16 Falcon"), ("B52", "B-52 Stratofortress"),
                ]
                for (cnt,) in [conn.execute("SELECT COUNT(*) FROM aircraft WHERE last_type=?", (tp,)).fetchone()]
                if cnt > 0
            ],
        }
        atomic_write_json(insights_path, insights_out)

def run_once():
    aircraft_list, feed_now, feed_messages = fetch_aircraft()
    now_ts = int(feed_now or time.time())
    day = day_str_local(now_ts)
    bucket_ts = bucket_start_ts_local(now_ts)
    hour_ts = hour_start_ts_local(now_ts)

    conn = sqlite3.connect(DB_PATH, timeout=SQLITE_TIMEOUT)
    conn.execute("PRAGMA busy_timeout=15000;")
    try:
        init_db(conn)

        if DO_REBUILD:
            rebuild_from_bucket_seen(conn, now_ts)

        conn.execute("BEGIN;")
        conn.execute("""
          INSERT INTO daily_totals(day, snapshots, aircraft_in_snapshots, hour_sightings)
          VALUES (?, 1, ?, 0)
          ON CONFLICT(day) DO UPDATE SET
            snapshots = snapshots + 1,
            aircraft_in_snapshots = aircraft_in_snapshots + excluded.aircraft_in_snapshots
        """, (day, int(len(aircraft_list))))

        processed = 0
        skipped_no_reg = 0
        unique_added_today = 0
        new_bucket_sightings = 0

        # Load current sector maxima once to avoid 90 SQL reads per snapshot
        sec_best = {
            int(s): float(m)
            for s, m in conn.execute("SELECT sector, max_nm FROM coverage_sectors").fetchall()
        }

        for ac in aircraft_list:
            hx   = get_hex(ac)
            typ  = get_type(ac)
            call = get_callsign(ac)
            lat, lon = ac.get("lat"), ac.get("lon")
            alt_raw = ac.get("alt_baro")
            alt_num = int(alt_raw) if isinstance(alt_raw, (int, float)) else None
            gs_raw = ac.get("gs")
            gs_num = round(float(gs_raw), 1) if isinstance(gs_raw, (int, float)) else None

            reg = get_reg(ac)
            if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
                dist_nm, brg = haversine_nm_bearing(DFW_LAT, DFW_LON, float(lat), float(lon))
                if 0.5 <= dist_nm <= 350.0:
                    sec = int(brg // 15) % 24
                    if dist_nm > sec_best.get(sec, 0.0):
                        sec_best[sec] = dist_nm
                        conn.execute("""
                          INSERT INTO coverage_sectors(sector, bearing_deg, max_nm, best_reg, best_alt, updated_ts)
                          VALUES (?, ?, ?, ?, ?, ?)
                          ON CONFLICT(sector) DO UPDATE SET
                            max_nm=excluded.max_nm, best_reg=excluded.best_reg,
                            best_alt=excluded.best_alt, updated_ts=excluded.updated_ts
                        """, (sec, sec * 15, round(dist_nm, 2), reg or hx.upper(), alt_num, now_ts))

            if hx:
                for reason in classify_special(ac, typ, call):
                    conn.execute("""
                      INSERT INTO special_sightings(day, hex, reason, seen_ts, reg, type, callsign, alt_baro, gs_kt)
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                      ON CONFLICT(day, hex, reason) DO UPDATE SET
                        seen_ts=excluded.seen_ts,
                        reg=COALESCE(NULLIF(excluded.reg,''), special_sightings.reg),
                        type=COALESCE(NULLIF(excluded.type,''), special_sightings.type),
                        callsign=COALESCE(NULLIF(excluded.callsign,''), special_sightings.callsign),
                        alt_baro=COALESCE(excluded.alt_baro, special_sightings.alt_baro),
                        gs_kt=COALESCE(excluded.gs_kt, special_sightings.gs_kt)
                    """, (day, hx, reason, now_ts, reg or None, typ or None, call or None, alt_num, gs_num))

            if not reg:
                skipped_no_reg += 1
                continue

            cur = conn.execute("INSERT OR IGNORE INTO daily_unique(day, reg) VALUES (?, ?)", (day, reg))
            if cur.rowcount == 1:
                unique_added_today += 1

            conn.execute("""
              INSERT OR IGNORE INTO aircraft(reg, first_seen, last_seen, seen_hours, last_type, last_hex, last_call)
              VALUES (?, ?, ?, 0, ?, ?, ?)
            """, (reg, now_ts, now_ts, typ or None, hx or None, call or None))

            # Update last_seen + metadata; callsign note is a rolling de-duped list
            ac_flags = int(ac.get("dbFlags") or 0)
            ac_cat = safe_str(ac.get("category")).upper() or None
            conn.execute("""
              UPDATE aircraft
              SET last_seen=?,
                  last_flags=CASE WHEN ? > 0 THEN ? ELSE last_flags END,
                  last_cat=COALESCE(?, last_cat),
                  last_type=COALESCE(?, last_type),
                  last_hex=COALESCE(?, last_hex),
                  last_call=
                    CASE
                      WHEN ? IS NULL OR ? = '' THEN last_call
                      WHEN last_call IS NULL OR last_call = '' THEN ?
                      WHEN instr(last_call, ?) > 0 THEN last_call
                      ELSE substr(last_call || ' ' || ?, -160)
                    END
              WHERE reg=?
            """, (now_ts, ac_flags, ac_flags, ac_cat, typ or None, hx or None,
                  call or None, call or "", call or "",
                  call or "", call or "",
                  reg))

            cur2 = conn.execute("INSERT OR IGNORE INTO bucket_seen(bucket_ts, reg) VALUES (?, ?)", (bucket_ts, reg))
            if cur2.rowcount == 1:
                new_bucket_sightings += 1
                conn.execute("UPDATE aircraft SET seen_hours = seen_hours + 1 WHERE reg=?", (reg,))

            # NEW: Hourly aircraft persistence
            conn.execute("""
              INSERT OR IGNORE INTO hourly_aircraft(hour_ts, reg, type, hex)
              VALUES (?, ?, ?, ?)
            """, (hour_ts, reg, typ or None, hx or None))

            # NEW: Bucket-based callsign tracking (3-hour deduplication like aircraft)
            if call:
                # Record callsign in this bucket (deduped per bucket)
                conn.execute("""
                  INSERT OR IGNORE INTO bucket_callsigns(bucket_ts, callsign)
                  VALUES (?, ?)
                """, (bucket_ts, call.upper()))
                
                # Record callsign for today (deduped per day)
                conn.execute("""
                  INSERT OR IGNORE INTO daily_callsigns(day, callsign)
                  VALUES (?, ?)
                """, (day, call.upper()))

            # NEW: Bucket-based type tracking (3-hour deduplication)
            # Track unique aircraft per type per bucket
            if typ:
                conn.execute("""
                  INSERT OR IGNORE INTO bucket_types(bucket_ts, type, reg)
                  VALUES (?, ?, ?)
                """, (bucket_ts, typ.upper(), reg))

            processed += 1

        conn.execute("""
          UPDATE daily_totals
          SET hour_sightings = hour_sightings + ?
          WHERE day=?
        """, (new_bucket_sightings, day))

        conn.commit()

        # NEW: Update origins tracking
        update_origins(conn, now_ts, aircraft_list, day)
        conn.commit()

        prune_old(conn, now_ts)
        drop_future_days(conn, now_ts)

        stats = {
            "feed_now_epoch": now_ts,
            "feed_messages": feed_messages,
            "processed": processed,
            "snapshot_aircraft": len(aircraft_list),
            "unique_added_today": unique_added_today,
            "new_bucket_sightings": new_bucket_sightings,
            "skipped_no_reg": skipped_no_reg
        }
        generate_outputs(conn, now_ts, stats)
        return stats
    finally:
        conn.close()

if __name__ == "__main__":
    s = run_once()
    print(
        "OK "
        f"processed={s['processed']} snapshot={s['snapshot_aircraft']} "
        f"unique_added_today={s['unique_added_today']} "
        f"new_bucket_sightings={s['new_bucket_sightings']} "
        f"skipped_no_reg={s['skipped_no_reg']} "
        f"bucket_hours={BUCKET_HOURS} tz={TZ_NAME}"
    )
