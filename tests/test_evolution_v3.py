"""Tests for Evolution Engine v3: quadrant snapshots, 7d baseline, Tier-1 apply/rollback, impacts & wishes."""

from __future__ import annotations

import asyncio
import json
import shutil
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

from app.config import Settings
from app.core.brain import BehaviorLogStore
from app.core.evolution import (
    AutoPatchCustomStat,
    AutoPatchDialogueRule,
    AutoPatchOfflineQuips,
    AutoPatchSettingTweak,
    AutoPatchSpec,
    EvolutionEngine,
    EvolutionProposalOutput,
    EvolutionUnavailableError,
    SnapshotSampler,
    compute_daily_metrics,
    sanitize_auto_patch_against_plugins,
)
from app.core.model_router import LLMCompletionResult
from app.core.plugin_manager import PluginManager
from app.core.service import ByteSlothService
from app.main import create_app
from app.models import BehaviorSnapshot, BehaviorTransition, HistoryEntry

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("Europe/Stockholm")


def _dummy_png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("1", (250, 122), 1).save(buf, format="PNG")
    return buf.getvalue()


def _make_entry(
    *,
    ts: str,
    plugin_id: str,
    emotion: str,
    caption: str,
    hour: int = 12,
    used_llm: bool = True,
) -> HistoryEntry:
    return HistoryEntry(
        timestamp=ts,
        created_at=ts,
        trigger="scheduled",
        source="scheduled",
        transition=BehaviorTransition(
            to=BehaviorSnapshot(plugin_id=plugin_id, emotion=emotion, caption=caption)
        ),
        reason="test",
        plugin_id=plugin_id,
        emotion=emotion,
        caption=caption,
        used_llm=used_llm,
        context_snapshot={"hour": hour},
    )


def _isolated_plugins(tmp_path: Path) -> Path:
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    for pid in ("core_hoodie", "celebrations", "swedish_fika"):
        shutil.copytree(PROJECT_ROOT / "plugins" / pid, plugins_dir / pid)
    return plugins_dir


def test_quadrant_snapshot_sampler_and_rolling_baseline_7d(tmp_path: Path) -> None:
    # 1. Time-quadrant SnapshotSampler captures max 1 per quadrant (morning/afternoon/evening/night)
    snap_dir = tmp_path / "snapshots"
    sampler = SnapshotSampler(snap_dir, max_per_day=4)
    png = _dummy_png_bytes()
    day = "2026-12-20"

    assert sampler.maybe_capture(png, plugin_id="core_hoodie", emotion="coding", now_local=datetime(2026, 12, 20, 9, 0, tzinfo=TZ)) is not None
    # Same morning quadrant blocked even for different plugin/emotion
    assert sampler.maybe_capture(png, plugin_id="swedish_fika", emotion="fika_cozy", now_local=datetime(2026, 12, 20, 10, 30, tzinfo=TZ)) is None
    # Afternoon, evening, night quadrants succeed when state is distinct
    assert sampler.maybe_capture(png, plugin_id="swedish_fika", emotion="fika_cozy", now_local=datetime(2026, 12, 20, 15, 0, tzinfo=TZ)) is not None
    assert sampler.maybe_capture(png, plugin_id="core_hoodie", emotion="chill", now_local=datetime(2026, 12, 20, 19, 0, tzinfo=TZ)) is not None
    assert sampler.maybe_capture(png, plugin_id="core_hoodie", emotion="coffee", now_local=datetime(2026, 12, 20, 23, 30, tzinfo=TZ)) is not None

    # Reloaded sampler respects quadrants already on disk
    sampler_reloaded = SnapshotSampler(snap_dir, max_per_day=4)
    assert sampler_reloaded.maybe_capture(png, plugin_id="core_hoodie", emotion="happy", now_local=datetime(2026, 12, 20, 14, 0, tzinfo=TZ)) is None

    listed = sampler_reloaded.list_day_snapshots(day)
    assert len(listed) == 4
    assert [p.name.split("_", 1)[0] for p in listed] == ["morning", "afternoon", "evening", "night"]

    # 2. Rolling 7-day baseline inside compute_daily_metrics
    entries = [
        # Today (high boredom, single repetitive caption)
        _make_entry(ts="2026-12-20T12:00:00+00:00", plugin_id="core_hoodie", emotion="chill", caption="Same old desk line."),
        _make_entry(ts="2026-12-20T13:00:00+00:00", plugin_id="core_hoodie", emotion="chill", caption="Same old desk line."),
        _make_entry(ts="2026-12-20T14:00:00+00:00", plugin_id="core_hoodie", emotion="chill", caption="Same old desk line."),
        # Yesterday (diverse)
        _make_entry(ts="2026-12-19T10:00:00+00:00", plugin_id="core_hoodie", emotion="coding", caption="Quiet morning diff."),
        _make_entry(ts="2026-12-19T15:00:00+00:00", plugin_id="swedish_fika", emotion="fika_cozy", caption="Pouring dark roast."),
        _make_entry(ts="2026-12-19T20:00:00+00:00", plugin_id="celebrations", emotion="birthday_party", caption="Party hat deployed."),
        # Two days ago
        _make_entry(ts="2026-12-18T11:00:00+00:00", plugin_id="core_hoodie", emotion="smug", caption="Zero warnings today."),
    ]
    metrics = compute_daily_metrics(entries, "2026-12-20")
    b7 = metrics["baseline_7d"]
    assert b7["days_covered"] == 3
    assert b7["chronic_dominant_plugins"]["core_hoodie"] == 5
    assert b7["boredom_vs_baseline"] > 0


