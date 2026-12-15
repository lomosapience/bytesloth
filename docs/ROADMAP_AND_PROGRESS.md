# ByteSloth — Current Progress & Roadmap

**Last Saved:** 2026-12-13  
**Current Version:** `v1.3+` (10 built-in plugins · 44 emotions · 176 animated `100x102` 1-bit frames · `16/16` tests passing)  
**Sloth Birth Date:** `2026-12-13` (persisted in `./data/runtime_state.json`)

---

## 1. Completed & Verified

### Core Runtime & Architecture
- **Triple-Loop Decoupled Service (`app/core/service.py`):**
  1. **Slow AI Brain Loop (`15 min`):** Polls enabled plugins concurrently, resolves priority + ambient context, consults Gemini (`google-genai` Structured Outputs with `gemini-3.5-flash-lite`), and logs every change.
  2. **Real-Time Event Watcher (`15s–45s`):** Immediately refreshes on deterministic `event_signature` transitions (match kickoff/goals/HT/FT, biathlon race start/live/finish, homelab outages, critical system vitals) without redundant LLM calls.
  3. **Fast Animation Ticker (`0.33s` on `mock` Web UI / `3.5s` on `waveshare_v4`):** Cycles 4-frame `100x102` 1-bit animations with anti-ghosting full refreshes every `60` partial updates or on state changes.
- **AI-First Behavior & AI-Native Logging (`app/core/brain.py`):**
  - Every emotion/speech decision consults Gemini first (`BrainOutput(emotion, caption, reason)`), except zero-token sleep mode (`00:30–07:30`) and autonomous offline/low-memory critical survival guards.
  - Append-only AI-readable JSONL transition log (`./data/behavior_log.jsonl`, served at `GET /api/behavior-log`).
  - Persistent `sloth_birth_date` and live age calculation (`format_sloth_age`) injected into every AI context so ByteSloth always knows his exact age (`Day 0` born today, `N days old`, etc.).
- **Crash-Safe SD Card Persistence (`app/core/persistence.py`):**
  - Atomic `tempfile + fsync + os.replace` writes for `./data/plugins_state.json`, `./data/runtime_state.json`, and `./data/proposals/`.
- **Clean 1-Bit E-Ink Renderer (`app/core/renderer.py`):**
  - `250x122` `mode="1"` canvas: minimalist top status bar (blinking dot, time, date, right-aligned temperature — top-right plugin pill removed), `100x102` close-up portrait panel (left), `142x102` speech bubble (right), dark-mode sleep inversion.
- **Daily Character Progression / Evolution Engine (`app/core/evolution.py`):**
  - Samples up to 4 diverse `250x122` screenshots/day (`./data/snapshots/YYYY-MM-DD/`), stitches them into 1 `512x256` 2x2 contact sheet, computes pure-Python daily metrics, and makes **1 multimodal Gemini call/day** to emit ready-to-run `agy` CLI change proposals (`./data/proposals/proposals.jsonl` + `<id>.md`).
- **Web Admin Dashboard & Local Plugin Hub (`app/web/`, port `8080`):**
  - Cross-browser `<canvas>` live MJPEG viewer (`/api/screen/stream`), animation speed/cadence controls, dynamic plugin simulator buttons, AI behavior log viewer, Plugin Hub with hot-reload & `.zip` upload (`./hub_registry/`), generic `date_events` AI-assisted event editor, and Evolution tab with `Copy agy Prompt`.

