---
name: create-bytesloth-plugin
description: Scaffold, implement, and register a modular ByteSloth behavior/costume plugin inside ./plugins/<plugin_id>/ with plugin.yaml, provider.py, and 4-frame animated 1-bit 100x102 portrait sprites.
---

# Skill: Create ByteSloth Plugin (`create-bytesloth-plugin`)

Use this skill whenever adding a new modular behavior, data source, holiday pack, sports tracker, or costume to ByteSloth.

## Standard Plugin Directory Layout

ByteSloth loads plugins in **3 conflict-free precedence layers** (lowest -> highest):
1. `./plugins/<plugin_id>/` — git-tracked built-in core plugins (managed via `git pull` / PRs).
2. `./data/plugins/<plugin_id>/` — git-ignored Plugin Hub / remote registry installs & updates (`Update All`).
3. `./data/local_plugins/<plugin_id>/` — git-ignored **local evolved** plugins (`target_scope: "local"`), protected from both `git pull` and Hub `Update All` (and personal local sprites go in `./data/local_sprites/<pack>/`).

Every plugin lives in its own self-contained folder:

```text
plugins/<plugin_id>/
├── plugin.yaml        # Metadata, priority, TTL, persona hint, sprite catalog, editable settings schema
├── provider.py        # Subclasses BasePlugin (app.core.plugin_base)
└── sprites/           # 4-frame 1-bit (mode="1") 100x102 portrait PNG loops matching plugin.yaml
    ├── <emotion_1>/
    │   ├── frame_0.png
    │   ├── frame_1.png
    │   ├── frame_2.png
    │   └── frame_3.png
    └── <emotion_2>/
        ├── frame_0.png
        ├── frame_1.png
        ├── frame_2.png
        └── frame_3.png
```

## 1. `plugin.yaml` Schema

```yaml
id: my_plugin_id
name: Human-Readable Plugin Name
version: "1.0.0"            # Strict SemVer (MAJOR.MINOR.PATCH)
min_core_version: "2.0.0"   # Minimum compatible ByteSloth core version
description: Short one-line summary shown in the Plugin Hub UI.
changelog: Initial v1.0.0 release for ByteSloth v2.0+.
enabled: true
priority: 50          # 1 (lowest fallback) to 100 (highest override)
ttl_seconds: 900      # Cache duration for fetch_context() polling
persona_hint: >
  Short English personality & writing guidance injected into Gemini when this
  plugin is active.
sprites:
  emotion_one: "Description of the sprite pose and mood."
  emotion_two: "Description of another sprite pose and mood."
settings:
  - key: example_setting
    label: Example Setting Label
    type: string      # string | number | boolean | text | list
    default: "value"
    description: Help text shown in the Plugin Hub inline editor.
```

## 2. `provider.py` Contract

Subclass `BasePlugin` from `app.core.plugin_base`:

```python
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.core.plugin_base import BasePlugin, PluginContext, Scenario


class Plugin(BasePlugin):
    async def fetch_context(
        self, now: datetime, settings: dict[str, Any]
    ) -> PluginContext | None:
        # Return PluginContext when this plugin should activate (or supply ambient data).
        # Return None when inactive.
        ...

    def get_preview_scenarios(self) -> list[Scenario]:
        # Return 1+ one-click simulation scenarios surfaced in the Web Dashboard.
        ...
```

### Rules for `provider.py`
- Export the class as `Plugin` (or a single `BasePlugin` subclass in `provider.py`) so `PluginManager` auto-discovers it.
- Keep `fetch_context()` async, non-blocking, and fault-tolerant (strict HTTP timeouts <= 8s; catch network errors gracefully so a single broken API never crashes the app).
- If a plugin provides ambient context even when not wearing its costume (e.g., Stockholm temperature from Open-Meteo), set `ambient_data` on `PluginContext` and `triggers_costume=False` when normal, or `triggers_costume=True` when extreme weather activates its outfit.
- Keep all generated labels, badges (`<= 12` uppercase ASCII chars), and fallback captions strictly in **English** and **plain ASCII**.
- **Living Vitals (`stat_deltas`):** Populate `stat_deltas={...}` on `PluginContext` whenever an action/event should shape ByteSloth's living vitals (bounded per-cycle deltas, typically `-15..+15`). Built-in keys:
  - **Live Vitals** *(higher = better)*: `restfulness`, `morale` (alias `mood`), `fitness`, `focus`, `social`, `satiety`
  - **Pressure Gauges** *(lower = calmer)*: `stress`, `caffeine_need`, `cabin_fever`
  - **Slow Personality DNA**: `sarcasm`, `curiosity`, `discipline`, `coziness` (keep to `-1..+2` per event), plus any AI-evolved `custom_stats` keys.
  - For interactive async actions (e.g. chat messages or user button clicks), safely call `apply_fn = getattr(self.runtime, "apply_stat_deltas", None)` if present (`apply_fn(deltas, source=...)`) so plugins remain 100% backward-compatible with older core versions.
