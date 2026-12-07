#!/usr/bin/env python3
"""Read-only public REST API for SamNet Live Radar & Historical Fleet DB (cached, bounded & metered)."""

import asyncio
import hashlib
import json
import os
import sqlite3
import sys
import threading
import time
import urllib.request
from collections import Counter, OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from radar_stats import AIRCRAFT_URL, BUCKET_HOURS, DB_PATH, LAN_AIRCRAFT_URL, OUT_DIR, TZ_NAME, get_country, iso_local

METRICS_DB = os.getenv("METRICS_DB", "./data/api_metrics.sqlite3")
LAN_STATS_URL = os.getenv("LAN_STATS_URL", "http://127.0.0.1/tar1090/data/stats.json")
TZ = ZoneInfo(TZ_NAME)

app = FastAPI(title="SamNet Radar API", version="1.2.0", docs_url=None, redoc_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["*"],
)

# Bounded caches & DB concurrency guard so traffic spikes never overload the host
_live_cache = {"ts": 0.0, "payload": None}
_stats_feed_cache = {"ts": 0.0, "payload": None}
_json_cache: dict[str, tuple[float, object]] = {}
_search_cache: OrderedDict[tuple[str, str, int], tuple[float, dict]] = OrderedDict()
_SEARCH_CACHE_MAX = 256
_DB_SEM = asyncio.Semaphore(16)

# Batched in-memory API usage buffer flushed periodically into api_metrics.sqlite3
_m_lock = threading.Lock()
_m_buf = {
    "last_flush": time.monotonic(),
    "pending": 0,
    "by_ep": Counter(),       # (day, endpoint, status) -> count
    "lat_sum": Counter(),     # day -> total ms
    "lat_cnt": Counter(),     # day -> req count
    "callers": set(),         # (day, ip_hash)
    "sources": Counter(),     # (day, source) -> count
}


