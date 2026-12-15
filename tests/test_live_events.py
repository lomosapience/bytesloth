"""Unit tests for real-time live event transitions (Kickoff, Goals, Half-Time, Full-Time, Race Start/Finish)."""

from __future__ import annotations

import asyncio
import shutil
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.config import Settings
from app.core.plugin_manager import PluginManager
from app.core.service import ByteSlothService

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
    pm = PluginManager(settings)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", enabled=False)
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    pm.update_plugin("jewish_holidays", new_settings={"use_live_hebcal": False})
    pm.update_plugin("biathlon", new_settings={"use_live_ical": False})
    return pm


def test_barca_realtime_kickoff_goals_halftime_fulltime(tmp_path: Path) -> None:
    pm = _make_manager(tmp_path)
    barca = pm.get_plugin("fc_barcelona").plugin
    kickoff = datetime(2026, 12, 20, 21, 0, tzinfo=TZ)

    # 1. Pre-match (10 min before kickoff -> fast 30s poll)
    c_pre = barca._build_live_context(
        match_id="m99", league_name="La Liga", opp_name="Real Madrid",
        kickoff_local=kickoff, now=datetime(2026, 12, 20, 20, 50, tzinfo=TZ),
        state="pre", status_name="STATUS_SCHEDULED", detail="21:00", b_score=0, o_score=0,
    )
    assert c_pre.live_poll_seconds == 30
    assert c_pre.event_signature == "barca:m99:pre"

    # 2. Kickoff!
    c_ko = barca._build_live_context(
        match_id="m99", league_name="La Liga", opp_name="Real Madrid",
        kickoff_local=kickoff, now=datetime(2026, 12, 20, 21, 1, tzinfo=TZ),
        state="in", status_name="STATUS_IN_PROGRESS", detail="1'", b_score=0, o_score=0,
    )
    assert c_ko.badge == "KICKOFF!"
    assert c_ko.event_signature == "barca:m99:kickoff:0-0"

    # 3. BARCA GOAL (1-0)!
    c_g1 = barca._build_live_context(
        match_id="m99", league_name="La Liga", opp_name="Real Madrid",
        kickoff_local=kickoff, now=datetime(2026, 12, 20, 21, 24, tzinfo=TZ),
        state="in", status_name="STATUS_IN_PROGRESS", detail="24'", b_score=1, o_score=0,
        latest_goal="Lamine Yamal (24')",
    )
    assert c_g1.badge == "GOAL! 1-0"
    assert c_g1.preferred_emotion == "celebrating"
    assert "Lamine Yamal" in c_g1.summary
    assert c_g1.event_signature == "barca:m99:goal_barca:1-0"

    # 4. HALF-TIME
    c_ht = barca._build_live_context(
        match_id="m99", league_name="La Liga", opp_name="Real Madrid",
        kickoff_local=kickoff, now=datetime(2026, 12, 20, 21, 48, tzinfo=TZ),
        state="in", status_name="STATUS_HALFTIME", detail="HT", b_score=1, o_score=0,
    )
    assert c_ht.badge == "HT 1-0"
    assert c_ht.event_signature == "barca:m99:ht:1-0"

    # 5. Opponent equalizes (1-1)
    c_opp = barca._build_live_context(
        match_id="m99", league_name="La Liga", opp_name="Real Madrid",
        kickoff_local=kickoff, now=datetime(2026, 12, 20, 22, 10, tzinfo=TZ),
        state="in", status_name="STATUS_IN_PROGRESS", detail="55'", b_score=1, o_score=1,
    )
    assert c_opp.event_signature == "barca:m99:goal_opp:1-1"
    assert c_opp.preferred_emotion == "nervous"

    # 6. Full-Time Barca Win (2-1)
    c_ft = barca._build_live_context(
        match_id="m99", league_name="La Liga", opp_name="Real Madrid",
        kickoff_local=kickoff, now=datetime(2026, 12, 20, 22, 55, tzinfo=TZ),
        state="post", status_name="STATUS_FULL_TIME", detail="FT", b_score=2, o_score=1,
    )
    assert c_ft.badge == "FT 2-1 WIN"
    assert c_ft.event_signature == "barca:m99:ft:2-1:win"