- **Generic `PluginRuntime` hooks:** Interactive or background-polling plugins can use `self.runtime` (injected via `attach_runtime()`) for `data_dir`, `model_router`, `soul`, `sprite_registry`, `capture_state_snapshot()`, `push_frame()`, `get_enabled_plugin_ids()`, and `apply_stat_deltas()`, plus lifecycle hooks `on_start()`, `on_stop()`, `on_settings_updated()`, `handle_async_action()`, and `get_evolution_signals()`.

## 3. Multi-Frame Animated Sprites (`sprites/<emotion>/frame_*.png`) & Shared `SpriteRegistry`
- If raw animation sheets are provided, run `scripts/slice_sprites.py --emotion <name> --frames` targeting `plugins/<plugin_id>/sprites/`.
- If single-pose sheets are provided, slice them with `--names ...` and run `scripts/generate_anim_frames.py` to generate crisp **4-frame** 1-bit `100x102` animations (`frame_0.png` .. `frame_3.png`) and preview GIFs in `./data/anim_previews/`.
- If no raw artwork exists yet, `ensure_plugin_sprites()` automatically generates 4 animated 1-bit `100x102` placeholder frames (`sprites/<emotion>/frame_0..3.png`) so the plugin animates immediately upon install.
- Single-file `sprites/<emotion>.png` remains backwards-compatible.
- **Shared Sprite Pool (`SpriteRegistry`):** All plugin sprites are automatically indexed into core's shared pool under `<plugin_id>:<emotion>` (and ranked by relevance for `SlothBrain` and `direct_chat`). Optionally add `sprites/sprites.yaml` (or `sprites.json`) declaring `moods: [...]` and `tags: [...]` per sprite to improve cross-plugin discovery without touching core.

## 4. Publishing to the GitHub Plugins Registry (`lomosapience/bytesloth-plugins`)

ByteSloth v2.0+ fetches live plugins and updates from:
`https://raw.githubusercontent.com/lomosapience/bytesloth-plugins/main/registry.json`

Both `lomosapience/bytesloth` and `lomosapience/bytesloth-plugins` protect `main` (direct pushes are blocked). To publish a new plugin or ship a version bump:
1. Open the sibling repository `/Users/lomosapience/Projects/bytesloth-plugins` (`lomosapience/bytesloth-plugins`) on an up-to-date `main` and create a feature branch:
   ```bash
   git checkout -b feat/<plugin_id>-v1-1-0
   ```
2. Add or update `plugins/<plugin_id>/` (`plugin.yaml`, `provider.py`, optional `ui/`, and 4-frame `100x102` 1-bit `sprites/`).
3. Set/bump SemVer `version` (e.g. `"1.0.0"` -> `"1.1.0"`), set `min_core_version: "2.0.0"`, and update `changelog` in `plugin.yaml`.
4. Run tests and rebuild deterministic `.zip` archives + `registry.json`:
   ```bash
   PYTHONPATH=/Users/lomosapience/Projects/sloth /Users/lomosapience/Projects/sloth/.venv/bin/pytest tests
   /Users/lomosapience/Projects/sloth/.venv/bin/python scripts/build_registry.py
   ```
5. Commit (`plugins/`, `dist/`, `registry.json`, `tests/` — never stage local untracked `.github/workflows/`), push the feature branch, and open a Pull Request:
   ```bash
   git add plugins/ dist/ registry.json tests/
   git commit -m "feat(plugins): release <plugin_id> v1.1.0"
   git push -u origin feat/<plugin_id>-v1-1-0
   gh pr create --fill
   ```
6. Once merged to `main`, open **Plugin Hub** in the ByteSloth Web Admin UI -> click **Check for Updates** -> click **Update All** (or install/update individual plugins). Core downloads over HTTPS, verifies SHA-256, and hot-reloads without restarting the container.

For offline/air-gapped local testing, you can still drop `.zip` archives into `./hub_registry/` or upload a `.zip` directly via the Plugin Hub UI.

---

## Standard & Deviation Protocol

Whenever creating, testing, or installing a ByteSloth plugin reveals a new data-source pattern, setting type, hot-reload quirk, or sprite/rendering edge case, you **MUST**:

1. **Resolve** the issue cleanly in the plugin or core plugin loader.
2. **Record the lesson** by appending a concise entry under `## Learned Edge Cases & Deviations` below, specifying:
   - **Symptom**
   - **Root Cause**
   - **Updated Standard Rule**

---

## Learned Edge Cases & Deviations

