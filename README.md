# ByteSloth

**ByteSloth** is a tiny, living AI desktop companion ("cyber-tamagotchi") built for a **Raspberry Pi Zero 2 W** and a **Waveshare 2.13" V4 e-ink display (250×122, 1-bit monochrome)**.

Instead of a static dashboard, ByteSloth is an animated pixel-art sloth who reacts to your day — checking Stockholm weather and SL transit, celebrating birthdays and holidays, tracking FC Barcelona and biathlon, spotting the ISS and Northern Lights, monitoring your homelab, and guarding your home network — while building a persistent personality and memory over time.

---

## Key Features

- **Expressive 1-Bit E-Ink Animations:** Crisp `100×102` 4-frame animated pixel portraits paired with witty short captions, a compact top status bar (time, Wi-Fi, temperature, battery/power), and a live bottom info strip (contextual telemetry or Pi vitals).
- **Shared `SpriteRegistry` & Spotlight Cadence:** Automatically discovers and indexes `100×102` sprites across core, built-in, Hub, and local plugins into a single shared pool selectable by the AI brain, while configurable **Spotlight Cadence** (`SPOTLIGHT_EVERY_N_CYCLES`) ensures all-day events share the screen with everyday plugins.
- **Living Vitals & Persistent Memory:** Tracks 6 core vitals (`restfulness`, `morale`, `fitness`, `focus`, `social`, `satiety`) plus plugin-registered custom stats with tapered decay/recovery, core memories, episodic logs, streak-breaking memory recall, and offline Cabin Fever survival in `./data/soul/`.
- **Conflict-Free Modular Plugin Ecosystem:** Browse, install, and one-click **Update All** plugins from [`lomosapience/bytesloth-plugins`](https://github.com/lomosapience/bytesloth-plugins) into `./data/plugins/`, or upload local-only `.zip` plugins and `vital_mappings.json` into `./data/local_plugins/` and `./data/local_sprites/` — isolated from git so `git pull` never conflicts.
- **Provider-Agnostic LLM Pool Router + Offline Fallback:** Mix generic wire protocols (`openai_compatible`, `gemini`, `anthropic_compatible`) into capability pools (`evolution`, `smart`, `pulse`) with weighted round-robin balancing, optional RPM/TPM/RPD circuit breakers or unlimited local servers, timezone-aware daily resets, live Web UI & validated YAML overrides in `./data/config/llm_router.yaml`, an always-on **On-Device Autonomous Soul** fallback, and zero-token sleep mode (`00:30–07:30`).
- **Lightweight for Pi Zero 2 W:** Runs comfortably under `150 MB` RAM in a single Docker container with crash-safe atomic JSON/YAML persistence on SD cards.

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
All runtime state, Soul vitals & memories (`./data/soul/`), Hub-installed plugins (`./data/plugins/`), local-only plugins/sprites (`./data/local_plugins/`, `./data/local_sprites/`), live LLM router overrides (`./data/config/llm_router.yaml`), schedules, and settings are stored in bind-mounted folders (`./data/` and `./plugins/`), so your Sloth remembers everything across reboots and container updates without conflicting with `git pull`.

---

## Managing ByteSloth (Web Admin Dashboard)

Everything you need to operate your Sloth lives at **`http://<device-ip>:8080`**:

- **Screen Tab:** Watch the live e-ink display, trigger an immediate refresh, preview any plugin sprite, make ByteSloth say a custom phrase, and adjust display/animation cadence.
- **Plugin Hub Tab:**
  - Click **Check for Updates** to browse, install, or one-click **Update All** plugins from [`lomosapience/bytesloth-plugins`](https://github.com/lomosapience/bytesloth-plugins) (SHA-256 verified, extracted to `./data/plugins/`, and hot-reloaded without restarting Docker).
  - Adjust **Spotlight Cadence** (`SPOTLIGHT_EVERY_N_CYCLES`) to control how often all-day high-priority plugins take the spotlight over rotating plugins.
  - Toggle plugins on/off, edit inline settings, or upload all-in-one `.zip` packages (including `local_only: true` plugins and `vital_mappings.json` installed cleanly under `./data/local_plugins/` and `./data/local_sprites/`).
  - **Built-in & Registry Plugins include:** Everyday Hoodie (`core_hoodie`), Pi Vitals (`system_vitals`), Weather Outfits (`weather_outfits`), Celebrations & Birthdays (`celebrations`), Calendar Appointments (`calendar_events`), Direct Chat (`direct_chat`), Tarantino Fan (`tarantino_fan`), Tech Radar (`tech_radar`), Swedish Fika (`swedish_fika`), Sloth Fitness & Fun (`daily_hobbies`), FC Barcelona (`fc_barcelona`), Biathlon (`biathlon`), Jewish Holidays (`jewish_holidays`), Weekend DJ (`weekend_dj`), Homelab Monitor (`homelab_ops`), Home LAN Radar (`lan_radar`), Home Perimeter Defender (`perimeter_defender`), ISS Overhead (`iss_overhead`), Solar Flare & Aurora (`solar_flare`), and Stockholm SL Transit (`stockholm_transit`).
- **AI Models Tab:** Manage the unified, generic **LLM Routing Pools & Live Quotas / Providers / Models & Quotas** console. Configure any endpoint via generic wire protocols (`openai_compatible`, `gemini`, `anthropic_compatible`), **Ping** providers, **Fetch Models**, set optional per-model RPM/TPM/RPD limits (or leave blank for unlimited local servers), assign models to `evolution` / `smart` / `pulse` pools, or edit validated YAML directly in `./data/config/llm_router.yaml`. If external tiers are busy or offline, ByteSloth automatically fails over to its built-in On-Device Autonomous Soul.
- **Soul & Memory Tab:** Inspect Living Vitals (`restfulness`, `morale`, `fitness`, `focus`, `social`, `satiety`) plus custom plugin stats, `Days Alive`, distilled core memories, and episodic log.
- **Evolution Tab:** Review once-daily self-improvement proposals generated from your Sloth's lived memories, vitals, and behavior patterns — including vital/stat evolutions and copyable prompts usable with any coding agent.
- **Interactive Plugin Tabs:** Plugins that declare an interactive panel automatically add their own tab when installed — for example:
  - **Direct Chat:** Send messages directly to ByteSloth and get immediate e-ink + dashboard replies using the shared `SpriteRegistry`.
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
- **No Plaintext API Keys in Router Config:** `llm_router.yaml` schema validation explicitly forbids inline `api_key` or `secret` fields; providers reference secrets exclusively by environment variable name (`api_key_env`).
- **Local Personal Data:** Birthdays, appointments, transit stops, and LAN device lists are stored exclusively in your local `./data/` directory.

---

## Further Documentation

- **[`docs/PI_DEPLOYMENT_GUIDE.md`](docs/PI_DEPLOYMENT_GUIDE.md)** — Detailed Raspberry Pi Zero 2 W hardware, SPI, and ARM64 Docker deployment guide.
- **[`docs/ROADMAP_AND_PROGRESS.md`](docs/ROADMAP_AND_PROGRESS.md)** — Completed milestones and upcoming features (Core Updates, Full Security Hardening).
- **[`lomosapience/bytesloth-plugins`](https://github.com/lomosapience/bytesloth-plugins)** — Community & optional plugin catalog and packaging scripts.
- **Interactive HTTP API Reference:** Available automatically on any running ByteSloth instance at `http://<device-ip>:8080/docs`.