def _metrics_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(METRICS_DB, timeout=3.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=1500;")
    conn.execute("""
    CREATE TABLE IF NOT EXISTS api_daily (
      day TEXT NOT NULL,
      endpoint TEXT NOT NULL,
      status INTEGER NOT NULL,
      hits INTEGER NOT NULL DEFAULT 0,
      PRIMARY KEY (day, endpoint, status)
    )""")
    conn.execute("""
    CREATE TABLE IF NOT EXISTS api_latency (
      day TEXT PRIMARY KEY,
      ms_sum REAL NOT NULL DEFAULT 0,
      req_count INTEGER NOT NULL DEFAULT 0
    )""")
    conn.execute("""
    CREATE TABLE IF NOT EXISTS api_callers (
      day TEXT NOT NULL,
      caller_hash TEXT NOT NULL,
      PRIMARY KEY (day, caller_hash)
    )""")
    conn.execute("""
    CREATE TABLE IF NOT EXISTS api_sources (
      day TEXT NOT NULL,
      source TEXT NOT NULL,
      hits INTEGER NOT NULL DEFAULT 0,
      PRIMARY KEY (day, source)
    )""")
    return conn


def _flush_metrics(force: bool = False):
    with _m_lock:
        if _m_buf["pending"] == 0:
            return
        if not force and _m_buf["pending"] < 20 and (time.monotonic() - _m_buf["last_flush"]) < 10.0:
            return
        by_ep = dict(_m_buf["by_ep"])
        lat_sum = dict(_m_buf["lat_sum"])
        lat_cnt = dict(_m_buf["lat_cnt"])
        callers = list(_m_buf["callers"])
        sources = dict(_m_buf["sources"])
        _m_buf["by_ep"].clear()
        _m_buf["lat_sum"].clear()
        _m_buf["lat_cnt"].clear()
        _m_buf["callers"].clear()
        _m_buf["sources"].clear()
        _m_buf["pending"] = 0
        _m_buf["last_flush"] = time.monotonic()

    try:
        conn = _metrics_conn()
        for (day, ep, st), cnt in by_ep.items():
            conn.execute(
                "INSERT INTO api_daily(day, endpoint, status, hits) VALUES (?,?,?,?) "
                "ON CONFLICT(day, endpoint, status) DO UPDATE SET hits = hits + excluded.hits",
                (day, ep, st, cnt),
            )
        for day, s in lat_sum.items():
            conn.execute(
                "INSERT INTO api_latency(day, ms_sum, req_count) VALUES (?,?,?) "
                "ON CONFLICT(day) DO UPDATE SET ms_sum = ms_sum + excluded.ms_sum, req_count = req_count + excluded.req_count",
                (day, s, lat_cnt.get(day, 0)),
            )
        if callers:
            conn.executemany("INSERT OR IGNORE INTO api_callers(day, caller_hash) VALUES (?,?)", callers)
        for (day, src), cnt in sources.items():
            conn.execute(
                "INSERT INTO api_sources(day, source, hits) VALUES (?,?,?) "
                "ON CONFLICT(day, source) DO UPDATE SET hits = hits + excluded.hits",
                (day, src, cnt),
            )
        conn.commit()
        conn.close()
    except Exception:
        pass


def _norm_ep(path: str) -> str:
    if path.startswith("/v1/aircraft/"):
        return "/v1/aircraft/{ident}"
    return path[:64]


@app.middleware("http")
async def meter_requests(request: Request, call_next):
    t0 = time.perf_counter()
    response = await call_next(request)
    dur_ms = (time.perf_counter() - t0) * 1000.0
    path = request.url.path
    if path != "/health":
        day = datetime.now(TZ).date().isoformat()
        client_ip = request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")
        ref = request.headers.get("referer") or ""
        internal_prefixes = tuple(x.strip() for x in os.getenv("INTERNAL_IP_PREFIXES", "127.0.0.,::1,192.168.").split(",") if x.strip())
        site_host = os.getenv("SITE_DOMAIN", "samnet.dev")
        is_internal = client_ip.startswith(internal_prefixes) or (site_host in ref)
        src = "internal" if is_internal else "external"
        ch = hashlib.sha256(f"{day}:{client_ip}".encode()).hexdigest()[:16]
        ep = _norm_ep(path)
        with _m_lock:
            _m_buf["by_ep"][(day, ep, response.status_code)] += 1
            _m_buf["sources"][(day, src)] += 1
            _m_buf["lat_sum"][day] += dur_ms
            _m_buf["lat_cnt"][day] += 1
            _m_buf["callers"].add((day, ch))
            _m_buf["pending"] += 1
        _flush_metrics(force=False)
    return response


@app.on_event("shutdown")
def on_shutdown():
    _flush_metrics(force=True)


def _ro_conn() -> sqlite3.Connection:
    uri = f"file:{DB_PATH}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=2.0)
    conn.execute("PRAGMA busy_timeout=1500;")
    conn.row_factory = sqlite3.Row
    return conn


def _read_json_cached(name: str, ttl: float = 20.0, default=None):
    now = time.monotonic()
    hit = _json_cache.get(name)
    if hit and (now - hit[0]) < ttl:
        return hit[1]
    p = Path(OUT_DIR) / name
    if not p.exists():
        return default
    try:
        val = json.loads(p.read_text(encoding="utf-8"))
        _json_cache[name] = (now, val)
        return val
    except Exception:
        return default


def _fetch_live_cached() -> dict:
    now = time.time()
    if _live_cache["payload"] is not None and (now - _live_cache["ts"]) < 3.0:
        return _live_cache["payload"]
    last_err = None
    for url in (LAN_AIRCRAFT_URL, AIRCRAFT_URL):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "samnet-radar-api/1.2"})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            _live_cache["ts"] = now
            _live_cache["payload"] = data
            return data
        except Exception as e:
            last_err = e
    raise HTTPException(status_code=503, detail=f"Radar feeder unavailable: {last_err}")


