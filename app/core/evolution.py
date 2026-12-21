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
from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageDraw
from pydantic import BaseModel, Field

from app.config import Settings
from app.core.brain import BehaviorLogStore
from app.core.model_router import ModelRouter
from app.core.persistence import atomic_write_text
from app.core.soul import SoulEngine
from app.models import HistoryEntry

logger = logging.getLogger(__name__)

EVOLUTION_SYSTEM_PROMPT = """You are the lead character designer and behavioral evolution architect for ByteSloth — an open-source, plugin-driven cyber-sloth e-ink companion (250x122 1-bit Waveshare display, Raspberry Pi Zero 2 W, Python/FastAPI).

Your primary goal: evolve ByteSloth's **behavioral variability** and **living parameter simulation** based on his actual lived experience — his Soul identity, Live Vitals (restfulness, morale, fitness, focus, social, satiety, stress, caffeine_need, cabin_fever), Personality DNA (sarcasm, curiosity, discipline, coziness), any `custom_stats`, distilled core memories, recent episodic memory notes, transition loops (`A -> B`), streaks/boredom signals, underused sprites, and daily screen snapshots.

Rules:
1. Strictly English.
2. Prioritize living character & behavioral variety (`new_behavior`, `new_sprites`, `new_plugin`, `persona_evolution`, `vitals_evolution`, `autonomous_soul`) over generic UI tweaks (`renderer_ui` / `code_improvement`), especially when monotony/streaks, offline fallback repetition, vital imbalances, or rich memories are present. Do NOT repeat the same category as the most recent proposal unless clearly urgent.
3. Also evaluate **Living Vitals & Parameters** (`vitals_telemetry`, `vitals`, `custom_stats`, `saturated_or_flat_stats`, `top_stat_movers`, `unmapped_active_plugins`). Whenever a vital stays pinned/flat, feels unrealistic, an active plugin fires frequently without explicit `stat_deltas`, OR lived memories/habits justify a brand-new parameter (via `SoulEngine.register_custom_stat(...)` or `BUILTIN_STAT_DEFS` in `app/core/soul.py`), propose a concrete `vitals_evolution` upgrade (adding a new parameter, adjusting existing decay/recovery curves or thresholds, or tuning plugin `stat_deltas`)!
4. Also evaluate **On-Device Autonomous Soul** health (`autonomous_soul_health`, `fallback_ratio`, `offline_caption_diversity`, `offline_deck_total`, `plugin_replay_bank_size`). Whenever ByteSloth relied heavily on offline fallback, repeated offline captions, or could gain richer local zero-LLM behavior (better telemetry composition, local mood/sprite transitions, personal memory recall, or offline milestone rules in `app/core/soul.py` / `app/core/brain.py`), propose a concrete `autonomous_soul` upgrade!
5. Ground your proposal explicitly in the provided experience data and list 1-3 concrete triggers in `inspired_by` (e.g., a specific core memory, a repeated transition loop like `fika -> low_battery`, a pinned vital like `fitness` or `stress`, an unmapped active plugin, high offline fallback repetition, or an underused time-of-day window).
6. Choose `target_scope` thoughtfully and enforce **conflict-free isolation**:
   - `"local"`: Personal to this specific Sloth's home, owner, pets, inside jokes, personal custom vital, or private memories (lives ONLY on this device, NEVER conflicts with `git pull` or Plugin Hub updates).
   - `"registry"`: Reusable general-purpose plugin, sprite expansion, vital simulation upgrade, autonomous soul improvement, or behavior useful for any ByteSloth owner (shipped via feature branch + PR to `lomosapience/bytesloth-plugins` or `lomosapience/bytesloth`).
7. Write `agy_prompt` as a crystal-clear, self-contained engineering prompt ready to paste into any AI coding agent (agy, Claude Code, Codex, Cursor, etc.). Follow repository architecture strictly:
   - **When `target_scope == "local"`:** ONLY write into git-ignored, Hub-safe local directories so remote updates can NEVER conflict or overwrite local evolutions:
     - New personal plugins or local overrides of existing plugins -> `./data/local_plugins/<plugin_id>/` (NEVER edit git-tracked `./plugins/`, `app/`, or Hub-managed `./data/plugins/`!).
     - Personal custom 1-bit sprites -> `./data/local_sprites/<pack>/` (auto-indexed into `SpriteRegistry`).
     - Personal custom Soul vitals/traits -> `SoulEngine.register_custom_stat(...)` (persisted in `./data/soul/identity.json`).
   - **When `target_scope == "registry"`:** Target a feature branch + PR in `./plugins/<id>/` (or `lomosapience/bytesloth-plugins`), or targeted zero-RAM upgrades in `app/core/soul.py` / `app/core/brain.py` when `category` is `"autonomous_soul"` or `"vitals_evolution"`.
   - Reference `.agent/skills/slice-character-sprites/SKILL.md` and `.agent/skills/create-bytesloth-plugin/SKILL.md` when touching sprites or plugins.
   - Keep Raspberry Pi Zero 2 W RAM under 150 MB and captions <= 70 plain ASCII chars (no emojis).
"""


