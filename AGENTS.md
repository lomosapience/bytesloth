# ByteSloth Agent Guide

All code, comments, documentation, UI copy, plugin metadata, and generated character captions in this repository MUST be strictly in **English**.

## Git & Pull Request Workflow (Mandatory)

Both `lomosapience/bytesloth` and `lomosapience/bytesloth-plugins` enforce branch protection on `main` (direct pushes, force-pushes, and branch deletion are blocked, including for admins).

- **NEVER** commit or push directly to `main`.
- Always start from an up-to-date `main`, create a descriptive feature branch (`feat/...`, `fix/...`, `docs/...`, `chore/...`), run `pytest` (and `scripts/build_registry.py` for plugin registry changes), push the branch to `origin`, and open a Pull Request with `gh pr create`.
- Both repos run **Gemini Code Assist for GitHub** (configured via `.gemini/config.yaml` and `.gemini/styleguide.md`) and GitHub Actions CI (`.github/workflows/ci.yml`) on pull requests. After opening a PR, check CI status and inspect Gemini review comments (`gh api repos/<owner>/<repo>/pulls/<number>/comments`) before merging.
- Leave merging to the user unless they explicitly ask to merge the PR.

## Project Skills (Mandatory Reference)

Before slicing raw sprite sheets or creating/editing ByteSloth plugins, ALWAYS read and follow the project's local skills in `.agent/skills/`:

1. **Sprite Slicing:** [`.agent/skills/slice-character-sprites/SKILL.md`](.agent/skills/slice-character-sprites/SKILL.md)
   - Uses `scripts/slice_sprites.py` + `scripts/generate_anim_frames.py` to produce baseline-aligned `100x102` 4-frame 1-bit monochrome portrait PNG loops, `_preview_grid.png`, and animated GIF previews.
   - Follow its **Standard & Deviation Protocol** whenever an edge case occurs and append the lesson to `## Learned Edge Cases & Deviations`.
2. **Plugin Creation:** [`.agent/skills/create-bytesloth-plugin/SKILL.md`](.agent/skills/create-bytesloth-plugin/SKILL.md)
   - Scaffolds modular plugins in `./plugins/<plugin_id>/` (`plugin.yaml`, `provider.py`, 4-frame `100x102` `sprites/`) or packaged `.zip` plugins in `./hub_registry/`.
   - Follow its **Standard & Deviation Protocol** whenever a new plugin pattern or quirk is discovered.

## Architecture Quick Reference
- `app/core/plugin_base.py`: `BasePlugin`, `PluginContext`, `Scenario`.
- `app/core/plugin_manager.py`: Dynamic loader from built-in `./plugins/`, Hub-installed `./data/plugins/`, and local-only `./data/local_plugins/`, TTL caching, priority + configurable Spotlight Cadence resolution (`SPOTLIGHT_EVERY_N_CYCLES`), state persistence (`./data/plugins_state.json`), and hot-reload/zip installation.
- `app/core/sprite_registry.py`: Shared plugin-aware `SpriteRegistry` indexing `100x102` 4-frame sprites across `assets/sprites/core/`, `./plugins/`, `./data/plugins/`, and `./data/local_sprites/`.
- `app/core/llm_router/` & `app/core/model_router.py`: Provider-agnostic, config-driven Pool Router (`openai_compatible`, `gemini`, `anthropic_compatible`) backed by `./config/llm_router.yaml` and live UI/YAML overrides in `./data/config/llm_router.yaml` (never store raw secrets in YAML — use `api_key_env`), with per-model RPM/TPM/RPD circuit breakers and timezone-aware quota resets (`./data/llm_router_state.json`).
- `app/core/soul.py` & `app/core/brain.py`: Living Vitals (`restfulness`, `morale`, `fitness`, `focus`, `social`, `satiety` + `SoulEngine.register_custom_stat()` + `./data/local_plugins/vital_mappings.json`), `./data/soul/` persistent identity/memories/offline deck, streak-breaking memory recall, zero-RAM autonomous fallback, and zero-token sleep mode (`00:30`–`07:30`).
- `app/core/renderer.py`: `250x122` 1-bit (`mode="1"`) e-ink composer with `100x102` close-up portrait panel (left), `142x102` caption bubble (right), status bar, dark-mode sleep inversion, and 4-frame expressive animations.
- `app/display/`: `mock` (Mac/Web UI) and `waveshare_v4` (`gpiozero` + `spidev`, partial refresh + full refresh every 60 ticks or state change).
- Runtime RAM target: `<150 MB` on Raspberry Pi Zero 2 W (512 MB RAM).

## Saved Progress & Guides
- [`docs/ROADMAP_AND_PROGRESS.md`](docs/ROADMAP_AND_PROGRESS.md): Full snapshot of `v2.1` completed features, all 10 built-in + 16 remote registry plugins, and planned next iterations (Security Hardening, agent-agnostic Evolution Sync, Prebuilt ARM64 CI, `lan_radar` presence, Pi RAM Optimization).
- [`docs/PI_DEPLOYMENT_GUIDE.md`](docs/PI_DEPLOYMENT_GUIDE.md): Step-by-step Raspberry Pi Zero 2 W (64-bit OS Lite) + Waveshare 2.13" V4 + on-Pi Git & SSH Docker push setup guide.

