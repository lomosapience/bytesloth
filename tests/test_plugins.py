"""Tests for PluginManager, built-in plugins, priority resolution, TTL cache, and state persistence."""

from __future__ import annotations

import asyncio
import shutil
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import Settings
from app.core.plugin_manager import PluginManager, is_time_in_sleep_window

TZ = ZoneInfo("Europe/Stockholm")
PROJECT_PLUGINS = Path(__file__).resolve().parent.parent / "plugins"


def _make_manager(tmp_path: Path) -> PluginManager:
    plugins_copy = tmp_path / "plugins"
    shutil.copytree(PROJECT_PLUGINS, plugins_copy)
    settings = Settings(
        plugins_dir=str(plugins_copy),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(Path(__file__).resolve().parent.parent / "hub_registry"),
    )
    return PluginManager(settings)


def test_sleep_window_same_day_and_overnight() -> None:
    assert is_time_in_sleep_window(time(0, 30), time(0, 30), time(7, 30)) is True
    assert is_time_in_sleep_window(time(4, 15), time(0, 30), time(7, 30)) is True
    assert is_time_in_sleep_window(time(7, 30), time(0, 30), time(7, 30)) is False
    assert is_time_in_sleep_window(time(23, 45), time(23, 30), time(7, 0)) is True
    assert is_time_in_sleep_window(time(14, 0), time(23, 30), time(7, 0)) is False


def test_loads_all_ten_builtin_plugins_and_persists_state(tmp_path: Path) -> None:
    pm = _make_manager(tmp_path)
    ids = {lp.manifest.id for lp in pm.list_plugins()}
    assert ids == {
        "system_vitals",
        "core_hoodie",
        "weather_outfits",
        "fc_barcelona",
        "biathlon",
        "jewish_holidays",
        "celebrations",
        "swedish_fika",
        "homelab_ops",
        "weekend_dj",
    }

    # Toggle and update settings -> persisted in data/plugins_state.json
    pm.update_plugin("fc_barcelona", enabled=False, new_settings={"competition_label": "Champions League"})
    state_file = tmp_path / "data" / "plugins_state.json"
    assert state_file.exists()

    # Reload manager from same data dir -> settings & toggle survive reload
    pm2 = PluginManager(pm.settings)
    barca = pm2.get_plugin("fc_barcelona")
    assert barca.enabled is False
    assert barca.settings["competition_label"] == "Champions League"


def test_priority_resolution_and_holidays(tmp_path: Path) -> None:
    pm = _make_manager(tmp_path)
    # Disable external network calls in deterministic offline priority unit test
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", enabled=False)
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    pm.update_plugin("jewish_holidays", new_settings={"use_live_hebcal": False})
    pm.update_plugin("biathlon", new_settings={"use_live_ical": False})
    pm.update_plugin(
        "celebrations",
        new_settings={
            "events": [
                {
                    "id": "evt_0922",
                    "date": "09-22",
                    "description": "Partner's birthday with roses",
                    "emotion": "wife_birthday",
                    "badge": "VIP BDAY",
                }
            ]
        },
    )
    pm.update_plugin(
        "fc_barcelona",
        new_settings={"use_live_espn": False, "match_dates": ["2026-12-13"]},
    )

    # 1. Configured special date (priority 98) beats everything
    res_wife = asyncio.run(pm.poll_and_resolve(datetime(2026, 9, 22, 12, 0, tzinfo=TZ), force=True))
    assert res_wife.active_plugin_id == "celebrations"
    assert res_wife.active_context.preferred_emotion == "wife_birthday"

    # 2. Hanukkah Night 5 (2026-12-08, priority 92)
    res_hanukkah = asyncio.run(pm.poll_and_resolve(datetime(2026, 12, 8, 19, 0, tzinfo=TZ), force=True))
    assert res_hanukkah.active_plugin_id == "jewish_holidays"
    assert res_hanukkah.active_context.badge == "HANUKKAH 5/8"
    assert res_hanukkah.active_context.preferred_emotion == "hanukkah_menorah"

    # 3. FC Barcelona (priority 85) beats Biathlon (priority 80) during 15:00 race window
    res_barca = asyncio.run(pm.poll_and_resolve(datetime(2026, 12, 13, 15, 0, tzinfo=TZ), force=True))
    assert res_barca.active_plugin_id == "fc_barcelona"
    assert any("Biathlon" in s for s in res_barca.secondary_summaries)

    # 3b. After 17:00 on a Biathlon day, races are over -> Weekend DJ takes over Sunday evening
    pm.update_plugin("fc_barcelona", enabled=False)
    res_evening = asyncio.run(pm.poll_and_resolve(datetime(2026, 12, 13, 18, 30, tzinfo=TZ), force=True))
    assert res_evening.active_plugin_id == "weekend_dj"
    assert not any("Biathlon" in s for s in res_evening.secondary_summaries)

    # 4. Swedish Fika triggers at 15:10 on a regular Wednesday (priority 45)
    res_fika = asyncio.run(pm.poll_and_resolve(datetime(2026, 6, 10, 15, 10, tzinfo=TZ), force=True))
    assert res_fika.active_plugin_id == "swedish_fika"
    assert res_fika.active_context.preferred_emotion == "fika_cozy"

    # 5. Weekend DJ triggers on Friday evening 18:00 (priority 50)
    pm.update_plugin("jewish_holidays", enabled=False)
    res_dj = asyncio.run(pm.poll_and_resolve(datetime(2026, 6, 12, 18, 0, tzinfo=TZ), force=True))
    assert res_dj.active_plugin_id == "weekend_dj"
    assert res_dj.active_context.preferred_emotion == "tgif_party"

    # 6. Nighttime sleep schedule overrides all costumes
    res_sleep = asyncio.run(pm.poll_and_resolve(datetime(2026, 12, 13, 2, 15, tzinfo=TZ), force=True))
    assert res_sleep.is_sleep_time is True
    assert res_sleep.active_context.preferred_emotion == "sleep"