class EvolutionProposalOutput(BaseModel):
    """Structured output returned by LLM for an experience-driven ByteSloth evolution proposal."""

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
    agy_prompt: str = Field(
        description="Complete, self-contained English prompt ready to paste into any AI coding agent."
    )


class EvolutionProposal(EvolutionProposalOutput):
    """Persisted evolution proposal with lifecycle status and metadata."""

    id: str
    created_at: str
    date_key: str
    status: Literal["pending", "applied", "dismissed"] = "pending"
    used_llm: bool = False
    model: str = ""
    snapshot_count: int = 0
    metrics: dict[str, Any] = Field(default_factory=dict)
    prompt_file: str = ""


class SnapshotSampler:
    """Captures up to 4 diverse 250x122 1-bit screen snapshots per day & stitches a 2x2 sheet."""

    def __init__(self, snapshots_dir: Path, max_per_day: int = 4, keep_days: int = 7) -> None:
        self.snapshots_dir = snapshots_dir
        self.max_per_day = max_per_day
        self.keep_days = keep_days
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self._seen_keys_today: dict[str, set[str]] = {}

    def _day_dir(self, day_key: str) -> Path:
        d = self.snapshots_dir / day_key
        d.mkdir(parents=True, exist_ok=True)
        return d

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
    ) -> Path | None:
        """Save up to `max_per_day` distinct plugin/emotion screen snapshots per day."""
        day_key = now_local.date().isoformat()
        day_dir = self._day_dir(day_key)
        existing = sorted(day_dir.glob("*.png"))
        if len(existing) >= self.max_per_day:
            return None

        seen = self._seen_keys_today.setdefault(day_key, set())
        state_key = f"{plugin_id}/{emotion}"
        # Prefer diverse states; allow same state only if zero snapshots captured yet today
        if existing and state_key in seen:
            return None

        fname = f"{now_local.strftime('%H%M%S')}_{plugin_id}_{emotion}.png"
        out_path = day_dir / fname
        out_path.write_bytes(png_bytes)
        seen.add(state_key)
        self.prune_old_days(now_local.date())
        return out_path

    def list_day_snapshots(self, day_key: str) -> list[Path]:
        d = self.snapshots_dir / day_key
        if not d.exists():
            return []
        return sorted(d.glob("*.png"))[: self.max_per_day]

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


def _hour_to_block(hour: int) -> str:
    if 6 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 22:
        return "evening"
    return "night"


