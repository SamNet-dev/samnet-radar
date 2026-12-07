# 5. Web UI: Live Map, Stats Dashboard & API Docs

All three web pages are pure static HTML/CSS/JS — **no Node.js build step required**.

---

## Step 1: Copy Static Web Files

```bash
sudo mkdir -p /var/www/html/radar/stats/data /var/www/html/radar/api-docs
sudo cp /opt/samnet-radar/web/radar/index.html /var/www/html/radar/index.html
sudo cp /opt/samnet-radar/web/stats/index.html /var/www/html/radar/stats/index.html
sudo cp /opt/samnet-radar/web/api-docs/index.html /var/www/html/radar/api-docs/index.html
sudo chown -R www-data:www-data /var/www/html/radar
```

---

## Step 2: Point the Map & Dashboard to Your Domain & Station

Check these places if you are hosting under your own domain (not `samnet.dev`):

1. **In `web/radar/index.html`:**
   - Update `DFW_LAT` / `DFW_LON` (around line 1159) to center the Leaflet map, range rings, distance calculations, and local forecast widget over your station coordinates.
   - Verify `AIRCRAFT_URL` matches your Nginx proxy route (defaults to `"/radar-data/aircraft.json"`).
   - Update `<title>`, meta tags, and the bottom-left **Home** button link.
2. **In `web/stats/index.html` & `web/api-docs/index.html`:**
   - Replace `https://www.samnet.dev` URLs in code snippets / SEO tags with your domain, or keep relative `/radar/api/...` endpoints.
3. **Attribution Requirement (Apache-2.0 + `NOTICE`):**
   - You are welcome to modify and self-host the entire UI, just **keep a visible credit link back to SamNet Radar** (`https://www.samnet.dev/radar/` & `https://github.com/SamNet-dev/samnet-radar`) as noted in [`NOTICE`](../../NOTICE).

---

## Step 3: Verify Every Page in Your Browser

Open these three URLs on your domain:
- `https://yourdomain.com/radar/` — Live airspace map with real-time plane count, altitude coloring, tracks, and **Stats & API** button.
- `https://yourdomain.com/radar/stats/` — Overview KPIs, **Insights** (Hall of Fame, Loyalty, Traffic Banks, Military/Heavy Log, Live Winds Aloft, 360° Polar Reach), **Leaderboard**, **Airlines**, **Types**, **API Access**, and **Help**.
- `https://yourdomain.com/radar/api-docs/` — Standalone REST API reference + live JSON request tester.

---

Next: **[6. Open Data Sync & Troubleshooting](06-Open-Dataset-and-Troubleshooting.md)**