def _today_nginx_radar_counts() -> dict:
    now_m = time.monotonic()
    hit = _json_cache.get("__nginx_radar__")
    if hit and (now_m - hit[0]) < 60.0:
        return hit[1]
    radar_data = 0
    stats_data = 0
    log_path = Path(os.getenv("NGINX_ACCESS_LOG", "/var/log/nginx/access.log"))
    try:
        if log_path.exists():
            with log_path.open("rt", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if "/radar-data/" in line:
                        radar_data += 1
                    elif "/radar/stats/data/" in line:
                        stats_data += 1
    except Exception:
        pass
    val = {"radar_map_feeds_today": radar_data, "dashboard_json_today": stats_data}
    _json_cache["__nginx_radar__"] = (now_m, val)
    return val


def _fetch_stats_feed_cached() -> dict | None:
    now = time.time()
    if _stats_feed_cache["payload"] is not None and (now - _stats_feed_cache["ts"]) < 30.0:
        return _stats_feed_cache["payload"]
    try:
        req = urllib.request.Request(LAN_STATS_URL, headers={"User-Agent": "samnet-radar-api/1.2"})
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        _stats_feed_cache["ts"] = now
        _stats_feed_cache["payload"] = data
        return data
    except Exception:
        return _stats_feed_cache["payload"]


@app.get("/")
def api_root():
    return {
        "service": "SamNet Radar Public API",
        "version": "1.2.0",
        "docs": "/radar/stats/#api",
        "standalone_docs": "/radar/api-docs/",
        "limits": {
            "rate": "5 req/sec per IP (burst 15, HTTP 429 on overflow)",
            "max_concurrent_per_ip": 10,
            "caching": "3s live snapshot cache, 20-30s aggregate cache",
        },
        "endpoints": {
            "health": "/radar/api/health",
            "usage": "/radar/api/v1/usage",
            "insights": "/radar/api/v1/insights",
            "winds": "/radar/api/v1/winds",
            "live": "/radar/api/v1/live?type=&callsign=&min_alt=&airborne_only=true&limit=100",
            "stats": "/radar/api/v1/stats",
            "aircraft_search": "/radar/api/v1/aircraft?q=N236&type=&limit=25",
            "aircraft_detail": "/radar/api/v1/aircraft/{reg_or_hex}",
            "daily": "/radar/api/v1/daily?days=30",
            "leaderboard": "/radar/api/v1/leaderboard?limit=50",
            "airlines": "/radar/api/v1/airlines?scope=lifetime",
            "types": "/radar/api/v1/types?scope=lifetime",
            "origins": "/radar/api/v1/origins",
        },
    }


@app.get("/health")
async def health():
    cached = _json_cache.get("__health__")
    now = time.monotonic()
    if cached and (now - cached[0]) < 15.0:
        return cached[1]
    async with _DB_SEM:
        try:
            conn = _ro_conn()
            total = conn.execute("SELECT COUNT(*) FROM aircraft").fetchone()[0]
            conn.close()
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))
    meta = _read_json_cached("meta.json", 20.0, {}) or {}
    res = {
        "ok": True,
        "tracked_aircraft": int(total),
        "last_generated": meta.get("generated_at"),
        "snapshots_today": meta.get("snapshots_today"),
    }
    _json_cache["__health__"] = (now, res)
    return res


