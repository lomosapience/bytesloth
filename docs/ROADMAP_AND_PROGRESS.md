# ByteSloth — Current Progress & Roadmap

**Last Saved:** 2026-12-17  
**Current Version:** `v2.0` (`37/37` core tests passing · `18/18` plugin registry tests passing · 13 remote registry plugins in `lomosapience/bytesloth-plugins`)  
**Hardware Status:** Live on Raspberry Pi Zero 2 W (`crazysloth`, 64-bit Bookworm) + Waveshare 2.13" V4 E-Ink Display (`250x122`, 1-bit monochrome)  
**Sloth Birth Date:** `2026-12-13` (persisted in `./data/runtime_state.json`)

---

## 1. Completed & Verified

### Core Runtime & Architecture (`lomosapience/bytesloth`)
- **Priority Model Router & Circuit Breaker (`app/core/model_router.py`, `./data/models_chain.json`):**
  - Ordered failover (`1 -> N`) across local OpenAI-compatible servers (Ollama, llama.cpp), Gemini Cloud (`google-genai`), and OpenRouter, with `1.5s` health probe, 5-minute cooldown backoff, and seamless fallback to the **On-Device Autonomous Soul Engine**.
- **On-Device Living Soul & Memory Engine (`app/core/soul.py`, `./data/soul/`):**
  - Persistent `identity.json` (traits, `days_alive`, `cabin_fever` `0..100`), `core_memories.json`, `episodic_log.jsonl`, and pre-cached `offline_deck.json`.
  - Autonomous background reflection every 6 LLM cycles, offline Cabin Fever escalation (`CF %`), and one-time `RECONNECTED_AFTER_ISOLATION` euphoria.
- **Triple-Loop Decoupled Service (`app/core/service.py`):**
  - Slow AI Brain Loop (`15 min`), Real-Time Event Watcher (`15s–60s` with immediate live-event yield and live `info_line` minute sync), and Fast Animation Ticker (`0.33s` on Web preview / `3.5s` on Waveshare V4 with anti-ghosting full refreshes).
- **1-Bit E-Ink Renderer (`app/core/renderer.py`):**
  - `250x122` `mode="1"` canvas with 14px top status bar (pixel Wi-Fi glyph, dynamic battery/USB power indicator, crisp `3x3` hollow degree ring `°`, live `HH:MM` clock), `100x102` 4-frame animated close-up portrait (left), `142x102` speech bubble + bottom contextual info/vitals strip (right), and dark-mode sleep inversion (`00:30–07:30`).
- **Experience-Driven Evolution Engine v2 (`app/core/evolution.py`):**
  - Feeds `SoulEngine` identity, core memories, episodic memory notes, and multi-day boredom/streak/transition-loop metrics alongside a daily `2x2` visual contact sheet to propose `local` vs. `registry` improvements (`inspired_by` chips, pending-only badge count, collapsed resolved proposals).
- **Generic Zero-Core-Change Plugin UI Platform (`app/core/plugin_base.py`, `app/main.py`, `app/web/`):**
  - Supports both declarative `ui_panel: two_column_tracker` and **sandboxed embedded `ui_panel: custom_page`** (`plugins/<id>/ui/index.html`) served strictly jailed at `GET /api/plugins/{id}/ui/{asset_path}` (`Cache-Control: no-store`, `X-Content-Type-Options: nosniff`) inside `<iframe sandbox="allow-scripts allow-forms">` with a scoped `window.postMessage` bridge (`bytesloth:getView`, `bytesloth:action`, `bytesloth:resize`, `bytesloth:toast`).
  - Remote GitHub Registry client (`app/core/registry.py`) with SHA-256 verification, SemVer update checks, cache invalidation on zip upgrade, inline loading spinners on Hub buttons, and `Cache-Control: no-cache` on `/` and `/static/*`.
