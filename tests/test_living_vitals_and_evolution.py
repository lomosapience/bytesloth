"""Tests for Action-Driven Living Vitals, Custom Stats & Parameter-Aware Evolution."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.config import Settings
from app.core.brain import BehaviorLogStore
from app.core.evolution import (
    EvolutionEngine,
    EvolutionProposalOutput,
    EvolutionUnavailableError,
    compute_vitals_telemetry,
)
from app.core.model_router import LLMCompletionResult
from app.core.soul import SoulEngine


def test_backward_compatible_legacy_identity_load(tmp_path: Path) -> None:
    """Existing 5-stat identity.json files migrate cleanly with sensible vital defaults."""
    soul_dir = tmp_path / "soul"
    soul_dir.mkdir(parents=True)
    legacy = {
        "birth_date": "2026-12-01",
        "sarcasm": 81,
        "curiosity": 77,
        "caffeine_need": 44,
        "morale": 82,
        "cabin_fever": 0,
        "days_alive": 17,
        "total_thoughts": 42,
    }
    (soul_dir / "identity.json").write_text(json.dumps(legacy), encoding="utf-8")

    soul = SoulEngine(soul_dir)
    assert soul.identity.sarcasm == 81
    assert soul.identity.morale == 82
    assert soul.identity.restfulness == 78
    assert soul.identity.fitness == 60
    assert soul.identity.focus == 68
    assert soul.identity.social == 65
    assert soul.identity.satiety == 72
    assert soul.identity.stress == 18
    assert soul.identity.discipline == 55
    assert soul.identity.coziness == 70
    assert soul.identity.custom_stats == {}


def test_every_action_updates_vitals_sleep_workout_fika_outage_and_custom_stats(tmp_path: Path) -> None:
    soul = SoulEngine(tmp_path / "soul")

    # 1. Workout (inferred emotion physics): raises fitness & morale, spends restfulness & lowers stress
    soul.identity.restfulness = 80
    soul.identity.fitness = 50
    soul.identity.stress = 40
    deltas_run = soul.apply_action_effects(
        plugin_id="daily_hobbies",
        emotion="running",
        hour=18,
        now_utc=datetime(2026, 12, 18, 17, 0, tzinfo=timezone.utc),
    )
    assert deltas_run["fitness"] > 0
    assert deltas_run["restfulness"] < 0
    assert deltas_run["stress"] < 0
    assert soul.identity.fitness == 56
    assert soul.identity.restfulness == 71  # -2 awake baseline - 7 running

    # 2. Sleep cycle: recharges restfulness and melts stress
    soul.identity.restfulness = 30
    soul.identity.stress = 50
    deltas_sleep = soul.apply_action_effects(
        plugin_id="core_hoodie",
        emotion="sleep",
        hour=2,
        is_sleep=True,
        now_utc=datetime(2026, 12, 18, 1, 0, tzinfo=timezone.utc),
    )
    assert deltas_sleep["restfulness"] == 10
    assert deltas_sleep["stress"] == -8
    assert soul.identity.restfulness == 40
    assert soul.identity.stress == 42

    # 3. Explicit plugin stat_deltas (Swedish Fika) + alias support (`mood` -> `morale`)
    soul.identity.caffeine_need = 75
    soul.identity.satiety = 40
    soul.identity.morale = 60
    deltas_fika = soul.apply_action_effects(
        plugin_id="swedish_fika",
        emotion="fika_cozy",
        hour=15,
        plugin_deltas={"caffeine_need": -15, "satiety": 14, "mood": 6, "stress": -6},
        now_utc=datetime(2026, 12, 18, 14, 0, tzinfo=timezone.utc),
    )
    assert deltas_fika["caffeine_need"] < 0
    assert deltas_fika["satiety"] > 0
    assert deltas_fika["morale"] == 6

    # 4. Register AI-evolved custom stat and verify direct deltas + next-day decay + persistence
    soul.register_custom_stat(
        "cinephile_hype",
        "Cinephile Hype",
        kind="vital",
        default=50,
        value=60,
        decay_per_day=-4,
        description="Tarantino cinema excitement gauge.",
    )
    direct = soul.apply_direct_deltas({"cinephile_hype": 12, "social": 8}, source="direct_chat")
    assert direct["cinephile_hype"] == 12
    assert soul.identity.custom_stats["cinephile_hype"].value == 72

    # Next calendar day triggers gentle daily decay on fitness, social, and custom_stats
    before_fit = soul.identity.fitness
    before_cine = soul.identity.custom_stats["cinephile_hype"].value
    soul.apply_action_effects(
        plugin_id="core_hoodie",
        emotion="smug",
        hour=10,
        now_utc=datetime(2026, 12, 19, 9, 0, tzinfo=timezone.utc),
    )
    assert soul.identity.fitness == before_fit - 3
    assert soul.identity.custom_stats["cinephile_hype"].value == before_cine - 4

    # Reload from disk preserves all new vitals and custom stats
    reloaded = SoulEngine(tmp_path / "soul")
    assert "cinephile_hype" in reloaded.identity.custom_stats
    assert reloaded.identity.custom_stats["cinephile_hype"].value == before_cine - 4


def test_vital_cues_and_brain_prompt_context(tmp_path: Path) -> None:
    soul = SoulEngine(tmp_path / "soul")
    soul.identity.restfulness = 18
    soul.identity.stress = 78
    soul.identity.fitness = 85

    ctx = soul.format_soul_context_for_prompt()
    assert ctx["vitals"]["restfulness"] == 18
    assert ctx["vitals"]["stress"] == 78
    assert ctx["vitals"]["fitness"] == 85
    cues_joined = " ".join(ctx["vital_cues"]).lower()
    assert "exhausted" in cues_joined
    assert "stressed" in cues_joined
    assert "physical shape" in cues_joined


def test_vitals_telemetry_and_vitals_evolution_proposal(tmp_path: Path) -> None:
    cfg = Settings(
        data_dir=str(tmp_path / "data"),
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
    )
    soul = SoulEngine(cfg.data_path / "soul")
    day_key = "2026-12-18"

    # Simulate an active plugin firing 4 times with zero explicit plugin stat_deltas
    for i in range(4):
        applied = soul.apply_action_effects(
            plugin_id="tarantino_fan",
            emotion="pulp_fiction",
            hour=14 + i,
            now_utc=datetime(2026, 12, 18, 13 + i, 0, tzinfo=timezone.utc),
        )
        soul.record_thought(
            trigger="scheduled",
            plugin_id="tarantino_fan",
            emotion="pulp_fiction",
            caption=f"Tarantino vibe check #{i}.",
            used_llm=True,
            model="local-qwen",
            provider_name="Pi 5",
            stat_deltas=applied,
            declared_plugin_deltas=False,
            now_utc=datetime(2026, 12, 18, 13 + i, 0, tzinfo=timezone.utc),
        )

    vtel = compute_vitals_telemetry(soul, day_key)
    assert vtel["episodes_analyzed"] == 4
    assert "tarantino_fan" in vtel["unmapped_active_plugins"]
    assert any("fitness flat" in s for s in vtel["saturated_or_flat_stats"])
    assert vtel["top_stat_movers"][0]["action"] == "tarantino_fan/pulp_fiction"

    # EvolutionEngine must NOT generate a local fallback proposal when no LLM is available
    log_store = BehaviorLogStore(cfg.data_path / "behavior_log.jsonl")
    evo_offline = EvolutionEngine(cfg, log_store, soul=soul)
    with pytest.raises(EvolutionUnavailableError):
        asyncio.run(
            evo_offline.generate_proposal(
                installed_plugins=[
                    {"id": "tarantino_fan", "priority": 40, "enabled": True, "sprites": {"pulp_fiction": "suit"}}
                ],
                now_local=datetime(2026, 12, 18, 21, 0),
            )
        )

    # With an LLM router, vitals_telemetry is fed into the prompt and the LLM proposal is persisted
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
                    category="vitals_evolution",
                    target_scope="registry",
                    title="Rebalance vitals for tarantino_fan",
                    inspired_by=["tarantino_fan unmapped", "fitness flat"],
                    observations=["tarantino_fan had no explicit stat_deltas.", "fitness remained flat."],
                    expected_impact="Keeps living vitals responsive.",
                    agy_prompt="Add stat_deltas for tarantino_fan.",
                ),
                provider_id="pool:mock",
                provider_name="mock (evolution)",
                provider_type="openai_compatible",
                model="mock-evo",
                latency_ms=30,
            )

    evo = EvolutionEngine(cfg, log_store, model_router=_FakeRouter(), soul=soul)
    proposal = asyncio.run(
        evo.generate_proposal(
            installed_plugins=[
                {"id": "tarantino_fan", "priority": 40, "enabled": True, "sprites": {"pulp_fiction": "suit"}}
            ],
            now_local=datetime(2026, 12, 18, 21, 0),
        )
    )
    assert proposal.category == "vitals_evolution"
    assert proposal.used_llm is True
    assert "tarantino_fan" in captured["user_prompt"]
    assert "fitness flat" in captured["user_prompt"]


def test_local_plugin_mappings_custom_stats_and_tapered_recovery_curves(tmp_path: Path) -> None:
    # Isolate soul under tmp_path/data/soul so local_plugins/vital_mappings.json resolves cleanly
    data_dir = tmp_path / "data"
    soul = SoulEngine(data_dir / "soul")

    # 1. Explicit idempotent registration of network_curiosity and shabbat_serenity via register_custom_stat()
    registered = soul.register_local_evolution_stats()
    assert "network_curiosity" in registered
    assert "shabbat_serenity" in registered
    assert soul.identity.custom_stats["network_curiosity"].value == 55
    assert soul.identity.custom_stats["shabbat_serenity"].value == 60

    soul.identity.custom_stats["network_curiosity"].value = 68
    soul.register_local_evolution_stats()
    assert soul.identity.custom_stats["network_curiosity"].value == 68  # preserves existing value

    reloaded = SoulEngine(data_dir / "soul")
    assert "network_curiosity" in reloaded.identity.custom_stats
    assert "shabbat_serenity" in reloaded.identity.custom_stats
    assert reloaded.identity.custom_stats["network_curiosity"].value == 68

    # 2. Automatic registration + vital deltas for lan_radar & jewish_holidays
    fresh = SoulEngine(tmp_path / "fresh_data" / "soul")
    d_newcomer = fresh.apply_action_effects(
        plugin_id="lan_radar",
        emotion="newcomer",
        hour=14,
        now_utc=datetime(2026, 12, 21, 13, 0, tzinfo=timezone.utc),
    )
    assert "network_curiosity" in fresh.identity.custom_stats
    assert d_newcomer["network_curiosity"] == 10
    assert fresh.identity.custom_stats["network_curiosity"].value == 65

    d_welcome = fresh.apply_action_effects(
        plugin_id="lan_radar",
        emotion="welcome_home",
        hour=17,
        now_utc=datetime(2026, 12, 21, 16, 0, tzinfo=timezone.utc),
    )
    assert d_welcome["network_curiosity"] == 5
    assert d_welcome["social"] > 0

    fresh.identity.stress = 45
    d_shabbat = fresh.apply_action_effects(
        plugin_id="jewish_holidays",
        emotion="shabbat_kiddush",
        hour=18,
        now_utc=datetime(2026, 12, 21, 17, 0, tzinfo=timezone.utc),
    )
    assert "shabbat_serenity" in fresh.identity.custom_stats
    assert d_shabbat["shabbat_serenity"] == 10
    assert d_shabbat["stress"] < 0
    assert d_shabbat["restfulness"] > 0
    assert d_shabbat["satiety"] > 0

    d_hanukkah = fresh.apply_action_effects(
        plugin_id="jewish_holidays",
        emotion="hanukkah_menorah",
        hour=19,
        now_utc=datetime(2026, 12, 21, 18, 0, tzinfo=timezone.utc),
    )
    assert d_hanukkah["shabbat_serenity"] == 7

    # 3. Runtime override from ./data/local_plugins/vital_mappings.json
    local_dir = tmp_path / "fresh_data" / "local_plugins"
    local_dir.mkdir(parents=True, exist_ok=True)
    (local_dir / "vital_mappings.json").write_text(
        json.dumps(
            {
                "version": 1,
                "custom_stats": {
                    "network_curiosity": {
                        "label": "Network Curiosity",
                        "kind": "vital",
                        "default": 55,
                        "decay_per_day": -3,
                    }
                },
                "plugins": {
                    "custom_local_sensor": {
                        "custom_stats": ["network_curiosity"],
                        "emotions": {
                            "default": {"network_curiosity": 4, "restfulness": 3, "morale": 2}
                        },
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    before_nc = fresh.identity.custom_stats["network_curiosity"].value
    d_custom = fresh.apply_action_effects(
        plugin_id="custom_local_sensor",
        emotion="ping",
        hour=15,
        now_utc=datetime(2026, 12, 21, 14, 0, tzinfo=timezone.utc),
    )
    assert d_custom["network_curiosity"] == 4
    assert fresh.identity.custom_stats["network_curiosity"].value == before_nc + 4

    # 4. Tapered decay + low-vital micro-recovery + unmapped active nudge prevent pinning at 0
    endurance = SoulEngine(tmp_path / "endurance_data" / "soul")
    endurance.identity.restfulness = 20
    endurance.identity.satiety = 20
    for step in range(60):
        # Mix unmapped active plugin and core_hoodie passive cycles across awake hours
        pid = "unmapped_active_gadget" if step % 3 == 0 else "core_hoodie"
        endurance.apply_action_effects(
            plugin_id=pid,
            emotion="ambient_tick",
            hour=(9 + step) % 24,
            now_utc=datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc),
        )
        assert endurance.identity.restfulness > 0
        assert endurance.identity.satiety > 0

    assert endurance.identity.restfulness > 0
    assert endurance.identity.satiety > 0


def test_swedish_fika_nordic_grit_and_ceiling_homeostasis(tmp_path: Path) -> None:
    soul = SoulEngine(tmp_path / "homeostasis_data" / "soul")
    assert soul.has_plugin_vital_mapping("swedish_fika") is True
    assert soul.has_plugin_vital_mapping("lan_radar") is True

    # swedish_fika registers nordic_grit automatically and applies mood-specific deltas
    d_fika = soul.apply_action_effects(
        plugin_id="swedish_fika",
        emotion="fika_cozy",
        hour=15,
        now_utc=datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc),
    )
    assert "nordic_grit" in soul.identity.custom_stats
    assert d_fika["nordic_grit"] == 4
    assert d_fika["caffeine_need"] < 0
    assert d_fika["satiety"] > 0

    d_winter = soul.apply_action_effects(
        plugin_id="swedish_fika",
        emotion="winter_blues",
        hour=16,
        now_utc=datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc),
    )
    assert d_winter["nordic_grit"] == 5

    d_snow = soul.apply_action_effects(
        plugin_id="swedish_fika",
        emotion="snow_walk",
        hour=12,
        now_utc=datetime(2026, 12, 23, 11, 0, tzinfo=timezone.utc),
    )
    assert d_snow["nordic_grit"] == 7
    assert d_snow["fitness"] > 0

    # Saturated vitals gently drift off 100 ceiling; evening tapers caffeine_need; daytime high caffeine adds mild stress
    soul.identity.morale = 100
    soul.identity.focus = 100
    soul.identity.social = 100
    soul.identity.fitness = 100
    soul.identity.caffeine_need = 95
    soul.identity.stress = 0
    soul.register_custom_stat("network_curiosity", "Network Curiosity", kind="vital", default=55, value=100)

    d_day = soul.apply_action_effects(
        plugin_id="core_hoodie",
        emotion="coding",
        hour=14,
        now_utc=datetime(2026, 12, 23, 13, 0, tzinfo=timezone.utc),
    )
    assert d_day["morale"] == -1
    assert d_day["social"] == -1
    assert d_day["fitness"] == -1
    assert d_day["network_curiosity"] == -1
    assert d_day["stress"] == 2  # daytime high caffeine_need adds mild edginess
    assert soul.identity.stress == 2

    d_evening = soul.apply_action_effects(
        plugin_id="core_hoodie",
        emotion="cozy",
        hour=21,
        now_utc=datetime(2026, 12, 23, 20, 0, tzinfo=timezone.utc),
    )
    assert d_evening["caffeine_need"] == -2
