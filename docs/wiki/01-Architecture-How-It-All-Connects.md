# 1. Architecture: How It All Connects

Building a flight radar sounds complicated, but it breaks down into **5 simple pieces**. In **SamNet Radar**, I split the heavy web/database work off the tiny Raspberry Pi so the Pi stays fast and reliable.

---

## Plain-English Flow

1. **Aircraft Radio (`1090 MHz`)**  
   Commercial planes and many smaller aircraft broadcast short radio bursts called **ADS-B** (`Automatic Dependent Surveillance–Broadcast`). Those packets contain the plane's unique hex ID, callsign, altitude, speed, heading, and GPS coordinates.
2. **Antenna + USB SDR + Raspberry Pi Zero (`readsb`)**  
   A small `1090 MHz` antenna catches those radio waves and feeds them into a USB SDR (Software Defined Radio) plugged into a Raspberry Pi Zero. A lightweight decoder called **`readsb`** turns raw radio waves into a clean JSON file (`aircraft.json`) updated every second.
3. **Collector Script (`backend/radar_stats.py`)**  
   Every minute, a Linux server (or another Pi) reads `aircraft.json` from the Pi Zero over the local network, cleans the callsigns/types, and saves the history into a **SQLite database** (`radar_stats.sqlite3`).
4. **FastAPI + Nginx Web Server (`backend/radar_api.py`)**  
   A small Python web server (FastAPI) reads that SQLite database and turns it into fast JSON endpoints (`/radar/api/v1/live`, `/v1/stats`, `/v1/insights`, `/v1/winds`, etc.). **Nginx** puts HTTPS in front of everything and blocks abusive polling (`5 req/sec` limit).
5. **Frontend Web Pages (`web/`) + Bi-Weekly GitHub Sync**  
   Static HTML/JS pages display the live map (`/radar/`), charts (`/radar/stats/`), and interactive API tester (`/radar/api-docs/`). Every 2 weeks (`1st` & `15th`), a GitHub Action pulls summary endpoints into `data/` so anyone can download CSV/JSON datasets without overloading the home server.

---

## Key Terms (Cheat Sheet)

| Term | What It Means |
| :--- | :--- |
| **ADS-B** | Unencrypted radio position broadcasts sent by aircraft on `1090 MHz`. |
| **ICAO Hex** | Permanent 6-character hardware ID tied to one specific airframe (for example `a22003`). |
| **Tail / Registration** | Painted registration number on the plane (US planes start with `N`, e.g., `N236NN`). |
| **Callsign** | Flight number currently programmed by pilots (e.g., `AAL123` = American Airlines flight 123). |
| **3-Hour Bucket** | Our anti-duplicate rule: if a plane stays on the runway for 40 minutes, it counts once per 3-hour window instead of 40 fake sightings. |
| **TAS vs GS Winds** | Comparing aircraft True Airspeed (`TAS`) and Ground Speed (`GS`) reveals real-time upper-air wind speed and direction without weather balloons. |

---

Next: **[2. Parts List & Pi Zero Receiver Setup](02-Parts-and-Pi-Zero-Receiver-Setup.md)**