- **Crash-Safe Persistence & Clean Docs:**
  - Atomic `tempfile + fsync + os.replace` writes (`app/core/persistence.py`), cleaned legacy zips from `./hub_registry/`, and rewritten user-focused `README.md` (hardware build, install, and dashboard management).

### Built-In Core Plugins & Remote Registry (`lomosapience/bytesloth-plugins`, 13 Packaged Plugins)
- **Built-in Core Baseline (`./plugins/`):** `core_hoodie` (8 portraits), `system_vitals` (`priority: 100`, autonomous offline + Pi battery/throttled telemetry), `celebrations` (`priority: 98`, recurring `date_events`), `weather_outfits` (`priority: 60`, Open-Meteo).
- **Remote GitHub Registry (`registry.json` — 13 Plugins, All 4-Frame `100x102` 1-Bit Sprites):**
  1. `calendar_events` `v1.0.1` (`priority: 95`): One-time dated/timed appointments with staged reminders, start-time expiry, and AI sprite proposals.
  2. `lan_radar` `v1.3.0` (`priority: 94`, embedded `custom_page` UI): Least-privilege `sloth-radar` host probe (`ip -4 neigh show` `REACHABLE`-only, `/var/lib/bytesloth-radar:/app/radar:ro`), newcomer alerts, multi-device friend tracking, inline friend renaming, and 1-click `Skip Nmap` exclusions synced to `data/guard_control/policy.json`.
  3. `jewish_holidays` `v1.0.0` (`priority: 92`): Keyless Hebcal API for exact Stockholm Shabbat candle-lighting/Havdalah, Hanukkah, and Passover.
  4. `perimeter_defender` `v1.1.0` (`priority: 90`, embedded `custom_page` UI): Isolated daily `03:30` `sloth-guard` host audit (`nmap -sT -sV` + passive NSE, RFC1918-only, `/var/lib/bytesloth-guard:/app/guard:ro`), safe-by-default Admin Dashboard **Kill Switch**, Home Radar MAC+IP exclusions, Grade `A–F` scoring, and allowlist management.
  5. `stockholm_transit` `v1.4.0` (`priority: 88`, embedded `custom_page` UI + CLI setup): Keyless Trafiklab SL Transport v1 API, address-first nearby stop discovery with walking minutes & live routes, native time pickers & clickable `Mon–Sun` day pills, 1-click presets, and 8 animated sprites (`bus_driver`, `ferry_pirate`, `captain_wheel`, `metro_conductor`, `ferry_commute`, `bus_metro_wait`, `hurry_catch`, `transit_chill`).
  6. `fc_barcelona` `v1.3.2` (`priority: 85`): Live ESPN fixtures, 6h pre-match rituals, live minute `info_line`, timed `45s` GOAL celebrations, and `90s` Full-Time wrap-up.
  7. `homelab_ops` `v1.0.0` (`priority: 85`): Configurable HTTP & TCP endpoint health monitoring with outage/recovery alerts.
  8. `solar_flare` `v1.0.0` (`priority: 82`): Keyless NOAA SWPC planetary Kp index (Stockholm aurora hints) & M/X-class solar flare alerts with persistent deduplication (`aurora_watch`, `tinfoil_hat`, `radiation_alert`, `solar_calm`).
  9. `biathlon` `v1.0.0` (`priority: 80`): Keyless IBU Biathlon World Cup `.ics` live race tracking.
  10. `iss_overhead` `v1.0.0` (`priority: 78`): Keyless ISS proximity tracker (Haversine distance + pure-Python solar twilight check, cooldown persistence, `stargazing`, `iss_flyby`, `space_helmet`, `day_pass`).
  11. `weekend_dj` `v1.0.0` (`priority: 50`): Friday evening & weekend DJ vibes.
  12. `swedish_fika` `v1.1.0` (`priority: 45`): 8 animated Nordic/fika sprites (`fika_cozy`, `fika_eating`, `winter_blues`, `low_battery`, `candle_hygge`, `glogg_mug`, `semla_feast`, `snow_walk`) + daily bun counter.
  13. `daily_hobbies` `v1.0.0` (`priority: 30`): Post-fika workouts, yoga, console gaming, and guitar jams (`workout_gym`, `yoga_stretch`, `console_gaming`, `guitar_jam`).

