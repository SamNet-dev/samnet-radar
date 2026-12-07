# 2. Parts List & Pi Zero Receiver Setup

You only need basic hobbyist hardware to start receiving live aircraft around your city.

---

## Hardware Shopping List

| Item | Why You Need It | Notes / Tips |
| :--- | :--- | :--- |
| **Raspberry Pi Zero W / Zero 2 W** (or Pi 3/4/5) | Low-power Linux computer to run the radio decoder 24/7. | Pi Zero uses tiny power; Pi Zero 2 W or Pi 4 has extra headroom if you want everything on one board. |
| **microSD Card (`16 GB+`) + Good Power Supply** | Stores Raspberry Pi OS and decoder software. | Avoid weak phone chargers — low voltage drops USB SDR performance. |
| **1090 MHz RTL-SDR USB Dongle** | Tunes into aviation ADS-B frequency (`1090 MHz`). | Filtered aviation SDR sticks (with a built-in `1090 MHz` LNA/filter) dramatically beat generic TV tuners. |
| **1090 MHz Antenna + Coax Cable** | Picks up signals from overhead and distant flights. | **Placement beats expensive gear:** near an attic window or roof with clear sky view can reach `150–250+ nm`! |
| **USB OTG Adapter** *(Pi Zero only)* | Converts Micro-USB data port to full-size USB-A for the SDR dongle. | Short flexible OTG cable prevents mechanical stress on the Pi port. |

> **Optional Home Server / VPS:**  
> You can run the database + web dashboard directly on a Pi 4/5, **or** offload it to a spare mini-PC/Linux server on your LAN (how SamNet Radar runs) so the Pi Zero focuses 100% on decoding radio packets.

---

## Step 1: Flash Raspberry Pi OS

1. Download **Raspberry Pi Imager** on your computer.
2. Select **Raspberry Pi OS Lite (64-bit or 32-bit)** (no desktop needed — saves RAM).
3. Click **Edit Settings** in the Imager to set:
   - Hostname (for example `adsb-pi`)
   - Username & password
   - Wi-Fi SSID/password (or plug in Ethernet)
   - Enable **SSH** under Services.
4. Flash the SD card, insert it into your Pi with the USB SDR attached, and boot it up.

---

## Step 2: Install `readsb` (ADS-B Radio Decoder)

SSH into your Pi (`ssh pi@adsb-pi.local`), update packages, and install `readsb` + `tar1090`:

```bash
sudo apt update && sudo apt upgrade -y
```

Install `readsb` (well-maintained open-source ADS-B decoder) using the standard upstream installer:

```bash
sudo bash -c "$(wget -O - https://github.com/wiedehopf/adsb-scripts/raw/master/readsb-install.sh)"
```

During setup, enter your **exact home latitude and longitude** so `readsb` can compute aircraft ranges, bearings, and surface positions accurately.

Optionally install `tar1090` on the Pi as well (it serves `/tar1090/data/aircraft.json` cleanly via Nginx/lighttpd):

```bash
sudo bash -c "$(wget -O - https://github.com/wiedehopf/adsb-scripts/raw/master/tar1090-install.sh)"
```

---

## Step 3: Verify Radio Reception

Check that `readsb` is running and receiving live JSON:

```bash
sudo systemctl status readsb
curl -s http://127.0.0.1/tar1090/data/aircraft.json | head -n 30
```

You should see `"now"`, `"messages"`, and `"aircraft": [...]`! If `"aircraft"` is empty at first, move your antenna closer to a window or outdoors and check `sudo readsb --help` / SDR gain settings.

---

Next: **[3. Server Backend & SQLite Collector](03-Server-Backend-and-SQLite-Collector.md)**