### Built-In Plugins (10 Total — All 4-Frame `100x102` 1-Bit Close-Up Portraits)
1. `system_vitals` (priority `100`): Zero-dep local telemetry (CPU temp, RAM %, CPU %, Disk %, Pi `get_throttled` under-voltage/thermal, TCP connectivity). Runs **autonomously offline** (`autonomous=True`, `override_sleep=True` for severe hardware alerts) with 4 custom portraits (`overheat`, `low_memory`, `cpu_overload`, `offline`).
2. `celebrations` (priority `98`): Generic, reusable `Birthdays & Special Dates` plugin using `type: date_events` (`POST /api/plugins/{id}/events`). Preserves `full_date` + `origin_year` for exact Day-0 / age calculations; AI picks the best existing face (`birthday_party`, `birthday_cake`, `wife_birthday`, `new_year_santa`) or opens an `agy` Evolution Proposal for missing costumes.
3. `jewish_holidays` (priority `92`): Live keyless **Hebcal API** (6h cache) for exact astronomical Stockholm Friday candle lighting, Saturday Havdalah, Hanukkah candle nights `1–8` at sunset, and Passover dynamically for any year + offline fallback.
4. `fc_barcelona` (priority `85`): Live keyless **ESPN API** fixtures & real-time match tracking (pre-match, kickoff, goals with scorer, half-time, full-time).
5. `homelab_ops` (priority `85`): Configurable HTTP/TCP endpoint health monitoring (`monitoring`, `alert`, `fixing`, `resolved`).
6. `biathlon` (priority `80`): Live keyless **IBU Biathlon World Cup `.ics` feed** (pure-Python RFC 5545 parser, 6h cache) with real-time Pre-Race, Race Start, Live Race, and Race Finish transitions + verified 2026/2027 offline stage fallback.
7. `weather_outfits` (priority `70`): Live keyless **Open-Meteo** weather (ambient temp + rain/summer costumes).
8. `weekend_dj` (priority `50`): Friday evening (`17:00+`) and weekend DJ vibes (`vibing`, `dj_scratch`, `tgif_party`, `weekend_chill`).
9. `swedish_fika` (priority `45`): Stockholm fika windows (`10:00–10:30`, `15:00–15:30`) and Nordic winter blues (`fika_cozy`, `fika_eating`, `winter_blues`, `low_battery`).
10. `core_hoodie` (priority `10`): Everyday baseline with 8 matching close-up portraits (`coding`, `coffee`, `idea`, `smug`, `shocked`, `panic`, `facepalm`, `sleep`) + Programmer's Day (Day 256).

### Packaging, Skills & Tests
- **Docker Image:** `bytesloth:arm64` (`python:3.12-slim-bookworm`, `linux/arm64`, builds `liblgpio v0.2.2` + `gpiozero` + `spidev`, ~44 MB live RAM).
- **Self-Updating Skills:** `.agent/skills/slice-character-sprites/SKILL.md` (6 learned edge cases) and `.agent/skills/create-bytesloth-plugin/SKILL.md` (5 learned edge cases).
- **Test Suite:** `16/16` passing (`.venv/bin/pytest -v`).

---

## 2. Next Iterations Roadmap

