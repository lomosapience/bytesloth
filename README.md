# ByteSloth v2.0 — Autonomous Soul & Priority Model Failover Edition

An extensible, plugin-driven cyber-sloth desktop companion ("tamagotchi") designed for a **Raspberry Pi Zero 2 W** with a **Waveshare 2.13" V4 e-ink display (250x122, 1-bit monochrome)**, developed and simulated locally on Apple Silicon macOS via Docker, a live MJPEG Web UI, a Priority Model Failover Chain, a persistent On-Device Living Soul Engine, and a local Plugin Hub.

---

## What's New in v2.0

1. **Backward-Compatible Priority Model Router (`app/core/model_router.py`, `./data/models_chain.json`):**
   - Ordered priority failover (`1 -> N`) across any OpenAI-compatible `/v1` server (**Ollama**, **llama.cpp**, **OpenRouter**) and **Google Gemini** (native `google-genai` or OpenAI-compatible).
   - **Zero-Breakage Auto-Seeding:** On first startup (when `./data/models_chain.json` does not exist), automatically seeds `LLM_BASE_URL` / `LLM_MODEL` as Priority `1` (if configured) and `GEMINI_API_KEY` / `GEMINI_MODEL` as an enabled provider so existing `.env` setups work out of the box.
   - **Fast Probe & Circuit Breaker:** Uses a `1.5s` `GET /models` reachability probe and a `5-minute` cooldown backoff so sleeping local machines never stall the refresh loop.
   - **Built-in Final Tier (Always Active):** Seamlessly falls back to the **On-Device Autonomous Soul Engine** with zero errors or tracebacks when all external providers are unreachable or disabled.
2. **On-Device Living Soul & Memory Engine (`app/core/soul.py`, `./data/soul/`):**
   - Persists each container's diverging life history in `./data/soul/`:
     - `identity.json` — evolving personality traits (`sarcasm`, `curiosity`, `caffeine_need`, `morale`, `cabin_fever` `0..100`, `days_alive`, `total_thoughts`).
     - `core_memories.json` — long-term memories and inside jokes distilled from lived contexts.
     - `episodic_log.jsonl` — per-thought log tagged with which `provider.name` and `model` shaped each thought.
     - `offline_deck.json` — 20–30 LLM-pregenerated mood-tagged captions (`idle`, `night`, `weekend`, `cabin_fever_mild`, `cabin_fever_deep`) for offline survival.
   - **Autonomous Reflection Loop:** Every 6 LLM cycles, runs a background reflection prompt on the active model to distill core memories and subtly drift trait weights automatically.
3. **Isolation ("Cabin Fever") & Reconnection Euphoria:**
   - Offline streaks increment `offline_minutes` and gradually escalate `cabin_fever` (`0 -> 100`), shifting idle sprites past `40` and `75` toward `low_battery`, `winter_blues`, or `sleep` with existential "trapped in localhost" remarks while local date/holiday plugins keep running.
   - Returning online after `offline_minutes >= 30` triggers a one-time `RECONNECTED_AFTER_ISOLATION` event, forces an excited sprite (`idea`, `resolved`, or `celebrating`), refreshes external plugins, logs the survival milestone in `core_memories.json`, and resets `cabin_fever` to `0`.
4. **Web Admin UI Upgrades (`http://localhost:8080`):**
   - **Live Active Brain Banner** directly beneath the 3x e-ink preview (`Active Brain: <Provider> [<Model>]` or `Fallback: On-Device Autonomous Soul`).
   - **Models / Brain Chain Tab:** Add/Edit/Delete providers, **Fetch Models** auto-discovery dropdown, Move Up (`▲`) / Move Down (`▼`) live priority reordering, Enable/Disable toggles, and **Ping / Test** latency + status badges.
   - **Soul & Memory Tab:** Live trait bars, `Days Alive`, `core_memories.json` editor + reset to newborn, and one-click **"Simulate Isolation (Cabin Fever)"** / **"Simulate Reconnection"** buttons.

---

## Architecture Overview

- **Decoupled Dual-Loop Runtime (`app/core/service.py`):**
  - **Slow AI Brain Loop (every 15 min):** Polls enabled plugins concurrently, resolves highest priority, routes through the priority model chain with Soul context, and triggers full e-ink refresh on state changes.
  - **Fast Animation Ticker Loop (adaptive):** Cycles 4-frame `100x102` 1-bit portrait loops (`0.33s` on `mock` Web preview; `3.5s` on `waveshare_v4` hardware via `displayPartial()`, with automatic full anti-ghosting refreshes every 60 partials).
