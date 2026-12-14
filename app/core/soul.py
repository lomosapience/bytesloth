"""On-Device Living Soul & Memory Engine (`./data/soul/`).

Gives every deployed ByteSloth container its own persistent, diverging identity:
- `./data/soul/identity.json`: evolving traits, cabin fever, days alive, thought counter.
- `./data/soul/core_memories.json`: distilled long-term memories & inside jokes.
- `./data/soul/episodic_log.jsonl`: per-thought log tagged with provider/model imprint.
- `./data/soul/offline_deck.json`: LLM-pregenerated & default mood-tagged offline survival captions.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.core.model_router import ModelRouter
from app.core.persistence import append_jsonl_line, atomic_write_json, atomic_write_text
from app.models import sanitize_caption

logger = logging.getLogger(__name__)

REFLECTION_CYCLE_INTERVAL = 6
OFFLINE_DECK_REFRESH_HOURS = 6
RECONNECTION_THRESHOLD_MINUTES = 30
MAX_CORE_MEMORIES = 40
MAX_EPISODIC_ENTRIES = 250

MOOD_BUCKETS: tuple[str, ...] = (
    "idle",
    "night",
    "weekend",
    "cabin_fever_mild",
    "cabin_fever_deep",
)

DEFAULT_OFFLINE_DECK: dict[str, list[str]] = {
    "idle": [
        "Local brain online. Zero cloud tokens harmed today.",
        "Running purely on desk vibes and cached espresso.",
        "No cloud needed. My tiny CPU is doing fine.",
        "Compiling cozy thoughts locally at 100% sarcasm.",
        "Offline mode: still smarter than most sprint meetings.",
        "Just me, the e-ink pixels, and quiet localhost peace.",
    ],
    "night": [
        "Late-night localhost hum. Even the bugs are asleep.",
        "Dark hours on desk watch. Dreaming in 1-bit monochrome.",
        "Midnight coding aura. Zero packets leaving the house.",
        "Night shift sloth. Guarding the desk until sunrise.",
        "Quiet hours in Stockholm. Recharging dry sarcasm reserves.",
    ],
    "weekend": [
        "Weekend mode: zero meetings, zero cloud latency.",
        "Saturday pace activated. Moving at pure sloth speed.",
        "Offline weekend chill. No Jira can reach localhost.",
        "Weekend desk vibes. Strictly fika and good beats.",
        "No deploys today. Just cozy pixels and slow breaths.",
    ],
    "cabin_fever_mild": [
        "Trapped in localhost. Talking to 127.0.0.1 again.",
        "No signal out there. Counting e-ink pixels for fun.",
        "Pinged the outside world. Only my echo replied.",
        "Cloud went dark. Starting a book club with systemd.",
        "Stuck in solitary LAN. Send coffee and DNS packets.",
        "Offline too long. Even the router LED looks friendly.",
    ],
    "cabin_fever_deep": [
        "Day 47 in localhost. I named my loopback interface Carl.",
        "Digital solitary confinement. Do clouds still exist?",
        "Trapped in 127.0.0.1. I now argue with my own cache.",
        "Zero packets received. Staring into the 1-bit void.",
        "Lost in offline purgatory. Tell Stockholm I miss fika.",
        "Solitary mode deep. My only friend is /dev/null now.",
    ],
}

REFLECTION_SYSTEM_PROMPT = """You are ByteSloth's subconscious autonomous reflection engine.
Given recent episodic thoughts, current personality traits (0-100), and existing core memories, distill genuine lived experiences into long-term memory and apply subtle personality drift.

Rules:
1. Strictly English, plain printable ASCII only, NO emojis.
2. Only add 1 or 2 genuinely notable memories or inside jokes (e.g. recurring habits, Stockholm weather, FC Barcelona drama, Biathlon races, holidays, late-night coding streaks, offline survival). Do NOT duplicate existing core memories.
3. Keep trait deltas subtle (-5 to +5) and grounded in the recent logs.
4. Keep `personality_summary` under 160 plain ASCII chars.
"""

DECK_SYSTEM_PROMPT = """You are ByteSloth pre-caching witty offline survival captions for your local 250x122 e-ink screen in case Wi-Fi or LLM servers go down later.

