"""Tests for Autonomous Soul v2, Pool Budgets & Overrides, Smart Backoff & Soul Evolution."""

from __future__ import annotations

import asyncio
import json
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
)
from app.core.soul import LOCAL_BRAIN_MAX_CABIN_FEVER, SoulEngine
from app.models import (
    BehaviorSnapshot,
    BehaviorTransition,
    HistoryEntry,
)


def test_pool_budgets_live_config_override_and_legacy_chain_compat(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)

    # Legacy models_chain.json entries carrying retired `brain_power` must still load cleanly
    (data_dir / "models_chain.json").write_text(
        json.dumps(
            {
                "version": 2,
                "providers": [
                    {
                        "id": "legacy_ollama",
                        "name": "Legacy Ollama",
                        "provider_type": "openai_compat",
                        "base_url": "http://192.168.0.50:11434/v1",
                        "api_key": "",
                        "model": "qwen2.5:7b",
                        "timeout_sec": 10.0,
                        "enabled": True,
                        "priority": 1,
                        "brain_power": "turbo",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    cfg = Settings(
        data_dir=str(data_dir),
        gemini_api_key="test-key",
        llm_base_url="",
        llm_model="",
        refresh_interval_minutes=15,
    )
    router = ModelRouter(cfg)
    assert len(router.list_providers()) == 1
    assert router.list_providers()[0].id == "legacy_ollama"

    # Built-in per-pool budgets replace BrainPowerProfile cleanly
    evo_b = router.get_pool_budget("evolution")
    smart_b = router.get_pool_budget("smart")
    pulse_b = router.get_pool_budget("pulse")
    assert (
        evo_b.max_output_tokens == 2400
        and evo_b.memory_limit == 45
        and evo_b.deck_items_per_bucket == 12
    )
    assert (
        smart_b.max_output_tokens == 900
        and smart_b.memory_limit == 30
        and smart_b.recent_log_limit == 20
    )
    assert (
        pulse_b.max_output_tokens == 380
        and pulse_b.memory_limit == 14
        and pulse_b.recent_log_limit == 14
        and pulse_b.deck_items_per_bucket == 12
    )
    assert router.get_evolution_interval_hours() == 24

    # Live override in ./data/config/llm_router.yaml takes precedence on reload_pool_router()
    override_dir = data_dir / "config"
    override_dir.mkdir(parents=True)
    (override_dir / "llm_router.yaml").write_text(
        "version: 1\n"
        "scheduler:\n"
        "  evolution_interval_hours: 6\n"
        "  pulse_interval_minutes: 3\n"
        "providers:\n"
        "  gemini_free:\n"
        "    type: gemini\n"
        "    api_key_env: GEMINI_API_KEY\n"
        "models:\n"
        "  fast-m:\n"
        "    provider: gemini_free\n"
        "    model_name: gemini-3.5-flash-lite\n"
        "pools:\n"
        "  pulse:\n"
        "    models: [fast-m]\n"
        "    budget:\n"
        "      memory_limit: 16\n"
        "      recent_log_limit: 18\n"
        "      max_output_tokens: 512\n"
        "      shared_sprite_limit: 40\n",
        encoding="utf-8",
    )
    status = router.reload_pool_router()
    assert status is not None
    assert router.get_pool_budget("pulse").max_output_tokens == 512
    assert router.get_pool_budget("pulse").memory_limit == 16
    assert router.get_pool_budget("pulse").shared_sprite_limit == 40
    assert router.get_evolution_interval_hours() == 6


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

    from app.core.evolution import EvolutionProposalOutput, EvolutionUnavailableError
    from app.core.model_router import LLMCompletionResult
    import pytest

    # Without any LLM provider, Evolution refuses to emit a local fallback proposal
    evo_offline = EvolutionEngine(cfg, log_store, model_router=None, soul=soul)
    with pytest.raises(EvolutionUnavailableError):
        asyncio.run(
            evo_offline.generate_proposal(
                installed_plugins=[],
                now_local=datetime(2026, 12, 17, 23, 0, tzinfo=timezone.utc),
            )
        )

    # With an LLM router, offline_fallback_decisions & autonomous_soul_health reach the LLM prompt
    captured: dict[str, str] = {}

    class _FakeRouter:
        def has_enabled_providers(self) -> bool:
            return True

        def get_pool_budget(self, pool: str):
            from app.core.llm_router.config import DEFAULT_POOL_BUDGETS

            return DEFAULT_POOL_BUDGETS[pool]

        async def generate_structured(self, schema_cls, *, user_prompt: str, **kwargs):
            captured["user_prompt"] = user_prompt
            return LLMCompletionResult(
                parsed=EvolutionProposalOutput(
                    tier="code",
                    category="autonomous_soul",
                    target_scope="registry",
                    title="Enrich Autonomous Soul offline variety",
                    inspired_by=["6 repetitive offline fallback cycles"],
                    observations=["Offline caption diversity fell below 0.5."],
                    expected_impact="Improves offline rotation quality.",
                    agy_prompt="Expand offline deck templates.",
                ),
                provider_id="pool:mock",
                provider_name="mock (evolution)",
                provider_type="openai_compatible",
                model="mock-evo",
                latency_ms=25,
            )

    evo = EvolutionEngine(cfg, log_store, model_router=_FakeRouter(), soul=soul)
    prop = asyncio.run(
        evo.generate_proposal(
            installed_plugins=[],
            now_local=datetime(2026, 12, 17, 23, 0, tzinfo=timezone.utc),
        )
    )
    assert prop.category == "autonomous_soul"
    assert prop.used_llm is True
    assert '"offline_fallback_decisions":6' in captured["user_prompt"]
    assert "autonomous_soul_health" in captured["user_prompt"]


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


def test_soul_streak_assessment_weighted_shuffle_and_memory_recall(tmp_path: Path) -> None:
    from app.core.soul import (
        SHUFFLE_PLUGIN_QUIPS,
        STREAK_SHUFFLE_EXCLUDED,
    )

    # All built-in shuffle quips must stay strictly < 70 plain ASCII chars with no candle/hygge tokens
    for pid, quips in SHUFFLE_PLUGIN_QUIPS.items():
        assert quips, f"Empty quips for {pid}"
        for q in quips:
            assert len(q) < 70, f"Quip too long ({len(q)}): {q!r}"
            assert q.isascii(), f"Non-ASCII quip: {q!r}"
            assert not SoulEngine._has_candle_hygge_imagery(q)

    # 1. Exact boundary: 20 consecutive plugin transitions with varied emotions & captions -> no break
    soul = SoulEngine(tmp_path / "soul_boundary")
    emotions = ["smug", "coding", "coffee", "idea", "vibing"]
    for i in range(20):
        soul.record_thought(
            trigger="scheduled",
            plugin_id="core_hoodie",
            emotion=emotions[i % len(emotions)],
            caption=f"Distinct thought number {i} on the Stockholm desk.",
        )
    a20 = soul.assess_streak_and_boredom()
    assert a20.plugin_streak == 20
    assert a20.boredom_score <= 80
    assert a20.should_break is False

    # 2. 21st transition on the same plugin crosses > 20 -> triggers break
    soul.record_thought(
        trigger="scheduled",
        plugin_id="core_hoodie",
        emotion=emotions[20 % len(emotions)],
        caption="Distinct thought number 20 on the Stockholm desk.",
    )
    a21 = soul.assess_streak_and_boredom()
    assert a21.plugin_streak == 21
    assert a21.should_break is True
    assert "plugin" in a21.reason
    assert soul.get_autonomous_health_summary()["streak_break_active"] is True

    # 3. 21 consecutive identical emotions triggers emotion streak break (and sleep entries are ignored)
    soul_em = SoulEngine(tmp_path / "soul_em")
    for i in range(21):
        soul_em.record_thought(
            trigger="scheduled",
            plugin_id="tarantino_fan",
            emotion="pulp_fiction",
            caption=f"Tarantino watch session #{i} with black filter coffee.",
        )
    for _ in range(5):
        soul_em.record_thought(
            trigger="sleep",
            plugin_id="core_hoodie",
            emotion="sleep",
            caption="Zzz... defragging brain.",
        )
    a_em = soul_em.assess_streak_and_boredom()
    assert a_em.emotion_streak == 21
    assert a_em.should_break is True
    assert "emotion" in a_em.reason

    # 4. Pure sleep entries do NOT trigger streak breaking
    soul_sleep = SoulEngine(tmp_path / "soul_sleep")
    for i in range(25):
        soul_sleep.record_thought(
            trigger="sleep",
            plugin_id="core_hoodie",
            emotion="sleep",
            caption=f"Sleep cycle {i}",
        )
    a_sleep = soul_sleep.assess_streak_and_boredom()
    assert a_sleep.plugin_streak == 0
    assert a_sleep.should_break is False

    # 5. High boredom (> 80) triggers early even with only 6 entries
    soul_bored = SoulEngine(tmp_path / "soul_bored")
    for _ in range(6):
        soul_bored.record_thought(
            trigger="scheduled",
            plugin_id="core_hoodie",
            emotion="bored",
            caption="Same old line again.",
        )
    a_bored = soul_bored.assess_streak_and_boredom()
    assert a_bored.boredom_score > 80
    assert a_bored.should_break is True

    # 6. Weighted shuffle excludes current & critical/non-shuffle namespaces, favors priority plugins
    pool = [
        "core_hoodie",
        "stockholm_transit",
        "weekend_dj",
        "tech_radar",
        "system_vitals",
        "perimeter_defender",
        "direct_chat",
        "core",
    ]
    picks = [
        soul.select_weighted_shuffle_plugin(
            current_plugin="core_hoodie",
            active_plugins=pool,
            recent_plugins=[],
            seed=s,
        )
        for s in range(60)
    ]
    assert all(p not in STREAK_SHUFFLE_EXCLUDED and p != "core_hoodie" for p in picks)
    assert len(set(picks)) >= 2
    assert any(p in {"stockholm_transit", "weekend_dj", "tech_radar"} for p in picks)

    # 7. Core memory recall strips emojis, enforces strictly < 70 plain ASCII, rotates & avoids candles
    soul.add_memory("Glowing candle hygge ritual in winter.", category="routine")
    soul.add_memory(
        "Built a clean Pi Zero diff at 02:15 with black coffee ☕🚀 and zero merge conflicts!",
        category="coding",
    )
    soul.add_memory("Watched SL commuter trains glide past Stockholm Central.", category="routine")
    _, c1 = soul.recall_core_memory_caption(recent_captions=[], avoid_candle_cliche=True, seed=0)
    assert c1 and len(c1) < 70 and c1.isascii()
    assert "candle" not in c1.lower() and "hygge" not in c1.lower()
    _, c2 = soul.recall_core_memory_caption(recent_captions=[c1], avoid_candle_cliche=True, seed=0)
    assert c2 and len(c2) < 70 and c2.isascii()
    assert c2 != c1


def test_brain_streak_breaker_offline_online_and_guardrails(tmp_path: Path) -> None:
    from app.core.brain import SlothBrain
    from app.core.plugin_base import PluginContext, PluginManifest
    from app.core.plugin_manager import LoadedPlugin, ResolvedContext
    from app.core.sprite_registry import SpriteRegistry
    from app.models import ActiveFrameState

    # Build lightweight dummy sprite files for active shuffle plugins (no PIL buffers kept in RAM)
    plugins_root = tmp_path / "plugins"
    test_plugins: dict[str, LoadedPlugin] = {}
    for pid, sprites in (
        ("core_hoodie", {"bored": "Bored", "coding": "Coding", "coffee": "Coffee", "sleep": "Sleep"}),
        ("stockholm_transit", {"bus_driver": "Bus driver", "captain": "Ferry captain"}),
        ("weekend_dj", {"vibing": "Turntable groove", "chill": "Chill set"}),
        ("tech_radar", {"scanning": "Scanning PRs", "alert": "Release radar"}),
        ("system_vitals", {"overheat": "Pi CPU overheat alert"}),
    ):
        sdir = plugins_root / pid / "sprites"
        sdir.mkdir(parents=True, exist_ok=True)
        for sid in sprites:
            (sdir / f"{sid}.png").write_bytes(b"PNG")
        manifest = PluginManifest(id=pid, name=pid.replace("_", " ").title(), sprites=sprites)
        test_plugins[pid] = LoadedPlugin(
            plugin=None,  # type: ignore[arg-type]
            manifest=manifest,
            plugin_dir=plugins_root / pid,
            enabled=True,
            settings={},
        )

    registry = SpriteRegistry()
    registry.rebuild(plugins=test_plugins)

    cfg = Settings(
        data_dir=str(tmp_path / "data"),
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
    )

    # A. Offline streak > 20 -> weighted shuffle switches into alternate plugin with < 70 ASCII caption
    soul_a = SoulEngine(cfg.data_path / "soul_a")
    soul_a.add_memory("Debugging late Stockholm kernel diffs on black filter coffee.", category="coding")
    for i in range(21):
        soul_a.record_thought(
            trigger="scheduled",
            plugin_id="core_hoodie",
            emotion="bored",
            caption=f"Waiting for something interesting #{i}.",
        )
    brain_a = SlothBrain(cfg, soul=soul_a, sprite_registry=registry)
    ctx_idle = ResolvedContext(
        timestamp_iso="2026-12-21T11:30:00+01:00",
        local_time_str="11:30",
        local_date_str="Mon 21 Dec",
        day_of_week="Monday",
        hour=11,
        is_sleep_time=False,
        active_plugin_id="core_hoodie",
        active_plugin_name="Core Hoodie",
        active_context=PluginContext(
            badge="DESK",
            summary="Quiet Monday desk loop.",
            preferred_emotion="bored",
            fallback_captions=["Nothing new on the desk."],
        ),
        ambient_data={"online": True},
    )
    prev_stuck = ActiveFrameState(
        plugin_id="core_hoodie",
        plugin_name="Core Hoodie",
        emotion="bored",
        caption="Waiting for something interesting #20.",
    )
    res_offline = asyncio.run(
        brain_a.decide(
            ctx_idle,
            test_plugins["core_hoodie"],
            recent_captions=["Waiting for something interesting #20."],
            previous_state=prev_stuck,
        )
    )
    assert res_offline.frame_state.plugin_id in {"stockholm_transit", "weekend_dj", "tech_radar"}
    assert len(res_offline.frame_state.caption) < 70
    assert res_offline.frame_state.caption.isascii()
    assert "Streak-break" in res_offline.reason

    # B. High boredom (> 80) with core memories and NO alternate plugins -> injects recalled core memory & rotates emotion
    soul_b = SoulEngine(cfg.data_path / "soul_b")
    soul_b.add_memory("Saved the homelab build with zero-sugar black filter coffee.", category="coding")
    for _ in range(6):
        soul_b.record_thought(
            trigger="scheduled",
            plugin_id="core_hoodie",
            emotion="bored",
            caption="Static idle desk loop.",
        )
    brain_b = SlothBrain(cfg, soul=soul_b, sprite_registry=None)
    res_mem = asyncio.run(
        brain_b.decide(
            ctx_idle,
            test_plugins["core_hoodie"],
            recent_captions=["Static idle desk loop."],
            previous_state=prev_stuck,
            active_plugins=[],
        )
    )
    assert res_mem.frame_state.plugin_id == "core_hoodie"
    assert res_mem.frame_state.emotion != "bored"
    assert "black filter coffee" in res_mem.frame_state.caption.lower()
    assert len(res_mem.frame_state.caption) < 70 and res_mem.frame_state.caption.isascii()

    # C. Online LLM prompt includes STREAK-BREAK DIRECTIVE; stubborn repeat gets broken into shuffled plugin
    captured_prompt = {"text": ""}

    def llm_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "qwen2.5:7b"}]})
        body = json.loads(request.content.decode("utf-8"))
        captured_prompt["text"] = body["messages"][-1]["content"]
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "emotion": "bored",
                                    "caption": "Same desk vibe, still bored in hoodie.",
                                    "memory_note": "",
                                    "reason": "Kept core_hoodie/bored.",
                                }
                            ),
                        }
                    }
                ]
            },
        )

    online_cfg = Settings(
        data_dir=str(tmp_path / "data_online"),
        gemini_api_key="",
        llm_base_url="http://local.lan/v1",
        llm_model="qwen2.5:7b",
    )
    online_router = ModelRouter(online_cfg, http_transport=httpx.MockTransport(llm_handler))
    brain_online = SlothBrain(online_cfg, model_router=online_router, soul=soul_a, sprite_registry=registry)
    res_online = asyncio.run(
        brain_online.decide(
            ctx_idle,
            test_plugins["core_hoodie"],
            recent_captions=["Waiting for something interesting #20."],
            previous_state=prev_stuck,
        )
    )
    assert "STREAK-BREAK DIRECTIVE" in captured_prompt["text"]
    assert res_online.used_llm is True
    assert res_online.frame_state.plugin_id in {"stockholm_transit", "weekend_dj", "tech_radar"}
    assert len(res_online.frame_state.caption) < 70 and res_online.frame_state.caption.isascii()

    # D. Guardrails: sleep, simulated scenarios, and autonomous alerts NEVER get hijacked
    ctx_sleep = ctx_idle.model_copy(update={"is_sleep_time": True})
    res_sleep = asyncio.run(
        brain_a.decide(ctx_sleep, test_plugins["core_hoodie"], recent_captions=[])
    )
    assert res_sleep.frame_state.plugin_id == "core_hoodie"
    assert res_sleep.frame_state.emotion == "sleep"

    ctx_sim = ctx_idle.model_copy(update={"simulated_scenario": "test_sim"})
    res_sim = asyncio.run(
        brain_a.decide(ctx_sim, test_plugins["core_hoodie"], recent_captions=[])
    )
    assert res_sim.frame_state.plugin_id == "core_hoodie"

    ctx_auto = ResolvedContext(
        timestamp_iso="2026-12-21T11:30:00+01:00",
        local_time_str="11:30",
        local_date_str="Mon 21 Dec",
        day_of_week="Monday",
        hour=11,
        is_sleep_time=False,
        active_plugin_id="system_vitals",
        active_plugin_name="System Vitals",
        active_context=PluginContext(
            badge="HOT!",
            summary="Pi CPU overheat at 82C",
            preferred_emotion="overheat",
            autonomous=True,
            fallback_captions=["Pi CPU at 82C. Throttling down cleanly."],
        ),
        ambient_data={"online": False},
    )
    res_auto = asyncio.run(
        brain_a.decide(ctx_auto, test_plugins["system_vitals"], recent_captions=[])
    )
    assert res_auto.frame_state.plugin_id == "system_vitals"
    assert res_auto.frame_state.emotion == "overheat"


