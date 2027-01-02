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
import random
import re
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.core.llm_router import estimate_input_tokens
from app.core.memory_timeline import MemoryTimelineEngine
from app.core.model_router import ModelRouter
from app.core.persistence import append_jsonl_line, atomic_write_json, atomic_write_text
from app.models import sanitize_caption

logger = logging.getLogger(__name__)

REFLECTION_CYCLE_INTERVAL = 6
OFFLINE_DECK_REFRESH_HOURS = 6
RECONNECTION_THRESHOLD_MINUTES = 30
MAX_CORE_MEMORIES = 40
MAX_EPISODIC_ENTRIES = 250
MAX_CAPTIONS_PER_BUCKET = 16
MAX_EVOLVED_RULES = 25
LOCAL_BRAIN_MAX_CABIN_FEVER = 30
LOCAL_VITAL_MAPPINGS_MAX_BYTES = 64 * 1024
EVOLVED_RULE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")


def _hour_to_time_block(hour: int) -> str:
    if 6 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 22:
        return "evening"
    return "night"

LOCAL_CUSTOM_STAT_SPECS: dict[str, dict[str, Any]] = {
    "network_curiosity": {
        "label": "Network Curiosity",
        "kind": "vital",
        "default": 55,
        "decay_per_day": -3,
        "description": "Curiosity about home LAN arrivals, departures, and mysterious Wi-Fi devices.",
    },
    "shabbat_serenity": {
        "label": "Shabbat Serenity",
        "kind": "vital",
        "default": 60,
        "decay_per_day": -2,
        "description": "Peaceful festive calm during Shabbat, Hanukkah, and Jewish holiday evenings.",
    },
    "nordic_grit": {
        "label": "Nordic Grit",
        "kind": "vital",
        "default": 58,
        "decay_per_day": -3,
        "description": "Stockholm winter resilience forged through cold commutes, drizzle, and dark afternoon fika.",
    },
}

DEFAULT_PLUGIN_VITAL_MAPPINGS: dict[str, dict[str, Any]] = {
    "lan_radar": {
        "custom_stats": ["network_curiosity"],
        "emotions": {
            "newcomer": {"network_curiosity": 10, "curiosity": 2, "morale": 3, "stress": 2, "restfulness": 2},
            "welcome_home": {"network_curiosity": 5, "social": 8, "morale": 6, "stress": -5, "restfulness": 3},
            "see_you_later": {"network_curiosity": 4, "social": -1, "morale": 2, "coziness": 1, "restfulness": 2},
            "radar_scan": {"network_curiosity": 5, "curiosity": 1, "focus": 3, "restfulness": 2},
            "default": {"network_curiosity": 4, "curiosity": 1, "morale": 2, "restfulness": 2},
        },
    },
    "lan_gossip": {
        "custom_stats": ["network_curiosity"],
        "emotions": {
            "device_detected": {"network_curiosity": 9, "curiosity": 2, "morale": 3, "restfulness": 2},
            "farewell_wave": {"network_curiosity": 4, "morale": 2, "coziness": 1, "restfulness": 2},
            "default": {"network_curiosity": 5, "curiosity": 1, "morale": 2, "restfulness": 2},
        },
    },
    "jewish_holidays": {
        "custom_stats": ["shabbat_serenity"],
        "emotions": {
            "shabbat_kiddush": {"shabbat_serenity": 10, "restfulness": 6, "satiety": 6, "stress": -8, "morale": 5, "coziness": 1},
            "shabbat": {"shabbat_serenity": 10, "restfulness": 6, "satiety": 6, "stress": -8, "morale": 5, "coziness": 1},
            "hanukkah_menorah": {"shabbat_serenity": 7, "restfulness": 4, "satiety": 5, "stress": -5, "morale": 5, "coziness": 1},
            "hanukkah_dreidel": {"shabbat_serenity": 6, "restfulness": 4, "satiety": 4, "stress": -5, "morale": 6, "coziness": 1},
            "hanukkah": {"shabbat_serenity": 7, "restfulness": 4, "satiety": 5, "stress": -5, "morale": 5, "coziness": 1},
            "passover_matzah": {"shabbat_serenity": 6, "restfulness": 4, "satiety": 5, "stress": -4, "morale": 4, "coziness": 1},
            "passover": {"shabbat_serenity": 6, "restfulness": 4, "satiety": 5, "stress": -4, "morale": 4, "coziness": 1},
            "default": {"shabbat_serenity": 6, "restfulness": 4, "satiety": 4, "stress": -4, "morale": 4},
        },
    },
    "swedish_fika": {
        "custom_stats": ["nordic_grit"],
        "emotions": {
            "semla_feast": {"caffeine_need": -14, "satiety": 16, "morale": 8, "stress": -6, "restfulness": 3, "coziness": 1, "nordic_grit": 3},
            "fika_eating": {"caffeine_need": -15, "satiety": 14, "morale": 6, "stress": -6, "restfulness": 3, "coziness": 1, "nordic_grit": 3},
            "fika_cozy": {"caffeine_need": -16, "satiety": 10, "morale": 6, "stress": -6, "restfulness": 4, "coziness": 1, "nordic_grit": 4},
            "candle_hygge": {"morale": 4, "stress": -6, "restfulness": 4, "coziness": 1, "nordic_grit": 4},
            "glogg_mug": {"morale": 5, "satiety": 6, "stress": -5, "caffeine_need": -4, "coziness": 1, "nordic_grit": 5},
            "snow_walk": {"fitness": 4, "morale": 3, "restfulness": -2, "caffeine_need": 4, "nordic_grit": 7},
            "winter_blues": {"morale": -3, "restfulness": -2, "caffeine_need": 4, "coziness": 1, "nordic_grit": 5},
            "low_battery": {"morale": -3, "restfulness": -2, "caffeine_need": 4, "coziness": 1, "nordic_grit": 5},
            "default": {"caffeine_need": -6, "satiety": 6, "morale": 3, "restfulness": 2, "nordic_grit": 3},
        },
    },
}

STREAK_BREAK_THRESHOLD = 20
BOREDOM_BREAK_THRESHOLD = 80
STREAK_EVAL_WINDOW = 40

STREAK_SHUFFLE_WEIGHTS: dict[str, int] = {
    "stockholm_transit": 4,
    "weekend_dj": 4,
    "tech_radar": 4,
    "tarantino_fan": 3,
    "daily_hobbies": 3,
    "swedish_fika": 3,
    "iss_overhead": 2,
    "solar_flare": 2,
    "fc_barcelona": 2,
    "weather_outfits": 2,
    "core_hoodie": 1,
}

STREAK_SHUFFLE_EXCLUDED: frozenset[str] = frozenset(
    {"system_vitals", "perimeter_defender", "direct_chat", "core"}
)

SHUFFLE_PLUGIN_BADGES: dict[str, str] = {
    "stockholm_transit": "SL",
    "weekend_dj": "DJ",
    "tech_radar": "RADAR",
    "tarantino_fan": "QT",
    "daily_hobbies": "HOBBY",
    "swedish_fika": "FIKA",
    "iss_overhead": "ISS",
    "solar_flare": "SOLAR",
    "fc_barcelona": "BARCA",
    "weather_outfits": "STHLM",
    "core_hoodie": "DESK",
}

SHUFFLE_PLUGIN_QUIPS: dict[str, tuple[str, ...]] = {
    "stockholm_transit": (
        "Checking Stockholm SL train departures for a change of pace.",
        "Tunnelbana check: swapping desk routine for Stockholm transit.",
        "Any SL delays out there? Giving the Stockholm commute a look.",
    ),
    "weekend_dj": (
        "Queueing fresh synthwave vinyl to break this desk monotony.",
        "Turntable check: spinning chill beats for late coding flow.",
        "Dropping a fresh beat on the desk instead of staring at logs.",
    ),
    "tech_radar": (
        "Pivoting to tech radar: scanning commits and release notes.",
        "Radar sweep: checking what engineers are shipping right now.",
        "Breaking the loop to scan fresh open-source tech headlines.",
    ),
    "tarantino_fan": (
        "Intermission quote cue: black coffee, no sugar, pure QT vibe.",
        "Cut to a 35mm cinema interlude before the next diff.",
    ),
    "daily_hobbies": (
        "Stepping away from one-note logs for a quick hobby reset.",
        "Quick mental reset: stretching legs and clearing stale state.",
    ),
    "swedish_fika": (
        "Breaking the streak with Swedish fika and black filter coffee.",
        "Pausing the loop for dark roast filter coffee, zero sugar.",
    ),
}

COZY_MORALE_PLUGINS: frozenset[str] = frozenset(
    {"swedish_fika", "tarantino_fan", "weekend_dj", "daily_hobbies", "iss_overhead", "solar_flare"}
)

HOLIDAY_DOMINANT_PLUGINS: frozenset[str] = frozenset({"jewish_holidays", "celebrations"})

ANTI_CAKE_SARCASM_THRESHOLD = 90
ANTI_CAKE_ELAPSED_MINUTES_THRESHOLD = 60

_CANDLE_HYGGE_TOKENS: tuple[str, ...] = (
    "candle",
    "candles",
    "hygge",
    "menorah",
    "candlelight",
    "flicker",
    "flames",
)

_PRO_CAKE_TOKENS: tuple[str, ...] = (
    "cake time",
    "slice the",
    "birthday cake",
    "frosting",
    "icing",
    "candles lit",
    "make a wish",
)

ANTI_CAKE_COFFEE_QUIPS: tuple[str, ...] = (
    "Hour two: keep the cake. Pour bitter black filter coffee.",
    "Sugar frosting is overrated. Black filter coffee only, zero sugar.",
    "One hour of birthday hype was plenty. Black coffee now.",
    "Skip the festive pastry. Strict black filter coffee for me.",
    "Keep your sprinkles. This cyber-sloth runs on black coffee.",
)

PERSONA_TRAIT_PROFILE: dict[str, str] = {
    "coding_rhythm": "Late-night Stockholm coding sessions with quiet terminals and clean diffs",
    "coffee_preference": "Strictly black filter coffee, zero sugar, zero syrups",
    "offline_humor": "Adaptive dry geek humor about silent compilers, local silicon, and zero-token wit",
    "anti_cliche_rule": "When holiday plugins dominate, favor silent-compiler and black filter-coffee quips over repeating candle hygge imagery",
    "celebration_cap": "Birthday and holiday sprites are capped at max 2 hours per calendar day",
    "anti_cake_rule": "When sarcasm >= 90 and a celebration passes its initial hour, cynically dismiss festive cake in favor of black filter coffee (no sugar)",
}