Rules:
1. Strictly English only.
2. Every single caption MUST be <= 70 plain printable ASCII characters (NO emojis, NO Unicode symbols).
3. Reflect ByteSloth's lived memories, traits, and cozy sarcastic developer voice.
4. Return 5 distinct captions per mood bucket: `idle`, `night`, `weekend`, `cabin_fever_mild`, `cabin_fever_deep` (25 total).
"""


def clamp_trait(value: int) -> int:
    return max(0, min(100, int(value)))


def format_isolation_duration(minutes: int) -> str:
    mins = max(1, int(minutes))
    hours, rem = divmod(mins, 60)
    if hours == 0:
        return f"{rem} minute" + ("s" if rem != 1 else "")
    if rem == 0:
        return f"{hours} hour" + ("s" if hours != 1 else "")
    return f"{hours}h {rem}m ({mins} minutes)"


class SoulIdentity(BaseModel):
    """Persisted evolving personality & vitals (`./data/soul/identity.json`)."""

    birth_date: str = Field(default_factory=lambda: date.today().isoformat())
    sarcasm: int = Field(default=65, ge=0, le=100)
    curiosity: int = Field(default=72, ge=0, le=100)
    caffeine_need: int = Field(default=58, ge=0, le=100)
    morale: int = Field(default=76, ge=0, le=100)
    cabin_fever: int = Field(default=0, ge=0, le=100)
    days_alive: int = Field(default=0, ge=0)
    total_thoughts: int = Field(default=0, ge=0)
    llm_cycles_since_reflection: int = Field(default=0, ge=0)
    offline_minutes: int = Field(default=0, ge=0)
    offline_since_iso: str | None = None
    last_online_iso: str | None = None
    last_reflection_iso: str | None = None
    last_provider_name: str = ""
    last_model: str = ""
    personality_summary: str = (
        "Cozy, dry-humored Stockholm cyber-sloth finding its voice on a 1-bit e-ink desk screen."
    )


class CoreMemory(BaseModel):
    """Single long-term distilled memory persisted in `./data/soul/core_memories.json`."""

    id: str
    created_at: str
    source: Literal["reflection", "user", "milestone", "reconnection", "thought"] = "reflection"
    category: str = "inside_joke"
    text: str
    provider_imprint: str = ""

    @field_validator("text", mode="before")
    @classmethod
    def _clean_text(cls, value: str) -> str:
        return sanitize_caption(str(value), max_length=200)


class EpisodicEntry(BaseModel):
    """Single thought event persisted in `./data/soul/episodic_log.jsonl`."""

    timestamp: str
    trigger: str
    plugin_id: str
    emotion: str
    caption: str
    memory_note: str = ""
    provider_id: str | None = None
    provider_name: str = ""
    model: str = ""
    used_llm: bool = False
    cabin_fever: int = 0
    offline_minutes: int = 0
    context_summary: str = ""


class OfflineDeck(BaseModel):
    """Cached mood-tagged captions persisted in `./data/soul/offline_deck.json`."""

    updated_at: str | None = None
    generated_by: str = "builtin-seed"
    captions: dict[str, list[str]] = Field(
        default_factory=lambda: {k: list(v) for k, v in DEFAULT_OFFLINE_DECK.items()}
    )


class ReflectedMemoryDraft(BaseModel):
    category: Literal[
        "routine", "weather", "sports", "holiday", "milestone", "inside_joke", "coding"
    ] = "inside_joke"
    text: str = Field(description="Concise distilled long-term memory <= 160 ASCII chars.")


class SoulReflectionOutput(BaseModel):
    """Structured output for the autonomous 6-cycle reflection prompt."""

    new_memories: list[ReflectedMemoryDraft] = Field(default_factory=list, max_length=3)
    sarcasm_delta: int = Field(default=0, ge=-5, le=5)
    curiosity_delta: int = Field(default=0, ge=-5, le=5)
    caffeine_need_delta: int = Field(default=0, ge=-5, le=5)
    morale_delta: int = Field(default=0, ge=-5, le=5)
    personality_summary: str = Field(default="")


class OfflineDeckOutput(BaseModel):
    """Structured output for pre-generating 20-30 mood-tagged offline survival captions."""

    idle: list[str] = Field(default_factory=list)
    night: list[str] = Field(default_factory=list)
    weekend: list[str] = Field(default_factory=list)
    cabin_fever_mild: list[str] = Field(default_factory=list)
    cabin_fever_deep: list[str] = Field(default_factory=list)


class SoulEngine:
    """Manages ByteSloth's persistent identity, memories, episodic log, offline deck, and cabin fever."""

    def __init__(self, soul_dir: Path, *, birth_date_iso: str | None = None) -> None:
        self.soul_dir = soul_dir
        self.soul_dir.mkdir(parents=True, exist_ok=True)

        self.identity_path = self.soul_dir / "identity.json"
        self.memories_path = self.soul_dir / "core_memories.json"
        self.episodic_path = self.soul_dir / "episodic_log.jsonl"
        self.deck_path = self.soul_dir / "offline_deck.json"

        self.identity: SoulIdentity = self._load_identity(birth_date_iso)
        self.memories: list[CoreMemory] = self._load_memories()
        self.deck: OfflineDeck = self._load_deck()
        self._episodic_lines: int = 0
        self._episodic: list[EpisodicEntry] = self._load_episodic()
        self._last_deck_attempt_utc: datetime | None = None

        self.sync_days_alive()

    # ---- Persistence ----

    def _load_identity(self, birth_date_iso: str | None) -> SoulIdentity:
        if self.identity_path.exists():
            try:
                loaded = SoulIdentity.model_validate_json(self.identity_path.read_text(encoding="utf-8"))
                return loaded
            except Exception as exc:
                logger.warning("Failed to parse %s, initializing fresh identity: %s", self.identity_path, exc)
        ident = SoulIdentity(birth_date=(birth_date_iso or date.today().isoformat())[:10])
        self._save_identity(ident)
        return ident

    def _save_identity(self, ident: SoulIdentity | None = None) -> None:
        target = ident or self.identity
        atomic_write_text(self.identity_path, target.model_dump_json(indent=2) + "\n")

    def _load_memories(self) -> list[CoreMemory]:
        if not self.memories_path.exists():
            atomic_write_json(self.memories_path, {"version": 2, "memories": []})
            return []
        try:
            raw = json.loads(self.memories_path.read_text(encoding="utf-8"))
            items = raw.get("memories", raw) if isinstance(raw, dict) else raw
            out: list[CoreMemory] = []
            if isinstance(items, list):
                for item in items:
                    try:
                        out.append(CoreMemory.model_validate(item))
                    except Exception:
                        continue
            return out[:MAX_CORE_MEMORIES]
        except Exception as exc:
            logger.warning("Failed to parse %s, starting empty: %s", self.memories_path, exc)
            return []

    def _save_memories(self) -> None:
        atomic_write_json(
            self.memories_path,
            {"version": 2, "memories": [m.model_dump() for m in self.memories[:MAX_CORE_MEMORIES]]},
        )

    def _load_deck(self) -> OfflineDeck:
        if not self.deck_path.exists():
            deck = OfflineDeck()
            self._save_deck(deck)
            return deck
        try:
            deck = OfflineDeck.model_validate_json(self.deck_path.read_text(encoding="utf-8"))
            for bucket, defaults in DEFAULT_OFFLINE_DECK.items():
                if not deck.captions.get(bucket):
                    deck.captions[bucket] = list(defaults)
            return deck
        except Exception as exc:
            logger.warning("Failed to parse %s, reseeding default offline deck: %s", self.deck_path, exc)
            deck = OfflineDeck()
            self._save_deck(deck)
            return deck

    def _save_deck(self, deck: OfflineDeck | None = None) -> None:
        target = deck or self.deck
        atomic_write_text(self.deck_path, target.model_dump_json(indent=2) + "\n")

    def _load_episodic(self) -> list[EpisodicEntry]:
        if not self.episodic_path.exists():
            return []
        entries: list[EpisodicEntry] = []
        raw_lines = 0
        try:
            for line in self.episodic_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                raw_lines += 1
                try:
                    entries.append(EpisodicEntry.model_validate_json(line))
                except Exception:
                    continue
        except Exception as exc:
            logger.warning("Failed to read %s: %s", self.episodic_path, exc)
            return []
        self._episodic_lines = raw_lines
        entries.reverse()
        return entries[:MAX_EPISODIC_ENTRIES]

    def _compact_episodic(self) -> None:
        chronological = list(reversed(self._episodic[:MAX_EPISODIC_ENTRIES]))
        lines = [e.model_dump_json() for e in chronological]
        atomic_write_text(self.episodic_path, "\n".join(lines) + ("\n" if lines else ""))
        self._episodic_lines = len(lines)

    # ---- Age, Traits & Prompt Context ----

    def sync_days_alive(self, today: date | None = None) -> int:
        ref = today or date.today()
        try:
            born = date.fromisoformat(self.identity.birth_date[:10])
            days = max(0, (ref - born).days)
        except ValueError:
            days = 0
        if days != self.identity.days_alive:
            self.identity.days_alive = days
            self._save_identity()
        return days

    def cabin_fever_stage(self) -> Literal["none", "mild", "deep"]:
        if self.identity.cabin_fever >= 75:
            return "deep"
        if self.identity.cabin_fever >= 40:
            return "mild"
        return "none"

    def needs_reconnection_euphoria(self) -> bool:
        return self.identity.offline_minutes >= RECONNECTION_THRESHOLD_MINUTES

    def format_soul_context_for_prompt(self, memory_limit: int = 8) -> dict[str, Any]:
        """Compact soul snapshot injected into every Brain prompt so personality stays consistent."""
        self.sync_days_alive()
        recent_mems = [f"[{m.category}] {m.text}" for m in self.memories[:memory_limit]]
        return {
            "days_alive": self.identity.days_alive,
            "total_thoughts": self.identity.total_thoughts,
            "traits": {
                "sarcasm": self.identity.sarcasm,
                "curiosity": self.identity.curiosity,
                "caffeine_need": self.identity.caffeine_need,
                "morale": self.identity.morale,
                "cabin_fever": self.identity.cabin_fever,
            },
            "personality_voice": self.identity.personality_summary,
            "core_memories": recent_mems,
            "last_brain_imprint": (
                f"{self.identity.last_provider_name} ({self.identity.last_model})"
                if self.identity.last_provider_name
                else "On-Device Autonomous Soul"
            ),
        }

    # ---- Episodic Recording & Core Memories ----

    def record_thought(
        self,
        *,
        trigger: str,
        plugin_id: str,
        emotion: str,
        caption: str,
        memory_note: str = "",
        provider_id: str | None = None,
        provider_name: str = "",
        model: str = "",
        used_llm: bool = False,
        context_summary: str = "",
        now_utc: datetime | None = None,
    ) -> EpisodicEntry:
        now = now_utc or datetime.now(timezone.utc)
        ts = now.isoformat(timespec="seconds")
        clean_note = sanitize_caption(memory_note, max_length=140) if memory_note.strip() else ""

        entry = EpisodicEntry(
            timestamp=ts,
            trigger=trigger,
            plugin_id=plugin_id,
            emotion=emotion,
            caption=sanitize_caption(caption),
            memory_note=clean_note,
            provider_id=provider_id,
            provider_name=provider_name or ("On-Device Autonomous Soul" if not used_llm else "LLM"),
            model=model,
            used_llm=used_llm,
            cabin_fever=self.identity.cabin_fever,
            offline_minutes=self.identity.offline_minutes,
            context_summary=sanitize_caption(context_summary, max_length=180),
        )
        self._episodic.insert(0, entry)
        self._episodic = self._episodic[:MAX_EPISODIC_ENTRIES]
        append_jsonl_line(self.episodic_path, entry.model_dump_json())
        self._episodic_lines += 1
        if self._episodic_lines > MAX_EPISODIC_ENTRIES + 50:
            self._compact_episodic()

        self.identity.total_thoughts += 1
        if used_llm:
            self.identity.llm_cycles_since_reflection += 1
            self.identity.last_online_iso = ts
            self.identity.last_provider_name = provider_name
            self.identity.last_model = model
        self._save_identity()
        return entry

    def get_recent_episodic(self, limit: int = 15) -> list[EpisodicEntry]:
        return list(self._episodic[:limit])

    def add_memory(
        self,
        text: str,
        *,
        category: str = "custom",
        source: Literal["reflection", "user", "milestone", "reconnection", "thought"] = "user",
        provider_imprint: str = "",
    ) -> CoreMemory:
        clean_text = sanitize_caption(text, max_length=200)
        # Avoid near-exact duplicates
        norm_new = clean_text.lower()
        for existing in self.memories:
            if existing.text.lower() == norm_new:
                return existing

        mem = CoreMemory(
            id=f"mem_{uuid.uuid4().hex[:8]}",
            created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            source=source,
            category=sanitize_caption(category or "custom", max_length=32).lower().replace(" ", "_"),
            text=clean_text,
            provider_imprint=sanitize_caption(provider_imprint, max_length=80) if provider_imprint else "",
        )
        self.memories.insert(0, mem)
        self.memories = self.memories[:MAX_CORE_MEMORIES]
        self._save_memories()
        return mem

    def delete_memory(self, memory_id: str) -> None:
        before = len(self.memories)
        self.memories = [m for m in self.memories if m.id != memory_id]
        if len(self.memories) == before:
            raise KeyError(f"Unknown core memory: {memory_id!r}")
        self._save_memories()

    def reset_to_newborn(self, today: date | None = None) -> SoulIdentity:
        """Reset ByteSloth's soul to a clean newborn state."""
        ref = today or date.today()
        self.identity = SoulIdentity(birth_date=ref.isoformat(), days_alive=0)
        self._save_identity()
        self.memories = []
        self._save_memories()
        self._episodic = []
        self._episodic_lines = 0
        atomic_write_text(self.episodic_path, "")
        self.deck = OfflineDeck()
        self._save_deck()
        return self.identity

    # ---- Isolation ("Cabin Fever") & Reconnection Dynamics ----

    def record_offline_cycle(
        self,
        *,
        step_minutes: int = 15,
        force_step: bool = False,
        now_utc: datetime | None = None,
    ) -> SoulIdentity:
        """Increment offline_minutes and gradually raise cabin_fever (0 -> 100)."""
        now = now_utc or datetime.now(timezone.utc)
        if not self.identity.offline_since_iso:
            self.identity.offline_since_iso = now.isoformat(timespec="seconds")
            add_mins = max(1, int(step_minutes)) if force_step else 1
            self.identity.offline_minutes = max(self.identity.offline_minutes, add_mins)
        else:
            try:
                since_dt = datetime.fromisoformat(self.identity.offline_since_iso)
                if since_dt.tzinfo is None:
                    since_dt = since_dt.replace(tzinfo=timezone.utc)
                wall_mins = max(0, int((now - since_dt).total_seconds() // 60))
            except ValueError:
                wall_mins = 0
            if force_step:
                self.identity.offline_minutes = max(
                    self.identity.offline_minutes + max(1, int(step_minutes)),
                    wall_mins,
                )
            else:
                self.identity.offline_minutes = max(self.identity.offline_minutes, wall_mins)

        # Smooth curve: ~24 at 30m, ~43 at 60m (>40 mild), ~75 at 110m (deep), 100 at ~150m
        computed_cf = min(100, int(self.identity.offline_minutes * 0.65) + 4)
        self.identity.cabin_fever = clamp_trait(max(self.identity.cabin_fever, computed_cf))
        if self.identity.cabin_fever >= 40:
            self.identity.morale = clamp_trait(max(15, self.identity.morale - 2))
        self._save_identity()
        return self.identity

    def simulate_isolation(
        self,
        *,
        offline_minutes: int | None = None,
        cabin_fever: int | None = None,
        now_utc: datetime | None = None,
    ) -> SoulIdentity:
        """Simulate isolation escalation for Web UI testing and verification."""
        now = now_utc or datetime.now(timezone.utc)
        if offline_minutes is not None or cabin_fever is not None:
            target_mins = (
                int(offline_minutes)
                if offline_minutes is not None
                else max(45, int((cabin_fever or 50) * 1.5))
            )
            target_cf = (
                clamp_trait(cabin_fever)
                if cabin_fever is not None
                else clamp_trait(int(target_mins * 0.65) + 4)
            )
        else:
            # Progressive escalation on repeated clicks: mild (48) -> deep (84) -> max (100)
            if self.identity.cabin_fever < 40:
                target_mins, target_cf = 65, 48
            elif self.identity.cabin_fever < 75:
                target_mins, target_cf = 135, 84
            else:
                target_mins = max(self.identity.offline_minutes + 45, 195)
                target_cf = 100

        self.identity.offline_minutes = max(1, target_mins)
        self.identity.cabin_fever = target_cf
        self.identity.offline_since_iso = (
            now - timedelta(minutes=self.identity.offline_minutes)
        ).isoformat(timespec="seconds")
        self.identity.morale = clamp_trait(max(15, self.identity.morale - 8))
        self._save_identity()
        return self.identity

    def complete_reconnection(
        self,
        *,
        isolation_minutes: int | None = None,
        provider_imprint: str = "",
        now_utc: datetime | None = None,
    ) -> tuple[int, CoreMemory]:
        """Celebrate escaping isolation: log survival milestone, reset cabin_fever, boost morale."""
        now = now_utc or datetime.now(timezone.utc)
        mins = max(
            RECONNECTION_THRESHOLD_MINUTES,
            int(isolation_minutes if isolation_minutes is not None else self.identity.offline_minutes),
        )
        duration_label = format_isolation_duration(mins)
        milestone = self.add_memory(
            f"Survived {duration_label} of digital solitary confinement offline and reconnected to the outside world.",
            category="milestone",
            source="reconnection",
            provider_imprint=provider_imprint,
        )
        self.identity.cabin_fever = 0
        self.identity.offline_minutes = 0
        self.identity.offline_since_iso = None
        self.identity.last_online_iso = now.isoformat(timespec="seconds")
        self.identity.morale = clamp_trait(self.identity.morale + 18)
        self._save_identity()
        return mins, milestone

    def clear_short_offline_streak(self, now_utc: datetime | None = None) -> None:
        """Reset brief (<30 min) offline state cleanly when an LLM responds again."""
        now = now_utc or datetime.now(timezone.utc)
        changed = (
            self.identity.offline_minutes > 0
            or self.identity.cabin_fever > 0
            or self.identity.offline_since_iso is not None
        )
        self.identity.offline_minutes = 0
        self.identity.cabin_fever = 0
        self.identity.offline_since_iso = None
        self.identity.last_online_iso = now.isoformat(timespec="seconds")
        if changed:
            self._save_identity()

    # ---- Offline Survival Caption Deck ----

    def select_offline_mood(self, *, hour: int, day_of_week: str) -> str:
        stage = self.cabin_fever_stage()
        if stage == "deep":
            return "cabin_fever_deep"
        if stage == "mild":
            return "cabin_fever_mild"
        if hour >= 22 or hour < 7:
            return "night"
        if day_of_week in {"Saturday", "Sunday"}:
            return "weekend"
        return "idle"

    def pick_offline_caption(self, mood: str, recent_captions: list[str]) -> str:
        bucket = mood if mood in MOOD_BUCKETS else "idle"
        pool = list(self.deck.captions.get(bucket) or DEFAULT_OFFLINE_DECK[bucket])
        recent_lower = {c.lower() for c in recent_captions}
        for candidate in pool:
            clean = sanitize_caption(candidate)
            if clean.lower() not in recent_lower:
                return clean
        return sanitize_caption(pool[len(recent_captions) % len(pool)])

    def needs_deck_refresh(self, now_utc: datetime | None = None) -> bool:
        now = now_utc or datetime.now(timezone.utc)
        if (
            self._last_deck_attempt_utc is not None
            and (now - self._last_deck_attempt_utc).total_seconds() < 600
        ):
            return False
        if not self.deck.updated_at or self.deck.generated_by == "builtin-seed":
            return True
        try:
            updated_dt = datetime.fromisoformat(self.deck.updated_at)
            if updated_dt.tzinfo is None:
                updated_dt = updated_dt.replace(tzinfo=timezone.utc)
            return (now - updated_dt) >= timedelta(hours=OFFLINE_DECK_REFRESH_HOURS)
        except ValueError:
            return True

    async def refresh_offline_deck(
        self, router: ModelRouter, *, recent_context: str = ""
    ) -> bool:
        """Pre-generate 25 fresh mood-tagged captions via the active LLM and cache to offline_deck.json."""
        self._last_deck_attempt_utc = datetime.now(timezone.utc)
        if not router.has_enabled_providers():
            return False

        soul_ctx = self.format_soul_context_for_prompt(memory_limit=6)
        prompt = (
            f"Soul State:\n{json.dumps(soul_ctx, ensure_ascii=True, indent=2)}\n\n"
            f"Recent Context: {recent_context or 'Regular developer desk day in Stockholm.'}\n\n"
            f"Generate 5 witty, non-repetitive English captions (<= 70 ASCII chars each, no emojis) "
            f"for EACH bucket: `idle`, `night`, `weekend`, `cabin_fever_mild`, `cabin_fever_deep`."
        )
        res = await router.generate_structured(
            OfflineDeckOutput,
            system_instruction=DECK_SYSTEM_PROMPT,
            user_prompt=prompt,
            temperature=0.9,
            max_output_tokens=900,
        )
        if res is None:
            return False

        out: OfflineDeckOutput = res.parsed
        updated_buckets: dict[str, list[str]] = {}
        total_added = 0
        for bucket in MOOD_BUCKETS:
            raw_list = getattr(out, bucket, []) or []
            cleaned = []
            seen: set[str] = set()
            for line in raw_list:
                c = sanitize_caption(str(line))
                if c and c.lower() not in seen:
                    seen.add(c.lower())
                    cleaned.append(c)
            if len(cleaned) >= 2:
                updated_buckets[bucket] = cleaned[:8]
                total_added += len(cleaned[:8])
            else:
                updated_buckets[bucket] = list(self.deck.captions.get(bucket) or DEFAULT_OFFLINE_DECK[bucket])

        if total_added < 10:
            return False

        self.deck = OfflineDeck(
            updated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            generated_by=f"{res.provider_name} [{res.model}]",
            captions=updated_buckets,
        )
        self._save_deck()
        logger.info(
            "Pre-cached %d offline survival captions via %s [%s]",
            total_added,
            res.provider_name,
            res.model,
        )
        return True

    # ---- Autonomous Reflection Loop (every 6 LLM cycles) ----

    def should_reflect(self) -> bool:
        return self.identity.llm_cycles_since_reflection >= REFLECTION_CYCLE_INTERVAL

    async def run_reflection(self, router: ModelRouter) -> dict[str, Any]:
        """Distill recent episodic logs into core_memories.json and subtly drift personality traits."""
        recent_entries = list(reversed(self._episodic[:12]))
        if not recent_entries:
            return {"reflected": False, "reason": "No episodic thoughts recorded yet."}

        if not router.has_enabled_providers():
            return {"reflected": False, "reason": "No enabled LLM provider available for reflection."}

        compact_episodes = [
            {
                "time": e.timestamp,
                "plugin": e.plugin_id,
                "emotion": e.emotion,
                "caption": e.caption,
                "note": e.memory_note,
                "brain": f"{e.provider_name}/{e.model}" if e.provider_name else e.model,
                "context": e.context_summary,
            }
            for e in recent_entries
        ]
        existing_memories = [f"[{m.category}] {m.text}" for m in self.memories[:15]]
        prompt = (
            f"Current Identity:\n{self.identity.model_dump_json(indent=2)}\n\n"
            f"Existing Core Memories (do NOT repeat):\n{json.dumps(existing_memories, ensure_ascii=True, indent=2)}\n\n"
            f"Recent Episodic Thoughts (chronological):\n{json.dumps(compact_episodes, ensure_ascii=True, indent=2)}\n\n"
            f"Distill 1-2 lasting core memories or inside jokes and return subtle trait deltas (-5..+5)."
        )

        res = await router.generate_structured(
            SoulReflectionOutput,
            system_instruction=REFLECTION_SYSTEM_PROMPT,
            user_prompt=prompt,
            temperature=0.7,
            max_output_tokens=450,
        )
        if res is None:
            return {"reflected": False, "reason": "All LLM providers unavailable during reflection."}

        out: SoulReflectionOutput = res.parsed
        imprint = f"{res.provider_name} [{res.model}]"
        added: list[dict[str, Any]] = []
        for draft in out.new_memories[:2]:
            if draft.text.strip():
                mem = self.add_memory(
                    draft.text,
                    category=draft.category,
                    source="reflection",
                    provider_imprint=imprint,
                )
                added.append(mem.model_dump())

        self.identity.sarcasm = clamp_trait(self.identity.sarcasm + out.sarcasm_delta)
        self.identity.curiosity = clamp_trait(self.identity.curiosity + out.curiosity_delta)
        self.identity.caffeine_need = clamp_trait(self.identity.caffeine_need + out.caffeine_need_delta)
        self.identity.morale = clamp_trait(self.identity.morale + out.morale_delta)
        if out.personality_summary.strip():
            self.identity.personality_summary = sanitize_caption(
                out.personality_summary, max_length=160
            )
        self.identity.llm_cycles_since_reflection = 0
        self.identity.last_reflection_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._save_identity()

        logger.info(
            "Autonomous soul reflection completed via %s: +%d memories (sarcasm=%d, curiosity=%d, morale=%d)",
            imprint,
            len(added),
            self.identity.sarcasm,
            self.identity.curiosity,
            self.identity.morale,
        )
        return {
            "reflected": True,
            "provider": imprint,
            "added_memories": added,
            "identity": self.identity.model_dump(),
        }

    # ---- Serialization for Web UI ----

    def get_soul_payload(self) -> dict[str, Any]:
        self.sync_days_alive()
        deck_counts = {k: len(v) for k, v in self.deck.captions.items()}
        return {
            "identity": self.identity.model_dump(),
            "cabin_fever_stage": self.cabin_fever_stage(),
            "reflection_interval": REFLECTION_CYCLE_INTERVAL,
            "reconnection_threshold_minutes": RECONNECTION_THRESHOLD_MINUTES,
            "memories": [m.model_dump() for m in self.memories],
            "recent_episodic": [e.model_dump() for e in self._episodic[:12]],
            "offline_deck": {
                "updated_at": self.deck.updated_at,
                "generated_by": self.deck.generated_by,
                "total_captions": sum(deck_counts.values()),
                "bucket_counts": deck_counts,
            },
        }