---

## 2. Next Iterations Roadmap

### Iteration A — Full Device & Container Security Hardening *(Next Priority)*
Lock down the Raspberry Pi host, container boundary, and Admin Dashboard using defense-in-depth (preventing container escape and unauthorized LAN/remote access):
1. **Host OS & SSH Hardening:**
   - Disable password SSH logins (`PasswordAuthentication no`, SSH key-only access) + host firewall (`ufw` default deny incoming).
   - Audit dedicated unprivileged host probes (`sloth-radar`, `sloth-guard`) with empty `CapabilityBoundingSet=`, `ProtectSystem=strict`, `ProtectHome=tmpfs/yes`, and strict one-way `:ro` drop-box mounts.
2. **Restricted Admin Dashboard Access:**
   - Limit port `8080` exclusively to authorized devices via **mutual TLS (mTLS) client certificates** (Caddy/Nginx reverse proxy requiring a client cert on phone/laptop), **WireGuard / Tailscale** (`127.0.0.1:8080` behind encrypted tunnel), or **Bluetooth PAN tethering** so untrusted LAN devices cannot reach the Admin UI.
3. **Container Anti-Escape Hardening:**
   - Keep strict Docker bridge networking (zero `network_mode: host`, zero `--privileged`, zero `cap_add`).
   - Apply `cap_drop: [ALL]`, `security_opt: ["no-new-privileges:true"]`, dedicated non-root container UID mapped only to `spi`/`gpio` groups, and read-only root filesystem where possible.
4. **Application & Plugin Supply-Chain Hardening:**
   - Add optional `ADMIN_TOKEN` / `ADMIN_PASSWORD_HASH` middleware protecting mutating `/api/*` endpoints via signed HTTP-only session cookie + CSRF protection.
   - Gate `/api/hub/upload` behind admin auth + SHA-256 verification / feature toggle (`ALLOW_ZIP_UPLOAD=false` in hardened mode).

### Iteration B — Evolution Automation & Local-vs-Registry Plugin Workflow
- **Mac-to-Pi `agy` Evolution Sync (`scripts/sync_evolution.py`):**
  - Keep the 512 MB Pi Zero 2 W lightweight (no `agy` on the Pi).
  - Pull pending proposals from the Pi, run local `agy` on Mac to generate sprites/plugins/code + run `pytest`, sync & hot-reload plugins on the Pi, and mark proposals `applied`.
- **Local-Only Plugins & Promotion Pipeline:**
  - Support device-local plugins (living only on the Pi, excluded from the public registry) with a clean path to promote polished plugins into `lomosapience/bytesloth-plugins`.
  - Optional approval & notification workflow (Admin Dashboard / Telegram bot / n8n automation).

### Iteration C — Decoupled Core Updates & Prebuilt ARM64 Images
- **Core Version & Update Checker:**
  - Track `CORE_VERSION` in `app/config.py` / `app/main.py` and check `lomosapience/bytesloth` GitHub Releases from the Admin Dashboard (with `"Core Update Available"` banner, changelog, and copyable Pi update command).
  - Enforce `min_core_version` compatibility hints in the Plugin Hub when a new plugin requires a newer core.
- **Optional `ghcr.io` ARM64 CI Builds:**
  - Publish prebuilt `linux/arm64` Docker images via GitHub Actions so Raspberry Pi core upgrades become a fast `docker compose pull && docker compose up -d`.

### Iteration D — Improved Friend Presence Detection for `lan_radar`
- Design a sleeping-iPhone-resilient presence detection mechanism for `lan_radar` (replacing the removed raw webhook approach with a cleaner local mechanism such as BLE beacon/RSSI scanning, mDNS/Bonjour probing, or router presence integration).