def test_biathlon_realtime_race_start_live_finish_and_service_watcher(tmp_path: Path) -> None:
    pm = _make_manager(tmp_path)
    pm.update_plugin("fc_barcelona", enabled=False)
    pm.update_plugin(
        "biathlon",
        new_settings={"race_schedule": ["2026-12-13 11:30:Hochfilzen Pursuit"]},
    )

    service = ByteSlothService(pm.settings, plugin_manager=pm)

    # Pre-race at 11:20 -> triggers live update
    r_pre = asyncio.run(service.check_live_events(now=datetime(2026, 12, 13, 11, 20, tzinfo=TZ)))
    assert r_pre is not None
    assert r_pre["frame"]["badge"] == "RACE SOON"

    # Re-checking at 11:21 (same event_signature) -> NO redundant refresh!
    r_same = asyncio.run(service.check_live_events(now=datetime(2026, 12, 13, 11, 21, tzinfo=TZ)))
    assert r_same is None

    # Race Start at 11:31 -> invalidates cache cleanly & fires immediately!
    pm.get_plugin("biathlon").cached_at = None
    r_start = asyncio.run(service.check_live_events(now=datetime(2026, 12, 13, 11, 31, tzinfo=TZ)))
    assert r_start is not None
    assert r_start["frame"]["badge"] == "RACE START"
    assert r_start["frame"]["emotion"] == "firing"

    # Race Finish at 12:15 -> fires immediately!
    pm.get_plugin("biathlon").cached_at = None
    r_fin = asyncio.run(service.check_live_events(now=datetime(2026, 12, 13, 12, 15, tzinfo=TZ)))
    assert r_fin is not None
    assert r_fin["frame"]["badge"] == "RACE FINISH"
    assert r_fin["frame"]["emotion"] == "victory"


def test_hebcal_live_json_parser_sunset_shabbat_hanukkah_and_passover(tmp_path: Path) -> None:
    pm = _make_manager(tmp_path)
    jh_mod = __import__(pm.get_plugin("jewish_holidays").plugin.__class__.__module__, fromlist=["parse_hebcal_context"])
    parse_hebcal_context = jh_mod.parse_hebcal_context

    dec_items = [
        {"category": "holiday", "date": "2026-12-04T14:34:00+01:00", "title": "Chanukah: 1 Candle"},
        {"category": "candles", "date": "2026-12-04T14:34:00+01:00", "title": "Candle lighting: 2:34pm"},
        {"category": "holiday", "date": "2026-12-05T16:09:00+01:00", "title": "Chanukah: 2 Candles"},
        {"category": "havdalah", "date": "2026-12-05T16:09:00+01:00", "title": "Havdalah: 4:09pm"},
        {"category": "candles", "date": "2026-12-18T14:29:00+01:00", "title": "Candle lighting: 2:29pm"},
        {"category": "havdalah", "date": "2026-12-19T16:06:00+01:00", "title": "Havdalah: 4:06pm"},
    ]

    # Before Stockholm winter sunset (14:20 on Dec 4) -> inactive
    assert parse_hebcal_context(dec_items, datetime(2026, 12, 4, 14, 20, tzinfo=TZ)) is None

    # After Stockholm sunset (14:40 on Dec 4) -> Hanukkah Night 1 + Shabbat Shalom!
    c_han1 = parse_hebcal_context(dec_items, datetime(2026, 12, 4, 14, 40, tzinfo=TZ))
    assert c_han1 is not None
    assert c_han1.badge == "HANUKKAH 1/8"
    assert c_han1.preferred_emotion == "hanukkah_menorah"
    assert "Shabbat" in c_han1.details

    # Regular Stockholm winter Shabbat: active at Fri 14:35, ends at Sat 16:10 (Havdalah 16:06)
    c_shab = parse_hebcal_context(dec_items, datetime(2026, 12, 18, 14, 35, tzinfo=TZ))
    assert c_shab is not None
    assert c_shab.badge == "SHABBAT"
    assert "14:29" in c_shab.details and "16:06" in c_shab.details
    assert parse_hebcal_context(dec_items, datetime(2026, 12, 19, 16, 10, tzinfo=TZ)) is None

    # Passover
    pesach_items = [{"category": "holiday", "date": "2026-04-02", "title": "Pesach I"}]
    c_pesach = parse_hebcal_context(pesach_items, datetime(2026, 4, 2, 12, 0, tzinfo=TZ))
    assert c_pesach is not None
    assert c_pesach.badge == "PASSOVER"
    assert c_pesach.preferred_emotion == "passover_matzah"


