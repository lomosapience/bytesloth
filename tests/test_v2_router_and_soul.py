"""Tests for ByteSloth v2.0: Priority Model Router, Failover/Circuit Breaker, Living Soul, Cabin Fever & Reconnection."""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.model_router import ModelRouter, extract_json_object, gemini_safe_json_schema
from app.core.plugin_manager import PluginManager
from app.core.service import ByteSlothService
from app.core.soul import SoulEngine
from app.main import create_app
from app.models import (
    BrainOutput,
    ModelProviderCreateRequest,
    ModelProviderUpdateRequest,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _make_mock_transport(
    host_configs: dict[str, dict[str, Any]], call_log: list[str]
) -> httpx.MockTransport:
    """In-memory httpx MockTransport simulating multiple OpenAI-compatible /v1 servers."""

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host or ""
        path = request.url.path
        call_log.append(f"{request.method} {host}{path}")
        cfg = host_configs.get(host)
        if cfg is None:
            return httpx.Response(404, json={"error": "unknown mock host"})
        if cfg.get("fail_status"):
            return httpx.Response(int(cfg["fail_status"]), json={"error": "mock failure"})
        if request.method == "GET" and path.endswith("/models"):
            models = cfg.get("models", [])
            return httpx.Response(200, json={"data": [{"id": m} for m in models]})
        if request.method == "POST" and path.endswith("/chat/completions"):
            reply = cfg.get("reply_payload", {})
            return httpx.Response(
                200,
                json={
                    "id": "chatcmpl-mock",
                    "choices": [{"message": {"role": "assistant", "content": json.dumps(reply)}}],
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_auto_seeding_from_env_variables(tmp_path: Path) -> None:
    # 1. Gemini-only .env auto-seeds Gemini Cloud as Priority 1
    cfg1 = Settings(
        data_dir=str(tmp_path / "d1"),
        llm_base_url="",
        llm_model="",
        gemini_api_key="test-gemini-key-123456",
        gemini_model="gemini-2.5-flash-lite",
    )
    router1 = ModelRouter(cfg1)
    providers1 = router1.list_providers()
    assert len(providers1) == 1
    assert providers1[0].name == "Gemini Cloud"
    assert providers1[0].provider_type == "gemini_native"
    assert providers1[0].model == "gemini-2.5-flash-lite"
    assert providers1[0].priority == 1
    assert providers1[0].enabled is True
    assert (tmp_path / "d1" / "models_chain.json").exists()

    # 2. Both LLM_BASE_URL/LLM_MODEL and GEMINI_API_KEY -> Local LLM is Priority 1, Gemini is Priority 2
    cfg2 = Settings(
        data_dir=str(tmp_path / "d2"),
        llm_provider_name="MacBook Pro Ollama",
        llm_base_url="http://host.docker.internal:11434/v1/",
        llm_model="qwen2.5:7b",
        gemini_api_key="test-gemini-key-123456",
        gemini_model="gemini-2.5-flash-lite",
    )
    router2 = ModelRouter(cfg2)
    providers2 = router2.list_providers()
    assert len(providers2) == 2
    assert providers2[0].priority == 1
    assert providers2[0].name == "MacBook Pro Ollama"
    assert providers2[0].provider_type == "openai_compat"
    assert providers2[0].base_url == "http://host.docker.internal:11434/v1"
    assert providers2[1].priority == 2
    assert providers2[1].name == "Gemini Cloud"


def test_extract_json_object_handles_think_and_fences() -> None:
    raw = (
        "<think>Thinking about coffee...</think>\n"
        "Here is your JSON:\n"
        "```json\n"
        '{"emotion": "coffee", "caption": "Espresso compiled cleanly.", "memory_note": "Morning brew"}\n'
        "```"
    )
    obj = extract_json_object(raw)
    parsed = BrainOutput.model_validate(obj)
    assert parsed.emotion == "coffee"
    assert parsed.caption == "Espresso compiled cleanly."
    assert parsed.memory_note == "Morning brew"


def test_priority_failover_circuit_breaker_and_reordering(tmp_path: Path) -> None:
    calls: list[str] = []
    transport = _make_mock_transport(
        {
            "dead.local": {"models": ["broken-model"], "fail_status": 503},
            "healthy.local": {
                "models": ["qwen2.5:7b", "llama3.2:3b"],
                "reply_payload": {
                    "emotion": "smug",
                    "caption": "Secondary node caught the failover cleanly.",
                    "memory_note": "Primary node went to sleep; backup took over.",
                    "reason": "Failed over to priority 2 local server.",
                },
            },
        },
        calls,
    )
    cfg = Settings(
        data_dir=str(tmp_path / "data"),
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
    )
    router = ModelRouter(
        cfg,
        cooldown_seconds=300.0,
        probe_timeout_seconds=1.0,
        http_transport=transport,
    )

    p1 = router.add_provider(
        ModelProviderCreateRequest(
            name="Sleeping Laptop",
            provider_type="openai_compat",
            base_url="http://dead.local/v1",
            model="broken-model",
            timeout_sec=3.0,
        )
    )
    p2 = router.add_provider(
        ModelProviderCreateRequest(
            name="Home LAN Server",
            provider_type="openai_compat",
            base_url="http://healthy.local/v1",
            model="qwen2.5:7b",
            timeout_sec=5.0,
        )
    )

    # Fetch models from healthy server
    fetched = asyncio.run(
        router.fetch_available_models(
            provider_type="openai_compat", base_url="http://healthy.local/v1"
        )
    )
    assert fetched == ["llama3.2:3b", "qwen2.5:7b"]

    # Failover from priority 1 (503) -> priority 2 (200)
    res = asyncio.run(
        router.generate_structured(
            BrainOutput,
            system_instruction="Be ByteSloth.",
            user_prompt="Say hello.",
        )
    )
    assert res is not None
    assert res.provider_id == p2.id
    assert res.provider_name == "Home LAN Server"
    assert res.model == "qwen2.5:7b"
    assert res.parsed.caption == "Secondary node caught the failover cleanly."

    # Priority 1 is now in 5-minute circuit-breaker cooldown -> skipped on next call!
    assert router.is_in_cooldown(p1.id) is True
    dead_calls_before = sum(1 for c in calls if "dead.local" in c)
    res2 = asyncio.run(
        router.generate_structured(
            BrainOutput,
            system_instruction="Be ByteSloth.",
            user_prompt="Second call.",
        )
    )
    assert res2 is not None
    assert res2.provider_id == p2.id
    assert sum(1 for c in calls if "dead.local" in c) == dead_calls_before

    # Reorder: move p2 up to Priority 1 and persist across reload
    router.move_provider(p2.id, "up")
    reloaded = ModelRouter(cfg, http_transport=transport)
    assert [p.id for p in reloaded.list_providers()] == [p2.id, p1.id]
    assert reloaded.list_providers()[0].priority == 1
    assert reloaded.list_providers()[1].priority == 2

    # Ping healthy node reports latency >= 1 and online status
    ping = asyncio.run(router.ping_provider(p2.id))
    assert ping["ok"] is True
    assert ping["latency_ms"] >= 1
    assert ping["status"] == "online"

    # Disable all providers -> falls back cleanly (returns None, never throws)
    router.update_provider(p1.id, ModelProviderUpdateRequest(enabled=False))
    router.update_provider(p2.id, ModelProviderUpdateRequest(enabled=False))
    res_off = asyncio.run(
        router.generate_structured(
            BrainOutput,
            system_instruction="Be ByteSloth.",
            user_prompt="Offline check.",
        )
    )
    assert res_off is None
    assert router.get_active_brain_info()["mode"] == "fallback"


def test_soul_reflection_offline_deck_cabin_fever_and_reconnection_api(tmp_path: Path) -> None:
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)
    data_dir = tmp_path / "data"

    calls: list[str] = []
    transport = _make_mock_transport(
        {
            "thought.local": {
                "models": ["local-sloth-7b"],
                "reply_payload": {
                    "emotion": "idea",
                    "caption": "Freed from localhost exile! Packets taste like fresh fika!",
                    "memory_note": "Escaped isolation and cheered loudly.",
                    "reason": "Celebrated reconnection after extended offline streak.",
                },
            },
            "reflect.local": {
                "models": ["local-reflect-7b"],
                "reply_payload": {
                    "new_memories": [
                        {
                            "category": "inside_joke",
                            "text": "Always blames Stockholm rain on unmerged PRs.",
                        }
                    ],
                    "sarcasm_delta": 3,
                    "curiosity_delta": 2,
                    "caffeine_need_delta": 1,
                    "morale_delta": 2,
                    "personality_summary": "Sharper sarcasm after surviving Stockholm rain and localhost exile.",
                },
            },
        },
        calls,
    )

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
        plugins_dir=str(plugins_dir),
        data_dir=str(data_dir),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
    )
    pm = PluginManager(settings)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", new_settings={"check_connectivity": False})
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    pm.update_plugin("jewish_holidays", new_settings={"use_live_hebcal": False})
    pm.update_plugin("biathlon", new_settings={"use_live_ical": False})

    router = ModelRouter(settings, http_transport=transport)
    service = ByteSlothService(settings, plugin_manager=pm, model_router=router)
    app = create_app(settings, service=service, run_scheduler=False)

    with TestClient(app) as client:
        # 1. Verify v2.0 dashboard HTML exposes Models / Brain Chain & Soul & Memory tabs + Active Brain Banner
        r_html = client.get("/")
        assert r_html.status_code == 200
        assert "Models / Brain Chain" in r_html.text
        assert "Soul &amp; Memory" in r_html.text
        assert "active-brain-banner" in r_html.text

        # 2. Add two model providers via REST API, reorder them, fetch models, ping
        r_add1 = client.post(
            "/api/models",
            json={
                "name": "Local Sloth Node",
                "provider_type": "openai_compat",
                "base_url": "http://thought.local/v1",
                "model": "local-sloth-7b",
                "timeout_sec": 5,
            },
        )
        assert r_add1.status_code == 200
        id1 = r_add1.json()["provider"]["id"]

        r_add2 = client.post(
            "/api/models",
            json={
                "name": "Reflection Node",
                "provider_type": "openai_compat",
                "base_url": "http://reflect.local/v1",
                "model": "local-reflect-7b",
                "timeout_sec": 5,
            },
        )
        assert r_add2.status_code == 200
        id2 = r_add2.json()["provider"]["id"]

        # Move id2 up to priority 1, then move id1 back up to priority 1
        r_move = client.post(f"/api/models/{id2}/move", json={"direction": "up"})
        assert r_move.status_code == 200
        assert [p["id"] for p in r_move.json()["chain"]["providers"]] == [id2, id1]

        r_move_back = client.post(f"/api/models/{id1}/move", json={"direction": "up"})
        assert r_move_back.status_code == 200
        assert [p["id"] for p in r_move_back.json()["chain"]["providers"]] == [id1, id2]

        # Fetch models via /api/models/fetch
        r_fetch = client.post(
            "/api/models/fetch",
            json={"provider_type": "openai_compat", "base_url": "http://thought.local/v1"},
        )
        assert r_fetch.status_code == 200
        assert r_fetch.json()["models"] == ["local-sloth-7b"]

        # Ping id1
        r_ping = client.post(f"/api/models/{id1}/ping")
        assert r_ping.status_code == 200
        assert r_ping.json()["ok"] is True
        assert r_ping.json()["latency_ms"] >= 1

        # 3. Simulate Isolation (Cabin Fever): mild (48) -> deep (84)
        r_iso1 = client.post("/api/soul/simulate-isolation", json={})
        assert r_iso1.status_code == 200
        assert r_iso1.json()["soul"]["identity"]["cabin_fever"] == 48
        assert r_iso1.json()["soul"]["cabin_fever_stage"] == "mild"
        assert r_iso1.json()["frame"]["emotion"] in {"low_battery", "facepalm", "bored"}

        r_iso2 = client.post("/api/soul/simulate-isolation", json={})
        assert r_iso2.status_code == 200
        assert r_iso2.json()["soul"]["identity"]["cabin_fever"] == 84
        assert r_iso2.json()["soul"]["cabin_fever_stage"] == "deep"
        assert r_iso2.json()["frame"]["emotion"] in {"winter_blues", "sleep", "low_battery"}

        # 4. Simulate Reconnection Euphoria -> uses Priority 1 LLM, forces excited sprite, logs milestone, resets cabin fever to 0!
        r_reconn = client.post("/api/soul/simulate-reconnection", json={"offline_minutes": 135})
        assert r_reconn.status_code == 200
        reconn = r_reconn.json()
        assert reconn["reconnected"] is True
        assert reconn["frame"]["emotion"] in {"idea", "resolved", "celebrating"}
        assert reconn["soul"]["identity"]["cabin_fever"] == 0
        assert reconn["soul"]["identity"]["offline_minutes"] == 0
        assert any("135" in m["text"] or "2h 15m" in m["text"] for m in reconn["soul"]["memories"])
        assert reconn["active_brain"]["mode"] == "llm"
        assert "Local Sloth Node" in reconn["active_brain"]["banner"]

        # Episodic log recorded the provider imprint
        r_ep = client.get("/api/soul/episodic-log")
        assert r_ep.status_code == 200
        assert "Local Sloth Node" in r_ep.text
        assert "local-sloth-7b" in r_ep.text

        # 5. Autonomous Reflection against Reflection Node (move id2 to priority 1)
        client.post(f"/api/models/{id2}/move", json={"direction": "up"})
        sarcasm_before = client.get("/api/soul").json()["identity"]["sarcasm"]
        r_ref = client.post("/api/soul/reflect")
        assert r_ref.status_code == 200
        ref_data = r_ref.json()
        assert ref_data["reflected"] is True
        assert ref_data["identity"]["sarcasm"] == sarcasm_before + 3
        assert any("Stockholm rain" in m["text"] for m in ref_data["soul"]["memories"])

        # 6. Manual add & delete core memory + Soul Reset to newborn state
        r_mem = client.post(
            "/api/soul/memories",
            json={"category": "custom", "text": "Loves cardamom buns during Swedish fika."},
        )
        assert r_mem.status_code == 200
        mem_id = r_mem.json()["memory"]["id"]

        r_del_mem = client.delete(f"/api/soul/memories/{mem_id}")
        assert r_del_mem.status_code == 200

        r_reset = client.post("/api/soul/reset")
        assert r_reset.status_code == 200
        reset_soul = r_reset.json()["soul"]
        assert reset_soul["identity"]["total_thoughts"] == 0
        assert reset_soul["identity"]["cabin_fever"] == 0
        assert reset_soul["memories"] == []

        # Delete providers cleanly
        assert client.delete(f"/api/models/{id1}").status_code == 200
        assert client.delete(f"/api/models/{id2}").status_code == 200


def test_offline_deck_pregeneration_via_router(tmp_path: Path) -> None:
    calls: list[str] = []
    deck_payload = {
        "idle": ["Cached idle thought 1.", "Cached idle thought 2."],
        "night": ["Cached night thought 1.", "Cached night thought 2."],
        "weekend": ["Cached weekend thought 1.", "Cached weekend thought 2."],
        "cabin_fever_mild": ["Trapped in 127.0.0.1 again.", "Pinged localhost, it waved back."],
        "cabin_fever_deep": ["Day 99 offline. Named my socket Bob.", "Digital solitary mode active."],
    }
    transport = _make_mock_transport(
        {"deck.local": {"models": ["deck-model"], "reply_payload": deck_payload}},
        calls,
    )
    cfg = Settings(
        data_dir=str(tmp_path / "data"), gemini_api_key="", llm_base_url="", llm_model=""
    )
    router = ModelRouter(cfg, http_transport=transport)
    soul = SoulEngine(tmp_path / "data" / "soul")

    router.add_provider(
        ModelProviderCreateRequest(
            name="Deck Node",
            provider_type="openai_compat",
            base_url="http://deck.local/v1",
            model="deck-model",
        )
    )
    ok = asyncio.run(soul.refresh_offline_deck(router, recent_context="Stockholm rainy desk day"))
    assert ok is True
    assert soul.deck.generated_by == "Deck Node [deck-model]"
    assert "Trapped in 127.0.0.1 again." in soul.deck.captions["cabin_fever_mild"]
    assert (tmp_path / "data" / "soul" / "offline_deck.json").exists()


def test_automatic_reconnection_euphoria_on_normal_refresh_after_30min_isolation(
    tmp_path: Path,
) -> None:
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)
    calls: list[str] = []
    state = {"online": False}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        if not state["online"]:
            return httpx.Response(503, json={"error": "host sleeping"})
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "auto-reconn-7b"}]})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "emotion": "idea",
                                    "caption": "Free from 45m solitary LAN! Sweet sweet packets!",
                                    "memory_note": "Survived 45m outage and cheered.",
                                    "reason": "Reconnected after isolation.",
                                }
                            ),
                        }
                    }
                ]
            },
        )

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        llm_base_url="http://lan.local/v1",
        llm_model="auto-reconn-7b",
        llm_provider_name="LAN Ollama",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
        sleep_start="00:00",
        sleep_end="00:00",
    )
    pm = PluginManager(settings)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", enabled=False)
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    pm.update_plugin("jewish_holidays", new_settings={"use_live_hebcal": False})
    pm.update_plugin("biathlon", new_settings={"use_live_ical": False})

    router = ModelRouter(settings, cooldown_seconds=0.0, http_transport=httpx.MockTransport(handler))
    service = ByteSlothService(settings, plugin_manager=pm, model_router=router)

    # 3 scheduled offline cycles (3 x 15m = 45m >= 30m) push cabin fever past 40
    for _ in range(3):
        asyncio.run(service.refresh(source="scheduled"))
    assert service.soul.identity.offline_minutes >= 45
    assert service.soul.identity.cabin_fever >= 30

    # Connectivity returns -> next normal refresh triggers RECONNECTED_AFTER_ISOLATION automatically!
    state["online"] = True
    res = asyncio.run(service.refresh(source="scheduled"))
    assert res.get("reconnected") is True
    assert res["frame"]["badge"] == "RECONNECTED"
    assert res["frame"]["emotion"] in {"idea", "resolved", "celebrating"}
    assert service.soul.identity.cabin_fever == 0
    assert service.soul.identity.offline_minutes == 0
    assert len(service.soul.memories) >= 1


def test_gemini_safe_json_schema_strips_defaults_recursively() -> None:
    from app.core.evolution import EvolutionProposalOutput
    from app.core.soul import OfflineDeckOutput, SoulReflectionOutput
    from app.models import EventMappingOutput

    def _has_forbidden_key(obj: Any) -> bool:
        if isinstance(obj, dict):
            if any(k in obj for k in ("default", "additionalProperties", "additional_properties")):
                return True
            return any(_has_forbidden_key(v) for v in obj.values())
        if isinstance(obj, list):
            return any(_has_forbidden_key(v) for v in obj)
        return False

    for cls in (
        BrainOutput,
        EventMappingOutput,
        SoulReflectionOutput,
        OfflineDeckOutput,
        EvolutionProposalOutput,
    ):
        cleaned = gemini_safe_json_schema(cls)
        assert not _has_forbidden_key(cleaned), f"{cls.__name__} still has forbidden schema keys"

