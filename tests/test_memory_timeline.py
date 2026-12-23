"""Tests for the SQLite Hierarchical Temporal Memory Pyramid (Hour -> Day -> Week -> Month -> Year)."""

from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.brain import BehaviorLogStore, SlothBrain
from app.core.evolution import EvolutionEngine
from app.core.memory_timeline import (
    RAW_EVENT_RETENTION_DAYS,
    MemoryTimelineEngine,
    TimelineNode,
    TimelineNodePayload,
    TimelineSummaryOutput,
    build_safe_fts_query,
)
from app.core.model_router import LLMCompletionResult, gemini_safe_json_schema
from app.core.plugin_manager import PluginManager
from app.core.service import ByteSlothService
from app.core.soul import SoulEngine
from app.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("Europe/Stockholm")


class _StubTimelineRouter:
    """Mock ModelRouter recording calls & pools while returning structured TimelineSummaryOutput."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def has_enabled_providers(self) -> bool:
        return True

    async def generate_structured(
        self,
        schema_cls: type[Any],
        *,
        system_instruction: str,
        user_prompt: str,
        temperature: float = 0.45,
        max_output_tokens: int = 260,
        pool: str | None = None,
        **kwargs: Any,
    ) -> LLMCompletionResult:
        # Verify Gemini-safe schema compatibility
        schema = gemini_safe_json_schema(schema_cls)
        assert "properties" in schema

        self.calls.append({"pool": pool, "prompt": user_prompt, "max_tokens": max_output_tokens})
        if "`hour`" in user_prompt:
            facts = [
                "SL red line delayed 12m in morning rain.",
                "Owner asked about Tarantino movie ranking.",
            ]
            reflection = "Rainy Stockholm commute, Pulp Fiction beat the delay blues."
            topics = ["stockholm_transit", "tarantino", "black_coffee"]
            mood = "focused"
        elif "`day`" in user_prompt:
            facts = [
                "Morning commute saw a 12m SL delay before calm afternoon.",
                "Barca match build-up dominated evening mood.",
            ]
            reflection = "Wet transit start, football tension fixed the evening."
            topics = ["stockholm_transit", "barca"]
            mood = "upbeat"
        elif "`week`" in user_prompt:
            facts = [
                "Steady coding streak with late black coffee sessions.",
                "Tarantino and Barca highlighted mid-week breaks.",
            ]
            reflection = "Solid shipping week despite gray Stockholm skies."
            topics = ["late_coding", "tarantino", "barca"]
            mood = "cozy"
        elif "`month`" in user_prompt:
            facts = [
                "December centered around Evolution v3 and provider drill-down UI.",
                "Zero sugary coffee regressions all month.",
            ]
            reflection = "Strong winter build month powered by black filter coffee."
            topics = ["evolution", "black_coffee"]
            mood = "proud"
        else:
            facts = ["Full year of ByteSloth growth on Raspberry Pi Zero 2 W."]
            reflection = "From quiet prototype to living desk companion."
            topics = ["milestone", "raspberry_pi"]
            mood = "grateful"

        parsed = TimelineSummaryOutput(
            facts=facts,
            reflection=reflection,
            topics=topics,
            mood=mood,
        )
        return LLMCompletionResult(
            parsed=parsed,
            provider_id="mock_router",
            provider_name="MockRouter",
            provider_type="mock",
            model=f"mock-{pool or 'default'}",
            latency_ms=12,
        )


def test_sqlite_wal_fts5_search_and_pruning(tmp_path: Path) -> None:
    db_path = tmp_path / "soul" / "timeline.db"
    engine = MemoryTimelineEngine(db_path, tz_name="Europe/Stockholm")

    # Verify WAL journal mode and JSON1 + FTS5 tables
    mode = engine._conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert str(mode).lower() == "wal"

    # Record old event (older than 14 days) + fresh event
    old_dt = datetime(2026, 12, 1, 14, 15, tzinfo=TZ)
    fresh_dt = datetime(2026, 12, 22, 14, 15, tzinfo=TZ)
    engine.record_event(
        event_type="thought",
        plugin_id="core_hoodie",
        emotion="coding",
        caption="Old event.",
        now_local=old_dt,
    )
    engine.record_event(
        event_type="thought",
        plugin_id="tarantino_fan",
        emotion="kill_bill",
        caption="Rewatching Kill Bill over filter coffee.",
        now_local=fresh_dt,
    )
    assert engine.get_stats()["total_events"] == 2

    pruned = engine.prune_old_events("2026-12-08")
    assert pruned == 1
    assert engine.get_stats()["total_events"] == 1

    # Insert searchable nodes and test FTS5 + unsafe punctuation resilience
    engine.upsert_node(
        TimelineNode(
            tier="day",
            period_key="2026-12-20",
            parent_key="2026-W51",
            started_at="2026-12-20T00:00:00+01:00",
            ended_at="2026-12-21T00:00:00+01:00",
            mood="excited",
            source_count=8,
            model_used="mock",
            payload=TimelineNodePayload(
                facts=["FC Barcelona beat Madrid 2-1 at night.", "Ordered black filter coffee."],
                reflection="Big Barca win cheered up the desk.",
                topics=["barca", "football", "black_coffee"],
                top_plugins=["fc_barcelona"],
            ),
        )
    )
    engine.upsert_node(
        TimelineNode(
            tier="hour",
            period_key="2026-12-22T11",
            parent_key="2026-12-22",
            started_at="2026-12-22T11:00:00+01:00",
            ended_at="2026-12-22T12:00:00+01:00",
            mood="focused",
            source_count=4,
            model_used="mock",
            payload=TimelineNodePayload(
                facts=["Discussed Pulp Fiction with owner."],
                reflection="Classic Tarantino dialogue morning.",
                topics=["tarantino", "cinema"],
                top_plugins=["tarantino_fan"],
            ),
        )
    )

    hits_tarantino = engine.search('Tarantino?! ("Pulp": OR *)')
    assert len(hits_tarantino) == 1
    assert hits_tarantino[0]["period_key"] == "2026-12-22T11"

    hits_barca = engine.search("Barcelona Barca")
    assert len(hits_barca) == 1
    assert hits_barca[0]["period_key"] == "2026-12-20"

    # Stopword/short-only queries return cleanly
    assert build_safe_fts_query("the and a") == ""
    assert engine.search("the and a") == []
    engine.close()


def test_full_hierarchy_rollup_chain_catchup_and_sleep_skip(tmp_path: Path) -> None:
    db_path = tmp_path / "soul" / "timeline.db"
    engine = MemoryTimelineEngine(db_path, tz_name="Europe/Stockholm")
    router = _StubTimelineRouter()

    # Sleep-only hour at 02:00 -> must NOT be summarized as a closed hour
    now_local = datetime(2026, 12, 22, 16, 10, tzinfo=TZ)
    engine.record_event(
        event_type="thought",
        plugin_id="core_hoodie",
        emotion="sleep",
        caption="Zzz.",
        now_local=datetime(2026, 12, 22, 2, 15, tzinfo=TZ),
    )
    # Closed awake hour at 14:00 (2h before now_local) -> summarizes via pulse
    engine.record_event(
        event_type="thought",
        plugin_id="stockholm_transit",
        emotion="coding",
        caption="SL red line running slow.",
        vitals={"morale": 70, "restfulness": 65, "stress": 25},
        now_local=datetime(2026, 12, 22, 14, 15, tzinfo=TZ),
    )
    engine.record_event(
        event_type="chat",
        plugin_id="direct_chat",
        emotion="chatting",
        caption="Pulp Fiction still tops the list.",
        summary="Owner asked about Tarantino movie ranking.",
        vitals={"morale": 78, "restfulness": 64, "stress": 20},
        now_local=datetime(2026, 12, 22, 14, 40, tzinfo=TZ),
    )

    # Also seed closed hours from yesterday (2026-12-21) so Day rolls up -> Week (2026-W51 via 2026-12-19) -> Month (2026-11) -> Year (2025)
    # Specifically test Hour -> Day -> Week -> Month -> Year parent-key linkage:
    # 1) Add 2025-12 month node so Year '2025' rolls up via evolution pool
    engine.upsert_node(
        TimelineNode(
            tier="month",
            period_key="2025-12",
            parent_key="2025",
            started_at="2025-12-01T00:00:00+01:00",
            ended_at="2026-01-01T00:00:00+01:00",
            mood="cozy",
            source_count=4,
            model_used="seed",
            payload=TimelineNodePayload(facts=["Pi prototype booted."], topics=["pi"]),
        )
    )
    # 2) Add 2026-W47 week node (parent 2026-11) so Month '2026-11' rolls up via evolution pool
    engine.upsert_node(
        TimelineNode(
            tier="week",
            period_key="2026-W47",
            parent_key="2026-11",
            started_at="2026-11-16T00:00:00+01:00",
            ended_at="2026-11-23T00:00:00+01:00",
            mood="focused",
            source_count=5,
            model_used="seed",
            payload=TimelineNodePayload(facts=["Plugin hub launched."], topics=["plugins"]),
        )
    )
    # 3) Add 2026-12-13 day node (ISO week 2026-W50, < current week 2026-W52) so Week '2026-W50' rolls up via smart pool
    engine.upsert_node(
        TimelineNode(
            tier="day",
            period_key="2026-12-13",
            parent_key="2026-W50",
            started_at="2026-12-13T00:00:00+01:00",
            ended_at="2026-12-14T00:00:00+01:00",
            mood="happy",
            source_count=10,
            model_used="seed",
            payload=TimelineNodePayload(facts=["ByteSloth birthday day."], topics=["celebrations"]),
        )
    )
    # 4) Record event on 2026-12-21T10 (yesterday) so Hour rolls up -> Day '2026-12-21' rolls up via smart pool
    engine.record_event(
        event_type="thought",
        plugin_id="fc_barcelona",
        emotion="happy",
        caption="Barca won 2-0!",
        now_local=datetime(2026, 12, 21, 10, 20, tzinfo=TZ),
    )

    # First run capped at max_rollups=2 -> processes pending hours (2026-12-21T10 and 2026-12-22T14)
    res1 = asyncio.run(engine.run_catchup(router, now_local=now_local, max_rollups=2))
    assert [(r["tier"], r["period_key"]) for r in res1["rolled_up"]] == [
        ("hour", "2026-12-21T10"),
        ("hour", "2026-12-22T14"),
    ]
    assert engine.get_node("hour", "2026-12-22T02") is None  # sleep-only hour skipped

    # Second run -> rolls up Day (2026-12-21 via smart), Week (2026-W50 via smart), Month (2026-11 via evolution), Year (2025 via evolution)
    res2 = asyncio.run(engine.run_catchup(router, now_local=now_local, max_rollups=6))
    assert [(r["tier"], r["period_key"]) for r in res2["rolled_up"]] == [
        ("day", "2026-12-21"),
        ("week", "2026-W50"),
        ("month", "2026-11"),
        ("year", "2025"),
    ]

    # Verify routing pool selection across tiers (day rollup now routed to pulse)
    pools_called = [c["pool"] for c in router.calls]
    assert pools_called == ["pulse", "pulse", "pulse", "smart", "evolution", "evolution"]

    # Third run is idempotent -> 0 duplicate rollups
    res3 = asyncio.run(engine.run_catchup(router, now_local=now_local, max_rollups=6))
    assert res3["rolled_up"] == []

    # Verify factual-only rollup (parent prompts should not contain child `reflection` prose)
    day_call = router.calls[2]
    assert "SL red line delayed 12m" in day_call["prompt"]
    assert "Pulp Fiction beat the delay blues" not in day_call["prompt"]

    # Verify compact vs full pyramid context + deduplicated FTS recall
    compact = engine.build_pyramid_context(query_text="Pi prototype", detail="compact")
    full = engine.build_pyramid_context(query_text="Barca prototype", detail="full")
    assert "hour" in compact and "day" in compact and "month" not in compact
    assert "year" in full and "month" in full
    assert "recalled_past" in compact
    # No duplicate (tier, period_key) between tier buckets and recalled_past
    compact_keys = {
        (t, item["period"])
        for t in ("hour", "day", "week")
        for item in compact.get(t, [])
    }
    for hit in compact.get("recalled_past", []):
        assert (hit["tier"], hit["period"]) not in compact_keys

    engine.close()


def test_brain_evolution_chat_and_timeline_api_integration(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins" / "core_hoodie", plugins_dir / "core_hoodie")

    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
        timezone="Europe/Stockholm",
    )
    pm = PluginManager(cfg)
    svc = ByteSlothService(cfg, plugin_manager=pm)

    # Seed one closed hour + one day node in timeline.db
    svc.soul.record_thought(
        trigger="scheduled",
        plugin_id="core_hoodie",
        emotion="coding",
        caption="Filter coffee keeps compiler calm.",
        context_summary="Afternoon Stockholm coding",
        now_utc=datetime(2026, 12, 22, 13, 20, tzinfo=TZ).astimezone(ZoneInfo("UTC")),
    )
    svc.soul.timeline.upsert_node(
        TimelineNode(
            tier="hour",
            period_key="2026-12-22T14",
            parent_key="2026-12-22",
            started_at="2026-12-22T14:00:00+01:00",
            ended_at="2026-12-22T15:00:00+01:00",
            mood="focused",
            source_count=3,
            model_used="mock",
            payload=TimelineNodePayload(
                facts=["Discussed Quentin Tarantino films during tea break."],
                reflection="Cinema break kept focus sharp.",
                topics=["tarantino", "coding"],
                top_plugins=["core_hoodie"],
            ),
        )
    )

    # 1. Verify Brain prompt & Evolution snapshot include memory_timeline
    resolved = asyncio.run(svc.plugin_manager.poll_and_resolve(force=True))
    prompt = svc.brain._build_prompt(
        resolved,
        svc.plugin_manager.get_plugin(resolved.active_plugin_id),
        "[]",
        trigger="manual_refresh",
        previous_state=None,
    )
    assert "memory_timeline" in prompt
    assert "Discussed Quentin Tarantino films" in prompt

    evo_snap = svc.evolution._build_soul_experience_snapshot("2026-12-22")
    assert "memory_timeline" in evo_snap

    # 2. Verify record_chat_turn writes a chat event into timeline_events
    before_ev = svc.soul.timeline.get_stats()["total_events"]
    svc.soul.record_chat_turn(
        user_message="How are the tests looking?",
        reply="All green with black coffee!",
        mood="happy",
        source="web_admin",
    )
    assert svc.soul.timeline.get_stats()["total_events"] == before_ev + 1

    # 3. Verify GET /api/soul includes timeline_stats and compact Soul strip wiring
    app = create_app(cfg, service=svc, run_scheduler=False)
    with TestClient(app) as client:
        r_soul = client.get("/api/soul")
        assert r_soul.status_code == 200
        stats = r_soul.json()["timeline_stats"]
        assert stats["counts_by_tier"]["hour"] == 1
        assert stats["total_events"] >= before_ev + 1

        r_js = client.get("/static/app.js")
        assert r_js.status_code == 200
        assert "soul.timeline_stats" in r_js.text


def test_timeline_rollup_logging_and_rotating_file_log(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    class _NullRouter:
        def has_enabled_providers(self) -> bool:
            return True

        async def generate_structured(self, *args: Any, **kwargs: Any) -> None:
            return None

    db_path = tmp_path / "soul" / "timeline.db"
    engine = MemoryTimelineEngine(db_path, tz_name="Europe/Stockholm")
    now_local = datetime(2026, 12, 22, 16, 10, tzinfo=TZ)
    engine.record_event(
        event_type="thought",
        plugin_id="core_hoodie",
        emotion="coding",
        caption="Testing timeline logs.",
        now_local=datetime(2026, 12, 21, 14, 15, tzinfo=TZ),
    )

    caplog.set_level(logging.INFO)
    stub_router = _StubTimelineRouter()
    asyncio.run(engine.run_catchup(stub_router, now_local=now_local, max_rollups=2))
    assert "Timeline rollup saved: hour 2026-12-21T14" in caplog.text
    assert "pool=pulse" in caplog.text
    assert "Timeline rollup saved: day 2026-12-21" in caplog.text
    assert "Timeline rollup saved: day 2026-12-21 (1 sources, pool=pulse" in caplog.text

    # Empty LLM response logs a clear WARNING
    engine.record_event(
        event_type="thought",
        plugin_id="core_hoodie",
        emotion="coding",
        caption="Another closed hour.",
        now_local=datetime(2026, 12, 22, 14, 15, tzinfo=TZ),
    )
    caplog.clear()
    asyncio.run(engine.run_catchup(_NullRouter(), now_local=now_local, max_rollups=1))
    assert "Timeline rollup skipped (hour 2026-12-22T14, pool=pulse)" in caplog.text
    engine.close()

    # Persistent rotating file log under ./data/logs/bytesloth.log without handler duplication
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins" / "core_hoodie", plugins_dir / "core_hoodie")
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
    )
    app1 = create_app(cfg, run_scheduler=False)
    app2 = create_app(cfg, run_scheduler=False)
    assert app1 is not None and app2 is not None

    root = logging.getLogger()
    rotating_handlers = [h for h in root.handlers if getattr(h, "_bytesloth_rotating_log", False)]
    assert len(rotating_handlers) == 1
    try:
        logging.getLogger("bytesloth.test").info("Rotating file log verification line")
        rotating_handlers[0].flush()
        log_file = tmp_path / "data" / "logs" / "bytesloth.log"
        assert log_file.exists()
        assert "Rotating file log verification line" in log_file.read_text(encoding="utf-8")
    finally:
        for h in rotating_handlers:
            root.removeHandler(h)
            h.close()


def test_collapsible_memory_pyramid_tree_engine_and_api(tmp_path: Path) -> None:
    db_path = tmp_path / "soul" / "timeline.db"
    engine = MemoryTimelineEngine(db_path, tz_name="Europe/Stockholm")

    # Seed summarized year 2025 with 1 summarized month child (2025-12)
    engine.upsert_node(
        TimelineNode(
            tier="year",
            period_key="2025",
            parent_key=None,
            started_at="2025-01-01T00:00:00+01:00",
            ended_at="2026-01-01T00:00:00+01:00",
            mood="cozy",
            source_count=12,
            model_used="stub [smart]",
            payload=TimelineNodePayload(
                facts=["First ByteSloth prototype ran all winter."],
                reflection="Quiet beginnings on the desk.",
                topics=["prototype", "winter"],
                top_plugins=["core_hoodie"],
                vitals={"morale_avg": 81},
            ),
        )
    )
    engine.upsert_node(
        TimelineNode(
            tier="month",
            period_key="2025-12",
            parent_key="2025",
            started_at="2025-12-01T00:00:00+01:00",
            ended_at="2026-01-01T00:00:00+01:00",
            mood="cozy",
            source_count=4,
            model_used="stub [evolution]",
            payload=TimelineNodePayload(facts=["December build stabilized."], topics=["release"]),
        )
    )

    # Seed unsummarized 2026 lineage down to a summarized hour (14:00) and a live unsummarized hour (16:00)
    engine.upsert_node(
        TimelineNode(
            tier="hour",
            period_key="2026-12-23T14",
            parent_key="2026-12-23",
            started_at="2026-12-23T14:00:00+01:00",
            ended_at="2026-12-23T15:00:00+01:00",
            mood="focused",
            source_count=3,
            model_used="stub [pulse]",
            payload=TimelineNodePayload(
                facts=["Cleared afternoon PRs and brewed black coffee."],
                reflection="Steady afternoon flow.",
                topics=["black_coffee"],
                top_plugins=["swedish_fika"],
            ),
        )
    )
    engine.record_event(
        event_type="thought",
        plugin_id="swedish_fika",
        emotion="coffee",
        caption="Filter brew topped up.",
        memory_note="Prefers black filter coffee",
        now_local=datetime(2026, 12, 23, 16, 12, tzinfo=TZ),
    )

    # Root years: 2026 (unsummarized, 1 month child) then 2025 (summarized, 1 month child)
    root_res = engine.list_tree_level(tier="year")
    assert [it["period_key"] for it in root_res["items"]] == ["2026", "2025"]
    y2026, y2025 = root_res["items"]
    assert y2026["summarized"] is False
    assert y2026["summary"] is None
    assert y2026["child_tier"] == "month"
    assert y2026["child_count"] == 1
    assert y2025["summarized"] is True
    assert y2025["summary"]["reflection"] == "Quiet beginnings on the desk."
    assert y2025["child_count"] == 1

    # Drill down 2026 -> month -> week -> day -> hour
    m_res = engine.list_tree_level(tier="month", parent_key="2026")
    assert [it["period_key"] for it in m_res["items"]] == ["2026-12"]
    assert m_res["items"][0]["label"] == "December 2026"
    assert m_res["items"][0]["summarized"] is False

    w_res = engine.list_tree_level(tier="week", parent_key="2026-12")
    assert [it["period_key"] for it in w_res["items"]] == ["2026-W52"]
    assert w_res["items"][0]["label"].startswith("Week 52")

    d_res = engine.list_tree_level(tier="day", parent_key="2026-W52")
    assert [it["period_key"] for it in d_res["items"]] == ["2026-12-23"]
    assert d_res["items"][0]["child_count"] == 2

    h_res = engine.list_tree_level(tier="hour", parent_key="2026-12-23")
    assert [it["period_key"] for it in h_res["items"]] == ["2026-12-23T16", "2026-12-23T14"]
    live_h, closed_h = h_res["items"]
    assert live_h["summarized"] is False
    assert live_h["event_count"] == 1
    assert live_h["recent_events"][0]["caption"] == "Filter brew topped up."
    assert closed_h["summarized"] is True
    assert closed_h["summary"]["facts"] == ["Cleared afternoon PRs and brewed black coffee."]

    with pytest.raises(ValueError):
        engine.list_tree_level(tier="decade")
    engine.close()

    # FastAPI endpoint + UI contract verification
    plugins_dir = tmp_path / "plugins_tree_api"
    shutil.copytree(PROJECT_ROOT / "plugins" / "core_hoodie", plugins_dir / "core_hoodie")
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data_tree_api"),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
    )
    app = create_app(cfg, run_scheduler=False)
    app.state.service.soul.timeline.record_event(
        event_type="thought",
        plugin_id="core_hoodie",
        emotion="idle",
        caption="Desk check from API test.",
        now_local=datetime(2026, 12, 23, 15, 5, tzinfo=TZ),
    )

    with TestClient(app) as client:
        r_root = client.get("/api/soul/timeline/tree?tier=year")
        assert r_root.status_code == 200
        assert r_root.json()["items"][0]["period_key"] == "2026"

        r_month = client.get("/api/soul/timeline/tree?tier=month&parent_key=2026")
        assert r_month.status_code == 200
        assert r_month.json()["items"][0]["period_key"] == "2026-12"

        r_bad = client.get("/api/soul/timeline/tree?tier=invalid")
        assert r_bad.status_code == 400

        r_html = client.get("/")
        assert r_html.status_code == 200
        for section_id in (
            "soul-section-identity",
            "soul-section-memories",
            "soul-section-pyramid",
            "soul-section-episodic",
        ):
            assert f'<details class="card soul-section-card" id="{section_id}">' in r_html.text
        soul_tab_html = r_html.text.split('id="tab-soul"', 1)[1].split('id="tab-hub"', 1)[0]
        assert soul_tab_html.count('class="soul-section-desc"') == 4
        assert 'id="soul-identity-pill"' in r_html.text
        assert 'id="soul-memories-count-tag"' in r_html.text
        assert 'id="timeline-pyramid-tree"' in r_html.text
        assert 'id="btn-timeline-refresh"' in r_html.text
        assert 'id="btn-timeline-collapse-all"' in r_html.text

        r_js = client.get("/static/app.js")
        assert r_js.status_code == 200
        assert "/api/soul/timeline/tree" in r_js.text
