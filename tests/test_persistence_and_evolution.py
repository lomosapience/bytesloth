"""Tests for crash-safe atomic persistence, runtime state restoration, snapshot sampling, and EvolutionEngine."""

from __future__ import annotations

import io
import shutil
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.config import Settings
from app.core.evolution import EvolutionProposalOutput, EvolutionUnavailableError
from app.core.model_router import LLMCompletionResult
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

        # No LLM configured -> 503 with NO local fallback proposal written
        r_fail = client.post("/api/evolution/propose")
        assert r_fail.status_code == 503
        assert not (data_dir / "proposals" / "proposals.jsonl").exists()

        # With an LLM completion -> persists proposal markdown + JSONL and allows status updates
        async def _fake_generate(schema_cls, **kwargs):
            return LLMCompletionResult(
                parsed=EvolutionProposalOutput(
                    tier="code",
                    category="new_behavior",
                    target_scope="registry",
                    title="Break repetitive fika streak",
                    inspired_by=["Repeated fika state"],
                    observations=["Observed 2 distinct moods today."],
                    expected_impact="Adds fresh follow-up variability.",
                    agy_prompt="Add a contrasting post-fika mood rule and verify with pytest.",
                ),
                provider_id="pool:mock",
                provider_name="mock (evolution)",
                provider_type="openai_compatible",
                model="mock-evo",
                latency_ms=42,
            )

        app.state.service.model_router.has_enabled_providers = lambda: True
        app.state.service.model_router.generate_structured = _fake_generate

        r_prop = client.post("/api/evolution/propose")
        assert r_prop.status_code == 200
        prop = r_prop.json()["proposal"]
        assert prop["used_llm"] is True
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


def test_experience_driven_evolution_metrics_streaks_transitions_and_soul(tmp_path: Path) -> None:
    import asyncio
    from app.core.brain import BehaviorLogStore
    from app.core.evolution import EvolutionEngine, compute_daily_metrics
    from app.core.soul import SoulEngine
    from app.models import BehaviorSnapshot, BehaviorTransition, HistoryEntry

    settings = Settings(gemini_api_key="", data_dir=str(tmp_path / "data"))
    log = BehaviorLogStore(settings.data_path / "behavior_log.jsonl")
    soul = SoulEngine(settings.data_path / "soul")
    soul.add_memory("Celebrated Barca 3-0 victory with cold beer.", category="sports")

    day = "2026-12-16"
    # Record a repetitive fika -> low_battery streak (chronological)
    sequence = [
        ("swedish_fika", "fika_eating", 15, "Eating kanelbulle #1."),
        ("swedish_fika", "low_battery", 16, "Dark at 3pm."),
        ("swedish_fika", "low_battery", 17, "Still dark."),
        ("swedish_fika", "low_battery", 18, "Battery low."),
        ("swedish_fika", "fika_eating", 15, "Eating kanelbulle #2."),
        ("swedish_fika", "low_battery", 16, "Dark again."),
    ]
    for idx, (pid, em, hr, cap) in enumerate(sequence):
        log.record(
            HistoryEntry(
                timestamp=f"{day}T{hr:02d}:{idx:02d}:00+00:00",
                created_at=f"{day}T{hr:02d}:{idx:02d}:00+00:00",
                trigger="scheduled",
                source="scheduled",
                transition=BehaviorTransition(
                    to=BehaviorSnapshot(plugin_id=pid, emotion=em, caption=cap)
                ),
                reason="test",
                plugin_id=pid,
                emotion=em,
                caption=cap,
                used_llm=True,
                context_snapshot={"hour": hr},
            )
        )

    plugins_info = [
        {
            "id": "swedish_fika",
            "priority": 45,
            "enabled": True,
            "sprites": {"fika_eating": "", "low_battery": "", "candle_hygge": ""},
        },
        {
            "id": "core_hoodie",
            "priority": 10,
            "enabled": True,
            "sprites": {"coding": "", "coffee": ""},
        },
    ]

    entries = log.get_recent_entries(limit=200)
    metrics = compute_daily_metrics(entries, day, installed_plugins=plugins_info)
    assert metrics["dominant_plugin"] == "swedish_fika"
    assert metrics["dominant_plugin_pct"] == 100
    assert metrics["longest_same_emotion"] == "swedish_fika/low_battery"
    assert metrics["longest_same_emotion_streak"] == 3
    assert metrics["boredom_score"] > 50
    assert metrics["top_transitions"][0]["from"] == "swedish_fika/fika_eating"
    assert metrics["top_transitions"][0]["to"] == "swedish_fika/low_battery"
    assert metrics["top_transitions"][0]["count"] == 2
    assert "core_hoodie/coding" in metrics["unused_sprites"]
    assert "swedish_fika/candle_hygge" in metrics["unused_sprites"]

    # No local fallback: without an LLM provider, Evolution raises EvolutionUnavailableError
    from app.core.evolution import EvolutionUnavailableError

    evo_offline = EvolutionEngine(settings, log, soul=soul)
    with pytest.raises(EvolutionUnavailableError):
        asyncio.run(
            evo_offline.generate_proposal(
                installed_plugins=plugins_info,
                now_local=datetime(2026, 12, 16, 23, 0, tzinfo=TZ),
            )
        )
    assert not (settings.data_path / "proposals" / "proposals.jsonl").exists()

    # With an LLM router, soul memory + dominance + streak telemetry are fed into the prompt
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
                    category="new_behavior",
                    target_scope="registry",
                    title="Barca Victory Cooldown Shuffle",
                    inspired_by=["Barca 3-0 victory memory", "swedish_fika/low_battery 3x streak"],
                    observations=["swedish_fika took 100% share.", "low_battery repeated 3x."],
                    expected_impact="Introduces celebratory contrast after repeated low-battery frames.",
                    agy_prompt="Add post-streak shuffle behavior.",
                ),
                provider_id="pool:mock",
                provider_name="mock (evolution)",
                provider_type="openai_compatible",
                model="mock-evo",
                latency_ms=35,
            )

    evo = EvolutionEngine(settings, log, model_router=_FakeRouter(), soul=soul)
    prop = asyncio.run(
        evo.generate_proposal(
            installed_plugins=plugins_info,
            now_local=datetime(2026, 12, 16, 23, 0, tzinfo=TZ),
        )
    )
    assert prop.category == "new_behavior"
    assert prop.target_scope == "registry"
    assert prop.used_llm is True
    assert "Barca 3-0 victory" in captured["user_prompt"]
    assert '"longest_same_emotion_streak":3' in captured["user_prompt"]
    assert (settings.data_path / "proposals" / f"{prop.id}.md").exists()