### 1. Ambient-Only Plugins vs. Costume-Overriding Plugins (`weather_outfits`, `docker_health_monitor`)
- **Symptom:** A plugin that monitors ongoing data (such as live Stockholm temperature or healthy Docker endpoints) should contribute ambient data to the status bar and LLM prompt without hijacking the sloth's costume during normal conditions.
- **Root Cause:** Returning `None` from `fetch_context()` discarded ambient telemetry like `temperature_c`, while always returning an active context caused lower-priority plugins (`core_hoodie`) to never display.
- **Updated Standard Rule:** Return `PluginContext(..., triggers_costume=False, ambient_data={...})` during normal/nominal states so `PluginManager` merges `ambient_data` and `secondary_summaries` while letting the highest-priority costume plugin win. Set `triggers_costume=True` only when an alert or special condition warrants switching costumes.

### 2. Hot-Reloading Zip-Installed Plugins Without Container Restarts
- **Symptom:** Reinstalling or editing a plugin's `provider.py` in a mounted volume can serve stale Python code if `sys.modules` caches the old module object.
- **Root Cause:** `importlib.util.spec_from_file_location` reuses existing entries when module names collide, and renderer sprite caches can hold stale bitmaps.
- **Updated Standard Rule:** `PluginManager._load_plugin_from_dir()` pops `bytesloth_plugin_<id>` from `sys.modules` before re-executing `provider.py`, and `FrameRenderer` keys its multi-frame sprite cache by `(plugin_id, emotion, mtimes)` + exposes `clear_cache()` on hot-reload and Hub installs.

### 3. Multi-Frame Animated Sprites & Decoupled Animation Loop (`v1.1` → `v1.3`)
- **Symptom:** Static single-file `88x96` full-body sprites looked frozen and hid facial/AR visor details on the 2.13" e-ink screen.
- **Root Cause:** Rendering was coupled to slow LLM refreshes and small full-body sprites.
- **Updated Standard Rule (`v1.3`):** Store every emotion as a **4-frame expressive `100x102` close-up portrait loop** (`sprites/<emotion>/frame_0.png .. frame_3.png`) generated via `scripts/slice_sprites.py` + `scripts/generate_anim_frames.py` (combining grounded breathing/nodding, natural eye blinking, live AR visor HUD telemetry, and animated 1-bit props). `ensure_plugin_sprites()` auto-generates 4 animated `100x102` placeholder frames when custom art is not yet supplied. `FrameRenderer` allocates `100x102` on the left and `142x102` on the right, driven by the decoupled Animation Ticker (`0.33s` / ~3 FPS on `mock` Web UI; `3.5s` on `waveshare_v4` with full anti-ghosting refresh every 60 partial ticks or on plugin/caption changes).

### 4. Keyless Live Calendar Feeds (`jewish_holidays` Hebcal JSON & `biathlon` Pure-Python `.ics`)
- **Symptom:** Hardcoded holiday/race date lists went stale across seasons and missed astronomical local sunset times (e.g., Stockholm winter Shabbat starts at `14:34` and ends at `16:09`, not `17:00–20:00`) or exact race start/finish times.
- **Root Cause:** Static YAML date arrays lack UTC/timezone event timestamps, while third-party iCal libraries add unnecessary RAM overhead on a Pi Zero 2 W.
- **Updated Standard Rule:** Prefer keyless live feeds cached in-memory for 6 hours (`~4` tiny HTTP calls/day) with pure, unit-testable parser functions (`parse_hebcal_context`, pure-Python RFC 5545 `parse_ical_events` with line unfolding and ASCII normalization). When a live feed succeeds and reports no active event, trust the live response (`return None`) rather than falling through to broad offline fallback date ranges; reserve offline fallbacks strictly for network errors or when the user disables live mode in settings.

### 5. Generic `date_events` Setting Type & Autonomous Critical Plugins (`celebrations`, `system_vitals`)
- **Symptom:** Personal birthdays hardcoded in `plugin.yaml` made plugins less reusable across users, and critical hardware failures (CPU overheat, low RAM, lost internet) must still alert the user even when offline or during sleep hours.
- **Root Cause:** Standard string/list settings could not trigger AI face matching or Evolution Proposals on add, and regular plugins depended on cloud LLM reachability and yielded to sleep mode.
- **Updated Standard Rule:** Keep all built-in plugins generic and reusable: use `type: date_events` in `plugin.yaml` so the Web Admin Dashboard automatically renders a Date + Description + **Add & Ask AI** editor (`POST /api/plugins/{id}/events`) that selects the best existing sprite or opens an `agy` Evolution Proposal. For critical hardware/health monitors (e.g., `system_vitals`, `priority: 100`), set `autonomous=True` (zero-network local fallback when offline or low on memory, tight 6s timeout when online) and `override_sleep=True` for severe alerts.