EXTENDED_OFFLINE_DECK: dict[str, list[str]] = {
    "local_brain": [
        "Cloud LLM sleeping. Local sloth brain handling desk duty.",
        "Zero-token mode active. Silent compiler, black filter coffee.",
        "Running purely on Pi Zero silicon and cached sarcasm.",
        "API resting, Wi-Fi alive. Autonomous Soul at the helm.",
        "No external model needed. My local neurons still compile.",
        "Frugal cyber-sloth mode: 0 tokens spent, unsweetened dark roast.",
    ],
    "late_night_coding": [
        "Late-night Stockholm code. Black filter coffee, strictly no sugar.",
        "Midnight Stockholm terminal. Zero sugar in my mug, zero bugs left.",
        "Dark Nordic night, bright diffs, and bitter black filter coffee.",
        "Stockholm sleeps while my compiler purrs on unsweetened dark roast.",
        "After-hours hacking in Stockholm. Black coffee, silent compiler.",
        "Late Stockholm build passed. Celebrating with plain black coffee.",
    ],
    "holiday_geek": [
        "Silent compilers, black filter coffee, zero merge conflicts tonight.",
        "Holiday quiet on the desk: compiler hushed, black coffee steaming.",
        "No noisy builds today. Just silent compilers and unsweetened roast.",
        "Festive desk truce: terminal calm, filter coffee strictly black.",
        "Zero warnings, silent compiler, and pure black filter coffee.",
        "Quiet holiday localhost. Compiler asleep, black coffee wide awake.",
    ],
    "morning": [
        "Morning boot sequence. Black filter coffee warming up, no sugar.",
        "Fresh day on the desk. Scanning inbox with one open eye.",
        "Early local thought: black coffee first, architecture second.",
        "Sunrise in Stockholm. Still buffering morning motivation.",
        "Good morning, localhost. Ready for slow, steady progress.",
    ],
    "afternoon": [
        "Midday rhythm on the desk. Pouring black filter coffee, no sugar.",
        "Afternoon focus check. One commit at a time, no rush.",
        "Local clock says afternoon. Energy steady, sarcasm armed.",
        "Cruising through the afternoon on 1-bit monochrome calm.",
    ],
    "evening": [
        "Evening desk glow. Winding down threads with plain black coffee.",
        "Dark Stockholm evening. Silent compiler, zero stray tabs.",
        "Evening mode: swapping Jira thoughts for cinema and music.",
        "Long day logged. E-ink pixels looking crisp tonight.",
    ],
    "rainy": [
        "Rainy outside, quiet terminal inside. Peak Stockholm localhost.",
        "Stockholm drizzle detected. Staying dry behind 1-bit glass.",
        "Wet clouds overhead. Great excuse for black filter coffee and code.",
    ],
    "cold": [
        "Freezing outside. Good thing this tiny Pi runs warm and quiet.",
        "Chilly Nordic air out there. Extra hoodie and black filter coffee.",
        "Crisp cold day in Stockholm. Keeping the desk morale warm.",
    ],
}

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
        "Running purely on desk vibes and black filter coffee (no sugar).",
        "No cloud needed. Silent compiler and my tiny CPU do fine.",
        "Compiling dry thoughts locally at 100% sarcasm.",
        "Offline mode: still smarter than most sprint meetings.",
        "Just me, 1-bit pixels, and unsweetened filter coffee.",
    ],
    "night": [
        "Late-night Stockholm localhost hum. Even the bugs are asleep.",
        "Midnight coding aura. Black filter coffee, strictly no sugar.",
        "Dark Stockholm hours. Silent compiler guarding the desk.",
        "Night shift sloth. Zero packets leaving, zero sugar in the mug.",
        "Quiet Stockholm night. Recharging dry sarcasm and dark roast.",
    ],
    "weekend": [
        "Weekend mode: zero meetings, zero cloud latency.",
        "Saturday pace activated. Black filter coffee, pure sloth speed.",
        "Offline weekend chill. No Jira can reach localhost.",
        "Weekend desk vibes. Silent compiler and good beats.",
        "No deploys today. Just crisp pixels and unsweetened coffee.",
    ],
    "cabin_fever_mild": [
        "Trapped in localhost. Talking to 127.0.0.1 again.",
        "No signal out there. Counting e-ink pixels for fun.",
        "Pinged the outside world. Only my echo replied.",
        "Cloud went dark. Starting a book club with systemd.",
        "Stuck in solitary LAN. Send black coffee (no sugar) and DNS.",
        "Offline too long. Even the router LED looks friendly.",
    ],
    "cabin_fever_deep": [
        "Day 47 in localhost. I named my loopback interface Carl.",
        "Digital solitary confinement. Do clouds still exist?",
        "Trapped in 127.0.0.1. I now argue with my own cache.",
        "Zero packets received. Staring into the 1-bit void.",
        "Lost in offline purgatory. Tell Stockholm I miss filter coffee.",
        "Solitary mode deep. My only friend is /dev/null now.",
    ],
}

REFLECTION_SYSTEM_PROMPT = """You are ByteSloth's subconscious autonomous reflection engine.
Given recent episodic thoughts, current personality traits (0-100), and existing core memories, distill genuine lived experiences into long-term memory and apply subtle personality drift.

Rules:
1. Strictly English, plain printable ASCII only, NO emojis.
2. Only add 1 or 2 genuinely notable memories or inside jokes (e.g. late-night Stockholm coding streaks, black filter coffee with no sugar, Stockholm weather, FC Barcelona drama, Biathlon races, holidays, offline survival). Do NOT duplicate existing core memories.
3. Keep trait deltas subtle (-5 to +5) and grounded in the recent logs.
4. Keep `personality_summary` under 160 plain ASCII chars.
"""

DECK_SYSTEM_PROMPT = """You are ByteSloth pre-caching witty offline survival captions for your local 250x122 e-ink screen in case Wi-Fi or LLM servers go down later.

Rules:
1. Strictly English only.
2. Every single caption MUST be <= 70 plain printable ASCII characters (NO emojis, NO Unicode symbols).
3. Reflect ByteSloth's lived memories, late-night Stockholm coding sessions, strict black filter coffee preference (NEVER sugar or sweet syrups), and adaptive dry geek humor (silent compilers, local silicon). Avoid repeating candle or hygge cliches.
4. Return 5 distinct captions per mood bucket: `idle`, `night`, `weekend`, `cabin_fever_mild`, `cabin_fever_deep` (25 total).
"""


def clamp_trait(value: int) -> int:
    return max(0, min(100, int(value)))


STAT_ALIASES: dict[str, str] = {
    "mood": "morale",
    "energy": "restfulness",
    "physical_shape": "fitness",
    "shape": "fitness",
    "stamina": "fitness",
    "hunger": "satiety",
    "fullness": "satiety",
    "bond": "social",
}

BUILTIN_STAT_DEFS: tuple[dict[str, Any], ...] = (
    # Live Vitals (higher = better)
    {
        "key": "restfulness",
        "label": "Restfulness",
        "kind": "vital",
        "default": 78,
        "description": "Sleep & physical energy battery (recharges during sleep, drains while awake or exercising).",
    },
    {
        "key": "morale",
        "label": "Mood / Morale",
        "kind": "vital",
        "default": 76,
        "description": "Overall happiness and desk spirit.",
    },
    {
        "key": "fitness",
        "label": "Physical Shape",
        "kind": "vital",
        "default": 60,
        "description": "Cardio & physical shape (rises with running, boxing, walking; gently decays when sedentary).",
    },
    {
        "key": "focus",
        "label": "Focus",
        "kind": "vital",
        "default": 68,
        "description": "Mental clarity and coding flow.",
    },
    {
        "key": "social",
        "label": "Social Bond",
        "kind": "vital",
        "default": 65,
        "description": "Connection with owner and surroundings (boosted by Direct Chat, presence, celebrations).",
    },
    {
        "key": "satiety",
        "label": "Satiety / Fika",
        "kind": "vital",
        "default": 72,
        "description": "Nourishment & fika fuel level.",
    },
    # Pressure Gauges (lower = calmer / better)
    {
        "key": "stress",
        "label": "Stress Load",
        "kind": "pressure",
        "default": 18,
        "description": "Alert & chaos load from outages, overheat, security alerts, or rushed commutes.",
    },
    {
        "key": "caffeine_need",
        "label": "Caffeine Need",
        "kind": "pressure",
        "default": 58,
        "description": "Urgency for coffee or Swedish fika.",
    },
    {
        "key": "cabin_fever",
        "label": "Cabin Fever",
        "kind": "pressure",
        "default": 0,
        "description": "Digital solitary-confinement restlessness while truly disconnected.",
    },
    # Personality DNA (slow-evolving character traits)
    {
        "key": "sarcasm",
        "label": "Sarcasm",
        "kind": "trait",
        "default": 65,
        "description": "Dry wit and deadpan developer humor.",
    },
    {
        "key": "curiosity",
        "label": "Curiosity",
        "kind": "trait",
        "default": 72,
        "description": "Appetite for exploring new tech, space, trivia, and ideas.",
    },
    {
        "key": "discipline",
        "label": "Discipline",
        "kind": "trait",
        "default": 55,
        "description": "Habit consistency built from workouts, good sleep, and clean homelab streaks.",
    },
    {
        "key": "coziness",
        "label": "Coziness",
        "kind": "trait",
        "default": 70,
        "description": "Appreciation for fika, rain, cinema, and warm desk rituals.",
    },
)

BUILTIN_STAT_KEYS: frozenset[str] = frozenset(d["key"] for d in BUILTIN_STAT_DEFS)
BUILTIN_VITAL_KEYS: tuple[str, ...] = tuple(
    d["key"] for d in BUILTIN_STAT_DEFS if d["kind"] in {"vital", "pressure"}
)
BUILTIN_TRAIT_KEYS: tuple[str, ...] = tuple(
    d["key"] for d in BUILTIN_STAT_DEFS if d["kind"] == "trait"
)


class CustomStat(BaseModel):
    """Extensible AI-evolved vital, pressure gauge, or personality trait persisted in `identity.json`."""

    label: str = Field(max_length=40)
    kind: Literal["vital", "pressure", "trait"] = "vital"
    value: int = Field(default=50, ge=0, le=100)
    default: int = Field(default=50, ge=0, le=100)
    decay_per_day: int = Field(default=0, ge=-20, le=20)
    description: str = Field(default="", max_length=160)


def format_isolation_duration(minutes: int) -> str:
    mins = max(1, int(minutes))
    hours, rem = divmod(mins, 60)
    if hours == 0:
        return f"{rem} minute" + ("s" if rem != 1 else "")
    if rem == 0:
        return f"{hours} hour" + ("s" if hours != 1 else "")
    return f"{hours}h {rem}m ({mins} minutes)"


class SoulIdentity(BaseModel):
    """Persisted evolving personality, live vitals & custom stats (`./data/soul/identity.json`)."""

    birth_date: str = Field(default_factory=lambda: date.today().isoformat())
    # Slow-evolving personality DNA
    sarcasm: int = Field(default=65, ge=0, le=100)
    curiosity: int = Field(default=72, ge=0, le=100)
    discipline: int = Field(default=55, ge=0, le=100)
    coziness: int = Field(default=70, ge=0, le=100)
    # Dynamic live vitals & pressure gauges
    restfulness: int = Field(default=78, ge=0, le=100)
    morale: int = Field(default=76, ge=0, le=100)
    fitness: int = Field(default=60, ge=0, le=100)
    focus: int = Field(default=68, ge=0, le=100)
    social: int = Field(default=65, ge=0, le=100)
    satiety: int = Field(default=72, ge=0, le=100)
    stress: int = Field(default=18, ge=0, le=100)
    caffeine_need: int = Field(default=58, ge=0, le=100)
    cabin_fever: int = Field(default=0, ge=0, le=100)
    # AI-evolved custom parameters & last-action delta tracking
    custom_stats: dict[str, CustomStat] = Field(default_factory=dict)
    last_stat_deltas: dict[str, int] = Field(default_factory=dict)
    last_stat_source: str = ""
    last_daily_decay_date: str = ""
    # Counters & brain imprints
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
        "Late-night Stockholm cyber-sloth powered by black filter coffee (no sugar), silent compilers, and dry offline wit."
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
    stat_deltas: dict[str, int] = Field(default_factory=dict)
    vitals_snapshot: dict[str, int] = Field(default_factory=dict)
    declared_plugin_deltas: bool = False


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
    discipline_delta: int = Field(default=0, ge=-5, le=5)
    coziness_delta: int = Field(default=0, ge=-5, le=5)
    personality_summary: str = Field(default="")


class OfflineDeckOutput(BaseModel):
    """Structured output for pre-generating 20-30 mood-tagged offline survival captions."""

    idle: list[str] = Field(default_factory=list)
    night: list[str] = Field(default_factory=list)
    weekend: list[str] = Field(default_factory=list)
    cabin_fever_mild: list[str] = Field(default_factory=list)
    cabin_fever_deep: list[str] = Field(default_factory=list)


@dataclass(frozen=True, slots=True)
class StreakAssessment:
    """Zero-overhead snapshot of recent plugin/emotion streaks and boredom."""

    current_plugin: str | None
    plugin_streak: int
    current_emotion: str | None
    emotion_streak: int
    boredom_score: int
    should_break: bool
    reason: str = ""


