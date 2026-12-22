"""Generic Birthdays & Special Dates plugin configured via Web Admin Dashboard + AI face matching."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.core.persistence import atomic_write_json
from app.core.plugin_base import BasePlugin, PluginContext, Scenario

DEFAULT_MAX_DISPLAY_HOURS = 2.0
HARD_MAX_DISPLAY_HOURS = 2.0
MIN_DISPLAY_MINUTES = 15.0
ANTI_CAKE_AFTER_MINUTES = 60.0
ANTI_CAKE_SARCASM_THRESHOLD = 90

ANTI_CAKE_FALLBACK_CAPTIONS: tuple[str, ...] = (
    "Hour two: keep the birthday cake. Pour black filter coffee.",
    "Frosting is a distraction. I only celebrate with black coffee.",
    "Skip the sugar glaze. Give me bitter black filter coffee.",
    "Cake hype expired after hour one. Back to unsweetened coffee.",
    "No frosting, no candles, just black filter coffee (no sugar).",
)

ROMANTIC_KEYWORDS = (
    "wife",
    "husband",
    "partner",
    "anniversary",
    "wedding",
    "valentine",
    "roses",
    "romantic",
)
WINTER_KEYWORDS = ("christmas", "xmas", "new year", "santa", "holiday")
BIRTHDAY_KEYWORDS = ("birthday", "bday", "b-day", "born", "cake", "party")


def _normalize_mmdd(raw_date: str) -> str:
    text = str(raw_date or "").strip()
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        return text[5:10]
    return text


def _extract_origin_year(item: dict[str, Any]) -> int | None:
    raw_yr = item.get("origin_year")
    if isinstance(raw_yr, int) and 1900 <= raw_yr <= 2200:
        return raw_yr
    full_date = str(item.get("full_date") or item.get("date") or "").strip()
    if len(full_date) >= 4 and full_date[:4].isdigit():
        yr = int(full_date[:4])
        if 1900 <= yr <= 2200:
            return yr
    return None


def resolve_celebration_emotion(
    desc: str,
    saved_emotion: str,
    hour: int,
    valid_sprites: set[str],
) -> str:
    """Resolve the best celebration sprite, rotating birthday_party -> birthday_cake in the afternoon."""
    em = str(saved_emotion or "").strip()
    low = (desc or "").lower()

    if em in valid_sprites:
        # Let generic birthday events showcase both party hat (morning) and lit birthday cake (afternoon+)
        if em == "birthday_party" and hour >= 14 and "birthday_cake" in valid_sprites:
            if not any(k in low for k in ROMANTIC_KEYWORDS) and not any(k in low for k in WINTER_KEYWORDS):
                return "birthday_cake"
        return em

    if any(k in low for k in ROMANTIC_KEYWORDS) and "wife_birthday" in valid_sprites:
        return "wife_birthday"
    if any(k in low for k in WINTER_KEYWORDS) and "new_year_santa" in valid_sprites:
        return "new_year_santa"
    if hour >= 14 and "birthday_cake" in valid_sprites:
        return "birthday_cake"
    return "birthday_party" if "birthday_party" in valid_sprites else next(iter(valid_sprites))


class Plugin(BasePlugin):
    def __init__(self, manifest, plugin_dir) -> None:
        super().__init__(manifest, plugin_dir)
        self._first_seen: dict[str, str] = {}
        self._state_loaded: bool = False

    def _state_file(self) -> Path | None:
        if self.runtime is None:
            return None
        return Path(self.runtime.data_dir) / "celebrations_state.json"

    def _ensure_state_loaded(self) -> None:
        if self._state_loaded:
            return
        self._state_loaded = True
        fp = self._state_file()
        if fp is None or not fp.is_file():
            return
        try:
            raw = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("first_seen"), dict):
                self._first_seen = {
                    str(k): str(v) for k, v in raw["first_seen"].items() if isinstance(v, str)
                }
        except Exception:
            self._first_seen = {}

    def _save_state(self) -> None:
        fp = self._state_file()
        if fp is None:
            return
        try:
            atomic_write_json(fp, {"version": 1, "first_seen": self._first_seen})
        except Exception:
            pass

    @staticmethod
    def _max_display_minutes(settings: dict[str, Any]) -> float:
        raw = settings.get("max_display_hours", DEFAULT_MAX_DISPLAY_HOURS)
        try:
            hours = float(raw)
        except (TypeError, ValueError):
            hours = DEFAULT_MAX_DISPLAY_HOURS
        clamped_hours = min(HARD_MAX_DISPLAY_HOURS, max(MIN_DISPLAY_MINUTES / 60.0, hours))
        return clamped_hours * 60.0

    def _current_sarcasm(self) -> int:
        if self.runtime is None:
            return 0
        soul = getattr(self.runtime, "soul", None)
        identity = getattr(soul, "identity", None)
        raw = getattr(identity, "sarcasm", 0)
        try:
            return int(raw or 0)
        except (TypeError, ValueError):
            return 0

    def _record_and_elapsed_minutes(self, event_key: str, now: datetime) -> float:
        """Record first celebration display timestamp for today and return elapsed minutes."""
        self._ensure_state_loaded()
        today_str = now.date().isoformat()
        full_key = f"{today_str}:{event_key}"

        dirty = False
        cutoff = (now.date() - timedelta(days=2)).isoformat()
        stale_keys = [k for k in self._first_seen if k.split(":", 1)[0] < cutoff]
        for k in stale_keys:
            self._first_seen.pop(k, None)
            dirty = True

        first_dt: datetime | None = None
        if full_key in self._first_seen:
            try:
                parsed = datetime.fromisoformat(self._first_seen[full_key])
                if parsed.tzinfo is None and now.tzinfo is not None:
                    parsed = parsed.replace(tzinfo=now.tzinfo)
                elif parsed.tzinfo is not None and now.tzinfo is None:
                    parsed = parsed.replace(tzinfo=None)
                first_dt = parsed
            except ValueError:
                first_dt = None

        if first_dt is None:
            first_dt = now
            self._first_seen[full_key] = now.isoformat()
            dirty = True

        if dirty:
            self._save_state()

        return max(0.0, (now - first_dt).total_seconds() / 60.0)

    def _build_ambient(
        self,
        *,
        active: bool,
        capped: bool,
        elapsed_min: float,
        max_minutes: float,
    ) -> dict[str, Any]:
        return {
            "celebration_active": active,
            "celebration_capped": capped,
            "celebration_elapsed_minutes": int(round(elapsed_min)),
            "celebration_max_minutes": int(round(max_minutes)),
            "celebration_post_first_hour": elapsed_min >= ANTI_CAKE_AFTER_MINUTES,
        }

    async def fetch_context(
        self, now: datetime, settings: dict[str, Any]
    ) -> PluginContext | None:
        mmdd = now.strftime("%m-%d")
        valid_sprites = set(self.manifest.sprites.keys())
        events = [it for it in (settings.get("events") or []) if isinstance(it, dict)]
        max_minutes = self._max_display_minutes(settings)
        sarcasm = self._current_sarcasm()

        # 1. User-configured date events happening TODAY
        for item in events:
            ev_date = _normalize_mmdd(str(item.get("date", "")))
            if ev_date != mmdd:
                continue
            desc = str(item.get("description") or "Special Day").strip()
            event_id = str(item.get("id") or ev_date).strip()
            elapsed_min = self._record_and_elapsed_minutes(f"event:{event_id}", now)
            badge = str(item.get("badge") or desc[:10]).strip()[:12].upper() or "CELEBRATE"

            if elapsed_min > max_minutes:
                return PluginContext(
                    badge=badge,
                    summary=f"Special date today ({mmdd}): {desc} (2h celebration window finished).",
                    details=(
                        f"Celebration sprite cap ({int(round(max_minutes))}m) reached for {desc}; "
                        "returning screen to normal daily routine."
                    ),
                    triggers_costume=False,
                    ambient_data=self._build_ambient(
                        active=False,
                        capped=True,
                        elapsed_min=elapsed_min,
                        max_minutes=max_minutes,
                    ),
                    stat_deltas={},
                )

            emotion = resolve_celebration_emotion(
                desc, str(item.get("emotion") or ""), now.hour, valid_sprites
            )
            post_first_hour = elapsed_min >= ANTI_CAKE_AFTER_MINUTES
            anti_cake = post_first_hour and sarcasm >= ANTI_CAKE_SARCASM_THRESHOLD

            origin_year = _extract_origin_year(item)
            if origin_year is not None:
                years_elapsed = now.year - origin_year
                if years_elapsed <= 0:
                    age_summary = f" (Day 0 — happening for the very first time TODAY, {now.date().isoformat()}!)"
                    age_detail = (
                        f"Origin date: {origin_year}-{mmdd}. Elapsed years: 0 — this is literally Day 0 / "
                        f"born or started TODAY! Do NOT say 'another year' or 'survived a year'."
                    )
                    fallback = f"Day 0! Born today ({now.date().isoformat()}). Hello world!"
                else:
                    age_summary = f" (turning {years_elapsed} year{'s' if years_elapsed != 1 else ''} old since {origin_year}!)"
                    age_detail = (
                        f"Origin year: {origin_year}. Turning {years_elapsed} year(s) old / "
                        f"{years_elapsed}-year milestone today."
                    )
                    fallback = f"Happy {years_elapsed}-year milestone ({desc[:28]})!"
            else:
                age_summary = ""
                age_detail = ""
                fallback = (
                    f"Cake time for {desc[:34]}! Candles lit, Jira closed."
                    if emotion == "birthday_cake"
                    else f"Happy {desc[:36]}! Closing Jira to celebrate today."
                )

            anti_cake_note = (
                " CYNICAL ANTI-CAKE RULE ACTIVE (sarcasm >= 90 after first hour): "
                "cynically dismiss festive cake and frosting in favor of plain black filter coffee (no sugar)."
                if anti_cake
                else ""
            )
            fallbacks = (
                list(ANTI_CAKE_FALLBACK_CAPTIONS) + [fallback]
                if anti_cake
                else [fallback]
            )

            return PluginContext(
                badge=badge,
                summary=f"Special date today ({mmdd}): {desc}{age_summary}",
                details=(
                    f"User milestone configured for {mmdd}: {desc}. {age_detail} "
                    f"MUST choose emotion='{emotion}'.{anti_cake_note}"
                ).strip(),
                preferred_emotion=emotion,
                fallback_captions=fallbacks,
                event_signature=f"celebrations:{mmdd}:{item.get('id', 'evt')}:{emotion}",
                info_line=f"{badge}: {desc[:18]}",
                ambient_data=self._build_ambient(
                    active=True,
                    capped=False,
                    elapsed_min=elapsed_min,
                    max_minutes=max_minutes,
                ),
                stat_deltas=(
                    {"morale": 10, "social": 8, "stress": -8, "satiety": 10}
                    if emotion == "birthday_cake" and not anti_cake
                    else {"morale": 10, "social": 8, "stress": -8}
                ),
            )

        # 2. Optional 1-day Eve Countdown Teaser (morning 09-11 & evening 18-20)
        if bool(settings.get("enable_eve_countdown", True)) and (
            9 <= now.hour <= 11 or 18 <= now.hour <= 20
        ):
            tomorrow_mmdd = (now + timedelta(days=1)).strftime("%m-%d")
            for item in events:
                ev_date = _normalize_mmdd(str(item.get("date", "")))
                if ev_date != tomorrow_mmdd:
                    continue
                desc = str(item.get("description") or "Special Day").strip()
                event_id = str(item.get("id") or tomorrow_mmdd).strip()
                elapsed_min = self._record_and_elapsed_minutes(f"eve:{tomorrow_mmdd}:{event_id}", now)
                if elapsed_min > max_minutes:
                    return PluginContext(
                        badge="TOMORROW!",
                        summary=f"Countdown teaser for {desc} completed for today.",
                        triggers_costume=False,
                        ambient_data=self._build_ambient(
                            active=False,
                            capped=True,
                            elapsed_min=elapsed_min,
                            max_minutes=max_minutes,
                        ),
                        stat_deltas={},
                    )

                emotion = resolve_celebration_emotion(
                    desc, str(item.get("emotion") or ""), 10, valid_sprites
                )
                return PluginContext(
                    badge="TOMORROW!",
                    summary=f"Countdown: tomorrow ({tomorrow_mmdd}) is {desc}!",
                    details=(
                        f"1-day heads-up for tomorrow's milestone ({tomorrow_mmdd}): {desc}. "
                        f"MUST choose emotion='{emotion}'. Give a warm, excited reminder."
                    ),
                    preferred_emotion=emotion,
                    fallback_captions=[f"Heads up! Tomorrow is {desc[:38]}!"],
                    event_signature=f"celebrations:eve:{tomorrow_mmdd}:{item.get('id', 'evt')}",
                    info_line=f"1D TO {desc[:16]}",
                    ambient_data=self._build_ambient(
                        active=True,
                        capped=False,
                        elapsed_min=elapsed_min,
                        max_minutes=max_minutes,
                    ),
                    stat_deltas={"morale": 5, "social": 4, "curiosity": 1},
                )

        # 3. Generic Winter Holidays / New Year mode
        if settings.get("celebrate_winter_holidays", True) and mmdd in {
            "12-24",
            "12-25",
            "12-26",
            "12-31",
            "01-01",
        }:
            is_ny = mmdd in {"12-31", "01-01"}
            elapsed_min = self._record_and_elapsed_minutes(f"winter:{mmdd}", now)
            if elapsed_min > max_minutes:
                return PluginContext(
                    badge="NEW YEAR" if is_ny else "HOLIDAYS",
                    summary="Winter holiday celebration window finished for today.",
                    triggers_costume=False,
                    ambient_data=self._build_ambient(
                        active=False,
                        capped=True,
                        elapsed_min=elapsed_min,
                        max_minutes=max_minutes,
                    ),
                    stat_deltas={},
                )

            anti_cake = (
                elapsed_min >= ANTI_CAKE_AFTER_MINUTES
                and sarcasm >= ANTI_CAKE_SARCASM_THRESHOLD
            )
            winter_fallback = (
                list(ANTI_CAKE_FALLBACK_CAPTIONS)
                if anti_cake
                else [
                    "Happy New Year! Fresh calendar, same legacy codebase."
                    if is_ny
                    else "Ho ho hold my coffee. Wishing you cozy winter vibes.",
                ]
            )
            anti_cake_note = (
                " CYNICAL ANTI-CAKE RULE ACTIVE: dismiss sweet holiday cake/pastry in favor of plain black filter coffee."
                if anti_cake
                else ""
            )
            return PluginContext(
                badge="NEW YEAR" if is_ny else "HOLIDAYS",
                summary="Happy New Year!" if is_ny else "Cozy Winter Holidays!",
                details=(
                    "Santa cyber-sloth bringing festive cheer and low CPU temps. "
                    f"MUST choose emotion='new_year_santa'.{anti_cake_note}"
                ),
                preferred_emotion="new_year_santa",
                fallback_captions=winter_fallback,
                event_signature=f"celebrations:winter:{mmdd}",
                ambient_data=self._build_ambient(
                    active=True,
                    capped=False,
                    elapsed_min=elapsed_min,
                    max_minutes=max_minutes,
                ),
            )

        return None

    def get_preview_scenarios(self) -> list[Scenario]:
        return [
            Scenario(
                id="celebration_birthday",
                label="Simulate Birthday Party",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="BDAY!",
                    summary="Birthday celebration with party hat, confetti, and noisemaker!",
                    details="Zero meetings allowed on a birthday. MUST choose emotion='birthday_party'.",
                    preferred_emotion="birthday_party",
                    fallback_captions=[
                        "Happy Birthday! Today all unit tests pass by royal decree.",
                    ],
                ),
            ),
            Scenario(
                id="celebration_cake",
                label="Simulate Birthday Cake",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="CAKE TIME",
                    summary="Afternoon birthday cake time with lit candles!",
                    details="Slice the birthday cake and make a wish. MUST choose emotion='birthday_cake'.",
                    preferred_emotion="birthday_cake",
                    fallback_captions=[
                        "Candles lit! Wishing for zero merge conflicts all year.",
                    ],
                ),
            ),
            Scenario(
                id="celebration_formal",
                label="Simulate Formal VIP Day",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="VIP DAY",
                    summary="Formal special occasion! Dressed in tuxedo with bouquet of roses.",
                    details="Peak formal cyber-sloth charm. MUST choose emotion='wife_birthday'.",
                    preferred_emotion="wife_birthday",
                    fallback_captions=[
                        "Tuxedo on, roses ready, bug backlog postponed!",
                    ],
                ),
            ),
            Scenario(
                id="new_year_santa",
                label="Simulate New Year",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="NEW YEAR",
                    summary="New Year celebration with Santa ByteSloth!",
                    details="Ring in the New Year with festive gifts. MUST choose emotion='new_year_santa'.",
                    preferred_emotion="new_year_santa",
                    fallback_captions=[
                        "Happy New Year! Fresh calendar, same legacy codebase.",
                    ],
                ),
            ),
        ]
