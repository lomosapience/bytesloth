"""Tests verifying system_vitals & celebrations 100x102 1-bit sprites and enhanced trigger logic."""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image

from app.config import Settings
from app.core.plugin_manager import PluginManager

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("Europe/Stockholm")


def _make_pm(tmp_path: Path) -> PluginManager:
    settings = Settings(
        display_backend="mock",
        plugins_dir=str(PROJECT_ROOT / "plugins"),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
    )
    return PluginManager(settings)


def test_vitals_and_celebrations_sprites_are_1bit_100x102() -> None:
    expected = {
        "system_vitals": ("overheat", "low_memory", "cpu_overload", "offline"),
        "celebrations": ("birthday_party", "birthday_cake", "wife_birthday", "new_year_santa"),
    }
    for plugin_id, emotions in expected.items():
        for em in emotions:
            for idx in range(4):
                fp = PROJECT_ROOT / "plugins" / plugin_id / "sprites" / em / f"frame_{idx}.png"
                assert fp.exists(), f"Missing sprite frame: {fp}"
                with Image.open(fp) as im:
                    assert im.size == (100, 102)
                    assert im.mode == "1"


def test_system_vitals_early_warnings_and_periodic_checkin(tmp_path: Path) -> None:
    pm = _make_pm(tmp_path)
    sv_lp = pm.get_plugin("system_vitals")
    sv_mod = __import__(sv_lp.plugin.__class__.__module__, fromlist=["VitalsSnapshot", "evaluate_vitals"])
    VitalsSnapshot = sv_mod.VitalsSnapshot
    evaluate_vitals = sv_mod.evaluate_vitals

    # 1. Early warmth warning (>= 65C, < 78C) triggers overheat sprite cleanly (non-sleep-override)
    warm = evaluate_vitals(
        VitalsSnapshot(cpu_temp_c=68.0, mem_pct=42.0, cpu_pct=20.0, online=True),
        sv_lp.settings,
        now=datetime(2026, 12, 17, 13, 30, tzinfo=TZ),
    )
    assert warm.triggers_costume is True
    assert warm.preferred_emotion == "overheat"
    assert warm.override_sleep is False
    assert warm.ambient_data["ram_pct"] == 42.0
    assert "MUST choose emotion='overheat'" in warm.details

    # 2. Early RAM warning (>= 75%, < 88%) triggers low_memory sprite
    ram_warn = evaluate_vitals(
        VitalsSnapshot(cpu_temp_c=48.0, mem_pct=79.0, mem_free_mb=105, cpu_pct=15.0, online=True),
        sv_lp.settings,
        now=datetime(2026, 12, 17, 13, 30, tzinfo=TZ),
    )
    assert ram_warn.triggers_costume is True
    assert ram_warn.preferred_emotion == "low_memory"
    assert ram_warn.override_sleep is False
    assert "MUST choose emotion='low_memory'" in ram_warn.details

    # 3. Periodic daytime self-check at 10:05 fires a friendly diagnostic costume check-in
    checkin = evaluate_vitals(
        VitalsSnapshot(cpu_temp_c=48.0, mem_pct=52.0, cpu_pct=18.0, disk_pct=25.0, online=True),
        sv_lp.settings,
        now=datetime(2026, 12, 17, 10, 5, tzinfo=TZ),
    )
    assert checkin.triggers_costume is True
    assert checkin.badge == "VITALS OK"
    assert checkin.preferred_emotion in {"overheat", "low_memory", "cpu_overload"}
    assert checkin.override_sleep is False

    # 4. Outside periodic window (10:30) stays silent ambient telemetry
    quiet = evaluate_vitals(
        VitalsSnapshot(cpu_temp_c=48.0, mem_pct=52.0, cpu_pct=18.0, disk_pct=25.0, online=True),
        sv_lp.settings,
        now=datetime(2026, 12, 17, 10, 30, tzinfo=TZ),
    )
    assert quiet.triggers_costume is False


def test_celebrations_party_to_cake_rotation_eve_countdown_and_previews(tmp_path: Path) -> None:
    pm = _make_pm(tmp_path)
    cel_lp = pm.get_plugin("celebrations")
    settings = {
        "events": [
            {"id": "bday_1", "date": "06-15", "description": "Alex's Birthday", "emotion": "birthday_party"},
            {"id": "vip_1", "date": "09-22", "description": "Wife's Anniversary Dinner", "emotion": ""},
        ],
        "celebrate_winter_holidays": True,
        "enable_eve_countdown": True,
    }

    # Morning birthday -> birthday_party
    morning = asyncio.run(cel_lp.plugin.fetch_context(datetime(2026, 6, 15, 10, 0, tzinfo=TZ), settings))
    assert morning is not None
    assert morning.preferred_emotion == "birthday_party"

    # Afternoon birthday -> rotates to birthday_cake!
    afternoon = asyncio.run(cel_lp.plugin.fetch_context(datetime(2026, 6, 15, 16, 0, tzinfo=TZ), settings))
    assert afternoon is not None
    assert afternoon.preferred_emotion == "birthday_cake"
    assert "MUST choose emotion='birthday_cake'" in afternoon.details

    # Eve countdown on June 14 at 19:00 -> heads-up teaser!
    eve = asyncio.run(cel_lp.plugin.fetch_context(datetime(2026, 6, 14, 19, 0, tzinfo=TZ), settings))
    assert eve is not None
    assert eve.badge == "TOMORROW!"
    assert eve.preferred_emotion == "birthday_party"

    # Keyword inference maps romantic anniversary without saved emotion to wife_birthday
    anniv = asyncio.run(cel_lp.plugin.fetch_context(datetime(2026, 9, 22, 18, 0, tzinfo=TZ), settings))
    assert anniv is not None
    assert anniv.preferred_emotion == "wife_birthday"

    # All 4 sprites are covered in Admin Dashboard preview scenarios
    preview_emotions = {s.context.preferred_emotion for s in cel_lp.plugin.get_preview_scenarios()}
    assert preview_emotions == {"birthday_party", "birthday_cake", "wife_birthday", "new_year_santa"}