def test_auto_patch_validation_bounds(tmp_path: Path) -> None:
    # Vital delta outside -15..+15 must raise ValidationError
    with pytest.raises(ValidationError, match="-15..+15"):
        AutoPatchSpec(
            vital_mappings={"core_hoodie": {"coding": {"morale": 25}}},
        )

    # plugin_setting tweak without plugin_id must raise ValidationError
    with pytest.raises(ValidationError, match="plugin_id"):
        AutoPatchSettingTweak(target="plugin_setting", plugin_id="", key="max_display_hours", value=1)

    # Unknown plugin setting key is rejected cleanly by service validator
    plugins_dir = _isolated_plugins(tmp_path)
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
        evolution_enabled=False,
    )
    pm = PluginManager(cfg)
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    svc = ByteSlothService(cfg, plugin_manager=pm)
    prop = svc.evolution.register_custom_proposal(
        EvolutionProposalOutput(
            tier="micro",
            category="vitals_evolution",
            target_scope="local",
            title="Invalid setting tweak",
            observations=["Obs 1", "Obs 2"],
            expected_impact="Should fail validation.",
            auto_patch=AutoPatchSpec(
                settings_tweaks=[
                    AutoPatchSettingTweak(
                        target="plugin_setting",
                        plugin_id="celebrations",
                        key="nonexistent_setting",
                        value=True,
                    )
                ]
            ),
            agy_prompt="Test patch",
        ),
        now_local=datetime(2026, 12, 22, 12, 0, tzinfo=TZ),
        used_llm=False,
        model="test",
    )
    with pytest.raises(ValueError, match="Unknown setting"):
        svc.apply_evolution_patch(prop.id)


