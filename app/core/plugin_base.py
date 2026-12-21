"""Base contract for all modular ByteSloth behavior/costume plugins (multi-frame animated)."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field

SPRITE_WIDTH = 100
SPRITE_HEIGHT = 102


def _frame_sort_key(path: Path) -> tuple[int, str]:
    match = re.search(r"(\d+)$", path.stem)
    return (int(match.group(1)) if match else 0, path.name)


class SettingField(BaseModel):
    """Schema describing one user-editable plugin setting shown in the Plugin Hub UI."""

    key: str
    label: str
    type: Literal[
        "string", "number", "boolean", "text", "list", "date_events", "calendar_events"
    ] = "string"
    default: Any = ""
    description: str = ""


class PluginUIPanel(BaseModel):
    """Optional Admin Dashboard panel auto-rendered by ByteSloth core."""

    type: Literal["two_column_tracker", "custom_page"] = "two_column_tracker"
    tab_label: str = ""
    subtitle: str = ""
    entry: str = "ui/index.html"
    height: int = Field(default=720, ge=240, le=3000)
    left_title: str = "Discovered"
    left_description: str = ""
    right_title: str = "Tracked"
    right_description: str = ""


class PluginManifest(BaseModel):
    """Parsed metadata from `./plugins/<plugin_id>/plugin.yaml`.

    `sprites` maps `emotion_key` either to a plain description string or a rich dict:
    `{"description": "...", "frames": ["frame_0.png", "frame_1.png", ...]}`.
    """

    id: str
    name: str
    version: str = "1.0.0"
    min_core_version: str = "1.0.0"
    description: str = ""
    setup_guide: str = ""
    changelog: str = ""
    enabled: bool = True
    priority: int = Field(default=50, ge=1, le=100)
    ttl_seconds: int = Field(default=900, ge=0)
    persona_hint: str = ""
    ui_panel: PluginUIPanel | None = None
    local_only: bool = False
    custom_stats: dict[str, dict[str, Any]] = Field(default_factory=dict)
    vital_mappings: dict[str, dict[str, int]] = Field(default_factory=dict)
    sprites: dict[str, str | dict[str, Any]] = Field(default_factory=dict)
    settings: list[SettingField] = Field(default_factory=list)

    def sprite_description(self, emotion: str) -> str:
        val = self.sprites.get(emotion, "")
        if isinstance(val, dict):
            return str(val.get("description", ""))
        return str(val)

    def sprite_descriptions(self) -> dict[str, str]:
        return {em: self.sprite_description(em) for em in self.sprites}

    def declared_frame_names(self, emotion: str) -> list[str]:
        val = self.sprites.get(emotion)
        if isinstance(val, dict) and isinstance(val.get("frames"), list):
            return [str(f) for f in val["frames"]]
        return []


class PluginContext(BaseModel):
    """Dynamic context returned by a plugin's `fetch_context()` or preview `Scenario`."""

    badge: str = Field(description="Short uppercase badge shown in top-right status bar (<= 12 chars).")
    summary: str = Field(description="One-line English summary of why this plugin is active.")
    details: str = Field(default="", description="Extra context notes injected into the AI prompt.")
    preferred_emotion: str | None = Field(
        default=None,
        description="Optional suggested sprite emotion key from this plugin's sprites.",
    )
    fallback_captions: list[str] = Field(
        default_factory=list,
        description="Offline English fallback captions (<= 70 plain ASCII chars each).",
    )
    triggers_costume: bool = Field(
        default=True,
        description="When False, contributes ambient_data/secondary context without overriding the costume.",
    )
    ambient_data: dict[str, Any] = Field(
        default_factory=dict,
        description="Ambient metadata shared across the display/LLM (e.g. temperature_c, weather_condition, city).",
    )
    event_signature: str = Field(
        default="",
        description="Deterministic real-time state key (e.g. 'barca:4018:goal:2-1' or 'biathlon:start'). When this changes, ByteSloth refreshes immediately.",
    )
    live_poll_seconds: int | None = Field(
        default=None,
        description="Optional fast polling interval (seconds) while a live match/race/incident is active or imminent.",
    )
    autonomous: bool = Field(
        default=False,
        description="When True (e.g. critical vitals / offline mode), ByteSloth can react autonomously without requiring cloud LLM connectivity.",
    )
    override_sleep: bool = Field(
        default=False,
        description="When True, critical conditions (e.g. Pi overheat or OOM) override the nighttime sleep schedule.",
    )
    info_line: str = Field(
        default="",
        description="Optional short plain-ASCII contextual line shown in the bottom-right e-ink info block (falls back to Pi vitals when empty).",
    )
    stat_deltas: dict[str, int] = Field(
        default_factory=dict,
        description="Optional Soul vital/trait deltas applied when this action runs (e.g. {'fitness': 6, 'restfulness': -8, 'stress': -5}).",
    )
    is_sleep: bool = False