def test_reflection_and_offline_deck_route_to_pulse_with_expanded_buckets(tmp_path: Path) -> None:
    """Background reflection & offline deck refresh default to `pulse` and support 12-item buckets."""
    from types import SimpleNamespace
    from app.core.soul import (
        EpisodicEntry,
        OfflineDeckOutput,
        ReflectedMemoryDraft,
        SoulReflectionOutput,
    )

    class _RecordingRouter:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        def has_enabled_providers(self) -> bool:
            return True

        async def generate_structured(
            self,
            schema: Any,
            *,
            pool: str = "pulse",
            max_output_tokens: int = 380,
            user_prompt: str = "",
            **kwargs: Any,
        ) -> Any:
            self.calls.append(
                {
                    "schema": schema.__name__,
                    "pool": pool,
                    "max_output_tokens": max_output_tokens,
                    "user_prompt": user_prompt,
                }
            )
            if schema is SoulReflectionOutput:
                parsed = SoulReflectionOutput(
                    new_memories=[ReflectedMemoryDraft(category="routine", text="Loves filter coffee.")],
                    personality_summary="Calm, caffeinated coder.",
                )
            else:
                lines = [f"Offline line {i}" for i in range(12)]
                parsed = OfflineDeckOutput(
                    idle=lines,
                    night=lines,
                    weekend=lines,
                    cabin_fever_mild=lines,
                    cabin_fever_deep=lines,
                )
            return SimpleNamespace(parsed=parsed, provider_name="stub", model="flash-lite")

    soul = SoulEngine(tmp_path / "soul")
    soul._episodic.append(
        EpisodicEntry(
            timestamp="2026-12-23T12:00:00Z",
            trigger="scheduled",
            plugin_id="core_hoodie",
            emotion="coding",
            caption="Compiling silently.",
            used_llm=True,
            model="flash-lite",
        )
    )
    router = _RecordingRouter()

    refl = asyncio.run(soul.run_reflection(router))
    assert len(refl["added_memories"]) == 1
    assert router.calls[0]["pool"] == "pulse"
    assert router.calls[0]["max_output_tokens"] == 600

    ok = asyncio.run(soul.refresh_offline_deck(router, items_per_bucket=12))
    assert ok is True
    assert router.calls[1]["pool"] == "pulse"
    assert router.calls[1]["max_output_tokens"] == 1920
    soul.timeline.close()