### Iteration A — Full Device & Container Security Hardening *(Planned — After Core Capabilities Verified)*
Lock down the Raspberry Pi host, container boundary, and Admin Dashboard using defense-in-depth (preventing container escape and unauthorized LAN/remote access):
1. **Host OS & SSH Hardening:**
   - Disable password SSH logins completely (`PasswordAuthentication no`, SSH key-only access) + host firewall (`ufw` default deny incoming).
   - Keep any optional host probes (such as `lan_radar`'s `sloth-lan-probe.timer`) running under dedicated unprivileged system users (`sloth-radar`, `/usr/sbin/nologin`) with empty `CapabilityBoundingSet=`, `ProtectSystem=strict`, `ProtectHome=yes`, and one-way `:ro` bind mounts into Docker.
2. **Peer-to-Peer / Mutual-TLS Admin Access (Primary):**
   - Restrict Admin Dashboard (`8080`) access exclusively to authorized devices via **mutual TLS (mTLS) client certificates** (reverse proxy such as Caddy/Nginx requiring a client cert installed on your phone/laptop), **Bluetooth PAN tethering** (peer-to-peer local link), or **WireGuard / Tailscale** (`127.0.0.1:8080` behind encrypted tunnel) so untrusted LAN devices cannot reach the Admin UI at all.
3. **Container Anti-Escape Hardening:**
   - Keep strict Docker bridge networking (never `network_mode: host`, never `--privileged`, never `NET_ADMIN`/`NET_RAW`).
   - Apply `cap_drop: [ALL]`, `security_opt: ["no-new-privileges:true"]`, dedicated non-root container UID mapped only to `spi`/`gpio` groups, and read-only root filesystem where possible.
4. **Application & Plugin Supply-Chain Hardening:**
   - Add optional `ADMIN_TOKEN` / `ADMIN_PASSWORD_HASH` middleware protecting mutating `/api/*` endpoints via signed HTTP-only session cookie + CSRF check.
   - Gate `/api/hub/upload` behind admin auth + SHA-256 verification / feature toggle (`ALLOW_ZIP_UPLOAD=false` in hardened production mode).

### Iteration B — Raspberry Pi Zero 2 W Hardware Bring-Up
- Follow [`docs/PI_DEPLOYMENT_GUIDE.md`](PI_DEPLOYMENT_GUIDE.md):
  - Flash 64-bit Raspberry Pi OS Lite, enable SPI, install Docker, push `bytesloth:arm64` via SSH (`docker save | gzip | ssh ... docker load`) + `rsync` config/plugins/data.
  - Verify physical Waveshare 2.13" V4 partial/full refresh quality, ghosting resistance, real Pi CPU temp & `get_throttled` readings, `<150 MB` RAM, and reboot persistence.

### Iteration C — Mac-to-Pi `agy` Subscription Evolution Sync *(Separate Iteration)*
- Keep the 512 MB Pi Zero 2 W ultra-lightweight (no `agy` installed on the Pi).
- Add a Mac-side CLI helper script (e.g., `scripts/sync_evolution.py`) that:
  1. Fetches pending proposals from the Pi over VPN (`GET http://<pi-vpn-ip>:8080/api/evolution`).
  2. Lets you pick a proposal and runs local `agy` on your Mac (using your Google/Antigravity subscription) to generate sprites/plugins/code and run `pytest`.
  3. Syncs updated `./plugins/` to the Pi via `rsync` and calls `POST http://<pi-vpn-ip>:8080/api/plugins/reload` for zero-downtime hot-reload (or triggers SSH image rebuild if core `app/` changed).
  4. Marks the proposal `applied` on the Pi.

### Iteration D — Decoupled Core Updates & Generic Plugin Platform *(Planned)*
Keep ByteSloth core minimal and decoupled from individual plugins so core releases are rare, clean, and independent of plugin churn:
- **Generic Declarative Plugin UI Bridge *(Completed in v2.0)*:** Any plugin can declare `ui_panel` (`two_column_tracker`) and `setup_guide` in `plugin.yaml` and implement `get_ui_state()` + `handle_action()` in `provider.py`, served via `GET /api/plugins/{id}/view` and `POST /api/plugins/{id}/action/{action}` with zero plugin-specific routes or frontend code in core.
- **Core Version & Update Checker *(Future Core Feature)*:**
  - Track `CORE_VERSION` in `app/config.py` / `app/main.py` and check `lomosapience/bytesloth` GitHub Releases / tags from the Admin Dashboard (similar to the Plugin Hub update checker).
  - Show a clean `"Core Update Available"` banner with release changelog and copyable Pi update commands (or optional webhook/watchtower container image pull if publishing to GHCR).
  - Enforce `min_core_version` compatibility hints in the Plugin Hub whenever a new registry plugin requires a newer ByteSloth core release.
- **Optional Container Registry (`ghcr.io`):** Optionally build & publish `linux/arm64` images via GitHub Actions so Raspberry Pi upgrades become a single `docker compose pull && docker compose up -d` instead of building on-device.