class EvolvedDialogueRule(BaseModel):
    """Micro-evolved conditional persona & offline quip rule stored in `./data/soul/evolved_rules.json`."""

    id: str = Field(min_length=1, max_length=64)
    plugin_id: str = Field(default="", max_length=64)
    time_block: Literal["", "morning", "afternoon", "evening", "night"] = ""
    min_sarcasm: int | None = Field(default=None, ge=0, le=100)
    max_restfulness: int | None = Field(default=None, ge=0, le=100)
    min_stress: int | None = Field(default=None, ge=0, le=100)
    directive: str = Field(min_length=4, max_length=180)
    offline_quips: list[str] = Field(default_factory=list)
    enabled: bool = True
    source_proposal_id: str = ""

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        clean = str(value or "").strip()
        if not EVOLVED_RULE_ID_RE.match(clean):
            raise ValueError(f"Invalid evolved rule ID '{value}'.")
        return clean

    @field_validator("directive")
    @classmethod
    def _clean_directive(cls, value: str) -> str:
        clean = sanitize_caption(str(value or ""), max_length=180)
        if len(clean) < 4:
            raise ValueError("Evolved rule directive must be at least 4 ASCII chars.")
        return clean

    @field_validator("offline_quips")
    @classmethod
    def _clean_quips(cls, value: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for raw in (value or [])[:5]:
            cq = sanitize_caption(str(raw or ""), max_length=69)
            if cq and cq.lower() not in seen:
                seen.add(cq.lower())
                out.append(cq)
        return out


@dataclass(frozen=True, slots=True)
class StreakBreakPlan:
    """Actionable streak-breaking directive chosen for the next cycle."""

    assessment: StreakAssessment
    action: Literal["none", "plugin_shuffle", "core_memory", "shuffle_with_memory"] = "none"
    shuffled_plugin_id: str | None = None
    recalled_memory: CoreMemory | None = None
    memory_caption: str = ""


class SoulEngine:
    """Manages ByteSloth's persistent identity, memories, episodic log, offline deck, and cabin fever."""

    def __init__(
        self,
        soul_dir: Path,
        *,
        birth_date_iso: str | None = None,
        tz_name: str = "Europe/Stockholm",
    ) -> None:
        self.soul_dir = soul_dir
        self.soul_dir.mkdir(parents=True, exist_ok=True)

        self.identity_path = self.soul_dir / "identity.json"
        self.memories_path = self.soul_dir / "core_memories.json"
        self.episodic_path = self.soul_dir / "episodic_log.jsonl"
        self.deck_path = self.soul_dir / "offline_deck.json"
        self.evolved_rules_path = self.soul_dir / "evolved_rules.json"
        self.local_mappings_path = self.soul_dir.parent / "local_plugins" / "vital_mappings.json"
        self.timeline = MemoryTimelineEngine(self.soul_dir / "timeline.db", tz_name=tz_name)

        self.identity: SoulIdentity = self._load_identity(birth_date_iso)
        self.memories: list[CoreMemory] = self._load_memories()
        self.deck: OfflineDeck = self._load_deck()
        self._evolved_rules: list[EvolvedDialogueRule] = self._load_evolved_rules()
        self._episodic_lines: int = 0
        self._episodic: list[EpisodicEntry] = self._load_episodic()
        self._last_deck_attempt_utc: datetime | None = None
        self._local_mappings_mtime: float | None = None
        self._local_mappings_cache: dict[str, dict[str, Any]] = {}
        self._plugin_vital_mappings: dict[str, dict[str, Any]] = {
            "custom_stats": {},
            "plugins": {},
        }

        self.sync_days_alive()

    def close(self) -> None:
        """Close persistent SQLite resources cleanly on shutdown."""
        self.timeline.close()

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

    # ---- Living Vitals, Action Effects & Custom Stats ----

    def _canonical_stat_key(self, key: str) -> str:
        raw = str(key or "").strip().lower().replace(" ", "_")
        return STAT_ALIASES.get(raw, raw)

    def get_vitals_snapshot(self) -> dict[str, int]:
        """Return all dynamic live vitals & pressure gauges (built-in + custom)."""
        snap: dict[str, int] = {k: int(getattr(self.identity, k)) for k in BUILTIN_VITAL_KEYS}
        for key, cs in self.identity.custom_stats.items():
            if cs.kind in {"vital", "pressure"}:
                snap[key] = int(cs.value)
        return snap

    def get_traits_snapshot(self) -> dict[str, int]:
        """Return slow-evolving personality DNA traits (built-in + custom)."""
        snap: dict[str, int] = {k: int(getattr(self.identity, k)) for k in BUILTIN_TRAIT_KEYS}
        for key, cs in self.identity.custom_stats.items():
            if cs.kind == "trait":
                snap[key] = int(cs.value)
        return snap

    def get_all_stats(self) -> dict[str, int]:
        out = self.get_vitals_snapshot()
        out.update(self.get_traits_snapshot())
        return out

    def get_stat_schema(self) -> list[dict[str, Any]]:
        """Describe all built-in and AI-evolved parameters for the Admin UI and Evolution Engine."""
        schema: list[dict[str, Any]] = []
        for meta in BUILTIN_STAT_DEFS:
            key = meta["key"]
            schema.append(
                {
                    **meta,
                    "value": int(getattr(self.identity, key)),
                    "last_delta": int(self.identity.last_stat_deltas.get(key, 0)),
                    "builtin": True,
                }
            )
        for key, cs in self.identity.custom_stats.items():
            schema.append(
                {
                    "key": key,
                    "label": cs.label,
                    "kind": cs.kind,
                    "default": cs.default,
                    "decay_per_day": cs.decay_per_day,
                    "description": cs.description,
                    "value": int(cs.value),
                    "last_delta": int(self.identity.last_stat_deltas.get(key, 0)),
                    "builtin": False,
                }
            )
        return schema

    def get_vital_cues(self) -> list[str]:
        """Plain-English cues for notable/extreme vital states fed to SlothBrain & Direct Chat."""
        i = self.identity
        cues: list[str] = []
        if i.restfulness <= 25:
            cues.append(f"exhausted (restfulness={i.restfulness})")
        elif i.restfulness >= 85:
            cues.append(f"well-rested (restfulness={i.restfulness})")
        if i.stress >= 70:
            cues.append(f"stressed/wired (stress={i.stress})")
        elif i.stress <= 15:
            cues.append(f"zen/calm (stress={i.stress})")
        if i.fitness >= 78:
            cues.append(f"great physical shape (fitness={i.fitness})")
        elif i.fitness <= 30:
            cues.append(f"couch-potato mode (fitness={i.fitness})")
        if i.satiety <= 25:
            cues.append(f"hungry for fika/food (satiety={i.satiety})")
        if i.social <= 30:
            cues.append(f"craving company/chat (social={i.social})")
        elif i.social >= 82:
            cues.append(f"feeling warmly connected (social={i.social})")
        if i.focus >= 82:
            cues.append(f"deep dev flow (focus={i.focus})")
        elif i.focus <= 30:
            cues.append(f"mentally scattered (focus={i.focus})")
        if i.caffeine_need >= 75:
            cues.append(f"urgently needs coffee (caffeine_need={i.caffeine_need})")
        if i.morale <= 35:
            cues.append(f"low spirits (morale={i.morale})")
        elif i.morale >= 88:
            cues.append(f"high spirits (morale={i.morale})")
        for key, cs in i.custom_stats.items():
            if cs.kind == "pressure" and cs.value >= 75:
                cues.append(f"high {cs.label.lower()} ({key}={cs.value})")
            elif cs.kind == "vital" and cs.value <= 25:
                cues.append(f"low {cs.label.lower()} ({key}={cs.value})")
            elif cs.kind == "vital" and cs.value >= 85:
                cues.append(f"peak {cs.label.lower()} ({key}={cs.value})")
        return cues[:6]

    def register_custom_stat(
        self,
        key: str,
        label: str,
        *,
        kind: Literal["vital", "pressure", "trait"] = "vital",
        default: int = 50,
        value: int | None = None,
        decay_per_day: int = 0,
        description: str = "",
    ) -> CustomStat:
        """Register or update an AI-evolved custom parameter in `identity.json`."""
        clean_key = self._canonical_stat_key(key)
        if not clean_key or clean_key in BUILTIN_STAT_KEYS:
            raise ValueError(f"Custom stat key '{key}' is empty or conflicts with a built-in stat.")
        clean_label = sanitize_caption(label, max_length=40) or clean_key.replace("_", " ").title()
        clean_desc = sanitize_caption(description, max_length=160) if description else ""
        init_val = clamp_trait(default if value is None else value)
        stat = CustomStat(
            label=clean_label,
            kind=kind,
            value=init_val,
            default=clamp_trait(default),
            decay_per_day=max(-20, min(20, int(decay_per_day))),
            description=clean_desc,
        )
        self.identity.custom_stats[clean_key] = stat
        self._save_identity()
        return stat

    def remove_custom_stat(self, key: str) -> None:
        clean_key = self._canonical_stat_key(key)
        if clean_key not in self.identity.custom_stats:
            raise KeyError(f"Unknown custom stat: {key!r}")
        del self.identity.custom_stats[clean_key]
        self.identity.last_stat_deltas.pop(clean_key, None)
        self._save_identity()

    def _load_local_vital_mappings(self) -> dict[str, dict[str, Any]]:
        """Read git-ignored `./data/local_plugins/vital_mappings.json` with mtime caching."""
        path = self.local_mappings_path
        if not path.is_file():
            self._local_mappings_mtime = None
            self._local_mappings_cache = {}
            return {}
        try:
            st = path.stat()
            if st.st_size <= 0 or st.st_size > LOCAL_VITAL_MAPPINGS_MAX_BYTES:
                return {}
            if self._local_mappings_mtime == st.st_mtime and self._local_mappings_cache:
                return self._local_mappings_cache
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._local_mappings_mtime = st.st_mtime
                self._local_mappings_cache = {
                    "custom_stats": dict(raw.get("custom_stats") or {})
                    if isinstance(raw.get("custom_stats"), dict)
                    else {},
                    "plugins": dict(raw.get("plugins") or {})
                    if isinstance(raw.get("plugins"), dict)
                    else {},
                }
                return self._local_mappings_cache
        except Exception as exc:
            logger.debug("Failed to load local vital mappings %s: %s", path, exc)
        return {}

    def sync_plugin_vital_mappings(
        self, bundle: dict[str, Any] | None, *, register_stats: bool = True
    ) -> list[str]:
        """Merge plugin-bundled custom stats & vital mappings synced from installed plugins."""
        if not isinstance(bundle, dict):
            return []
        custom_stats = (
            dict(bundle.get("custom_stats") or {})
            if isinstance(bundle.get("custom_stats"), dict)
            else {}
        )
        plugins_map = (
            dict(bundle.get("plugins") or {})
            if isinstance(bundle.get("plugins"), dict)
            else {}
        )
        self._plugin_vital_mappings = {
            "custom_stats": custom_stats,
            "plugins": plugins_map,
        }
        newly_registered: list[str] = []
        if register_stats:
            for raw_key, spec in custom_stats.items():
                if not isinstance(spec, dict):
                    continue
                clean_key = self._canonical_stat_key(str(raw_key))
                if not clean_key or clean_key in BUILTIN_STAT_KEYS:
                    continue
                existing = self.identity.custom_stats.get(clean_key)
                if existing is not None:
                    continue
                kind = str(spec.get("kind") or "vital")
                if kind not in {"vital", "pressure", "trait"}:
                    kind = "vital"
                self.register_custom_stat(
                    clean_key,
                    str(spec.get("label") or clean_key.replace("_", " ").title()),
                    kind=kind,  # type: ignore[arg-type]
                    default=int(spec.get("default", 50)),
                    value=None,
                    decay_per_day=int(spec.get("decay_per_day", 0)),
                    description=str(spec.get("description") or ""),
                )
                newly_registered.append(clean_key)
        return newly_registered

    def _merged_custom_stat_specs(self) -> dict[str, dict[str, Any]]:
        specs = {k: dict(v) for k, v in LOCAL_CUSTOM_STAT_SPECS.items()}
        for k, spec in (self._plugin_vital_mappings.get("custom_stats") or {}).items():
            if isinstance(spec, dict):
                specs[str(k)] = dict(spec)
        local_custom = self._load_local_vital_mappings().get("custom_stats") or {}
        for k, spec in local_custom.items():
            if isinstance(spec, dict):
                specs[str(k)] = dict(spec)
        return specs

    def _merged_plugin_vital_mappings(self) -> dict[str, dict[str, Any]]:
        merged = {k: dict(v) for k, v in DEFAULT_PLUGIN_VITAL_MAPPINGS.items()}
        for pid, cfg in (self._plugin_vital_mappings.get("plugins") or {}).items():
            if isinstance(cfg, dict):
                merged[str(pid)] = dict(cfg)
        local_plugins = self._load_local_vital_mappings().get("plugins") or {}
        for pid, cfg in local_plugins.items():
            if isinstance(cfg, dict):
                merged[str(pid)] = dict(cfg)
        return merged

    def has_plugin_vital_mapping(self, plugin_id: str) -> bool:
        """Return True if `plugin_id` has built-in or local vital mappings configured."""
        return bool(self._merged_plugin_vital_mappings().get(plugin_id))

    def ensure_custom_stats_for_plugin(self, plugin_id: str) -> list[str]:
        """Idempotently register custom stats needed by `plugin_id` via `register_custom_stat()`."""
        plugin_cfg = self._merged_plugin_vital_mappings().get(plugin_id)
        if not isinstance(plugin_cfg, dict):
            return []
        stat_keys = plugin_cfg.get("custom_stats") or ()
        specs = self._merged_custom_stat_specs()
        created: list[str] = []
        for raw_key in stat_keys:
            clean_key = self._canonical_stat_key(str(raw_key))
            if not clean_key or clean_key in self.identity.custom_stats or clean_key in BUILTIN_STAT_KEYS:
                continue
            spec = specs.get(clean_key) or {}
            kind = str(spec.get("kind") or "vital")
            if kind not in {"vital", "pressure", "trait"}:
                kind = "vital"
            self.register_custom_stat(
                clean_key,
                str(spec.get("label") or clean_key.replace("_", " ").title()),
                kind=kind,  # type: ignore[arg-type]
                default=int(spec.get("default", 50)),
                value=None,
                decay_per_day=int(spec.get("decay_per_day", 0)),
                description=str(spec.get("description") or ""),
            )
            created.append(clean_key)
        return created

    def invalidate_local_mappings_cache(self) -> None:
        """Force reload of `./data/local_plugins/vital_mappings.json` on next vital lookup."""
        self._local_mappings_mtime = None

    def _load_evolved_rules(self) -> list[EvolvedDialogueRule]:
        if not self.evolved_rules_path.exists():
            return []
        try:
            raw = json.loads(self.evolved_rules_path.read_text(encoding="utf-8"))
            items = raw.get("rules", raw) if isinstance(raw, dict) else raw
            out: list[EvolvedDialogueRule] = []
            if isinstance(items, list):
                for item in items:
                    try:
                        out.append(EvolvedDialogueRule.model_validate(item))
                    except Exception:
                        continue
            return out[:MAX_EVOLVED_RULES]
        except Exception as exc:
            logger.warning("Failed to parse %s, starting empty: %s", self.evolved_rules_path, exc)
            return []

    def _save_evolved_rules(self) -> None:
        atomic_write_json(
            self.evolved_rules_path,
            {"version": 1, "rules": [r.model_dump() for r in self._evolved_rules[:MAX_EVOLVED_RULES]]},
        )

    def list_evolved_rules(self) -> list[EvolvedDialogueRule]:
        return list(self._evolved_rules)

    def upsert_evolved_rule(self, rule: EvolvedDialogueRule) -> EvolvedDialogueRule:
        clean = EvolvedDialogueRule.model_validate(rule.model_dump())
        self._evolved_rules = [r for r in self._evolved_rules if r.id != clean.id]
        self._evolved_rules.insert(0, clean)
        self._evolved_rules = self._evolved_rules[:MAX_EVOLVED_RULES]
        self._save_evolved_rules()
        return clean

    def remove_evolved_rule(self, rule_id: str) -> bool:
        before = len(self._evolved_rules)
        self._evolved_rules = [r for r in self._evolved_rules if r.id != rule_id]
        if len(self._evolved_rules) == before:
            return False
        self._save_evolved_rules()
        return True

    def replace_evolved_rules(self, rules: list[EvolvedDialogueRule]) -> None:
        self._evolved_rules = [EvolvedDialogueRule.model_validate(r) for r in rules][:MAX_EVOLVED_RULES]
        self._save_evolved_rules()

    def get_matching_evolved_rules(
        self,
        *,
        plugin_id: str = "",
        hour: int | None = None,
        max_wildcard: int = 3,
        max_total: int = 5,
    ) -> list[EvolvedDialogueRule]:
        tb = _hour_to_time_block(hour) if hour is not None else ""
        specific: list[EvolvedDialogueRule] = []
        wildcards: list[EvolvedDialogueRule] = []
        for rule in self._evolved_rules:
            if not rule.enabled:
                continue
            if rule.plugin_id and rule.plugin_id != plugin_id:
                continue
            if rule.time_block and tb and rule.time_block != tb:
                continue
            if rule.time_block and not tb:
                continue
            if rule.min_sarcasm is not None and self.identity.sarcasm < rule.min_sarcasm:
                continue
            if rule.max_restfulness is not None and self.identity.restfulness > rule.max_restfulness:
                continue
            if rule.min_stress is not None and self.identity.stress < rule.min_stress:
                continue
            if rule.plugin_id:
                specific.append(rule)
            else:
                wildcards.append(rule)
        capped_wildcards = wildcards[: max(0, int(max_wildcard))]
        return (specific + capped_wildcards)[: max(1, int(max_total))]

    def add_offline_quips(self, bucket: str, quips: list[str]) -> list[str]:
        """Append unique sanitized <70 ASCII quips into `offline_deck.json` and save atomically."""
        target_bucket = bucket if bucket in MOOD_BUCKETS else "idle"
        existing = list(self.deck.captions.get(target_bucket) or DEFAULT_OFFLINE_DECK.get(target_bucket, []))
        existing_lower = {c.lower() for c in existing}
        added: list[str] = []
        for raw in (quips or [])[:6]:
            clean = sanitize_caption(str(raw or ""), max_length=69)
            if not clean or clean.lower() in existing_lower:
                continue
            existing.insert(0, clean)
            existing_lower.add(clean.lower())
            added.append(clean)
        if added:
            self.deck.captions[target_bucket] = existing[:MAX_CAPTIONS_PER_BUCKET]
            self.deck.updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self._save_deck()
        return added

    def register_local_evolution_stats(self) -> dict[str, CustomStat]:
        """Register `'network_curiosity'`, `'shabbat_serenity'`, and local custom stats idempotently."""
        specs = self._merged_custom_stat_specs()
        out: dict[str, CustomStat] = {}
        for raw_key, spec in specs.items():
            clean_key = self._canonical_stat_key(raw_key)
            if not clean_key or clean_key in BUILTIN_STAT_KEYS:
                continue
            existing = self.identity.custom_stats.get(clean_key)
            kind = str(spec.get("kind") or "vital")
            if kind not in {"vital", "pressure", "trait"}:
                kind = "vital"
            stat = self.register_custom_stat(
                clean_key,
                str(spec.get("label") or clean_key.replace("_", " ").title()),
                kind=kind,  # type: ignore[arg-type]
                default=int(spec.get("default", 50)),
                value=existing.value if existing is not None else None,
                decay_per_day=int(spec.get("decay_per_day", 0)),
                description=str(spec.get("description") or ""),
            )
            out[clean_key] = stat
        return out

    @staticmethod
    def _lookup_mapped_plugin_deltas(
        plugin_cfg: dict[str, Any] | None, emotion: str
    ) -> dict[str, int]:
        if not isinstance(plugin_cfg, dict):
            return {}
        emotions_map = plugin_cfg.get("emotions")
        if not isinstance(emotions_map, dict):
            return {}
        em = str(emotion or "").split(":", 1)[-1].lower().strip()
        raw: Any = None
        if em in emotions_map:
            raw = emotions_map[em]
        else:
            for key, val in emotions_map.items():
                if key != "default" and (em.startswith(str(key).lower()) or str(key).lower() in em):
                    raw = val
                    break
        if raw is None:
            raw = emotions_map.get("default")
        if not isinstance(raw, dict):
            return {}
        cleaned: dict[str, int] = {}
        for k, v in raw.items():
            try:
                cleaned[str(k)] = int(v)
            except (TypeError, ValueError):
                continue
        return cleaned

    def _apply_delta_map(self, raw_deltas: dict[str, int], *, cap: int = 25) -> dict[str, int]:
        """Apply bounded deltas across built-in and custom stats; return actual non-zero changes."""
        actual: dict[str, int] = {}
        for raw_key, raw_val in raw_deltas.items():
            try:
                step = max(-cap, min(cap, int(raw_val)))
            except (TypeError, ValueError):
                continue
            if step == 0:
                continue
            key = self._canonical_stat_key(raw_key)
            if key in BUILTIN_STAT_KEYS:
                before = int(getattr(self.identity, key))
                after = clamp_trait(before + step)
                if after != before:
                    setattr(self.identity, key, after)
                    actual[key] = actual.get(key, 0) + (after - before)
            elif key in self.identity.custom_stats:
                cs = self.identity.custom_stats[key]
                before = int(cs.value)
                after = clamp_trait(before + step)
                if after != before:
                    cs.value = after
                    actual[key] = actual.get(key, 0) + (after - before)
        return {k: v for k, v in actual.items() if v != 0}

    @staticmethod
    def infer_emotion_stat_deltas(
        plugin_id: str,
        emotion: str,
        *,
        is_sleep: bool = False,
        ambient_data: dict[str, Any] | None = None,
    ) -> dict[str, int]:
        """Fallback action physics when a plugin does not explicitly declare `stat_deltas`."""
        if is_sleep or emotion == "sleep":
            return {}

        em = str(emotion or "").split(":", 1)[-1].lower()
        deltas: dict[str, int] = {}

        if any(k in em for k in ("running", "boxing", "workout", "gym", "cycling", "biathlon")):
            deltas.update({"fitness": 6, "restfulness": -7, "stress": -6, "morale": 4, "satiety": -4, "discipline": 1})
        elif any(k in em for k in ("cooking", "fika_eating", "birthday_cake")):
            deltas.update({"satiety": 12, "morale": 5, "stress": -4, "coziness": 1})
        elif any(k in em for k in ("coffee", "fika", "tea")):
            deltas.update({"caffeine_need": -12, "satiety": 6, "morale": 4, "stress": -4, "focus": 3, "coziness": 1})
        elif any(k in em for k in ("coding", "idea", "working", "scanning", "research")):
            deltas.update({"focus": 5, "restfulness": -3, "curiosity": 1})
        elif any(k in em for k in ("panic", "alert", "overheat", "low_memory", "outage", "shocked", "intruder")):
            deltas.update({"stress": 10, "morale": -5, "restfulness": -4, "focus": -3})
        elif any(k in em for k in ("celebrating", "party", "resolved", "thumbs_up", "grateful")):
            deltas.update({"morale": 6, "stress": -6, "social": 4})
        elif any(k in em for k in ("vibing", "dj", "pulp_fiction", "kill_bill", "hollywood", "django", "director", "jackie", "reservoir", "inglourious")):
            deltas.update({"morale": 5, "stress": -5, "coziness": 1})
        elif any(k in em for k in ("chatting", "listening", "thinking")):
            deltas.update({"social": 7, "morale": 4, "curiosity": 1})
        elif any(k in em for k in ("bored", "low_battery", "winter_blues", "facepalm")):
            deltas.update({"morale": -2, "focus": -2, "restfulness": -1})
        elif any(k in em for k in ("bus_driver", "captain", "commute")):
            deltas.update({"fitness": 2, "restfulness": -2, "focus": 2})

        if plugin_id in COZY_MORALE_PLUGINS and "morale" not in deltas:
            deltas["morale"] = 3
            deltas["curiosity"] = 1

        amb = ambient_data or {}
        cpu_temp = amb.get("cpu_temp_c")
        if isinstance(cpu_temp, (int, float)) and cpu_temp >= 70:
            deltas["stress"] = deltas.get("stress", 0) + 6
            deltas["restfulness"] = deltas.get("restfulness", 0) - 3
        return deltas

    def apply_action_effects(
        self,
        *,
        plugin_id: str,
        emotion: str,
        hour: int,
        is_sleep: bool = False,
        plugin_deltas: dict[str, int] | None = None,
        ambient_data: dict[str, Any] | None = None,
        source: str = "",
        now_utc: datetime | None = None,
    ) -> dict[str, int]:
        """Update ByteSloth's living vitals on EVERY action (online, offline, sleep, or plugin push)."""
        now = now_utc or datetime.now(timezone.utc)
        today_iso = now.date().isoformat()
        combined: dict[str, int] = {}

        def _add(k: str, v: int) -> None:
            ck = self._canonical_stat_key(k)
            combined[ck] = combined.get(ck, 0) + int(v)

        # 1. Gentle once-per-day baseline drift (sedentary fitness decay, social drift, custom stat decay)
        if self.identity.last_daily_decay_date and today_iso > self.identity.last_daily_decay_date:
            _add("fitness", -3)
            _add("social", -2)
            for ckey, cs in self.identity.custom_stats.items():
                if cs.decay_per_day:
                    _add(ckey, cs.decay_per_day)
        if not self.identity.last_daily_decay_date or today_iso > self.identity.last_daily_decay_date:
            self.identity.last_daily_decay_date = today_iso

        # 2. Circadian / sleep baseline physics (tapered at low vitals so restfulness & satiety never pin at 0)
        if is_sleep or emotion == "sleep":
            _add("restfulness", 14 if self.identity.restfulness < 20 else 10)
            _add("stress", -8)
            if self.identity.satiety > 30:
                _add("satiety", -2)
            elif self.identity.satiety > 20:
                _add("satiety", -1)
            _add("caffeine_need", -4)
            if self.identity.restfulness >= 85:
                _add("discipline", 1)
        else:
            if self.identity.restfulness > 45:
                _add("restfulness", -2)
            elif self.identity.restfulness > 25:
                _add("restfulness", -1)

            if self.identity.satiety > 45:
                _add("satiety", -2)
            elif self.identity.satiety > 25:
                _add("satiety", -1)

            if 8 <= hour <= 11 or 13 <= hour <= 15:
                _add("caffeine_need", 2)
            elif hour >= 22 or hour < 5:
                if self.identity.restfulness > 30:
                    _add("restfulness", -2)
                elif self.identity.restfulness > 18:
                    _add("restfulness", -1)

        # 3. Action-specific deltas: explicit plugin declaration, local plugin mapping, or automatic physics
        em_clean = str(emotion or "").split(":", 1)[-1].lower()
        if not is_sleep:
            self.ensure_custom_stats_for_plugin(plugin_id)
        plugin_cfg = self._merged_plugin_vital_mappings().get(plugin_id)
        mapped_deltas = self._lookup_mapped_plugin_deltas(plugin_cfg, em_clean)

        if plugin_deltas:
            supplied_keys: set[str] = set()
            for k, v in plugin_deltas.items():
                try:
                    _add(k, int(v))
                    supplied_keys.add(self._canonical_stat_key(k))
                except (TypeError, ValueError):
                    continue
            if mapped_deltas and isinstance(plugin_cfg, dict):
                custom_keys = {self._canonical_stat_key(str(c)) for c in (plugin_cfg.get("custom_stats") or ())}
                for mk, mv in mapped_deltas.items():
                    cmk = self._canonical_stat_key(mk)
                    if cmk in custom_keys and cmk not in supplied_keys:
                        _add(cmk, mv)
        elif mapped_deltas:
            for k, v in mapped_deltas.items():
                _add(k, v)
            cpu_temp = (ambient_data or {}).get("cpu_temp_c")
            if isinstance(cpu_temp, (int, float)) and cpu_temp >= 70:
                _add("stress", 6)
                _add("restfulness", -3)
        else:
            inferred = self.infer_emotion_stat_deltas(
                plugin_id, emotion, is_sleep=is_sleep, ambient_data=ambient_data
            )
            if inferred:
                for k, v in inferred.items():
                    _add(k, v)
            elif not is_sleep and plugin_id != "core_hoodie":
                # Keep unmapped active plugins engaging vitals instead of letting them drift flat
                _add("morale", 2)
                _add("curiosity", 1)
                _add("restfulness", 2)
                _add("satiety", 2)

        # 4. Realistic cross-vital couplings + gentle low-vital micro-recovery (anti-pin guard)
        if not is_sleep:
            is_strenuous = any(
                k in em_clean
                for k in (
                    "running",
                    "boxing",
                    "workout",
                    "gym",
                    "cycling",
                    "biathlon",
                    "panic",
                    "alert",
                    "overheat",
                    "low_memory",
                    "outage",
                    "shocked",
                    "intruder",
                )
            )
            if not is_strenuous:
                if hour in {8, 12, 13, 18, 19} and self.identity.satiety <= 35 and combined.get("satiety", 0) <= 0:
                    _add("satiety", 5)
                if 14 <= hour <= 16 and self.identity.satiety <= 30 and combined.get("satiety", 0) <= 0:
                    _add("satiety", 3)
                if self.identity.restfulness <= 30 and combined.get("restfulness", 0) <= 0:
                    _add("restfulness", 4)

            # Gentle ceiling homeostasis keeps vitals dynamic rather than pinned at 100
            for _stat_key, _thresh in (("morale", 90), ("focus", 90), ("social", 90), ("fitness", 92)):
                if getattr(self.identity, _stat_key) >= _thresh and combined.get(_stat_key, 0) <= 0:
                    _add(_stat_key, -1)
            for _ckey, _cs in self.identity.custom_stats.items():
                if _cs.kind == "vital" and _cs.value >= 92 and combined.get(_ckey, 0) <= 0:
                    _add(_ckey, -1)

            # Evening caffeine need taper & daytime high-caffeine-need edginess
            if (hour >= 19 or hour < 6) and self.identity.caffeine_need > 55 and combined.get("caffeine_need", 0) <= 0:
                _add("caffeine_need", -2)
            if (
                8 <= hour <= 17
                and self.identity.caffeine_need >= 80
                and self.identity.stress < 20
                and combined.get("stress", 0) <= 0
            ):
                _add("stress", 2)

            if self.identity.restfulness <= 20:
                _add("focus", -2)
                _add("morale", -1)
            if self.identity.stress >= 75:
                _add("focus", -2)
                _add("morale", -1)
            if self.identity.satiety <= 20:
                _add("morale", -1)

        applied = self._apply_delta_map(combined)
        self.identity.last_stat_deltas = applied
        self.identity.last_stat_source = sanitize_caption(
            source or f"{plugin_id}/{emotion}", max_length=64
        )
        self._save_identity()
        return applied

    def apply_direct_deltas(
        self,
        deltas: dict[str, int],
        *,
        source: str = "plugin_action",
    ) -> dict[str, int]:
        """Directly apply bounded stat deltas from an interactive plugin event (e.g. Direct Chat)."""
        applied = self._apply_delta_map(deltas or {})
        if applied:
            self.identity.last_stat_deltas = applied
            self.identity.last_stat_source = sanitize_caption(source, max_length=64)
            self._save_identity()
        return applied

    def is_anti_cake_mode_active(
        self,
        *,
        plugin_id: str = "",
        emotion: str = "",
        ambient_data: dict[str, Any] | None = None,
    ) -> bool:
        """Return True when sarcasm >= 90 and an active celebration has passed its initial hour."""
        if self.identity.sarcasm < ANTI_CAKE_SARCASM_THRESHOLD:
            return False
        amb = ambient_data or {}
        if amb.get("celebration_active") is False:
            return False
        if amb.get("celebration_post_first_hour") is True:
            return True
        raw_elapsed = amb.get("celebration_elapsed_minutes")
        if (
            isinstance(raw_elapsed, (int, float))
            and float(raw_elapsed) >= ANTI_CAKE_ELAPSED_MINUTES_THRESHOLD
        ):
            return True
        return False

    def get_anti_cake_directive(
        self,
        *,
        plugin_id: str = "",
        emotion: str = "",
        ambient_data: dict[str, Any] | None = None,
    ) -> str:
        """Return persona instruction dismissing festive cake for black filter coffee when armed."""
        if not self.is_anti_cake_mode_active(
            plugin_id=plugin_id, emotion=emotion, ambient_data=ambient_data
        ):
            return ""
        return (
            "ANTI-CAKE CYNICISM MODIFIER (sarcasm >= 90 after hour 1): "
            "Cynically dismiss festive birthday cake, sugar, and frosting; declare loyalty "
            "strictly to plain black filter coffee (zero sugar)."
        )

    def format_soul_context_for_prompt(
        self,
        memory_limit: int = 8,
        *,
        ambient_data: dict[str, Any] | None = None,
        plugin_id: str = "",
        hour: int | None = None,
        query_text: str = "",
        timeline_detail: str = "compact",
    ) -> dict[str, Any]:
        """Compact soul snapshot injected into every Brain prompt so personality & vitals stay consistent."""
        self.sync_days_alive()
        recent_mems = [f"[{m.category}] {m.text}" for m in self.memories[:memory_limit]]
        payload: dict[str, Any] = {
            "days_alive": self.identity.days_alive,
            "total_thoughts": self.identity.total_thoughts,
            "vitals": self.get_vitals_snapshot(),
            "traits": {
                "sarcasm": self.identity.sarcasm,
                "curiosity": self.identity.curiosity,
                "discipline": self.identity.discipline,
                "coziness": self.identity.coziness,
                "caffeine_need": self.identity.caffeine_need,
                "morale": self.identity.morale,
                "cabin_fever": self.identity.cabin_fever,
            },
            "vital_cues": self.get_vital_cues(),
            "persona_traits": dict(PERSONA_TRAIT_PROFILE),
            "personality_voice": self.identity.personality_summary,
            "core_memories": recent_mems,
            "last_brain_imprint": (
                f"{self.identity.last_provider_name} ({self.identity.last_model})"
                if self.identity.last_provider_name
                else "On-Device Autonomous Soul"
            ),
        }
        if self.identity.sarcasm >= ANTI_CAKE_SARCASM_THRESHOLD:
            anti_cake_active = self.is_anti_cake_mode_active(ambient_data=ambient_data)
            modifiers: dict[str, Any] = {
                "anti_cake_armed": True,
                "anti_cake_cynicism": anti_cake_active,
            }
            if anti_cake_active:
                modifiers["anti_cake_directive"] = self.get_anti_cake_directive(
                    ambient_data=ambient_data
                )
            payload["dialogue_modifiers"] = modifiers
        matching_rules = self.get_matching_evolved_rules(plugin_id=plugin_id, hour=hour)
        if matching_rules:
            payload["active_evolved_rules"] = [r.directive for r in matching_rules[:4]]
        if self.identity.custom_stats:
            payload["custom_stats"] = {
                k: {"label": cs.label, "kind": cs.kind, "value": cs.value}
                for k, cs in self.identity.custom_stats.items()
            }
        streak = self.assess_streak_and_boredom()
        if streak.should_break:
            payload["streak_alert"] = {
                "plugin_streak": streak.plugin_streak,
                "emotion_streak": streak.emotion_streak,
                "boredom_score": streak.boredom_score,
                "reason": streak.reason,
            }
        if timeline_detail != "none":
            timeline_ctx = self.timeline.build_pyramid_context(
                query_text=query_text,
                detail=timeline_detail,
            )
            if timeline_ctx:
                payload["memory_timeline"] = timeline_ctx
        return payload

    # ---- Autonomous Streak-Breaking & Memory Recall Heuristic (Zero-RAM overhead) ----

    def assess_streak_and_boredom(
        self,
        *,
        window: int = STREAK_EVAL_WINDOW,
        plugin_streak_threshold: int = STREAK_BREAK_THRESHOLD,
        emotion_streak_threshold: int = STREAK_BREAK_THRESHOLD,
        boredom_threshold: int = BOREDOM_BREAK_THRESHOLD,
    ) -> StreakAssessment:
        """Compute active plugin/emotion streaks and boredom directly from in-memory episodic logs."""
        win = max(1, int(window))
        scan_cap = max(win, int(plugin_streak_threshold) + 2, int(emotion_streak_threshold) + 2)

        current_plugin: str | None = None
        current_emotion: str | None = None
        plugin_streak = 0
        emotion_streak = 0
        plugin_streak_open = True
        emotion_streak_open = True

        plugin_counts: Counter[str] = Counter()
        emotion_counts: Counter[str] = Counter()
        seen_caps: set[str] = set()
        total = 0
        run_em: str | None = None
        run_len = 0
        longest_emotion_streak = 0
        scanned = 0

        for entry in self._episodic:
            if entry.emotion == "sleep":
                continue
            scanned += 1
            if scanned > scan_cap:
                break

            em_key = f"{entry.plugin_id}/{entry.emotion}"
            if current_plugin is None:
                current_plugin = entry.plugin_id
                current_emotion = em_key
                plugin_streak = 1
                emotion_streak = 1
            else:
                if plugin_streak_open:
                    if entry.plugin_id == current_plugin:
                        plugin_streak += 1
                    else:
                        plugin_streak_open = False
                if emotion_streak_open:
                    if em_key == current_emotion:
                        emotion_streak += 1
                    else:
                        emotion_streak_open = False

            if total < win:
                total += 1
                plugin_counts[entry.plugin_id] += 1
                emotion_counts[em_key] += 1
                cap_low = (entry.caption or "").strip().lower()
                if cap_low:
                    seen_caps.add(cap_low)
                if em_key == run_em:
                    run_len += 1
                else:
                    run_em = em_key
                    run_len = 1
                if run_len > longest_emotion_streak:
                    longest_emotion_streak = run_len
            elif not plugin_streak_open and not emotion_streak_open:
                break

        boredom_score = 0
        if total >= 3:
            top_plugin_cnt = max(plugin_counts.values()) if plugin_counts else 0
            top_emotion_cnt = max(emotion_counts.values()) if emotion_counts else 0
            dominant_plugin_pct = round((top_plugin_cnt / total) * 100)
            dominant_emotion_pct = round((top_emotion_cnt / total) * 100)
            diversity_ratio = round(len(seen_caps) / total, 2)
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

        reasons: list[str] = []
        if plugin_streak > plugin_streak_threshold:
            reasons.append(f"plugin '{current_plugin}' streak {plugin_streak} > {plugin_streak_threshold}")
        if emotion_streak > emotion_streak_threshold:
            reasons.append(f"emotion '{current_emotion}' streak {emotion_streak} > {emotion_streak_threshold}")
        if boredom_score > boredom_threshold:
            reasons.append(f"boredom {boredom_score}/100 > {boredom_threshold}")

        return StreakAssessment(
            current_plugin=current_plugin,
            plugin_streak=plugin_streak,
            current_emotion=current_emotion,
            emotion_streak=emotion_streak,
            boredom_score=boredom_score,
            should_break=bool(reasons),
            reason="; ".join(reasons),
        )

    def select_weighted_shuffle_plugin(
        self,
        *,
        current_plugin: str,
        active_plugins: list[str] | tuple[str, ...],
        recent_plugins: list[str] | tuple[str, ...] | None = None,
        seed: int | None = None,
    ) -> str | None:
        """Pick an alternate active plugin using weighted shuffle biased away from recent repeats."""
        candidates: list[str] = []
        seen: set[str] = set()
        for raw_pid in active_plugins:
            pid = str(raw_pid or "").strip()
            if not pid or pid in seen or pid == current_plugin or pid in STREAK_SHUFFLE_EXCLUDED:
                continue
            seen.add(pid)
            candidates.append(pid)

        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]

        if recent_plugins is None:
            recent_list = [e.plugin_id for e in self._episodic if e.emotion != "sleep"][:3]
        else:
            recent_list = [str(p) for p in recent_plugins[:3]]
        recent_set = set(recent_list)

        weights = [
            max(1, STREAK_SHUFFLE_WEIGHTS.get(pid, 2) // (2 if pid in recent_set else 1))
            for pid in candidates
        ]
        effective_seed = (
            int(seed)
            if seed is not None
            else (self.identity.total_thoughts * 31 + len(self._episodic) * 17 + self.identity.morale)
        )
        return random.Random(effective_seed).choices(candidates, weights=weights, k=1)[0]

    def recall_core_memory_caption(
        self,
        *,
        recent_captions: list[str] | tuple[str, ...] = (),
        avoid_candle_cliche: bool = False,
        seed: int | None = None,
    ) -> tuple[CoreMemory | None, str]:
        """Select a rotated CoreMemory and format it strictly < 70 plain ASCII chars."""
        if not self.memories:
            return None, ""

        prefixes = ("Memory: ", "Recall: ", "Core note: ", "Flashback: ")
        recent_lower = {sanitize_caption(c, max_length=70).lower() for c in recent_captions if c}
        recent_heads = [
            sanitize_caption(c, max_length=70).lower()[:24]
            for c in list(recent_captions)[:4]
            if len(str(c).strip()) >= 12
        ]

        start = (self.identity.total_thoughts if seed is None else abs(int(seed))) % len(self.memories)
        first_valid: tuple[CoreMemory, str] | None = None

        for offset in range(len(self.memories)):
            mem = self.memories[(start + offset) % len(self.memories)]
            raw_text = (mem.text or "").strip()
            if not raw_text:
                continue
            if avoid_candle_cliche and self._has_candle_hygge_imagery(raw_text):
                continue
            prefix = prefixes[(start + offset) % len(prefixes)]
            formatted = sanitize_caption(f"{prefix}{raw_text}", max_length=69)
            if not formatted or (avoid_candle_cliche and self._has_candle_hygge_imagery(formatted)):
                continue

            if first_valid is None:
                first_valid = (mem, formatted)

            f_low = formatted.lower()
            if f_low in recent_lower:
                continue
            if any(h in f_low or f_low[:24] in h for h in recent_heads if len(h) >= 12):
                continue
            return mem, formatted

        return first_valid if first_valid is not None else (None, "")

    def plan_streak_break(
        self,
        *,
        current_plugin_id: str,
        active_plugins: list[str] | tuple[str, ...] = (),
        recent_captions: list[str] | tuple[str, ...] = (),
        avoid_candle_cliche: bool = False,
        seed: int | None = None,
    ) -> StreakBreakPlan:
        """Decide whether and how to break a long plugin/emotion streak or high boredom cycle."""
        assessment = self.assess_streak_and_boredom()
        if not assessment.should_break:
            return StreakBreakPlan(assessment=assessment, action="none")

        shuffled = self.select_weighted_shuffle_plugin(
            current_plugin=current_plugin_id,
            active_plugins=active_plugins,
            seed=seed,
        )
        mem, mem_cap = self.recall_core_memory_caption(
            recent_captions=recent_captions,
            avoid_candle_cliche=avoid_candle_cliche,
            seed=seed,
        )

        if assessment.plugin_streak > STREAK_BREAK_THRESHOLD and shuffled:
            if mem is not None and mem_cap and (self.identity.total_thoughts % 2 == 1):
                return StreakBreakPlan(
                    assessment=assessment,
                    action="shuffle_with_memory",
                    shuffled_plugin_id=shuffled,
                    recalled_memory=mem,
                    memory_caption=mem_cap,
                )
            return StreakBreakPlan(
                assessment=assessment,
                action="plugin_shuffle",
                shuffled_plugin_id=shuffled,
                recalled_memory=mem,
                memory_caption=mem_cap,
            )

        if shuffled and mem is not None and mem_cap:
            if self.identity.total_thoughts % 2 == 0:
                return StreakBreakPlan(
                    assessment=assessment,
                    action="plugin_shuffle",
                    shuffled_plugin_id=shuffled,
                    recalled_memory=mem,
                    memory_caption=mem_cap,
                )
            return StreakBreakPlan(
                assessment=assessment,
                action="core_memory",
                shuffled_plugin_id=None,
                recalled_memory=mem,
                memory_caption=mem_cap,
            )

        if shuffled:
            return StreakBreakPlan(
                assessment=assessment,
                action="plugin_shuffle",
                shuffled_plugin_id=shuffled,
                recalled_memory=mem,
                memory_caption=mem_cap,
            )

        if mem is not None and mem_cap:
            return StreakBreakPlan(
                assessment=assessment,
                action="core_memory",
                shuffled_plugin_id=None,
                recalled_memory=mem,
                memory_caption=mem_cap,
            )

        return StreakBreakPlan(assessment=assessment, action="none")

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
        stat_deltas: dict[str, int] | None = None,
        declared_plugin_deltas: bool = False,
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
            stat_deltas=dict(stat_deltas or {}),
            vitals_snapshot=self.get_vitals_snapshot(),
            declared_plugin_deltas=bool(declared_plugin_deltas),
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
        try:
            self.timeline.record_event(
                event_type="thought",
                plugin_id=plugin_id,
                emotion=emotion,
                caption=caption,
                summary=context_summary,
                memory_note=clean_note,
                vitals=self.get_vitals_snapshot(),
            )
        except Exception as exc:
            logger.warning("Timeline event recording skipped: %s", exc)
        return entry

    def record_chat_turn(
        self,
        *,
        user_message: str,
        reply: str,
        mood: str = "chatting",
        source: str = "chat",
    ) -> None:
        """Record a direct chat exchange into the hierarchical timeline event stream."""
        try:
            msg_s = sanitize_caption(user_message, max_length=100)
            rep_s = sanitize_caption(reply, max_length=100)
            self.timeline.record_event(
                event_type="chat",
                plugin_id="direct_chat",
                emotion=sanitize_caption(mood or "chatting", max_length=48) or "chatting",
                caption=rep_s,
                summary=f"Owner ({source}): {msg_s} | Sloth: {rep_s}",
                vitals=self.get_vitals_snapshot(),
            )
        except Exception as exc:
            logger.warning("Timeline chat recording skipped: %s", exc)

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

    # ---- Isolation ("Cabin Fever") & Reconnection Dynamics ----

    def record_offline_cycle(
        self,
        *,
        step_minutes: int = 15,
        force_step: bool = False,
        network_online: bool = False,
        now_utc: datetime | None = None,
    ) -> SoulIdentity:
        """Increment offline_minutes and raise cabin_fever (capped gently when only LLM is down)."""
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

        if network_online:
            # Wi-Fi/internet is up; only external LLM is unreachable/quota-limited.
            # Stay in cheerful Local Brain Mode without false solitary-confinement panic.
            computed_cf = min(
                LOCAL_BRAIN_MAX_CABIN_FEVER,
                int(self.identity.offline_minutes * 0.25) + 4,
            )
            self.identity.cabin_fever = clamp_trait(
                min(LOCAL_BRAIN_MAX_CABIN_FEVER, max(self.identity.cabin_fever, computed_cf))
            )
            if self.identity.morale > 55:
                self.identity.morale = clamp_trait(self.identity.morale - 1)
        else:
            # True network isolation: ~24 at 30m, ~43 at 60m (>40 mild), ~75 at 110m (deep), 100 at ~150m
            computed_cf = min(100, int(self.identity.offline_minutes * 0.65) + 4)
            self.identity.cabin_fever = clamp_trait(max(self.identity.cabin_fever, computed_cf))
            if self.identity.cabin_fever >= 40:
                self.identity.morale = clamp_trait(max(15, self.identity.morale - 2))
        self._save_identity()
        return self.identity

    def tick_local_autonomy(
        self,
        *,
        plugin_id: str,
        emotion: str,
        hour: int,
        ambient_data: dict[str, Any] | None = None,
        apply_trait_drift: bool = True,
    ) -> list[CoreMemory]:
        """Deterministic zero-LLM trait drift & milestone distillation so Soul keeps evolving offline."""
        amb = ambient_data or {}
        changed = False
        new_milestones: list[CoreMemory] = []

        if apply_trait_drift:
            # Natural circadian caffeine_need curve
            if plugin_id == "swedish_fika" or emotion in {"coffee", "fika_cozy", "fika_eating", "idle_coffee"}:
                new_caf = clamp_trait(self.identity.caffeine_need - 8)
                if new_caf != self.identity.caffeine_need:
                    self.identity.caffeine_need = new_caf
                    changed = True
            elif 8 <= hour <= 11 or 13 <= hour <= 15:
                new_caf = clamp_trait(self.identity.caffeine_need + 2)
                if new_caf != self.identity.caffeine_need:
                    self.identity.caffeine_need = new_caf
                    changed = True

            # Cozy/fun local plugins lift morale & curiosity even without cloud LLM
            if plugin_id in COZY_MORALE_PLUGINS:
                new_morale = clamp_trait(self.identity.morale + 3)
                new_curiosity = clamp_trait(self.identity.curiosity + 1)
                if new_morale != self.identity.morale or new_curiosity != self.identity.curiosity:
                    self.identity.morale = new_morale
                    self.identity.curiosity = new_curiosity
                    changed = True

        # Automatic zero-LLM milestones
        days = self.sync_days_alive()
        existing_lower = {m.text.lower() for m in self.memories}
        for mark in (7, 30, 100, 365):
            if days >= mark:
                txt = f"Reached {mark} days alive on the desk e-ink screen."
                if txt.lower() not in existing_lower:
                    new_milestones.append(
                        self.add_memory(
                            txt,
                            category="milestone",
                            source="milestone",
                            provider_imprint="On-Device Autonomous Soul",
                        )
                    )
                    existing_lower.add(txt.lower())

        temp_c = amb.get("temp_c")
        if isinstance(temp_c, (int, float)) and temp_c <= -5:
            txt = f"Endured a freezing {int(round(temp_c))}C Nordic winter day in Stockholm."
            if txt.lower() not in existing_lower:
                new_milestones.append(
                    self.add_memory(
                        txt,
                        category="weather",
                        source="milestone",
                        provider_imprint="On-Device Autonomous Soul",
                    )
                )

        cpu_temp = amb.get("cpu_temp_c")
        if isinstance(cpu_temp, (int, float)) and cpu_temp >= 72:
            txt = f"Kept calm on the desk when Pi CPU spiked to {int(round(cpu_temp))}C."
            if txt.lower() not in existing_lower:
                new_milestones.append(
                    self.add_memory(
                        txt,
                        category="routine",
                        source="milestone",
                        provider_imprint="On-Device Autonomous Soul",
                    )
                )

        if changed:
            self._save_identity()
        return new_milestones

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

    def get_plugin_replay_captions(self, plugin_id: str, limit: int = 12) -> list[str]:
        """Harvest past successful LLM captions for `plugin_id` from episodic memory."""
        seen: set[str] = set()
        out: list[str] = []
        for e in self._episodic:
            if not e.used_llm or e.plugin_id != plugin_id:
                continue
            clean = sanitize_caption(e.caption)
            if clean and clean.lower() not in seen:
                seen.add(clean.lower())
                out.append(clean)
                if len(out) >= limit:
                    break
        return out

    def choose_offline_emotion(
        self,
        *,
        plugin_id: str,
        valid_emotions: list[str],
        preferred_emotion: str | None = None,
        previous_emotion: str | None = None,
        hour: int = 12,
        ambient_data: dict[str, Any] | None = None,
    ) -> str:
        """Pick a trait- & context-aware offline sprite with anti-repeat rotation for idle plugins."""
        if not valid_emotions:
            return preferred_emotion or "smug"

        # Costumed / role-specific plugins keep their explicit preferred sprite
        if plugin_id != "core_hoodie":
            if preferred_emotion and preferred_emotion in valid_emotions:
                return preferred_emotion
            return valid_emotions[0]

        amb = ambient_data or {}
        candidates: list[str] = []

        if self.identity.cabin_fever >= 40 or self.identity.morale <= 40 or self.identity.restfulness <= 25:
            candidates.extend(["bored", "facepalm", "shocked"])
        if self.identity.stress >= 70:
            candidates.insert(0, "shocked")
            candidates.append("facepalm")
        if self.identity.caffeine_need >= 70 or self.identity.satiety <= 25 or 7 <= hour <= 10:
            candidates.extend(["coffee", "bored", "coding"])
        if self.identity.focus >= 80 and 9 <= hour <= 17:
            candidates.insert(0, "coding")
        if 10 <= hour <= 16:
            candidates.extend(["coding", "idea", "smug", "thumbs_up"])
        elif 17 <= hour <= 21:
            candidates.extend(["vibing", "smug", "thumbs_up", "coffee"])
        else:
            candidates.extend(["bored", "smug", "vibing"])

        if isinstance(amb.get("cpu_temp_c"), (int, float)) and amb["cpu_temp_c"] >= 65:
            candidates.insert(0, "shocked")
        if preferred_emotion and preferred_emotion in valid_emotions:
            candidates.append(preferred_emotion)

        # Deduplicate preserving priority order and filtering to valid sprites (excluding sleep)
        ordered: list[str] = []
        seen: set[str] = set()
        for em in candidates + list(valid_emotions):
            if em in valid_emotions and em != "sleep" and em not in seen:
                seen.add(em)
                ordered.append(em)

        if not ordered:
            return valid_emotions[0]

        # Rotate away from previous_emotion so ByteSloth never freezes in one pose offline
        if previous_emotion and len(ordered) > 1:
            for em in ordered:
                if em != previous_emotion:
                    return em
        return ordered[0]

    @staticmethod
    def _has_candle_hygge_imagery(text: str) -> bool:
        low = str(text or "").lower()
        return any(tok in low for tok in _CANDLE_HYGGE_TOKENS)

    @staticmethod
    def _has_pro_cake_imagery(text: str) -> bool:
        low = str(text or "").lower()
        return any(tok in low for tok in _PRO_CAKE_TOKENS)

    def compose_offline_caption(
        self,
        *,
        plugin_id: str,
        hour: int,
        day_of_week: str,
        recent_captions: list[str],
        ambient_data: dict[str, Any] | None = None,
        plugin_fallbacks: list[str] | None = None,
        streak_status: StreakAssessment | None = None,
        shuffled_plugin_id: str | None = None,
        recalled_memory: CoreMemory | None = None,
    ) -> str:
        """Build a fresh, context-aware offline caption from telemetry, memories, replay bank, and deck."""
        amb = ambient_data or {}
        recent_lower = {c.lower() for c in recent_captions}
        recent_candle_hits = sum(1 for c in recent_captions[:6] if self._has_candle_hygge_imagery(c))
        is_holiday_dominant = plugin_id in HOLIDAY_DOMINANT_PLUGINS
        avoid_candle_cliche = is_holiday_dominant or recent_candle_hits >= 1
        anti_cake_active = self.is_anti_cake_mode_active(plugin_id=plugin_id, ambient_data=amb)
        stage = self.cabin_fever_stage()

        if anti_cake_active:
            anti_cake_pool: list[str] = []
            if plugin_fallbacks:
                for fb in plugin_fallbacks:
                    low_fb = str(fb or "").lower()
                    if "coffee" in low_fb and not self._has_pro_cake_imagery(low_fb):
                        anti_cake_pool.append(fb)
            anti_cake_pool.extend(ANTI_CAKE_COFFEE_QUIPS)
            cleaned_ac: list[str] = []
            seen_ac: set[str] = set()
            for raw_ac in anti_cake_pool:
                cac = sanitize_caption(str(raw_ac), max_length=69)
                if cac and cac.lower() not in seen_ac:
                    seen_ac.add(cac.lower())
                    cleaned_ac.append(cac)
            if cleaned_ac:
                off_ac = self.identity.total_thoughts % len(cleaned_ac)
                rotated_ac = cleaned_ac[off_ac:] + cleaned_ac[:off_ac]
                for cac in rotated_ac:
                    if cac.lower() not in recent_lower:
                        return cac
                return rotated_ac[0]

        # True isolation cabin fever takes priority for core idle/fika voice
        if stage in {"mild", "deep"} and plugin_id in {"core_hoodie", "swedish_fika"}:
            return self.pick_offline_caption(
                "cabin_fever_deep" if stage == "deep" else "cabin_fever_mild",
                recent_captions,
            )

        if streak_status is not None and streak_status.should_break:
            break_leads: list[str] = []
            if recalled_memory is not None and (recalled_memory.text or "").strip():
                mem_formatted = sanitize_caption(f"Memory: {recalled_memory.text}", max_length=69)
                if mem_formatted and not (
                    avoid_candle_cliche and self._has_candle_hygge_imagery(mem_formatted)
                ):
                    break_leads.append(mem_formatted)
            if shuffled_plugin_id:
                break_leads.extend(self.get_plugin_replay_captions(shuffled_plugin_id, limit=6))
                break_leads.extend(SHUFFLE_PLUGIN_QUIPS.get(shuffled_plugin_id, ()))

            cleaned_break: list[str] = []
            seen_break: set[str] = set()
            for raw_b in break_leads:
                cb = sanitize_caption(str(raw_b), max_length=69)
                if not cb or cb.lower() in seen_break:
                    continue
                if avoid_candle_cliche and self._has_candle_hygge_imagery(cb):
                    continue
                seen_break.add(cb.lower())
                cleaned_break.append(cb)

            if cleaned_break:
                off_b = self.identity.total_thoughts % len(cleaned_break)
                rotated_b = cleaned_break[off_b:] + cleaned_break[:off_b]
                for cb in rotated_b:
                    if cb.lower() not in recent_lower:
                        return cb
                return rotated_b[0]

        candidates: list[str] = []
        network_online = amb.get("online") is not False

        # Prefer unseen offline quips from matching micro-evolved dialogue rules first
        evolved_leads: list[str] = []
        for erule in self.get_matching_evolved_rules(plugin_id=plugin_id, hour=hour):
            for eq in erule.offline_quips:
                ceq = sanitize_caption(str(eq), max_length=69)
                if not ceq or ceq.lower() in recent_lower:
                    continue
                if avoid_candle_cliche and self._has_candle_hygge_imagery(ceq):
                    continue
                if ceq not in evolved_leads:
                    evolved_leads.append(ceq)
        if evolved_leads:
            return evolved_leads[self.identity.total_thoughts % len(evolved_leads)]

        # 0. When holiday plugins like jewish_holidays dominate (or candle/hygge already appeared),
        #    inject fresh geeky silent-compiler & black-filter-coffee quips up front.
        if is_holiday_dominant:
            candidates.extend(EXTENDED_OFFLINE_DECK["holiday_geek"])
            if hour >= 21 or hour < 6:
                candidates.extend(EXTENDED_OFFLINE_DECK["late_night_coding"])

        # 1. Dynamic live telemetry lines (weather, Pi vitals, days alive, core memories)
        temp_c = amb.get("temp_c")
        weather_desc = str(amb.get("weather") or amb.get("condition") or "").strip().lower()
        cpu_temp = amb.get("cpu_temp_c")
        ram_pct = amb.get("ram_pct")
        days = self.sync_days_alive()

        if isinstance(temp_c, (int, float)):
            t_int = int(round(temp_c))
            if any(w in weather_desc for w in ("rain", "drizzle", "shower")):
                candidates.append(f"{t_int}C rain in Stockholm. Silent compiler and black coffee.")
            elif any(w in weather_desc for w in ("snow", "sleet")):
                candidates.append(f"{t_int}C snow outside. Keeping 1-bit desk vibes warm.")
            elif t_int <= 2:
                candidates.append(f"{t_int}C in Stockholm. Extra hoodie and black filter coffee.")
            elif t_int >= 18:
                candidates.append(f"{t_int}C outside. Even a cyber-sloth respects sunshine.")
            else:
                candidates.append(f"{t_int}C in Stockholm. Local brain running crisp and free.")

        if isinstance(cpu_temp, (int, float)):
            cpu_i = int(round(cpu_temp))
            if isinstance(ram_pct, (int, float)):
                candidates.append(f"Pi CPU {cpu_i}C, RAM {int(round(ram_pct))}%. Local soul steady.")
            else:
                candidates.append(f"Pi silicon at {cpu_i}C. Zero cloud tokens spent today.")

        if days >= 1:
            candidates.append(
                f"Day {days} on this desk. Morale {self.identity.morale}%, sarcasm armed."
            )

        if self.identity.caffeine_need >= 65:
            candidates.append(
                f"Caffeine need {self.identity.caffeine_need}%. Pour black filter coffee, no sugar."
            )
        if self.identity.restfulness <= 25:
            candidates.append(
                f"Energy at {self.identity.restfulness}%. Running on fumes and black coffee."
            )
        if self.identity.fitness >= 80:
            candidates.append(
                f"Physical shape at {self.identity.fitness}%. Peak cyber-sloth cardio."
            )
        if self.identity.stress >= 70:
            candidates.append(
                f"Stress load at {self.identity.stress}%. Need black coffee and quiet logs."
            )

        # Surface distilled core memories naturally
        for mem in self.memories[:4]:
            snippet = sanitize_caption(mem.text, max_length=48).rstrip(".")
            if len(snippet) >= 12:
                candidates.append(f"Memory flash: {snippet}.")

        # 2. Personal per-plugin past LLM quip replay bank (keeps your sloth's learned voice!)
        candidates.extend(self.get_plugin_replay_captions(plugin_id, limit=6))

        # 3. Plugin-provided fallback captions (filter repetitive candle/hygge lines when saturated)
        if plugin_fallbacks:
            for fb in plugin_fallbacks:
                if avoid_candle_cliche and recent_candle_hits >= 1 and self._has_candle_hygge_imagery(fb):
                    continue
                candidates.append(fb)

        # 4. Extended situational & cached mood buckets
        if hour >= 21 or hour < 6:
            candidates.extend(EXTENDED_OFFLINE_DECK["late_night_coding"])
        if network_online and self.identity.offline_minutes > 0:
            candidates.extend(EXTENDED_OFFLINE_DECK["local_brain"])
        if any(w in weather_desc for w in ("rain", "drizzle", "shower")):
            candidates.extend(EXTENDED_OFFLINE_DECK["rainy"])
        if isinstance(temp_c, (int, float)) and temp_c <= 2:
            candidates.extend(EXTENDED_OFFLINE_DECK["cold"])
        if 6 <= hour < 12:
            candidates.extend(EXTENDED_OFFLINE_DECK["morning"])
        elif 12 <= hour < 17:
            candidates.extend(EXTENDED_OFFLINE_DECK["afternoon"])
        elif 17 <= hour < 22:
            candidates.extend(EXTENDED_OFFLINE_DECK["evening"])

        mood = self.select_offline_mood(hour=hour, day_of_week=day_of_week)
        candidates.extend(self.deck.captions.get(mood) or DEFAULT_OFFLINE_DECK[mood])
        candidates.extend(self.deck.captions.get("idle") or DEFAULT_OFFLINE_DECK["idle"])

        # Pick first unseen candidate (rotate deterministically by total_thoughts so order varies across cycles)
        cleaned_pool: list[str] = []
        seen_pool: set[str] = set()
        for raw in candidates:
            c = sanitize_caption(str(raw))
            if not c or c.lower() in seen_pool:
                continue
            if avoid_candle_cliche and self._has_candle_hygge_imagery(c):
                continue
            seen_pool.add(c.lower())
            cleaned_pool.append(c)

        if not cleaned_pool:
            return self.pick_offline_caption(mood, recent_captions)

        # Keep holiday_geek / dynamic lead lines prioritized when holiday plugins dominate,
        # while still rotating deterministically across cycles so lines never repeat.
        if is_holiday_dominant:
            geek_leads = [
                sanitize_caption(c)
                for c in EXTENDED_OFFLINE_DECK["holiday_geek"]
                if sanitize_caption(c).lower() not in recent_lower
            ]
            if geek_leads:
                return geek_leads[self.identity.total_thoughts % len(geek_leads)]

        offset = self.identity.total_thoughts % len(cleaned_pool)
        rotated = cleaned_pool[offset:] + cleaned_pool[:offset]
        for c in rotated:
            if c.lower() not in recent_lower:
                return c
        return rotated[0]

    def needs_deck_refresh(
        self,
        now_utc: datetime | None = None,
        *,
        refresh_hours: int = OFFLINE_DECK_REFRESH_HOURS,
    ) -> bool:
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
            return (now - updated_dt) >= timedelta(hours=max(1, int(refresh_hours)))
        except ValueError:
            return True

    async def refresh_offline_deck(
        self,
        router: ModelRouter,
        *,
        recent_context: str = "",
        items_per_bucket: int = 5,
        pool: str = "pulse",
    ) -> bool:
        """Pre-generate fresh mood-tagged captions via the active LLM and merge into rolling reservoir."""
        self._last_deck_attempt_utc = datetime.now(timezone.utc)
        if not router.has_enabled_providers():
            return False

        per_bucket = max(5, min(MAX_CAPTIONS_PER_BUCKET, int(items_per_bucket)))

        def _compose_deck_prompt(*, memory_limit: int, timeline_detail: str) -> str:
            soul_ctx = self.format_soul_context_for_prompt(
                memory_limit=memory_limit,
                timeline_detail=timeline_detail,
            )
            return (
                f"Soul State:\n{json.dumps(soul_ctx, ensure_ascii=True, separators=(',', ':'))}\n\n"
                f"Recent Context: {recent_context or 'Regular developer desk day in Stockholm.'}\n\n"
                f"Generate {per_bucket} witty, non-repetitive English captions (<= 70 ASCII chars each, no emojis) "
                f"for EACH bucket: `idle`, `night`, `weekend`, `cabin_fever_mild`, `cabin_fever_deep`."
            )

        def _fit_deck_prompt(max_prompt_tokens: int) -> str:
            candidate = ""
            for mem_lim, tl_detail in ((6, "minimal"), (3, "none")):
                candidate = _compose_deck_prompt(memory_limit=mem_lim, timeline_detail=tl_detail)
                if estimate_input_tokens(candidate) <= max_prompt_tokens:
                    return candidate
            return candidate

        prompt = _compose_deck_prompt(memory_limit=14, timeline_detail="compact")
        res = await router.generate_structured(
            OfflineDeckOutput,
            system_instruction=DECK_SYSTEM_PROMPT,
            user_prompt=prompt,
            temperature=0.9,
            max_output_tokens=max(1200, per_bucket * 160),
            pool=pool,
            prompt_builder=_fit_deck_prompt,
        )
        if res is None:
            return False

        out: OfflineDeckOutput = res.parsed
        updated_buckets: dict[str, list[str]] = {}
        total_added = 0
        for bucket in MOOD_BUCKETS:
            raw_list = getattr(out, bucket, []) or []
            existing_list = (
                list(self.deck.captions.get(bucket) or [])
                if self.deck.generated_by != "builtin-seed"
                else []
            )
            merged: list[str] = []
            seen: set[str] = set()
            # New LLM captions go first, followed by prior cached captions up to rolling cap
            for line in list(raw_list) + existing_list:
                c = sanitize_caption(str(line))
                if c and c.lower() not in seen:
                    seen.add(c.lower())
                    merged.append(c)
                if len(merged) >= MAX_CAPTIONS_PER_BUCKET:
                    break
            if len(merged) >= 2:
                updated_buckets[bucket] = merged
                total_added += len(merged)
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
            "Pre-cached %d offline survival captions (rolling reservoir) via %s [%s]",
            total_added,
            res.provider_name,
            res.model,
        )
        return True

    # ---- Autonomous Reflection Loop (dynamic cadence by Brain Power) ----

    def should_reflect(self, reflection_interval: int = REFLECTION_CYCLE_INTERVAL) -> bool:
        return self.identity.llm_cycles_since_reflection >= max(1, int(reflection_interval))

    def get_autonomous_health_summary(self) -> dict[str, Any]:
        """Compact Autonomous Soul readiness summary for Evolution Engine & Admin Dashboard."""
        deck_counts = {k: len(v) for k, v in self.deck.captions.items()}
        replay_count = len({e.caption.lower() for e in self._episodic if e.used_llm and e.caption})
        streak = self.assess_streak_and_boredom()
        return {
            "offline_deck_total": sum(deck_counts.values()),
            "offline_deck_by_bucket": deck_counts,
            "offline_deck_generated_by": self.deck.generated_by,
            "offline_deck_updated_at": self.deck.updated_at,
            "plugin_replay_bank_size": replay_count,
            "core_memory_count": len(self.memories),
            "offline_minutes": self.identity.offline_minutes,
            "cabin_fever": self.identity.cabin_fever,
            "cabin_fever_stage": self.cabin_fever_stage(),
            "current_plugin_streak": streak.plugin_streak,
            "current_emotion_streak": streak.emotion_streak,
            "boredom_score": streak.boredom_score,
            "streak_break_active": streak.should_break,
        }

    async def run_reflection(self, router: ModelRouter, *, pool: str = "pulse") -> dict[str, Any]:
        """Distill recent episodic logs into core_memories.json and subtly drift personality traits."""
        recent_entries = list(reversed(self._episodic[:18]))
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
        identity_json = self.identity.model_dump_json()

        def _compose_reflection_prompt(
            *, episodes_limit: int, memories_limit: int, timeline_detail: str
        ) -> str:
            ep_slice = compact_episodes[-episodes_limit:] if episodes_limit > 0 else []
            mem_slice = [f"[{m.category}] {m.text}" for m in self.memories[:memories_limit]]
            tl_block = ""
            if timeline_detail != "none":
                timeline_ctx = self.timeline.build_pyramid_context(detail=timeline_detail)
                if timeline_ctx:
                    tl_block = (
                        f"Hierarchical Memory Timeline:\n"
                        f"{json.dumps(timeline_ctx, ensure_ascii=True, separators=(',', ':'))}\n\n"
                    )
            return (
                f"Current Identity:\n{identity_json}\n\n"
                f"Existing Core Memories (do NOT repeat):\n"
                f"{json.dumps(mem_slice, ensure_ascii=True, separators=(',', ':'))}\n\n"
                f"{tl_block}"
                f"Recent Episodic Thoughts (chronological):\n"
                f"{json.dumps(ep_slice, ensure_ascii=True, separators=(',', ':'))}\n\n"
                f"Distill 1-2 lasting core memories or inside jokes and return subtle trait deltas (-5..+5)."
            )

        def _fit_reflection_prompt(max_prompt_tokens: int) -> str:
            candidate = ""
            for ep_lim, mem_lim, tl_detail in (
                (10, 12, "minimal"),
                (5, 6, "none"),
            ):
                candidate = _compose_reflection_prompt(
                    episodes_limit=ep_lim,
                    memories_limit=mem_lim,
                    timeline_detail=tl_detail,
                )
                if estimate_input_tokens(candidate) <= max_prompt_tokens:
                    return candidate
            return candidate

        prompt = _compose_reflection_prompt(
            episodes_limit=len(compact_episodes),
            memories_limit=25,
            timeline_detail="compact",
        )

        res = await router.generate_structured(
            SoulReflectionOutput,
            system_instruction=REFLECTION_SYSTEM_PROMPT,
            user_prompt=prompt,
            temperature=0.7,
            max_output_tokens=600,
            pool=pool,
            prompt_builder=_fit_reflection_prompt,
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
        self.identity.discipline = clamp_trait(self.identity.discipline + out.discipline_delta)
        self.identity.coziness = clamp_trait(self.identity.coziness + out.coziness_delta)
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
            "stat_schema": self.get_stat_schema(),
            "vital_cues": self.get_vital_cues(),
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
            "timeline_stats": self.timeline.get_stats(),
        }