@app.get("/v1/usage")
async def v1_usage():
    now_m = time.monotonic()
    cached = _json_cache.get("__usage__")
    if cached and (now_m - cached[0]) < 10.0:
        return cached[1]

    _flush_metrics(force=True)
    today = datetime.now(TZ).date().isoformat()

    mconn = _metrics_conn()
    try:
        total_req = mconn.execute("SELECT COALESCE(SUM(hits),0) FROM api_daily").fetchone()[0]
        today_req = mconn.execute("SELECT COALESCE(SUM(hits),0) FROM api_daily WHERE day=?", (today,)).fetchone()[0]
        callers_today = mconn.execute("SELECT COUNT(*) FROM api_callers WHERE day=?", (today,)).fetchone()[0]
        lat_row = mconn.execute("SELECT COALESCE(SUM(ms_sum),0), COALESCE(SUM(req_count),0) FROM api_latency").fetchone()
        avg_ms = round(lat_row[0] / lat_row[1], 1) if lat_row and lat_row[1] else 0.0
        top_eps = [
            {"endpoint": r[0], "hits": int(r[1])}
            for r in mconn.execute(
                "SELECT endpoint, SUM(hits) h FROM api_daily GROUP BY endpoint ORDER BY h DESC LIMIT 6"
            ).fetchall()
        ]
        src_today = dict(mconn.execute("SELECT source, hits FROM api_sources WHERE day=?", (today,)).fetchall())
        src_total = dict(mconn.execute("SELECT source, SUM(hits) FROM api_sources GROUP BY source").fetchall())
    finally:
        mconn.close()

    async with _DB_SEM:
        rconn = _ro_conn()
        try:
            arch = rconn.execute(
                "SELECT MIN(day), COUNT(*), COALESCE(SUM(snapshots),0) FROM daily_totals"
            ).fetchone()
            tails = rconn.execute("SELECT COUNT(*) FROM aircraft").fetchone()[0]
            snap_today_row = rconn.execute("SELECT COALESCE(snapshots,0) FROM daily_totals WHERE day=?", (today,)).fetchone()
            snap_today = int(snap_today_row[0]) if snap_today_row else 0
        finally:
            rconn.close()

    live_raw = None
    try:
        live_raw = _fetch_live_cached()
    except Exception:
        pass
    sf = _fetch_stats_feed_cached() or {}

    airborne_now, highest_alt, fastest_gs = 0, None, None
    if live_raw:
        for ac in live_raw.get("aircraft") or []:
            alt = ac.get("alt_baro")
            if isinstance(alt, (int, float)):
                airborne_now += 1
                if highest_alt is None or alt > highest_alt:
                    highest_alt = int(alt)
            gs = ac.get("gs")
            if isinstance(gs, (int, float)):
                if fastest_gs is None or gs > fastest_gs:
                    fastest_gs = round(float(gs), 1)

    l1_local = (sf.get("last1min") or {}).get("local") or {}
    tot_block = sf.get("total") or {}
    accepted_1m = sum(l1_local.get("accepted") or [])
    uptime_days = None
    if isinstance(tot_block.get("start"), (int, float)) and isinstance(tot_block.get("end"), (int, float)):
        uptime_days = round((tot_block["end"] - tot_block["start"]) / 86400.0, 1)
    sig = l1_local.get("signal")
    noise = l1_local.get("noise")

    ng_counts = _today_nginx_radar_counts()
    internal_api_today = int(src_today.get("internal", 0))
    internal_api_total = int(src_total.get("internal", 0))
    external_api_today = int(src_today.get("external", 0))
    external_api_total = int(src_total.get("external", 0))
    internal_today_total = (
        ng_counts["radar_map_feeds_today"]
        + ng_counts["dashboard_json_today"]
        + snap_today
        + internal_api_today
    )

    res = {
        "generated_at": iso_local(int(time.time())),
        "api_usage": {
            "total_requests": int(total_req),
            "today_requests": int(today_req),
            "external_today": external_api_today,
            "external_total": external_api_total,
            "internal_api_today": internal_api_today,
            "internal_api_total": internal_api_total,
            "unique_callers_today": int(callers_today),
            "avg_latency_ms": avg_ms,
            "top_endpoints": top_eps,
        },
        "internal_usage": {
            "today_total_calls": int(internal_today_total),
            "radar_map_feeds_today": int(ng_counts["radar_map_feeds_today"]),
            "dashboard_json_today": int(ng_counts["dashboard_json_today"]),
            "collector_snapshots_today": int(snap_today),
            "collector_snapshots_total": int(arch[2]) if arch else 0,
            "ui_api_calls_today": internal_api_today,
        },
        "archive": {
            "tracking_since": arch[0] if arch else None,
            "days_logged": int(arch[1]) if arch else 0,
            "total_snapshots": int(arch[2]) if arch else 0,
            "tracked_aircraft": int(tails),
        },
        "live_receiver": {
            "location": "Dallas-Fort Worth (DFW/DAL)",
            "hardware": "Raspberry Pi Zero + 1090 MHz ADS-B Receiver",
            "airborne_now": airborne_now,
            "highest_alt_ft": highest_alt,
            "fastest_gs_kt": fastest_gs,
            "messages_total": live_raw.get("messages") if live_raw else None,
            "msgs_per_sec_1m": round(accepted_1m / 60.0, 1) if accepted_1m else None,
            "signal_dbfs": sig,
            "noise_dbfs": noise,
            "snr_db": round(sig - noise, 1) if isinstance(sig, (int, float)) and isinstance(noise, (int, float)) else None,
            "gain_db": sf.get("gain_db"),
            "feeder_uptime_days": uptime_days,
        },
    }
    _json_cache["__usage__"] = (now_m, res)
    return res


