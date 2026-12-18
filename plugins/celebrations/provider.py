"""Generic Birthdays & Special Dates plugin configured via Web Admin Dashboard + AI face matching."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.core.plugin_base import BasePlugin, PluginContext, Scenario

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
    async def fetch_context(
        self, now: datetime, settings: dict[str, Any]
    ) -> PluginContext | None:
        mmdd = now.strftime("%m-%d")
        valid_sprites = set(self.manifest.sprites.keys())
        events = [it for it in (settings.get("events") or []) if isinstance(it, dict)]

        # 1. User-configured date events happening TODAY
        for item in events:
            ev_date = _normalize_mmdd(str(item.get("date", "")))
            if ev_date != mmdd:
                continue
            desc = str(item.get("description") or "Special Day").strip()
            emotion = resolve_celebration_emotion(
                desc, str(item.get("emotion") or ""), now.hour, valid_sprites
            )
            badge = str(item.get("badge") or desc[:10]).strip()[:12].upper() or "CELEBRATE"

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

            return PluginContext(
                badge=badge,
                summary=f"Special date today ({mmdd}): {desc}{age_summary}",
                details=(
                    f"User milestone configured for {mmdd}: {desc}. {age_detail} "
                    f"MUST choose emotion='{emotion}'."
                ).strip(),
                preferred_emotion=emotion,
                fallback_captions=[fallback],
                event_signature=f"celebrations:{mmdd}:{item.get('id', 'evt')}:{emotion}",
                info_line=f"{badge}: {desc[:18]}",
                stat_deltas=(
                    {"morale": 10, "social": 8, "stress": -8, "satiety": 10}
                    if emotion == "birthday_cake"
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
            return PluginContext(
                badge="NEW YEAR" if is_ny else "HOLIDAYS",
                summary="Happy New Year!" if is_ny else "Cozy Winter Holidays!",
                details=(
                    "Santa cyber-sloth bringing festive cheer and low CPU temps. "
                    "MUST choose emotion='new_year_santa'."
                ),
                preferred_emotion="new_year_santa",
                fallback_captions=[
                    "Happy New Year! Fresh calendar, same legacy codebase."
                    if is_ny
                    else "Ho ho hold my coffee. Wishing you cozy winter vibes.",
                ],
                event_signature=f"celebrations:winter:{mmdd}",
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
