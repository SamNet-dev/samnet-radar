"""Example: Poll SamNet Radar live feed safely with HTTP 429 Retry-After backoff."""
import time
import requests

API_URL = "https://www.samnet.dev/radar/api/v1/live"
RARE_TYPES = {"B744", "B748", "A388", "A35K", "C17", "C5M", "K35R", "B52", "V22", "F16", "F18", "F35", "T38"}
seen_flights = set()


def main():
    print("Watching SamNet DFW Radar for heavy & military aircraft (Ctrl+C to stop)...")
    while True:
        try:
            resp = requests.get(API_URL, params={"airborne_only": "true", "limit": 120}, timeout=4)
            if resp.status_code == 429:
                wait_s = int(resp.headers.get("Retry-After", 3))
                print(f"[429] Rate limited, sleeping {wait_s}s...")
                time.sleep(wait_s)
                continue
            resp.raise_for_status()
            payload = resp.json()
            for ac in payload.get("aircraft", []):
                key = (ac.get("reg") or ac.get("hex"), ac.get("callsign"))
                is_interesting = ac.get("military") or ac.get("type") in RARE_TYPES
                if is_interesting and key not in seen_flights:
                    seen_flights.add(key)
                    tag = "MIL" if ac.get("military") else "HEAVY"
                    print(
                        f"[{tag}] {ac.get('reg') or ac.get('hex')} ({ac.get('type') or '?'}) "
                        f"cs={ac.get('callsign') or '-'} alt={ac.get('alt_baro')}ft "
                        f"gs={ac.get('gs_kt')}kt mach={ac.get('mach')}"
                    )
        except requests.RequestException as exc:
            print("Feeder temporarily unreachable, retrying in 10s:", exc)
            time.sleep(10)
            continue
        time.sleep(5)


if __name__ == "__main__":
    main()