@app.get("/v1/insights")
def v1_insights():
    return _read_json_cached("insights.json", 30.0, {}) or {}


@app.get("/v1/winds")
def v1_winds():
    now_m = time.monotonic()
    hit = _json_cache.get("__winds__")
    if hit and (now_m - hit[0]) < 10.0:
        return hit[1]

    raw = _fetch_live_cached()
    bands = [
        ("FL380+", 38000, 100000),
        ("FL300-380", 30000, 38000),
        ("FL200-300", 20000, 30000),
        ("10k-20k ft", 10000, 20000),
        ("Below 10k ft", 0, 10000),
    ]
    accum = {b[0]: {"wd_x": 0.0, "wd_y": 0.0, "ws": [], "oat": [], "mach": []} for b in bands}
    alt_bins = {"low_under_3k": 0, "climb_3k_18k": 0, "cruise_18k_35k": 0, "high_35k_plus": 0}
    v_state = {"climbing": 0, "level": 0, "descending": 0}
    import math
    ac_all = raw.get("aircraft") or []
    for ac in ac_all:
        alt = ac.get("alt_baro")
        if alt == "ground" or (isinstance(alt, (int, float)) and alt < 3000):
            alt_bins["low_under_3k"] += 1
        elif isinstance(alt, (int, float)):
            if alt < 18000:
                alt_bins["climb_3k_18k"] += 1
            elif alt < 35000:
                alt_bins["cruise_18k_35k"] += 1
            else:
                alt_bins["high_35k_plus"] += 1

        if isinstance(alt, (int, float)) and alt >= 500:
            vr = ac.get("baro_rate") or 0
            if vr > 128:
                v_state["climbing"] += 1
            elif vr < -128:
                v_state["descending"] += 1
            else:
                v_state["level"] += 1

        wd, ws = ac.get("wd"), ac.get("ws")
        if not isinstance(alt, (int, float)) or not isinstance(wd, (int, float)) or not isinstance(ws, (int, float)):
            continue
        for label, lo, hi in bands:
            if lo <= alt < hi:
                rad = math.radians(float(wd))
                accum[label]["wd_x"] += math.cos(rad) * float(ws)
                accum[label]["wd_y"] += math.sin(rad) * float(ws)
                accum[label]["ws"].append(float(ws))
                if isinstance(ac.get("oat"), (int, float)):
                    accum[label]["oat"].append(float(ac["oat"]))
                if isinstance(ac.get("mach"), (int, float)):
                    accum[label]["mach"].append(float(ac["mach"]))
                break

    layers = []
    for label, lo, hi in bands:
        b = accum[label]
        if not b["ws"]:
            continue
        avg_dir = (math.degrees(math.atan2(b["wd_y"], b["wd_x"])) + 360.0) % 360.0
        layers.append({
            "band": label,
            "samples": len(b["ws"]),
            "avg_wind_dir_deg": round(avg_dir),
            "avg_wind_kt": round(sum(b["ws"]) / len(b["ws"]), 1),
            "max_wind_kt": round(max(b["ws"]), 1),
            "avg_oat_c": round(sum(b["oat"]) / len(b["oat"]), 1) if b["oat"] else None,
            "avg_mach": round(sum(b["mach"]) / len(b["mach"]), 3) if b["mach"] else None,
        })
    res = {
        "generated_at": iso_local(int(time.time())),
        "source": "Live ADS-B EHS/Mode-S telemetry over DFW",
        "airspace_live": {
            "total_aircraft": len(ac_all),
            "altitude_bands": alt_bins,
            "vertical_state": v_state,
        },
        "layers": layers,
    }
    _json_cache["__winds__"] = (now_m, res)
    return res


