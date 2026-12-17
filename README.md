# ByteSloth

**ByteSloth** is a tiny, living AI desktop companion ("cyber-tamagotchi") built for a **Raspberry Pi Zero 2 W** and a **Waveshare 2.13" V4 e-ink display (250×122, 1-bit monochrome)**.

Instead of a static dashboard, ByteSloth is an animated pixel-art sloth who reacts to your day — checking Stockholm weather and SL transit, celebrating birthdays and holidays, tracking FC Barcelona and biathlon, spotting the ISS and Northern Lights, monitoring your homelab, and guarding your home network — while building a persistent personality and memory over time.

---

## Key Features

- **Expressive 1-Bit E-Ink Animations:** Crisp `100×102` 4-frame animated pixel portraits paired with witty short captions, a compact top status bar (time, Wi-Fi, temperature, battery/power), and a live bottom info strip (contextual telemetry or Pi vitals).
- **Living Soul & Persistent Memory:** Each ByteSloth tracks its age (`Days Alive`), evolves personality traits (`sarcasm`, `curiosity`, `caffeine_need`, `morale`, `cabin_fever`), remembers milestones across reboots in `./data/soul/`, and survives offline stretches gracefully.
- **Modular Plugin Ecosystem:** Install, configure, and update behaviors in one click from the Admin Dashboard via the remote plugin catalog ([`lomosapience/bytesloth-plugins`](https://github.com/lomosapience/bytesloth-plugins)) — no container restarts needed.
- **Priority AI Brain Chain + Offline Fallback:** Combine local LLMs (Ollama / llama.cpp), Google Gemini, or OpenRouter in priority order, with an always-on **On-Device Autonomous Soul** fallback when offline (plus zero-token nighttime sleep mode `00:30–07:30`).
- **Lightweight for Pi Zero 2 W:** Runs comfortably under `150 MB` RAM in a single Docker container with crash-safe atomic JSON persistence on SD cards.

---

## Building the Device (Hardware)

### Bill of Materials
| Component | Notes |
| --- | --- |
| **Raspberry Pi Zero 2 W** | With pre-soldered 40-pin GPIO header (recommended) |
| **Waveshare 2.13" e-Paper HAT (V4)** | 250×122 black & white partial-refresh e-ink HAT |
| **microSD Card (16 GB+)** | Flashed with **Raspberry Pi OS Lite (64-bit, Bookworm)** |
| **5V USB Power Supply** | Micro-USB power adapter + cable (or PiSugar / UPS HAT) |
| **Case / Stand** *(optional)* | 3D-printed desktop enclosure with a 2.13" display cutout |

### Assembly & Host Preparation
1. **Flash Raspberry Pi OS Lite (64-bit)** using Raspberry Pi Imager with SSH and Wi-Fi pre-configured.
2. **Power off the Pi** and firmly seat the **Waveshare 2.13" V4 HAT** onto all 40 GPIO pins (make sure the display aligns over the board, not hanging off the wrong side).
3. **Boot the Pi and enable SPI:**
   ```bash
   sudo raspi-config
   # Interface Options -> SPI -> Yes -> Reboot
   ```
4. **Install Docker & Docker Compose** on the Pi (`curl -fsSL https://get.docker.com | sh && sudo usermod -aG docker $USER`).

For complete OS flashing, SPI verification, and building/pushing ARM64 images from a Mac over SSH, see **[`docs/PI_DEPLOYMENT_GUIDE.md`](docs/PI_DEPLOYMENT_GUIDE.md)**.

---

## Installing & Running ByteSloth

### Option 1 — Run on Raspberry Pi Zero 2 W (E-Ink Hardware)
```bash
git clone https://github.com/lomosapience/bytesloth.git ~/bytesloth
cd ~/bytesloth
cp .env.example .env
# Edit .env to set GEMINI_API_KEY (or leave blank to configure local Ollama/models in the Web UI)

docker compose -f docker-compose.pi.yml up -d
```
Wait ~15 seconds for startup, then open **`http://<your-pi-ip>:8080`** in a browser.

### Option 2 — Try Locally on macOS / Linux (Web Simulator)
You can develop, test plugins, and preview the exact 1-bit `250×122` e-ink screen on your laptop without any hardware:
```bash
git clone https://github.com/lomosapience/bytesloth.git
cd bytesloth
cp .env.example .env
docker compose up --build
```
Open **[http://localhost:8080](http://localhost:8080)**.  
*(Local Ollama on your host is reachable from Docker at `http://host.docker.internal:11434/v1`.)*

### Persistence & Reboots
All runtime state, Soul memories, installed plugins, schedules, and settings are stored in bind-mounted folders (`./data/` and `./plugins/`), so your Sloth remembers everything across reboots and container updates.

---

## Managing ByteSloth (Web Admin Dashboard)

Everything you need to operate your Sloth lives at **`http://<device-ip>:8080`**:

- **Screen Tab:** Watch the live e-ink display, trigger an immediate refresh, preview any plugin sprite or scenario, make ByteSloth say a custom phrase, and adjust display/animation cadence.
- **Plugin Hub Tab:**
  - Click **Check for Updates** to browse and install plugins in one click from [`lomosapience/bytesloth-plugins`](https://github.com/lomosapience/bytesloth-plugins) (SHA-256 verified and hot-reloaded without restarting Docker).
  - Toggle plugins on/off, edit inline settings, or manually upload a `.zip` package.
  - **Built-in & Registry Plugins include:** Everyday Hoodie (`core_hoodie`), Pi Vitals (`system_vitals`), Weather Outfits (`weather_outfits`), Celebrations & Birthdays (`celebrations`), Calendar Appointments (`calendar_events`), Swedish Fika (`swedish_fika`), Sloth Fitness & Fun (`daily_hobbies`), FC Barcelona (`fc_barcelona`), Biathlon (`biathlon`), Jewish Holidays (`jewish_holidays`), Weekend DJ (`weekend_dj`), Homelab Monitor (`homelab_ops`), Home LAN Radar (`lan_radar`), Home Perimeter Defender (`perimeter_defender`), ISS Overhead (`iss_overhead`), Solar Flare & Aurora (`solar_flare`), and Stockholm SL Transit (`stockholm_transit`).
- **Models / Brain Chain Tab:** Add, reorder, ping, and test AI providers (local Ollama, llama.cpp, Gemini Cloud, OpenRouter). If a primary model goes to sleep or hits a quota limit, ByteSloth automatically fails over to the next tier and finally to its built-in On-Device Soul.
- **Soul & Memory Tab:** Inspect ByteSloth's `Days Alive`, personality trait bars, distilled core memories, and episodic log.
- **Evolution Tab:** Review once-daily self-improvement proposals generated from your Sloth's lived memories and behavior patterns.
- **Interactive Plugin Tabs:** Plugins that declare an interactive panel automatically add their own tab when installed — for example:
  - **Home Radar:** Discover LAN devices, track friends' arrivals/departures, and mark devices as `Skip Nmap`.
  - **Perimeter Guard:** View your home LAN security grade (`A–F`), allowlist findings, and toggle the one-click **Nmap Kill Switch**.
  - **SL Transit:** Search nearby Stockholm SL stops by home address/area, pick transport modes (`SHIP`, `BUS`, `METRO`, `TRAIN`, `TRAM`), and set personal commute windows.

---

## Updating ByteSloth

- **Update plugins (zero downtime):** Open **Plugin Hub -> Check for Updates -> Update**.
- **Update ByteSloth core on your Pi:**
  ```bash
  cd ~/bytesloth && git pull && docker compose -f docker-compose.pi.yml up -d --build
  ```

---

## Privacy & Security Design

- **Isolated Container:** Runs in standard Docker bridge mode with **zero extra Linux capabilities** (`cap_add` none, no `network_mode: host`).
- **Least-Privilege Optional Host Probes:** Network plugins (`lan_radar`, `perimeter_defender`) stay completely dormant unless you explicitly install their optional systemd timers on the Pi host. Each probe runs under its own unprivileged system user with empty Linux capabilities and writes only to a one-way read-only drop-box mounted into Docker (`:ro`).
- **Safe-by-Default Kill Switch:** `perimeter_defender` starts paused (`scan_enabled: false`) until you exclude sensitive devices and arm it in the Admin Dashboard.
- **Local Personal Data:** Birthdays, appointments, transit stops, and LAN device lists are stored exclusively in your local `./data/` directory.

---

## Further Documentation

- **[`docs/PI_DEPLOYMENT_GUIDE.md`](docs/PI_DEPLOYMENT_GUIDE.md)** — Detailed Raspberry Pi Zero 2 W hardware, SPI, and ARM64 Docker deployment guide.
- **[`docs/ROADMAP_AND_PROGRESS.md`](docs/ROADMAP_AND_PROGRESS.md)** — Completed milestones and upcoming features (Core Updates, Full Security Hardening).
- **[`lomosapience/bytesloth-plugins`](https://github.com/lomosapience/bytesloth-plugins)** — Community & optional plugin catalog and packaging scripts.
- **Interactive HTTP API Reference:** Available automatically on any running ByteSloth instance at `http://<device-ip>:8080/docs`.
