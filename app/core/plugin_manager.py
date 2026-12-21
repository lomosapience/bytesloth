"""Dynamic Plugin Manager: loads ./plugins/, polls with TTL cache, persists state, and installs from Hub."""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import io
import json
import logging
import shutil
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, time, timezone
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, Field

from app.config import Settings
from app.core.persistence import atomic_write_json
from app.core.plugin_base import (
    BasePlugin,
    PluginContext,
    PluginManifest,
    Scenario,
    ensure_plugin_sprites,
)
from app.core.sprite_registry import SpriteRegistry

logger = logging.getLogger(__name__)
VITAL_MAPPINGS_MAX_BYTES = 64 * 1024


def parse_hhmm(value: str) -> time:
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid HH:MM time: {value!r}")
    return time(hour=int(parts[0]), minute=int(parts[1]))


def is_time_in_sleep_window(now_time: time, sleep_start: time, sleep_end: time) -> bool:
    """Return True if ``now_time`` is inside ``[sleep_start, sleep_end)`` (supports midnight wrap)."""
    if sleep_start == sleep_end:
        return False
    if sleep_start < sleep_end:
        return sleep_start <= now_time < sleep_end
    return now_time >= sleep_start or now_time < sleep_end


@dataclass
class LoadedPlugin:
    plugin: BasePlugin
    manifest: PluginManifest
    plugin_dir: Path
    enabled: bool
    settings: dict[str, Any]
    cached_context: PluginContext | None = None
    cached_at: datetime | None = None
    last_error: str | None = None


class ResolvedContext(BaseModel):
    """Unified context produced by PluginManager for SlothBrain and FrameRenderer."""

    timestamp_iso: str
    local_time_str: str
    local_date_str: str
    day_of_week: str
    hour: int
    is_sleep_time: bool = False
    active_plugin_id: str
    active_plugin_name: str
    active_context: PluginContext
    ambient_data: dict[str, Any] = Field(default_factory=dict)
    secondary_summaries: list[str] = Field(default_factory=list)
    simulated_scenario: str | None = None


