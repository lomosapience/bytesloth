# ByteSloth — Current Progress & Roadmap

**Last Saved:** 2026-12-21  
**Current Version:** `v2.1` (`73/73` core tests passing · `16` remote registry plugins in `lomosapience/bytesloth-plugins`)  
**Hardware Status:** Live on Raspberry Pi Zero 2 W (`crazysloth`, 64-bit Bookworm) + Waveshare 2.13" V4 E-Ink Display (`250x122`, 1-bit monochrome)  
**Sloth Birth Date:** `2026-12-13` (persisted in `./data/runtime_state.json`)

---

## 1. Completed & Verified

### Core Runtime & Architecture (`lomosapience/bytesloth`)
- **Unified Provider-Agnostic LLM Pool Router (`app/core/llm_router/`, `./config/llm_router.yaml`, `./data/config/llm_router.yaml`):**
  - Generic wire-protocol adapters (`openai_compatible`, `gemini`, `anthropic_compatible`) organized into capability tiers (`evolution -> smart -> pulse`), with weighted round-robin balancing, optional/unlimited RPM/TPM/RPD limits, proactive 85% TPM input-token guard, 429 RPM cooldowns, timezone-aware RPD daily reset circuit breakers (`./data/llm_router_state.json`), and per-pool prompt budgets (replacing retired `BrainPowerProfile`).
  - Unified **AI Models** Web UI console + REST API (`/api/llm-router/*`) for managing pools, generic providers, Ping/Fetch Models, per-model quotas, and validated YAML overrides written exclusively to git-ignored `./data/config/llm_router.yaml`, failing over cleanly to the **On-Device Autonomous Soul Engine** (`0 ms`, zero tokens).
- **Shared Plugin-Aware `SpriteRegistry` (`app/core/sprite_registry.py`):**
  - Automatically discovers and indexes `100x102` 4-frame sprites across `assets/sprites/core/`, built-in `./plugins/`, `./data/plugins/`, and `./data/local_sprites/` into a shared expressive pool selectable by the AI brain during routine cycles and Direct Chat.
- **Living Vitals & Autonomous Soul Engine (`app/core/soul.py`, `app/core/brain.py`, `./data/soul/`):**
  - Tracks 6 built-in vitals (`restfulness`, `morale`, `fitness`, `focus`, `social`, `satiety`) alongside `SoulEngine.register_custom_stat()` for plugin-registered stats, tapered decay/recovery curves, `vital_mappings.json` plugin deltas, persistent `identity.json`, `core_memories.json`, `episodic_log.jsonl`, and `offline_deck.json`.
  - Zero-RAM streak-breaking heuristic & core memory recall when consecutive streaks or boredom rise, offline Cabin Fever escalation (`CF %`), and one-time `RECONNECTED_AFTER_ISOLATION` euphoria.
- **Conflict-Free Plugin Storage & Local Zip Delivery (`app/core/plugin_manager.py`):**
  - Tracked built-in plugins stay in `./plugins/` (10 baselines), while Hub installs live in git-ignored `./data/plugins/` and local-only `.zip` uploads (`local_only: true`) install into `./data/local_plugins/` with optional bundled `vital_mappings.json` and `./data/local_sprites/` — keeping `git pull` clean.
  - Configurable **Spotlight Cadence** (`SPOTLIGHT_EVERY_N_CYCLES`, `/api/rotation` + Admin Hub UI selector) so all-day spotlight plugins rotate cleanly with everyday plugins; one-click **Update All** in Plugin Hub.
- **Triple-Loop Decoupled Service (`app/core/service.py`):**
  - Adaptive AI Brain Loop (5 min base `pulse` cadence scaling gracefully on quota), Real-Time Event Watcher (`15s–60s` with immediate live-event yield and live `info_line` minute sync), and Fast Animation Ticker (`0.33s` on Web preview / `3.5s` on Waveshare V4 with anti-ghosting full refreshes).
- **1-Bit E-Ink Renderer (`app/core/renderer.py`):**
  - `250x122` `mode="1"` canvas with 14px top status bar (pixel Wi-Fi glyph, dynamic battery/USB power indicator, crisp `3x3` hollow degree ring `°`, live `HH:MM` clock), `100x102` 4-frame animated close-up portrait (left), `142x102` speech bubble + bottom contextual info/vitals strip (right), and dark-mode sleep inversion (`00:30–07:30`).
