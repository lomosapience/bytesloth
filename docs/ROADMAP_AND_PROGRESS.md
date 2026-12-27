# ByteSloth — Current Progress & Roadmap

**Last Saved:** 2026-12-27  
**Current Version:** `v2.2` (`PR #46` · `102/102` core tests passing · `10` tracked built-ins + `11` Hub plugins + `1` local evolved plugin = `22` active plugins on Pi)  
**Hardware Status:** Live on Raspberry Pi Zero 2 W (`crazysloth` / `192.168.0.28:8080`, 64-bit Bookworm) + Waveshare 2.13" V4 E-Ink Display (`250x122`, 1-bit monochrome)  
**Sloth Birth Date:** `2026-12-13` (persisted in `./data/runtime_state.json`)

---

## 1. Completed & Verified

### Core Runtime & Architecture (`lomosapience/bytesloth`, through PR #46)
- **100% Provider-Agnostic LLM Pool Router & Live Model Verification (PRs #20, #26, #29, #30, #36–#38):**
  - Generic wire-protocol adapters (`openai_compatible`, `gemini`, `anthropic_compatible`) organized into capability tiers (`evolution -> smart -> pulse`) with zero hardcoded provider logic, weighted round-robin balancing, optional/unlimited RPM/TPM/RPD limits, proactive 85% TPM input-token guard, 429 cooldowns, timezone-aware RPD daily reset circuit breakers (`./data/llm_router_state.json`), and per-pool prompt budgets.
  - Built-in Gemini + Groq + OpenRouter (`:free` tier rebalanced to exact `50 RPD` shared cap) defaults, 1-letter live model verification probes (`verified_ok`, transient vs. permanent error classification, clearing stale `exhausted_until_iso` on passing manual probes), provider-centric click-through Models UI, live YAML editor, Reset to Default, and clean failover to **On-Device Autonomous Soul Engine** (`0 ms`, zero tokens).
  - Live Pi `evolution` pool reordered around benchmarked winners: `gemini-3-flash-preview`, `gemini-helium`, `gemma-4-26b-a4b-it`, `gemini-3.8-flash`, `gemini-4-hydrogen`, `groq-gpt-oss-120b`, `nemotron-3.5-super-vl-free`, `openrouter-free`, `recursive-flint-v1.1-free`.
- **Evolution Engine v3 & Tier-1 On-Device Micro-Evolution (PRs #23, #24, #40–#46):**
  - Time-quadrant `2x2` daily snapshots, 7-day rolling baseline & boredom delta, Owner Steering Wishes (`/api/evolution/wishes`), dismissal reasons fed back into subsequent runs, and 24–48h post-apply impact scoring.
  - 1-click **Apply on Pi** (`POST /api/evolution/proposals/{id}/apply-patch`) for zero-code Tier-1 data patches (`custom_stats`, `vital_mappings`, conditional `dialogue_rules`, `offline_quips`, `settings_tweaks`) with complete pre-apply rollback snapshots & 1-click **Rollback** (`./data/proposals/rollbacks/`).
  - Structured JSON failover inside `LLMRouter`, Gemini fast JSON mode for complex schemas (`is_complex_json_schema()`), Gemini thinking-token headroom (`2400 -> 4448` + truncated `MAX_TOKENS` retry up to `8192`), `45–60s` per-model Evolution timeouts (`150s` overall deadline), LLM vital-delta clamping (`-15..+15`), allowlisted compact plugin signals (`~16.7K -> ~6K+` prompt reduction), `|keys=...` real `number`/`boolean` setting key exposure, save-time `sanitize_auto_patch_against_plugins()`, and safe partial apply skipping hallucinated tweaks (`PR #46`).
- **Hierarchical Memory Timeline Pyramid & Living Vitals (PRs #16, #27, #28, #31–#33, #36):**
  - SQLite FTS5 hierarchical memory pyramid (`Hour -> Day -> Week -> Month -> Year`) with background rollups offloaded to `pulse`, persistent rotating file log (`./data/logs/bytesloth.log`), collapsible Memory Pyramid Explorer UI, and collapsible Soul & Memory blocks with brief descriptions.
  - Living vitals (`restfulness`, `morale`, `fitness`, `focus`, `social`, `satiety` + `nordic_grit` & custom stats), `swedish_fika` + `lan_radar` vital mappings, ceiling homeostasis tuning, richer brain context, fixed smart log window, and zero-RAM streak-breaking/memory recall fallback.
- **Admin Dashboard, Plugin Hub & Reliability Polish (PRs #15, #17–#19, #22, #29, #34, #35, #39):**
  - Card-first **Plugin Hub** default UI with click-to-setup and automatic hot-reload on plugin updates; simplified Live Screen tab (`Force-Preview Sprite` & `Custom Caption` removed; `Behavior Change Log` collapsed by default); hardened HTTP clipboard + selection + iframe `bytesloth:copy` bridge across all Copy buttons; non-blocking e-ink refreshes; `celebrations` 2h/day cap + `sarcasm >= 90` anti-cake rule.
- **Core Platform Foundations:**
  - Shared `SpriteRegistry` indexing `100x102` 4-frame sprites across `assets/sprites/core/`, `./plugins/`, `./data/plugins/`, and `./data/local_sprites/`; conflict-free plugin storage (`./plugins/`, `./data/plugins/`, `./data/local_plugins/`); triple-loop decoupled service (`app/core/service.py`); `250x122` 1-bit renderer (`app/core/renderer.py`); sandboxed `custom_page` plugin UI iframes (`app/web/`); and atomic `tempfile + fsync + os.replace` persistence (`app/core/persistence.py`).

### Active Plugin Inventory (`22` Active on Pi: `10` Built-In + `11` Hub + `1` Local Evolved)
- **Built-in Core (`./plugins/` — 10 tracked):** `system_vitals` `v1.1.0` (`p=100`), `celebrations` `v1.3.0` (`p=98`), `jewish_holidays` `v1.1.0` (`p=92`), `fc_barcelona` `v1.3.2` (`p=85`), `homelab_ops` `v1.0.0` (`p=85`), `biathlon` `v1.1.0` (`p=80`), `weather_outfits` `v1.0.0` (`p=60`), `weekend_dj` `v1.0.0` (`p=50`), `swedish_fika` `v1.1.1` (`p=45`), `core_hoodie` `v1.3.0` (`p=10`).
- **Hub Registry (`lomosapience/bytesloth-plugins`, overlaid in `./data/plugins/`):**
  1. `direct_chat` `v1.1.7` (`p=95`): Web + Telegram Direct Chat with static sprite portrait and natural message-only Telegram copy.
  2. `calendar_events` `v1.0.1` (`p=95`): Dated/timed appointments, staged reminders, and AI sprite proposals.
  3. `lan_radar` `v1.4.1` (`p=94`): Least-privilege `sloth-radar` host probe, newcomer alerts, friend tracking, and vital mappings.
  4. `perimeter_defender` `v1.2.1` (`p=90`): Isolated `sloth-guard` audit refactored to explicit opt-in scan device list + Grade `A–F` scoring.
  5. `stockholm_transit` `v1.4.2` (`p=88`): Keyless Trafiklab SL Transport departures, walking minutes, and 8 commuter sprites.
  6. `tech_radar` `v1.1.2` (`p=87`): Hacker News & release radar with human-readable status labels (`new`, `hacked`, etc.).
  7. `solar_flare` `v1.0.1` (`p=82`): NOAA SWPC Kp aurora watch & M/X flare alerts.
  8. `iss_overhead` `v1.0.1` (`p=78`): Keyless ISS twilight flyby tracker.
  9. `lan_gossip` `v1.0.0` (`p=58`): Ambient LAN gossip & banter plugin with 4-frame animated sprites (`radar_scanning`, `device_detected`, `gossip_whisper`, `farewell_wave`).
  10. `tarantino_fan` `v1.1.1` (`p=48`): Cinema homage scenarios & sprites.
  11. `daily_hobbies` `v1.0.1` (`p=30`): Workouts, yoga, gaming, and guitar jams.
- **Local-Only Evolved (`./data/local_plugins/`):** `fika_ritual` `v1.0.0` (`p=72`).

---

## 2. Immediate Resume Checklist (Next Session)

1. **Pull `main` (`PR #46`, `9ee0445`) & restart ByteSloth on the Pi** (`192.168.0.28:8080`), then click **Apply on Pi** on pending proposal `2026-12-25_01` (*"The Ghost Pub Protocol"*) — valid parts (`ghost_crowd` pressure stat, `lan_radar`/`lan_gossip` vital mappings, `ghost_pub_logic` bartender rule + 3 offline quips) apply cleanly while hallucinated `lan_gossip.pub_mode_enabled` is safely skipped with 1-click Rollback available.
2. **Optional Evolution tuning follow-ups:**
   - Trim ~`1K` more tokens from live Evolution input context so `groq-gpt-oss-120b` (`max_input_tokens: 6000`) runs natively on live Pi telemetry without pre-flight skip.
   - Address `gemini-4-hydrogen` burning `4448` output tokens in internal thinking with empty visible text (`FinishReason.MAX_TOKENS`).

---

## 3. Next Iterations Roadmap

### Iteration A — Image-Only Deployment, GHCR ARM64 CI & Host Supervisor Binary *(Saved Big-Update Plan)*
Eliminate keeping the git codebase or running `git pull` / local Docker builds on the Raspberry Pi:
- **Prebuilt `linux/arm64` CI Images (`ghcr.io`):** GitHub Actions builds and publishes multi-arch/ARM64 app images on release/tag so the Pi never builds containers.
- **Lightweight Pi Control Binary (`slothctl` / Supervisor):** Small standalone host binary/daemon managing container lifecycle, image pulls, health-checked rollouts, and automatic rollbacks on failure.
- **Strict Data Isolation:** Keep all persistent state (`./data/` — soul identity/memories, LLM router YAML overrides, Hub plugins, local plugins) mounted safely on the Pi outside the immutable app container.
- **Core Version Awareness:** Track `CORE_VERSION` in `app/config.py` / `app/main.py`, surface `"Core Update Available"` notifications, and enforce `min_core_version` compatibility hints in Plugin Hub.

### Iteration B — Full Device & Container Security Hardening
Lock down the Raspberry Pi host, container boundary, and Admin Dashboard using defense-in-depth:
1. **Host OS & SSH Hardening:** Disable password SSH logins (`PasswordAuthentication no`, SSH keys only) + host firewall (`ufw` default deny incoming); audit `sloth-radar` and `sloth-guard` unprivileged units (`CapabilityBoundingSet=`, `ProtectSystem=strict`, strict `:ro` drop-box mounts).
2. **Restricted Admin Dashboard Access:** Restrict port `8080` to authorized devices via **mTLS client certificates**, **WireGuard / Tailscale**, or **Bluetooth PAN**.
3. **Container Anti-Escape Hardening:** Keep strict Docker bridge networking, `cap_drop: [ALL]`, `security_opt: ["no-new-privileges:true"]`, dedicated non-root UID mapped only to `spi`/`gpio`, and read-only root filesystem where possible.
4. **Application & Plugin Supply-Chain Hardening:** Optional `ADMIN_TOKEN` / `ADMIN_PASSWORD_HASH` middleware + signed HTTP-only session cookie + CSRF protection on mutating `/api/*` routes, plus `ALLOW_ZIP_UPLOAD` toggle with SHA-256 verification.

### Iteration C — Evolution Automation & Local-vs-Registry Plugin Promotion
- **Automated Mac-to-Pi Evolution Sync (`scripts/sync_evolution.py`):** Pull pending Tier-2 proposals from the Pi, dispatch them to any local coding agent on Mac, run `pytest`, upload resulting local `.zip` plugins via `/api/hub/upload`, and mark proposals `applied` while keeping the 512 MB Pi free of agent CLIs.
- **Promotion Pipeline:** Graduate polished local-only plugins from `./data/local_plugins/` into the public `lomosapience/bytesloth-plugins` catalog.

### Iteration D — Improved Friend Presence Detection for `lan_radar`
- Design a sleeping-iPhone-resilient local presence mechanism (e.g., BLE beacon/RSSI scanning, mDNS/Bonjour probing, or router presence integration).

### Iteration E — Raspberry Pi Zero 2 W RAM Optimization
- Profile live container RSS on 512 MB hardware and trim memory headroom (`<150 MB` target via lazy-loading heavy SDKs, bounding sprite/render caches, and tuning `uvicorn`/`httpx` footprint).