def test_biathlon_pure_python_ical_parser_and_phase_transitions(tmp_path: Path) -> None:
    pm = _make_manager(tmp_path)
    bio_mod = __import__(pm.get_plugin("biathlon").plugin.__class__.__module__, fromlist=["parse_ical_events", "evaluate_race_events"])

    sample_ics = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "BEGIN:VEVENT\r\n"
        "DTSTART:20270314T161000Z\r\n"
        "DTEND:20270314T174000Z\r\n"
        "SUMMARY:IBU World Cup \u2014 Men Mass Start \r\n"
        " 15 km\r\n"
        "LOCATION:\u00d6stersund\\, Sweden\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    events = bio_mod.parse_ical_events(sample_ics)
    assert len(events) == 1
    assert events[0].summary == "IBU World Cup - Men Mass Start 15 km"
    assert events[0].location == "Ostersund, Sweden"

    # 16:10 UTC = 17:10 Europe/Stockholm (CET +1)
    # 16:50 Stockholm -> too early (-20 min)
    assert bio_mod.evaluate_race_events(events, datetime(2027, 3, 14, 16, 50, tzinfo=TZ)) is None
    # 17:00 Stockholm -> Pre-Race (-10 min)
    c_pre = bio_mod.evaluate_race_events(events, datetime(2027, 3, 14, 17, 0, tzinfo=TZ))
    assert c_pre is not None and c_pre.badge == "RACE SOON"
    # 17:12 Stockholm -> Race Start (+2 min)
    c_start = bio_mod.evaluate_race_events(events, datetime(2027, 3, 14, 17, 12, tzinfo=TZ))
    assert c_start is not None and c_start.badge == "RACE START" and c_start.preferred_emotion == "firing"
    # 17:35 Stockholm -> Live Race (+25 min)
    c_live = bio_mod.evaluate_race_events(events, datetime(2027, 3, 14, 17, 35, tzinfo=TZ))
    assert c_live is not None and c_live.badge == "LIVE RACE"
    # 18:00 Stockholm -> Race Finish (+50 min)
    c_fin = bio_mod.evaluate_race_events(events, datetime(2027, 3, 14, 18, 0, tzinfo=TZ))
    assert c_fin is not None and c_fin.badge == "RACE FINISH" and c_fin.preferred_emotion == "victory"
    # 18:20 Stockholm -> Race over (+70 min) -> returns None
    assert bio_mod.evaluate_race_events(events, datetime(2027, 3, 14, 18, 20, tzinfo=TZ)) is None