- **Experience-Driven Evolution Engine v2 (`app/core/evolution.py`):**
  - Feeds `SoulEngine` identity, vitals, core memories, episodic memory notes, and multi-day boredom/streak/transition-loop metrics alongside a daily `2x2` visual contact sheet to propose `local` vs. `registry` improvements (`inspired_by` chips, vital/stat evolutions, agent-agnostic copyable prompts with HTTP clipboard fallback, pending-only badge count, collapsed resolved proposals).
- **Generic Zero-Core-Change Plugin UI Platform & UX Polish (`app/core/plugin_base.py`, `app/main.py`, `app/web/`):**
  - Supports both declarative `ui_panel: two_column_tracker` and **sandboxed embedded `ui_panel: custom_page`** (`plugins/<id>/ui/index.html`) served strictly jailed at `GET /api/plugins/{id}/ui/{asset_path}` (`Cache-Control: no-store`, `X-Content-Type-Options: nosniff`) inside `<iframe sandbox="allow-scripts allow-forms">` with a scoped `window.postMessage` bridge (`bytesloth:getView`, `bytesloth:action`, `bytesloth:resize`, `bytesloth:toast`).
  - Remote GitHub Registry client (`app/core/registry.py`) with SHA-256 verification, SemVer update checks, cache invalidation on zip upgrade, consistent `withButtonLoading` async spinners + topbar progress indicator across all actions, and `Cache-Control: no-cache` on `/` and `/static/*`.
- **Crash-Safe Persistence & Clean Docs:**
  - Atomic `tempfile + fsync + os.replace` writes (`app/core/persistence.py`), cleaned legacy zips from `./hub_registry/`, and updated deployment/operations docs.

### Built-In Core Plugins & Remote Registry (`lomosapience/bytesloth-plugins`, 16 Packaged Plugins)
- **Built-in Core Baseline (`./plugins/` — 10 tracked):** `biathlon`, `celebrations` (`priority: 98`), `core_hoodie`, `fc_barcelona`, `homelab_ops`, `jewish_holidays`, `swedish_fika`, `system_vitals` (`priority: 100`), `weather_outfits` (`priority: 60`), `weekend_dj`.
- **Remote GitHub Registry (`registry.json` — 16 Plugins, All 4-Frame `100x102` 1-Bit Sprites):**
  1. `calendar_events` `v1.0.1` (`priority: 95`): One-time dated/timed appointments with staged reminders, start-time expiry, and AI sprite proposals.
  2. `lan_radar` `v1.3.0` (`priority: 94`, embedded `custom_page` UI): Least-privilege `sloth-radar` host probe (`ip -4 neigh show` `REACHABLE`-only, `/var/lib/bytesloth-radar:/app/radar:ro`), newcomer alerts, multi-device friend tracking, inline friend renaming, and 1-click `Skip Nmap` exclusions synced to `data/guard_control/policy.json`.
  3. `jewish_holidays` `v1.0.0` (`priority: 92`): Keyless Hebcal API for exact Stockholm Shabbat candle-lighting/Havdalah, Hanukkah, and Passover.
  4. `perimeter_defender` `v1.1.0` (`priority: 90`, embedded `custom_page` UI): Isolated daily `03:30` `sloth-guard` host audit (`nmap -sT -sV` + passive NSE, RFC1918-only, `/var/lib/bytesloth-guard:/app/guard:ro`), safe-by-default Admin Dashboard **Kill Switch**, Home Radar MAC+IP exclusions, Grade `A–F` scoring, and allowlist management.
  5. `stockholm_transit` `v1.4.0` (`priority: 88`, embedded `custom_page` UI + CLI setup): Keyless Trafiklab SL Transport v1 API, address-first nearby stop discovery with walking minutes & live routes, native time pickers & clickable `Mon–Sun` day pills, 1-click presets, and 8 animated sprites (`bus_driver`, `ferry_pirate`, `captain_wheel`, `metro_conductor`, `ferry_commute`, `bus_metro_wait`, `hurry_catch`, `transit_chill`).
  6. `direct_chat` (`priority: 96`, embedded `custom_page` UI): Interactive Direct Chat tab + real-time message replies using shared `SpriteRegistry` expressions.
  7. `fc_barcelona` `v1.3.2` (`priority: 85`): Live ESPN fixtures, 6h pre-match rituals, live minute `info_line`, timed `45s` GOAL celebrations, and `90s` Full-Time wrap-up.
  8. `homelab_ops` `v1.0.0` (`priority: 85`): Configurable HTTP & TCP endpoint health monitoring with outage/recovery alerts.
  9. `solar_flare` `v1.0.0` (`priority: 82`): Keyless NOAA SWPC planetary Kp index (Stockholm aurora hints) & M/X-class solar flare alerts with persistent deduplication (`aurora_watch`, `tinfoil_hat`, `radiation_alert`, `solar_calm`).
  10. `biathlon` `v1.0.0` (`priority: 80`): Keyless IBU Biathlon World Cup `.ics` live race tracking.
  11. `iss_overhead` `v1.0.0` (`priority: 78`): Keyless ISS proximity tracker (Haversine distance + pure-Python solar twilight check, cooldown persistence, `stargazing`, `iss_flyby`, `space_helmet`, `day_pass`).
  12. `tech_radar` (`priority: 70`): Developer/tech release and hacker-news radar with themed animated sloth sprites.
  13. `tarantino_fan` (`priority: 55`): Cinema/Tarantino homage scenarios and themed animated sloth sprites indexed into the shared sprite pool.
  14. `weekend_dj` `v1.0.0` (`priority: 50`): Friday evening & weekend DJ vibes.
  15. `swedish_fika` `v1.1.0` (`priority: 45`): 8 animated Nordic/fika sprites (`fika_cozy`, `fika_eating`, `winter_blues`, `low_battery`, `candle_hygge`, `glogg_mug`, `semla_feast`, `snow_walk`) + daily bun counter.
  16. `daily_hobbies` `v1.0.0` (`priority: 30`): Post-fika workouts, yoga, console gaming, and guitar jams (`workout_gym`, `yoga_stretch`, `console_gaming`, `guitar_jam`).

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

