# Welcome to the SamNet Radar Guide

Welcome! This wiki walks you step-by-step through how **SamNet Radar** works and how you can build your own self-hosted flight radar, historical analytics dashboard, REST API, and daily open dataset from scratch — explained in plain English.

- **Live Project:** [https://www.samnet.dev/radar/](https://www.samnet.dev/radar/)
- **Live Stats & Insights:** [https://www.samnet.dev/radar/stats/](https://www.samnet.dev/radar/stats/)
- **Live API Docs:** [https://www.samnet.dev/radar/api-docs/](https://www.samnet.dev/radar/api-docs/)
- **Source Code:** [https://github.com/SamNet-dev/samnet-radar](https://github.com/SamNet-dev/samnet-radar)

---

## Chapters

1. **[Architecture: How It All Connects](01-Architecture-How-It-All-Connects.md)** — Plain-English overview of radio capture, decoding, storage, API, and UI.
2. **[Parts List & Pi Zero Receiver Setup](02-Parts-and-Pi-Zero-Receiver-Setup.md)** — Antenna, SDR dongle, Raspberry Pi Zero, and `readsb` installation.
3. **[Server Backend & SQLite Collector](03-Server-Backend-and-SQLite-Collector.md)** — Setting up the Python collector, 3-hour sighting deduplication, and SQLite archive.
4. **[Public REST API & Nginx Rate Limiting](04-Public-API-and-Nginx-Proxy.md)** — Running FastAPI with `systemd`, reverse-proxying with Nginx, and protecting against overload.
5. **[Web UI: Live Map, Stats Dashboard & API Docs](05-Web-UI-Map-Stats-and-API-Docs.md)** — Serving the frontend pages and customizing them for your station.
6. **[Open Data Sync & Troubleshooting](06-Open-Dataset-and-Troubleshooting.md)** — Using the CC BY 4.0 DFW dataset, GitHub Actions auto-sync, and fixing common issues.
