"""Generic Birthdays & Special Dates plugin configured via Web Admin Dashboard + AI face matching."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.core.plugin_base import BasePlugin, PluginContext, Scenario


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


class Plugin(BasePlugin):
    async def fetch_context(
        self, now: datetime, settings: dict[str, Any]
    ) -> PluginContext | None:
        mmdd = now.strftime("%m-%d")

        # 1. User-configured date events (added via Admin Dashboard with AI-recommended face)
        for item in settings.get("events") or []:
            if not isinstance(item, dict):
                continue
            ev_date = _normalize_mmdd(str(item.get("date", "")))
            if ev_date != mmdd:
                continue
            desc = str(item.get("description") or "Special Day").strip()
            emotion = str(item.get("emotion") or "").strip()
            if emotion not in self.manifest.sprites:
                emotion = "birthday_cake" if now.hour >= 14 else "birthday_party"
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
                fallback = f"Happy {desc[:36]}! Closing Jira to celebrate today."

            return PluginContext(
                badge=badge,
                summary=f"Special date today ({mmdd}): {desc}{age_summary}",
                details=f"User milestone configured for {mmdd}: {desc}. {age_detail}".strip(),
                preferred_emotion=emotion,
                fallback_captions=[fallback],
                event_signature=f"celebrations:{mmdd}:{item.get('id', 'evt')}",
                info_line=f"{badge}: {desc[:18]}",
            )

        # 2. Generic Winter Holidays / New Year mode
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
                details="Santa cyber-sloth bringing festive cheer and low CPU temps.",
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
                label="Simulate Birthday",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="BDAY!",
                    summary="Birthday celebration with party hat, confetti, and cake!",
                    details="Zero meetings allowed on a birthday.",
                    preferred_emotion="birthday_party",
                    fallback_captions=[
                        "Happy Birthday! Today all unit tests pass by royal decree.",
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
                    details="Peak formal cyber-sloth charm for a birthday or anniversary.",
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
                    details="Ring in the New Year with festive gifts and zero production fires.",
                    preferred_emotion="new_year_santa",
                    fallback_captions=[
                        "Happy New Year! Fresh calendar, same legacy codebase.",
                    ],
                ),
            ),
        ]