### Iteration B — Evolution Automation & Local-vs-Registry Plugin Promotion
- **Automated Mac-to-Pi Evolution Sync (`scripts/sync_evolution.py`):**
  - Keep the 512 MB Pi Zero 2 W lightweight (no heavy agent CLI on the Pi).
  - Pull pending proposals from the Pi, dispatch them to any local coding agent on Mac, run `pytest`, upload resulting local `.zip` plugins (already supported cleanly via `/api/hub/upload` into `./data/local_plugins/`), and mark proposals `applied`.
- **Promotion Pipeline:**
  - Clean path to graduate polished local-only plugins from `./data/local_plugins/` into the public `lomosapience/bytesloth-plugins` catalog with optional approval/notification hooks (Dashboard / Telegram / n8n).

### Iteration C — Decoupled Core Updates & Prebuilt ARM64 Images
- **Core Version & Update Checker:**
  - Track `CORE_VERSION` in `app/config.py` / `app/main.py` and check `lomosapience/bytesloth` GitHub Releases from the Admin Dashboard (with `"Core Update Available"` banner, changelog, and copyable Pi update command).
  - Enforce `min_core_version` compatibility hints in the Plugin Hub when a new plugin requires a newer core.
- **Optional `ghcr.io` ARM64 CI Builds:**
  - Publish prebuilt `linux/arm64` Docker images via GitHub Actions so Raspberry Pi core upgrades become a fast `docker compose pull && docker compose up -d`.

### Iteration D — Improved Friend Presence Detection for `lan_radar`
- Design a sleeping-iPhone-resilient presence detection mechanism for `lan_radar` (replacing the removed raw webhook approach with a cleaner local mechanism such as BLE beacon/RSSI scanning, mDNS/Bonjour probing, or router presence integration).

### Iteration E — Raspberry Pi Zero 2 W RAM Optimization
- Profile live container memory usage on 512 MB hardware and trim RSS headroom (lazy-loading heavy optional SDKs, bounding sprite/render caches, and tuning `uvicorn`/`httpx` memory footprint).
