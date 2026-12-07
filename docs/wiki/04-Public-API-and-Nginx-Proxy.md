# 4. Public REST API & Nginx Rate Limiting

To power live searches, tail lookups, upper-air winds, and the interactive API docs, we run `backend/radar_api.py` behind **Uvicorn** and **Nginx**.

---

## Step 1: Install the `systemd` Service

Review `deploy/systemd/samnet-radar-api.service` first — notice the built-in resource limits (`MemoryMax=256M`, `CPUQuota=60%`, `--workers 1 --limit-concurrency 64`) so a traffic spike on a Raspberry Pi or small VM won't crash your box.

Check file ownership so `www-data` can read the database and log API metrics cleanly:

```bash
sudo chown -R www-data:www-data /opt/samnet-radar/data /var/www/html/radar
```

*(Note: if cron runs `radar_stats.py` as `root`, add `chmod 664` or run cron as `www-data` too so both processes share WAL files without permission issues! Running the cron job as `www-data` is the cleanest setup.)*

Enable and start the service:

```bash
sudo cp /opt/samnet-radar/deploy/systemd/samnet-radar-api.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now samnet-radar-api
sudo systemctl status samnet-radar-api
```

Verify locally:

```bash
curl -s http://127.0.0.1:8099/health
```

You should see `{"status":"ok", ...}`!

---

## Step 2: Configure Nginx Reverse Proxy + HTTP 429 Protection

Why rate-limit? If someone scripts a tight `while True` loop against `/radar/api/v1/live`, Nginx stops them at the edge before Python/SQLite wastes CPU.

1. Copy the shared rate-limit zone file from `deploy/nginx-radar.conf`:

```nginx
# /etc/nginx/conf.d/radar-ratelimit.conf
limit_req_zone $binary_remote_addr zone=radar_api_ip:10m rate=5r/s;
limit_conn_zone $binary_remote_addr zone=radar_api_conn:10m;
```

2. Inside your HTTPS `server { ... }` block (for example `/etc/nginx/sites-available/samnet`), add:

```nginx
location @radar_429 {
    default_type application/json;
    add_header Access-Control-Allow-Origin "*" always;
    add_header Retry-After "5" always;
    return 429 '{"error":"rate_limited","message":"Limit: 5 req/s (burst 15), max 10 concurrent connections per IP."}';
}

location ^~ /radar/api/ {
    error_page 429 = @radar_429;
    limit_req zone=radar_api_ip burst=15 nodelay;
    limit_req_status 429;
    limit_conn radar_api_conn 10;
    limit_conn_status 429;

    # IMPORTANT: Keep the trailing slash (/) so Nginx strips /radar/api/ when forwarding to FastAPI
    proxy_pass http://127.0.0.1:8099/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 15s;
    add_header Cache-Control "no-store" always;
}

# Proxy live aircraft.json / receiver.json from your Pi Zero without exposing its LAN IP publicly
location /radar-data/ {
    proxy_pass http://<PI-ZERO-IP>/tar1090/data/;
    proxy_http_version 1.1;
    proxy_buffering off;
    add_header Cache-Control "no-store" always;
}

location = /radar { return 301 /radar/; }
location ^~ /radar/ {
    alias /var/www/html/radar/;
    index index.html;
    try_files $uri $uri/ =404;
    add_header Cache-Control "no-store" always;
}
```

Test and reload Nginx:

```bash
sudo nginx -t && sudo systemctl reload nginx
```

---

## Step 3: Enable Free HTTPS with Certbot

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d yourdomain.com -d www.yourdomain.com
```

---

Next: **[5. Web UI: Live Map, Stats Dashboard & API Docs](05-Web-UI-Map-Stats-and-API-Docs.md)**