def test_tier1_apply_patch_live_effect_and_full_rollback(tmp_path: Path) -> None:
    plugins_dir = _isolated_plugins(tmp_path)
    data_dir = tmp_path / "data"
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
        plugins_dir=str(plugins_dir),
        data_dir=str(data_dir),
        hub_registry_dir=str(tmp_path / "hub"),
        evolution_enabled=False,
        spotlight_every_n_cycles=4,
    )
    pm = PluginManager(cfg)
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    svc = ByteSlothService(cfg, plugin_manager=pm)

    orig_idle_quips = list(svc.soul.deck.captions.get("idle", []))
    assert "vinyl_calm" not in svc.soul.identity.custom_stats
    assert svc.plugin_manager.spotlight_every_n_cycles == 4

    patch = AutoPatchSpec(
        summary="Add vinyl_calm stat, swedish_fika deltas, late-night rule, idle quip & cadence tweak.",
        custom_stats=[
            AutoPatchCustomStat(
                key="vinyl_calm",
                label="Vinyl Calm",
                kind="vital",
                default=55,
                decay_per_day=-1,
                description="Chill level from spinning synthwave records.",
            )
        ],
        vital_mappings={
            "core_hoodie": {"chill": {"vinyl_calm": 6, "stress": -4}},
        },
        dialogue_rules=[
            AutoPatchDialogueRule(
                id="evening_synth_chill",
                plugin_id="core_hoodie",
                time_block="evening",
                directive="Drop dry remarks about crisp vinyl grooves and quiet Stockholm twilight.",
                offline_quips=["Vinyl humming in Stockholm twilight, black coffee steady."],
            )
        ],
        offline_quips=[
            AutoPatchOfflineQuips(
                bucket="idle",
                quips=["Micro-evolved desk line: clean build, black coffee."],
            )
        ],
        settings_tweaks=[
            AutoPatchSettingTweak(
                target="spotlight_every_n_cycles",
                key="spotlight_every_n_cycles",
                value=6,
            ),
            AutoPatchSettingTweak(
                target="plugin_setting",
                plugin_id="celebrations",
                key="enable_eve_countdown",
                value=False,
            ),
        ],
    )
    prop = svc.evolution.register_custom_proposal(
        EvolutionProposalOutput(
            tier="micro",
            category="persona_evolution",
            target_scope="local",
            title="Evolve evening chill & vinyl calm",
            observations=["Repeated evening hoodie moods", "Stress stayed high"],
            expected_impact="Adds local variety and stat feedback without rebuilding.",
            auto_patch=patch,
            agy_prompt="Apply Tier-1 micro evolution.",
        ),
        now_local=datetime(2026, 12, 22, 20, 0, tzinfo=TZ),
        used_llm=True,
        model="test-llm",
    )

    # Confirm manual-only: nothing applied automatically before user clicks Apply
    assert prop.patch_applied is False
    assert "vinyl_calm" not in svc.soul.identity.custom_stats

    app = create_app(cfg, service=svc, run_scheduler=False)
    with TestClient(app) as client:
        r_apply = client.post(f"/api/evolution/proposals/{prop.id}/apply-patch")
        assert r_apply.status_code == 200
        applied_prop = r_apply.json()["proposal"]
        assert applied_prop["status"] == "applied"
        assert applied_prop["patch_applied"] is True
        assert applied_prop["rollback_available"] is True

        # Re-applying the same patch is rejected cleanly
        r_dup = client.post(f"/api/evolution/proposals/{prop.id}/apply-patch")
        assert r_dup.status_code == 400

        # Verify live effects in SoulEngine, vital_mappings.json, PluginManager & SlothBrain
        assert "vinyl_calm" in svc.soul.identity.custom_stats
        assert (data_dir / "local_plugins" / "vital_mappings.json").is_file()
        assert svc.plugin_manager.spotlight_every_n_cycles == 6
        assert svc.plugin_manager.get_plugin("celebrations").settings["enable_eve_countdown"] is False
        assert "Micro-evolved desk line: clean build, black coffee." in svc.soul.deck.captions["idle"]

        r_rules = client.get("/api/evolution/rules")
        assert r_rules.status_code == 200
        assert any(r["id"] == "evening_synth_chill" for r in r_rules.json()["rules"])

        # Prompt & offline composition pick up the evolved rule when matching hour=19, plugin=core_hoodie
        resolved = asyncio.run(svc.plugin_manager.poll_and_resolve(now=datetime(2026, 12, 22, 19, 0, tzinfo=TZ), force=True))
        prompt_text = svc.brain._build_prompt(
            resolved,
            svc.plugin_manager.get_plugin("core_hoodie"),
            "[]",
            trigger="scheduled",
            previous_state=None,
        )
        assert "EVOLVED RULE [evening_synth_chill]" in prompt_text
        off_cap = svc.soul.compose_offline_caption(
            plugin_id="core_hoodie",
            hour=19,
            day_of_week="Tuesday",
            recent_captions=[],
        )
        assert off_cap == "Vinyl humming in Stockholm twilight, black coffee steady."

        # 1-Click Rollback restores exact prior state!
        r_rb = client.post(f"/api/evolution/proposals/{prop.id}/rollback")
        assert r_rb.status_code == 200
        rb_prop = r_rb.json()["proposal"]
        assert rb_prop["status"] == "rolled_back"
        assert rb_prop["patch_applied"] is False
        assert rb_prop["rollback_available"] is False

        assert "vinyl_calm" not in svc.soul.identity.custom_stats
        assert not (data_dir / "local_plugins" / "vital_mappings.json").exists()
        assert svc.plugin_manager.spotlight_every_n_cycles == 4
        assert svc.plugin_manager.get_plugin("celebrations").settings["enable_eve_countdown"] is True
        assert svc.soul.deck.captions["idle"] == orig_idle_quips
        assert svc.soul.list_evolved_rules() == []


