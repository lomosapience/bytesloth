# ByteSloth — Raspberry Pi Zero 2 W Deployment Guide

Target hardware & OS:
- **Board:** Raspberry Pi Zero 2 W (512 MB RAM, ARM64)
- **OS:** Raspberry Pi OS Lite (64-bit, Debian Bookworm)
- **Display:** Waveshare 2.13" e-Paper HAT V4 (`250x122`, 1-bit monochrome, SSD1680)
- **Runtime RAM budget:** `<150 MB` (`~45–65 MB` typical, `mem_limit: 200m` in Compose)

---

## 1. OS Flash & Hardware Prep

1. Flash **Raspberry Pi OS Lite (64-bit)** using Raspberry Pi Imager.
   - Pre-configure Wi-Fi credentials, hostname (e.g. `bytesloth.local`), SSH access, and timezone (`Europe/Stockholm`).
2. Power off the Pi and seat the **Waveshare 2.13" V4 HAT** firmly onto the 40-pin GPIO header.
3. Boot using a stable `5V 2.5A+` power supply to prevent under-voltage brownouts (monitored automatically by the `system_vitals` plugin).

---

## 2. Enable SPI (Required for Waveshare V4)

SSH into the Pi, enable the SPI interface, and reboot:

```bash
sudo raspi-config nonint do_spi 0
sudo reboot
```

After rebooting, verify both hardware device nodes exist:

```bash
ls -l /dev/spidev0.0 /dev/gpiochip0
```

> ByteSloth's `app/display/waveshare_v4.py` uses `gpiozero` (`lgpio` pin factory) + `spidev` on pins `RST=17, DC=25, BUSY=24, PWR=18` — zero dependency on deprecated `RPi.GPIO`.

---

## 3. Install Docker Engine & Compose on the Pi

```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
newgrp docker
docker --version && docker compose version
```

**Recommended on 512 MB Pi Zero 2 W:** Install `zram-tools` so `docker load` decompresses cleanly without stressing the microSD card:

```bash
sudo apt update && sudo apt install -y zram-tools
```

---

## 4. Deploy & Update on Raspberry Pi

### Option A — Standard On-Pi Git Workflow (Recommended for Core Updates)
Clone on the Pi, configure `.env`, and build directly with `docker-compose.pi.yml`:

```bash
git clone https://github.com/lomosapience/bytesloth.git ~/bytesloth
cd ~/bytesloth
cp .env.example .env
docker compose -f docker-compose.pi.yml up -d --build
```

Future core updates stay conflict-free with:

```bash
cd ~/bytesloth && git pull && docker compose -f docker-compose.pi.yml up -d --build
```

> **Git-clean local state:** Runtime state, Soul vitals/memories (`./data/soul/`), Hub-installed plugins (`./data/plugins/`), local-only `.zip` plugins & sprites (`./data/local_plugins/`, `./data/local_sprites/`), and live LLM router overrides (`./data/config/llm_router.yaml`) all live inside git-ignored `./data/`, so `git pull` never conflicts with local customizations.

### Option B — Push Image & Runtime Files from macOS (Direct SSH — No Registry Needed)

From `/Users/lomosapience/Projects/sloth` on your Mac (replace `<pi-user>@<pi-ip>`):

```bash
# 1. Build the arm64 image with Raspberry Pi hardware libs (if not already built)
docker build --platform linux/arm64 --build-arg INSTALL_PI_DEPS=true -t bytesloth:arm64 .

# 2. Create target folder on the Pi and sync runtime files, .env, plugins, hub, and persisted data
ssh <pi-user>@<pi-ip> "mkdir -p ~/bytesloth"
rsync -avz --exclude '__pycache__' --exclude '*.pyc' \
  docker-compose.pi.yml .env config plugins hub_registry data \
  <pi-user>@<pi-ip>:~/bytesloth/

# 3. Stream the arm64 image directly to the Pi over SSH
docker save bytesloth:arm64 | gzip | ssh <pi-user>@<pi-ip> "gunzip | docker load"
```

> **Tip:** Before your first clean Pi sync, if you want to wipe Mac testing logs/snapshots while keeping ByteSloth's birth date and configured birthdays, keep `data/runtime_state.json` and `data/plugins_state.json` and clear `data/snapshots/` and `data/behavior_log.jsonl`.

### Alternative: Pushing via a Container Registry Later
- **Docker Hub:** `docker login` -> `docker tag bytesloth:arm64 <user>/bytesloth:latest` -> `docker push <user>/bytesloth:latest`
- **GitHub Container Registry (`ghcr.io` — free private repos):** `echo "<PAT>" | docker login ghcr.io -u <user> --password-stdin` -> `docker tag bytesloth:arm64 ghcr.io/<user>/bytesloth:latest` -> `docker push ghcr.io/<user>/bytesloth:latest`

---

## 5. Start & Verify on the Pi

SSH into the Pi and launch ByteSloth via `docker-compose.pi.yml`:

```bash
cd ~/bytesloth
docker compose -f docker-compose.pi.yml up -d
docker logs -f bytesloth
```

### Verification Checklist
1. **Physical E-Ink Screen:**
   - Initial full refresh displays ByteSloth (`100x102` portrait + speech bubble + clean status bar with time/date/temp).
   - Cycles 4-frame expressive animations via `displayPartial()` every **3.5s** (`EINK_ANIM_INTERVAL_SEC`), with a full anti-ghosting refresh every **60** partial ticks or whenever the active plugin/caption changes.
2. **Health & Memory Footprint:**
   ```bash
   curl -s http://localhost:8080/health
   docker stats --no-stream bytesloth
   ```
   Confirm `"backend": "waveshare_v4"`, `"plugins_loaded": >= 10` (built-ins plus any installed Hub or local plugins), and memory comfortably under `150 MB`.
3. **Hardware Vitals Check (`system_vitals`):**
   - Confirm `cpu_temp_c`, `mem_pct`, `cpu_pct`, `disk_pct`, and `online` appear live in `/api/state` and the Admin Dashboard (`http://<pi-ip>:8080`).
4. **Reboot Persistence:**
   - `restart: unless-stopped` + atomic `fsync`/`os.replace` writes in `./data/` preserve `sloth_birth_date`, plugin settings, birthdays, behavior logs, and evolution proposals across power cycles.