- **Dynamic Plugin System (`app/core/plugin_manager.py`, `./plugins/`):**
  - Volume-mounted `./plugins/` with 10 built-in plugins (`core_hoodie`, `weather_outfits`, `fc_barcelona`, `biathlon`, `jewish_holidays`, `celebrations`, `swedish_fika`, `weekend_dj`, `homelab_ops`, `system_vitals`), TTL caching, and instant `.zip` upload/install from `./hub_registry/`.
- **Runtime RAM Target:** `<150 MB` on Raspberry Pi Zero 2 W (512 MB RAM).

---

## Local macOS Workflow

### Run with Docker Compose (Host Ollama Ready)
`docker-compose.yml` includes `extra_hosts: ["host.docker.internal:host-gateway"]` so ByteSloth can reach local Ollama (`http://host.docker.internal:11434/v1`) or llama.cpp running on your host machine seamlessly.

```bash
cp .env.example .env
# Existing GEMINI_API_KEY in .env works immediately on startup!
# Optionally set LLM_BASE_URL=http://host.docker.internal:11434/v1 & LLM_MODEL=qwen2.5:7b

docker compose up --build
```
Open **[http://localhost:8080](http://localhost:8080)**.

---

## Key v2.0 HTTP API Endpoints

- **GitHub Plugin Registry (`lomosapience/bytesloth-plugins`):**
  - `GET /api/registry` — inspect configured registry sources (`./data/config/registry_sources.json`) and cached remote catalog
  - `POST /api/registry/check` — fetch live `registry.json` from GitHub and detect SemVer updates
  - `POST /api/registry/install/{plugin_id}` — download `.zip`, verify SHA-256 checksum, extract, and hot-reload without restarting
- **Model Priority Chain:**
  - `GET /api/models` — list ordered chain, live health, and active brain info
  - `POST /api/models` — add a new OpenAI-compatible or Gemini provider
  - `PATCH /api/models/{provider_id}` — edit URL, model, API key, timeout, or toggle enabled
  - `DELETE /api/models/{provider_id}` — remove a provider
  - `POST /api/models/{provider_id}/move` — reorder up/down (`{"direction": "up" | "down"}`)
  - `POST /api/models/reorder` — set exact priority order (`{"ordered_ids": [...]}`)
  - `POST /api/models/{provider_id}/ping` — measure live latency (`ms`) and reachability
  - `POST /api/models/fetch` — query `<base_url>/models` (or Gemini API) to populate model dropdowns
- **Living Soul & Isolation Dynamics:**
  - `GET /api/soul` — live identity traits, `days_alive`, core memories, episodic log, offline deck stats
  - `GET /api/soul/episodic-log` — raw `./data/soul/episodic_log.jsonl` stream
  - `POST /api/soul/memories` / `DELETE /api/soul/memories/{memory_id}` — manage core memories
  - `POST /api/soul/reflect` — trigger an autonomous reflection cycle immediately
  - `POST /api/soul/reset` — reset soul to newborn state
  - `POST /api/soul/simulate-isolation` — simulate Cabin Fever escalation on the live screen
  - `POST /api/soul/simulate-reconnection` — simulate `RECONNECTED_AFTER_ISOLATION` euphoria & milestone logging

---

## Publishing Plugins to `lomosapience/bytesloth-plugins`

ByteSloth fetches remote community/optional plugins from:
`https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/registry.json`

To publish a new plugin or release a SemVer update:
1. In the sibling repository `../bytesloth-plugins` (`https://github.com/lomosapience/bytesloth-plugins`), add or edit `plugins/<plugin_id>/` (`plugin.yaml`, `provider.py`, and 4-frame `100x102` 1-bit `sprites/`).
2. Set or bump `version` (SemVer, e.g. `"1.1.0"`), keep `min_core_version: "2.0.0"`, and update `changelog` in `plugin.yaml`.
3. Optionally validate locally with `python scripts/build_registry.py`.
4. Commit and push to `main` — `.github/workflows/build-registry.yml` automatically validates all manifests & sprites, packages `dist/<plugin_id>-<version>.zip` with SHA-256 checksums, and updates `registry.json` (`[skip ci]`).
5. Open ByteSloth's Web Admin UI → **Plugin Hub** → click **Check for Updates** → install or update in one click.
6. If `lomosapience/bytesloth-plugins` is ever made private, set `GITHUB_REGISTRY_TOKEN` in `.env` so `app/core/registry.py` authenticates automatically with `Authorization: Bearer <token>`.

---

## Deploying to Raspberry Pi Zero 2 W (64-bit Bookworm)

See [`docs/PI_DEPLOYMENT_GUIDE.md`](docs/PI_DEPLOYMENT_GUIDE.md) for the complete SPI setup, `docker buildx` ARM64 build, SSH image streaming, and `docker-compose.pi.yml` instructions.