def test_manual_refresh_uses_smart_pool_recent_log_limit(tmp_path: Path) -> None:
    """manual_refresh queries smart pool's recent_log_limit instead of clamping to pulse's."""
    import shutil
    from app.core.brain import BrainResult
    from app.core.service import ByteSlothService
    from app.models import ActiveFrameState

    project_root = Path(__file__).resolve().parent.parent
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(project_root / "plugins" / "core_hoodie", plugins_dir / "core_hoodie")

    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
        evolution_enabled=False,
    )
    svc = ByteSlothService(cfg)
    recorded_limits: list[int] = []
    orig_format = svc.history.format_recent_for_llm

    def _spy_format(limit: int = 8) -> str:
        recorded_limits.append(limit)
        return orig_format(limit=limit)

    svc.history.format_recent_for_llm = _spy_format  # type: ignore[method-assign]

    async def _fake_decide(
        resolved: Any,
        active_lp: Any,
        recent_captions: list[str],
        **kwargs: Any,
    ) -> BrainResult:
        return BrainResult(
            frame_state=ActiveFrameState(
                plugin_id=active_lp.manifest.id,
                plugin_name=active_lp.manifest.name,
                emotion="idle",
                caption="Test caption.",
                badge="TEST",
                source=kwargs.get("trigger", "scheduled"),
                updated_at="2026-12-23T12:00:00Z",
            ),
            reason="Test",
            used_llm=False,
            model="stub",
            prompt_preview="",
            context_summary="",
        )

    svc.brain.decide = _fake_decide  # type: ignore[method-assign]

    asyncio.run(svc.refresh(source="manual_refresh"))
    asyncio.run(svc.refresh(source="scheduled"))

    assert recorded_limits == [20, 14]