@app.get("/v1/stats")
def v1_stats():
    meta = _read_json_cached("meta.json", 20.0, {}) or {}
    origins = _read_json_cached("origins.json", 30.0, {}) or {}
    types = _read_json_cached("types.json", 30.0, {}) or {}
    lb = _read_json_cached("leaderboard.json", 30.0, []) or []
    return {
        "meta": meta,
        "top_aircraft": lb[:5],
        "top_types_today": (types.get("today") or [])[:5],
        "top_origins_today": (origins.get("daily") or [])[:5],
    }


@app.get("/v1/live")
def v1_live(
    type: Optional[str] = Query(None, max_length=12),
    callsign: Optional[str] = Query(None, max_length=16),
    min_alt: Optional[int] = Query(None, ge=-2000, le=100000),
    airborne_only: bool = Query(False),
    limit: int = Query(100, ge=1, le=250),
):
    raw = _fetch_live_cached()
    ac_list = raw.get("aircraft") or []
    t_f = type.strip().upper() if type else None
    c_f = callsign.strip().upper() if callsign else None

    filtered = []
    airborne_cnt = 0
    for ac in ac_list:
        alt = ac.get("alt_baro")
        is_airborne = isinstance(alt, (int, float))
        if is_airborne:
            airborne_cnt += 1
        if airborne_only and not is_airborne:
            continue
        if min_alt is not None and (not isinstance(alt, (int, float)) or alt < min_alt):
            continue
        typ = (ac.get("t") or "").strip().upper()
        cs = (ac.get("flight") or "").strip().upper()
        if t_f and t_f not in typ:
            continue
        if c_f and c_f not in cs:
            continue
        reg = (ac.get("r") or "").strip().upper()
        flags = int(ac.get("dbFlags") or 0)
        filtered.append({
            "hex": (ac.get("hex") or "").lower(),
            "reg": reg,
            "type": typ,
            "category": (ac.get("category") or "").strip().upper() or None,
            "military": bool(flags & 1),
            "mlat": bool(ac.get("mlat")),
            "callsign": cs,
            "country": get_country(reg) if reg else "Intl",
            "lat": ac.get("lat"),
            "lon": ac.get("lon"),
            "alt_baro": alt,
            "baro_rate": ac.get("baro_rate"),
            "gs_kt": ac.get("gs"),
            "ias_kt": ac.get("ias"),
            "tas_kt": ac.get("tas"),
            "mach": ac.get("mach"),
            "track": ac.get("track"),
            "nav_altitude_mcp": ac.get("nav_altitude_mcp"),
            "nav_heading": ac.get("nav_heading"),
            "wd_deg": ac.get("wd"),
            "ws_kt": ac.get("ws"),
            "oat_c": ac.get("oat"),
            "squawk": ac.get("squawk"),
            "emergency": ac.get("emergency"),
            "seen_s": ac.get("seen"),
        })

    filtered.sort(key=lambda x: (0 if isinstance(x["alt_baro"], (int, float)) else 1, -(x["alt_baro"] if isinstance(x["alt_baro"], (int, float)) else 0)))
    return {
        "now": raw.get("now"),
        "messages": raw.get("messages"),
        "total_in_range": len(ac_list),
        "airborne_in_range": airborne_cnt,
        "returned": min(len(filtered), limit),
        "aircraft": filtered[:limit],
    }