### 6. Remote GitHub Registry & Automated CI Packaging (`lomosapience/bytesloth-plugins`)
- **Symptom:** Manually rebuilding `.zip` packages and copying them into `./hub_registry/` made sharing optional plugins and shipping updates across devices tedious.
- **Root Cause:** Local-only zip catalogs lack SemVer update checks, SHA-256 verification, and zero-server remote distribution.
- **Updated Standard Rule:** Publish optional/community plugins to `lomosapience/bytesloth-plugins` under `plugins/<plugin_id>/` with SemVer `version`, `min_core_version: "2.0.0"`, and `changelog`. Pushing to `main` triggers `.github/workflows/build-registry.yml` (`scripts/build_registry.py`), which packages deterministic `dist/<plugin_id>-<version>.zip` archives and updates root `registry.json`. ByteSloth Core (`app/core/registry.py`) reads `./data/config/registry_sources.json` (seeded from `PLUGIN_REGISTRY_URL`), supports optional `GITHUB_REGISTRY_TOKEN` Bearer auth for private repos, verifies SHA-256 checksums, and hot-reloads installed updates live.

### 7. Zero-Core-Change Interactive Plugin Panels (`ui_panel` + `setup_guide` + Action Bridge)
- **Symptom:** Wiring plugin-specific FastAPI routes (e.g. `/api/radar/*`) and dedicated HTML/JS tabs inside core `app/` couples core releases to individual plugins and forces a container rebuild whenever a plugin adds UI features.
- **Root Cause:** Standard `settings:` fields cover forms, but interactive two-column lists (discovered vs. tracked items) and custom button actions had no generic contract.
- **Updated Standard Rule:** Never add plugin-specific routes or tabs to core `app/`. Instead:
  1. Put a concise 3–5 line Markdown `setup_guide:` in `plugin.yaml` (rendered safely with copyable code blocks in the Admin UI; reserve long architecture docs for `README.md`).
  2. For standard two-column lists, declare `ui_panel: {type: two_column_tracker, tab_label, left_title, right_title, ...}` in `plugin.yaml` and implement `get_ui_state(now, settings)` + `handle_action(action, payload, now, settings)` on `BasePlugin`.
  3. For plugins needing custom HTML/CSS/JS widgets (time pickers, custom grids, charts) that evolve independently of core Docker rebuilds, declare `ui_panel: {type: custom_page, tab_label, entry: ui/index.html}` and place assets inside `./plugins/<plugin_id>/ui/`. Core serves them strictly jailed at `GET /api/plugins/{id}/ui/{asset_path}` (`Cache-Control: no-store`), embeds them in a sandboxed iframe (`sandbox="allow-scripts allow-forms"`), and scopes a `window.postMessage` bridge (`bytesloth:getView`, `bytesloth:action`, `bytesloth:resize`, `bytesloth:toast`) strictly to that plugin's own API.

### 8. Self-Contained Multi-Module Plugins (`importlib` + Pydantic v2) & `postMessage` Shape (`direct_chat`)
- **Symptom:** Registry plugins split across sibling files (e.g. `chat_service.py`, `channels.py`) failed with `ImportError` on relative imports or `PydanticUserError` on `exec_module()`, and custom iframe buttons failed with `"Missing action name"` when `action` was nested inside `payload`.
- **Root Cause:** `PluginManager` loads `provider.py` directly via `spec_from_file_location("bytesloth_plugin_<id>", ...)` outside a normal package, and `app/web/app.js` reads top-level `msg.action` / `msg.payload` / `msg.message`.
- **Updated Standard Rule:** Load sibling modules relative to `Path(__file__).resolve().parent` using `importlib.util.spec_from_file_location` and ALWAYS register `sys.modules[mod_name] = mod` **before** calling `spec.loader.exec_module(mod)`. In custom `ui/index.html` pages, post top-level `{ type: "bytesloth:action", reqId, action, payload }` and `{ type: "bytesloth:toast", message }`.

### 9. Living Vitals (`stat_deltas`) & Evolution Telemetry Feedback
- **Symptom:** Active plugins fired repeatedly without affecting ByteSloth's `restfulness`, `fitness`, `morale`, `focus`, `social`, `satiety`, or `stress`, leaving Evolution's `vitals_telemetry` flagging `unmapped_active_plugins`.
- **Root Cause:** Core's emotion fallback can only guess generic effects from sprite names; domain-specific outcomes (e.g. match win vs. loss, outage vs. resolved, workout vs. yoga) live inside each plugin.
- **Updated Standard Rule:** Declare tailored `stat_deltas` on every active `PluginContext` returned by a plugin (Pydantic v2's default `extra="ignore"` keeps it 100% compatible with older core versions), and for async interactive events call `getattr(self.runtime, "apply_stat_deltas", None)` safely when present. Keep per-action deltas grounded (`-15..+15` for vitals, `-1..+2` for slow traits) so ByteSloth's vitals stay responsive and feed clean telemetry into `vitals_evolution`.