def test_wishes_crud_consumption_dismissal_reasons_and_impact_scoring(tmp_path: Path) -> None:
    plugins_dir = _isolated_plugins(tmp_path)
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
        evolution_enabled=False,
    )
    pm = PluginManager(cfg)
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    svc = ByteSlothService(cfg, plugin_manager=pm)

    app = create_app(cfg, service=svc, run_scheduler=False)
    with TestClient(app) as client:
        # 1. Create & delete wish via REST API
        w_tmp = client.post("/api/evolution/wishes", json={"text": "Temporary deleted wish"}).json()["wish"]
        assert client.delete(f"/api/evolution/wishes/{w_tmp['id']}").status_code == 200

        w_keep = client.post("/api/evolution/wishes", json={"text": "More late-night Stockholm cinema humor"}).json()["wish"]
        assert w_keep["status"] == "active"

        # 2. Failed evolution (no LLM -> 503) must NOT consume wishes and must expose last_error
        r_fail = client.post("/api/evolution/propose")
        assert r_fail.status_code == 503
        wishes_after_fail = client.get("/api/evolution/wishes").json()["wishes"]
        still_active = next(w for w in wishes_after_fail if w["id"] == w_keep["id"])
        assert still_active["status"] == "active"
        assert still_active["consumed_by_proposal_id"] is None
        evo_after_fail = client.get("/api/evolution").json()
        assert evo_after_fail["last_error"]
        assert evo_after_fail["last_error_at_iso"]

        # 3. Successful LLM evolution -> attaches wish_ids, marks wish consumed, and clears last_error
        async def _fake_generate(schema_cls, **kwargs):
            return LLMCompletionResult(
                parsed=EvolutionProposalOutput(
                    tier="code",
                    category="new_behavior",
                    target_scope="registry",
                    title="Late-night Stockholm cinema quips",
                    inspired_by=["Owner wish: Stockholm cinema humor"],
                    observations=["Owner asked for late-night cinema vibes."],
                    expected_impact="Diversifies late-night dialogue.",
                    agy_prompt="Add late-night cinema mood prompts.",
                ),
                provider_id="pool:mock",
                provider_name="mock (evolution)",
                provider_type="openai_compatible",
                model="mock-evo",
                latency_ms=40,
            )

        svc.model_router.has_enabled_providers = lambda: True
        svc.model_router.generate_structured = _fake_generate

        r_prop = client.post("/api/evolution/propose")
        assert r_prop.status_code == 200
        prop = r_prop.json()["proposal"]
        assert w_keep["id"] in prop["wish_ids"]
        assert prop["tier"] == "code"  # Never auto-applied
        assert client.get("/api/evolution").json()["last_error"] is None

        wishes_after = client.get("/api/evolution/wishes").json()["wishes"]
        consumed = next(w for w in wishes_after if w["id"] == w_keep["id"])
        assert consumed["status"] == "consumed"
        assert consumed["consumed_by_proposal_id"] == prop["id"]

        # 3. Dismiss another proposal with explicit owner reason
        p2 = svc.evolution.register_custom_proposal(
            EvolutionProposalOutput(
                tier="code",
                category="renderer_ui",
                target_scope="registry",
                title="Change UI layout",
                observations=["Obs 1", "Obs 2"],
                expected_impact="Minor layout shift.",
                agy_prompt="Adjust CSS padding.",
            ),
            now_local=datetime(2026, 12, 22, 10, 0, tzinfo=TZ),
            used_llm=False,
            model="test",
        )
        r_dis = client.patch(
            f"/api/evolution/proposals/{p2.id}",
            json={"status": "dismissed", "reason": "Keep UI layout unchanged"},
        )
        assert r_dis.status_code == 200
        assert r_dis.json()["proposal"]["dismissed_reason"] == "Keep UI layout unchanged"

        # 4. Impact evaluation after >= 24h post-apply diverse logs produces "improved" verdict
        p3 = svc.evolution.register_custom_proposal(
            EvolutionProposalOutput(
                tier="code",
                category="new_behavior",
                target_scope="registry",
                title="Add afternoon break shuffle",
                observations=["Stuck in chill loop"],
                expected_impact="Reduces boredom.",
                agy_prompt="Add shuffle rule.",
            ),
            now_local=datetime(2026, 12, 20, 10, 0, tzinfo=TZ),
            used_llm=False,
            model="test",
        )
        applied_ts = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        svc.evolution.update_status(
            p3.id,
            "applied",
            baseline_metrics={
                "date": "2026-12-20",
                "boredom_score": 82,
                "caption_diversity_ratio": 0.35,
            },
        )
        svc.evolution.get_proposal(p3.id).applied_at = applied_ts.isoformat(timespec="seconds")

        # Record 4 diverse post-apply entries >24h later
        for i, (pid, em, cap) in enumerate(
            [
                ("swedish_fika", "fika_cozy", "Fresh dark roast break in Stockholm."),
                ("core_hoodie", "coding", "Shipping clean refactor commit."),
                ("celebrations", "birthday_party", "Raising a quiet black coffee."),
                ("core_hoodie", "smug", "All unit tests green tonight."),
            ]
        ):
            ts = (applied_ts + timedelta(hours=25, minutes=i * 15)).isoformat(timespec="seconds")
            svc.history.record(_make_entry(ts=ts, plugin_id=pid, emotion=em, caption=cap, hour=14 + i))

        eval_cnt = svc.evolution.evaluate_applied_impacts(
            now_utc=applied_ts + timedelta(hours=28),
            min_hours=24.0,
            min_entries=3,
        )
        assert eval_cnt == 1
        report = svc.evolution.get_proposal(p3.id).impact_report
        assert report is not None
        assert report["verdict"] == "improved"
        assert report["boredom_delta"] <= -8