def test_system_vitals_autonomous_critical_alerts_and_sleep_override(tmp_path: Path) -> None:
    pm = _make_manager(tmp_path)
    sv_lp = pm.get_plugin("system_vitals")
    sv_mod = __import__(sv_lp.plugin.__class__.__module__, fromlist=["VitalsSnapshot", "evaluate_vitals"])
    VitalsSnapshot = sv_mod.VitalsSnapshot
    evaluate_vitals = sv_mod.evaluate_vitals

    # 1. Healthy vitals -> triggers_costume=False, ambient telemetry populated
    ok = evaluate_vitals(
        VitalsSnapshot(cpu_temp_c=48.5, mem_pct=35.0, mem_free_mb=320, cpu_pct=15.0, disk_pct=22.0, online=True),
        sv_lp.settings,
    )
    assert ok.triggers_costume is False
    assert ok.ambient_data["cpu_temp_c"] == 48.5
    assert ok.ambient_data["online"] is True

    # 2. Critical overheat -> autonomous=True, override_sleep=True, overheat sprite
    hot = evaluate_vitals(
        VitalsSnapshot(cpu_temp_c=83.0, mem_pct=40.0, cpu_pct=50.0, online=True),
        sv_lp.settings,
    )
    assert hot.triggers_costume is True
    assert hot.autonomous is True
    assert hot.override_sleep is True
    assert hot.preferred_emotion == "overheat"
    assert hot.live_poll_seconds == 15

    # 3. Offline connectivity loss -> autonomous=True, offline sprite, runs without calling cloud LLM
    off = evaluate_vitals(
        VitalsSnapshot(cpu_temp_c=50.0, mem_pct=40.0, cpu_pct=10.0, online=False),
        sv_lp.settings,
    )
    assert off.triggers_costume is True
    assert off.autonomous is True
    assert off.preferred_emotion == "offline"

    # 4. Brain executes autonomous offline mode with ZERO network call even if GEMINI_API_KEY is set
    from app.core.brain import SlothBrain
    brain = SlothBrain(Settings(gemini_api_key="fake-key-must-not-be-called", data_dir=str(tmp_path / "data")))
    off_sc = pm.find_scenario("vitals_offline")
    assert off_sc is not None
    off_resolved = asyncio.run(pm.build_scenario_context(off_sc))
    res = asyncio.run(brain.decide(off_resolved, sv_lp, []))
    assert res.used_llm is False
    assert res.model == "autonomous-guard"
    assert res.frame_state.emotion == "offline"

    # 5. Severe overheat overrides nighttime sleep schedule (03:00 AM)
    pm.update_plugin("system_vitals", enabled=True)

    async def fake_overheat_fetch(now, settings):
        return hot

    sv_lp.plugin.fetch_context = fake_overheat_fetch  # type: ignore[method-assign]
    resolved_3am = asyncio.run(pm.poll_and_resolve(datetime(2026, 12, 13, 3, 0, tzinfo=TZ), force=True))
    assert resolved_3am.active_plugin_id == "system_vitals"
    assert resolved_3am.is_sleep_time is False
    assert resolved_3am.active_context.preferred_emotion == "overheat"


def test_live_info_line_updates_without_llm_call(tmp_path: Path) -> None:
    """Active plugin live info_line (e.g. match minute 42' -> 43') syncs cleanly with zero LLM calls."""
    from app.core.plugin_base import PluginContext
    from app.core.service import ByteSlothService
    from app.models import ActiveFrameState

    settings = Settings(
        gemini_api_key="",
        display_backend="mock",
        plugins_dir=str(Path(__file__).resolve().parent.parent / "plugins"),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
        evolution_enabled=False,
    )
    svc = ByteSlothService(settings)
    barca_lp = svc.plugin_manager.get_plugin("fc_barcelona")

    ctx_42 = PluginContext(
        badge="LIVE 1-0",
        summary="LIVE: FC Barcelona 1-0 Real Madrid.",
        preferred_emotion="celebrating",
        event_signature="barca:999:live:1-0",
        live_poll_seconds=30,
        info_line="LIVE FCB 1-0 42'",
    )
    ctx_43 = ctx_42.model_copy(update={"info_line": "LIVE FCB 1-0 43'"})

    barca_lp.cached_context = ctx_42
    t1 = datetime(2026, 12, 15, 21, 42, tzinfo=TZ)
    resolved = asyncio.run(svc.plugin_manager.poll_and_resolve(now=t1, force=False))
    resolved = resolved.model_copy(
        update={
            "active_plugin_id": "fc_barcelona",
            "active_plugin_name": barca_lp.manifest.name,
            "active_context": ctx_42,
        }
    )
    svc._current_context = resolved
    svc._current_frame = ActiveFrameState(
        plugin_id="fc_barcelona",
        plugin_name=barca_lp.manifest.name,
        emotion="celebrating",
        caption="Visca el Barca! Holding the lead.",
        badge="LIVE 1-0",
    )
    svc._last_event_signature = "barca:999:live:1-0"

    # Simulate next minute poll updating cached_context.info_line -> 43'
    barca_lp.cached_context = ctx_43
    changed = svc._sync_live_clock_and_vitals(now=datetime(2026, 12, 15, 21, 43, tzinfo=TZ))
    assert changed is True
    assert svc._current_context is not None
    assert svc._current_context.active_context.info_line == "LIVE FCB 1-0 43'"


