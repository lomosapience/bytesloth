"""Tests verifying system_vitals & celebrations 100x102 1-bit sprites and enhanced trigger logic."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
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
            {"id": "bday_rot", "date": "07-10", "description": "Sam's Birthday", "emotion": "birthday_party"},
        ],
        "celebrate_winter_holidays": True,
        "enable_eve_countdown": True,
    }

    # Morning birthday -> birthday_party (within 2h cap)
    morning = asyncio.run(cel_lp.plugin.fetch_context(datetime(2026, 6, 15, 10, 0, tzinfo=TZ), settings))
    assert morning is not None
    assert morning.triggers_costume is True
    assert morning.preferred_emotion == "birthday_party"
    assert morning.ambient_data["celebration_capped"] is False

    # 6 hours later on the same day -> capped (> 120 min), yields screen
    late_same_day = asyncio.run(
        cel_lp.plugin.fetch_context(datetime(2026, 6, 15, 16, 0, tzinfo=TZ), settings)
    )
    assert late_same_day is not None
    assert late_same_day.triggers_costume is False
    assert late_same_day.ambient_data["celebration_capped"] is True

    # Afternoon rotation inside the 2h cap: 13:30 (birthday_party) -> 14:30 (birthday_cake)
    early_aft = asyncio.run(
        cel_lp.plugin.fetch_context(datetime(2026, 7, 10, 13, 30, tzinfo=TZ), settings)
    )
    assert early_aft is not None
    assert early_aft.triggers_costume is True
    assert early_aft.preferred_emotion == "birthday_party"

    mid_aft = asyncio.run(
        cel_lp.plugin.fetch_context(datetime(2026, 7, 10, 14, 30, tzinfo=TZ), settings)
    )
    assert mid_aft is not None
    assert mid_aft.triggers_costume is True
    assert mid_aft.preferred_emotion == "birthday_cake"
    assert "MUST choose emotion='birthday_cake'" in mid_aft.details

    # Eve countdown on June 14 at 19:00 -> heads-up teaser!
    eve = asyncio.run(cel_lp.plugin.fetch_context(datetime(2026, 6, 14, 19, 0, tzinfo=TZ), settings))
    assert eve is not None
    assert eve.triggers_costume is True
    assert eve.badge == "TOMORROW!"
    assert eve.preferred_emotion == "birthday_party"

    # Keyword inference maps romantic anniversary without saved emotion to wife_birthday
    anniv = asyncio.run(cel_lp.plugin.fetch_context(datetime(2026, 9, 22, 18, 0, tzinfo=TZ), settings))
    assert anniv is not None
    assert anniv.triggers_costume is True
    assert anniv.preferred_emotion == "wife_birthday"

    # All 4 sprites are covered in Admin Dashboard preview scenarios
    preview_emotions = {s.context.preferred_emotion for s in cel_lp.plugin.get_preview_scenarios()}
    assert preview_emotions == {"birthday_party", "birthday_cake", "wife_birthday", "new_year_santa"}


def test_celebrations_two_hour_display_cap_and_plugin_manager_yield(tmp_path: Path) -> None:
    import shutil
    from app.core.model_router import ModelRouter
    from app.core.plugin_base import PluginRuntime
    from app.core.soul import SoulEngine

    plugins_copy = tmp_path / "plugins"
    plugins_copy.mkdir(parents=True)
    for pid in ("core_hoodie", "celebrations"):
        shutil.copytree(PROJECT_ROOT / "plugins" / pid, plugins_copy / pid)

    data_dir = tmp_path / "data"
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
        plugins_dir=str(plugins_copy),
        data_dir=str(data_dir),
        hub_registry_dir=str(tmp_path / "hub"),
        spotlight_every_n_cycles=1,
    )
    soul = SoulEngine(data_dir / "soul")
    pm = PluginManager(cfg)
    rt = PluginRuntime(
        data_dir=data_dir,
        model_router=ModelRouter(cfg),
        soul=soul,
        capture_state_snapshot=lambda: {},
        push_frame=lambda *a, **kw: None,
        get_enabled_plugin_ids=lambda: ["core_hoodie", "celebrations"],
    )
    for lp in pm.list_plugins():
        lp.plugin.attach_runtime(rt)

    pm.update_plugin(
        "celebrations",
        new_settings={
            "events": [
                {"id": "bday_cap", "date": "08-20", "description": "Developer Birthday", "emotion": "birthday_cake"}
            ],
            "celebrate_winter_holidays": True,
            "enable_eve_countdown": False,
            # Even if user enters >2h, hard cap enforces <= 2 hours (120m)
            "max_display_hours": 8,
        },
    )

    t0 = datetime(2026, 8, 20, 10, 0, tzinfo=TZ)
    r_0 = asyncio.run(pm.poll_and_resolve(now=t0, force=True))
    assert r_0.active_plugin_id == "celebrations"
    assert r_0.ambient_data["celebration_max_minutes"] == 120

    r_60 = asyncio.run(pm.poll_and_resolve(now=t0 + timedelta(minutes=60), force=True))
    assert r_60.active_plugin_id == "celebrations"

    r_120 = asyncio.run(pm.poll_and_resolve(now=t0 + timedelta(minutes=120), force=True))
    assert r_120.active_plugin_id == "celebrations"

    # Persist check across a fresh PluginManager reload: t=121m stays capped and yields to core_hoodie
    assert (data_dir / "celebrations_state.json").is_file()
    pm_reloaded = PluginManager(cfg)
    for lp in pm_reloaded.list_plugins():
        lp.plugin.attach_runtime(rt)
    r_121 = asyncio.run(pm_reloaded.poll_and_resolve(now=t0 + timedelta(minutes=121), force=True))
    assert r_121.active_plugin_id == "core_hoodie"
    assert r_121.ambient_data["celebration_capped"] is True
    assert r_121.ambient_data["celebration_active"] is False

    # Winter holidays (12-25) are also capped at 2 hours
    w0 = datetime(2026, 12, 25, 9, 0, tzinfo=TZ)
    rw_0 = asyncio.run(pm_reloaded.poll_and_resolve(now=w0, force=True))
    assert rw_0.active_plugin_id == "celebrations"
    assert rw_0.active_context.preferred_emotion == "new_year_santa"
    rw_121 = asyncio.run(pm_reloaded.poll_and_resolve(now=w0 + timedelta(minutes=121), force=True))
    assert rw_121.active_plugin_id == "core_hoodie"


def test_sarcasm_90_anti_cake_dialogue_modifier_after_first_hour(tmp_path: Path) -> None:
    import shutil
    from app.core.brain import SlothBrain
    from app.core.model_router import ModelRouter
    from app.core.plugin_base import PluginRuntime
    from app.core.soul import SoulEngine

    plugins_copy = tmp_path / "plugins"
    plugins_copy.mkdir(parents=True)
    for pid in ("core_hoodie", "celebrations"):
        shutil.copytree(PROJECT_ROOT / "plugins" / pid, plugins_copy / pid)

    data_dir = tmp_path / "data"
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
        plugins_dir=str(plugins_copy),
        data_dir=str(data_dir),
        hub_registry_dir=str(tmp_path / "hub"),
        spotlight_every_n_cycles=1,
    )
    soul = SoulEngine(data_dir / "soul")
    pm = PluginManager(cfg)
    router = ModelRouter(cfg)
    rt = PluginRuntime(
        data_dir=data_dir,
        model_router=router,
        soul=soul,
        capture_state_snapshot=lambda: {},
        push_frame=lambda *a, **kw: None,
        get_enabled_plugin_ids=lambda: ["core_hoodie", "celebrations"],
    )
    for lp in pm.list_plugins():
        lp.plugin.attach_runtime(rt)

    pm.update_plugin(
        "celebrations",
        new_settings={
            "events": [
                {"id": "bday_ac", "date": "05-05", "description": "Dev Birthday", "emotion": "birthday_cake"}
            ],
            "celebrate_winter_holidays": False,
            "enable_eve_countdown": False,
        },
    )
    brain = SlothBrain(cfg, soul=soul, model_router=router)

    t0 = datetime(2026, 5, 5, 11, 0, tzinfo=TZ)
    # t=0m: establish first-shown timestamp while within first hour
    res_0 = asyncio.run(pm.poll_and_resolve(now=t0, force=True))
    assert res_0.active_plugin_id == "celebrations"

    # 1. sarcasm=89 at t=75m does NOT trigger anti-cake mode
    soul.identity.sarcasm = 89
    res_89 = asyncio.run(pm.poll_and_resolve(now=t0 + timedelta(minutes=75), force=True))
    assert soul.is_anti_cake_mode_active(ambient_data=res_89.ambient_data) is False
    assert "ANTI-CAKE" not in (res_89.active_context.details or "")

    # 2. sarcasm=90 at t=30m (still initial hour) does NOT trigger anti-cake mode
    soul.identity.sarcasm = 90
    res_early = asyncio.run(pm.poll_and_resolve(now=t0 + timedelta(minutes=30), force=True))
    assert soul.is_anti_cake_mode_active(ambient_data=res_early.ambient_data) is False

    # 3. sarcasm=90 at t=75m (after initial hour, within 2h cap) triggers anti-cake everywhere
    res_90 = asyncio.run(pm.poll_and_resolve(now=t0 + timedelta(minutes=75), force=True))
    assert res_90.active_plugin_id == "celebrations"
    assert res_90.ambient_data["celebration_post_first_hour"] is True
    assert soul.is_anti_cake_mode_active(ambient_data=res_90.ambient_data) is True
    assert "ANTI-CAKE" in res_90.active_context.details

    prompt_ctx = soul.format_soul_context_for_prompt(ambient_data=res_90.ambient_data)
    assert prompt_ctx["dialogue_modifiers"]["anti_cake_cynicism"] is True

    cel_lp = pm.get_plugin("celebrations")
    full_prompt = brain._build_prompt(
        res_90,
        cel_lp,
        "[]",
        trigger="refresh",
        previous_state=None,
    )
    assert "ANTI-CAKE CYNICISM MODIFIER" in full_prompt
    assert "black filter coffee" in full_prompt.lower()

    decision = asyncio.run(brain.decide(res_90, cel_lp, []))
    caption = decision.frame_state.caption
    assert len(caption) < 70
    assert caption.isascii()
    assert "coffee" in caption.lower()