def test_evolution_v3_web_ui_smoke(tmp_path: Path) -> None:
    plugins_dir = _isolated_plugins(tmp_path)
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
        evolution_enabled=False,
    )
    pm = PluginManager(cfg)
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    svc = ByteSlothService(cfg, plugin_manager=pm)
    app = create_app(cfg, service=svc, run_scheduler=False)

    with TestClient(app) as client:
        r_html = client.get("/")
        assert r_html.status_code == 200
        html = r_html.text
        assert 'id="evolution-wish-form"' in html
        assert 'id="evolution-wishes-list"' in html
        assert 'id="evolution-rules-list"' in html

        r_js = client.get("/static/app.js")
        assert r_js.status_code == 200
        js = r_js.text
        assert "/apply-patch" in js
        assert "/rollback" in js
        assert "/api/evolution/wishes" in js
        assert "/api/evolution/rules/" in js


def test_sanitize_auto_patch_drops_invalid_settings_and_downgrades_empty() -> None:
    installed_plugins = [
        {
            "id": "lan_gossip",
            "settings_schema": [
                {"key": "snapshot_path", "type": "string"},
                {"key": "enable_idle_banter", "type": "boolean"},
                {"key": "hook_window_minutes", "type": "number"},
            ],
        }
    ]
    mixed_patch = AutoPatchSpec(
        summary="Ghost Pub Protocol",
        custom_stats=[
            AutoPatchCustomStat(
                key="ghost_crowd",
                label="Ghost Crowd",
                kind="pressure",
                default=0,
                decay_per_day=-10,
                description="Crowdedness of LAN ghost MACs.",
            )
        ],
        vital_mappings={"lan_gossip": {"device_detected": {"ghost_crowd": 5}}},
        dialogue_rules=[
            AutoPatchDialogueRule(
                id="ghost_pub_logic",
                plugin_id="lan_gossip",
                directive="Treat ghost MACs as quiet bar regulars.",
                offline_quips=["Six ghost MACs at the bar."],
            )
        ],
        settings_tweaks=[
            AutoPatchSettingTweak(
                target="plugin_setting",
                plugin_id="lan_gossip",
                key="enable_idle_banter",
                value=True,
            ),
            AutoPatchSettingTweak(
                target="plugin_setting",
                plugin_id="lan_gossip",
                key="pub_mode_enabled",
                value=True,
            ),
        ],
    )
    sanitized, dropped = sanitize_auto_patch_against_plugins(mixed_patch, installed_plugins)
    assert sanitized is not None
    assert sanitized.has_changes()
    assert len(sanitized.custom_stats) == 1
    assert len(sanitized.dialogue_rules) == 1
    assert len(sanitized.settings_tweaks) == 1
    assert sanitized.settings_tweaks[0].key == "enable_idle_banter"
    assert dropped == ["Unknown setting 'pub_mode_enabled' on plugin 'lan_gossip'."]

    only_bad_patch = AutoPatchSpec(
        settings_tweaks=[
            AutoPatchSettingTweak(
                target="plugin_setting",
                plugin_id="lan_gossip",
                key="pub_mode_enabled",
                value=True,
            )
        ]
    )
    empty_sanitized, bad_dropped = sanitize_auto_patch_against_plugins(only_bad_patch, installed_plugins)
    assert empty_sanitized is not None
    assert not empty_sanitized.has_changes()
    assert bad_dropped == ["Unknown setting 'pub_mode_enabled' on plugin 'lan_gossip'."]


