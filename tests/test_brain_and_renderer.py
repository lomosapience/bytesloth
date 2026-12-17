"""Tests for SlothBrain, JSON rolling history, 1-bit sprites (88x96), and FrameRenderer (250x122)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from PIL import Image, ImageStat

from app.config import Settings
from app.core.brain import JsonHistoryStore, SlothBrain, make_history_entry
from app.core.plugin_manager import PluginManager
from app.core.renderer import CANVAS_HEIGHT, CANVAS_WIDTH, FrameRenderer
from app.models import sanitize_caption


def test_all_builtin_plugin_sprites_are_1bit_100x102_4frame(tmp_path: Path) -> None:
    settings = Settings(data_dir=str(tmp_path / "data"))
    pm = PluginManager(settings)
    total_emotions = 0
    total_frames = 0
    for lp in pm.list_plugins():
        for emotion in lp.manifest.sprites:
            frames = lp.plugin.sprite_frames(emotion)
            assert len(frames) == 4, f"Expected 4 animation frames for {lp.manifest.id}/{emotion}"
            for p in frames:
                assert p.exists(), f"Missing sprite frame: {p}"
                with Image.open(p) as img:
                    assert img.mode == "1", f"Sprite {p} must be 1-bit"
                    assert img.size == (100, 102), f"Sprite {p} must be 100x102, got {img.size}"
                total_frames += 1
            total_emotions += 1
    assert total_emotions == 44
    assert total_frames == 176


def test_sanitize_caption_plain_ascii_limit() -> None:
    raw = "Visca el Barça!! 🚀🔥 Let's ship clean code at 30°C—no emojis and strictly under seventy characters!"
    cleaned = sanitize_caption(raw)
    assert len(cleaned) <= 70
    assert cleaned.isascii()
    assert "Barca" in cleaned
    assert "🚀" not in cleaned


def test_brain_sleep_short_circuit_and_non_repeating_history(tmp_path: Path) -> None:
    settings = Settings(gemini_api_key="fake-must-not-call", data_dir=str(tmp_path / "data"))
    pm = PluginManager(settings)
    brain = SlothBrain(settings)

    sleep_sc = pm.find_scenario("sleep_mode")
    assert sleep_sc is not None
    sleep_ctx = asyncio.run(pm.build_scenario_context(sleep_sc))
    res = asyncio.run(brain.decide(sleep_ctx, pm.get_plugin(sleep_ctx.active_plugin_id), []))
    assert res.used_llm is False
    assert res.frame_state.is_sleep is True
    assert res.frame_state.emotion == "sleep"

    # Offline fallback non-repetition & JSONL behavior log verification
    offline_brain = SlothBrain(Settings(gemini_api_key="", data_dir=str(tmp_path / "data")))
    store = JsonHistoryStore(tmp_path / "data" / "behavior_log.jsonl")
    fika_sc = pm.find_scenario("swedish_fika_break")
    assert fika_sc is not None
    fika_ctx = asyncio.run(pm.build_scenario_context(fika_sc))
    fika_lp = pm.get_plugin("swedish_fika")

    r1 = asyncio.run(offline_brain.decide(fika_ctx, fika_lp, store.get_recent_captions(10)))
    store.record(
        make_history_entry(
            source="scenario:swedish_fika_break",
            frame_state=r1.frame_state,
            reason=r1.reason,
            used_llm=False,
            model="offline",
            context_summary=r1.context_summary,
            prompt_preview=r1.prompt_preview,
            resolved=fika_ctx,
        )
    )
    r2 = asyncio.run(
        offline_brain.decide(
            fika_ctx,
            fika_lp,
            store.get_recent_captions(10),
            previous_state=r1.frame_state,
            recent_log_json=store.format_recent_for_llm(),
        )
    )
    assert r1.frame_state.caption != r2.frame_state.caption
    assert r1.reason
    log_file = tmp_path / "data" / "behavior_log.jsonl"
    assert log_file.exists()
    lines = [l for l in log_file.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lines) == 1
    assert '"reason"' in lines[0] and '"transition"' in lines[0]


def test_renderer_dark_mode_and_idle_animation(tmp_path: Path) -> None:
    settings = Settings(gemini_api_key="", data_dir=str(tmp_path / "data"))
    pm = PluginManager(settings)
    brain = SlothBrain(settings)
    renderer = FrameRenderer(pm)

    barca_sc = pm.find_scenario("barca_goal")
    sleep_sc = pm.find_scenario("sleep_mode")
    assert barca_sc and sleep_sc

    day_ctx = asyncio.run(pm.build_scenario_context(barca_sc))
    day_res = asyncio.run(brain.decide(day_ctx, pm.get_plugin("fc_barcelona"), []))
    day_frames = [renderer.render(day_res.frame_state, day_ctx, anim_frame=i) for i in range(4)]

    for f in day_frames:
        assert f.size == (CANVAS_WIDTH, CANVAS_HEIGHT)
        assert f.mode == "1"
    assert len({f.tobytes() for f in day_frames}) == 4  # Motion actually animates pixels

    sleep_ctx = asyncio.run(pm.build_scenario_context(sleep_sc))
    sleep_res = asyncio.run(brain.decide(sleep_ctx, pm.get_plugin("core_hoodie"), []))
    sleep_img = renderer.render(sleep_res.frame_state, sleep_ctx, anim_frame=0)

    assert ImageStat.Stat(day_frames[0].convert("L")).mean[0] > 150
    assert ImageStat.Stat(sleep_img.convert("L")).mean[0] < 100


def test_renderer_info_block_plugin_override_and_vitals_fallback(tmp_path: Path) -> None:
    settings = Settings(gemini_api_key="", data_dir=str(tmp_path / "data"))
    pm = PluginManager(settings)
    renderer = FrameRenderer(pm)

    barca_sc = pm.find_scenario("barca_goal")
    assert barca_sc is not None
    ctx_base = asyncio.run(pm.build_scenario_context(barca_sc))

    # 1. No plugin info_line -> shows Pi hardware vitals from ambient_data
    ctx_vitals = ctx_base.model_copy(
        update={
            "active_context": ctx_base.active_context.model_copy(update={"info_line": ""}),
            "ambient_data": {
                **ctx_base.ambient_data,
                "cpu_pct": 14.2,
                "cpu_temp_c": 49.4,
                "mem_pct": 38.1,
                "online": True,
            },
        }
    )
    assert renderer.resolve_info_line(ctx_vitals) == "CPU 14% 49C RAM 38%"

    # 2. Plugin provides info_line -> plugin contextual info wins over default vitals
    ctx_plugin_info = ctx_vitals.model_copy(
        update={
            "active_context": ctx_vitals.active_context.model_copy(
                update={"info_line": "FCB vs Zaragoza 21:00"}
            )
        }
    )
    assert renderer.resolve_info_line(ctx_plugin_info) == "FCB vs Zaragoza 21:00"

    # 3. Offline ambient flag -> shows offline cabin fever status
    ctx_offline = ctx_vitals.model_copy(
        update={"ambient_data": {**ctx_vitals.ambient_data, "online": False, "cabin_fever": 62}}
    )
    assert renderer.resolve_info_line(ctx_offline) == "OFFLINE | CF 62%"

    # 4. Rendering succeeds cleanly at 250x122 1-bit with info block drawn
    from app.models import ActiveFrameState

    frame_state = ActiveFrameState(
        plugin_id="fc_barcelona",
        plugin_name="FC Barcelona Match Day",
        emotion="celebrating",
        caption="Two hours until kickoff. My heart rate beats slower, but only barely.",
        badge="FCB 21:00",
    )
    img_vitals = renderer.render(frame_state, ctx_vitals, anim_frame=0)
    img_info = renderer.render(frame_state, ctx_plugin_info, anim_frame=0)
    assert img_vitals.size == (CANVAS_WIDTH, CANVAS_HEIGHT) and img_vitals.mode == "1"
    assert img_info.size == (CANVAS_WIDTH, CANVAS_HEIGHT) and img_info.mode == "1"
    assert img_vitals.tobytes() != img_info.tobytes()


def test_step_animation_and_paused_clock_sync_live_time_without_llm(tmp_path: Path) -> None:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.core.service import ByteSlothService

    tz = ZoneInfo("Europe/Stockholm")
    settings = Settings(gemini_api_key="", data_dir=str(tmp_path / "data"))
    pm = PluginManager(settings)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", new_settings={"check_connectivity": False})
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    pm.update_plugin("jewish_holidays", new_settings={"use_live_hebcal": False})
    pm.update_plugin("biathlon", new_settings={"use_live_ical": False})

    svc = ByteSlothService(settings, plugin_manager=pm)
    asyncio.run(svc.refresh(source="startup", force_full=True))
    hist_before = len(svc.history.get_recent_entries(limit=50))

    # Advance clock to 20:42 via step_animation() -> updates displayed clock without LLM or history
    t1 = datetime(2026, 12, 15, 20, 42, 10, tzinfo=tz)
    asyncio.run(svc.step_animation(now=t1))
    assert svc._current_context is not None
    assert svc._current_context.local_time_str == "20:42"
    assert len(svc.history.get_recent_entries(limit=50)) == hist_before

    # Paused minute-rollover helper only redraws when HH:MM changes
    assert asyncio.run(svc.refresh_clock_if_minute_changed(now=datetime(2026, 12, 15, 20, 42, 45, tzinfo=tz))) is False
    assert asyncio.run(svc.refresh_clock_if_minute_changed(now=datetime(2026, 12, 15, 20, 43, 1, tzinfo=tz))) is True
    assert svc._current_context.local_time_str == "20:43"


def test_polished_14px_status_bar_icons_and_clearance(tmp_path: Path) -> None:
    from app.core.renderer import HEADER_HEIGHT
    from app.models import ActiveFrameState

    assert HEADER_HEIGHT == 14

    settings = Settings(gemini_api_key="", data_dir=str(tmp_path / "data"))
    pm = PluginManager(settings)
    renderer = FrameRenderer(pm)
    sc = pm.find_scenario("barca_kickoff")
    assert sc is not None
    base_ctx = asyncio.run(pm.build_scenario_context(sc))

    frame_state = ActiveFrameState(
        plugin_id="core_hoodie",
        plugin_name="Core Hoodie",
        emotion="coding",
        caption="Testing crisp 14px header with Wi-Fi and dynamic battery icons.",
        badge="SLOTH",
    )

    def _header_crop(ambient: dict) -> bytes:
        ctx = base_ctx.model_copy(update={"ambient_data": ambient})
        img = renderer.render(frame_state, ctx, anim_frame=0)
        # Verify row y=15 (gap between 14px header and speech bubble at y=17) is clean white across speech column
        gap_pixels = [img.getpixel((x, 15)) for x in range(107, 247)]
        assert all(px != 0 for px in gap_pixels), "Speech bubble overlapped header clearance row y=15"
        return img.crop((0, 0, CANVAS_WIDTH, HEADER_HEIGHT)).tobytes()

    h_usb_online = _header_crop({"temperature_c": 2.0, "online": True})
    h_offline = _header_crop({"temperature_c": 2.0, "online": False})
    h_bat_20 = _header_crop({"temperature_c": 2.0, "online": True, "battery_pct": 20})
    h_bat_90 = _header_crop({"temperature_c": 2.0, "online": True, "battery_pct": 90})
    h_undervolt = _header_crop({"temperature_c": 2.0, "online": True, "undervoltage": True})

    # Every status icon state produces a distinct 1-bit header rendering
    assert len({h_usb_online, h_offline, h_bat_20, h_bat_90, h_undervolt}) == 5

