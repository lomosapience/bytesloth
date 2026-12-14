"""Everyday cyber-sloth hoodie plugin (8 close-up portrait moods + Day 256 + Sleep)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.core.plugin_base import BasePlugin, PluginContext, Scenario


class Plugin(BasePlugin):
    async def fetch_context(
        self, now: datetime, settings: dict[str, Any]
    ) -> PluginContext | None:
        if settings.get("enable_programmers_day", True) and now.timetuple().tm_yday == 256:
            return PluginContext(
                badge="DAY 256",
                summary="Happy Programmer's Day (256th day of the year)!",
                details="0x100 Programmer's Day — celebrate clean code, coffee, and zero prod incidents.",
                preferred_emotion="idea",
                fallback_captions=[
                    "Happy Day 256! May your builds stay green and fast.",
                    "0x100 Programmer's Day. Skipping prod deploys out of respect.",
                ],
            )

        coffee_end = int(settings.get("coffee_hour_end", 11))
        hour = now.hour
        if hour < coffee_end:
            return PluginContext(
                badge="COFFEE",
                summary="Morning desk startup mode.",
                details=f"Local time {now.strftime('%H:%M')} — morning coffee & waking up at the developer desk.",
                preferred_emotion="coffee",
                fallback_captions=[
                    "Booting brain... coffee dependency resolving.",
                    "Morning espresso loaded. Ready for standup.",
                ],
            )
        if hour >= 20:
            return PluginContext(
                badge="LATE DEV",
                summary="Cozy late-evening coding session.",
                details=f"Local time {now.strftime('%H:%M')} — quiet late-evening hacking in a warm hoodie.",
                preferred_emotion="coding",
                fallback_captions=[
                    "Late night coding: one more commit, then sleep.",
                    "Quiet desk, warm hoodie, zero notifications.",
                ],
            )
        return PluginContext(
            badge="DESK",
            summary="Regular workday at the developer desk.",
            details=(
                f"Local time {now.strftime('%H:%M')} on {now.strftime('%A')} — everyday cyber-sloth "
                "coding, debugging, coffee breaks, sudden ideas, or mild Jira skepticism."
            ),
            preferred_emotion="coding",
            fallback_captions=[
                "Works on my desk. Ship it before the sloth naps.",
                "Green tests, warm hoodie, zero pager alerts.",
            ],
        )

    def get_preview_scenarios(self) -> list[Scenario]:
        return [
            Scenario(
                id="sleep_mode",
                label="Simulate Sleep Mode",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="SLEEP",
                    summary="Nighttime sleep schedule active (00:30-07:30).",
                    details="Dark-mode inverted e-ink screen without burning LLM tokens.",
                    preferred_emotion="sleep",
                    fallback_captions=[
                        "Zzz... defragging brain. Come back after coffee.",
                    ],
                    is_sleep=True,
                ),
            ),
            Scenario(
                id="programmers_day",
                label="Simulate Day 256",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="DAY 256",
                    summary="Programmer's Day (0x100) celebration!",
                    details="256th day of the year — peak cyber-sloth holiday.",
                    preferred_emotion="idea",
                    fallback_captions=[
                        "Happy Day 256! All unit tests pass by decree.",
                    ],
                ),
            ),
            Scenario(
                id="prod_bug_panic",
                label="Simulate Prod Bug Panic",
                plugin_id=self.manifest.id,
                context=PluginContext(
                    badge="BUG!",
                    summary="Someone pushed directly to main right before lunch!",
                    details="CI red, Slack pinging, emergency debugging in hoodie mode.",
                    preferred_emotion="panic",
                    fallback_captions=[
                        "Who pushed straight to main?! Roll it back!",
                    ],
                ),
            ),
        ]