def test_partial_apply_skips_hallucinated_setting_tweak_and_rolls_back(tmp_path: Path) -> None:
    plugins_dir = _isolated_plugins(tmp_path)
    data_dir = tmp_path / "data"
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
        plugins_dir=str(plugins_dir),
        data_dir=str(data_dir),
        hub_registry_dir=str(tmp_path / "hub"),
        evolution_enabled=False,
    )
    pm = PluginManager(cfg)
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    svc = ByteSlothService(cfg, plugin_manager=pm)

    prop = svc.evolution.register_custom_proposal(
        EvolutionProposalOutput(
            tier="micro",
            category="new_behavior",
            target_scope="local",
            title="The Ghost Pub Protocol",
            observations=["Six ghost MACs on LAN", "High boredom score"],
            expected_impact="Applies valid LAN bartender rules while skipping hallucinated settings.",
            auto_patch=AutoPatchSpec(
                summary="Initialize Ghost Pub logic.",
                custom_stats=[
                    AutoPatchCustomStat(
                        key="ghost_crowd",
                        label="Ghost Crowd",
                        kind="pressure",
                        default=0,
                        decay_per_day=-10,
                        description="LAN ghost MAC pressure.",
                    )
                ],
                vital_mappings={
                    "core_hoodie": {"chill": {"ghost_crowd": 5}},
                },
                dialogue_rules=[
                    AutoPatchDialogueRule(
                        id="ghost_pub_logic",
                        plugin_id="core_hoodie",
                        directive="Treat ghost MACs as quiet pub regulars.",
                        offline_quips=["Six ghost MACs at the bar. No one is ordering."],
                    )
                ],
                settings_tweaks=[
                    AutoPatchSettingTweak(
                        target="plugin_setting",
                        plugin_id="celebrations",
                        key="pub_mode_enabled",
                        value=True,
                    )
                ],
            ),
            agy_prompt="Ghost Pub partial apply test.",
        ),
        now_local=datetime(2026, 12, 25, 10, 0, tzinfo=TZ),
        used_llm=True,
        model="gemini_free [gemini-3-flash-preview]",
    )

    app = create_app(cfg, service=svc, run_scheduler=False)
    with TestClient(app) as client:
        r_apply = client.post(f"/api/evolution/proposals/{prop.id}/apply-patch")
        assert r_apply.status_code == 200
        body = r_apply.json()
        assert body["ok"] is True
        assert body["skipped_tweaks"] == ["Unknown setting 'pub_mode_enabled' on plugin 'celebrations'."]
        assert body["proposal"]["status"] == "applied"
        assert body["proposal"]["patch_applied"] is True
        assert "ghost_crowd" in svc.soul.identity.custom_stats
        assert (data_dir / "local_plugins" / "vital_mappings.json").is_file()
        assert any(r.id == "ghost_pub_logic" for r in svc.soul.list_evolved_rules())

        r_rb = client.post(f"/api/evolution/proposals/{prop.id}/rollback")
        assert r_rb.status_code == 200
        assert r_rb.json()["proposal"]["status"] == "rolled_back"
        assert "ghost_crowd" not in svc.soul.identity.custom_stats
        assert not (data_dir / "local_plugins" / "vital_mappings.json").exists()
        assert svc.soul.list_evolved_rules() == []


def test_evolution_prompt_includes_only_tweakable_setting_keys(tmp_path: Path) -> None:
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        data_dir=str(tmp_path / "data"),
        evolution_enabled=False,
    )
    history = BehaviorLogStore(tmp_path / "data" / "behavior_log.jsonl")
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
                    target_scope="local",
                    title="Gossip Check",
                    observations=["Checked tweakable keys."],
                    expected_impact="Validates prompt contract.",
                    agy_prompt="No changes needed.",
                ),
                provider_id="pool:mock",
                provider_name="mock (evolution)",
                provider_type="openai_compatible",
                model="mock-evo",
                latency_ms=20,
            )

    evo = EvolutionEngine(cfg, history, model_router=_FakeRouter())
    plugins = [
        {
            "id": "lan_gossip",
            "priority": 75,
            "enabled": True,
            "sprites": {"gossip_whisper": []},
            "settings_schema": [
                {"key": "snapshot_path", "type": "string"},
                {"key": "api_key", "type": "string"},
                {"key": "security_keywords", "type": "list"},
                {"key": "enable_idle_banter", "type": "boolean"},
                {"key": "hook_window_minutes", "type": "number"},
            ],
            "settings": {},
        }
    ]
    asyncio.run(
        evo.generate_proposal(
            installed_plugins=plugins,
            now_local=datetime(2026, 12, 25, 10, 0, tzinfo=TZ),
        )
    )
    prompt = captured["user_prompt"]
    assert "lan_gossip(p=75):gossip_whisper|keys=enable_idle_banter,hook_window_minutes" in prompt
    assert "snapshot_path" not in prompt
    assert "api_key" not in prompt
    assert "security_keywords" not in prompt


