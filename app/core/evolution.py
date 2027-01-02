"""Character Progression & Daily AI Evolution Proposal Engine (AI coding agent prompt generator).

Designed for ultra-low token usage on Raspberry Pi Zero 2 W:
- Samples up to 4 diverse 1-bit 250x122 screen screenshots per day (~1.6 KB each) into
  `./data/snapshots/YYYY-MM-DD/` (auto-pruned after 7 days).
- Computes pure-Python daily telemetry metrics from `./data/behavior_log.jsonl`.
- Once per day (at configurable `EVOLUTION_HOUR`, or on-demand via Web UI), sends ONE
  compact multimodal request containing the daily metrics, recent JSONL behavior
  transitions, and a single stitched 2x2 screenshot contact sheet (saving ~75% vision tokens)
  to produce an actionable AI agent change proposal saved in `./data/proposals/`.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import shutil
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageDraw
from pydantic import BaseModel, Field, field_validator, model_validator

from app.config import Settings
from app.core.brain import BehaviorLogStore
from app.core.llm_router import estimate_input_tokens
from app.core.llm_router.config import DEFAULT_POOL_BUDGETS
from app.core.model_router import ModelRouter
from app.core.persistence import atomic_write_json, atomic_write_text
from app.core.soul import BUILTIN_STAT_KEYS, EVOLVED_RULE_ID_RE, STAT_ALIASES, SoulEngine
from app.models import HistoryEntry, sanitize_caption

logger = logging.getLogger(__name__)


class EvolutionUnavailableError(RuntimeError):
    """Raised when no LLM provider can generate an evolution proposal (local fallback disabled)."""


EVOLUTION_SYSTEM_PROMPT = """You are ByteSloth's lead character & behavioral evolution architect (250x122 1-bit e-ink companion, Raspberry Pi Zero 2 W, Python/FastAPI).

Goal: evolve ByteSloth's **behavioral variability** and **living parameters** from lived experience (Soul vitals/traits/custom_stats, core memories, episodic notes, transition loops, boredom streaks, underused sprites, daily snapshots).

Rules:
1. Strictly English, plain ASCII captions <= 70 chars (no emojis), Pi RAM < 150 MB.
2. Prioritize character/behavior variety (`new_behavior`, `new_sprites`, `new_plugin`, `persona_evolution`, `vitals_evolution`, `autonomous_soul`) over UI/code tweaks. Avoid repeating the most recent proposal's category unless urgent.
3. Tune **Living Vitals** (`vitals_telemetry`, unmapped plugins, flat stats) via `vitals_evolution` or **Autonomous Soul** (`autonomous_soul_health`, offline fallback variety) via `autonomous_soul`.
4. List 1-3 concrete lived triggers in `inspired_by`.
5. Choose `tier` and `target_scope` cleanly:
   - `tier="micro"` (`auto_patch` structured data, 1-click apply, ZERO code edits): custom stats (`default` 0..100, `decay_per_day` -20..+20), `vital_mappings` deltas (strictly `-15..+15`), conditional `dialogue_rules` (prefer plugin-specific or time-blocked rules over global `plugin_id=""` wildcards), `remove_rule_ids` (prune stale, expired, or duplicate rule IDs from `Active Evolved Dialogue Rules`), `offline_quips`, or `settings_tweaks` (ONLY `spotlight_every_n_cycles` or exact existing boolean/number keys listed under `Installed Plugins`; NEVER invent new setting keys). Brief human summary in `agy_prompt`.
   - `tier="code"` (`auto_patch=null`): new plugins, 1-bit animated sprites, or Python logic.
   - `target_scope="local"`: personal home/owner/inside-joke evolutions -> `./data/local_plugins/<id>/`, `./data/local_sprites/<pack>/`, or `SoulEngine.register_custom_stat(...)` (NEVER edit git-tracked `./plugins/`, `app/`, or `./data/plugins/`).
   - `target_scope="registry"`: reusable upgrades via PR to `./plugins/<id>/` or `app/core/soul.py`/`brain.py` (reference `.agent/skills/slice-character-sprites/SKILL.md` and `.agent/skills/create-bytesloth-plugin/SKILL.md`).