def test_live_event_watcher_yields_immediately_when_event_plugin_finishes(tmp_path: Path) -> None:
    """When a live-event plugin (e.g. fc_barcelona FT) returns None, ByteSloth switches away immediately."""
    from app.core.plugin_base import PluginContext
    from app.core.service import ByteSlothService
    from app.models import ActiveFrameState

    settings = Settings(
        gemini_api_key="",
        display_backend="mock",
        plugins_dir=str(Path(__file__).resolve().parent.parent / "plugins"),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
        evolution_enabled=False,
    )
    svc = ByteSlothService(settings)
    # Disable other external plugins so fallback deterministically lands on core_hoodie
    for lp in svc.plugin_manager.list_plugins():
        if lp.manifest.id not in {"core_hoodie", "fc_barcelona"}:
            svc.plugin_manager.update_plugin(lp.manifest.id, enabled=False)

    barca_lp = svc.plugin_manager.get_plugin("fc_barcelona")
    t_ft = datetime(2026, 12, 15, 22, 55, tzinfo=TZ)
    ft_ctx = PluginContext(
        badge="FT 2-0 WIN",
        summary="FULL TIME! FC Barcelona beat Girona 2-0!",
        preferred_emotion="celebrating",
        event_signature="barca:777:ft:2-0:win",
        live_poll_seconds=30,
        info_line="FT 2-0 vs Girona",
    )
    resolved_ft = asyncio.run(svc.plugin_manager.poll_and_resolve(now=t_ft, force=False))
    resolved_ft = resolved_ft.model_copy(
        update={
            "active_plugin_id": "fc_barcelona",
            "active_plugin_name": barca_lp.manifest.name,
            "active_context": ft_ctx,
        }
    )
    svc._current_context = resolved_ft
    svc._current_frame = ActiveFrameState(
        plugin_id="fc_barcelona",
        plugin_name=barca_lp.manifest.name,
        emotion="celebrating",
        caption="Full time! Barca beat Girona 2-0!",
        badge="FT 2-0 WIN",
    )
    svc._last_event_signature = "barca:777:ft:2-0:win"

    # Now fc_barcelona yields (returns None) after 90s Full-Time window expires
    async def _yield_none(now, settings):
        return None

    barca_lp.plugin.fetch_context = _yield_none  # type: ignore[method-assign]
    barca_lp.cached_at = None
    barca_lp.cached_context = None

    transitioned = asyncio.run(svc.check_live_events(now=datetime(2026, 12, 15, 22, 57, tzinfo=TZ)))
    assert transitioned is not None
    assert transitioned["frame"]["plugin_id"] == "core_hoodie"
    assert svc._last_event_signature == ""

    # Subsequent watcher poll with no new live event does NOT re-trigger
    again = asyncio.run(svc.check_live_events(now=datetime(2026, 12, 15, 22, 58, tzinfo=TZ)))
    assert again is None