def test_daily_evolution_failure_sets_backoff_preserves_date_and_active_brain(
    tmp_path: Path,
) -> None:
    from app.core.llm_router.config import LLMRouterConfig, ModelSpec, PoolSpec, ProviderSpec
    from app.core.llm_router.router import LLMRouter
    from app.core.llm_router.adapters import ProviderError

    plugins_dir = _isolated_plugins(tmp_path)
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
        evolution_enabled=True,
        evolution_hour=0,
    )
    pm = PluginManager(cfg)
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    svc = ByteSlothService(cfg, plugin_manager=pm)

    # Simulate healthy pulse active brain before an evolution failure
    svc.model_router._active_provider_id = "pool:gemini_free"
    svc.model_router._active_provider_name = "gemini_free (pulse)"
    svc.model_router._active_model = "gemini-3.1-flash-lite"
    svc.model_router._using_fallback = False

    class _AlwaysFailAdapter:
        async def generate(self, prompt, system_prompt, model_config, **kwargs):
            raise ProviderError("503 UNAVAILABLE")

    r_cfg = LLMRouterConfig(
        providers={"p": ProviderSpec(type="openai_compatible", base_url="https://x.test/v1")},
        models={"m_evo": ModelSpec(provider="p", model_name="evo-fail")},
        pools={"evolution": PoolSpec(models=["m_evo"])},
    )
    svc.model_router.pool_router = LLMRouter(
        r_cfg,
        state_path=tmp_path / "data" / "llm_router_state.json",
        adapters={"p": _AlwaysFailAdapter()},
    )

    # First daily evolution attempt fails -> does NOT mark last_evolution_date, sets 30m backoff,
    # exposes last_error, and leaves active brain on pulse LLM (not fallback).
    asyncio.run(svc._maybe_run_daily_evolution())
    assert svc.runtime_store.state.last_evolution_date == ""
    assert svc._next_evolution_retry_mono > 0.0
    assert svc._last_evolution_error and "503 UNAVAILABLE" in svc._last_evolution_error
    assert svc.model_router.get_active_brain_info()["mode"] == "llm"
    assert svc.model_router.get_active_brain_info()["model"] == "gemini-3.1-flash-lite"
    assert svc.evolution.list_proposals() == []

    # Calling _maybe_run_daily_evolution() again immediately respects the 30m retry backoff
    calls_before = svc._last_evolution_error_at_iso
    svc._last_evolution_error = "sentinel"
    asyncio.run(svc._maybe_run_daily_evolution())
    assert svc._last_evolution_error == "sentinel"
    assert svc._last_evolution_error_at_iso == calls_before


def test_evolved_rules_section_is_collapsible_ui_smoke() -> None:
    html = (PROJECT_ROOT / "app" / "web" / "index.html").read_text(encoding="utf-8")
    js = (PROJECT_ROOT / "app" / "web" / "app.js").read_text(encoding="utf-8")
    css = (PROJECT_ROOT / "app" / "web" / "style.css").read_text(encoding="utf-8")
    assert 'id="evolution-rules-section"' in html
    assert 'id="evolution-rules-count-tag"' in html
    assert "<details class=\"evolution-rules-details\"" in html
    assert "evolution-rules-count-tag" in js
    assert "ACTIVE_TAB_STORAGE_KEY" in js
    assert "readSavedTab" in js
    assert "pendingRestoreTab" in js
    assert ".evolution-rules-summary" in css


