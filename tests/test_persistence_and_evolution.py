"""Tests for crash-safe atomic persistence, runtime state restoration, snapshot sampling, and EvolutionEngine."""

from __future__ import annotations

import io
import shutil
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.core.persistence import RuntimeStateStore, format_sloth_age
from app.core.plugin_manager import PluginManager
from app.core.service import ByteSlothService
from app.main import create_app

TZ = ZoneInfo("Europe/Stockholm")
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_runtime_state_persists_across_restarts(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)
    data_dir = tmp_path / "data"

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(data_dir),
    )
    pm1 = PluginManager(settings)
    pm1.update_plugin("weather_outfits", enabled=False)
    pm1.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    svc1 = ByteSlothService(settings, plugin_manager=pm1)

    import asyncio

    asyncio.run(svc1.configure_animation(enabled=False, interval_seconds=2.25))
    rt_file = data_dir / "runtime_state.json"
    assert rt_file.exists()

    # Boot a fresh service pointing at the same data dir -> restores saved animation config!
    svc2 = ByteSlothService(settings, plugin_manager=PluginManager(settings))
    anim = svc2.get_animation_status()
    assert anim["enabled"] is False
    assert anim["interval_seconds"] == 2.25


def test_snapshot_contact_sheet_and_evolution_endpoints(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)
    data_dir = tmp_path / "data"

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(data_dir),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
    )
    pm = PluginManager(settings)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    service = ByteSlothService(settings, plugin_manager=pm)
    app = create_app(settings, service=service, run_scheduler=False)

    with TestClient(app) as client:
        # Trigger two distinct moods so snapshots accumulate
        client.post("/api/simulate/swedish_fika_break")
        client.post("/api/simulate/homelab_outage")

        r_evo = client.get("/api/evolution")
        assert r_evo.status_code == 200
        evo_data = r_evo.json()
        assert evo_data["snapshots_today"] >= 2
        assert evo_data["today_metrics"]["total_transitions"] >= 3

        # Stitched 2x2 contact sheet PNG
        r_sheet = client.get("/api/evolution/snapshot-sheet.png")
        assert r_sheet.status_code == 200
        sheet_img = Image.open(io.BytesIO(r_sheet.content))
        assert sheet_img.size == (512, 256)

        # Generate an evolution proposal (offline fallback in unit test)
        r_prop = client.post("/api/evolution/propose")
        assert r_prop.status_code == 200
        prop = r_prop.json()["proposal"]
        assert prop["agy_prompt"]
        assert (data_dir / "proposals" / f"{prop['id']}.md").exists()
        assert (data_dir / "proposals" / "proposals.jsonl").exists()

        # Mark applied
        r_patch = client.patch(
            f"/api/evolution/proposals/{prop['id']}",
            json={"status": "applied"},
        )
        assert r_patch.status_code == 200
        assert r_patch.json()["proposal"]["status"] == "applied"


def test_sloth_age_and_celebration_origin_year(tmp_path: Path) -> None:
    from datetime import date as _date

    born_today = format_sloth_age("2026-12-13", _date(2026, 12, 13))
    assert born_today["days_old"] == 0
    assert born_today["born_today"] is True
    assert "0 days old" in born_today["label"]

    one_year = format_sloth_age("2026-12-13", _date(2027, 12, 13))
    assert one_year["years_old"] == 1
    assert one_year["born_today"] is False

    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)
    pm = PluginManager(Settings(plugins_dir=str(plugins_dir), data_dir=str(tmp_path / "data")))
    cel = pm.get_plugin("celebrations").plugin

    import asyncio

    ev_settings = {
        "events": [
            {
                "id": "evt_born",
                "date": "12-13",
                "origin_year": 2026,
                "full_date": "2026-12-13",
                "description": "A day when Sloth was born",
                "emotion": "birthday_cake",
                "badge": "BDAY!",
            }
        ],
        "celebrate_winter_holidays": False,
    }
    ctx_day0 = asyncio.run(cel.fetch_context(datetime(2026, 12, 13, 20, 0, tzinfo=TZ), ev_settings))
    assert ctx_day0 is not None
    assert "Day 0" in ctx_day0.summary
    assert "Elapsed years: 0" in ctx_day0.details

    ctx_yr1 = asyncio.run(cel.fetch_context(datetime(2027, 12, 13, 20, 0, tzinfo=TZ), ev_settings))
    assert ctx_yr1 is not None
    assert "turning 1 year old" in ctx_yr1.summary