def test_spotlight_cadence_rotates_all_day_plugins_and_preserves_interrupts(tmp_path: Path) -> None:
    from app.core.plugin_base import PluginContext

    plugins_copy = tmp_path / "plugins"
    plugins_copy.mkdir(parents=True)
    for pid in ("core_hoodie", "weather_outfits", "celebrations"):
        shutil.copytree(PROJECT_PLUGINS / pid, plugins_copy / pid)

    pm = PluginManager(
        Settings(
            plugins_dir=str(plugins_copy),
            data_dir=str(tmp_path / "data"),
            hub_registry_dir=str(tmp_path / "hub"),
            spotlight_every_n_cycles=4,
        )
    )
    pm.update_plugin(
        "celebrations",
        new_settings={
            "events": [
                {"id": "bday", "date": "12-21", "description": "Owner birthday cake day!"}
            ]
        },
    )

    # Deterministic weather costume without external network calls
    async def _rainy_ctx(now, settings):
        return PluginContext(
            badge="RAIN",
            summary="Rainy Stockholm afternoon.",
            preferred_emotion="rain_coat",
            triggers_costume=True,
        )

    pm.get_plugin("weather_outfits").plugin.fetch_context = _rainy_ctx  # type: ignore[method-assign]

    now = datetime(2026, 12, 21, 14, 0, tzinfo=TZ)
    winners = [
        asyncio.run(pm.poll_and_resolve(now=now, force=True, advance_rotation=True))
        for _ in range(5)
    ]
    assert [w.active_plugin_id for w in winners] == [
        "celebrations",     # slot 0: Spotlight
        "weather_outfits",  # slot 1: Secondary active plugin
        "core_hoodie",      # slot 2: Everyday hoodie desk pool
        "weather_outfits",  # slot 3: Wrap non-spotlight pool
        "celebrations",     # slot 4 (0 mod 4): Spotlight returns!
    ]
    assert any("birthdays & special dates" in s.lower() for s in winners[1].secondary_summaries)
    assert any("birthdays & special dates" in s.lower() for s in winners[2].secondary_summaries)

    # Critical/live interrupt bypasses rotation immediately even on non-spotlight slots
    async def _live_goal_ctx(now, settings):
        return PluginContext(
            badge="GOAL!",
            summary="Urgent live sports goal event!",
            preferred_emotion="rain_coat",
            live_poll_seconds=15,
            triggers_costume=True,
        )

    pm.get_plugin("weather_outfits").plugin.fetch_context = _live_goal_ctx  # type: ignore[method-assign]
    interrupt_res = asyncio.run(pm.poll_and_resolve(now=now, force=True, advance_rotation=True))
    assert interrupt_res.active_plugin_id == "weather_outfits"

    # Setting spotlight_every_n_cycles = 1 disables rotation so top priority wins every cycle
    pm.get_plugin("weather_outfits").plugin.fetch_context = _rainy_ctx  # type: ignore[method-assign]
    pm.set_spotlight_every_n_cycles(1)
    for _ in range(3):
        r = asyncio.run(pm.poll_and_resolve(now=now, force=True, advance_rotation=True))
        assert r.active_plugin_id == "celebrations"