@app.get("/v1/aircraft")
async def v1_aircraft_search(
    q: Optional[str] = Query(None, max_length=32),
    type: Optional[str] = Query(None, max_length=12),
    limit: int = Query(25, ge=1, le=100),
):
    q_norm = (q or "").strip().upper()
    t_norm = (type or "").strip().upper()
    if q is not None and 0 < len(q_norm) < 2:
        raise HTTPException(status_code=400, detail="Search query 'q' must be at least 2 characters")

    ck = (q_norm, t_norm, limit)
    now = time.monotonic()
    hit = _search_cache.get(ck)
    if hit and (now - hit[0]) < 20.0:
        _search_cache.move_to_end(ck)
        return hit[1]

    async with _DB_SEM:
        conn = _ro_conn()
        try:
            where, params = [], []
            if q_norm:
                like = f"%{q_norm}%"
                where.append("(UPPER(reg) LIKE ? OR UPPER(COALESCE(last_hex,'')) LIKE ? OR UPPER(COALESCE(last_call,'')) LIKE ? OR UPPER(COALESCE(last_type,'')) LIKE ?)")
                params.extend([like, like, like, like])
            if t_norm:
                where.append("UPPER(COALESCE(last_type,'')) = ?")
                params.append(t_norm)
            clause = ("WHERE " + " AND ".join(where)) if where else ""
            sql = f"""
              SELECT reg, COALESCE(last_type,'') AS type, COALESCE(last_hex,'') AS hex,
                     COALESCE(last_call,'') AS callsign, first_seen, last_seen, seen_hours
              FROM aircraft
              {clause}
              ORDER BY seen_hours DESC, last_seen DESC
              LIMIT ?
            """
            params.append(limit)
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    res = {
        "query": q,
        "count": len(rows),
        "bucket_hours": BUCKET_HOURS,
        "aircraft": [
            {
                "reg": r["reg"],
                "type": r["type"],
                "hex": r["hex"],
                "callsign": r["callsign"].strip(),
                "country": get_country(r["reg"]),
                "first_seen": iso_local(int(r["first_seen"])),
                "last_seen": iso_local(int(r["last_seen"])),
                "sightings": int(r["seen_hours"] or 0),
            }
            for r in rows
        ],
    }
    _search_cache[ck] = (now, res)
    if len(_search_cache) > _SEARCH_CACHE_MAX:
        _search_cache.popitem(last=False)
    return res


@app.get("/v1/rare-random")
async def v1_rare_random():
    """Return a random interesting military or heavy tail from the archive to explore."""
    async with _DB_SEM:
        conn = _ro_conn()
        try:
            row = conn.execute("""
              SELECT reg, COALESCE(last_type,'') AS type, COALESCE(last_hex,'') AS hex,
                     COALESCE(last_call,'') AS callsign, first_seen, last_seen, seen_hours
              FROM aircraft
              WHERE last_type IN ('B52','C5M','A388','B748','B744','V22','F16','F18','F35','C17','K35R','T38','C130','AN124','A35K')
                 OR (COALESCE(last_flags,0) & 1) = 1
              ORDER BY RANDOM()
              LIMIT 1
            """).fetchone()
        finally:
            conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="No rare aircraft found")
    return {
        "reg": row["reg"],
        "type": row["type"],
        "hex": row["hex"],
        "callsign": row["callsign"].strip(),
        "country": get_country(row["reg"]),
        "first_seen": iso_local(int(row["first_seen"])),
        "last_seen": iso_local(int(row["last_seen"])),
        "sightings": int(row["seen_hours"] or 0),
    }