def test_evolution_signal_cutoff_active_rules_prompt_remove_rule_ids_and_wildcard_cap(
    tmp_path: Path,
) -> None:
    from fastapi.testclient import TestClient

    from app.core.evolution import EvolutionProposal
    from app.core.soul import EvolvedDialogueRule
    from app.main import create_app

    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        data_dir=str(tmp_path / "data"),
        evolution_enabled=False,
    )
    app = create_app(settings=cfg, run_scheduler=False)

    with TestClient(app) as client:
        svc = app.state.service
        # Seed 1 plugin-specific rule + 5 wildcard rules to verify wildcard cap
        svc.soul.upsert_evolved_rule(
            EvolvedDialogueRule(id="stale_old_rule", plugin_id="", directive="Old joke about NYE hoodies.")
        )
        for idx in range(4):
            svc.soul.upsert_evolved_rule(
                EvolvedDialogueRule(id=f"wild_rule_{idx}", plugin_id="", directive=f"Wildcard rule {idx}.")
            )
        svc.soul.upsert_evolved_rule(
            EvolvedDialogueRule(id="lan_specific_rule", plugin_id="lan_gossip", directive="Watch the LAN.")
        )
        matched = svc.soul.get_matching_evolved_rules(plugin_id="lan_gossip")
        assert len(matched) == 4  # 1 specific + capped 3 wildcards
        assert matched[0].id == "lan_specific_rule"
        assert sum(1 for r in matched if not r.plugin_id) == 3

        # Seed a prior LLM proposal so _signal_cutoff_utc uses its timestamp
        now_local = datetime(2027, 1, 2, 9, 0, tzinfo=timezone.utc)
        old_prop = EvolutionProposal(
            id="2027-01-01_01",
            created_at="2027-01-01T08:00:00+00:00",
            date_key="2027-01-01",
            title="Prior Proposal",
            category="persona_evolution",
            observations=["Obs"],
            expected_impact="Impact",
            agy_prompt="Summary",
            used_llm=True,
            model="mock",
        )
        svc.evolution._proposals = [old_prop]
        captured: dict[str, Any] = {}

        # Legacy 1-arg signal_provider still gets post-filtered by timestamp
        svc.evolution._signal_provider = lambda lim: [
            {"timestamp": "2026-12-28T10:00:00+00:00", "text": "old stand-up question"},
            {"timestamp": "2027-01-02T07:00:00+00:00", "text": "fresh morning signal"},
        ]

        class _FakeEvoRouter:
            def has_enabled_providers(self) -> bool:
                return True

            def get_pool_budget(self, pool: str):
                from app.core.llm_router.config import DEFAULT_POOL_BUDGETS

                return DEFAULT_POOL_BUDGETS[pool]

            async def generate_structured(self, schema_cls, *, user_prompt: str, **kwargs):
                captured["user_prompt"] = user_prompt
                return LLMCompletionResult(
                    parsed=EvolutionProposalOutput(
                        tier="micro",
                        category="vitals_evolution",
                        target_scope="local",
                        title="Prune Stale & Add Fresh",
                        observations=["Observed stale rule."],
                        expected_impact="Cuts prompt bloat.",
                        auto_patch=AutoPatchSpec(
                            summary="Prune stale rule and add fresh rule.",
                            remove_rule_ids=["stale_old_rule"],
                            dialogue_rules=[
                                {
                                    "id": "fresh_rule_1",
                                    "plugin_id": "core_hoodie",
                                    "directive": "Fresh concise directive.",
                                }
                            ],
                        ),
                        agy_prompt="Tier-1 prune & replace.",
                    ),
                    provider_id="pool:mock",
                    provider_name="mock (evolution)",
                    provider_type="openai_compatible",
                    model="mock-model",
                    latency_ms=10,
                )

        svc.evolution.model_router = _FakeEvoRouter()
        prop = asyncio.run(svc.evolution.generate_proposal(installed_plugins=[], now_local=now_local))
        prompt = captured["user_prompt"]
        assert "fresh morning signal" in prompt
        assert "old stand-up question" not in prompt
        assert "Active Evolved Dialogue Rules" in prompt
        assert "stale_old_rule" in prompt

        # Apply Tier-1 patch -> removes stale_old_rule, adds fresh_rule_1
        r_apply = client.post(f"/api/evolution/proposals/{prop.id}/apply-patch")
        assert r_apply.status_code == 200
        rule_ids_after = {r.id for r in svc.soul.list_evolved_rules()}
        assert "stale_old_rule" not in rule_ids_after
        assert "fresh_rule_1" in rule_ids_after

        # Rollback restores stale_old_rule and removes fresh_rule_1
        r_rb = client.post(f"/api/evolution/proposals/{prop.id}/rollback")
        assert r_rb.status_code == 200
        rule_ids_rb = {r.id for r in svc.soul.list_evolved_rules()}
        assert "stale_old_rule" in rule_ids_rb
        assert "fresh_rule_1" not in rule_ids_rb
