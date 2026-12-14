# ByteSloth Agent Guide

All code, comments, documentation, UI copy, plugin metadata, and generated character captions in this repository MUST be strictly in **English**.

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
- `app/core/plugin_manager.py`: Dynamic loader from `./plugins/`, TTL caching, priority resolution, state persistence (`./data/plugins_state.json`), and hot-reload/zip installation from `./hub_registry/`.
- `app/core/brain.py`: `google-genai` Structured Outputs (`gemini-2.5-flash-lite`) + `./data/history.json` rolling 10-caption memory + offline fallback + zero-token sleep mode (`00:30`–`07:30`).
- `app/core/renderer.py`: `250x122` 1-bit (`mode="1"`) e-ink composer with `100x102` close-up portrait panel (left), `142x102` caption bubble (right), status bar, dark-mode sleep inversion, and 4-frame expressive animations.
- `app/display/`: `mock` (Mac/Web UI) and `waveshare_v4` (`gpiozero` + `spidev`, partial refresh + full refresh every 8 cycles).
- Runtime RAM target: `<150 MB` on Raspberry Pi Zero 2 W (512 MB RAM).

## Saved Progress & Guides
- [`docs/ROADMAP_AND_PROGRESS.md`](docs/ROADMAP_AND_PROGRESS.md): Full snapshot of completed features, all 10 built-in plugins, and planned next iterations (Admin Dashboard Security, Pi Zero 2 W bring-up, Mac-to-Pi `agy` evolution sync).
- [`docs/PI_DEPLOYMENT_GUIDE.md`](docs/PI_DEPLOYMENT_GUIDE.md): Step-by-step Raspberry Pi Zero 2 W (64-bit OS Lite) + Waveshare 2.13" V4 + SSH Docker push setup guide.