6. Honor owner wishes & fresh signals, learn from `past_impacts`, rotate across categories/tiers (`vitals_evolution`, `autonomous_soul`, `new_sprites`, `new_plugin`, `persona_evolution`, `new_behavior`), and NEVER repeat themes/directives already in `Active Evolved Dialogue Rules`, `Previous Proposals`, `rejected_or_rolled_back`, or already-installed features."""


class AutoPatchCustomStat(BaseModel):
    """Tier-1 custom vital/trait definition applied directly via `SoulEngine.register_custom_stat()`."""

    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=40)
    kind: Literal["vital", "pressure", "trait"] = "vital"
    default: int = Field(default=50, ge=0, le=100)
    decay_per_day: int = Field(default=0, ge=-20, le=20)
    description: str = Field(default="", max_length=160)


class AutoPatchDialogueRule(BaseModel):
    """Tier-1 conditional dialogue & offline quip rule stored in `./data/soul/evolved_rules.json`."""

    id: str = Field(min_length=1, max_length=64)
    plugin_id: str = Field(default="", max_length=64)
    time_block: Literal["", "morning", "afternoon", "evening", "night"] = ""
    min_sarcasm: int | None = Field(default=None, ge=0, le=100)
    max_restfulness: int | None = Field(default=None, ge=0, le=100)
    min_stress: int | None = Field(default=None, ge=0, le=100)
    directive: str = Field(min_length=4, max_length=180)
    offline_quips: list[str] = Field(default_factory=list, max_length=5)

    @field_validator("id")
    @classmethod
    def _validate_rule_id(cls, value: str) -> str:
        clean = str(value or "").strip()
        if not EVOLVED_RULE_ID_RE.match(clean):
            raise ValueError(f"Invalid dialogue rule ID '{value}'.")
        return clean


class AutoPatchOfflineQuips(BaseModel):
    """Tier-1 offline caption additions stored in `./data/soul/offline_deck.json`."""

    bucket: str = Field(default="idle", max_length=32)
    quips: list[str] = Field(min_length=1, max_length=6)


class AutoPatchSettingTweak(BaseModel):
    """Tier-1 safe setting tweak targeting `spotlight_every_n_cycles` or numeric/boolean plugin settings."""

    target: Literal["spotlight_every_n_cycles", "plugin_setting"]
    plugin_id: str = Field(default="", max_length=64)
    key: str = Field(min_length=1, max_length=64)
    value: int | float | bool

    @model_validator(mode="after")
    def _validate_target(self) -> "AutoPatchSettingTweak":
        if self.target == "plugin_setting" and not self.plugin_id.strip():
            raise ValueError("plugin_setting tweak requires a non-empty `plugin_id`.")
        return self


class AutoPatchSpec(BaseModel):
    """Strictly validated Tier-1 micro-evolution payload applied manually on-device without code edits."""

    summary: str = Field(default="", max_length=180)
    custom_stats: list[AutoPatchCustomStat] = Field(default_factory=list, max_length=3)
    vital_mappings: dict[str, dict[str, dict[str, int]]] = Field(default_factory=dict)
    dialogue_rules: list[AutoPatchDialogueRule] = Field(default_factory=list, max_length=2)
    remove_rule_ids: list[str] = Field(default_factory=list, max_length=6)
    offline_quips: list[AutoPatchOfflineQuips] = Field(default_factory=list, max_length=2)
    settings_tweaks: list[AutoPatchSettingTweak] = Field(default_factory=list, max_length=3)

    @field_validator("remove_rule_ids")
    @classmethod
    def _clean_remove_rule_ids(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for raw in value or []:
            clean = str(raw or "").strip()
            if clean and clean not in seen:
                seen.add(clean)
                out.append(clean)
        return out

    @field_validator("vital_mappings")
    @classmethod
    def _validate_vital_deltas(
        cls, value: dict[str, dict[str, dict[str, int]]]
    ) -> dict[str, dict[str, dict[str, int]]]:
        cleaned: dict[str, dict[str, dict[str, int]]] = {}
        for pid, em_map in (value or {}).items():
            clean_pid = str(pid or "").strip()
            if not clean_pid or not isinstance(em_map, dict):
                raise ValueError(f"Invalid vital_mappings plugin entry: {pid!r}")
            cleaned_em: dict[str, dict[str, int]] = {}
            for em, deltas in em_map.items():
                clean_em = str(em or "").strip()
                if not clean_em or not isinstance(deltas, dict):
                    raise ValueError(f"Invalid vital_mappings emotion entry for '{clean_pid}': {em!r}")
                cleaned_deltas: dict[str, int] = {}
                for stat_k, delta_v in deltas.items():
                    iv = int(delta_v)
                    if iv < -15 or iv > 15:
                        raise ValueError(
                            f"Vital delta for {clean_pid}.{clean_em}.{stat_k} must be within -15..+15, got {iv}"
                        )
                    cleaned_deltas[str(stat_k).strip()] = iv
                cleaned_em[clean_em] = cleaned_deltas
            cleaned[clean_pid] = cleaned_em
        return cleaned

    def has_changes(self) -> bool:
        return bool(
            self.custom_stats
            or self.vital_mappings
            or self.dialogue_rules
            or self.remove_rule_ids
            or self.offline_quips
            or self.settings_tweaks
        )


def _canonical_custom_stat_key(key: str) -> str:
    raw = str(key or "").strip().lower().replace(" ", "_")
    return STAT_ALIASES.get(raw, raw)


def sanitize_auto_patch_against_plugins(
    patch: AutoPatchSpec | None,
    installed_plugins: list[dict[str, Any]],
) -> tuple[AutoPatchSpec | None, list[str]]:
    """Drop invalid `custom_stats` or nonexistent/mismatched `settings_tweaks` against installed plugins."""
    if patch is None:
        return None, []

    plugin_schemas: dict[str, dict[str, str]] = {}
    for p in installed_plugins:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "").strip()
        if not pid:
            continue
        plugin_schemas[pid] = {
            str(f.get("key") or "").strip(): str(f.get("type") or "")
            for f in (p.get("settings_schema") or [])
            if isinstance(f, dict) and f.get("key")
        }

    dropped: list[str] = []
    valid_stats: list[AutoPatchCustomStat] = []
    for cs in patch.custom_stats:
        clean_key = _canonical_custom_stat_key(cs.key)
        if not clean_key or clean_key in BUILTIN_STAT_KEYS:
            dropped.append(f"Custom stat key '{cs.key}' is empty or conflicts with a built-in stat.")
            continue
        valid_stats.append(cs)

    valid_tweaks: list[AutoPatchSettingTweak] = []
    for tweak in patch.settings_tweaks:
        if tweak.target == "spotlight_every_n_cycles":
            if isinstance(tweak.value, bool) or not isinstance(tweak.value, (int, float)):
                dropped.append("spotlight_every_n_cycles tweak requires an integer value.")
                continue
            iv = int(tweak.value)
            if iv < 1 or iv > 20:
                dropped.append("spotlight_every_n_cycles must be between 1 and 20.")
                continue
            valid_tweaks.append(tweak)
        elif tweak.target == "plugin_setting":
            pid = tweak.plugin_id.strip()
            schema = plugin_schemas.get(pid)
            if schema is None:
                dropped.append(f"Unknown plugin '{pid}'.")
                continue
            ftype = schema.get(tweak.key)
            if ftype is None:
                dropped.append(f"Unknown setting '{tweak.key}' on plugin '{pid}'.")
                continue
            if ftype not in {"number", "boolean"}:
                dropped.append(
                    f"Setting '{pid}.{tweak.key}' (type={ftype}) is not eligible for Tier-1 auto_patch."
                )
                continue
            if ftype == "boolean" and not isinstance(tweak.value, bool):
                dropped.append(f"Setting '{pid}.{tweak.key}' requires a boolean value.")
                continue
            if ftype == "number" and (
                isinstance(tweak.value, bool) or not isinstance(tweak.value, (int, float))
            ):
                dropped.append(f"Setting '{pid}.{tweak.key}' requires a numeric value.")
                continue
            valid_tweaks.append(tweak)

    if not dropped:
        return patch, []
    return patch.model_copy(update={"custom_stats": valid_stats, "settings_tweaks": valid_tweaks}), dropped


class EvolutionWish(BaseModel):
    """Owner steering hint fed into the next Evolution cycle (`evolution_wishes.json`)."""

    id: str
    text: str = Field(min_length=3, max_length=220)
    created_at: str
    status: Literal["active", "consumed"] = "active"
    consumed_by_proposal_id: str | None = None


class EvolutionProposalOutput(BaseModel):
    """Structured output returned by LLM for an experience-driven ByteSloth evolution proposal."""

    tier: Literal["micro", "code"] = Field(
        default="code",
        description="'micro' for safe Tier-1 data patches applyable directly on Pi; 'code' for coding-agent prompts.",
    )
    category: Literal[
        "new_behavior",
        "new_sprites",
        "new_plugin",
        "persona_evolution",
        "vitals_evolution",
        "autonomous_soul",
        "system_prompt",
        "code_improvement",
        "renderer_ui",
    ]
    target_scope: Literal["local", "registry"] = Field(
        default="registry",
        description="'local' for personal home/memory-specific ideas; 'registry' for reusable shared plugins/upgrades.",
    )
    title: str = Field(description="Concise proposal title (<= 80 chars).")
    inspired_by: list[str] = Field(
        default_factory=list,
        description="1-3 concrete lived signals (core memory, transition loop, streak, or boredom pattern) that sparked this proposal.",
    )
    observations: list[str] = Field(
        description="2-4 concrete observations from lived memories, transition patterns, metrics, and screen snapshots."
    )
    expected_impact: str = Field(
        description="1-2 sentences describing how this adds behavioral variability or personality depth."
    )
    auto_patch: AutoPatchSpec | None = Field(
        default=None,
        description="Optional structured Tier-1 micro-evolution patch when tier=='micro'. Must be None when tier=='code'.",
    )
    agy_prompt: str = Field(
        description="Complete, self-contained English prompt ready to paste into any AI coding agent (or patch summary when tier=='micro')."
    )

    @model_validator(mode="before")
    @classmethod
    def _clamp_llm_auto_patch_bounds(cls, data: Any) -> Any:
        if not isinstance(data, dict) or not isinstance(data.get("auto_patch"), dict):
            return data
        out = dict(data)
        ap = dict(data["auto_patch"])
        vm = ap.get("vital_mappings")
        if isinstance(vm, dict):
            clamped_vm: dict[str, Any] = {}
            for pid, em_map in vm.items():
                if not isinstance(em_map, dict):
                    clamped_vm[pid] = em_map
                    continue
                clamped_em: dict[str, Any] = {}
                for em, deltas in em_map.items():
                    if not isinstance(deltas, dict):
                        clamped_em[em] = deltas
                        continue
                    clamped_d: dict[str, Any] = {}
                    for k, val in deltas.items():
                        if isinstance(val, (int, float)) and not isinstance(val, bool):
                            clamped_d[k] = max(-15, min(15, int(round(float(val)))))
                        else:
                            clamped_d[k] = val
                    clamped_em[em] = clamped_d
                clamped_vm[pid] = clamped_em
            ap["vital_mappings"] = clamped_vm
        cs = ap.get("custom_stats")
        if isinstance(cs, list):
            clamped_cs: list[Any] = []
            for item in cs:
                if isinstance(item, dict):
                    ci = dict(item)
                    if isinstance(ci.get("default"), (int, float)) and not isinstance(ci.get("default"), bool):
                        ci["default"] = max(0, min(100, int(round(float(ci["default"])))))
                    if isinstance(ci.get("decay_per_day"), (int, float)) and not isinstance(ci.get("decay_per_day"), bool):
                        ci["decay_per_day"] = max(-20, min(20, int(round(float(ci["decay_per_day"])))))
                    clamped_cs.append(ci)
                else:
                    clamped_cs.append(item)
            ap["custom_stats"] = clamped_cs
        out["auto_patch"] = ap
        return out


class EvolutionProposal(EvolutionProposalOutput):
    """Persisted evolution proposal with lifecycle status, rollback state, and post-apply impact scoring."""

    id: str
    created_at: str
    date_key: str
    status: Literal["pending", "applied", "dismissed", "rolled_back"] = "pending"
    used_llm: bool = False
    model: str = ""
    snapshot_count: int = 0
    metrics: dict[str, Any] = Field(default_factory=dict)
    prompt_file: str = ""
    dismissed_reason: str = ""
    applied_at: str | None = None
    patch_applied: bool = False
    rollback_available: bool = False
    baseline_metrics: dict[str, Any] = Field(default_factory=dict)
    impact_report: dict[str, Any] | None = None
    wish_ids: list[str] = Field(default_factory=list)


QUADRANT_ORDER: dict[str, int] = {
    "morning": 0,
    "afternoon": 1,
    "evening": 2,
    "night": 3,
}


def _hour_to_block(hour: int) -> str:
    if 6 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 22:
        return "evening"
    return "night"


class SnapshotSampler:
    """Captures up to 4 time-quadrant 250x122 1-bit screen snapshots/day & stitches one 2x2 sheet."""

    def __init__(self, snapshots_dir: Path, max_per_day: int = 4, keep_days: int = 7) -> None:
        self.snapshots_dir = snapshots_dir
        self.max_per_day = max_per_day
        self.keep_days = keep_days
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self._seen_keys_today: dict[str, set[str]] = {}
        self._seen_quadrants_today: dict[str, set[str]] = {}

    def _day_dir(self, day_key: str) -> Path:
        d = self.snapshots_dir / day_key
        d.mkdir(parents=True, exist_ok=True)
        return d

    @staticmethod
    def _filename_quadrant(name: str) -> str | None:
        prefix = name.split("_", 1)[0]
        return prefix if prefix in QUADRANT_ORDER else None

    def prune_old_days(self, today: date) -> None:
        cutoff = today - timedelta(days=self.keep_days)
        for child in self.snapshots_dir.iterdir():
            if not child.is_dir():
                continue
            try:
                d = date.fromisoformat(child.name)
                if d < cutoff:
                    shutil.rmtree(child, ignore_errors=True)
            except ValueError:
                continue

    def maybe_capture(
        self,
        png_bytes: bytes,
        *,
        plugin_id: str,
        emotion: str,
        now_local: datetime,
        allow_same_quadrant: bool = False,
    ) -> Path | None:
        """Save up to 1 distinct screenshot per time-of-day quadrant (morning/afternoon/evening/night)."""
        day_key = now_local.date().isoformat()
        day_dir = self._day_dir(day_key)
        existing = sorted(day_dir.glob("*.png"))
        if len(existing) >= self.max_per_day:
            return None

        quadrant = _hour_to_block(now_local.hour)
        seen_q = self._seen_quadrants_today.setdefault(day_key, set())
        for ex in existing:
            q_from_name = self._filename_quadrant(ex.name)
            if q_from_name:
                seen_q.add(q_from_name)
        if not allow_same_quadrant and quadrant in seen_q:
            return None

        seen = self._seen_keys_today.setdefault(day_key, set())
        state_key = f"{plugin_id}/{emotion}"
        # Prefer diverse states across quadrants; allow same state only if zero snapshots exist today
        if existing and state_key in seen:
            return None

        fname = f"{quadrant}_{now_local.strftime('%H%M%S')}_{plugin_id}_{emotion}.png"
        out_path = day_dir / fname
        out_path.write_bytes(png_bytes)
        seen.add(state_key)
        seen_q.add(quadrant)
        self.prune_old_days(now_local.date())
        return out_path

    def list_day_snapshots(self, day_key: str) -> list[Path]:
        d = self.snapshots_dir / day_key
        if not d.exists():
            return []
        files = sorted(
            d.glob("*.png"),
            key=lambda p: (QUADRANT_ORDER.get(self._filename_quadrant(p.name) or "", 4), p.name),
        )
        return files[: self.max_per_day]

    def build_contact_sheet_png(self, day_key: str) -> tuple[bytes | None, int]:
        """Stitch up to 4 daily 250x122 screenshots into ONE 2x2 sheet (512x256) for 1 vision call."""
        files = self.list_day_snapshots(day_key)
        if not files:
            return None, 0

        W, H = 250, 122
        pad = 4
        sheet = Image.new("L", (W * 2 + pad * 3, H * 2 + pad * 3), 180)
        draw = ImageDraw.Draw(sheet)
        positions = [
            (pad, pad),
            (W + pad * 2, pad),
            (pad, H + pad * 2),
            (W + pad * 2, H + pad * 2),
        ]

        for path, (x, y) in zip(files, positions):
            try:
                with Image.open(path) as img:
                    sheet.paste(img.convert("L"), (x, y))
            except Exception:
                continue

        # Subtle divider border around any empty quadrant
        for idx in range(len(files), 4):
            x, y = positions[idx]
            draw.rectangle([x, y, x + W - 1, y + H - 1], fill=230, outline=120)

        buf = io.BytesIO()
        sheet.save(buf, format="PNG", optimize=True)
        return buf.getvalue(), len(files)


def _longest_streak(items: list[str]) -> tuple[str | None, int]:
    if not items:
        return None, 0
    best_item = items[0]
    best_len = 1
    cur_item = items[0]
    cur_len = 1
    for item in items[1:]:
        if item == cur_item:
            cur_len += 1
            if cur_len > best_len:
                best_len = cur_len
                best_item = cur_item
        else:
            cur_item = item
            cur_len = 1
    return best_item, best_len


def _compute_entry_boredom(target: list[HistoryEntry]) -> tuple[int, float, int]:
    """Return `(boredom_score, diversity_ratio, longest_emotion_streak)` for a newest-first list."""
    total = len(target)
    if total == 0:
        return 0, 1.0, 0
    chronological = list(reversed(target))
    plugin_counts = Counter(e.plugin_id for e in target)
    emotion_counts = Counter(f"{e.plugin_id}/{e.emotion}" for e in target)
    captions = [e.caption for e in target]
    unique_captions = len({c.lower() for c in captions})
    diversity_ratio = round(unique_captions / total, 2)
    _, top_plugin_cnt = plugin_counts.most_common(1)[0]
    _, top_emotion_cnt = emotion_counts.most_common(1)[0]
    dominant_plugin_pct = round((top_plugin_cnt / total) * 100)
    dominant_emotion_pct = round((top_emotion_cnt / total) * 100)
    _, longest_emotion_streak = _longest_streak(
        [f"{e.plugin_id}/{e.emotion}" for e in chronological]
    )
    boredom = 0
    if total >= 3:
        boredom = min(
            100,
            max(
                0,
                int(
                    round(
                        dominant_emotion_pct * 0.45
                        + dominant_plugin_pct * 0.25
                        + min(30, max(0, longest_emotion_streak - 1) * 7)
                        + (1.0 - diversity_ratio) * 25
                    )
                ),
            ),
        )
    return boredom, diversity_ratio, longest_emotion_streak


def _compute_rolling_baseline(entries: list[HistoryEntry], current_boredom: int) -> dict[str, Any]:
    """Summarize up to 7 most recent days of behavior logs so single-day spikes don't distort Evolution."""
    by_day: dict[str, list[HistoryEntry]] = {}
    for e in entries:
        dk = (e.timestamp or "")[:10]
        if len(dk) == 10 and dk[4] == "-" and dk[7] == "-":
            by_day.setdefault(dk, []).append(e)

    recent_days = sorted(by_day.keys(), reverse=True)[:7]
    if not recent_days:
        return {
            "days_covered": 0,
            "avg_daily_transitions": 0.0,
            "avg_boredom_score": 0.0,
            "avg_caption_diversity": 1.0,
            "chronic_dominant_plugins": {},
            "boredom_vs_baseline": 0.0,
        }

    day_boredoms: list[int] = []
    day_divs: list[float] = []
    window_plugins: Counter[str] = Counter()
    total_trans = 0
    for dk in recent_days:
        day_entries = by_day[dk]
        total_trans += len(day_entries)
        b_score, div_r, _ = _compute_entry_boredom(day_entries)
        day_boredoms.append(b_score)
        day_divs.append(div_r)
        for e in day_entries:
            window_plugins[e.plugin_id] += 1

    avg_boredom = round(sum(day_boredoms) / len(day_boredoms), 1)
    avg_div = round(sum(day_divs) / len(day_divs), 2)
    avg_trans = round(total_trans / len(recent_days), 1)
    return {
        "days_covered": len(recent_days),
        "avg_daily_transitions": avg_trans,
        "avg_boredom_score": avg_boredom,
        "avg_caption_diversity": avg_div,
        "chronic_dominant_plugins": dict(window_plugins.most_common(3)),
        "boredom_vs_baseline": round(current_boredom - avg_boredom, 1),
    }