class Scenario(BaseModel):
    """One-click simulation scenario surfaced dynamically on the Web Dashboard."""

    id: str
    label: str
    plugin_id: str
    context: PluginContext


@dataclass
class PluginRuntime:
    """Generic runtime services injected by ByteSloth core into any plugin via `attach_runtime()`."""

    data_dir: Path
    model_router: Any
    soul: Any
    capture_state_snapshot: Callable[[], dict[str, Any]]
    push_frame: Callable[..., Awaitable[dict[str, Any]]]
    get_enabled_plugin_ids: Callable[[], list[str]]
    sprite_registry: Any = None
    apply_stat_deltas: Callable[..., dict[str, int]] | None = None


class BasePlugin(ABC):
    """Abstract base class subclassed by every `./plugins/<id>/provider.py`."""

    def __init__(self, manifest: PluginManifest, plugin_dir: Path) -> None:
        self.manifest = manifest
        self.plugin_dir = plugin_dir
        self.runtime: PluginRuntime | None = None

    def attach_runtime(self, runtime: PluginRuntime) -> None:
        """Receive generic ByteSloth runtime services (router, soul, state snapshot, frame push)."""
        self.runtime = runtime

    async def on_start(self, settings: dict[str, Any]) -> None:
        """Optional async startup hook (e.g. background polling loops)."""
        return None

    async def on_stop(self) -> None:
        """Optional async shutdown hook for graceful teardown."""
        return None

    async def on_settings_updated(self, settings: dict[str, Any], enabled: bool) -> None:
        """Optional async hook called when plugin enabled state or settings change."""
        return None

    @abstractmethod
    async def fetch_context(
        self, now: datetime, settings: dict[str, Any]
    ) -> PluginContext | None:
        """Return a `PluginContext` when active (or supplying ambient data), else `None`."""

    def get_preview_scenarios(self) -> list[Scenario]:
        """Return simulation scenarios shown as quick buttons in the Web Dashboard."""
        return []

    def get_ui_state(self, now: datetime, settings: dict[str, Any]) -> dict[str, Any] | None:
        """Optional declarative JSON state for plugins that declare `ui_panel` in `plugin.yaml`."""
        return None

    def handle_action(
        self,
        action: str,
        payload: dict[str, Any],
        now: datetime,
        settings: dict[str, Any],
    ) -> dict[str, Any]:
        """Optional synchronous handler for `POST /api/plugins/{plugin_id}/action/{action}`."""
        raise NotImplementedError(
            f"Plugin '{self.manifest.id}' does not implement action '{action}'."
        )

    async def handle_async_action(
        self,
        action: str,
        payload: dict[str, Any],
        now: datetime,
        settings: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Optional async action handler; return `None` to fall back to sync `handle_action()`."""
        return None

    def get_evolution_signals(
        self,
        limit: int = 12,
        since: datetime | str | None = None,
    ) -> list[dict[str, Any]]:
        """Optional experience/feedback signals contributed by this plugin to Evolution."""
        return []

    def sprite_frames(self, emotion: str) -> list[Path]:
        """Resolve ordered animation frame paths for ``emotion``.

        Supports `sprites/<emotion>/frame_0.png, frame_1.png, ...` as well as
        explicit `frames:` in `plugin.yaml` and backwards-compatible single-file
        `sprites/<emotion>.png`.
        """
        sprites_dir = self.plugin_dir / "sprites"
        anim_dir = sprites_dir / emotion

        declared = self.manifest.declared_frame_names(emotion)
        if declared:
            resolved = [anim_dir / name for name in declared if (anim_dir / name).exists()]
            if resolved:
                return resolved

        if anim_dir.is_dir():
            discovered = sorted(
                (p for p in anim_dir.glob("*.png") if not p.name.startswith("_")),
                key=_frame_sort_key,
            )
            if discovered:
                return discovered

        single = sprites_dir / f"{emotion}.png"
        if single.exists():
            return [single]

        return [anim_dir / "frame_0.png"]

    def sprite_path(self, emotion: str) -> Path:
        return self.sprite_frames(emotion)[0]


def generate_placeholder_sprite(plugin_id: str, emotion: str, frame_idx: int = 0) -> Image.Image:
    """Auto-generate a crisp animated 1-bit 100x102 labeled portrait placeholder frame (0..3)."""
    img = Image.new("1", (SPRITE_WIDTH, SPRITE_HEIGHT), 1)
    draw = ImageDraw.Draw(img)
    draw.fontmode = "1"

    dy = (0, -2, -3, -1)[frame_idx % 4]

    draw.rounded_rectangle(
        [3, 4, SPRITE_WIDTH - 4, SPRITE_HEIGHT - 4], radius=8, fill=1, outline=0, width=2
    )

    # Cute animated cyber-sloth portrait silhouette
    draw.ellipse([24, 14 + dy, 76, 56 + dy], fill=1, outline=0, width=2)
    draw.ellipse([30, 27 + dy, 46, 39 + dy], fill=0)
    draw.ellipse([54, 27 + dy, 70, 39 + dy], fill=0)
    # Animated visor HUD scanline + natural blink on frame 2
    if frame_idx in (1, 3):
        draw.line([(33, 33 + dy), (43, 33 + dy)], fill=1, width=1)
    else:
        draw.point([(38, 33 + dy)], fill=1)
    if frame_idx == 2:
        draw.line([(58, 33 + dy), (65, 33 + dy)], fill=1, width=1)
    else:
        draw.point([(62, 33 + dy)], fill=1)
    draw.ellipse([46, 36 + dy, 54, 42 + dy], fill=0)
    draw.arc([40, 40 + dy, 60, 50 + dy], start=15, end=165, fill=0, width=1)

    if frame_idx > 0:
        sx = 12 if frame_idx % 2 == 1 else SPRITE_WIDTH - 13
        draw.line([(sx - 2, 14), (sx + 2, 14)], fill=0, width=1)
        draw.line([(sx, 12), (sx, 16)], fill=0, width=1)

    # Label ribbon at bottom with blinking LED indicator
    draw.rectangle([7, 66, SPRITE_WIDTH - 8, 92], fill=0)
    font = ImageFont.load_default()
    draw.text((10, 69), plugin_id[:12].upper(), fill=1, font=font)
    draw.text((10, 81), emotion[:12], fill=1, font=font)
    if frame_idx % 2 == 0:
        draw.rectangle([SPRITE_WIDTH - 14, 69, SPRITE_WIDTH - 11, 72], fill=1)
    return img


def ensure_plugin_sprites(plugin_dir: Path, manifest: PluginManifest) -> None:
    """Ensure every emotion in `plugin.yaml` has 4-frame animated 1-bit 100x102 PNGs."""
    sprites_dir = plugin_dir / "sprites"
    sprites_dir.mkdir(parents=True, exist_ok=True)
    for emotion in manifest.sprites:
        single = sprites_dir / f"{emotion}.png"
        anim_dir = sprites_dir / emotion
        has_frames = anim_dir.is_dir() and any(
            p for p in anim_dir.glob("*.png") if not p.name.startswith("_")
        )
        if single.exists() or has_frames:
            continue

        anim_dir.mkdir(parents=True, exist_ok=True)
        for idx in range(4):
            placeholder = generate_placeholder_sprite(manifest.id, emotion, frame_idx=idx)
            placeholder.save(anim_dir / f"frame_{idx}.png", format="PNG", optimize=True)