class PluginManager:
    """Loads, caches, polls, persists, and hot-reloads ByteSloth plugins."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.plugins_dir = settings.plugins_path
        self.data_dir = settings.data_path
        self.user_plugins_dir = self.data_dir / "plugins"
        self.local_plugins_dir = self.data_dir / "local_plugins"
        self.local_sprites_dir = self.data_dir / "local_sprites"
        self.hub_dir = settings.hub_registry_path
        self.assets_sprites_dir = self.plugins_dir.parent / "assets" / "sprites"
        self.state_file = self.data_dir / "plugins_state.json"

        self._tz = ZoneInfo(settings.timezone)
        self._sleep_start = parse_hhmm(settings.sleep_start)
        self._sleep_end = parse_hhmm(settings.sleep_end)

        self._plugins: dict[str, LoadedPlugin] = {}
        self._state: dict[str, dict[str, Any]] = {}
        self.spotlight_every_n_cycles: int = max(1, int(settings.spotlight_every_n_cycles))
        self._rotation_cycle: int = 0
        self._seen_spotlight_sigs: set[str] = set()
        self._last_spotlight_plugin: str | None = None
        self.sprite_registry = SpriteRegistry(
            assets_sprites_dir=self.assets_sprites_dir,
            local_sprites_dir=self.local_sprites_dir,
        )
        self._load_state()
        self.reload_plugins()

    # ---- Persistence (`./data/plugins_state.json`) ----

    def _load_state(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.state_file.exists():
            self._state = {}
            return
        try:
            raw = json.loads(self.state_file.read_text(encoding="utf-8"))
            self._state = raw if isinstance(raw, dict) else {}
        except Exception as exc:
            logger.warning("Failed to read %s, starting with empty state: %s", self.state_file, exc)
            self._state = {}

    def _save_state(self) -> None:
        atomic_write_json(self.state_file, self._state)

    def _effective_settings(self, manifest: PluginManifest) -> dict[str, Any]:
        defaults = {field.key: field.default for field in manifest.settings}
        saved = self._state.get(manifest.id, {}).get("settings", {})
        if isinstance(saved, dict):
            defaults.update(saved)
        return defaults

    def _effective_enabled(self, manifest: PluginManifest) -> bool:
        saved_entry = self._state.get(manifest.id, {})
        if "enabled" in saved_entry:
            return bool(saved_entry["enabled"])
        return bool(manifest.enabled)

    # ---- Dynamic Plugin Discovery & Hot-Reload ----

    def _load_plugin_from_dir(self, plugin_dir: Path) -> LoadedPlugin | None:
        yaml_path = plugin_dir / "plugin.yaml"
        provider_path = plugin_dir / "provider.py"
        if not yaml_path.exists() or not provider_path.exists():
            return None

        raw_yaml = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        manifest = PluginManifest.model_validate(raw_yaml)
        ensure_plugin_sprites(plugin_dir, manifest)

        mod_name = f"bytesloth_plugin_{manifest.id}"
        # Clear any stale module instance so hot-reloading picks up code changes cleanly
        sys.modules.pop(mod_name, None)

        spec = importlib.util.spec_from_file_location(mod_name, provider_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Cannot load spec for {provider_path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        spec.loader.exec_module(module)

        plugin_cls: type[BasePlugin] | None = getattr(module, "Plugin", None)
        if plugin_cls is None or not (
            inspect.isclass(plugin_cls) and issubclass(plugin_cls, BasePlugin)
        ):
            for _, obj in inspect.getmembers(module, inspect.isclass):
                if issubclass(obj, BasePlugin) and obj is not BasePlugin:
                    plugin_cls = obj
                    break
        if plugin_cls is None:
            raise RuntimeError(f"No BasePlugin subclass found in {provider_path}")

        instance = plugin_cls(manifest=manifest, plugin_dir=plugin_dir)
        return LoadedPlugin(
            plugin=instance,
            manifest=manifest,
            plugin_dir=plugin_dir,
            enabled=self._effective_enabled(manifest),
            settings=self._effective_settings(manifest),
        )

    def has_local_override(self, plugin_id: str) -> bool:
        """Return True when `plugin_id` has a protected local evolution in `./data/local_plugins/`."""
        candidate = self.local_plugins_dir / Path(plugin_id).name
        return (candidate / "plugin.yaml").is_file() and (candidate / "provider.py").is_file()

    def reload_plugins(self) -> list[str]:
        """Discover and (re)load plugins across 3 layers: built-in -> Hub overlay -> local evolved."""
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        self.user_plugins_dir.mkdir(parents=True, exist_ok=True)
        self.local_plugins_dir.mkdir(parents=True, exist_ok=True)
        prev_cache = {
            pid: (lp.cached_context, lp.cached_at) for pid, lp in self._plugins.items()
        }
        loaded: dict[str, LoadedPlugin] = {}

        # 3-layer precedence:
        # 1. ./plugins/            (git-tracked built-ins; never modified by Hub or local evolutions)
        # 2. ./data/plugins/       (git-ignored Hub/registry installs & updates)
        # 3. ./data/local_plugins/ (git-ignored local evolutions; never overwritten by git pull or Hub)
        search_layers: list[tuple[str, Path]] = [("builtin", self.plugins_dir)]
        seen_roots = {self.plugins_dir.resolve()}
        for layer_name, root in (
            ("hub_overlay", self.user_plugins_dir),
            ("local_evolved", self.local_plugins_dir),
        ):
            res = root.resolve()
            if res not in seen_roots:
                seen_roots.add(res)
                search_layers.append((layer_name, root))

        for layer_name, root in search_layers:
            for child in sorted(root.iterdir()):
                if not child.is_dir() or child.name.startswith((".", "_")):
                    continue
                try:
                    lp = self._load_plugin_from_dir(child)
                    if lp is not None:
                        if lp.manifest.id in prev_cache:
                            lp.cached_context, lp.cached_at = prev_cache[lp.manifest.id]
                        loaded[lp.manifest.id] = lp
                        logger.info(
                            "Loaded plugin '%s' v%s (%s, priority=%d, enabled=%s, sprites=%d)",
                            lp.manifest.id,
                            lp.manifest.version,
                            layer_name,
                            lp.manifest.priority,
                            lp.enabled,
                            len(lp.manifest.sprites),
                        )
                except Exception as exc:
                    logger.error("Failed to load plugin in %s: %s", child, exc)

        self._plugins = loaded
        self.sprite_registry.rebuild(
            plugins=self._plugins,
            assets_sprites_dir=self.assets_sprites_dir,
            local_sprites_dir=self.local_sprites_dir,
        )
        return list(loaded.keys())

    # ---- Accessors & Mutations ----

    def get_plugin(self, plugin_id: str) -> LoadedPlugin:
        if plugin_id not in self._plugins:
            raise KeyError(f"Unknown plugin: {plugin_id!r}")
        return self._plugins[plugin_id]

    def list_plugins(self) -> list[LoadedPlugin]:
        return sorted(
            self._plugins.values(),
            key=lambda lp: (-lp.manifest.priority, lp.manifest.id),
        )

    def update_plugin(
        self,
        plugin_id: str,
        *,
        enabled: bool | None = None,
        new_settings: dict[str, Any] | None = None,
    ) -> LoadedPlugin:
        lp = self.get_plugin(plugin_id)
        entry = self._state.setdefault(plugin_id, {})

        if enabled is not None:
            lp.enabled = bool(enabled)
            entry["enabled"] = lp.enabled

        if new_settings is not None:
            coerced = self._coerce_settings(lp.manifest, new_settings)
            lp.settings.update(coerced)
            entry["settings"] = dict(lp.settings)
            # Invalidate TTL cache so new settings take effect immediately
            lp.cached_at = None
            lp.cached_context = None

        self._save_state()
        return lp

    @staticmethod
    def _coerce_settings(manifest: PluginManifest, raw: dict[str, Any]) -> dict[str, Any]:
        schema_by_key = {f.key: f for f in manifest.settings}
        out: dict[str, Any] = {}
        for k, v in raw.items():
            field_def = schema_by_key.get(k)
            if field_def is None:
                out[k] = v
                continue
            if field_def.type == "boolean":
                if isinstance(v, str):
                    out[k] = v.strip().lower() in {"1", "true", "yes", "on"}
                else:
                    out[k] = bool(v)
            elif field_def.type == "number":
                try:
                    num = float(v)
                    out[k] = int(num) if num.is_integer() and isinstance(field_def.default, int) else num
                except (TypeError, ValueError):
                    out[k] = field_def.default
            elif field_def.type == "list":
                if isinstance(v, list):
                    out[k] = [str(item).strip() for item in v if str(item).strip()]
                elif isinstance(v, str):
                    out[k] = [
                        line.strip()
                        for line in v.replace(",", "\n").splitlines()
                        if line.strip()
                    ]
                else:
                    out[k] = field_def.default
            elif field_def.type in {"date_events", "calendar_events"}:
                if isinstance(v, list):
                    cleaned_events: list[dict[str, Any]] = []
                    for item in v:
                        if isinstance(item, dict) and item.get("date") and item.get("description"):
                            cleaned_events.append(dict(item))
                    out[k] = cleaned_events
                else:
                    out[k] = field_def.default
            else:
                out[k] = str(v)
        return out

    def coerce_sprite(self, plugin_id: str, emotion: str) -> tuple[str, str]:
        """Resolve `(plugin_id, emotion)` via shared SpriteRegistry (supports cross-plugin refs & moods)."""
        entry = self.sprite_registry.resolve(plugin_id, emotion, allow_cross_plugin=True)
        if entry is not None:
            return entry.namespace, entry.sprite_id

        if plugin_id in self._plugins:
            lp = self._plugins[plugin_id]
            if emotion in lp.manifest.sprites:
                return plugin_id, emotion
            first = next(iter(lp.manifest.sprites), None)
            if first:
                return plugin_id, first

        fallback_pid = "core_hoodie" if "core_hoodie" in self._plugins else next(iter(self._plugins))
        fallback_lp = self._plugins[fallback_pid]
        first_em = next(iter(fallback_lp.manifest.sprites))
        return fallback_pid, first_em

    def sprite_path(self, plugin_id: str, emotion: str) -> Path:
        frames = self.sprite_frames(plugin_id, emotion)
        return frames[0]

    def sprite_frames(self, plugin_id: str, emotion: str) -> list[Path]:
        entry = self.sprite_registry.resolve(plugin_id, emotion, allow_cross_plugin=True)
        if entry is not None and entry.frames:
            return list(entry.frames)
        pid, em = self.coerce_sprite(plugin_id, emotion)
        return self._plugins[pid].plugin.sprite_frames(em)

    def get_all_scenarios(self) -> list[Scenario]:
        scenarios: list[Scenario] = []
        for lp in self.list_plugins():
            try:
                scenarios.extend(lp.plugin.get_preview_scenarios())
            except Exception as exc:
                logger.warning("Failed to get scenarios from plugin '%s': %s", lp.manifest.id, exc)
        return scenarios

    def find_scenario(self, scenario_id: str) -> Scenario | None:
        for sc in self.get_all_scenarios():
            if sc.id == scenario_id:
                return sc
        return None

    # ---- Concurrent Polling & Priority Resolution ----

    async def _poll_one(
        self, lp: LoadedPlugin, now_local: datetime, force: bool
    ) -> tuple[LoadedPlugin, PluginContext | None]:
        now_utc = datetime.now(timezone.utc)
        effective_ttl = lp.manifest.ttl_seconds
        if lp.cached_context is not None and lp.cached_context.live_poll_seconds is not None:
            effective_ttl = min(effective_ttl, max(15, int(lp.cached_context.live_poll_seconds)))

        if (
            not force
            and lp.cached_at is not None
            and effective_ttl > 0
            and (now_utc - lp.cached_at).total_seconds() < effective_ttl
        ):
            return lp, lp.cached_context

        try:
            ctx = await asyncio.wait_for(
                lp.plugin.fetch_context(now_local, dict(lp.settings)),
                timeout=10.0,
            )
            lp.cached_context = ctx
            lp.cached_at = now_utc
            lp.last_error = None
            return lp, ctx
        except Exception as exc:
            lp.last_error = str(exc)
            logger.warning("Plugin '%s' fetch_context failed: %s", lp.manifest.id, exc)
            return lp, lp.cached_context

    def set_spotlight_every_n_cycles(self, every_n: int) -> dict[str, Any]:
        """Configure how often all-day spotlight plugins win vs. rotating secondary/desk plugins."""
        self.spotlight_every_n_cycles = max(1, min(20, int(every_n)))
        return self.get_rotation_status()

    def get_rotation_status(self) -> dict[str, Any]:
        every_n = max(1, int(self.spotlight_every_n_cycles))
        return {
            "spotlight_every_n_cycles": every_n,
            "cycle_index": self._rotation_cycle,
            "next_slot": (self._rotation_cycle % every_n) + 1,
            "last_spotlight_plugin": self._last_spotlight_plugin,
        }

    def _build_desk_fallback(self) -> tuple[LoadedPlugin, PluginContext]:
        fallback_pid = "core_hoodie" if "core_hoodie" in self._plugins else next(iter(self._plugins))
        desk_lp = self._plugins[fallback_pid]
        desk_ctx = PluginContext(
            badge="DESK",
            summary="Regular desk day in cyber-hoodie.",
            details="No urgent holidays or alerts. Pure coding & caffeine vibes.",
            preferred_emotion=next(iter(desk_lp.manifest.sprites)),
            fallback_captions=[
                "Works on my desk. Ship it before the sloth naps.",
                "Green tests, warm hoodie, zero pager alerts.",
            ],
        )
        return desk_lp, desk_ctx

    async def poll_and_resolve(
        self,
        now: datetime | None = None,
        *,
        force: bool = False,
        advance_rotation: bool = False,
    ) -> ResolvedContext:
        """Poll enabled plugins concurrently and resolve the active costume (with Spotlight Cadence)."""
        now_local = now.astimezone(self._tz) if now else datetime.now(self._tz)
        is_sleep = is_time_in_sleep_window(now_local.time(), self._sleep_start, self._sleep_end)

        enabled_plugins = [lp for lp in self.list_plugins() if lp.enabled]
        results = await asyncio.gather(
            *(self._poll_one(lp, now_local, force=force) for lp in enabled_plugins)
        )

        ambient: dict[str, Any] = {}
        active_costumes: list[tuple[LoadedPlugin, PluginContext]] = []
        secondary_summaries: list[str] = []

        for lp, ctx in results:
            if ctx is None:
                continue
            if ctx.ambient_data:
                ambient.update(ctx.ambient_data)
            if ctx.triggers_costume:
                active_costumes.append((lp, ctx))
            elif ctx.summary:
                secondary_summaries.append(f"{lp.manifest.name}: {ctx.summary}")

        # Critical alerts with override_sleep=True (e.g. Pi overheat / OOM) bypass sleep mode
        sleep_overrides = [
            (lp, ctx) for lp, ctx in active_costumes if ctx.override_sleep
        ]

        # Nighttime sleep schedule overrides regular costumes without burning LLM tokens
        if is_sleep and not sleep_overrides:
            sleep_pid = "core_hoodie" if "core_hoodie" in self._plugins else next(iter(self._plugins))
            sleep_lp = self._plugins[sleep_pid]
            sleep_emotion = "sleep" if "sleep" in sleep_lp.manifest.sprites else next(iter(sleep_lp.manifest.sprites))
            sleep_ctx = PluginContext(
                badge="SLEEP",
                summary="Nighttime sleep schedule active.",
                details="Recharging cyber-sloth batteries in dark mode.",
                preferred_emotion=sleep_emotion,
                fallback_captions=[
                    "Zzz... defragging brain. Come back after coffee.",
                    "Sleep mode active. Dreaming of zero merge conflicts.",
                    "Recharging sloth batteries. Do not wake for Jira.",
                ],
                is_sleep=True,
            )
            return ResolvedContext(
                timestamp_iso=now_local.isoformat(timespec="seconds"),
                local_time_str=now_local.strftime("%H:%M"),
                local_date_str=now_local.strftime("%a %d %b"),
                day_of_week=now_local.strftime("%A"),
                hour=now_local.hour,
                is_sleep_time=True,
                active_plugin_id=sleep_lp.manifest.id,
                active_plugin_name=sleep_lp.manifest.name,
                active_context=sleep_ctx,
                ambient_data=ambient,
                secondary_summaries=secondary_summaries,
            )

        if active_costumes:
            # Highest priority wins; remaining active contexts become secondary LLM context
            active_costumes.sort(key=lambda pair: (-pair[0].manifest.priority, pair[0].manifest.id))

            if advance_rotation and self.spotlight_every_n_cycles > 1:
                interrupts = [
                    (lp, ctx)
                    for lp, ctx in active_costumes
                    if ctx.autonomous or ctx.override_sleep or ctx.live_poll_seconds is not None
                ]
                if interrupts:
                    winner_lp, winner_ctx = interrupts[0]
                    for other_lp, other_ctx in active_costumes:
                        if other_lp.manifest.id != winner_lp.manifest.id:
                            secondary_summaries.append(f"{other_lp.manifest.name}: {other_ctx.summary}")
                else:
                    top_lp, top_ctx = active_costumes[0]
                    sig_key = f"{top_lp.manifest.id}:{top_ctx.event_signature or top_ctx.badge}"
                    if sig_key not in self._seen_spotlight_sigs:
                        if len(self._seen_spotlight_sigs) >= 32:
                            self._seen_spotlight_sigs.clear()
                        self._seen_spotlight_sigs.add(sig_key)
                        self._rotation_cycle = 0

                    slot = self._rotation_cycle % self.spotlight_every_n_cycles
                    if slot == 0:
                        winner_lp, winner_ctx = top_lp, top_ctx
                        self._last_spotlight_plugin = top_lp.manifest.id
                    else:
                        non_spotlight_pool = list(active_costumes[1:])
                        if "core_hoodie" in self._plugins and top_lp.manifest.id != "core_hoodie":
                            if not any(lp.manifest.id == "core_hoodie" for lp, _ in non_spotlight_pool):
                                non_spotlight_pool.append(self._build_desk_fallback())
                        if non_spotlight_pool:
                            winner_lp, winner_ctx = non_spotlight_pool[(slot - 1) % len(non_spotlight_pool)]
                        else:
                            winner_lp, winner_ctx = top_lp, top_ctx
                            self._last_spotlight_plugin = top_lp.manifest.id

                    for other_lp, other_ctx in active_costumes:
                        if other_lp.manifest.id != winner_lp.manifest.id:
                            secondary_summaries.append(f"{other_lp.manifest.name}: {other_ctx.summary}")
                    self._rotation_cycle += 1
            else:
                winner_lp, winner_ctx = active_costumes[0]
                for other_lp, other_ctx in active_costumes[1:]:
                    secondary_summaries.append(f"{other_lp.manifest.name}: {other_ctx.summary}")
        else:
            winner_lp, winner_ctx = self._build_desk_fallback()

        return ResolvedContext(
            timestamp_iso=now_local.isoformat(timespec="seconds"),
            local_time_str=now_local.strftime("%H:%M"),
            local_date_str=now_local.strftime("%a %d %b"),
            day_of_week=now_local.strftime("%A"),
            hour=now_local.hour,
            is_sleep_time=bool(winner_ctx.is_sleep),
            active_plugin_id=winner_lp.manifest.id,
            active_plugin_name=winner_lp.manifest.name,
            active_context=winner_ctx,
            ambient_data=ambient,
            secondary_summaries=secondary_summaries,
        )

    async def build_scenario_context(
        self, scenario: Scenario, now: datetime | None = None
    ) -> ResolvedContext:
        """Build a ResolvedContext for a plugin's preview Scenario."""
        now_local = now.astimezone(self._tz) if now else datetime.now(self._tz)
        lp = self.get_plugin(scenario.plugin_id)
        ambient = dict(scenario.context.ambient_data)
        if "temperature_c" not in ambient:
            # Pull cached weather ambient data if available
            weather_lp = self._plugins.get("weather_outfits")
            if weather_lp and weather_lp.cached_context and weather_lp.cached_context.ambient_data:
                ambient.update(weather_lp.cached_context.ambient_data)

        return ResolvedContext(
            timestamp_iso=now_local.isoformat(timespec="seconds"),
            local_time_str=now_local.strftime("%H:%M"),
            local_date_str=now_local.strftime("%a %d %b"),
            day_of_week=now_local.strftime("%A"),
            hour=2 if scenario.context.is_sleep else now_local.hour,
            is_sleep_time=bool(scenario.context.is_sleep),
            active_plugin_id=lp.manifest.id,
            active_plugin_name=lp.manifest.name,
            active_context=scenario.context,
            ambient_data=ambient,
            simulated_scenario=scenario.id,
        )

    # ---- Local Hub Registry (`./hub_registry/`) & Zip Installation ----

    def list_hub_catalog(self) -> list[dict[str, Any]]:
        """List available packaged plugins in `./hub_registry/`."""
        self.hub_dir.mkdir(parents=True, exist_ok=True)
        catalog_path = self.hub_dir / "catalog.json"
        items: list[dict[str, Any]] = []
        seen_ids: set[str] = set()

        if catalog_path.exists():
            try:
                raw = json.loads(catalog_path.read_text(encoding="utf-8"))
                for entry in raw.get("plugins", []):
                    pid = str(entry.get("id", ""))
                    zip_name = str(entry.get("package", f"{pid}.zip"))
                    zip_path = self.hub_dir / zip_name
                    if not pid or not zip_path.exists():
                        continue
                    seen_ids.add(pid)
                    items.append(
                        {
                            "id": pid,
                            "name": entry.get("name", pid),
                            "version": entry.get("version", "1.0.0"),
                            "description": entry.get("description", ""),
                            "priority": entry.get("priority", 50),
                            "package": zip_name,
                            "installed": pid in self._plugins,
                        }
                    )
            except Exception as exc:
                logger.warning("Failed to parse hub catalog.json: %s", exc)

        # Also surface any extra .zip packages dropped into ./hub_registry/
        for zip_file in sorted(self.hub_dir.glob("*.zip")):
            pid = zip_file.stem
            if pid in seen_ids:
                continue
            items.append(
                {
                    "id": pid,
                    "name": pid.replace("_", " ").title(),
                    "version": "1.0.0",
                    "description": f"Local plugin archive ({zip_file.name})",
                    "priority": 50,
                    "package": zip_file.name,
                    "installed": pid in self._plugins,
                }
            )
        return items

    def install_from_hub(self, plugin_id: str) -> LoadedPlugin:
        """Install a packaged plugin from `./hub_registry/<plugin_id>.zip` and hot-reload."""
        safe_id = Path(plugin_id).name
        zip_path = self.hub_dir / f"{safe_id}.zip"
        if not zip_path.exists():
            raise FileNotFoundError(f"Hub package not found: {zip_path.name}")
        return self.install_from_zip_bytes(zip_path.read_bytes())

    def collect_plugin_vital_mappings(self) -> dict[str, dict[str, Any]]:
        """Collect optional `custom_stats` and `vital_mappings` declared or bundled in loaded plugins."""
        custom_stats: dict[str, dict[str, Any]] = {}
        plugins_map: dict[str, dict[str, Any]] = {}

        for lp in self._plugins.values():
            pid = lp.manifest.id
            declared_stats = getattr(lp.manifest, "custom_stats", None) or {}
            declared_emotions = getattr(lp.manifest, "vital_mappings", None) or {}
            plugin_stat_keys: list[str] = []

            if isinstance(declared_stats, dict) and declared_stats:
                for skey, sspec in declared_stats.items():
                    if isinstance(sspec, dict):
                        custom_stats[str(skey)] = dict(sspec)
                        plugin_stat_keys.append(str(skey))

            if isinstance(declared_emotions, dict) and declared_emotions:
                plugins_map[pid] = {
                    "custom_stats": list(plugin_stat_keys),
                    "emotions": {
                        str(em): dict(deltas)
                        for em, deltas in declared_emotions.items()
                        if isinstance(deltas, dict)
                    },
                }

            vm_file = lp.plugin_dir / "vital_mappings.json"
            if vm_file.is_file():
                try:
                    sz = vm_file.stat().st_size
                    if 0 < sz <= VITAL_MAPPINGS_MAX_BYTES:
                        raw = json.loads(vm_file.read_text(encoding="utf-8"))
                        if isinstance(raw, dict):
                            raw_cs = raw.get("custom_stats")
                            file_cs_keys: list[str] = []
                            if isinstance(raw_cs, dict):
                                for skey, sspec in raw_cs.items():
                                    if isinstance(sspec, dict):
                                        custom_stats[str(skey)] = dict(sspec)
                                        file_cs_keys.append(str(skey))

                            raw_plugins = raw.get("plugins")
                            if isinstance(raw_plugins, dict):
                                for target_pid, pcfg in raw_plugins.items():
                                    if isinstance(pcfg, dict):
                                        plugins_map[str(target_pid)] = dict(pcfg)
                            elif isinstance(raw.get("emotions"), dict):
                                entry = dict(plugins_map.get(pid) or {})
                                merged_keys = list(
                                    dict.fromkeys(list(entry.get("custom_stats") or []) + file_cs_keys)
                                )
                                entry["custom_stats"] = merged_keys
                                entry["emotions"] = dict(raw["emotions"])
                                plugins_map[pid] = entry
                except Exception as exc:
                    logger.warning("Failed to parse %s: %s", vm_file, exc)

            if plugin_stat_keys and pid not in plugins_map:
                plugins_map[pid] = {"custom_stats": plugin_stat_keys, "emotions": {}}

        return {"custom_stats": custom_stats, "plugins": plugins_map}

    @staticmethod
    def zip_has_plugin_manifest(zip_bytes: bytes) -> bool:
        """Return True when a zip archive contains `plugin.yaml` outside `__MACOSX`."""
        try:
            with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                for name in zf.namelist():
                    parts = Path(name).parts
                    if "__MACOSX" in parts:
                        continue
                    if Path(name).name == "plugin.yaml":
                        return True
        except zipfile.BadZipFile:
            return False
        return False

    def install_vital_mappings_from_zip_bytes(self, zip_bytes: bytes) -> dict[str, Any]:
        """Safely extract `vital_mappings.json` from a zip archive into `./data/local_plugins/vital_mappings.json`."""
        self.local_plugins_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="bytesloth_vm_") as tmp:
            tmp_root = Path(tmp)
            try:
                with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                    for info in zf.infolist():
                        member_path = (tmp_root / info.filename).resolve()
                        if not str(member_path).startswith(str(tmp_root.resolve())):
                            raise ValueError(f"Unsafe path in zip archive: {info.filename}")
                        zf.extract(info, tmp_root)
            except zipfile.BadZipFile as exc:
                raise ValueError("Uploaded file is not a valid .zip archive.") from exc

            vm_candidates = [
                p for p in tmp_root.rglob("vital_mappings.json") if "__MACOSX" not in p.parts
            ]
            if not vm_candidates:
                raise ValueError("Archive must contain plugin.yaml (and provider.py) or vital_mappings.json.")
            vm_path = vm_candidates[0]
            sz = vm_path.stat().st_size
            if sz <= 0 or sz > VITAL_MAPPINGS_MAX_BYTES:
                raise ValueError("vital_mappings.json size is empty or exceeds 64 KB limit.")
            try:
                raw = json.loads(vm_path.read_text(encoding="utf-8"))
            except Exception as exc:
                raise ValueError(f"Invalid vital_mappings.json: {exc}") from exc

            if not isinstance(raw, dict):
                raise ValueError("vital_mappings.json must contain a JSON object.")
            new_custom = raw.get("custom_stats") if isinstance(raw.get("custom_stats"), dict) else {}
            new_plugins = raw.get("plugins") if isinstance(raw.get("plugins"), dict) else {}
            if not new_custom and not new_plugins:
                raise ValueError("vital_mappings.json must define 'custom_stats' or 'plugins'.")

            target_path = self.local_plugins_dir / "vital_mappings.json"
            existing: dict[str, Any] = {"version": 1, "custom_stats": {}, "plugins": {}}
            if target_path.is_file():
                try:
                    prev = json.loads(target_path.read_text(encoding="utf-8"))
                    if isinstance(prev, dict):
                        if isinstance(prev.get("custom_stats"), dict):
                            existing["custom_stats"] = dict(prev["custom_stats"])
                        if isinstance(prev.get("plugins"), dict):
                            existing["plugins"] = dict(prev["plugins"])
                except Exception:
                    pass

            for k, v in new_custom.items():
                if isinstance(v, dict):
                    existing["custom_stats"][str(k)] = dict(v)
            for k, v in new_plugins.items():
                if isinstance(v, dict):
                    existing["plugins"][str(k)] = dict(v)

            atomic_write_json(target_path, existing)
            return {
                "path": str(target_path),
                "custom_stats": sorted(str(k) for k in new_custom.keys()),
                "plugins": sorted(str(k) for k in new_plugins.keys()),
            }

    def install_from_zip_bytes(
        self,
        zip_bytes: bytes,
        *,
        target_scope: Literal["auto", "hub", "local"] = "auto",
    ) -> LoadedPlugin:
        """Safely validate, extract a `.zip` plugin into `./data/plugins/<id>/` or `./data/local_plugins/<id>/`, and hot-reload."""
        self.user_plugins_dir.mkdir(parents=True, exist_ok=True)
        self.local_plugins_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="bytesloth_pkg_") as tmp:
            tmp_root = Path(tmp)
            try:
                with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                    for info in zf.infolist():
                        # Guard against zip-slip path traversal
                        member_path = (tmp_root / info.filename).resolve()
                        if not str(member_path).startswith(str(tmp_root.resolve())):
                            raise ValueError(f"Unsafe path in zip archive: {info.filename}")
                        zf.extract(info, tmp_root)
            except zipfile.BadZipFile as exc:
                raise ValueError("Uploaded file is not a valid .zip archive.") from exc

            # Locate plugin.yaml either at zip root or inside a single top-level folder
            yaml_candidates = [
                p for p in tmp_root.rglob("plugin.yaml") if "__MACOSX" not in p.parts
            ]
            if not yaml_candidates:
                raise ValueError("Plugin archive must contain plugin.yaml.")
            source_dir = yaml_candidates[0].parent
            if not (source_dir / "provider.py").exists():
                raise ValueError("Plugin archive must contain provider.py alongside plugin.yaml.")

            raw_yaml = yaml.safe_load((source_dir / "plugin.yaml").read_text(encoding="utf-8"))
            manifest = PluginManifest.model_validate(raw_yaml)
            if not manifest.id.replace("_", "").isalnum():
                raise ValueError(f"Invalid plugin id: {manifest.id!r}")

            use_local = target_scope == "local" or (
                target_scope == "auto" and bool(getattr(manifest, "local_only", False))
            )
            install_root = self.local_plugins_dir if use_local else self.user_plugins_dir
            target_dir = install_root / manifest.id
            if target_dir.exists():
                shutil.rmtree(target_dir)
            shutil.copytree(source_dir, target_dir)
            ensure_plugin_sprites(target_dir, manifest)

        self.reload_plugins()
        lp = self.get_plugin(manifest.id)
        # Invalidate any cache carried over from the previous version so the upgrade takes effect immediately
        lp.cached_context = None
        lp.cached_at = None
        return lp

    def serialize_plugin(self, lp: LoadedPlugin, active_plugin_id: str | None = None) -> dict[str, Any]:
        parent_res = lp.plugin_dir.parent.resolve()
        if parent_res == self.local_plugins_dir.resolve():
            source_layer = "local_evolved"
        elif parent_res == self.user_plugins_dir.resolve():
            source_layer = "hub_overlay"
        else:
            source_layer = "builtin"
        return {
            "id": lp.manifest.id,
            "name": lp.manifest.name,
            "version": lp.manifest.version,
            "source": source_layer,
            "local_override": self.has_local_override(lp.manifest.id),
            "description": lp.manifest.description,
            "setup_guide": lp.manifest.setup_guide.strip(),
            "ui_panel": lp.manifest.ui_panel.model_dump() if lp.manifest.ui_panel else None,
            "enabled": lp.enabled,
            "priority": lp.manifest.priority,
            "ttl_seconds": lp.manifest.ttl_seconds,
            "is_active": lp.manifest.id == active_plugin_id,
            "sprites": lp.manifest.sprite_descriptions(),
            "sprite_frame_counts": {
                em: len(lp.plugin.sprite_frames(em)) for em in lp.manifest.sprites
            },
            "settings_schema": [f.model_dump() for f in lp.manifest.settings],
            "settings": lp.settings,
            "last_summary": lp.cached_context.summary if lp.cached_context else None,
            "last_badge": lp.cached_context.badge if lp.cached_context else None,
            "last_error": lp.last_error,
            "scenarios": [s.model_dump() for s in lp.plugin.get_preview_scenarios()],
        }