@app.get("/v1/aircraft/{ident}")
async def v1_aircraft_detail(ident: str):
    key = ident.strip()
    if not key or len(key) > 20:
        raise HTTPException(status_code=400, detail="Invalid identifier")
    async with _DB_SEM:
        conn = _ro_conn()
        try:
            row = conn.execute(
                """
                SELECT reg, COALESCE(last_type,'') AS type, COALESCE(last_hex,'') AS hex,
                       COALESCE(last_call,'') AS callsign, first_seen, last_seen, seen_hours,
                       COALESCE(last_flags,0) AS last_flags, COALESCE(last_cat,'') AS last_cat
                FROM aircraft
                WHERE UPPER(reg) = UPPER(?) OR LOWER(COALESCE(last_hex,'')) = LOWER(?)
                LIMIT 1
                """,
                (key, key),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Aircraft not found")
            days_row = conn.execute("SELECT COUNT(*) FROM daily_unique WHERE reg = ?", (row["reg"],)).fetchone()
            days_seen = int(days_row[0]) if days_row else 0
        finally:
            conn.close()

    live_match = None
    try:
        raw = _fetch_live_cached()
        for ac in raw.get("aircraft") or []:
            if (ac.get("r") or "").strip().upper() == row["reg"].upper() or (ac.get("hex") or "").strip().lower() == row["hex"].lower():
                live_match = {
                    "alt_baro": ac.get("alt_baro"),
                    "gs_kt": ac.get("gs"),
                    "mach": ac.get("mach"),
                    "nav_altitude_mcp": ac.get("nav_altitude_mcp"),
                    "wd_deg": ac.get("wd"),
                    "ws_kt": ac.get("ws"),
                    "oat_c": ac.get("oat"),
                    "track": ac.get("track"),
                    "lat": ac.get("lat"),
                    "lon": ac.get("lon"),
                    "callsign": (ac.get("flight") or "").strip(),
                    "squawk": ac.get("squawk"),
                }
                break
    except Exception:
        pass

    return {
        "reg": row["reg"],
        "type": row["type"],
        "hex": row["hex"],
        "callsigns": row["callsign"].split() if row["callsign"] else [],
        "country": get_country(row["reg"]),
        "first_seen": iso_local(int(row["first_seen"])),
        "last_seen": iso_local(int(row["last_seen"])),
        "sightings": int(row["seen_hours"] or 0),
        "bucket_hours": BUCKET_HOURS,
        "category": row["last_cat"] or None,
        "military": bool(int(row["last_flags"] or 0) & 1),
        "days_seen": days_seen,
        "currently_live": live_match is not None,
        "live": live_match,
    }


@app.get("/v1/daily")
def v1_daily(days: int = Query(30, ge=1, le=365)):
    data = _read_json_cached("daily.json", 30.0, []) or []
    return {"days": len(data[-days:]), "data": data[-days:]}


@app.get("/v1/leaderboard")
def v1_leaderboard(limit: int = Query(50, ge=1, le=500)):
    data = _read_json_cached("top500.json", 30.0, []) or []
    return {"count": min(len(data), limit), "aircraft": data[:limit]}


@app.get("/v1/airlines")
def v1_airlines(scope: str = Query("lifetime", pattern="^(lifetime|today)$")):
    data = _read_json_cached("airlines.json", 30.0, {}) or {}
    return {"scope": scope, "generated_at": data.get("generated_at"), "airlines": data.get(scope, [])}


@app.get("/v1/types")
def v1_types(scope: str = Query("lifetime", pattern="^(lifetime|today)$")):
    data = _read_json_cached("types.json", 30.0, {}) or {}
    return {"scope": scope, "generated_at": data.get("generated_at"), "types": data.get(scope, [])}


@app.get("/v1/origins")
def v1_origins():
    return _read_json_cached("origins.json", 30.0, {}) or {}