def compute_daily_metrics(
    entries: list[HistoryEntry],
    day_key: str,
    installed_plugins: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute pure-Python behavior telemetry, monotony/streaks, and transition patterns (zero tokens)."""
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
    boredom_score = 0
    if total >= 3:
        boredom_score = min(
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
        self.sampler = SnapshotSampler(settings.data_path / "snapshots")
        self.proposals_dir.mkdir(parents=True, exist_ok=True)
        self._proposals: list[EvolutionProposal] = self._load()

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

    def update_status(
        self, proposal_id: str, status: Literal["pending", "applied", "dismissed"]
    ) -> EvolutionProposal:
        for p in self._proposals:
            if p.id == proposal_id:
                p.status = status
                self._save_all()
                return p
        raise KeyError(f"Unknown proposal: {proposal_id!r}")

    def _write_prompt_markdown(self, proposal: EvolutionProposal) -> Path:
        md_path = self.proposals_dir / f"{proposal.id}.md"
        obs_md = "\n".join(f"- {o}" for o in proposal.observations)
        inspired_md = (
            "\n".join(f"- {s}" for s in proposal.inspired_by)
            if proposal.inspired_by
            else "- Daily behavior & screen review"
        )
        md = (
            f"# ByteSloth Evolution Proposal: {proposal.title}\n\n"
            f"- **ID:** `{proposal.id}`\n"
            f"- **Category:** `{proposal.category}`\n"
            f"- **Target Scope:** `{proposal.target_scope}`\n"
            f"- **Created:** `{proposal.created_at}`\n"
            f"- **Model:** `{proposal.model}`\n\n"
            f"## Inspired By (Lived Experience)\n{inspired_md}\n\n"
            f"## Observations\n{obs_md}\n\n"
            f"## Expected Impact\n{proposal.expected_impact}\n\n"
            f"## Ready-to-Run AI Agent Prompt\n\n"
            f"```text\n{proposal.agy_prompt}\n```\n"
        )
        atomic_write_text(md_path, md)
        return md_path

    def _build_soul_experience_snapshot(self, day_key: str = "") -> dict[str, Any]:
        """Extract compact Soul identity, live vitals telemetry, core memories, and episodic notes for Evolution."""
        if self.soul is None:
            return {"available": False, "core_memories": [], "recent_memory_notes": []}
        ident = self.soul.identity
        memories = [
            {"category": m.category, "text": m.text, "source": m.source}
            for m in self.soul.memories[:15]
        ]
        seen_notes: set[str] = set()
        recent_notes: list[str] = []
        for entry in self.soul.get_recent_episodic(limit=40):
            note = (entry.memory_note or "").strip()
            if note and note.lower() not in seen_notes:
                seen_notes.add(note.lower())
                recent_notes.append(f"[{entry.plugin_id}/{entry.emotion}] {note}")
            if len(recent_notes) >= 12:
                break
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
            "core_memories": memories,
            "recent_memory_notes": recent_notes,
            "autonomous_soul_health": self.soul.get_autonomous_health_summary(),
            "router_pools": (
                self.model_router.get_pool_router_status().get("pools")
                if self.model_router is not None and self.model_router.get_pool_router_status() is not None
                else {}
            ),
        }

    def _fallback_proposal(
        self,
        day_key: str,
        metrics: dict[str, Any],
        snap_count: int,
        reason: str,
        soul_snapshot: dict[str, Any] | None = None,
    ) -> EvolutionProposalOutput:
        top_plugin = metrics.get("dominant_plugin") or next(iter(metrics.get("top_plugins", {})), "core_hoodie")
        dom_pct = metrics.get("dominant_plugin_pct", 0)
        streak_em = metrics.get("longest_same_emotion") or f"{top_plugin}/idle"
        streak_len = metrics.get("longest_same_emotion_streak", 0)
        inspired: list[str] = []
        if dom_pct >= 45:
            inspired.append(f"Dominance: `{top_plugin}` took {dom_pct}% of transitions today")
        if streak_len >= 2:
            inspired.append(f"Streak: `{streak_em}` repeated {streak_len}x in a row")
        memories = (soul_snapshot or {}).get("core_memories") or []
        if memories:
            inspired.append(f"Memory: {memories[0]['text']}")
        plugin_signals = self._collect_plugin_signals(limit=4)
        for sig in plugin_signals:
            fb = sig.get("feedback_signal") or sig.get("user_message") or sig.get("summary")
            if fb:
                prefix = str(sig.get("signal_label") or "Direct Chat")
                inspired.insert(0, f"{prefix}: {str(fb)[:110]}")
                break
        if not inspired:
            inspired.append(f"Daily review on {day_key} ({metrics.get('total_transitions', 0)} transitions)")

        fallback_ratio = float(metrics.get("fallback_ratio", 0.0) or 0.0)
        offline_decisions = int(metrics.get("offline_fallback_decisions", 0) or 0)
        offline_div = float(metrics.get("offline_caption_diversity", 1.0) or 1.0)
        if offline_decisions >= 4 and fallback_ratio >= 0.5 and offline_div < 0.7:
            inspired.insert(
                0,
                f"Autonomous Soul handled {int(round(fallback_ratio * 100))}% of cycles with {int(round(offline_div * 100))}% offline caption diversity",
            )
            return EvolutionProposalOutput(
                category="autonomous_soul",
                target_scope="registry",
                title="Enrich On-Device Autonomous Soul offline variety & memory recall",
                inspired_by=inspired[:3],
                observations=[
                    f"On-Device Autonomous Soul handled {offline_decisions}/{metrics.get('total_transitions', 0)} non-sleep cycles on {day_key}.",
                    f"Offline caption diversity dropped to {offline_div:.2f} (boredom score {metrics.get('boredom_score', 0)}/100).",
                    f"Generated locally ({reason}) without burning external tokens.",
                ],
                expected_impact="Makes ByteSloth feel far more alive and context-aware during LLM outages or local-only runs without extra RAM.",
                agy_prompt=(
                    "Upgrade ByteSloth's On-Device Autonomous Soul in `app/core/soul.py` and `app/core/brain.py`:\n"
                    f"1. Add fresh local telemetry-aware caption templates around `{top_plugin}` and recent core memories.\n"
                    "2. Expand `choose_offline_emotion()` and `compose_offline_caption()` so repeated offline cycles rotate naturally across moods.\n"
                    "3. Keep all captions <= 70 plain ASCII chars (no emojis) and Pi Zero 2 W RAM under 150 MB.\n"
                    "4. Verify with `pytest`."
                ),
            )

        vtel = (soul_snapshot or {}).get("vitals_telemetry") or {}
        flat_stats = list(vtel.get("saturated_or_flat_stats") or [])
        unmapped = list(vtel.get("unmapped_active_plugins") or [])
        if flat_stats or unmapped:
            vital_trigger = (
                f"Unmapped active plugins without stat_deltas: {', '.join(unmapped[:3])}"
                if unmapped
                else f"Vital imbalance detected: {', '.join(flat_stats[:2])}"
            )
            inspired.insert(0, vital_trigger)
            return EvolutionProposalOutput(
                category="vitals_evolution",
                target_scope="registry",
                title="Rebalance ByteSloth living vitals and action stat deltas",
                inspired_by=inspired[:3],
                observations=[
                    vital_trigger,
                    f"Analyzed {vtel.get('episodes_analyzed', 0)} recent soul episodes on {day_key}.",
                    f"Generated locally ({reason}) without burning external tokens.",
                ],
                expected_impact="Keeps Sloth's restfulness, fitness, mood, stress, and custom vitals responsive to daily actions instead of stalling.",
                agy_prompt=(
                    "Evolve ByteSloth's living vital parameters in `app/core/soul.py` and active plugins:\n"
                    f"1. Address observed vital telemetry: {vital_trigger}.\n"
                    "2. Tune `apply_action_effects()` decay/recovery rates or add explicit `stat_deltas` to unmapped plugins.\n"
                    "3. Optionally register a fitting new custom stat via `SoulEngine.register_custom_stat(...)` if memories support it.\n"
                    "4. Keep Pi Zero 2 W RAM under 150 MB and verify with `pytest`."
                ),
            )

        return EvolutionProposalOutput(
            category="new_behavior",
            target_scope="registry",
            title=f"Add fresh mood variability around {top_plugin}",
            inspired_by=inspired[:3],
            observations=[
                f"Recorded {metrics.get('total_transitions', 0)} transitions on {day_key} (boredom score {metrics.get('boredom_score', 0)}/100).",
                f"Most frequent plugin was `{top_plugin}` ({dom_pct}% share; {snap_count} screen snapshot(s) captured).",
                f"Generated locally ({reason}) without burning external tokens.",
            ],
            expected_impact="Breaks up repeated moods with fresh follow-up habits and visual poses so ByteSloth stays lively across long days.",
            agy_prompt=(
                f"Follow `.agent/skills/create-bytesloth-plugin/SKILL.md` and "
                f"`.agent/skills/slice-character-sprites/SKILL.md` to add behavioral variability around `{top_plugin}`:\n"
                f"1. Add 2 new contrasting follow-up moods or a cooldown/rotation rule in `plugins/{top_plugin}/provider.py`.\n"
                f"2. Generate 4-frame `100x102` 1-bit animated sprites via `scripts/slice_sprites.py` + `scripts/generate_anim_frames.py`.\n"
                f"3. Refine `persona_hint` so captions stay <= 70 plain ASCII chars with fresh variety.\n"
                f"4. Verify with `pytest` and inspect `_preview_grid.png`."
            ),
        )

    def _collect_plugin_signals(self, limit: int = 10) -> list[dict[str, Any]]:
        if self._signal_provider is None:
            return []
        try:
            return list(self._signal_provider(limit) or [])[:limit]
        except Exception as exc:
            logger.debug("Plugin evolution signal collection failed: %s", exc)
            return []

    async def generate_proposal(
        self,
        *,
        installed_plugins: list[dict[str, Any]],
        now_local: datetime,
    ) -> EvolutionProposal:
        """Generate ONE experience-driven evolution proposal from Soul memories, transitions, metrics & 2x2 sheet."""
        day_key = now_local.date().isoformat()
        entries = self.behavior_log.get_recent_entries(limit=200)
        metrics = compute_daily_metrics(entries, day_key, installed_plugins=installed_plugins)
        sheet_png, snap_count = self.sampler.build_contact_sheet_png(day_key)
        recent_log = self.behavior_log.format_recent_for_llm(limit=18)
        soul_snapshot = self._build_soul_experience_snapshot(day_key=day_key)

        plugin_summary = [
            {
                "id": p["id"],
                "priority": p["priority"],
                "enabled": p["enabled"],
                "emotions": list(p.get("sprites", {}).keys()),
                **(
                    {
                        "scheduled_events": [
                            {
                                "date": ev.get("date"),
                                "time": ev.get("time"),
                                "description": ev.get("description"),
                                "emotion": ev.get("emotion"),
                                "fit_quality": ev.get("fit_quality"),
                            }
                            for ev in (p.get("settings") or {}).get("events", [])
                            if isinstance(ev, dict)
                        ][:10]
                    }
                    if any(
                        f.get("type") in {"date_events", "calendar_events"}
                        for f in (p.get("settings_schema") or [])
                    )
                    and (p.get("settings") or {}).get("events")
                    else {}
                ),
            }
            for p in installed_plugins
        ]
        past_proposals_brief = [
            {"title": p.title, "category": p.category, "status": p.status}
            for p in self._proposals[:8]
        ]
        plugin_signals = self._collect_plugin_signals(limit=10)
        signals_block = (
            f"Interactive Plugin & User Feedback Signals (HIGH PRIORITY — honor owner requests):\n"
            f"{json.dumps(plugin_signals, ensure_ascii=True, indent=2)}\n\n"
            if plugin_signals
            else ""
        )

        prompt_text = (
            f"Date: {day_key} ({now_local.strftime('%A %H:%M')})\n\n"
            f"ByteSloth Living Soul & Lived Memories:\n{json.dumps(soul_snapshot, ensure_ascii=True, indent=2)}\n\n"
            f"{signals_block}"
            f"Installed Plugins:\n{json.dumps(plugin_summary, ensure_ascii=True)}\n\n"
            f"Behavior Variability, Streaks & Transition Metrics:\n{json.dumps(metrics, ensure_ascii=True, indent=2)}\n\n"
            f"Recent Behavior Transitions (JSONL summary):\n{recent_log}\n\n"
            f"Previous Proposals (do NOT repeat titles or recent categories):\n{json.dumps(past_proposals_brief, ensure_ascii=True)}\n\n"
            f"Attached image: 2x2 contact sheet of today's actual 250x122 1-bit e-ink display frames "
            f"({snap_count} frame(s) captured).\n"
            f"Propose ONE specific, creative behavioral variability upgrade grounded in Sloth's lived memories, "
            f"transitions, or boredom streaks, formatted as a self-contained prompt for any AI coding agent."
        )

        used_llm = False
        model_used = "autonomous-soul"
        parsed: EvolutionProposalOutput | None = None

        if self.model_router is not None and self.model_router.has_enabled_providers():
            evo_budget = self.model_router.get_pool_budget("evolution")
            res = await self.model_router.generate_structured(
                EvolutionProposalOutput,
                system_instruction=EVOLUTION_SYSTEM_PROMPT,
                user_prompt=prompt_text,
                temperature=0.88,
                max_output_tokens=evo_budget.max_output_tokens,
                image_bytes=sheet_png,
                image_mime="image/png",
                pool="evolution",
            )
            if res is not None:
                parsed = res.parsed
                used_llm = True
                model_used = f"{res.provider_name} [{res.model}]"
            else:
                parsed = self._fallback_proposal(
                    day_key, metrics, snap_count, "all providers offline", soul_snapshot
                )
                model_used = "autonomous-soul"
        else:
            api_key = self.settings.gemini_api_key.strip()
            if api_key:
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
                    logger.warning("Evolution proposal Gemini call failed: %s", exc)
                    parsed = self._fallback_proposal(
                        day_key, metrics, snap_count, type(exc).__name__, soul_snapshot
                    )
                    model_used = "fallback-on-error"

        if parsed is None:
            parsed = self._fallback_proposal(
                day_key, metrics, snap_count, "no LLM provider", soul_snapshot
            )

        seq = sum(1 for p in self._proposals if p.date_key == day_key) + 1
        prop_id = f"{day_key}_{seq:02d}"
        proposal = EvolutionProposal(
            id=prop_id,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            date_key=day_key,
            category=parsed.category,
            target_scope=parsed.target_scope,
            title=parsed.title,
            inspired_by=parsed.inspired_by,
            observations=parsed.observations,
            expected_impact=parsed.expected_impact,
            agy_prompt=parsed.agy_prompt,
            status="pending",
            used_llm=used_llm,
            model=model_used,
            snapshot_count=snap_count,
            metrics=metrics,
            prompt_file=f"data/proposals/{prop_id}.md",
        )
        self._write_prompt_markdown(proposal)
        self._proposals.insert(0, proposal)
        self._proposals = self._proposals[:50]
        self._save_all()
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
        proposal = EvolutionProposal(
            id=prop_id,
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            date_key=day_key,
            category=output.category,
            target_scope=output.target_scope,
            title=output.title,
            inspired_by=output.inspired_by,
            observations=output.observations,
            expected_impact=output.expected_impact,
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
