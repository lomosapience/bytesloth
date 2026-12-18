"""Tests for Autonomous Soul v2, Per-Provider Brain Power Profiles, Smart Backoff & Soul Evolution."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from app.config import Settings
from app.core.brain import BehaviorLogStore
from app.core.evolution import EvolutionEngine, compute_daily_metrics
from app.core.model_router import (
    DEFAULT_COOLDOWN_SECONDS,
    ModelRouter,
    classify_failure_cooldown,
    get_brain_power_profile,
)
from app.core.soul import LOCAL_BRAIN_MAX_CABIN_FEVER, SoulEngine
from app.models import (
    BehaviorSnapshot,
    BehaviorTransition,
    HistoryEntry,
    ModelProviderCreateRequest,
    ModelProviderUpdateRequest,
)


def test_brain_power_profiles_and_per_provider_switching(tmp_path: Path) -> None:
    cfg = Settings(
        data_dir=str(tmp_path / "data"),
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
        refresh_interval_minutes=15,
    )
    router = ModelRouter(cfg)

    local_p = router.add_provider(
        ModelProviderCreateRequest(
            name="Pi 5 Local Ollama",
            provider_type="openai_compat",
            base_url="http://192.168.0.50:11434/v1",
            model="qwen2.5:7b",
            brain_power="turbo",
        )
    )
    cloud_p = router.add_provider(
        ModelProviderCreateRequest(
            name="Gemini Free Cloud",
            provider_type="gemini_native",
            api_key="demo-key",
            model="gemini-2.5-flash-lite",
            brain_power="eco",
        )
    )

    # Priority 1 is local turbo -> fast refresh, reflection, deck & evolution cadences
    active_power = router.get_active_brain_power()
    assert active_power.level == "turbo"
    assert active_power.effective_refresh_minutes(15) == 5
    assert active_power.reflection_interval == 2
    assert active_power.deck_refresh_hours == 1
    assert active_power.deck_items_per_bucket == 12
    assert active_power.evolution_interval_hours == 6
    assert active_power.memory_limit == 20

    # If local provider fails into cooldown -> automatically throttles down to Priority 2 cloud eco!
    router._mark_failure(local_p, "TimeoutException: connect timed out", cooldown=True)
    fallback_power = router.get_active_brain_power()
    assert fallback_power.level == "eco"
    assert fallback_power.effective_refresh_minutes(15) == 15
    assert fallback_power.reflection_interval == 6
    assert fallback_power.evolution_interval_hours == 24

    # Updating provider brain_power persists across router reload
    router.update_provider(cloud_p.id, ModelProviderUpdateRequest(brain_power="balanced"))
    reloaded = ModelRouter(cfg)
    by_id = {p.id: p for p in reloaded.list_providers()}
    assert by_id[local_p.id].brain_power == "turbo"
    assert by_id[cloud_p.id].brain_power == "balanced"
    assert get_brain_power_profile("balanced").effective_refresh_minutes(15) == 10


def test_error_aware_circuit_breaker_backoff() -> None:
    # Transient network timeouts get fast 60s -> 120s -> 300s backoff
    assert classify_failure_cooldown("ReadTimeout: timed out", 1, DEFAULT_COOLDOWN_SECONDS) == 60.0
    assert classify_failure_cooldown("ConnectError: network unreachable", 2, DEFAULT_COOLDOWN_SECONDS) == 120.0
    assert classify_failure_cooldown("ConnectError: reset by peer", 3, DEFAULT_COOLDOWN_SECONDS) == 300.0

    # 429 / quota exhaustion gets progressive 15m -> 30m -> 60m backoff
    assert classify_failure_cooldown("HTTP 429 RESOURCE_EXHAUSTED", 1, DEFAULT_COOLDOWN_SECONDS) == 900.0
    assert classify_failure_cooldown("Rate limit exceeded (quota)", 2, DEFAULT_COOLDOWN_SECONDS) == 1800.0
    assert classify_failure_cooldown("429 Too Many Requests", 3, DEFAULT_COOLDOWN_SECONDS) == 3600.0

    # Generic unknown error keeps standard 300s backoff
    assert classify_failure_cooldown("ValueError: malformed json", 1, DEFAULT_COOLDOWN_SECONDS) == 300.0

    # Explicit custom test cooldown overrides are preserved verbatim
    assert classify_failure_cooldown("HTTP 429 RESOURCE_EXHAUSTED", 1, 0.0) == 0.0


def test_autonomous_soul_v2_network_split_composer_emotion_rotation_and_milestones(tmp_path: Path) -> None:
    born = (datetime.now(timezone.utc).date() - timedelta(days=10)).isoformat()
    soul = SoulEngine(tmp_path / "soul", birth_date_iso=born)

    # 1. Wi-Fi UP / only LLM unavailable -> Local Brain Mode caps cabin fever at <= 30%
    for _ in range(10):
        soul.record_offline_cycle(step_minutes=30, force_step=True, network_online=True)
    assert soul.identity.offline_minutes >= 300
    assert soul.identity.cabin_fever <= LOCAL_BRAIN_MAX_CABIN_FEVER
    assert soul.cabin_fever_stage() == "none"

    # 2. True network outage -> cabin fever climbs past mild/deep thresholds
    soul.record_offline_cycle(step_minutes=15, force_step=True, network_online=False)
    assert soul.identity.cabin_fever >= 75
    assert soul.cabin_fever_stage() == "deep"

    # Reset for composer & emotion rotation checks
    soul.clear_short_offline_streak()
    soul.add_memory("Always blames Stockholm drizzle on unmerged PRs.", category="inside_joke")
    soul.record_thought(
        trigger="scheduled",
        plugin_id="core_hoodie",
        emotion="smug",
        caption="Past learned sloth quip from local Qwen.",
        used_llm=True,
        provider_name="Pi 5 Ollama",
        model="qwen2.5:7b",
    )

    # 3. Local autonomous trait drift & automatic zero-LLM milestones (7+ days alive, -7C winter, 74C CPU)
    before_morale = soul.identity.morale
    milestones = soul.tick_local_autonomy(
        plugin_id="tarantino_fan",
        emotion="pulp_fiction",
        hour=9,
        ambient_data={"temp_c": -7.2, "cpu_temp_c": 74.0},
    )
    assert len(milestones) == 3  # 7 days alive + freezing Nordic day + Pi CPU spike
    assert soul.identity.morale >= before_morale

    # 4. Anti-repeat trait-driven offline emotion rotation on core_hoodie
    valid = ["smug", "coffee", "coding", "idea", "bored", "facepalm", "vibing", "thumbs_up", "sleep"]
    em1 = soul.choose_offline_emotion(
        plugin_id="core_hoodie", valid_emotions=valid, previous_emotion=None, hour=9
    )
    em2 = soul.choose_offline_emotion(
        plugin_id="core_hoodie", valid_emotions=valid, previous_emotion=em1, hour=9
    )
    assert em1 != "sleep"
    assert em2 != "sleep"
    assert em2 != em1

    # Role-specific plugin keeps its exact requested outfit sprite
    assert (
        soul.choose_offline_emotion(
            plugin_id="tarantino_fan",
            valid_emotions=["idle_coffee", "kill_bill", "django"],
            preferred_emotion="kill_bill",
            previous_emotion="kill_bill",
        )
        == "kill_bill"
    )

    # 5. Live telemetry + memory + replay-bank offline caption composer avoids repeats
    seen_caps: list[str] = []
    for _ in range(8):
        cap = soul.compose_offline_caption(
            plugin_id="core_hoodie",
            hour=10,
            day_of_week="Wednesday",
            recent_captions=seen_caps,
            ambient_data={"temp_c": 2.0, "weather": "light rain", "cpu_temp_c": 46.0, "ram_pct": 38.0, "online": True},
        )
        assert len(cap) <= 70
        assert cap.isascii()
        assert cap not in seen_caps
        seen_caps.append(cap)
        soul.identity.total_thoughts += 1


def test_rolling_offline_deck_reservoir_and_autonomous_soul_evolution_proposal(tmp_path: Path) -> None:
    soul = SoulEngine(tmp_path / "soul")

    # Mock LLM returning 5 captions/bucket twice with different lines -> rolling merge retains >5 per bucket!
    batch_num = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "qwen2.5:7b"}]})
        batch_num["n"] += 1
        n = batch_num["n"]
        payload = {
            "idle": [f"Idle wave {n} caption {i}." for i in range(5)],
            "night": [f"Night wave {n} caption {i}." for i in range(5)],
            "weekend": [f"Weekend wave {n} caption {i}." for i in range(5)],
            "cabin_fever_mild": [f"Mild CF wave {n} caption {i}." for i in range(5)],
            "cabin_fever_deep": [f"Deep CF wave {n} caption {i}." for i in range(5)],
        }
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": __import__("json").dumps(payload)}}]},
        )

    cfg = Settings(
        data_dir=str(tmp_path / "data"),
        gemini_api_key="",
        llm_base_url="http://local.lan/v1",
        llm_model="qwen2.5:7b",
    )
    router = ModelRouter(cfg, http_transport=httpx.MockTransport(handler))

    assert asyncio.run(soul.refresh_offline_deck(router, items_per_bucket=5)) is True
    assert len(soul.deck.captions["idle"]) == 5

    # Second refresh merges new 5 + prior 5 = 10 unique captions per bucket (rolling reservoir!)
    soul._last_deck_attempt_utc = None
    assert asyncio.run(soul.refresh_offline_deck(router, items_per_bucket=5)) is True
    assert len(soul.deck.captions["idle"]) == 10
    health = soul.get_autonomous_health_summary()
    assert health["offline_deck_total"] == 50

    # Evolution Engine detects repetitive offline fallback cycles and proposes an `autonomous_soul` upgrade!
    log_store = BehaviorLogStore(tmp_path / "data" / "behavior_log.jsonl")
    day_key = "2026-12-17"
    for i in range(6):
        cap = "Repeated offline line." if i % 2 == 0 else "Second offline line."
        ts = f"{day_key}T1{i}:00:00+00:00"
        log_store.record(
            HistoryEntry(
                timestamp=ts,
                created_at=ts,
                trigger="scheduled",
                source="scheduled",
                transition=BehaviorTransition(
                    to=BehaviorSnapshot(plugin_id="core_hoodie", emotion="bored", caption=cap)
                ),
                reason="offline fallback",
                plugin_id="core_hoodie",
                emotion="bored",
                caption=cap,
                used_llm=False,
                model="autonomous-soul",
            )
        )

    metrics = compute_daily_metrics(log_store.get_recent_entries(limit=50), day_key)
    assert metrics["offline_fallback_decisions"] == 6
    assert metrics["fallback_ratio"] == 1.0
    assert metrics["offline_caption_diversity"] < 0.5

    evo = EvolutionEngine(cfg, log_store, model_router=None, soul=soul)
    prop = asyncio.run(
        evo.generate_proposal(
            installed_plugins=[],
            now_local=datetime(2026, 12, 17, 23, 0, tzinfo=timezone.utc),
        )
    )
    assert prop.category == "autonomous_soul"
    assert "Autonomous Soul" in prop.title


def test_evolved_persona_black_coffee_late_night_and_holiday_anti_cliche(tmp_path: Path) -> None:
    from app.core.brain import SlothBrain
    from app.core.plugin_base import PluginContext, PluginManifest
    from app.core.plugin_manager import LoadedPlugin, ResolvedContext
    from app.core.soul import DEFAULT_OFFLINE_DECK, EXTENDED_OFFLINE_DECK
    from app.models import ActiveFrameState

    # 1. Every built-in offline caption must be strictly <= 70 plain ASCII chars (no emojis)
    for deck in (DEFAULT_OFFLINE_DECK, EXTENDED_OFFLINE_DECK):
        for bucket, lines in deck.items():
            assert lines, f"Empty bucket: {bucket}"
            for line in lines:
                assert len(line) <= 70, f"Caption too long ({len(line)}): {line!r}"
                assert line.isascii(), f"Non-ASCII caption: {line!r}"

    cfg = Settings(
        data_dir=str(tmp_path / "data"),
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
    )
    soul = SoulEngine(cfg.data_path / "soul")
    ctx = soul.format_soul_context_for_prompt()
    assert "persona_traits" in ctx
    assert "black filter coffee" in ctx["persona_traits"]["coffee_preference"].lower()
    assert "no sugar" in ctx["persona_traits"]["coffee_preference"].lower() or "zero sugar" in ctx["persona_traits"]["coffee_preference"].lower()
    assert "stockholm" in ctx["persona_traits"]["coding_rhythm"].lower()

    # 2. When jewish_holidays dominates offline after candle/hygge imagery, pivot to silent-compiler & black-coffee quips
    recent = ["Lighting Hanukkah candles and enjoying warm candle hygge tonight."]
    holiday_fallbacks = [
        "Warm candle hygge and glowing menorah candles on the desk.",
        "Cozy candlelight hygge evening with festive candles.",
    ]
    generated: list[str] = []
    for _ in range(4):
        cap = soul.compose_offline_caption(
            plugin_id="jewish_holidays",
            hour=22,
            day_of_week="Friday",
            recent_captions=recent + generated,
            ambient_data={"online": True},
            plugin_fallbacks=holiday_fallbacks,
        )
        assert len(cap) <= 70 and cap.isascii()
        assert "candle" not in cap.lower() and "hygge" not in cap.lower()
        assert cap not in generated
        generated.append(cap)
        soul.identity.total_thoughts += 1

    assert any("compiler" in c.lower() or "coffee" in c.lower() for c in generated)

    # 3. SlothBrain._decide_fallback and _build_prompt enforce the same variety guard for jewish_holidays
    brain = SlothBrain(cfg, soul=soul)
    manifest = PluginManifest(
        id="jewish_holidays",
        name="Jewish Holidays",
        sprites={"hanukkah": "Festive dreidel & glowing mood"},
    )
    dummy_lp = LoadedPlugin(
        plugin=None,  # type: ignore[arg-type]
        manifest=manifest,
        plugin_dir=tmp_path,
        enabled=True,
        settings={},
    )
    resolved = ResolvedContext(
        timestamp_iso="2026-12-18T22:30:00+01:00",
        local_time_str="22:30",
        local_date_str="Fri 18 Dec",
        day_of_week="Friday",
        hour=22,
        is_sleep_time=False,
        active_plugin_id="jewish_holidays",
        active_plugin_name="Jewish Holidays",
        active_context=PluginContext(
            badge="HANUKKAH",
            summary="Hanukkah night 5 in Stockholm.",
            preferred_emotion="hanukkah",
            fallback_captions=holiday_fallbacks,
        ),
        ambient_data={"online": True},
    )

    fallback_res = brain._decide_fallback(
        resolved,
        dummy_lp,
        recent_captions=recent,
        reason_prefix="Offline fallback",
        model_label="autonomous-soul",
        prefer_soul_deck=False,
    )
    fb_cap = fallback_res.frame_state.caption
    assert len(fb_cap) <= 70 and fb_cap.isascii()
    assert "candle" not in fb_cap.lower() and "hygge" not in fb_cap.lower()

    prompt_text = brain._build_prompt(
        resolved,
        dummy_lp,
        recent_log_json='[{"caption": "Glowing candles and candle hygge."}]',
        trigger="scheduled",
        previous_state=ActiveFrameState(
            plugin_id="jewish_holidays",
            plugin_name="Jewish Holidays",
            emotion="hanukkah",
            caption="Glowing candles and candle hygge.",
        ),
    )
    assert "VARIETY GUARD" in prompt_text
    assert "silent compilers" in prompt_text.lower()
    assert "black filter coffee" in prompt_text.lower()
