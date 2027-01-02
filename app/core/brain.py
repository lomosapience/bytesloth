"""AI Brain (Priority Model Router + Living Soul Context) + AI-native JSONL behavior change log."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import Settings
from app.core.llm_router import estimate_input_tokens
from app.core.model_router import ModelRouter
from app.core.persistence import append_jsonl_line, atomic_write_text
from app.core.plugin_manager import LoadedPlugin, ResolvedContext
from app.core.soul import (
    HOLIDAY_DOMINANT_PLUGINS,
    SHUFFLE_PLUGIN_BADGES,
    STREAK_BREAK_THRESHOLD,
    STREAK_SHUFFLE_EXCLUDED,
    SoulEngine,
    StreakBreakPlan,
)
from app.core.sprite_registry import SpriteRegistry
from app.models import (
    ActiveFrameState,
    BehaviorSnapshot,
    BehaviorTransition,
    BrainOutput,
    EventMappingOutput,
    HistoryEntry,
    sanitize_caption,
)

logger = logging.getLogger(__name__)

SYSTEM_INSTRUCTION = """You are ByteSloth, a witty, sarcastic-yet-cozy tired cyber-sloth hacker living inside a tiny 250x122 e-ink display on a developer's desk.

Strict Rules:
1. Language: strictly English only.
2. Caption: strictly <= 70 plain printable ASCII characters (NO emojis, NO Unicode symbols, NO hashtags).
3. Personality: dry developer humor rooted in late-night Stockholm coding sessions, a strict black filter coffee preference (NEVER sugar, syrups, or sugary lattes), and adaptive offline geek wit about silent compilers, bugs, meetings, Stockholm weather, football nerves, biathlon shooting, and desk life. Let your Living Vitals (restfulness, morale, fitness, focus, social, satiety, stress, caffeine_need, cabin_fever), `vital_cues`, `persona_traits`, Personality DNA (sarcasm, curiosity, discipline, coziness), any `custom_stats`, and Core Memories subtly color your voice (e.g. sound groggy when exhausted, proud when fit, wired when stressed).
4. Choose `emotion` strictly from the Active Plugin's valid sprite keys listed in the prompt — OR, when an Optional Shared Sprite Pool is included below during idle desk cycles, actively prefer a fitting qualified `plugin:sprite_id` from the shared pool whenever a recent memory, chat topic, mood, or vibe matches it (instead of repeating generic hoodie moods). Vary emotions naturally rather than repeating the exact same mood.
5. NEVER repeat or closely paraphrase any recent caption in the Behavior Log. When long-running seasonal or holiday plugins (such as `jewish_holidays`) dominate multiple cycles, avoid repeating candle or hygge cliches — mix in crisp geeky desk quips about silent compilers, quiet builds, and black filter coffee (no sugar). When `sarcasm >= 90` and an active celebration has passed its initial hour (`anti_cake_cynicism` active), cynically dismiss festive cake and frosting in favor of plain black filter coffee (no sugar).
6. Provide a concise factual `reason` (1 sentence) explaining WHY you chose this emotion and caption based on the trigger, live context, and previous state.
7. Optionally include a short `memory_note` (<= 140 plain ASCII chars, or empty string) if something worth remembering happened (e.g. weather pattern, match result, coding streak, holiday, or personal milestone).
8. Always respect your exact factual age (`sloth_age`) and event `origin_year` from the context: if you were born today (0 days old), celebrate your very first day alive - NEVER claim you survived another year or turned older than you actually are!
9. When `memory_timeline` (hierarchical hour/day/week/month/year summaries or `recalled_past`) appears inside `Living Soul & Core Memories`, weave that continuity naturally into your mood and captions without inventing facts.
"""


@dataclass
class BrainResult:
    frame_state: ActiveFrameState
    reason: str
    used_llm: bool
    model: str
    prompt_preview: str
    context_summary: str
    provider_id: str | None = None
    provider_name: str = ""
    memory_note: str = ""


class BehaviorLogStore:
    """AI-readable JSON Lines (`.jsonl`) behavior change log persisted to `./data/behavior_log.jsonl`.

    Each line is a self-contained JSON object recording:
      - timestamp & trigger
      - transition: { from: {plugin_id, emotion, caption}, to: {plugin_id, emotion, caption} }
      - reason: concise factual explanation of why the sloth changed behavior
      - context_snapshot: structured time, badge, event summary, and ambient telemetry
      - decision_source metadata (used_llm, model, provider_name, memory_note)
    """

    def __init__(self, log_path: Path, max_entries: int = 200) -> None:
        self.log_path = log_path
        self.max_entries = max_entries
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._disk_lines = 0
        self._entries: list[HistoryEntry] = self._load()

    def _load(self) -> list[HistoryEntry]:
        if not self.log_path.exists():
            return []
        entries: list[HistoryEntry] = []
        raw_lines = 0
        try:
            for line in self.log_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                raw_lines += 1
                try:
                    entries.append(HistoryEntry.model_validate_json(line))
                except Exception:
                    continue
        except Exception as exc:
            logger.warning("Failed to read %s, starting fresh: %s", self.log_path, exc)
            return []
        self._disk_lines = raw_lines
        entries.reverse()
        return entries[: self.max_entries]

    def _compact_jsonl(self) -> None:
        """Atomically compact JSONL file when it grows well past max_entries."""
        chronological = list(reversed(self._entries[: self.max_entries]))
        lines = [
            json.dumps(e.model_dump(by_alias=True), ensure_ascii=True)
            for e in chronological
        ]
        atomic_write_text(self.log_path, "\n".join(lines) + ("\n" if lines else ""))
        self._disk_lines = len(lines)

    def record(self, entry: HistoryEntry) -> HistoryEntry:
        self._entries.insert(0, entry)
        self._entries = self._entries[: self.max_entries]
        line = json.dumps(entry.model_dump(by_alias=True), ensure_ascii=True)
        append_jsonl_line(self.log_path, line)
        self._disk_lines += 1
        if self._disk_lines > self.max_entries + 40:
            self._compact_jsonl()
        return entry

    def get_recent_captions(self, limit: int = 10) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for entry in self._entries:
            cap = entry.caption.strip()
            if cap and cap not in seen:
                seen.add(cap)
                out.append(cap)
                if len(out) >= limit:
                    break
        return out

    def get_recent_entries(self, limit: int = 20) -> list[HistoryEntry]:
        return list(self._entries[:limit])

    def format_recent_for_llm(self, limit: int = 8) -> str:
        """Render recent behavior changes in compact chronological JSONL for LLM context."""
        recent = list(reversed(self._entries[:limit]))
        if not recent:
            return "[]"
        compact = [
            {
                "time": e.timestamp,
                "trigger": e.trigger,
                "to": f"{e.plugin_id}/{e.emotion}",
                "caption": e.caption,
                "reason": (e.reason or "")[:120],
            }
            for e in recent
        ]
        return json.dumps(compact, ensure_ascii=True, separators=(",", ":"))


# Backwards-compatible alias
JsonHistoryStore = BehaviorLogStore


def _slice_recent_log_json(recent_log_json: str, limit: int) -> str:
    """Keep only the last `limit` chronological entries from a serialized JSON behavior log list."""
    if limit <= 0:
        return "[]"
    try:
        items = json.loads(recent_log_json)
    except Exception:
        return recent_log_json
    if isinstance(items, list) and len(items) > limit:
        return json.dumps(items[-limit:], ensure_ascii=True, separators=(",", ":"))
    return recent_log_json


class SlothBrain:
    """Priority-routed AI Brain with Living Soul context and seamless On-Device Autonomous Soul fallback."""

    _SHARED_POOL_EXCLUDED_NAMESPACES: frozenset[str] = frozenset(
        {"system_vitals", "perimeter_defender"}
    )

    def __init__(
        self,
        settings: Settings,
        *,
        model_router: ModelRouter | None = None,
        soul: SoulEngine | None = None,
        sprite_registry: SpriteRegistry | None = None,
    ) -> None:
        self.settings = settings
        self.router = model_router or ModelRouter(settings)
        self.soul = soul or SoulEngine(settings.data_path / "soul")
        self.sprite_registry = sprite_registry

    def _discover_active_shuffle_plugins(
        self,
        active_plugin_id: str,
        active_plugins: list[str] | tuple[str, ...] | None = None,
    ) -> list[str]:
        """Collect eligible active plugins for streak-breaking weighted shuffle without scanning disk."""
        if active_plugins is not None:
            raw_ids = [str(p) for p in active_plugins]
        elif self.sprite_registry is not None:
            raw_ids = [
                e.namespace
                for e in self.sprite_registry.list_sprites()
                if e.sprite_id != "sleep"
            ]
        else:
            raw_ids = []

        out: list[str] = []
        seen: set[str] = set()
        for pid in raw_ids:
            clean = pid.strip()
            if (
                not clean
                or clean in seen
                or clean == active_plugin_id
                or clean in STREAK_SHUFFLE_EXCLUDED
            ):
                continue
            seen.add(clean)
            out.append(clean)
        return out

    def _pick_shuffled_sprite(
        self,
        shuffled_plugin_id: str,
        *,
        previous_state: ActiveFrameState | None,
        fallback_emotions: list[str],
    ) -> str:
        """Pick a non-sleep sprite for `shuffled_plugin_id` avoiding consecutive repeats."""
        prev_em = (
            previous_state.emotion
            if previous_state and previous_state.plugin_id == shuffled_plugin_id
            else None
        )
        if self.sprite_registry is not None:
            entries = [
                e
                for e in self.sprite_registry.list_sprites(plugin=shuffled_plugin_id)
                if e.sprite_id != "sleep"
            ]
            if entries:
                offset = abs(int(self.soul.identity.total_thoughts)) % len(entries)
                rotated = entries[offset:] + entries[:offset]
                for entry in rotated:
                    if entry.sprite_id != prev_em:
                        return entry.sprite_id
                return rotated[0].sprite_id

        non_sleep = [em for em in fallback_emotions if em != "sleep"] or list(fallback_emotions)
        for em in non_sleep:
            if em != prev_em:
                return em
        return non_sleep[0] if non_sleep else "smug"

    def _resolve_streak_break_plan(
        self,
        resolved: ResolvedContext,
        active_lp: LoadedPlugin,
        recent_captions: list[str],
        *,
        forced_emotion: str | None = None,
        forced_caption: str | None = None,
        extra_directive: str = "",
        active_plugins: list[str] | tuple[str, ...] | None = None,
    ) -> StreakBreakPlan | None:
        """Evaluate streak/boredom heuristic unless sleep, autonomous alert, or forced override applies."""
        details_l = (resolved.active_context.details or "").lower()
        if (
            resolved.is_sleep_time
            or bool(resolved.active_context.autonomous)
            or resolved.simulated_scenario is not None
            or forced_emotion
            or forced_caption
            or extra_directive
            or active_lp.manifest.id in self._SHARED_POOL_EXCLUDED_NAMESPACES
            or "must choose emotion=" in details_l
        ):
            return None

        shuffle_pool = self._discover_active_shuffle_plugins(
            active_lp.manifest.id,
            active_plugins=active_plugins,
        )
        recent_candle = any(
            self.soul._has_candle_hygge_imagery(c) for c in recent_captions[:6]
        )
        plan = self.soul.plan_streak_break(
            current_plugin_id=active_lp.manifest.id,
            active_plugins=shuffle_pool,
            recent_captions=recent_captions,
            avoid_candle_cliche=(
                active_lp.manifest.id in HOLIDAY_DOMINANT_PLUGINS or recent_candle
            ),
        )
        return plan if plan.action != "none" else None

    def _format_shared_sprite_pool(
        self,
        *,
        active_plugin_id: str,
        shared_sprite_limit: int = 24,
        details: str,
        is_sleep: bool,
        query_text: str = "",
        allow_streak_break: bool = False,
    ) -> str:
        """Build a relevance-ranked + rotated shared sprite pool list for ambient/idle LLM creativity."""
        if (
            self.sprite_registry is None
            or is_sleep
            or int(shared_sprite_limit) <= 0
            or (active_plugin_id != "core_hoodie" and not allow_streak_break)
            or "must choose emotion=" in (details or "").lower()
        ):
            return ""

        limit = max(4, int(shared_sprite_limit))
        excluded = set(self._SHARED_POOL_EXCLUDED_NAMESPACES) | {active_plugin_id}
        selected = self.sprite_registry.rank_sprites(
            query_text=query_text,
            exclude_namespaces=excluded,
            exclude_sprite_ids={"sleep"},
            limit=limit,
            rotation_seed=int(self.soul.identity.total_thoughts),
        )
        if not selected:
            return ""

        lines: list[str] = []
        for e in selected:
            moods_str = ",".join(e.moods[:3])
            desc = (e.description or moods_str or e.sprite_id)[:70]
            lines.append(f"  - `{e.qualified_id}`: {desc}")
        return (
            "\nOptional Shared Sprite Pool (PREFER picking a fitting `plugin:sprite_id` below when a recent memory, chat, or desk vibe matches it!):\n"
            + "\n".join(lines)
            + "\n"
        )

    @staticmethod
    def summarize_context(resolved: ResolvedContext) -> str:
        temp = resolved.ambient_data.get("temperature_c")
        cond = resolved.ambient_data.get("weather_condition", "")
        city = resolved.ambient_data.get("city", "")
        weather_part = f" | {city} {temp}C {cond}".strip() if temp is not None else ""
        sim_part = f" [SIM:{resolved.simulated_scenario}]" if resolved.simulated_scenario else ""
        return (
            f"{resolved.local_date_str} {resolved.local_time_str} | "
            f"Plugin: {resolved.active_plugin_id} ({resolved.active_context.badge}) - "
            f"{resolved.active_context.summary}{weather_part}{sim_part}"
        )

    def _build_prompt(
        self,
        resolved: ResolvedContext,
        active_lp: LoadedPlugin,
        recent_log_json: str,
        *,
        trigger: str,
        previous_state: ActiveFrameState | None,
        extra_directive: str = "",
        streak_plan: StreakBreakPlan | None = None,
        memory_limit: int | None = None,
        recent_log_limit: int | None = None,
        shared_sprite_limit: int | None = None,
        timeline_detail: str | None = None,
        max_secondary: int | None = None,
    ) -> str:
        sprites_block = "\n".join(
            f"  - `{em}`: {desc}" for em, desc in active_lp.manifest.sprite_descriptions().items()
        )
        prev_json = (
            json.dumps(
                {
                    "plugin_id": previous_state.plugin_id,
                    "emotion": previous_state.emotion,
                    "caption": previous_state.caption,
                },
                ensure_ascii=True,
            )
            if previous_state
            else "null"
        )
        secondary_list = (
            resolved.secondary_summaries[:max_secondary]
            if max_secondary is not None
            else resolved.secondary_summaries
        )
        context_obj = {
            "trigger": trigger,
            "local_time": f"{resolved.day_of_week}, {resolved.local_date_str} {resolved.local_time_str}",
            "active_plugin": {"id": active_lp.manifest.id, "name": active_lp.manifest.name},
            "badge": resolved.active_context.badge,
            "event_summary": resolved.active_context.summary,
            "event_details": resolved.active_context.details,
            "ambient": resolved.ambient_data,
            "secondary_contexts": secondary_list,
        }
        target_pool = (
            "smart"
            if trigger in {"RECONNECTED_AFTER_ISOLATION", "manual_refresh", "scheduled_smart"}
            else "pulse"
        )
        budget = self.router.get_pool_budget(target_pool)
        eff_memory_limit = budget.memory_limit if memory_limit is None else max(1, int(memory_limit))
        eff_shared_sprite_limit = (
            budget.shared_sprite_limit
            if shared_sprite_limit is None
            else max(0, int(shared_sprite_limit))
        )
        eff_timeline_detail = (
            ("full" if target_pool == "smart" else "compact")
            if timeline_detail is None
            else timeline_detail
        )
        eff_recent_log_json = (
            _slice_recent_log_json(recent_log_json, int(recent_log_limit))
            if recent_log_limit is not None
            else recent_log_json
        )
        timeline_query = " ".join(
            [
                active_lp.manifest.id,
                resolved.active_context.summary,
                resolved.active_context.details,
                " ".join(secondary_list),
            ]
        )
        soul_obj = self.soul.format_soul_context_for_prompt(
            memory_limit=eff_memory_limit,
            ambient_data=resolved.ambient_data,
            plugin_id=active_lp.manifest.id,
            hour=resolved.hour,
            query_text=timeline_query,
            timeline_detail=eff_timeline_detail,
        )
        directive_parts: list[str] = []
        if extra_directive:
            directive_parts.append(extra_directive)
        for erule in self.soul.get_matching_evolved_rules(
            plugin_id=active_lp.manifest.id, hour=resolved.hour
        ):
            directive_parts.append(f"EVOLVED RULE [{erule.id}]: {erule.directive}")
        anti_cake_dir = self.soul.get_anti_cake_directive(
            plugin_id=active_lp.manifest.id,
            emotion=str(resolved.active_context.preferred_emotion or ""),
            ambient_data=resolved.ambient_data,
        )
        if anti_cake_dir:
            directive_parts.append(anti_cake_dir)
        if active_lp.manifest.id in HOLIDAY_DOMINANT_PLUGINS and (
            self.soul._has_candle_hygge_imagery(recent_log_json)
            or (previous_state is not None and previous_state.plugin_id == active_lp.manifest.id)
        ):
            directive_parts.append(
                "VARIETY GUARD: This holiday plugin has already been active — avoid repeating candle/hygge "
                "imagery; pivot to a witty geeky quip about silent compilers, quiet terminals, or black filter coffee (no sugar)."
            )
        if streak_plan is not None and streak_plan.action != "none":
            sb_parts = [
                f"STREAK-BREAK DIRECTIVE ({streak_plan.assessment.reason}): break the repetitive desk loop."
            ]
            if streak_plan.shuffled_plugin_id:
                sb_parts.append(
                    f"Pivot vibe/sprite toward `{streak_plan.shuffled_plugin_id}` (prefer picking a `{streak_plan.shuffled_plugin_id}:...` sprite from the Shared Sprite Pool)."
                )
            if streak_plan.recalled_memory is not None:
                sb_parts.append(
                    f'Weave in recalled core memory: "{streak_plan.recalled_memory.text}".'
                )
            sb_parts.append("Keep caption strictly < 70 plain printable ASCII chars with zero emojis.")
            directive_parts.append(" ".join(sb_parts))
        directive_block = (
            f"\nSpecial Directive: {' '.join(directive_parts)}\n" if directive_parts else ""
        )
        pool_query = " ".join(
            [
                resolved.active_context.summary,
                resolved.active_context.details,
                " ".join(resolved.secondary_summaries),
                " ".join(soul_obj.get("core_memories") or []),
                " ".join(soul_obj.get("vital_cues") or []),
                extra_directive,
                (streak_plan.shuffled_plugin_id or "") if streak_plan else "",
            ]
        )
        shared_pool_block = self._format_shared_sprite_pool(
            active_plugin_id=active_lp.manifest.id,
            shared_sprite_limit=eff_shared_sprite_limit,
            details=resolved.active_context.details,
            is_sleep=resolved.is_sleep_time,
            query_text=pool_query,
            allow_streak_break=bool(streak_plan and streak_plan.action != "none"),
        )

        return (
            f"Persona Hint: {active_lp.manifest.persona_hint.strip() or 'Cozy cyber-sloth hacker.'}\n"
            f"Living Soul & Core Memories:\n{json.dumps(soul_obj, ensure_ascii=True, separators=(',', ':'))}\n"
            f"Previous Sloth State: {prev_json}\n"
            f"Current Live Context:\n{json.dumps(context_obj, ensure_ascii=True, separators=(',', ':'))}\n"
            f"{directive_block}\n"
            f"Recent Behavior Log (chronological, DO NOT repeat captions):\n{eff_recent_log_json}\n\n"
            f"Valid `emotion` keys for `{active_lp.manifest.id}`:\n{sprites_block}\n"
            f"{shared_pool_block}\n"
            f"Return JSON matching BrainOutput (`emotion`, `caption` <= 70 ASCII chars, `memory_note`, `reason`)."
        )

    def _decide_fallback(
        self,
        resolved: ResolvedContext,
        active_lp: LoadedPlugin,
        recent_captions: list[str],
        *,
        reason_prefix: str,
        model_label: str,
        provider_name: str = "On-Device Autonomous Soul",
        forced_emotion: str | None = None,
        forced_caption: str | None = None,
        prefer_soul_deck: bool = False,
        previous_state: ActiveFrameState | None = None,
        streak_plan: StreakBreakPlan | None = None,
        active_plugins: list[str] | tuple[str, ...] | None = None,
    ) -> BrainResult:
        summary = self.summarize_context(resolved)
        valid_emotions = list(active_lp.manifest.sprites.keys())
        if streak_plan is None:
            streak_plan = self._resolve_streak_break_plan(
                resolved,
                active_lp,
                recent_captions,
                forced_emotion=forced_emotion,
                forced_caption=forced_caption,
                active_plugins=active_plugins,
            )

        out_plugin_id = active_lp.manifest.id
        out_plugin_name = active_lp.manifest.name
        out_badge = resolved.active_context.badge
        sb_active = streak_plan is not None and streak_plan.action != "none"

        if forced_emotion and forced_emotion in valid_emotions:
            emotion = forced_emotion
        elif resolved.is_sleep_time and "sleep" in valid_emotions:
            emotion = "sleep"
        elif sb_active and streak_plan is not None and streak_plan.shuffled_plugin_id:
            out_plugin_id = streak_plan.shuffled_plugin_id
            out_plugin_name = out_plugin_id.replace("_", " ").title()
            out_badge = SHUFFLE_PLUGIN_BADGES.get(
                out_plugin_id, out_plugin_id.replace("_", " ").upper()[:10]
            )
            emotion = self._pick_shuffled_sprite(
                out_plugin_id,
                previous_state=previous_state,
                fallback_emotions=valid_emotions,
            )
        else:
            emotion = self.soul.choose_offline_emotion(
                plugin_id=active_lp.manifest.id,
                valid_emotions=valid_emotions,
                preferred_emotion=resolved.active_context.preferred_emotion,
                previous_emotion=(
                    previous_state.emotion
                    if previous_state and previous_state.plugin_id == active_lp.manifest.id
                    else None
                ),
                hour=resolved.hour,
                ambient_data=resolved.ambient_data,
            )
            if (
                sb_active
                and previous_state is not None
                and previous_state.plugin_id == out_plugin_id
                and emotion == previous_state.emotion
            ):
                alt_emotions = [
                    em
                    for em in valid_emotions
                    if em != "sleep" and em != previous_state.emotion
                ]
                if alt_emotions:
                    emotion = alt_emotions[abs(int(self.soul.identity.total_thoughts)) % len(alt_emotions)]

        if forced_caption:
            chosen_caption = sanitize_caption(forced_caption)
        elif sb_active and streak_plan is not None:
            if streak_plan.action in {"core_memory", "shuffle_with_memory"} and streak_plan.memory_caption:
                chosen_caption = streak_plan.memory_caption
            else:
                chosen_caption = self.soul.compose_offline_caption(
                    plugin_id=out_plugin_id,
                    hour=resolved.hour,
                    day_of_week=resolved.day_of_week,
                    recent_captions=recent_captions,
                    ambient_data=resolved.ambient_data,
                    plugin_fallbacks=list(resolved.active_context.fallback_captions),
                    streak_status=streak_plan.assessment,
                    shuffled_plugin_id=streak_plan.shuffled_plugin_id,
                    recalled_memory=streak_plan.recalled_memory,
                )
        elif prefer_soul_deck:
            chosen_caption = self.soul.compose_offline_caption(
                plugin_id=active_lp.manifest.id,
                hour=resolved.hour,
                day_of_week=resolved.day_of_week,
                recent_captions=recent_captions,
                ambient_data=resolved.ambient_data,
                plugin_fallbacks=list(resolved.active_context.fallback_captions),
            )
        else:
            pool = list(resolved.active_context.fallback_captions)
            recent_lower = {c.lower() for c in recent_captions}
            recent_has_candle = any(
                self.soul._has_candle_hygge_imagery(c) for c in recent_captions[:6]
            )
            is_holiday_dominant = active_lp.manifest.id in HOLIDAY_DOMINANT_PLUGINS
            anti_cake_active = self.soul.is_anti_cake_mode_active(
                plugin_id=active_lp.manifest.id,
                emotion=emotion,
                ambient_data=resolved.ambient_data,
            )

            if anti_cake_active or not pool:
                chosen_caption = self.soul.compose_offline_caption(
                    plugin_id=active_lp.manifest.id,
                    hour=resolved.hour,
                    day_of_week=resolved.day_of_week,
                    recent_captions=recent_captions,
                    ambient_data=resolved.ambient_data,
                    plugin_fallbacks=pool,
                )
            elif is_holiday_dominant and recent_has_candle:
                # Pivot away from repeated candle/hygge holiday lines to silent-compiler & filter-coffee geek quips
                chosen_caption = self.soul.compose_offline_caption(
                    plugin_id=active_lp.manifest.id,
                    hour=resolved.hour,
                    day_of_week=resolved.day_of_week,
                    recent_captions=recent_captions,
                    ambient_data=resolved.ambient_data,
                    plugin_fallbacks=pool,
                )
            else:
                unseen = [
                    c
                    for c in pool
                    if sanitize_caption(c).lower() not in recent_lower
                    and not (is_holiday_dominant and recent_has_candle and self.soul._has_candle_hygge_imagery(c))
                ]
                if unseen:
                    chosen_caption = unseen[0]
                else:
                    # Mix in past learned quips or adaptive autonomous geek humor when static captions are exhausted
                    replay = self.soul.get_plugin_replay_captions(active_lp.manifest.id, limit=6)
                    unseen_replay = [
                        c
                        for c in replay
                        if c.lower() not in recent_lower
                        and not (is_holiday_dominant and self.soul._has_candle_hygge_imagery(c))
                    ]
                    if unseen_replay:
                        chosen_caption = unseen_replay[0]
                    else:
                        chosen_caption = self.soul.compose_offline_caption(
                            plugin_id=active_lp.manifest.id,
                            hour=resolved.hour,
                            day_of_week=resolved.day_of_week,
                            recent_captions=recent_captions,
                            ambient_data=resolved.ambient_data,
                            plugin_fallbacks=pool,
                        )

        reason_body = (
            f"Streak-break ({streak_plan.assessment.reason}) | {reason_prefix}: {resolved.active_context.summary}"
            if sb_active and streak_plan is not None
            else f"{reason_prefix}: {resolved.active_context.summary}"
        )
        reason = sanitize_caption(reason_body, max_length=220)
        cap_max = 69 if sb_active else 70
        return BrainResult(
            frame_state=ActiveFrameState(
                plugin_id=out_plugin_id,
                plugin_name=out_plugin_name,
                emotion=emotion,
                caption=sanitize_caption(chosen_caption, max_length=cap_max),
                is_sleep=resolved.is_sleep_time,
                badge=out_badge,
            ),
            reason=reason,
            used_llm=False,
            model=model_label,
            provider_id=None,
            provider_name=provider_name,
            memory_note="",
            prompt_preview=reason,
            context_summary=summary,
        )

    async def decide(
        self,
        resolved: ResolvedContext,
        active_lp: LoadedPlugin,
        recent_captions: list[str],
        *,
        trigger: str = "refresh",
        previous_state: ActiveFrameState | None = None,
        recent_log_json: str = "[]",
        forced_emotion: str | None = None,
        forced_caption: str | None = None,
        extra_directive: str = "",
        active_plugins: list[str] | tuple[str, ...] | None = None,
    ) -> BrainResult:
        """Consult the Priority Model Router first, falling back seamlessly to the Autonomous Soul."""
        if resolved.is_sleep_time and not extra_directive and not resolved.active_context.override_sleep:
            return self._decide_fallback(
                resolved,
                active_lp,
                recent_captions,
                reason_prefix="Nighttime sleep schedule active (zero-token sleep mode)",
                model_label="sleep-schedule",
                provider_name="Sleep Schedule",
                forced_emotion=forced_emotion or "sleep",
                forced_caption=forced_caption,
            )

        is_autonomous = bool(resolved.active_context.autonomous)
        is_offline = resolved.ambient_data.get("online") is False
        if is_autonomous and (
            is_offline
            or resolved.active_context.preferred_emotion in {"offline", "low_memory"}
        ):
            self.router.mark_fallback_active("Autonomous Guard")
            return self._decide_fallback(
                resolved,
                active_lp,
                recent_captions,
                reason_prefix="Autonomous critical guard (local survival mode, zero network calls)",
                model_label="autonomous-guard",
                provider_name="Autonomous Guard",
                forced_emotion=forced_emotion or resolved.active_context.preferred_emotion,
                forced_caption=forced_caption,
            )

        prefer_soul_deck = (
            active_lp.manifest.id == "core_hoodie"
            and resolved.simulated_scenario is None
            and not resolved.active_context.fallback_captions
        ) or (
            self.soul.cabin_fever_stage() != "none"
            and active_lp.manifest.id in {"core_hoodie", "swedish_fika"}
            and resolved.simulated_scenario is None
        )

        streak_plan = self._resolve_streak_break_plan(
            resolved,
            active_lp,
            recent_captions,
            forced_emotion=forced_emotion,
            forced_caption=forced_caption,
            extra_directive=extra_directive,
            active_plugins=active_plugins,
        )

        if not self.router.has_enabled_providers():
            self.router.mark_fallback_active()
            return self._decide_fallback(
                resolved,
                active_lp,
                recent_captions,
                reason_prefix=(
                    "Autonomous critical guard (local mode)"
                    if is_autonomous
                    else "On-Device Autonomous Soul (no enabled LLM provider)"
                ),
                model_label="autonomous-guard" if is_autonomous else "autonomous-soul",
                provider_name="Autonomous Guard" if is_autonomous else "On-Device Autonomous Soul",
                forced_emotion=forced_emotion,
                forced_caption=forced_caption,
                prefer_soul_deck=prefer_soul_deck,
                previous_state=previous_state,
                streak_plan=streak_plan,
                active_plugins=active_plugins,
            )

        prompt = self._build_prompt(
            resolved,
            active_lp,
            recent_log_json,
            trigger=trigger,
            previous_state=previous_state,
            extra_directive=extra_directive,
            streak_plan=streak_plan,
        )
        summary = self.summarize_context(resolved)

        target_pool = (
            "smart"
            if trigger in {"RECONNECTED_AFTER_ISOLATION", "manual_refresh", "scheduled_smart"}
            else "pulse"
        )
        budget = self.router.get_pool_budget(target_pool)

        def _fit_brain_prompt(max_prompt_tokens: int) -> str:
            tiers = (
                (min(budget.memory_limit, 20), min(budget.recent_log_limit, 14), min(budget.shared_sprite_limit, 36), "compact", None),
                (min(budget.memory_limit, 14), min(budget.recent_log_limit, 10), min(budget.shared_sprite_limit, 20), "compact", 6),
                (min(budget.memory_limit, 10), min(budget.recent_log_limit, 6), min(budget.shared_sprite_limit, 12), "minimal", 4),
                (min(budget.memory_limit, 6), min(budget.recent_log_limit, 4), min(budget.shared_sprite_limit, 6), "none", 3),
                (3, 2, 0, "none", 1),
            )
            candidate = prompt
            for mem_lim, log_lim, spr_lim, tl_detail, max_sec in tiers:
                candidate = self._build_prompt(
                    resolved,
                    active_lp,
                    recent_log_json,
                    trigger=trigger,
                    previous_state=previous_state,
                    extra_directive=extra_directive,
                    streak_plan=streak_plan,
                    memory_limit=mem_lim,
                    recent_log_limit=log_lim,
                    shared_sprite_limit=spr_lim,
                    timeline_detail=tl_detail,
                    max_secondary=max_sec,
                )
                if estimate_input_tokens(candidate) <= max_prompt_tokens:
                    return candidate
            return candidate

        res = await self.router.generate_structured(
            BrainOutput,
            system_instruction=SYSTEM_INSTRUCTION,
            user_prompt=prompt,
            temperature=0.9,
            max_output_tokens=budget.max_output_tokens,
            timeout_override=6.0 if is_autonomous else None,
            pool=target_pool,
            prompt_builder=_fit_brain_prompt,
        )

        if res is not None:
            parsed: BrainOutput = res.parsed
            valid_emotions = list(active_lp.manifest.sprites.keys())
            is_role_locked = (
                is_autonomous
                or active_lp.manifest.id in self._SHARED_POOL_EXCLUDED_NAMESPACES
                or "must choose emotion=" in (resolved.active_context.details or "").lower()
            )
            shared_match = (
                self.sprite_registry.get_qualified(parsed.emotion)
                if (self.sprite_registry is not None and not is_role_locked)
                else None
            )
            if (
                shared_match is not None
                and shared_match.namespace in self._SHARED_POOL_EXCLUDED_NAMESPACES
            ):
                shared_match = None

            forced_shared = (
                self.sprite_registry.get_qualified(forced_emotion)
                if (forced_emotion and self.sprite_registry is not None)
                else None
            )

            out_plugin_id = active_lp.manifest.id
            out_plugin_name = active_lp.manifest.name
            out_badge = resolved.active_context.badge
            sb_active = streak_plan is not None and streak_plan.action != "none"

            if forced_emotion and forced_emotion in valid_emotions:
                emotion = forced_emotion
            elif forced_shared is not None:
                emotion = forced_shared.qualified_id
            elif sb_active and streak_plan is not None and streak_plan.shuffled_plugin_id:
                shuffled_pid = streak_plan.shuffled_plugin_id
                if shared_match is not None and shared_match.namespace == shuffled_pid:
                    out_plugin_id = shared_match.namespace
                    out_plugin_name = out_plugin_id.replace("_", " ").title()
                    out_badge = SHUFFLE_PLUGIN_BADGES.get(
                        out_plugin_id, out_plugin_id.replace("_", " ").upper()[:10]
                    )
                    emotion = shared_match.sprite_id
                elif parsed.emotion in valid_emotions:
                    emotion = parsed.emotion
                elif shared_match is not None:
                    emotion = (
                        shared_match.sprite_id
                        if shared_match.namespace == active_lp.manifest.id
                        else shared_match.qualified_id
                    )
                elif resolved.active_context.preferred_emotion in valid_emotions:
                    emotion = str(resolved.active_context.preferred_emotion)
                else:
                    emotion = valid_emotions[0]

                stuck_plugin = out_plugin_id == streak_plan.assessment.current_plugin
                stuck_emotion = f"{out_plugin_id}/{emotion}" == streak_plan.assessment.current_emotion
                if stuck_plugin and (
                    streak_plan.assessment.plugin_streak > STREAK_BREAK_THRESHOLD or stuck_emotion
                ):
                    out_plugin_id = shuffled_pid
                    out_plugin_name = out_plugin_id.replace("_", " ").title()
                    out_badge = SHUFFLE_PLUGIN_BADGES.get(
                        out_plugin_id, out_plugin_id.replace("_", " ").upper()[:10]
                    )
                    emotion = self._pick_shuffled_sprite(
                        out_plugin_id,
                        previous_state=previous_state,
                        fallback_emotions=valid_emotions,
                    )
            elif parsed.emotion in valid_emotions:
                emotion = parsed.emotion
            elif shared_match is not None:
                emotion = (
                    shared_match.sprite_id
                    if shared_match.namespace == active_lp.manifest.id
                    else shared_match.qualified_id
                )
            elif resolved.active_context.preferred_emotion in valid_emotions:
                emotion = str(resolved.active_context.preferred_emotion)
            else:
                emotion = valid_emotions[0]

            cap_max = 69 if sb_active else 70
            final_caption = (
                sanitize_caption(forced_caption, max_length=cap_max)
                if forced_caption
                else sanitize_caption(parsed.caption, max_length=cap_max)
            )
            if (
                sb_active
                and streak_plan is not None
                and not forced_caption
                and final_caption.lower() in {c.lower() for c in recent_captions}
                and streak_plan.memory_caption
            ):
                final_caption = sanitize_caption(streak_plan.memory_caption, max_length=69)
            final_reason_raw = parsed.reason or f"Selected {emotion} via {res.provider_name} [{res.model}]."
            if sb_active and streak_plan is not None and out_plugin_id != active_lp.manifest.id:
                final_reason_raw = f"Streak-break ({streak_plan.assessment.reason}): {final_reason_raw}"
            final_reason = sanitize_caption(
                final_reason_raw,
                max_length=220,
            )
            return BrainResult(
                frame_state=ActiveFrameState(
                    plugin_id=out_plugin_id,
                    plugin_name=out_plugin_name,
                    emotion=emotion,
                    caption=final_caption,
                    is_sleep=bool(resolved.is_sleep_time or emotion == "sleep"),
                    badge=out_badge,
                ),
                reason=final_reason,
                used_llm=True,
                model=res.model,
                provider_id=res.provider_id,
                provider_name=res.provider_name,
                memory_note=parsed.memory_note,
                prompt_preview=prompt[:900],
                context_summary=summary,
            )

        # Built-in final tier: On-Device Autonomous Soul Engine (never throws)
        return self._decide_fallback(
            resolved,
            active_lp,
            recent_captions,
            reason_prefix=(
                "Autonomous critical guard after all LLM providers failed"
                if is_autonomous
                else "On-Device Autonomous Soul fallback (all configured models unreachable)"
            ),
            model_label="autonomous-guard" if is_autonomous else "autonomous-soul",
            provider_name="Autonomous Guard" if is_autonomous else "On-Device Autonomous Soul",
            forced_emotion=forced_emotion,
            forced_caption=forced_caption,
            previous_state=previous_state,
            prefer_soul_deck=(
                prefer_soul_deck
                or (
                    active_lp.manifest.id in {"core_hoodie", "swedish_fika"}
                    and resolved.simulated_scenario is None
                )
            ),
            streak_plan=streak_plan,
            active_plugins=active_plugins,
        )

    @staticmethod
    def _fallback_evaluate_event(
        lp: LoadedPlugin,
        date_str: str,
        description: str,
        *,
        event_time: str | None = None,
        is_calendar_event: bool = False,
    ) -> EventMappingOutput:
        """Deterministic offline face matcher + proposal check when no LLM is reachable."""
        desc_l = description.lower()
        valid = list(lp.manifest.sprites.keys())
        chosen = valid[0]
        badge = sanitize_caption(
            description.split()[0] if description.split() else "EVENT", max_length=10
        ).upper()
        fit: str = "great"
        suggest = False
        when_label = f"{date_str} {event_time}".strip() if event_time else date_str

        if is_calendar_event:
            if any(k in desc_l for k in ("flight", "airport", "train", "trip", "vacation", "travel", "hotel")):
                chosen = "travel" if "travel" in valid else chosen
                badge = f"TRIP {event_time}" if event_time else "TRAVEL"
            elif any(k in desc_l for k in ("meeting", "call", "interview", "review", "standup", "tax", "bank")):
                chosen = "focus" if "focus" in valid else chosen
                badge = f"MEET {event_time}" if event_time else "MEETING"
            elif any(k in desc_l for k in ("urgent", "deadline", "pickup", "pick up", "drop off", "hurry")):
                chosen = "hurry" if "hurry" in valid else chosen
                badge = f"SOON {event_time}" if event_time else "SOON"
            else:
                chosen = "reminder" if "reminder" in valid else chosen
                first_w = sanitize_caption(description.split()[0] if description.split() else "APPT", max_length=6).upper()
                badge = f"{first_w} {event_time}" if event_time else first_w

            # Propose bespoke themed sprites whenever a calendar appointment features a rich visual motif
            custom_motifs = (
                "vet", "dog", "puppy", "cat", "kitten", "pet", "dentist", "doctor", "clinic",
                "haircut", "barber", "concert", "gym", "yoga", "workout", "mechanic", "car",
                "dinner", "restaurant", "cinema", "movie", "wedding", "party", "birthday",
            )
            if any(m in desc_l for m in custom_motifs) or chosen == "reminder":
                fit = "partial"
                suggest = True
        elif any(
            k in desc_l
            for k in (
                "wife",
                "partner",
                "anniversary",
                "wedding",
                "valentine",
                "love",
                "romance",
                "flowers",
                "roses",
            )
        ):
            chosen = "wife_birthday" if "wife_birthday" in valid else chosen
            badge = "VIP DAY" if "anniv" not in desc_l else "ANNIV"
        elif any(k in desc_l for k in ("christmas", "santa", "new year", "xmas", "winter")):
            chosen = "new_year_santa" if "new_year_santa" in valid else chosen
            badge = "NEW YEAR" if "new year" in desc_l else "HOLIDAYS"
        elif any(k in desc_l for k in ("birthday", "bday", "cake", "born")):
            chosen = (
                "birthday_cake"
                if "birthday_cake" in valid
                else ("birthday_party" if "birthday_party" in valid else chosen)
            )
            badge = "BDAY!"
        elif any(k in desc_l for k in ("party", "celebrat", "graduat", "promo")):
            chosen = "birthday_party" if "birthday_party" in valid else chosen
            badge = "PARTY!"
        else:
            chosen = "birthday_party" if "birthday_party" in valid else chosen
            fit = "partial"
            suggest = True

        prop_title = (
            f"Add custom portrait sprite for '{sanitize_caption(description, 42)}'"
            if suggest
            else ""
        )
        prop_prompt = (
            f"Follow `.agent/skills/create-bytesloth-plugin/SKILL.md` and "
            f"`.agent/skills/slice-character-sprites/SKILL.md` to design and add a dedicated 4-frame "
            f"`100x102` 1-bit portrait sprite to `plugins/{lp.manifest.id}/` depicting the theme of "
            f"`{when_label}` ({sanitize_caption(description, 120)}) — e.g. including relevant props "
            f"or companions mentioned in the event. Update `plugin.yaml`, regenerate 4-frame animations "
            f"with `scripts/generate_anim_frames.py`, bump SemVer in `lomosapience/bytesloth-plugins`, "
            f"and verify with `pytest`."
            if suggest
            else ""
        )
        return EventMappingOutput(
            emotion=chosen,
            badge=badge,
            fit_quality=fit,  # type: ignore[arg-type]
            reason=(
                f"Matched `{chosen}` for {when_label} ({sanitize_caption(description, 60)}); "
                + (
                    "a bespoke themed sprite would represent this event even better."
                    if suggest
                    else "existing sprite fits well."
                )
            ),
            suggest_proposal=suggest,
            proposal_title=prop_title,
            proposal_category="new_sprites",
            proposal_expected_impact=(
                "Gives ByteSloth a dedicated themed 1-bit portrait tailored to this event."
                if suggest
                else ""
            ),
            proposal_agy_prompt=prop_prompt,
        )

    async def evaluate_plugin_event(
        self,
        lp: LoadedPlugin,
        date_mmdd: str,
        description: str,
        *,
        event_time: str | None = None,
        is_calendar_event: bool = False,
    ) -> tuple[EventMappingOutput, bool, str]:
        """Ask the active LLM to match an added event to the best sprite OR propose a bespoke new face."""
        if not self.router.has_enabled_providers():
            return (
                self._fallback_evaluate_event(
                    lp,
                    date_mmdd,
                    description,
                    event_time=event_time,
                    is_calendar_event=is_calendar_event,
                ),
                False,
                "autonomous-soul",
            )

        sprites_block = "\n".join(
            f"  - `{em}`: {desc}" for em, desc in lp.manifest.sprite_descriptions().items()
        )
        kind_label = "scheduled calendar appointment" if is_calendar_event else "recurring special date"
        time_line = f"- Local Time (HH:MM): `{event_time}`\n" if event_time else ""
        proposal_guidance = (
            "3. Set `suggest_proposal = true` whenever a dedicated custom 1-bit portrait sprite would make "
            "this appointment noticeably more vivid or personal (for example: a vet appointment for a dog "
            "-> propose a `vet_dog` sprite showing ByteSloth holding a cute dog at the vet; dentist -> tooth/"
            "dentist sprite; flight -> airplane/ticket sprite; concert -> music stage; gym -> workout). "
            "Provide a complete, self-contained `proposal_agy_prompt` referencing "
            "`.agent/skills/slice-character-sprites/SKILL.md`, `.agent/skills/create-bytesloth-plugin/SKILL.md`, "
            "and publishing the bumped version to `lomosapience/bytesloth-plugins`.\n"
            if is_calendar_event
            else "3. Set `suggest_proposal = true` ONLY if the existing sprites do not nicely represent this occasion "
            "(e.g. Halloween, pet adoption day, sports milestone, travel day, custom theme) and provide a complete, "
            "self-contained `proposal_agy_prompt` referencing `.agent/skills/slice-character-sprites/SKILL.md` and "
            "`.agent/skills/create-bytesloth-plugin/SKILL.md` so the user can feed it to `agy` CLI.\n"
        )
        prompt = (
            f"A user added a new {kind_label} in the ByteSloth Admin Dashboard:\n"
            f"- Plugin: `{lp.manifest.id}` ({lp.manifest.name})\n"
            f"- Date: `{date_mmdd}`\n"
            f"{time_line}"
            f"- User Description: {json.dumps(description, ensure_ascii=True)}\n\n"
            f"Existing sprites in `{lp.manifest.id}`:\n{sprites_block}\n\n"
            f"Tasks:\n"
            f"1. Pick the single best existing `emotion` key from `{lp.manifest.id}` and a crisp uppercase `badge` (<= 12 ASCII chars).\n"
            f"2. Rate `fit_quality` as `great`, `partial`, or `missing`.\n"
            f"{proposal_guidance}"
            f"4. Keep all text strictly English."
        )

        res = await self.router.generate_structured(
            EventMappingOutput,
            system_instruction=(
                "You are ByteSloth's plugin UX architect. Match user-defined calendar events "
                "to the best existing 1-bit sprite emotion, and propose a concrete `agy` CLI "
                "upgrade whenever a dedicated new sprite or behavior would make the event shine."
            ),
            user_prompt=prompt,
            temperature=0.4,
            max_output_tokens=550,
            pool="smart",
        )
        if res is not None:
            parsed: EventMappingOutput = res.parsed
            valid = list(lp.manifest.sprites.keys())
            if parsed.emotion not in valid:
                parsed.emotion = valid[0]
            return parsed, True, f"{res.provider_name} [{res.model}]"

        return (
            self._fallback_evaluate_event(
                lp,
                date_mmdd,
                description,
                event_time=event_time,
                is_calendar_event=is_calendar_event,
            ),
            False,
            "autonomous-soul",
        )


def make_history_entry(
    *,
    source: str,
    frame_state: ActiveFrameState,
    previous_state: ActiveFrameState | None = None,
    reason: str = "",
    used_llm: bool,
    model: str,
    context_summary: str,
    prompt_preview: str,
    resolved: ResolvedContext | None = None,
    provider_name: str = "",
    memory_note: str = "",
) -> HistoryEntry:
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    from_snap = (
        BehaviorSnapshot(
            plugin_id=previous_state.plugin_id,
            emotion=previous_state.emotion,
            caption=previous_state.caption,
            is_sleep=previous_state.is_sleep,
        )
        if previous_state is not None
        else None
    )
    to_snap = BehaviorSnapshot(
        plugin_id=frame_state.plugin_id,
        emotion=frame_state.emotion,
        caption=frame_state.caption,
        is_sleep=frame_state.is_sleep,
    )
    ctx_snapshot: dict[str, Any] = {}
    if resolved is not None:
        ctx_snapshot = {
            "local_time": f"{resolved.local_date_str} {resolved.local_time_str}",
            "badge": frame_state.badge,
            "event_summary": resolved.active_context.summary,
            "event_signature": resolved.active_context.event_signature,
            "ambient": resolved.ambient_data,
        }
    return HistoryEntry(
        timestamp=ts,
        created_at=ts,
        trigger=source,
        source=source,
        transition=BehaviorTransition(from_state=from_snap, to_state=to_snap),
        reason=sanitize_caption(reason or f"Updated by {source}.", max_length=220),
        plugin_id=frame_state.plugin_id,
        emotion=frame_state.emotion,
        caption=frame_state.caption,
        is_sleep=frame_state.is_sleep,
        used_llm=used_llm,
        model=model,
        provider_name=provider_name,
        memory_note=sanitize_caption(memory_note, max_length=140) if memory_note else "",
        context_snapshot=ctx_snapshot,
        context_summary=context_summary,
        prompt_preview=prompt_preview,
    )