def compute_daily_metrics(
    entries: list[HistoryEntry],
    day_key: str,
    installed_plugins: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute pure-Python behavior telemetry, monotony/streaks, 7-day baseline, and transitions."""
    day_entries = [e for e in entries if e.timestamp.startswith(day_key)]
    target = day_entries if day_entries else entries[:40]
    chronological = list(reversed(target))  # entries arrive newest-first

    plugin_counts = Counter(e.plugin_id for e in target)
    emotion_counts = Counter(f"{e.plugin_id}/{e.emotion}" for e in target)
    trigger_counts = Counter(e.trigger.split(":")[0] for e in target)

    captions = [e.caption for e in target]
    unique_captions = len({c.lower() for c in captions})
    diversity_ratio = round(unique_captions / len(captions), 2) if captions else 1.0
    avg_cap_len = round(sum(len(c) for c in captions) / len(captions), 1) if captions else 0.0
    llm_count = sum(1 for e in target if e.used_llm)
    offline_fallback_entries = [
        e for e in target if not e.used_llm and e.emotion != "sleep"
    ]
    offline_fallback_count = len(offline_fallback_entries)
    offline_unique_caps = len({e.caption.lower() for e in offline_fallback_entries if e.caption})
    offline_caption_diversity = (
        round(offline_unique_caps / offline_fallback_count, 2)
        if offline_fallback_count
        else 1.0
    )
    fallback_ratio = round(offline_fallback_count / len(target), 2) if target else 0.0
    manual_overrides = sum(
        1 for e in target if e.trigger.startswith(("manual_", "custom_", "scenario:"))
    )

    total = len(target)
    top_plugin, top_plugin_cnt = plugin_counts.most_common(1)[0] if plugin_counts else (None, 0)
    top_emotion, top_emotion_cnt = emotion_counts.most_common(1)[0] if emotion_counts else (None, 0)
    dominant_plugin_pct = round((top_plugin_cnt / total) * 100) if total else 0
    dominant_emotion_pct = round((top_emotion_cnt / total) * 100) if total else 0

    streak_plugin, longest_plugin_streak = _longest_streak([e.plugin_id for e in chronological])
    streak_emotion, longest_emotion_streak = _longest_streak(
        [f"{e.plugin_id}/{e.emotion}" for e in chronological]
    )

    # Transition pairs across broader recent history (captures multi-day loops like fika -> low_battery)
    trans_counter: Counter[tuple[str, str]] = Counter()
    all_chrono = list(reversed(entries))
    for prev_e, cur_e in zip(all_chrono, all_chrono[1:]):
        src = f"{prev_e.plugin_id}/{prev_e.emotion}"
        dst = f"{cur_e.plugin_id}/{cur_e.emotion}"
        if src != dst:
            trans_counter[(src, dst)] += 1
    top_transitions = [
        {"from": a, "to": b, "count": cnt}
        for (a, b), cnt in trans_counter.most_common(5)
    ]

    # Time-of-day mood variety (distinct emotions per block)
    block_emotions: dict[str, set[str]] = {
        "morning": set(),
        "afternoon": set(),
        "evening": set(),
        "night": set(),
    }
    for e in chronological:
        hr = (e.context_snapshot or {}).get("hour")
        if isinstance(hr, int) and 0 <= hr <= 23:
            block_emotions[_hour_to_block(hr)].add(f"{e.plugin_id}/{e.emotion}")
    time_block_variety = {k: len(v) for k, v in block_emotions.items()}

    # Identify enabled sprites that never appeared in recent history
    seen_recent = {f"{e.plugin_id}/{e.emotion}" for e in entries}
    unused_sprites: list[str] = []
    if installed_plugins:
        for p in installed_plugins:
            if not p.get("enabled", True):
                continue
            pid = p.get("id", "")
            for em in (p.get("sprites") or {}).keys():
                key = f"{pid}/{em}"
                if key not in seen_recent:
                    unused_sprites.append(key)

    # Heuristic boredom score (0..100): higher when one mood dominates, streaks grow, or captions repeat
    boredom_score, _, _ = _compute_entry_boredom(target)
    baseline_7d = _compute_rolling_baseline(entries, boredom_score)

    return {
        "date": day_key,
        "total_transitions": total,
        "history_window_entries": len(entries),
        "llm_decisions": llm_count,
        "fallback_or_sleep_decisions": total - llm_count,
        "offline_fallback_decisions": offline_fallback_count,
        "fallback_ratio": fallback_ratio,
        "offline_unique_captions": offline_unique_caps,
        "offline_caption_diversity": offline_caption_diversity,
        "manual_overrides": manual_overrides,
        "unique_captions": unique_captions,
        "caption_diversity_ratio": diversity_ratio,
        "avg_caption_length": avg_cap_len,
        "top_plugins": dict(plugin_counts.most_common(6)),
        "top_emotions": dict(emotion_counts.most_common(6)),
        "triggers": dict(trigger_counts),
        "dominant_plugin": top_plugin,
        "dominant_plugin_pct": dominant_plugin_pct,
        "dominant_emotion": top_emotion,
        "dominant_emotion_pct": dominant_emotion_pct,
        "longest_same_plugin_streak": longest_plugin_streak,
        "longest_same_plugin": streak_plugin,
        "longest_same_emotion_streak": longest_emotion_streak,
        "longest_same_emotion": streak_emotion,
        "top_transitions": top_transitions,
        "time_block_variety": time_block_variety,
        "unused_sprites": unused_sprites[:12],
        "boredom_score": boredom_score,
        "baseline_7d": baseline_7d,
    }


def compute_vitals_telemetry(soul: SoulEngine, day_key: str) -> dict[str, Any]:
    """Summarize daily vital dynamics, pinned/flat stats, top movers, and unmapped plugins (zero tokens)."""
    episodes = soul.get_recent_episodic(limit=100)
    day_eps = [e for e in episodes if e.timestamp.startswith(day_key)]
    target = day_eps if day_eps else episodes[:30]

    net_deltas: dict[str, int] = {}
    abs_movement: dict[str, int] = {}
    ranges: dict[str, dict[str, int]] = {}
    mover_scores: Counter[str] = Counter()
    plugin_hits: Counter[str] = Counter()
    plugin_declared_hits: Counter[str] = Counter()

    for e in target:
        plugin_hits[e.plugin_id] += 1
        if e.declared_plugin_deltas:
            plugin_declared_hits[e.plugin_id] += 1
        for k, d in (e.stat_deltas or {}).items():
            di = int(d)
            net_deltas[k] = net_deltas.get(k, 0) + di
            abs_movement[k] = abs_movement.get(k, 0) + abs(di)
            mover_scores[f"{e.plugin_id}/{e.emotion}"] += abs(di)
        for k, v in (e.vitals_snapshot or {}).items():
            vi = int(v)
            if k not in ranges:
                ranges[k] = {"min": vi, "max": vi}
            else:
                ranges[k]["min"] = min(ranges[k]["min"], vi)
                ranges[k]["max"] = max(ranges[k]["max"], vi)

    current_vitals = soul.get_vitals_snapshot()
    saturated_or_flat: list[str] = []
    for k, val in current_vitals.items():
        if k == "cabin_fever" and val == 0:
            continue
        if val <= 10 or val >= 95:
            saturated_or_flat.append(f"{k} pinned at {val}")
        elif len(target) >= 4 and abs_movement.get(k, 0) == 0:
            saturated_or_flat.append(f"{k} flat at {val} across {len(target)} actions")

    unmapped_active_plugins = [
        pid
        for pid, cnt in plugin_hits.most_common(8)
        if cnt >= 2 and pid != "core_hoodie" and plugin_declared_hits.get(pid, 0) == 0
    ]

    return {
        "episodes_analyzed": len(target),
        "current_vitals": current_vitals,
        "daily_net_deltas": net_deltas,
        "daily_ranges": ranges,
        "saturated_or_flat_stats": saturated_or_flat[:8],
        "top_stat_movers": [
            {"action": act, "total_abs_delta": score}
            for act, score in mover_scores.most_common(5)
        ],
        "unmapped_active_plugins": unmapped_active_plugins[:6],
        "custom_stat_count": len(soul.identity.custom_stats),
    }


class EvolutionEngine:
    """Generates and stores experience-driven AI evolution proposals for any AI coding agent."""

    def __init__(
        self,
        settings: Settings,
        behavior_log: BehaviorLogStore,
        *,
        model_router: ModelRouter | None = None,
        soul: SoulEngine | None = None,
        signal_provider: Callable[[int], list[dict[str, Any]]] | None = None,
    ) -> None:
        self.settings = settings
        self.behavior_log = behavior_log
        self.model_router = model_router
        self.soul = soul
        self._signal_provider = signal_provider
        self.proposals_dir = settings.data_path / "proposals"
        self.proposals_file = self.proposals_dir / "proposals.jsonl"
        self.wishes_file = self.proposals_dir / "evolution_wishes.json"
        self.rollbacks_dir = self.proposals_dir / "rollbacks"
        self.sampler = SnapshotSampler(settings.data_path / "snapshots")
        self.proposals_dir.mkdir(parents=True, exist_ok=True)
        self.rollbacks_dir.mkdir(parents=True, exist_ok=True)
        self._proposals: list[EvolutionProposal] = self._load()
        self._wishes: list[EvolutionWish] = self._load_wishes()

    def _load(self) -> list[EvolutionProposal]:
        if not self.proposals_file.exists():
            return []
        items: list[EvolutionProposal] = []
        for line in self.proposals_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                items.append(EvolutionProposal.model_validate_json(line))
            except Exception:
                continue
        items.reverse()
        return items[:50]

    def _save_all(self) -> None:
        chronological = list(reversed(self._proposals[:50]))
        lines = [p.model_dump_json() for p in chronological]
        atomic_write_text(self.proposals_file, "\n".join(lines) + ("\n" if lines else ""))

    def list_proposals(self, limit: int = 20) -> list[EvolutionProposal]:
        return list(self._proposals[:limit])

    def get_proposal(self, proposal_id: str) -> EvolutionProposal:
        for p in self._proposals:
            if p.id == proposal_id:
                return p
        raise KeyError(f"Unknown proposal: {proposal_id!r}")

    def _load_wishes(self) -> list[EvolutionWish]:
        if not self.wishes_file.exists():
            return []
        try:
            raw = json.loads(self.wishes_file.read_text(encoding="utf-8"))
            items = raw.get("wishes", raw) if isinstance(raw, dict) else raw
            out: list[EvolutionWish] = []
            if isinstance(items, list):
                for item in items:
                    try:
                        out.append(EvolutionWish.model_validate(item))
                    except Exception:
                        continue
            return out[:30]
        except Exception as exc:
            logger.warning("Failed to parse %s, starting empty: %s", self.wishes_file, exc)
            return []

    def _save_wishes(self) -> None:
        atomic_write_json(
            self.wishes_file,
            {"version": 1, "wishes": [w.model_dump() for w in self._wishes[:30]]},
        )

    def list_wishes(self, status: str | None = None) -> list[EvolutionWish]:
        if status is None:
            return list(self._wishes)
        return [w for w in self._wishes if w.status == status]

    def add_wish(self, text: str) -> EvolutionWish:
        clean = sanitize_caption(text, max_length=220)
        if len(clean) < 3:
            raise ValueError("Wish text must contain at least 3 printable ASCII characters.")
        wish = EvolutionWish(
            id=f"wish_{uuid.uuid4().hex[:8]}",
            text=clean,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            status="active",
        )
        self._wishes.insert(0, wish)
        self._wishes = self._wishes[:30]
        self._save_wishes()
        return wish

    def delete_wish(self, wish_id: str) -> bool:
        before = len(self._wishes)
        self._wishes = [w for w in self._wishes if w.id != wish_id]
        if len(self._wishes) == before:
            return False
        self._save_wishes()
        return True

    def _consume_wishes(self, wish_ids: list[str], proposal_id: str) -> None:
        if not wish_ids:
            return
        wanted = set(wish_ids)
        changed = False
        for w in self._wishes:
            if w.id in wanted and w.status == "active":
                w.status = "consumed"
                w.consumed_by_proposal_id = proposal_id
                changed = True
        if changed:
            self._save_wishes()

    def update_status(
        self,
        proposal_id: str,
        status: Literal["pending", "applied", "dismissed", "rolled_back"],
        *,
        reason: str = "",
        baseline_metrics: dict[str, Any] | None = None,
        patch_applied: bool | None = None,
        rollback_available: bool | None = None,
    ) -> EvolutionProposal:
        for p in self._proposals:
            if p.id == proposal_id:
                p.status = status
                if reason.strip():
                    p.dismissed_reason = sanitize_caption(reason.strip(), max_length=200)
                if status == "applied":
                    if not p.applied_at:
                        p.applied_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    if baseline_metrics is not None:
                        p.baseline_metrics = dict(baseline_metrics)
                if patch_applied is not None:
                    p.patch_applied = bool(patch_applied)
                if rollback_available is not None:
                    p.rollback_available = bool(rollback_available)
                self._save_all()
                return p
        raise KeyError(f"Unknown proposal: {proposal_id!r}")

    def evaluate_applied_impacts(
        self,
        now_utc: datetime | None = None,
        *,
        min_hours: float = 24.0,
        min_entries: int = 3,
    ) -> int:
        """Pure-Python 24-48h before/after scoring on applied proposals (zero tokens)."""
        ref_now = now_utc or datetime.now(timezone.utc)
        if ref_now.tzinfo is None:
            ref_now = ref_now.replace(tzinfo=timezone.utc)

        all_entries = self.behavior_log.get_recent_entries(limit=200)
        evaluated = 0
        dirty = False
        for p in self._proposals:
            if (
                p.status != "applied"
                or not p.applied_at
                or not p.baseline_metrics
                or p.impact_report is not None
            ):
                continue
            try:
                applied_dt = datetime.fromisoformat(p.applied_at.replace("Z", "+00:00"))
                if applied_dt.tzinfo is None:
                    applied_dt = applied_dt.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            elapsed_hours = (ref_now - applied_dt).total_seconds() / 3600.0
            if elapsed_hours < min_hours:
                continue

            post_entries: list[HistoryEntry] = []
            for e in all_entries:
                try:
                    ets = datetime.fromisoformat((e.timestamp or "").replace("Z", "+00:00"))
                    if ets.tzinfo is None:
                        ets = ets.replace(tzinfo=timezone.utc)
                except ValueError:
                    continue
                if ets > applied_dt:
                    post_entries.append(e)

            if len(post_entries) < min_entries:
                continue

            post_metrics = compute_daily_metrics(post_entries, "__post__")
            base_boredom = int(p.baseline_metrics.get("boredom_score", 0))
            base_div = float(p.baseline_metrics.get("caption_diversity_ratio", 1.0))
            post_boredom = int(post_metrics["boredom_score"])
            post_div = float(post_metrics["caption_diversity_ratio"])
            boredom_delta = post_boredom - base_boredom
            diversity_delta = round(post_div - base_div, 2)
            if boredom_delta <= -8 or diversity_delta >= 0.10:
                verdict = "improved"
            elif boredom_delta >= 10 or diversity_delta <= -0.15:
                verdict = "regressed"
            else:
                verdict = "neutral"

            p.impact_report = {
                "evaluated_at": ref_now.isoformat(timespec="seconds"),
                "window_hours": round(elapsed_hours, 1),
                "post_entries": len(post_entries),
                "baseline_boredom": base_boredom,
                "post_boredom": post_boredom,
                "boredom_delta": boredom_delta,
                "baseline_diversity": base_div,
                "post_diversity": post_div,
                "diversity_delta": diversity_delta,
                "verdict": verdict,
            }
            evaluated += 1
            dirty = True

        if dirty:
            self._save_all()
        return evaluated

    def _write_prompt_markdown(self, proposal: EvolutionProposal) -> Path:
        md_path = self.proposals_dir / f"{proposal.id}.md"
        obs_md = "\n".join(f"- {o}" for o in proposal.observations)
        inspired_md = (
            "\n".join(f"- {s}" for s in proposal.inspired_by)
            if proposal.inspired_by
            else "- Daily behavior & screen review"
        )
        patch_md = ""
        if proposal.tier == "micro" and proposal.auto_patch is not None:
            patch_md = (
                f"\n## Tier-1 Auto Patch (`auto_patch`)\n\n"
                f"```json\n{proposal.auto_patch.model_dump_json(indent=2)}\n```\n"
            )
        md = (
            f"# ByteSloth Evolution Proposal: {proposal.title}\n\n"
            f"- **ID:** `{proposal.id}`\n"
            f"- **Tier:** `{proposal.tier}`\n"
            f"- **Category:** `{proposal.category}`\n"
            f"- **Target Scope:** `{proposal.target_scope}`\n"
            f"- **Created:** `{proposal.created_at}`\n"
            f"- **Model:** `{proposal.model}`\n\n"
            f"## Inspired By (Lived Experience)\n{inspired_md}\n\n"
            f"## Observations\n{obs_md}\n\n"
            f"## Expected Impact\n{proposal.expected_impact}\n"
            f"{patch_md}\n"
            f"## Ready-to-Run AI Agent Prompt\n\n"
            f"```text\n{proposal.agy_prompt}\n```\n"
        )
        atomic_write_text(md_path, md)
        return md_path

    def _build_soul_experience_snapshot(
        self,
        day_key: str = "",
        memory_limit: int = 35,
        *,
        notes_limit: int = 8,
        include_timeline: bool = True,
        include_active_rules: bool = True,
    ) -> dict[str, Any]:
        """Extract compact Soul identity, live vitals telemetry, core memories, and episodic notes for Evolution."""
        if self.soul is None:
            return {"available": False, "core_memories": [], "recent_memory_notes": []}
        ident = self.soul.identity
        mem_cap = min(max(1, int(memory_limit)), 25)
        memories = [
            {"category": m.category, "text": m.text[:150], "source": m.source}
            for m in self.soul.memories[:mem_cap]
        ]
        seen_notes: set[str] = set()
        recent_notes: list[str] = []
        eff_notes_limit = max(0, int(notes_limit))
        if eff_notes_limit > 0:
            for entry in self.soul.get_recent_episodic(limit=80):
                note = (entry.memory_note or "").strip()
                if note and note.lower() not in seen_notes:
                    seen_notes.add(note.lower())
                    recent_notes.append(f"[{entry.plugin_id}/{entry.emotion}] {note[:100]}")
                if len(recent_notes) >= eff_notes_limit:
                    break
        timeline_ctx: dict[str, Any] = {}
        if include_timeline:
            raw_tl = self.soul.timeline.build_pyramid_context(detail="compact")
            if isinstance(raw_tl, dict):
                tl_caps = {"hour": 2, "day": 2, "week": 1, "recalled_past": 2}
                for tk, tval in raw_tl.items():
                    if isinstance(tval, list):
                        sliced = tval[: tl_caps.get(tk, 2)]
                        if sliced:
                            timeline_ctx[tk] = sliced
                    elif tval:
                        timeline_ctx[tk] = tval
        return {
            "available": True,
            "days_alive": ident.days_alive,
            "total_thoughts": ident.total_thoughts,
            "personality_summary": ident.personality_summary,
            "vitals": self.soul.get_vitals_snapshot(),
            "vital_cues": self.soul.get_vital_cues(),
            "traits": self.soul.get_traits_snapshot(),
            "custom_stats": {
                k: cs.model_dump() for k, cs in ident.custom_stats.items()
            },
            "vitals_telemetry": compute_vitals_telemetry(
                self.soul, day_key or date.today().isoformat()
            ),
            **(
                {"active_evolved_rules": [r.model_dump() for r in self.soul.list_evolved_rules()]}
                if include_active_rules
                else {}
            ),
            "core_memories": memories,
            "recent_memory_notes": recent_notes,
            **({"memory_timeline": timeline_ctx} if timeline_ctx else {}),
            "autonomous_soul_health": self.soul.get_autonomous_health_summary(),
        }

    def _signal_cutoff_utc(self, now_local: datetime) -> datetime:
        """Return UTC cutoff for plugin evolution signals (since latest LLM proposal, bounded to 36–48h)."""
        now_utc = (
            now_local.astimezone(timezone.utc)
            if now_local.tzinfo is not None
            else now_local.replace(tzinfo=timezone.utc)
        )
        floor_48h = now_utc - timedelta(hours=48)
        default_36h = now_utc - timedelta(hours=36)
        latest_llm_dt: datetime | None = None
        for prop in self._proposals:
            if not prop.used_llm or not prop.created_at:
                continue
            try:
                dt = datetime.fromisoformat(str(prop.created_at).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                else:
                    dt = dt.astimezone(timezone.utc)
            except ValueError:
                continue
            if latest_llm_dt is None or dt > latest_llm_dt:
                latest_llm_dt = dt
        if latest_llm_dt is None:
            return default_36h
        return min(now_utc, max(floor_48h, latest_llm_dt))

    def _collect_plugin_signals(
        self, limit: int = 10, *, since: datetime | None = None
    ) -> list[dict[str, Any]]:
        if self._signal_provider is None:
            return []
        try:
            if since is not None:
                try:
                    raw_signals = list(self._signal_provider(limit, since=since) or [])
                except TypeError:
                    raw_signals = list(self._signal_provider(limit) or [])
            else:
                raw_signals = list(self._signal_provider(limit) or [])
        except Exception as exc:
            logger.debug("Plugin evolution signal collection failed: %s", exc)
            return []
        if since is None:
            return raw_signals[:limit]
        since_utc = (
            since.astimezone(timezone.utc)
            if since.tzinfo is not None
            else since.replace(tzinfo=timezone.utc)
        )
        filtered: list[dict[str, Any]] = []
        for sig in raw_signals:
            if isinstance(sig, dict) and sig.get("timestamp"):
                try:
                    ts = datetime.fromisoformat(str(sig["timestamp"]).replace("Z", "+00:00"))
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=timezone.utc)
                    else:
                        ts = ts.astimezone(timezone.utc)
                    if ts < since_utc:
                        continue
                except ValueError:
                    pass
            filtered.append(sig)
            if len(filtered) >= limit:
                break
        return filtered

    async def generate_proposal(
        self,
        *,
        installed_plugins: list[dict[str, Any]],
        now_local: datetime,
    ) -> EvolutionProposal:
        """Generate ONE experience-driven evolution proposal from Soul memories, transitions, metrics & 2x2 sheet."""
        day_key = now_local.date().isoformat()
        evo_budget = (
            self.model_router.get_pool_budget("evolution")
            if self.model_router is not None
            else DEFAULT_POOL_BUDGETS["evolution"]
        )
        self.evaluate_applied_impacts()
        entries = self.behavior_log.get_recent_entries(limit=200)
        metrics = compute_daily_metrics(entries, day_key, installed_plugins=installed_plugins)
        sheet_png, snap_count = self.sampler.build_contact_sheet_png(day_key)

        plugin_summary_full: list[Any] = []
        plugin_summary_compact: list[str] = []
        for p in installed_plugins:
            if not p.get("enabled", True):
                continue
            sprites_map = p.get("sprites", {})
            em_str = ",".join(sprites_map.keys())
            tweak_keys = [
                str(f["key"])
                for f in (p.get("settings_schema") or [])
                if isinstance(f, dict) and f.get("type") in {"number", "boolean"} and f.get("key")
            ]
            entry_str = f"{p['id']}(p={p['priority']}):{em_str}"
            compact_entry = f"{p['id']}(p={p['priority']}):{len(sprites_map)}"
            if tweak_keys:
                entry_str += f"|keys={','.join(tweak_keys)}"
                compact_entry += f"|keys={','.join(tweak_keys)}"
            plugin_summary_compact.append(compact_entry)
            has_sched = any(
                f.get("type") in {"date_events", "calendar_events"}
                for f in (p.get("settings_schema") or [])
            ) and (p.get("settings") or {}).get("events")
            if has_sched:
                ev_rows = [
                    {
                        "date": ev.get("date"),
                        "time": ev.get("time"),
                        "description": ev.get("description"),
                        "emotion": ev.get("emotion"),
                        "fit_quality": ev.get("fit_quality"),
                    }
                    for ev in (p.get("settings") or {}).get("events", [])
                    if isinstance(ev, dict)
                ][:4]
                plugin_summary_full.append({"plugin": entry_str, "scheduled_events": ev_rows})
            else:
                plugin_summary_full.append(entry_str)
        past_proposals_brief = [
            {"title": p.title, "category": p.category, "tier": p.tier, "status": p.status}
            for p in self._proposals[:6]
        ]
        rejected_or_rolled_back = [
            {
                "title": p.title,
                "category": p.category,
                "status": p.status,
                "reason": p.dismissed_reason or "owner declined",
            }
            for p in self._proposals
            if p.status in {"dismissed", "rolled_back"}
        ][:4]
        past_impacts = [
            {"title": p.title, "category": p.category, "tier": p.tier, **p.impact_report}
            for p in self._proposals
            if p.impact_report is not None
        ][:3]
        active_wishes = self.list_wishes(status="active")
        wish_ids = [w.id for w in active_wishes]
        signal_since = self._signal_cutoff_utc(now_local)
        plugin_signals = self._collect_plugin_signals(limit=6, since=signal_since)
        active_rules_brief = (
            [
                {
                    "id": r.id,
                    "plugin": r.plugin_id or "*",
                    "time": r.time_block or "*",
                    "directive": r.directive[:110],
                }
                for r in self.soul.list_evolved_rules()
            ]
            if self.soul is not None and hasattr(self.soul, "list_evolved_rules")
            else []
        )
        active_rules_block = (
            "Active Evolved Dialogue Rules (DO NOT duplicate these themes; use auto_patch.remove_rule_ids to prune stale/expired/duplicate rules):\n"
            + json.dumps(active_rules_brief, ensure_ascii=True, separators=(",", ":"))
            + "\n\n"
            if active_rules_brief
            else ""
        )
        wishes_block = (
            "Owner Steering Wishes (HIGH PRIORITY — address cleanly in this proposal):\n"
            + json.dumps([{"id": w.id, "text": w.text} for w in active_wishes], ensure_ascii=True, separators=(",", ":"))
            + "\n\n"
            if active_wishes
            else ""
        )
        rejected_block = (
            "Owner Dismissals & Rollbacks (DO NOT REPEAT these ideas or categories unnecessarily):\n"
            + json.dumps(rejected_or_rolled_back, ensure_ascii=True, separators=(",", ":"))
            + "\n\n"
            if rejected_or_rolled_back
            else ""
        )
        impacts_block = (
            "Past Evolution Impact Outcomes (24-48h before/after measurements):\n"
            + json.dumps(past_impacts, ensure_ascii=True, separators=(",", ":"))
            + "\n\n"
            if past_impacts
            else ""
        )

        def _compose_evo_prompt(
            *,
            memory_limit: int,
            recent_log_limit: int,
            signals_limit: int,
            past_limit: int,
            compact_plugins: bool,
            include_timeline: bool,
            notes_limit: int = 8,
        ) -> str:
            recent_log_slice = self.behavior_log.format_recent_for_llm(limit=recent_log_limit)
            soul_snap = self._build_soul_experience_snapshot(
                day_key=day_key,
                memory_limit=memory_limit,
                notes_limit=notes_limit,
                include_timeline=include_timeline,
                include_active_rules=not compact_plugins,
            )
            sig_slice = plugin_signals[:signals_limit]
            sig_block = (
                f"Fresh Plugin & User Feedback Signals since last evolution (do NOT repeat already-evolved rules):\n"
                f"{json.dumps(sig_slice, ensure_ascii=True, separators=(',', ':'))}\n\n"
                if sig_slice
                else ""
            )
            plugins_out = plugin_summary_compact if compact_plugins else plugin_summary_full
            past_slice = past_proposals_brief[:past_limit]
            return (
                f"Date: {day_key} ({now_local.strftime('%A %H:%M')})\n\n"
                f"{wishes_block}"
                f"{sig_block}"
                f"{active_rules_block}"
                f"ByteSloth Living Soul & Lived Memories:\n{json.dumps(soul_snap, ensure_ascii=True, separators=(',', ':'))}\n\n"
                f"Installed Plugins:\n{json.dumps(plugins_out, ensure_ascii=True, separators=(',', ':'))}\n\n"
                f"Behavior Variability, 7-Day Baseline, Streaks & Transition Metrics:\n{json.dumps(metrics, ensure_ascii=True, separators=(',', ':'))}\n\n"
                f"Recent Behavior Transitions (JSONL summary):\n{recent_log_slice}\n\n"
                f"{impacts_block}"
                f"{rejected_block}"
                f"Previous Proposals (do NOT repeat titles or recent categories):\n{json.dumps(past_slice, ensure_ascii=True, separators=(',', ':'))}\n\n"
                f"Attached image: 2x2 contact sheet of today's actual 250x122 1-bit e-ink display frames "
                f"({snap_count} frame(s) captured).\n"
                f"Propose ONE specific, creative behavioral variability upgrade grounded in Sloth's lived memories, "
                f"transitions, or boredom streaks. Use tier='micro' with auto_patch when a pure data patch suffices, "
                f"or tier='code' with a self-contained prompt for any AI coding agent."
            )

        def _fit_evolution_prompt(max_prompt_tokens: int) -> str:
            candidate = prompt_text
            for mem_lim, log_lim, sig_lim, past_lim, compact_pl, inc_tl, notes_lim in (
                (14, 5, 4, 4, False, True, 6),
                (10, 3, 3, 3, True, False, 4),
                (6, 2, 2, 2, True, False, 2),
            ):
                candidate = _compose_evo_prompt(
                    memory_limit=mem_lim,
                    recent_log_limit=log_lim,
                    signals_limit=sig_lim,
                    past_limit=past_lim,
                    compact_plugins=compact_pl,
                    include_timeline=inc_tl,
                    notes_limit=notes_lim,
                )
                if estimate_input_tokens(candidate) <= max_prompt_tokens:
                    return candidate
            return candidate

        prompt_text = _compose_evo_prompt(
            memory_limit=evo_budget.memory_limit,
            recent_log_limit=min(int(evo_budget.recent_log_limit), 8),
            signals_limit=6,
            past_limit=6,
            compact_plugins=False,
            include_timeline=True,
        )

        used_llm = False
        model_used = ""
        parsed: EvolutionProposalOutput | None = None

        if self.model_router is not None:
            if not self.model_router.has_enabled_providers():
                raise EvolutionUnavailableError(
                    "No enabled LLM providers are configured for Evolution."
                )
            logger.info(
                "Evolution prompt prepared: %d chars (~%d est tokens, %d signals)",
                len(prompt_text),
                (len(prompt_text) + len(EVOLUTION_SYSTEM_PROMPT)) // 4,
                len(plugin_signals),
            )
            res = await self.model_router.generate_structured(
                EvolutionProposalOutput,
                system_instruction=EVOLUTION_SYSTEM_PROMPT,
                user_prompt=prompt_text,
                temperature=0.88,
                max_output_tokens=evo_budget.max_output_tokens,
                image_bytes=sheet_png,
                image_mime="image/png",
                pool="evolution",
                prompt_builder=_fit_evolution_prompt,
            )
            if res is not None:
                parsed = res.parsed
                used_llm = True
                model_used = f"{res.provider_name} [{res.model}]"
            else:
                detail = (
                    self.model_router.get_last_pool_error("evolution")
                    if hasattr(self.model_router, "get_last_pool_error")
                    else None
                )
                msg = detail or "All configured LLM providers failed or timed out for pool 'evolution'."
                logger.warning("Evolution proposal aborted (no local fallback): %s", msg)
                raise EvolutionUnavailableError(msg)
        else:
            api_key = self.settings.gemini_api_key.strip()
            if not api_key:
                raise EvolutionUnavailableError(
                    "No LLM provider or Gemini API key configured for Evolution."
                )
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(api_key=api_key)
                contents: list[Any] = [prompt_text]
                if sheet_png is not None:
                    contents.append(
                        types.Part.from_bytes(data=sheet_png, mime_type="image/png")
                    )

                response = await asyncio.to_thread(
                    client.models.generate_content,
                    model=self.settings.gemini_model,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=EVOLUTION_SYSTEM_PROMPT,
                        response_mime_type="application/json",
                        response_schema=EvolutionProposalOutput,
                        temperature=0.88,
                        max_output_tokens=800,
                    ),
                )
                parsed = getattr(response, "parsed", None)
                if parsed is None and response.text:
                    parsed = EvolutionProposalOutput.model_validate_json(response.text.strip())
                if parsed is not None:
                    used_llm = True
                    model_used = self.settings.gemini_model
            except Exception as exc:
                logger.warning("Evolution proposal Gemini call failed (no local fallback): %s", exc)
                raise EvolutionUnavailableError(
                    f"Evolution LLM call failed ({type(exc).__name__}): {exc}"
                ) from exc

        if parsed is None:
            raise EvolutionUnavailableError("Evolution LLM returned an empty proposal.")

        tier = parsed.tier
        auto_patch = parsed.auto_patch if tier == "micro" else None
        if tier == "micro" and auto_patch is not None:
            auto_patch, dropped_items = sanitize_auto_patch_against_plugins(
                auto_patch, installed_plugins
            )
            for note in dropped_items:
                logger.warning("Evolution auto_patch sanitized (%s): %s", parsed.title, note)
        if tier == "micro" and (auto_patch is None or not auto_patch.has_changes()):
            tier = "code"
            auto_patch = None

        seq = sum(1 for p in self._proposals if p.date_key == day_key) + 1
        prop_id = f"{day_key}_{seq:02d}"
        proposal = EvolutionProposal(
            id=prop_id,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            date_key=day_key,
            tier=tier,
            category=parsed.category,
            target_scope=parsed.target_scope,
            title=parsed.title,
            inspired_by=parsed.inspired_by,
            observations=parsed.observations,
            expected_impact=parsed.expected_impact,
            auto_patch=auto_patch,
            agy_prompt=parsed.agy_prompt,
            status="pending",
            used_llm=used_llm,
            model=model_used,
            snapshot_count=snap_count,
            metrics=metrics,
            prompt_file=f"data/proposals/{prop_id}.md",
            wish_ids=wish_ids,
        )
        self._write_prompt_markdown(proposal)
        self._proposals.insert(0, proposal)
        self._proposals = self._proposals[:50]
        self._save_all()
        self._consume_wishes(wish_ids, prop_id)
        return proposal

    def register_custom_proposal(
        self,
        output: EvolutionProposalOutput,
        *,
        now_local: datetime,
        used_llm: bool,
        model: str,
        metrics: dict[str, Any] | None = None,
    ) -> EvolutionProposal:
        """Persist an AI-triggered proposal (e.g., from adding a new event in Admin Dashboard)."""
        day_key = now_local.date().isoformat()
        seq = sum(1 for p in self._proposals if p.date_key == day_key) + 1
        prop_id = f"{day_key}_{seq:02d}"
        tier = output.tier
        auto_patch = output.auto_patch if tier == "micro" else None
        proposal = EvolutionProposal(
            id=prop_id,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            date_key=day_key,
            tier=tier,
            category=output.category,
            target_scope=output.target_scope,
            title=output.title,
            inspired_by=output.inspired_by,
            observations=output.observations,
            expected_impact=output.expected_impact,
            auto_patch=auto_patch,
            agy_prompt=output.agy_prompt,
            status="pending",
            used_llm=used_llm,
            model=model,
            snapshot_count=0,
            metrics=metrics or {},
            prompt_file=f"data/proposals/{prop_id}.md",
        )
        self._write_prompt_markdown(proposal)
        self._proposals.insert(0, proposal)
        self._proposals = self._proposals[:50]
        self._save_all()
        return proposal
