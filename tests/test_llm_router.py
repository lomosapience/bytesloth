"""Unit tests for the provider-agnostic, config-driven LLM router (`app/core/llm_router/`)."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.core.llm_router import (
    AnthropicCompatibleAdapter,
    LLMRouter,
    LLMRouterConfig,
    MissingCredentialsError,
    ModelSpec,
    PoolSpec,
    ProviderSpec,
    RateLimitError,
    ResetPolicy,
    RouterExhaustedError,
    compute_reset_window,
    load_router_config,
    save_router_config,
)
from app.core.model_router import ModelRouter

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class _SimpleOutput(BaseModel):
    reply: str


class _MutableClock:
    def __init__(self, start_utc: datetime) -> None:
        self.now = start_utc

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: Any) -> datetime:
        self.now = self.now + timedelta(**kwargs)
        return self.now


class _ScriptedAdapter:
    """Generic mock LLMProviderAdapter supporting scripted responses & rate-limit errors."""

    def __init__(self, provider_label: str) -> None:
        self.provider_label = provider_label
        self.calls: list[str] = []
        self.failures: dict[str, list[Exception]] = {}

    def queue_error(self, model_name: str, exc: Exception) -> None:
        self.failures.setdefault(model_name, []).append(exc)

    async def generate(
        self,
        prompt: str,
        system_prompt: str,
        model_config: ModelSpec,
        **kwargs: Any,
    ) -> str:
        self.calls.append(model_config.model_name)
        q = self.failures.get(model_config.model_name)
        if q:
            raise q.pop(0)
        if kwargs.get("response_schema") is not None:
            return json.dumps({"reply": f"{self.provider_label}:{model_config.model_name}"})
        return f"{self.provider_label}:{model_config.model_name}"


def test_default_and_example_yaml_configs_and_validation() -> None:
    # 1. Shipped default config matches exact Gemini + Groq + OpenRouter quotas & pools
    cfg = load_router_config(PROJECT_ROOT / "config" / "llm_router.yaml")
    assert cfg.reset_policy.timezone == "America/Los_Angeles"
    assert cfg.reset_policy.reset_time == "00:00"
    assert cfg.reset_policy.buffer_minutes == 1
    assert cfg.providers["gemini_free"].type == "gemini"
    assert cfg.providers["gemini_free"].api_key_env == "GEMINI_API_KEY"
    assert cfg.providers["groq"].type == "openai_compatible"
    assert cfg.providers["groq"].api_key_env == "GROQ_API_KEY"
    assert cfg.effective_reset_policy("groq").timezone == "UTC"
    assert cfg.providers["openrouter"].type == "openai_compatible"
    assert cfg.providers["openrouter"].api_key_env == "OPENROUTER_API_KEY"
    assert cfg.providers["openrouter"].timeout_sec == 25.0
    assert cfg.effective_reset_policy("openrouter").timezone == "UTC"

    assert cfg.pools["evolution"].models == [
        "gemini-4-hydrogen",
        "gemini-helium",
        "gemini-3.8-flash",
        "groq-gpt-oss-120b",
        "nemotron-3-ultra-550b-a55b-free",
        "nemotron-3.5-super-vl-free",
        "openrouter-free",
    ]
    assert cfg.pools["evolution"].fallback_pool == "smart"

    assert cfg.pools["smart"].models == [
        "gemini-3.8-flash",
        "gemini-3.7-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash",
        "gemini-helium",
        "gemini-4-hydrogen",
        "groq-gpt-oss-120b",
        "groq-qwen3.8-27b",
        "nemotron-3.5-super-vl-free",
        "nemotron-3.5-lightning-free",
        "openrouter-free",
    ]
    assert cfg.pools["smart"].fallback_pool == "pulse"

    assert cfg.pools["pulse"].models == [
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        "gemma-4-31b-it",
        "gemma-4-26b-a4b-it",
        "groq-qwen3.8-27b",
        "groq-gpt-oss-20b",
    ]
    assert cfg.pools["pulse"].fallback_pool is None

    # Exact quota checks across Gemini, Groq & OpenRouter Tier 1 `:free` + per-pool budgets
    assert (cfg.models["gemini-4-hydrogen"].rpm, cfg.models["gemini-4-hydrogen"].tpm, cfg.models["gemini-4-hydrogen"].rpd) == (5, 250000, 20)
    assert (cfg.models["gemini-3.5-flash-lite"].rpm, cfg.models["gemini-3.5-flash-lite"].tpm, cfg.models["gemini-3.5-flash-lite"].rpd) == (15, 250000, 500)
    assert (cfg.models["gemma-4-31b-it"].rpm, cfg.models["gemma-4-31b-it"].tpm, cfg.models["gemma-4-31b-it"].rpd) == (30, 16000, 14400)
    assert (cfg.models["groq-gpt-oss-120b"].rpm, cfg.models["groq-gpt-oss-120b"].tpm, cfg.models["groq-gpt-oss-120b"].rpd) == (30, 8000, 1000)
    assert (cfg.models["groq-qwen3.8-27b"].rpm, cfg.models["groq-qwen3.8-27b"].tpm, cfg.models["groq-qwen3.8-27b"].rpd) == (30, 6000, 1000)
    assert (cfg.models["nemotron-3-ultra-550b-a55b-free"].rpm, cfg.models["nemotron-3-ultra-550b-a55b-free"].tpm, cfg.models["nemotron-3-ultra-550b-a55b-free"].rpd) == (8, 60000, 8)
    assert (cfg.models["nemotron-3.5-super-vl-free"].rpm, cfg.models["nemotron-3.5-super-vl-free"].tpm, cfg.models["nemotron-3.5-super-vl-free"].rpd) == (10, 80000, 14)
    assert (cfg.models["nemotron-3.5-lightning-free"].rpm, cfg.models["nemotron-3.5-lightning-free"].tpm, cfg.models["nemotron-3.5-lightning-free"].rpd) == (12, 80000, 20)
    assert (cfg.models["openrouter-free"].rpm, cfg.models["openrouter-free"].tpm, cfg.models["openrouter-free"].rpd) == (10, 60000, 8)
    assert cfg.models["gemma-4-31b-it"].effective_max_input_tokens() <= 13600
    assert cfg.models["gemma-4-26b-a4b-it"].effective_max_input_tokens() <= 13600
    assert cfg.scheduler.evolution_interval_hours == 24
    assert cfg.effective_pool_budget("evolution").max_output_tokens == 2400
    assert cfg.effective_pool_budget("smart").max_output_tokens == 900
    assert cfg.effective_pool_budget("pulse").max_output_tokens == 380

    # 2. Multi-provider example config also validates cleanly
    ex_cfg = load_router_config(PROJECT_ROOT / "config" / "llm_router.example.yaml")
    assert "local_ollama" in ex_cfg.providers
    assert "groq" in ex_cfg.providers
    assert "openrouter" in ex_cfg.providers

    # 3. Rejects raw inline API keys (security constraint)
    with pytest.raises(ValidationError, match="api_key_env"):
        LLMRouterConfig.model_validate(
            {
                "providers": {"bad": {"type": "gemini", "api_key": "raw-secret"}},
                "models": {"m1": {"provider": "bad", "model_name": "x"}},
                "pools": {"p": {"models": ["m1"]}},
            }
        )

    # 4. Rejects cyclic fallback_pool chains
    with pytest.raises(ValidationError, match="Cyclic fallback_pool"):
        LLMRouterConfig.model_validate(
            {
                "providers": {"p": {"type": "mock", "api_key_env": ""}},
                "models": {"m1": {"provider": "p", "model_name": "m1"}},
                "pools": {
                    "a": {"models": ["m1"], "fallback_pool": "b"},
                    "b": {"models": ["m1"], "fallback_pool": "a"},
                },
            }
        )


def test_round_robin_rotation_and_persistence(tmp_path: Path) -> None:
    cfg = load_router_config(PROJECT_ROOT / "config" / "llm_router.yaml")
    cfg.pools["evolution"].strategy = "round_robin"
    adapter = _ScriptedAdapter("mock")
    clock = _MutableClock(datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))
    state_path = tmp_path / "router_state.json"

    router = LLMRouter(
        cfg,
        state_path=state_path,
        adapters={"gemini_free": adapter},
        env={"GEMINI_API_KEY": "test-key"},
        clock=clock,
    )

    picks: list[str] = []
    for _ in range(6):
        res = asyncio.run(router.generate("hello", pool="evolution"))
        picks.append(res.model_id)

    assert picks == [
        "gemini-4-hydrogen",
        "gemini-helium",
        "gemini-3.8-flash",
        "gemini-4-hydrogen",
        "gemini-helium",
        "gemini-3.8-flash",
    ]
    assert state_path.exists()

    # After simulated Pi reboot (reload from disk), RPD counts & cursor persist
    reloaded = LLMRouter(
        cfg,
        state_path=state_path,
        adapters={"gemini_free": adapter},
        env={"GEMINI_API_KEY": "test-key"},
        clock=clock,
    )
    status = reloaded.get_status_payload()
    assert status["models"]["gemini-4-hydrogen"]["requests_today"] == 2
    assert status["models"]["gemini-4-hydrogen"]["remaining_rpd"] == 18


def test_rpm_429_cooldown_skips_without_retry_spam_and_recovers(tmp_path: Path) -> None:
    cfg = load_router_config(PROJECT_ROOT / "config" / "llm_router.yaml")
    cfg.pools["evolution"].strategy = "round_robin"
    adapter = _ScriptedAdapter("mock")
    clock = _MutableClock(datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))
    router = LLMRouter(
        cfg,
        state_path=tmp_path / "state.json",
        adapters={"gemini_free": adapter},
        env={"GEMINI_API_KEY": "test-key"},
        clock=clock,
    )

    # First model in evolution hits 429 RPM -> immediate switch to 2nd model, no retry on 1st
    adapter.queue_error(
        "gemini-4-hydrogen",
        RateLimitError("429 Requests per minute exceeded", kind="rpm", retry_after_sec=60.0),
    )

    r1 = asyncio.run(router.generate("ping 1", pool="evolution"))
    assert r1.model_id == "gemini-helium"
    assert adapter.calls == ["gemini-4-hydrogen", "gemini-helium"]

    # Next two calls rotate among remaining ready models without touching gemini-4-hydrogen
    r2 = asyncio.run(router.generate("ping 2", pool="evolution"))
    r3 = asyncio.run(router.generate("ping 3", pool="evolution"))
    assert r2.model_id == "gemini-3.8-flash"
    assert r3.model_id == "gemini-helium"
    assert adapter.calls.count("gemini-4-hydrogen") == 1

    # Advance clock past 60s cooldown -> gemini-4-hydrogen automatically rejoins rotation
    clock.advance(seconds=61)
    picks_after = [
        asyncio.run(router.generate("ping later", pool="evolution")).model_id for _ in range(3)
    ]
    assert "gemini-4-hydrogen" in picks_after


def test_rpd_429_exhaustion_until_timezone_aware_midnight_pt_reset(tmp_path: Path) -> None:
    cfg = load_router_config(PROJECT_ROOT / "config" / "llm_router.yaml")
    adapter = _ScriptedAdapter("mock")
    pt = ZoneInfo("America/Los_Angeles")
    # 2026-12-19 23:30 PT (PST = UTC-8 -> 2026-12-20 07:30 UTC)
    start_utc = datetime(2026, 12, 19, 23, 30, tzinfo=pt).astimezone(timezone.utc)
    clock = _MutableClock(start_utc)
    state_path = tmp_path / "state.json"

    _, expected_reset_utc = compute_reset_window(start_utc, ResetPolicy())
    assert expected_reset_utc == datetime(2026, 12, 20, 0, 1, tzinfo=pt).astimezone(timezone.utc)

    router = LLMRouter(
        cfg,
        state_path=state_path,
        adapters={"gemini_free": adapter},
        env={"GEMINI_API_KEY": "test-key"},
        clock=clock,
    )
    adapter.queue_error(
        "gemini-4-hydrogen",
        RateLimitError("429 GenerateRequestsPerDayPerProjectPerModel exceeded", kind="rpd"),
    )

    r1 = asyncio.run(router.generate("daily test", pool="evolution"))
    assert r1.model_id == "gemini-helium"

    # Reload from disk at 00:00:30 PT (still inside 1-min buffer) -> STILL exhausted!
    clock.now = datetime(2026, 12, 20, 0, 0, 30, tzinfo=pt).astimezone(timezone.utc)
    reloaded = LLMRouter(
        cfg,
        state_path=state_path,
        adapters={"gemini_free": adapter},
        env={"GEMINI_API_KEY": "test-key"},
        clock=clock,
    )
    st_before = reloaded.get_status_payload()["models"]["gemini-4-hydrogen"]
    assert st_before["status"] == "exhausted"
    assert st_before["remaining_rpd"] == 0

    # Advance to 00:01:05 PT (past Midnight PT + 1 min buffer) -> automatically re-enabled with full RPD!
    clock.now = datetime(2026, 12, 20, 0, 1, 5, tzinfo=pt).astimezone(timezone.utc)
    st_after = reloaded.get_status_payload()["models"]["gemini-4-hydrogen"]
    assert st_after["status"] == "ready"
    assert st_after["remaining_rpd"] == 20


def test_16k_tpm_token_guard_skips_gemma_on_large_prompts(tmp_path: Path) -> None:
    cfg = load_router_config(PROJECT_ROOT / "config" / "llm_router.yaml")
    adapter = _ScriptedAdapter("mock")
    clock = _MutableClock(datetime(2026, 12, 19, 14, 0, tzinfo=timezone.utc))
    router = LLMRouter(
        cfg,
        state_path=tmp_path / "state.json",
        adapters={"gemini_free": adapter},
        env={"GEMINI_API_KEY": "test-key"},
        clock=clock,
    )

    # Start pulse cursor right on gemma-4-31b-it (index 2)
    router.state.set_pool_cursor("pulse", 2)

    # Large prompt (~14,000 tokens = 56,000 chars) exceeds Gemma's 16K TPM / 12K input cap
    big_prompt = "A" * 56000
    res_big = asyncio.run(router.generate(big_prompt, pool="pulse"))
    assert res_big.model_id in {"gemini-3.5-flash-lite", "gemini-3.1-flash-lite"}
    assert "gemma-4-31b-it" not in adapter.calls
    assert "gemma-4-26b-a4b-it" not in adapter.calls

    # Small prompt uses Gemma models normally when cursor reaches them
    router.state.set_pool_cursor("pulse", 2)
    res_small = asyncio.run(router.generate("Short e-ink quip please.", pool="pulse"))
    assert res_small.model_id == "gemma-4-31b-it"


def test_cross_pool_fallback_evolution_to_smart_to_pulse(tmp_path: Path) -> None:
    cfg = load_router_config(PROJECT_ROOT / "config" / "llm_router.yaml")
    adapter = _ScriptedAdapter("mock")
    clock = _MutableClock(datetime(2026, 12, 19, 15, 0, tzinfo=timezone.utc))
    router = LLMRouter(
        cfg,
        state_path=tmp_path / "state.json",
        adapters={"gemini_free": adapter},
        env={"GEMINI_API_KEY": "test-key"},
        clock=clock,
    )

    # Exhaust all 3 models in `evolution` -> should fall back to `smart` (`gemini-3.7-flash` / `gemini-3.6-flash` / `gemini-3.5-flash`)
    for mid in cfg.pools["evolution"].models:
        adapter.queue_error(mid, RateLimitError("429 RPD limit reached", kind="rpd"))

    res_smart = asyncio.run(router.generate("reflect on today", pool="evolution"))
    assert res_smart.requested_pool == "evolution"
    assert res_smart.resolved_pool == "smart"
    assert res_smart.model_id in {"gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash"}
    # Shared model gemini-3.8-flash was NOT retried in smart after failing in evolution!
    assert adapter.calls.count("gemini-3.8-flash") == 1

    # Now exhaust the remaining models in `smart` -> should fall all the way back to `pulse`!
    for mid in ("gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash"):
        adapter.queue_error(mid, RateLimitError("429 daily limit", kind="rpd"))

    res_pulse = asyncio.run(router.generate("still need a reply", pool="evolution"))
    assert res_pulse.requested_pool == "evolution"
    assert res_pulse.resolved_pool == "pulse"
    assert res_pulse.model_id in cfg.pools["pulse"].models

    # Exhaust every remaining pulse model -> raises RouterExhaustedError cleanly
    for mid in cfg.pools["pulse"].models:
        adapter.queue_error(mid, RateLimitError("429 daily limit", kind="rpd"))
    with pytest.raises(RouterExhaustedError):
        asyncio.run(router.generate("all gone", pool="evolution"))


def test_pool_aware_cadence_adaptive_stretch_reflection_scaling_and_evolution_window(
    tmp_path: Path,
) -> None:
    from app.core.llm_router.state import compute_reset_window  # noqa: F401

    cfg = load_router_config(PROJECT_ROOT / "config" / "llm_router.yaml")
    assert cfg.scheduler.pulse_interval_minutes == 5

    adapter = _ScriptedAdapter("mock")
    clock = _MutableClock(datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc))
    router = LLMRouter(
        cfg,
        state_path=tmp_path / "state.json",
        adapters={"gemini_free": adapter},
        env={"GEMINI_API_KEY": "test-key"},
        clock=clock,
    )

    # Fresh quota -> base 5-minute cadence
    assert router.pool_quota_ratio("pulse") == 1.0
    assert router.suggested_pulse_interval_minutes("pulse") == 5

    # Burn most of pulse's daily quota (simulate by recording RPD usage) -> cadence stretches automatically
    policy = cfg.effective_reset_policy("gemini_free")
    for mid in cfg.pools["pulse"].models:
        limit = cfg.models[mid].rpd
        for _ in range(int(limit * 0.8)):
            router.state.record_success(
                mid, estimated_tokens=10, now_utc=clock.now, policy=policy
            )
    ratio = router.pool_quota_ratio("pulse")
    assert 0.15 <= ratio <= 0.25
    assert router.suggested_pulse_interval_minutes("pulse") == 20  # 5 min x 4

    # Nearly exhausted -> capped at max_pulse_interval_minutes (30)
    for mid in cfg.pools["pulse"].models:
        limit = cfg.models[mid].rpd
        for _ in range(int(limit * 0.15)):
            router.state.record_success(
                mid, estimated_tokens=10, now_utc=clock.now, policy=policy
            )
    assert router.suggested_pulse_interval_minutes("pulse") == 30

    # Evolution window 00:05 PT -> 09:05 Stockholm (CET) in winter
    assert router.local_evolution_time(ZoneInfo("Europe/Stockholm")) == (9, 5)

    # ModelRouter wiring: pool cadence only active with credentials and no local OpenAI-compatible provider
    settings = Settings(
        data_dir=str(tmp_path / "app_data"),
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
    )
    mr = ModelRouter(settings, pool_router=router)
    assert mr.pool_cadence_active() is True
    assert mr.get_pool_refresh_minutes() == 30
    # 90-minute reflection target scales cycles with cadence (5 min -> 18 cycles; never below default)
    assert mr.get_pool_reflection_cycles(5, 6) == 18
    assert mr.get_pool_reflection_cycles(30, 6) == 6
    assert mr.get_pool_evolution_time(ZoneInfo("Europe/Stockholm")) == (9, 5)

    # Without credentials the legacy cadence is untouched
    no_key_router = LLMRouter(
        cfg,
        state_path=tmp_path / "state2.json",
        adapters=None,
        env={"GEMINI_API_KEY": ""},
        clock=clock,
    )
    mr2 = ModelRouter(settings, pool_router=no_key_router)
    assert mr2.pool_cadence_active() is False
    assert mr2.get_pool_refresh_minutes() is None


def test_mixing_two_distinct_providers_in_one_pool_and_model_router_integration(tmp_path: Path) -> None:
    """Mix a custom mock provider AND an OpenAI-compatible HTTP provider in ONE pool (zero Gemini!)."""
    http_calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        http_calls.append(f"{request.method} {request.url}")
        assert request.headers.get("authorization") == "Bearer test-groq-token"
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps({"reply": f"http_groq:{body['model']}"}),
                        }
                    }
                ]
            },
        )

    mixed_cfg = LLMRouterConfig.model_validate(
        {
            "reset_policy": {"timezone": "UTC", "reset_time": "00:00", "buffer_minutes": 1},
            "providers": {
                "custom_alpha": {"type": "mock_alpha", "api_key_env": ""},
                "groq_cloud": {
                    "type": "openai_compatible",
                    "base_url": "https://api.groq.com/openai/v1",
                    "api_key_env": "GROQ_API_KEY",
                    "timeout_sec": 10,
                },
            },
            "models": {
                "alpha-1": {
                    "provider": "custom_alpha",
                    "model_name": "alpha-small",
                    "rpm": 10,
                    "tpm": 100000,
                    "rpd": 100,
                },
                "groq-llama": {
                    "provider": "groq_cloud",
                    "model_name": "llama-3.3-70b-versatile",
                    "rpm": 30,
                    "tpm": 12000,
                    "rpd": 1000,
                },
            },
            "pools": {
                "mixed_pool": {
                    "models": ["alpha-1", "groq-llama"],
                    "fallback_pool": None,
                }
            },
        }
    )

    alpha_adapter = _ScriptedAdapter("alpha")
    router = LLMRouter(
        mixed_cfg,
        state_path=tmp_path / "mixed_state.json",
        adapters={"custom_alpha": alpha_adapter},
        env={"GROQ_API_KEY": "test-groq-token"},
        http_transport=httpx.MockTransport(handler),
    )

    r1 = asyncio.run(
        router.generate_structured(_SimpleOutput, pool="mixed_pool", user_prompt="turn 1")
    )
    r2 = asyncio.run(
        router.generate_structured(_SimpleOutput, pool="mixed_pool", user_prompt="turn 2")
    )
    assert r1.provider_id == "custom_alpha"
    assert r1.parsed.reply == "alpha:alpha-small"
    assert r2.provider_id == "groq_cloud"
    assert r2.parsed.reply == "http_groq:llama-3.3-70b-versatile"
    assert len(http_calls) == 1

    # Also verify seamless integration inside ByteSloth's ModelRouter wrapper
    settings = Settings(
        data_dir=str(tmp_path / "app_data"),
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
    )
    mr = ModelRouter(settings, pool_router=router)
    assert mr.has_enabled_providers() is True
    wrapped = asyncio.run(
        mr.generate_structured(
            _SimpleOutput,
            system_instruction="Test",
            user_prompt="turn 3",
            pool="mixed_pool",
        )
    )
    assert wrapped is not None
    assert wrapped.model == "alpha-1"
    assert mr.get_pool_router_status() is not None


def test_llm_router_api_and_reload_endpoint(tmp_path: Path) -> None:
    import shutil
    from fastapi.testclient import TestClient
    from app.core.plugin_manager import PluginManager
    from app.core.service import ByteSlothService
    from app.main import create_app

    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)
    data_dir = tmp_path / "data"
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="test-key",
        plugins_dir=str(plugins_dir),
        data_dir=str(data_dir),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
    )
    pm = PluginManager(cfg)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", new_settings={"check_connectivity": False})
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    pm.update_plugin("jewish_holidays", new_settings={"use_live_hebcal": False})
    pm.update_plugin("biathlon", new_settings={"use_live_ical": False})

    app = create_app(cfg, service=ByteSlothService(cfg, plugin_manager=pm), run_scheduler=False)
    with TestClient(app) as client:
        r_status = client.get("/api/llm-router")
        assert r_status.status_code == 200
        body = r_status.json()
        assert body["enabled"] is True
        assert body["pools"]["pulse"]["budget"]["max_output_tokens"] == 380

        # Place live override in ./data/config/llm_router.yaml and hot-reload via API
        override_dir = data_dir / "config"
        override_dir.mkdir(parents=True, exist_ok=True)
        (override_dir / "llm_router.yaml").write_text(
            "version: 1\n"
            "providers:\n"
            "  gemini_free:\n"
            "    type: gemini\n"
            "    api_key_env: GEMINI_API_KEY\n"
            "models:\n"
            "  m1:\n"
            "    provider: gemini_free\n"
            "    model_name: gemini-3.5-flash-lite\n"
            "pools:\n"
            "  pulse:\n"
            "    models: [m1]\n"
            "    budget:\n"
            "      max_output_tokens: 777\n",
            encoding="utf-8",
        )
        r_reload = client.post("/api/llm-router/reload")
        assert r_reload.status_code == 200
        rel_body = r_reload.json()
        assert rel_body["ok"] is True
        assert rel_body["pool_router"]["pools"]["pulse"]["budget"]["max_output_tokens"] == 777


def test_anthropic_compatible_adapter_and_router_behavior(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(
            {
                "url": str(request.url),
                "headers": dict(request.headers),
                "body": body,
            }
        )
        idx = len(calls)
        if idx == 1:
            return httpx.Response(
                200,
                json={"content": [{"type": "text", "text": "hello from messages endpoint"}]},
            )
        if idx == 2:
            return httpx.Response(
                200,
                json={"content": [{"type": "text", "text": '{"reply":"structured-ok"}'}]},
            )
        if idx == 3:
            return httpx.Response(
                200,
                json={"content": [{"type": "text", "text": "vision-ok"}]},
            )
        if idx == 4:
            return httpx.Response(
                429,
                headers={"Retry-After": "12"},
                text="Requests per minute rate_limit exceeded",
            )
        return httpx.Response(
            429,
            text="Daily limit RPD exceeded",
        )

    pspec = ProviderSpec(
        type="anthropic_compatible",
        base_url="https://proxy.example.test/v1/messages",
        api_key_env="GENERIC_ANTHROPIC_ENV",
        extra_headers={"X-Custom-Header": "bytesloth-test"},
    )
    mspec = ModelSpec(provider="anth", model_name="messages-model-1", supports_vision=True)
    adapter = AnthropicCompatibleAdapter(
        pspec,
        env={"GENERIC_ANTHROPIC_ENV": "tok-123"},
        http_transport=httpx.MockTransport(handler),
    )

    # 1. Plain text completion
    txt = asyncio.run(adapter.generate("hi there", "be concise", mspec))
    assert txt == "hello from messages endpoint"
    assert calls[0]["url"] == "https://proxy.example.test/v1/messages"
    assert calls[0]["headers"]["x-api-key"] == "tok-123"
    assert calls[0]["headers"]["anthropic-version"] == "2023-06-01"
    assert calls[0]["headers"]["x-custom-header"] == "bytesloth-test"

    # 2. Structured JSON via full router
    cfg = LLMRouterConfig(
        providers={"anth": pspec},
        models={"anth-m1": mspec},
        pools={"smart": PoolSpec(models=["anth-m1"])},
    )
    router = LLMRouter(
        cfg,
        state_path=tmp_path / "anth_state.json",
        env={"GENERIC_ANTHROPIC_ENV": "tok-123"},
        http_transport=httpx.MockTransport(handler),
    )
    structured = asyncio.run(
        router.generate_structured(_SimpleOutput, pool="smart", user_prompt="return json")
    )
    assert structured.parsed.reply == "structured-ok"
    assert "JSON Schema" in calls[1]["body"]["system"]

    # 3. Vision attachment (base64 image block)
    vis = asyncio.run(
        adapter.generate(
            "describe image",
            "sys",
            mspec,
            image_bytes=b"\x89PNG\r\n",
            image_mime="image/png",
        )
    )
    assert vis == "vision-ok"
    user_blocks = calls[2]["body"]["messages"][0]["content"]
    assert isinstance(user_blocks, list)
    assert user_blocks[0]["type"] == "image"
    assert user_blocks[0]["source"]["media_type"] == "image/png"

    # 4. 429 RPM -> cooldown
    with pytest.raises(RateLimitError) as exc_rpm:
        asyncio.run(adapter.generate("p", "s", mspec))
    assert exc_rpm.value.kind == "rpm"
    assert exc_rpm.value.retry_after_sec == 12.0

    # 5. 429 RPD -> daily exhaustion
    with pytest.raises(RateLimitError) as exc_rpd:
        asyncio.run(adapter.generate("p", "s", mspec))
    assert exc_rpd.value.kind == "rpd"

    # 6. Missing credentials
    missing_adapter = AnthropicCompatibleAdapter(pspec, env={})
    with pytest.raises(MissingCredentialsError):
        asyncio.run(missing_adapter.generate("p", "s", mspec))


def test_unlimited_models_disabled_flags_and_save_roundtrip(tmp_path: Path) -> None:
    seen_models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_models.append(body["model"])
        return httpx.Response(200, json={"choices": [{"message": {"content": f"ok:{body['model']}"}}]})

    cfg = LLMRouterConfig(
        providers={
            "local_disabled": ProviderSpec(
                type="openai_compatible",
                base_url="http://127.0.0.1:11434/v1",
                api_key_env="",
                enabled=False,
            ),
            "local_active": ProviderSpec(
                type="openai_compatible",
                base_url="http://127.0.0.1:11435/v1",
                api_key_env="",
                enabled=True,
            ),
        },
        models={
            "m_from_disabled_prov": ModelSpec(provider="local_disabled", model_name="skip-prov"),
            "m_disabled": ModelSpec(provider="local_active", model_name="skip-mod", enabled=False),
            "m_unlimited": ModelSpec(provider="local_active", model_name="unlimited-7b"),
        },
        pools={"pulse": PoolSpec(models=["m_from_disabled_prov", "m_disabled", "m_unlimited"])},
    )

    cfg_file = tmp_path / "saved_router.yaml"
    save_router_config(cfg, cfg_file)
    reloaded = load_router_config(cfg_file)
    assert reloaded.providers["local_disabled"].enabled is False
    assert reloaded.models["m_disabled"].enabled is False
    assert reloaded.models["m_unlimited"].rpm is None
    assert reloaded.models["m_unlimited"].rpd is None

    router = LLMRouter(
        reloaded,
        state_path=tmp_path / "unlim_state.json",
        http_transport=httpx.MockTransport(handler),
    )
    assert router.pool_quota_ratio("pulse") == 1.0

    for _ in range(3):
        resp = asyncio.run(router.generate("ping", pool="pulse"))
        assert resp.model_id == "m_unlimited"
        assert resp.remaining_rpd is None

    assert seen_models == ["unlimited-7b", "unlimited-7b", "unlimited-7b"]


def test_unified_llm_router_crud_yaml_and_ping_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil
    from fastapi.testclient import TestClient
    from app.core.plugin_manager import PluginManager
    from app.core.service import ByteSlothService
    from app.main import create_app

    tracked_default = PROJECT_ROOT / "config" / "llm_router.yaml"
    default_snapshot = tracked_default.read_text(encoding="utf-8")

    monkeypatch.setenv("CUSTOM_OPENAI_ENV_TOKEN", "secret-openai-token")
    monkeypatch.setenv("CUSTOM_ANTH_ENV_TOKEN", "secret-anth-token")

    def mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://generic-openai.test/v1/models":
            return httpx.Response(200, json={"data": [{"id": "generic-fast-1"}, {"id": "generic-smart-2"}]})
        if url == "https://generic-anth.test/v1/models":
            return httpx.Response(200, json={"data": [{"id": "anth-model-a"}]})
        return httpx.Response(404, text="not found")

    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins", plugins_dir)
    data_dir = tmp_path / "data"
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(data_dir),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
    )
    pm = PluginManager(cfg)
    pm.update_plugin("weather_outfits", enabled=False)
    pm.update_plugin("system_vitals", new_settings={"check_connectivity": False})
    pm.update_plugin("swedish_fika", new_settings={"enable_winter_blues": False})
    pm.update_plugin("jewish_holidays", new_settings={"use_live_hebcal": False})
    pm.update_plugin("biathlon", new_settings={"use_live_ical": False})

    service = ByteSlothService(cfg, plugin_manager=pm)
    service.model_router._http_transport = httpx.MockTransport(mock_handler)
    service.model_router.reload_pool_router()

    app = create_app(cfg, service=service, run_scheduler=False)
    with TestClient(app) as client:
        # 1. Upsert OpenAI-compatible & Anthropic-compatible generic providers
        r_p1 = client.put(
            "/api/llm-router/providers/custom_openai",
            json={
                "type": "openai_compatible",
                "base_url": "https://generic-openai.test/v1",
                "api_key_env": "CUSTOM_OPENAI_ENV_TOKEN",
                "timeout_sec": 12,
                "enabled": True,
            },
        )
        assert r_p1.status_code == 200
        assert r_p1.json()["pool_router"]["providers"]["custom_openai"]["credentials_ready"] is True

        r_p2 = client.put(
            "/api/llm-router/providers/custom_anth",
            json={
                "type": "anthropic_compatible",
                "base_url": "https://generic-anth.test/v1",
                "api_key_env": "CUSTOM_ANTH_ENV_TOKEN",
                "timeout_sec": 15,
                "enabled": True,
            },
        )
        assert r_p2.status_code == 200
        assert (data_dir / "config" / "llm_router.yaml").is_file()

        # Secret rejection
        r_secret = client.put(
            "/api/llm-router/providers/bad_secret",
            json={"type": "openai_compatible", "api_key": "raw-secret-forbidden"},
        )
        assert r_secret.status_code == 422

        # 2. Ping & Fetch models for both protocols
        r_ping = client.post("/api/llm-router/providers/custom_openai/ping")
        assert r_ping.status_code == 200
        assert r_ping.json()["ok"] is True
        assert r_ping.json()["models_count"] == 2

        r_fetch_oai = client.post(
            "/api/llm-router/providers/fetch-models",
            json={"provider_id": "custom_openai"},
        )
        assert r_fetch_oai.status_code == 200
        assert r_fetch_oai.json()["models"] == ["generic-fast-1", "generic-smart-2"]

        r_fetch_anth = client.post(
            "/api/llm-router/providers/fetch-models",
            json={"provider_id": "custom_anth"},
        )
        assert r_fetch_anth.status_code == 200
        assert r_fetch_anth.json()["models"] == ["anth-model-a"]

        # 3. Upsert unlimited model & assign to pulse pool
        r_m1 = client.put(
            "/api/llm-router/models/gen-fast",
            json={
                "provider": "custom_openai",
                "model_name": "generic-fast-1",
                "supports_vision": False,
                "pools": ["pulse"],
            },
        )
        assert r_m1.status_code == 200
        pr_after_m1 = r_m1.json()["pool_router"]
        assert "gen-fast" in pr_after_m1["pools"]["pulse"]["models"]
        assert pr_after_m1["models"]["gen-fast"]["limits"]["rpd"] is None

        # 4. Create custom pool + reject fallback cycle
        r_pool = client.put(
            "/api/llm-router/pools/local_only",
            json={"models": ["gen-fast"], "fallback_pool": "pulse", "description": "Local fast tier"},
        )
        assert r_pool.status_code == 200
        assert "local_only" in r_pool.json()["pool_router"]["pools"]

        r_cycle = client.put(
            "/api/llm-router/pools/pulse",
            json={"models": ["gen-fast"], "fallback_pool": "local_only"},
        )
        assert r_cycle.status_code == 400

        # Delete custom pool
        r_del_pool = client.delete("/api/llm-router/pools/local_only")
        assert r_del_pool.status_code == 200
        assert "local_only" not in r_del_pool.json()["pool_router"]["pools"]

        # Delete model & provider
        assert client.delete("/api/llm-router/models/gen-fast").status_code == 200
        assert client.delete("/api/llm-router/providers/custom_openai").status_code == 200
        assert "custom_openai" not in client.get("/api/llm-router").json()["providers"]

        # 5. Raw YAML GET/PUT validation & secret rejection
        r_yaml = client.get("/api/llm-router/yaml")
        assert r_yaml.status_code == 200
        yaml_text = r_yaml.json()["yaml_text"]
        assert "custom_anth" in yaml_text

        r_yaml_bad = client.put(
            "/api/llm-router/yaml",
            json={
                "yaml_text": (
                    "version: 1\n"
                    "providers:\n"
                    "  p1:\n"
                    "    type: openai_compatible\n"
                    "    api_key: nope\n"
                    "models: {}\n"
                    "pools:\n"
                    "  pulse:\n"
                    "    models: []\n"
                )
            },
        )
        assert r_yaml_bad.status_code == 400

        r_yaml_ok = client.put("/api/llm-router/yaml", json={"yaml_text": yaml_text})
        assert r_yaml_ok.status_code == 200

        # 6. Reset override back to default tracked config
        r_reset = client.post("/api/llm-router/reset")
        assert r_reset.status_code == 200
        assert not (data_dir / "config" / "llm_router.yaml").exists()
        assert r_reset.json()["pool_router"]["is_override"] is False

    # Ensure tracked repo config was never modified
    assert tracked_default.read_text(encoding="utf-8") == default_snapshot


def test_models_tab_provider_drilldown_ui_smoke(tmp_path: Path) -> None:
    import shutil
    from fastapi.testclient import TestClient
    from app.core.plugin_manager import PluginManager
    from app.core.service import ByteSlothService
    from app.main import create_app

    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins" / "core_hoodie", plugins_dir / "core_hoodie")
    cfg = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "data"),
        hub_registry_dir=str(tmp_path / "hub"),
    )
    pm = PluginManager(cfg)
    app = create_app(cfg, service=ByteSlothService(cfg, plugin_manager=pm), run_scheduler=False)

    with TestClient(app) as client:
        r_html = client.get("/")
        assert r_html.status_code == 200
        for marker in (
            "router-providers-grid",
            "btn-add-router-provider",
            "router-add-provider-panel",
            "router-provider-detail",
            "router-provider-presets",
            "router-provider-models-view",
            "router-provider-add-model-view",
            "router-provider-settings-view",
        ):
            assert marker in r_html.text

        r_js = client.get("/static/app.js")
        assert r_js.status_code == 200
        for marker in ("PROVIDER_PRESETS", "selectRouterProvider", "renderProviderDetail"):
            assert marker in r_js.text

        r_css = client.get("/static/style.css")
        assert r_css.status_code == 200
        assert ".provider-tiles-grid" in r_css.text


def test_gemini_adapter_single_retry_afc_disabled_and_balanced_thinking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import types as py_types
    from google.genai import types as genai_types
    from app.core.llm_router.adapters import GeminiAdapter

    recorded_clients: list[dict[str, Any]] = []
    recorded_calls: list[dict[str, Any]] = []
    call_state = {"fail_thinking_once": False}

    class _FakeModels:
        def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
            recorded_calls.append({"model": model, "contents": contents, "config": config})
            if call_state["fail_thinking_once"] and getattr(config, "thinking_config", None) is not None:
                call_state["fail_thinking_once"] = False
                raise RuntimeError("400 INVALID_ARGUMENT: thinking_config is not supported by this model")
            return py_types.SimpleNamespace(text='{"reply": "ok"}', parsed=None)

    class _FakeClient:
        def __init__(self, *, api_key: str, http_options: Any = None) -> None:
            recorded_clients.append({"api_key": api_key, "http_options": http_options})
            self.models = _FakeModels()

    fake_genai_mod = py_types.ModuleType("google.genai")
    fake_genai_mod.Client = _FakeClient
    fake_genai_mod.types = genai_types
    import google

    monkeypatch.setattr(google, "genai", fake_genai_mod, raising=False)
    monkeypatch.setitem(__import__("sys").modules, "google.genai", fake_genai_mod)

    pspec = ProviderSpec(type="gemini", api_key_env="GEMINI_API_KEY", timeout_sec=15.0)
    adapter = GeminiAdapter(pspec, env={"GEMINI_API_KEY": "test-key"})

    # 1. smart pool -> LOW thinking + >=1024 output token headroom + attempts=1 + AFC disabled + timeout ms
    smart_model = ModelSpec(provider="gemini_free", model_name="gemini-4-hydrogen")
    out1 = asyncio.run(
        adapter.generate(
            "hi",
            "sys",
            smart_model,
            max_output_tokens=380,
            timeout_sec=12.0,
            thinking_level="LOW",
            response_schema=_SimpleOutput.model_json_schema(),
        )
    )
    assert '"ok"' in out1
    assert recorded_clients[0]["http_options"].retry_options.attempts == 1
    cfg1 = recorded_calls[-1]["config"]
    assert cfg1.http_options.retry_options.attempts == 1
    assert cfg1.http_options.timeout == 12000
    assert cfg1.automatic_function_calling.disable is True
    assert cfg1.thinking_config.thinking_level == genai_types.ThinkingLevel.LOW
    assert cfg1.max_output_tokens == 2428

    # smart pool default max_output_tokens=900 must receive full LOW thinking headroom (+2048 -> 2948)
    asyncio.run(
        adapter.generate(
            "hi",
            "sys",
            smart_model,
            max_output_tokens=900,
            timeout_sec=12.0,
            thinking_level="LOW",
        )
    )
    assert recorded_calls[-1]["config"].max_output_tokens == 2948

    # 2. pulse pool -> MINIMAL thinking + >=512 output token headroom + timeout <10s clamps server deadline to 10000ms
    out2 = asyncio.run(
        adapter.generate(
            "hi",
            "sys",
            ModelSpec(provider="gemini_free", model_name="gemini-3.5-flash-lite"),
            max_output_tokens=260,
            timeout_sec=6.0,
            thinking_level="MINIMAL",
        )
    )
    assert '"ok"' in out2
    cfg2 = recorded_calls[-1]["config"]
    assert cfg2.http_options.timeout == 10000
    assert cfg2.thinking_config.thinking_level == genai_types.ThinkingLevel.MINIMAL
    assert cfg2.max_output_tokens == 772

    # 3. gemma-* skips thinking_config cleanly
    asyncio.run(
        adapter.generate(
            "hi",
            "sys",
            ModelSpec(provider="gemini_free", model_name="gemma-4-31b-it"),
            max_output_tokens=260,
            thinking_level="MINIMAL",
        )
    )
    cfg3 = recorded_calls[-1]["config"]
    assert getattr(cfg3, "thinking_config", None) is None

    # 4. Graceful retry + cache when a Gemini model rejects thinking_config with 400
    call_state["fail_thinking_once"] = True
    no_think_model = ModelSpec(provider="gemini_free", model_name="gemini-custom-no-think")
    out4 = asyncio.run(adapter.generate("hi", "sys", no_think_model, thinking_level="LOW"))
    assert '"ok"' in out4
    assert "gemini-custom-no-think" in adapter._unsupported_thinking_models
    assert getattr(recorded_calls[-2]["config"], "thinking_config", None) is not None
    assert getattr(recorded_calls[-1]["config"], "thinking_config", None) is None


def test_llm_router_pool_thinking_levels_and_wall_clock_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_calls: list[tuple[str, str | None]] = []

    class _ThinkingCaptureAdapter:
        def __init__(self, *, fail_smart: bool = False) -> None:
            self.fail_smart = fail_smart

        async def generate(
            self,
            prompt: str,
            system_prompt: str,
            model_config: ModelSpec,
            **kwargs: Any,
        ) -> str:
            seen_calls.append((model_config.model_name, kwargs.get("thinking_level")))
            if self.fail_smart and model_config.model_name.startswith("smart-"):
                raise RuntimeError("503 smart busy")
            return f"ok:{model_config.model_name}"

    cfg = LLMRouterConfig(
        providers={"p": ProviderSpec(type="custom", api_key_env="", base_url="http://localhost:11434")},
        models={
            "evo-m": ModelSpec(provider="p", model_name="evo-m"),
            "smart-1": ModelSpec(provider="p", model_name="smart-1"),
            "smart-2": ModelSpec(provider="p", model_name="smart-2"),
            "pulse-1": ModelSpec(provider="p", model_name="pulse-1"),
        },
        pools={
            "evolution": PoolSpec(models=["evo-m"], fallback_pool="smart"),
            "smart": PoolSpec(models=["smart-1", "smart-2"], fallback_pool="pulse"),
            "pulse": PoolSpec(models=["pulse-1"]),
        },
    )

    router_ok = LLMRouter(cfg, adapters={"custom": _ThinkingCaptureAdapter()})
    asyncio.run(router_ok.generate("hello", pool="smart"))
    asyncio.run(router_ok.generate("hello", pool="pulse"))
    asyncio.run(router_ok.generate("hello", pool="evolution"))
    assert seen_calls == [
        ("smart-1", "LOW"),
        ("pulse-1", "MINIMAL"),
        ("evo-m", "LOW"),
    ]

    # Fallback smart -> pulse switches thinking_level from LOW to MINIMAL automatically
    seen_calls.clear()
    router_fb = LLMRouter(cfg, adapters={"custom": _ThinkingCaptureAdapter(fail_smart=True)})
    resp_fb = asyncio.run(router_fb.generate("hello", pool="smart"))
    assert resp_fb.resolved_pool == "pulse"
    assert seen_calls == [
        ("smart-1", "LOW"),
        ("smart-2", "LOW"),
        ("pulse-1", "MINIMAL"),
    ]

    # Wall-clock total_timeout_sec stops failover loop once remaining budget < 1.5s
    import app.core.llm_router.router as router_mod

    fake_now = {"t": 0.0}

    class _SlowFailAdapter:
        async def generate(
            self,
            prompt: str,
            system_prompt: str,
            model_config: ModelSpec,
            **kwargs: Any,
        ) -> str:
            seen_calls.append((model_config.model_name, kwargs.get("thinking_level")))
            fake_now["t"] = 9.0  # Simulate 9s elapsed during first failed attempt
            raise RuntimeError("503 smart busy")

    monkeypatch.setattr(router_mod.time, "monotonic", lambda: fake_now["t"])
    router_deadline = LLMRouter(cfg, adapters={"custom": _SlowFailAdapter()})
    seen_calls.clear()
    with pytest.raises(RouterExhaustedError, match="wall-clock deadline reached"):
        asyncio.run(router_deadline.generate("hello", pool="smart", total_timeout_sec=10.0))
    assert seen_calls == [("smart-1", "LOW")]


def test_404_cooldown_thinking_level_payload_and_fetch_models_inheritance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.models import RouterFetchModelsRequest

    adapter = _ScriptedAdapter("mock")
    adapter.queue_error(
        "m-missing",
        RuntimeError("404 NOT_FOUND. models/m-missing is not found for API version v1beta."),
    )
    cfg = LLMRouterConfig(
        providers={"gemini_free": ProviderSpec(type="gemini", api_key_env="GEMINI_API_KEY")},
        models={
            "m-missing": ModelSpec(provider="gemini_free", model_name="m-missing"),
            "m-ok": ModelSpec(provider="gemini_free", model_name="m-ok"),
        },
        pools={
            "smart": PoolSpec(models=["m-missing", "m-ok"], fallback_pool="pulse"),
            "pulse": PoolSpec(models=["m-ok"]),
            "evolution": PoolSpec(models=["m-ok"]),
        },
    )
    clock = _MutableClock(datetime(2026, 12, 22, 18, 0, tzinfo=timezone.utc))
    router = LLMRouter(
        cfg,
        state_path=tmp_path / "state.json",
        adapters={"gemini_free": adapter},
        env={"GEMINI_API_KEY": "test-key"},
        clock=clock,
    )
    res = asyncio.run(router.generate("hello", pool="smart"))
    assert res.model_id == "m-ok"
    payload = router.get_status_payload()
    assert payload["models"]["m-missing"]["cooldown_remaining_sec"] >= 21500
    assert payload["pools"]["pulse"]["thinking_level"] == "MINIMAL"
    assert payload["pools"]["smart"]["thinking_level"] == "LOW"
    assert payload["pools"]["evolution"]["thinking_level"] == "LOW"

    # Fetching models with only provider_id="gemini_free" inherits provider_type="gemini"
    def fake_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/v1beta/models"):
            return httpx.Response(200, json={"models": [{"name": "models/gemini-3.7-flash"}]})
        return httpx.Response(404)

    mr = ModelRouter(
        Settings(display_backend="mock", gemini_api_key="test-key", data_dir=str(tmp_path / "data")),
        http_transport=httpx.MockTransport(fake_handler),
    )
    monkeypatch.setattr(mr, "_clone_pool_router_config", lambda: cfg)
    found = asyncio.run(
        mr.fetch_router_provider_models(RouterFetchModelsRequest(provider_id="gemini_free"))
    )
    assert "gemini-3.7-flash" in found


def test_agnostic_extra_body_retry_and_reasoning_budget_boost() -> None:
    from app.core.llm_router.adapters import OpenAICompatibleAdapter, ProviderError

    sent_payloads: list[dict[str, Any]] = []
    mode = {"case": "retry_400"}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        sent_payloads.append(body)
        if mode["case"] == "retry_400":
            if "reasoning" in body or "response_format" in body or "custom_flag" in body:
                return httpx.Response(400, json={"error": "unsupported extra param"})
            return httpx.Response(
                200,
                json={"choices": [{"finish_reason": "stop", "message": {"content": '{"ok": true}'}}]},
            )
        if mode["case"] == "boost_recovers":
            if body.get("max_tokens", 0) < 1024:
                return httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "finish_reason": "length",
                                "message": {"content": "", "reasoning": "thinking consumed budget"},
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={"choices": [{"finish_reason": "stop", "message": {"content": "A"}}]},
            )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {"content": "", "reasoning": "still thinking"},
                    }
                ]
            },
        )

    pspec = ProviderSpec(
        type="openai_compatible",
        base_url="https://any-provider.test/v1",
        api_key_env="ANY_PROVIDER_KEY",
        extra_body={"reasoning": {"effort": "low"}, "custom_flag": True},
    )
    mspec = ModelSpec(
        provider="any_provider",
        model_name="vendor/model-x",
        rpm=12,
        tpm=80000,
        rpd=20,
        extra_body={"reasoning": {"effort": "minimal"}},
    )
    adapter = OpenAICompatibleAdapter(
        pspec,
        env={"ANY_PROVIDER_KEY": "test-or-key"},
        http_transport=httpx.MockTransport(handler),
    )

    out = asyncio.run(
        adapter.generate(
            "Say hi",
            "System",
            mspec,
            response_schema={"type": "object"},
        )
    )
    assert out == '{"ok": true}'
    assert len(sent_payloads) == 2
    assert sent_payloads[0]["reasoning"] == {"effort": "minimal"}
    assert sent_payloads[0]["custom_flag"] is True
    assert sent_payloads[0]["response_format"] == {"type": "json_object"}
    assert "reasoning" not in sent_payloads[1]
    assert "custom_flag" not in sent_payloads[1]
    assert "response_format" not in sent_payloads[1]

    # Protocol-level reasoning budget boost recovers when max_tokens < 1024 hits length+reasoning
    sent_payloads.clear()
    mode["case"] = "boost_recovers"
    out_boost = asyncio.run(adapter.generate("Reply A", "Sys", mspec, max_output_tokens=200))
    assert out_boost == "A"
    assert len(sent_payloads) == 2
    assert sent_payloads[1]["max_tokens"] == 1024

    # Diagnostic ProviderError if still empty after max_tokens boost
    mode["case"] = "empty_always"
    with pytest.raises(ProviderError, match="finish_reason=length, reasoning_present=True"):
        asyncio.run(adapter.generate("Say hi", "System", mspec, max_output_tokens=2500))


def test_one_letter_smoke_verification_skips_used_hides_failed_and_api_routes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil
    from fastapi.testclient import TestClient
    from app.core.plugin_manager import PluginManager
    from app.core.service import ByteSlothService
    from app.main import create_app

    # 1. Unit tests for probe_model / verify_untested_models / probe_raw_model
    adapter = _ScriptedAdapter("probe")
    adapter.queue_error("bad-m", RuntimeError("model endpoint disabled"))
    adapter.queue_error("rate-m", RateLimitError("429 busy", kind="rpm", retry_after_sec=15.0))

    cfg = LLMRouterConfig(
        providers={"p1": ProviderSpec(type="openai_compatible", base_url="https://x.test/v1")},
        models={
            "used-m": ModelSpec(provider="p1", model_name="used-m"),
            "ok-m": ModelSpec(provider="p1", model_name="ok-m"),
            "bad-m": ModelSpec(provider="p1", model_name="bad-m"),
            "rate-m": ModelSpec(provider="p1", model_name="rate-m"),
        },
        pools={
            "smart": PoolSpec(models=["bad-m", "ok-m"], fallback_pool="pulse"),
            "pulse": PoolSpec(models=["used-m", "ok-m"]),
            "evolution": PoolSpec(models=["ok-m"]),
        },
    )
    clock = _MutableClock(datetime(2026, 12, 23, 18, 0, tzinfo=timezone.utc))
    state_path = tmp_path / "router_state.json"
    router = LLMRouter(cfg, state_path=state_path, adapters={"p1": adapter}, clock=clock)

    # Mark used-m as already used once in production -> must be skipped by force=False
    router.state.record_success(
        "used-m",
        estimated_tokens=50,
        now_utc=clock.now,
        policy=cfg.effective_reset_policy("p1"),
    )
    summary = asyncio.run(router.verify_untested_models(force=False))
    assert summary["skipped"] == 1
    assert summary["tested"] == 3
    assert "used-m" not in adapter.calls
    assert router.state.effective_verified_ok("used-m") is True
    assert router.state.effective_verified_ok("ok-m") is True
    assert router.state.effective_verified_ok("bad-m") is False
    # Transient 429 must NOT mark rate-m as permanently failed
    assert router.state.effective_verified_ok("rate-m") is None

    # Failed status persists across disk reload and is excluded from pool routing
    reloaded = LLMRouter(cfg, state_path=state_path, adapters={"p1": _ScriptedAdapter("p2")}, clock=clock)
    st_bad = reloaded.get_status_payload()["models"]["bad-m"]
    assert st_bad["status"] == "unverified_failed"
    assert st_bad["verified_ok"] is False
    res_smart = asyncio.run(reloaded.generate("hello", pool="smart"))
    assert res_smart.model_id == "ok-m"

    # probe_raw_model caches failures and skips repeated probe unless force=True
    probe_adapter = _ScriptedAdapter("raw")
    probe_adapter.queue_error("broken/free", RuntimeError("404 model not found"))
    raw_router = LLMRouter(
        LLMRouterConfig(
            providers={"p1": ProviderSpec(type="openai_compatible", base_url="https://x.test/v1")},
            models={},
            pools={"pulse": PoolSpec(models=[])},
        ),
        state_path=tmp_path / "raw_state.json",
        adapters={"p1": probe_adapter},
        clock=clock,
    )
    r_fail = asyncio.run(raw_router.probe_raw_model("p1", "broken/free"))
    assert r_fail["ok"] is False and r_fail["skipped"] is False
    r_cached = asyncio.run(raw_router.probe_raw_model("p1", "broken/free"))
    assert r_cached["skipped"] is True and r_cached["ok"] is False
    r_forced = asyncio.run(raw_router.probe_raw_model("p1", "broken/free", force=True))
    assert r_forced["skipped"] is False and r_forced["ok"] is True

    # 2. FastAPI endpoints + HTML UI contract
    monkeypatch.setenv("PROBE_API_KEY", "test-probe-secret")
    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins" / "core_hoodie", plugins_dir / "core_hoodie")

    def http_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            body = json.loads(request.content.decode("utf-8"))
            if body.get("model") == "fail/remote":
                return httpx.Response(404, json={"error": "not found"})
            return httpx.Response(
                200,
                json={"choices": [{"finish_reason": "stop", "message": {"content": "A"}}]},
            )
        return httpx.Response(404)

    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        plugins_dir=str(plugins_dir),
        data_dir=str(tmp_path / "app_data"),
        hub_registry_dir=str(PROJECT_ROOT / "hub_registry"),
        evolution_enabled=False,
    )
    pm = PluginManager(settings)
    svc = ByteSlothService(settings, plugin_manager=pm)
    svc.model_router._http_transport = httpx.MockTransport(http_handler)
    svc.model_router.reload_pool_router()

    app = create_app(settings, service=svc, run_scheduler=False)
    with TestClient(app) as client:
        html = client.get("/").text
        assert 'id="btn-provider-verify-models"' in html
        assert 'id="btn-probe-discovered"' in html
        assert 'id="rprov-extra-body"' in html
        assert 'id="chk-show-failed-discovered"' in html

        # Upsert generic provider with extra_body
        rp = client.put(
            "/api/llm-router/providers/custom_probe",
            json={
                "type": "openai_compatible",
                "base_url": "https://probe.test/v1",
                "api_key_env": "PROBE_API_KEY",
                "extra_body": {"reasoning": {"effort": "low"}},
            },
        )
        assert rp.status_code == 200
        assert rp.json()["pool_router"]["providers"]["custom_probe"]["extra_body"] == {
            "reasoning": {"effort": "low"}
        }

        # Add working + broken models with verify=True
        rm_ok = client.put(
            "/api/llm-router/models/ok-remote",
            json={
                "provider": "custom_probe",
                "model_name": "ok/remote",
                "pools": ["smart"],
                "verify": True,
            },
        )
        assert rm_ok.status_code == 200
        assert rm_ok.json()["verification"]["ok"] is True
        assert rm_ok.json()["pool_router"]["models"]["ok-remote"]["verified_ok"] is True

        rm_bad = client.put(
            "/api/llm-router/models/bad-remote",
            json={
                "provider": "custom_probe",
                "model_name": "fail/remote",
                "pools": ["smart"],
                "verify": True,
            },
        )
        assert rm_bad.status_code == 200
        assert rm_bad.json()["verification"]["ok"] is False
        assert rm_bad.json()["pool_router"]["models"]["bad-remote"]["status"] == "unverified_failed"

        # Discovered probe endpoint checks 1-letter responses & caches
        r_disc = client.post(
            "/api/llm-router/providers/custom_probe/probe-discovered",
            json={"models": ["ok/remote", "fail/remote", "new/remote"]},
        )
        assert r_disc.status_code == 200
        probes = r_disc.json()["discovered_probes"]
        assert probes["custom_probe::new/remote"]["ok"] is True
        assert probes["custom_probe::fail/remote"]["ok"] is False

        # Re-verify endpoint with force=true after model name changes to valid
        client.put(
            "/api/llm-router/models/bad-remote",
            json={
                "provider": "custom_probe",
                "model_name": "ok/remote",
                "pools": ["smart"],
            },
        )
        r_re = client.post("/api/llm-router/models/bad-remote/verify?force=true")
        assert r_re.status_code == 200
        assert r_re.json()["ok"] is True
        assert r_re.json()["pool_router"]["models"]["bad-remote"]["status"] == "ready"


def test_transient_probe_classification_gemini_max_tokens_boost_and_stale_error_clear(
    tmp_path: Path,
) -> None:
    from types import SimpleNamespace
    from app.core.llm_router import GeminiAdapter, is_transient_provider_error

    # 1. Transient error detector catches 503/ConnectError/TimeoutError, ignores 404
    assert is_transient_provider_error(RuntimeError("503 UNAVAILABLE high demand")) is True
    assert is_transient_provider_error(httpx.ConnectError("All connection attempts failed")) is True
    assert is_transient_provider_error(TimeoutError("timed out")) is True
    assert is_transient_provider_error(RuntimeError("404 NOT_FOUND model missing")) is False

    # 2. probe_model + probe_raw_model pass max_output_tokens=256 & keep verified_ok=None on transient errors
    seen_tokens: list[int] = []

    class _ProbeSpyAdapter:
        def __init__(self) -> None:
            self.fail_mode = "503"

        async def generate(
            self,
            prompt: str,
            system_prompt: str,
            model_config: ModelSpec,
            **kwargs: Any,
        ) -> str:
            seen_tokens.append(int(kwargs.get("max_output_tokens", 0)))
            if self.fail_mode == "503":
                raise RuntimeError("503 UNAVAILABLE temporary spike")
            if self.fail_mode == "connect":
                raise httpx.ConnectError("All connection attempts failed")
            return "A"

    spy = _ProbeSpyAdapter()
    cfg = LLMRouterConfig(
        providers={"p1": ProviderSpec(type="openai_compatible", base_url="https://x.test/v1")},
        models={"m1": ModelSpec(provider="p1", model_name="m1")},
        pools={"pulse": PoolSpec(models=["m1"])},
    )
    clock = _MutableClock(datetime(2026, 12, 23, 20, 0, tzinfo=timezone.utc))
    router = LLMRouter(cfg, state_path=tmp_path / "state.json", adapters={"p1": spy}, clock=clock)

    res_503 = asyncio.run(router.probe_model("m1"))
    assert res_503["transient"] is True and res_503["ok"] is False
    assert seen_tokens == [256]
    assert router.state.effective_verified_ok("m1") is None
    assert router.get_status_payload()["models"]["m1"]["status"] == "cooldown"

    spy.fail_mode = "connect"
    res_raw = asyncio.run(router.probe_raw_model("p1", "raw/free"))
    assert res_raw["transient"] is True
    assert router.state.get_discovered_probe("p1", "raw/free") is None

    # 3. Expiring cooldown automatically clears stale last_error (unless verification permanently failed)
    clock.advance(seconds=65)
    st_after = router.get_status_payload()["models"]["m1"]
    assert st_after["status"] == "ready"
    assert st_after["last_error"] is None

    # 4. GeminiAdapter retries once with boosted max_output_tokens on finish_reason=MAX_TOKENS empty text
    sent_max_tokens: list[int] = []

    class _FakeModels:
        def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
            sent_max_tokens.append(int(config.max_output_tokens))
            if int(config.max_output_tokens) < 2048:
                return SimpleNamespace(
                    text="",
                    parsed=None,
                    candidates=[SimpleNamespace(finish_reason="FinishReason.MAX_TOKENS")],
                )
            return SimpleNamespace(text="A", parsed=None, candidates=[])

    g_adapter = GeminiAdapter(
        ProviderSpec(type="gemini", api_key_env="GEMINI_API_KEY"),
        env={"GEMINI_API_KEY": "test-gem-key"},
    )
    g_adapter._clients["test-gem-key"] = SimpleNamespace(models=_FakeModels())
    g_mspec = ModelSpec(provider="gemini_free", model_name="gemini-4-hydrogen")
    out = asyncio.run(
        g_adapter.generate("Reply A", "Sys", g_mspec, max_output_tokens=256, timeout_sec=15.0)
    )
    assert out == "A"
    assert sent_max_tokens == [256, 2048]


def test_evolution_schema_cleanup_gemini_json_fallback_structured_failover_and_verify_unexhaust(
    tmp_path: Path,
) -> None:
    import types as py_types
    from app.core.evolution import EvolutionProposalOutput
    from app.core.llm_router import GeminiAdapter, compact_json_schema, is_complex_json_schema
    from app.models import BrainOutput

    # 1. _clean_schema preserves property named "default", compact_json_schema preserves "title", and complexity detector distinguishes simple vs complex
    raw_evo_schema = EvolutionProposalOutput.model_json_schema()
    cleaned = GeminiAdapter._clean_schema(raw_evo_schema)
    assert "default" in cleaned["$defs"]["AutoPatchCustomStat"]["properties"]
    assert "additionalProperties" not in str(cleaned)

    compacted_str = compact_json_schema(raw_evo_schema)
    compacted_obj = json.loads(compacted_str)
    assert "title" in compacted_obj["properties"]
    assert "default" in compacted_obj["$defs"]["AutoPatchCustomStat"]["properties"]
    assert "description" in compacted_obj["$defs"]["AutoPatchCustomStat"]["properties"]
    assert len(compacted_str) < 3500
    assert is_complex_json_schema(BrainOutput.model_json_schema()) is False
    assert is_complex_json_schema(raw_evo_schema) is True

    # 2a. GeminiAdapter proactively uses fast JSON mode + compact prompt schema for complex schemas (1 call, no grammar compile hang)
    gemini_complex_calls: list[dict[str, Any]] = []

    class _FakeComplexOkModels:
        def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
            gemini_complex_calls.append({"contents": contents, "config": config})
            return py_types.SimpleNamespace(text='{"reply": "fast"}', parsed=None, candidates=[])

    g_complex = GeminiAdapter(
        ProviderSpec(type="gemini", api_key_env="GEMINI_API_KEY", timeout_sec=15.0),
        env={"GEMINI_API_KEY": "test-gem-key"},
    )
    g_complex._clients["test-gem-key"] = py_types.SimpleNamespace(models=_FakeComplexOkModels())
    out_complex = asyncio.run(
        g_complex.generate(
            "Propose evolution",
            "System",
            ModelSpec(provider="gemini_free", model_name="gemini-3-flash-preview"),
            max_output_tokens=2400,
            timeout_sec=25.0,
            response_schema=raw_evo_schema,
        )
    )
    assert '"fast"' in out_complex
    assert len(gemini_complex_calls) == 1
    assert getattr(gemini_complex_calls[0]["config"], "response_mime_type", None) == "application/json"
    assert getattr(gemini_complex_calls[0]["config"], "response_json_schema", None) is None
    assert getattr(gemini_complex_calls[0]["config"], "response_schema", None) is None
    assert "IMPORTANT: Reply ONLY" in str(gemini_complex_calls[0]["contents"])

    # 2b. GeminiAdapter uses response_json_schema natively for simple schemas and falls back cleanly on 400 schema rejection
    gemini_calls: list[dict[str, Any]] = []

    class _FakeSchemaRejectModels:
        def __init__(self) -> None:
            self.calls = 0

        def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
            self.calls += 1
            gemini_calls.append({"contents": contents, "config": config})
            if getattr(config, "response_json_schema", None) is not None:
                raise RuntimeError(
                    "400 INVALID_ARGUMENT: * GenerateContentRequest.generation_config.response_json_schema: non-empty schema required"
                )
            return py_types.SimpleNamespace(text='{"reply": "recovered"}', parsed=None, candidates=[])

    g_adapter = GeminiAdapter(
        ProviderSpec(type="gemini", api_key_env="GEMINI_API_KEY", timeout_sec=15.0),
        env={"GEMINI_API_KEY": "test-gem-key"},
    )
    g_adapter._clients["test-gem-key"] = py_types.SimpleNamespace(models=_FakeSchemaRejectModels())
    out = asyncio.run(
        g_adapter.generate(
            "Reply simply",
            "System",
            ModelSpec(provider="gemini_free", model_name="gemini-3-flash-preview"),
            max_output_tokens=2000,
            timeout_sec=15.0,
            response_schema=_SimpleOutput.model_json_schema(),
        )
    )
    assert '"recovered"' in out
    assert len(gemini_calls) == 2
    assert getattr(gemini_calls[0]["config"], "response_json_schema", None) is not None
    assert getattr(gemini_calls[1]["config"], "response_json_schema", None) is None
    assert getattr(gemini_calls[1]["config"], "response_schema", None) is None
    assert getattr(gemini_calls[1]["config"], "response_mime_type", None) == "application/json"
    assert "IMPORTANT: Reply ONLY" in str(gemini_calls[1]["contents"])

    # 2c. GeminiAdapter adds LOW thinking headroom (2400 -> 4448) and retries truncated MAX_TOKENS JSON
    seen_gem_max_toks: list[int] = []

    class _FakeGemMaxToks2400Models:
        def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
            seen_gem_max_toks.append(int(config.max_output_tokens))
            if int(config.max_output_tokens) <= 4448:
                return py_types.SimpleNamespace(
                    text='{"reply": "trunc',
                    parsed=None,
                    candidates=[py_types.SimpleNamespace(finish_reason="FinishReason.MAX_TOKENS")],
                )
            return py_types.SimpleNamespace(text='{"reply": "boosted"}', parsed=None, candidates=[])

    g_boost = GeminiAdapter(
        ProviderSpec(type="gemini", api_key_env="GEMINI_API_KEY", timeout_sec=25.0),
        env={"GEMINI_API_KEY": "test-gem-key"},
    )
    g_boost._clients["test-gem-key"] = py_types.SimpleNamespace(models=_FakeGemMaxToks2400Models())
    out_gem_boost = asyncio.run(
        g_boost.generate(
            "Propose",
            "Sys",
            ModelSpec(provider="gemini_free", model_name="gemini-3-flash-preview"),
            max_output_tokens=2400,
            timeout_sec=25.0,
            thinking_level="LOW",
            response_schema=_SimpleOutput.model_json_schema(),
        )
    )
    assert '"boosted"' in out_gem_boost
    assert seen_gem_max_toks == [4448, 8192]

    # 3. generate_structured fails over when first model returns invalid/incomplete JSON & evolution raises timeout>=35s
    seen_timeouts: list[float] = []

    class _StructuredFailoverAdapter:
        async def generate(
            self,
            prompt: str,
            system_prompt: str,
            model_config: ModelSpec,
            **kwargs: Any,
        ) -> str:
            seen_timeouts.append(float(kwargs.get("timeout_sec", 0.0)))
            if model_config.model_name == "bad-json-model":
                return "not valid json at all"
            return '{"reply": "valid from second model"}'

    cfg = LLMRouterConfig(
        providers={
            "p_fast": ProviderSpec(
                type="openai_compatible", base_url="https://x.test/v1", timeout_sec=15.0
            )
        },
        models={
            "m_bad": ModelSpec(provider="p_fast", model_name="bad-json-model", default_cooldown_sec=45.0),
            "m_good": ModelSpec(provider="p_fast", model_name="good-json-model"),
        },
        pools={"evolution": PoolSpec(models=["m_bad", "m_good"])},
    )
    clock = _MutableClock(datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc))
    router = LLMRouter(
        cfg,
        state_path=tmp_path / "router_state.json",
        adapters={"p_fast": _StructuredFailoverAdapter()},
        clock=clock,
    )
    s_resp = asyncio.run(
        router.generate_structured(_SimpleOutput, pool="evolution", user_prompt="go")
    )
    assert s_resp.model_id == "m_good"
    assert s_resp.parsed.reply == "valid from second model"
    assert all(45.0 <= t <= 60.0 for t in seen_timeouts)
    assert router.get_status_payload()["models"]["m_bad"]["status"] == "cooldown"

    # 4. Forced passing probe clears stale exhausted_until_iso and restores status='ready'
    policy = cfg.effective_reset_policy("p_fast")
    router.state.mark_exhausted_until_reset(
        "m_good",
        error="RateLimitError: HTTP 429 TPD limit",
        now_utc=clock(),
        policy=policy,
    )
    assert router.get_status_payload()["models"]["m_good"]["status"] == "exhausted"

    class _VerifyOkAdapter:
        async def generate(self, prompt: str, system_prompt: str, model_config: ModelSpec, **kwargs: Any) -> str:
            return "A"

    router._adapters["p_fast"] = _VerifyOkAdapter()
    p_res = asyncio.run(router.probe_model("m_good", force=True))
    assert p_res["ok"] is True
    st_good = router.get_status_payload()["models"]["m_good"]
    assert st_good["status"] == "ready"
    assert st_good["exhausted_until_utc"] is None

    # 5. OpenAICompatibleAdapter boosts max_output_tokens=2400 -> 4096 when reasoning exhausts length
    from app.core.llm_router import OpenAICompatibleAdapter
    from app.core.brain import BehaviorLogStore
    from app.models import BehaviorSnapshot, BehaviorTransition, HistoryEntry

    seen_or_tokens: list[int] = []

    def or_boost_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_or_tokens.append(int(body.get("max_tokens", 0)))
        if int(body.get("max_tokens", 0)) < 4096:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {"finish_reason": "length", "message": {"content": "", "reasoning": "more"}}
                    ]
                },
            )
        return httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": '{"reply":"ok"}'}}]},
        )

    or_adapter = OpenAICompatibleAdapter(
        ProviderSpec(type="openai_compatible", base_url="https://or.test/v1", timeout_sec=25.0),
        http_transport=httpx.MockTransport(or_boost_handler),
    )
    out_2400 = asyncio.run(
        or_adapter.generate(
            "Propose",
            "Sys",
            ModelSpec(provider="openrouter", model_name="nvidia/nemotron-3.5-super-vl:free"),
            max_output_tokens=2400,
            timeout_sec=25.0,
        )
    )
    assert '"ok"' in out_2400
    assert seen_or_tokens == [2400, 4096]

    # 6. BehaviorLogStore.format_recent_for_llm emits compact JSON (no indent=2 whitespace)
    blog = BehaviorLogStore(tmp_path / "behavior.jsonl")
    blog.record(
        HistoryEntry(
            timestamp="2026-12-24T12:00:00+00:00",
            created_at="2026-12-24T12:00:00+00:00",
            trigger="tick",
            source="tick",
            transition=BehaviorTransition(
                to_state=BehaviorSnapshot(
                    plugin_id="core_hoodie",
                    emotion="idle",
                    caption="sipping coffee",
                )
            ),
            plugin_id="core_hoodie",
            emotion="idle",
            caption="sipping coffee",
            reason="x" * 160,
        )
    )
    formatted_log = blog.format_recent_for_llm(limit=5)
    assert "\n" not in formatted_log
    parsed_log = json.loads(formatted_log)
    assert len(parsed_log[0]["reason"]) == 120


def test_evolution_signal_compaction_and_total_prompt_budget_under_5200_tokens(
    tmp_path: Path,
) -> None:
    from unittest.mock import AsyncMock, MagicMock
    from app.core.brain import BehaviorLogStore
    from app.core.evolution import (
        EVOLUTION_SYSTEM_PROMPT,
        EvolutionEngine,
        EvolutionProposalOutput,
    )
    from app.core.llm_router import DEFAULT_POOL_BUDGETS, compact_json_schema
    from app.core.service import _compact_evolution_signal
    from app.core.soul import SoulEngine
    from app.models import BehaviorSnapshot, BehaviorTransition, HistoryEntry

    raw_sig = {
        "id": "chat_123",
        "timestamp": "2026-12-24T18:23:53+00:00",
        "source": "telegram",
        "user_message": "I am good, going to a pub with my wife",
        "reply": "Solid plan. Save me a seat if they have decent black coffee.",
        "feedback_signal": "User liked casual tone",
        "memory_note": "Prefers informal Stockholm pub banter",
        "sprite": "weather_outfits:rain_umbrella",
        "model": "groq-qwen3.8-27b",
        "provider_name": "groq (smart)",
        "state_before": {"huge": "x" * 1200},
        "state_after": {"huge": "y" * 400},
        "context_snapshot": {"huge": "z" * 400},
    }
    cleaned_sig = _compact_evolution_signal(raw_sig)
    for dropped_key in ("state_before", "state_after", "context_snapshot", "sprite", "model", "provider_name", "id"):
        assert dropped_key not in cleaned_sig
    assert cleaned_sig["user_message"] == raw_sig["user_message"]
    assert cleaned_sig["feedback_signal"] == raw_sig["feedback_signal"]
    assert len(json.dumps(cleaned_sig, separators=(",", ":"))) < 320

    # Verify LLM out-of-range auto_patch vital_mappings deltas are clamped to -15..+15
    clamped_out = EvolutionProposalOutput.model_validate(
        {
            "tier": "micro",
            "category": "vitals_evolution",
            "target_scope": "local",
            "title": "Tune caffeine delta",
            "inspired_by": ["coffee habit"],
            "observations": ["observed spike", "second obs"],
            "expected_impact": "Balanced caffeine delta.",
            "auto_patch": {
                "vital_mappings": {"fika_ritual": {"fika_brewing": {"caffeine_level": 25, "stress": -30}}},
                "custom_stats": [{"key": "grit", "label": "Grit", "default": 120, "decay_per_day": -25}],
            },
            "agy_prompt": "Clamp summary",
        }
    )
    assert clamped_out.auto_patch is not None
    assert clamped_out.auto_patch.vital_mappings["fika_ritual"]["fika_brewing"]["caffeine_level"] == 15
    assert clamped_out.auto_patch.vital_mappings["fika_ritual"]["fika_brewing"]["stress"] == -15
    assert clamped_out.auto_patch.custom_stats[0].default == 100
    assert clamped_out.auto_patch.custom_stats[0].decay_per_day == -20

    soul = SoulEngine(tmp_path / "soul", tz_name="Europe/Stockholm")
    for idx in range(24):
        soul.add_memory(f"Memory #{idx}: loves black filter coffee in Stockholm winter #{idx}", category="custom")

    blog = BehaviorLogStore(tmp_path / "behavior_log.jsonl")
    for idx in range(15):
        blog.record(
            HistoryEntry(
                timestamp=f"2026-12-24T12:{idx:02d}:00+00:00",
                created_at=f"2026-12-24T12:{idx:02d}:00+00:00",
                trigger="tick",
                source="tick",
                transition=BehaviorTransition(
                    to_state=BehaviorSnapshot(
                        plugin_id="core_hoodie",
                        emotion="idle",
                        caption=f"Caption {idx}",
                    )
                ),
                plugin_id="core_hoodie",
                emotion="idle",
                caption=f"Caption {idx}",
                reason="Routine check " + ("a" * 150),
            )
        )

    captured: dict[str, str] = {}

    async def fake_generate_structured(schema_cls: Any, **kwargs: Any) -> Any:
        from app.core.model_router import LLMCompletionResult

        captured["system_instruction"] = str(kwargs.get("system_instruction", ""))
        captured["user_prompt"] = str(kwargs.get("user_prompt", ""))
        return LLMCompletionResult(
            parsed=EvolutionProposalOutput(
                tier="code",
                category="new_behavior",
                target_scope="local",
                title="Budget Check",
                observations=["Prompt stays within Groq 6K budget."],
                expected_impact="Prevents pre-flight skip.",
                agy_prompt="No changes needed.",
            ),
            provider_id="pool:mock",
            provider_name="mock (evolution)",
            provider_type="openai_compatible",
            model="mock-evo",
            latency_ms=10,
        )

    fake_router = MagicMock()
    fake_router.has_enabled_providers.return_value = True
    fake_router.get_pool_budget.return_value = DEFAULT_POOL_BUDGETS["evolution"]
    fake_router.generate_structured = AsyncMock(side_effect=fake_generate_structured)

    settings = Settings(display_backend="mock", gemini_api_key="", data_dir=str(tmp_path / "data"))
    evo_engine = EvolutionEngine(
        settings=settings,
        behavior_log=blog,
        soul=soul,
        model_router=fake_router,
        signal_provider=lambda lim: [_compact_evolution_signal(raw_sig) for _ in range(lim)],
    )
    plugins = [
        {
            "id": f"plugin_{i}",
            "enabled": True,
            "priority": i,
            "sprites": {f"em_{j}": f"desc {j}" for j in range(6)},
        }
        for i in range(10)
    ]
    asyncio.run(
        evo_engine.generate_proposal(
            installed_plugins=plugins,
            now_local=datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc),
        )
    )

    schema_str = compact_json_schema(EvolutionProposalOutput.model_json_schema())
    total_chars = (
        len(captured["system_instruction"])
        + len(captured["user_prompt"])
        + len(schema_str)
    )
    est_tokens = (total_chars + 3) // 4
    assert est_tokens < 4200, f"Expected <4200 tokens for Groq 6K live headroom, got {est_tokens}"


def test_evolution_pool_defaults_to_priority_order_and_240s_deadline(tmp_path: Path) -> None:
    cfg = LLMRouterConfig(
        providers={"p": ProviderSpec(type="openai_compatible", base_url="https://x.test/v1")},
        models={
            "m_top": ModelSpec(provider="p", model_name="top-model", default_cooldown_sec=30.0),
            "m_second": ModelSpec(provider="p", model_name="second-model", default_cooldown_sec=30.0),
            "m_third": ModelSpec(provider="p", model_name="third-model", default_cooldown_sec=30.0),
        },
        pools={
            # strategy intentionally omitted (simulating an existing Pi YAML override)
            "evolution": PoolSpec(models=["m_top", "m_second", "m_third"]),
            "smart": PoolSpec(models=["m_top", "m_second"]),
            "pulse": PoolSpec(models=["m_top", "m_second"]),
        },
    )
    assert cfg.effective_pool_strategy("evolution") == "priority"
    assert cfg.effective_pool_strategy("smart") == "round_robin"
    assert cfg.effective_pool_strategy("pulse") == "round_robin"

    adapter = _ScriptedAdapter("mock")
    clock = _MutableClock(datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc))
    router = LLMRouter(
        cfg,
        state_path=tmp_path / "evo_prio_state.json",
        adapters={"p": adapter},
        clock=clock,
    )
    assert router.get_status_payload()["pools"]["evolution"]["strategy"] == "priority"

    # Repeated successes on `evolution` ALWAYS pick index 0 without advancing cursor
    r1 = asyncio.run(router.generate("run 1", pool="evolution"))
    r2 = asyncio.run(router.generate("run 2", pool="evolution"))
    r3 = asyncio.run(router.generate("run 3", pool="evolution"))
    assert [r1.model_id, r2.model_id, r3.model_id] == ["m_top", "m_top", "m_top"]
    assert router.state.get_pool_cursor("evolution") == 0

    # When index 0 fails temporarily, it fails over to index 1, then returns to index 0 after cooldown
    adapter.queue_error("top-model", RuntimeError("503 UNAVAILABLE"))
    r4 = asyncio.run(router.generate("run 4", pool="evolution"))
    assert r4.model_id == "m_second"
    clock.advance(seconds=31)
    r5 = asyncio.run(router.generate("run 5", pool="evolution"))
    assert r5.model_id == "m_top"

    # Verify default evolution wall-clock deadline is 240s (captured via remaining timeout headroom)
    seen_deadlines: list[float] = []

    class _RecordingTimeoutAdapter:
        async def generate(self, prompt, system_prompt, model_config, **kwargs):
            seen_deadlines.append(float(kwargs.get("timeout_sec", 0.0)))
            return "ok"

    evo_cfg = LLMRouterConfig(
        providers={"p": ProviderSpec(type="openai_compatible", base_url="https://x.test/v1", timeout_sec=15.0)},
        models={"m_top": ModelSpec(provider="p", model_name="top-model")},
        pools={"evolution": PoolSpec(models=["m_top"])},
    )
    evo_router = LLMRouter(evo_cfg, adapters={"p": _RecordingTimeoutAdapter()}, clock=clock)
    asyncio.run(evo_router.generate("check timeout", pool="evolution"))
    assert seen_deadlines and 45.0 <= seen_deadlines[0] <= 60.0

    # Confirm the 240s wall-clock deadline is actually higher than 150s by checking source via monkeypatch
    import inspect
    from app.core.llm_router import router as router_mod

    src = inspect.getsource(router_mod.LLMRouter._generate_impl)
    assert "eff_total_timeout = 240.0" in src


def test_model_reliability_telemetry_persistence_and_reset(tmp_path: Path) -> None:
    cfg = LLMRouterConfig(
        providers={"p": ProviderSpec(type="openai_compatible", base_url="https://x.test/v1")},
        models={
            "m_flaky": ModelSpec(provider="p", model_name="flaky-model", default_cooldown_sec=30.0),
            "m_backup": ModelSpec(provider="p", model_name="backup-model", default_cooldown_sec=30.0),
        },
        pools={"evolution": PoolSpec(models=["m_flaky", "m_backup"], strategy="priority")},
    )
    adapter = _ScriptedAdapter("mock")
    clock = _MutableClock(datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc))
    state_path = tmp_path / "rel_state.json"
    router = LLMRouter(cfg, state_path=state_path, adapters={"p": adapter}, clock=clock)

    # 1. Two successes
    asyncio.run(router.generate("ok 1", pool="evolution"))
    asyncio.run(router.generate("ok 2", pool="evolution"))

    # 2. Timeout failure
    adapter.queue_error("flaky-model", TimeoutError("timed out"))
    r_fb1 = asyncio.run(router.generate("fail timeout", pool="evolution"))
    assert r_fb1.model_id == "m_backup"
    clock.advance(seconds=31)

    # 3. Server error (503)
    adapter.queue_error("flaky-model", RuntimeError("503 UNAVAILABLE"))
    asyncio.run(router.generate("fail 503", pool="evolution"))
    clock.advance(seconds=31)

    # 4. Rate limit (429 RPM)
    adapter.queue_error("flaky-model", RateLimitError("429 rpm", kind="rpm", retry_after_sec=30.0))
    asyncio.run(router.generate("fail 429", pool="evolution"))
    clock.advance(seconds=31)

    # 5. Structured validation error (m_flaky returns non-JSON, m_backup returns valid JSON)
    class _BadJsonOnceAdapter:
        def __init__(self) -> None:
            self.returned_bad = False

        async def generate(self, prompt, system_prompt, model_config, **kwargs):
            if model_config.model_name == "flaky-model" and not self.returned_bad:
                self.returned_bad = True
                return "not json"
            return json.dumps({"reply": "ok"})

    router._adapters["p"] = _BadJsonOnceAdapter()
    asyncio.run(
        router.generate_structured(_SimpleOutput, pool="evolution", user_prompt="fail schema")
    )
    # After cooldown expires, last_error is cleared (existing contract) while reliability keeps full history!
    clock.advance(seconds=61)

    reloaded = LLMRouter(cfg, state_path=state_path, adapters={"p": adapter}, clock=clock)
    st = reloaded.get_status_payload()["models"]["m_flaky"]
    assert st["last_error"] is None
    rel = st["reliability"]
    assert rel["attempts"] == 6
    assert rel["successes"] == 2
    assert rel["failures"] == 4
    assert rel["consecutive_failures"] == 4
    assert rel["success_rate_pct"] == 33.3
    assert rel["recent_success_rate_pct"] == 33.3
    assert rel["failure_rate_pct"] == 66.7
    assert rel["tier"] == "bad"
    assert rel["avg_latency_ms"] is not None
    assert rel["failure_counts"] == {
        "timeout": 1,
        "server_error": 1,
        "rate_limit": 1,
        "validation": 1,
    }
    assert rel["last_failure_utc"] is not None
    assert rel["last_failure_error"] and "ValidationError" in rel["last_failure_error"]

    # Resetting reliability clears telemetry without wiping RPD counters
    reqs_before = st["requests_today"]
    reloaded.state.reset_reliability_stats("m_flaky")
    st_after = reloaded.get_status_payload()["models"]["m_flaky"]
    assert st_after["requests_today"] == reqs_before
    assert st_after["reliability"]["attempts"] == 0
    assert st_after["reliability"]["tier"] == "untested"
    assert st_after["reliability"]["failure_counts"] == {}


def test_pool_strategy_customization_and_reorder_api(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.core.service import ByteSlothService
    from app.main import create_app

    cfg_path = tmp_path / "llm_router.yaml"
    data_dir = tmp_path / "data"
    cfg_path.write_text(
        (PROJECT_ROOT / "config" / "llm_router.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
        llm_router_config=str(cfg_path),
        data_dir=str(data_dir),
        evolution_enabled=False,
    )
    svc = ByteSlothService(settings)
    app = create_app(settings, service=svc, run_scheduler=False)

    with TestClient(app) as client:
        r_init = client.get("/api/llm-router")
        assert r_init.status_code == 200
        evo_pool = r_init.json()["pools"]["evolution"]
        assert evo_pool["strategy"] == "priority"
        orig_models = list(evo_pool["models"])
        assert len(orig_models) >= 3

        # Toggle strategy to round_robin and back to priority
        r_rr = client.put(
            f"/api/llm-router/pools/evolution",
            json={
                "models": orig_models,
                "weights": {},
                "strategy": "round_robin",
                "fallback_pool": evo_pool["fallback_pool"],
                "description": evo_pool["description"],
            },
        )
        assert r_rr.status_code == 200
        assert r_rr.json()["pool_router"]["pools"]["evolution"]["strategy"] == "round_robin"

        r_prio = client.put(
            "/api/llm-router/pools/evolution",
            json={
                "models": orig_models,
                "weights": {},
                "strategy": "priority",
                "fallback_pool": evo_pool["fallback_pool"],
                "description": evo_pool["description"],
            },
        )
        assert r_prio.status_code == 200
        assert r_prio.json()["pool_router"]["pools"]["evolution"]["strategy"] == "priority"

        # Mark last model failed/hidden, advance cursor, then reorder only visible models
        hidden_mid = orig_models[-1]
        visible_models = orig_models[:-1]
        svc.model_router.pool_router.state.record_verification(
            hidden_mid, ok=False, error="404 not found", now_utc=datetime.now(timezone.utc)
        )
        svc.model_router.pool_router.state.set_pool_cursor("evolution", 2)

        swapped_visible = [visible_models[2], visible_models[0], *visible_models[1:2], *visible_models[3:]]
        r_re = client.post(
            "/api/llm-router/pools/evolution/reorder",
            json={"models": swapped_visible},
        )
        assert r_re.status_code == 200
        updated_evo = r_re.json()["pool_router"]["pools"]["evolution"]
        assert updated_evo["models"][0] == visible_models[2]
        # Hidden failed model must be preserved at the end rather than dropped!
        assert updated_evo["models"][-1] == hidden_mid
        assert len(updated_evo["models"]) == len(orig_models)
        assert updated_evo["cursor"] == 0

        # Reliability stats reset endpoint works cleanly
        r_reset = client.post("/api/llm-router/stats/reset")
        assert r_reset.status_code == 200
        assert r_reset.json()["ok"] is True

        # UI smoke check
        html = client.get("/").text
        js = client.get("/static/app.js").text
        css = client.get("/static/style.css").text
        assert 'id="rp-strategy"' in html
        assert 'id="btn-reset-llm-stats"' in html
        assert 'id="llm-reliability-legend"' in html
        assert "/reorder" in js
        assert "/api/llm-router/stats/reset" in js
        assert 'draggable="true"' in js
        assert "chip-rel-" in js
        assert "rel-dot-" in js
        assert ".chip-rel-excellent" in css
        assert ".chip-rel-good" in css
        assert ".chip-rel-fair" in css
        assert ".chip-rel-poor" in css
        assert ".chip-rel-bad" in css
        assert ".chip-rel-critical" in css


def test_probe_model_updates_unified_reliability_calls_and_token_stats(tmp_path: Path) -> None:
    cfg = LLMRouterConfig(
        providers={"p": ProviderSpec(type="openai_compatible", base_url="https://x.test/v1")},
        models={
            "m_ok": ModelSpec(provider="p", model_name="ok-model", default_cooldown_sec=30.0),
            "m_perm": ModelSpec(provider="p", model_name="perm-model", default_cooldown_sec=30.0),
            "m_rl": ModelSpec(provider="p", model_name="rl-model", default_cooldown_sec=30.0),
        },
        pools={"evolution": PoolSpec(models=["m_ok", "m_perm", "m_rl"], strategy="priority")},
    )
    adapter = _ScriptedAdapter("probe")
    adapter.queue_error("perm-model", RuntimeError("404 model not found"))
    adapter.queue_error("rl-model", RateLimitError("429 RPM", kind="rpm", retry_after_sec=30.0))
    clock = _MutableClock(datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc))
    router = LLMRouter(cfg, state_path=tmp_path / "unified_stats.json", adapters={"p": adapter}, clock=clock)

    # 1. Passing smoke test updates calls, tokens, reliability, latency, and tier
    res_ok = asyncio.run(router.probe_model("m_ok", force=True))
    assert res_ok["ok"] is True
    st_ok = router.get_status_payload()["models"]["m_ok"]
    assert st_ok["requests_today"] == 1
    assert st_ok["tokens_today"] > 0
    assert st_ok["reliability"]["attempts"] == 1
    assert st_ok["reliability"]["successes"] == 1
    assert st_ok["reliability"]["total_tokens_est"] == st_ok["tokens_today"]
    assert st_ok["reliability"]["avg_latency_ms"] is not None
    assert st_ok["reliability"]["tier"] == "excellent"

    # 2. Permanent failing smoke test counts as failure in reliability
    res_perm = asyncio.run(router.probe_model("m_perm", force=True))
    assert res_perm["ok"] is False and res_perm["transient"] is False
    st_perm = router.get_status_payload()["models"]["m_perm"]
    assert st_perm["reliability"]["attempts"] == 1
    assert st_perm["reliability"]["failures"] == 1
    assert st_perm["reliability"]["tier"] == "critical"

    # Verify all 7 spectrum tiers map cleanly
    pol = cfg.effective_reset_policy("p")
    tier_cases = [
        ("m_t_untested", [], "untested"),
        ("m_t_excellent", [1] * 20, "excellent"),
        ("m_t_good", [1] * 17 + [0] * 3, "good"),
        ("m_t_fair", [1] * 14 + [0] * 6, "fair"),
        ("m_t_poor", [1] * 10 + [0] * 10, "poor"),
        ("m_t_bad", [1] * 4 + [0] * 16, "bad"),
        ("m_t_critical", [0] * 5, "critical"),
    ]
    for tid, outcomes, expected_tier in tier_cases:
        st_case = router.state._model_state(tid)
        st_case.recent_outcomes = outcomes
        st_case.total_successes = sum(outcomes)
        st_case.total_failures = len(outcomes) - sum(outcomes)
        got = router.state.get_model_status(tid, rpd_limit=None, now_utc=clock.now, policy=pol)
        assert got["reliability"]["tier"] == expected_tier, f"{tid}: {got['reliability']['tier']} != {expected_tier}"

    # 3. Transient rate-limit smoke test counts as rate_limit failure in reliability
    res_rl = asyncio.run(router.probe_model("m_rl", force=True))
    assert res_rl["ok"] is False and res_rl["transient"] is True
    st_rl = router.get_status_payload()["models"]["m_rl"]
    assert st_rl["reliability"]["failures"] == 1
    assert st_rl["reliability"]["failure_counts"] == {"rate_limit": 1}

    # 4. Daily window reset clears requests_today & tokens_today while total_tokens_est persists
    saved_total_tok = st_ok["reliability"]["total_tokens_est"]
    clock.advance(days=2)
    st_next_day = router.get_status_payload()["models"]["m_ok"]
    assert st_next_day["requests_today"] == 0
    assert st_next_day["tokens_today"] == 0
    assert st_next_day["reliability"]["total_tokens_est"] == saved_total_tok

    # 5. New call + reset_reliability_stats clears total_tokens_est while keeping tokens_today
    asyncio.run(router.probe_model("m_ok", force=True))
    st_before_reset = router.get_status_payload()["models"]["m_ok"]
    assert st_before_reset["tokens_today"] > 0
    router.state.reset_reliability_stats("m_ok")
    st_after_reset = router.get_status_payload()["models"]["m_ok"]
    assert st_after_reset["tokens_today"] == st_before_reset["tokens_today"]
    assert st_after_reset["reliability"]["total_tokens_est"] == 0
    assert st_after_reset["reliability"]["attempts"] == 0


def test_model_intelligence_brain_estimation_and_manual_override(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.core.llm_router.config import estimate_model_intelligence
    from app.core.service import ByteSlothService
    from app.main import create_app

    # 1. Pure-Python auto-estimator checks across param-size (ignoring MoE a*b) and family names
    cases = [
        ("gemini-4-hydrogen", 5.0),
        ("gemini-helium", 5.0),
        ("nvidia/nemotron-3-ultra-550b-a55b:free", 5.0),
        ("gemini-3-flash-preview", 4.5),
        ("openai/gpt-oss-120b", 4.5),
        ("gemma-4-26b-a4b-it", 3.5),
        ("qwen/qwen3.8-27b", 3.5),
        ("openai/gpt-oss-20b", 3.0),
        ("gemini-3.5-flash-lite", 2.5),
        ("liquid/lfm-3-1.7b:free", 1.5),
        ("smollm-360m", 0.5),
    ]
    for model_name, expected_score in cases:
        score, label = estimate_model_intelligence(model_name)
        assert score == expected_score, f"{model_name}: expected {expected_score}, got {score} ({label})"
        assert label

    # 2. Manual intelligence override rounds to nearest 0.5 step and persists via ModelSpec
    ms = ModelSpec(provider="p", model_name="smollm-360m", intelligence=4.3)
    assert ms.intelligence == 4.5
    assert ms.effective_intelligence("m_custom") == (4.5, True, "Custom")

    # 3. API integration: GET /api/llm-router, PUT /api/llm-router/models/{mid}, fetch-models intelligence_map
    cfg_path = tmp_path / "llm_router.yaml"
    cfg_path.write_text(
        (PROJECT_ROOT / "config" / "llm_router.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    settings = Settings(
        display_backend="mock",
        gemini_api_key="",
        llm_base_url="",
        llm_model="",
        llm_router_config=str(cfg_path),
        data_dir=str(tmp_path / "data"),
        evolution_enabled=False,
    )
    svc = ByteSlothService(settings)
    app = create_app(settings, service=svc, run_scheduler=False)

    with TestClient(app) as client:
        st_init = client.get("/api/llm-router").json()
        m_lite = st_init["models"]["gemini-3.5-flash-lite"]
        assert m_lite["intelligence"] == 2.5
        assert m_lite["intelligence_source"] == "auto"
        assert m_lite["intelligence_override"] is None

        # Set manual override to 4.0 brains
        r_upd = client.put(
            "/api/llm-router/models/gemini-3.5-flash-lite",
            json={
                "provider": m_lite["provider"],
                "model_name": m_lite["model_name"],
                "rpm": m_lite["limits"]["rpm"],
                "tpm": m_lite["limits"]["tpm"],
                "rpd": m_lite["limits"]["rpd"],
                "supports_vision": m_lite["supports_vision"],
                "default_cooldown_sec": m_lite["default_cooldown_sec"],
                "enabled": True,
                "intelligence": 4.0,
            },
        )
        assert r_upd.status_code == 200
        m_after = r_upd.json()["pool_router"]["models"]["gemini-3.5-flash-lite"]
        assert m_after["intelligence"] == 4.0
        assert m_after["intelligence_override"] == 4.0
        assert m_after["intelligence_source"] == "manual"
        assert m_after["intelligence_label"] == "Custom"

        # fetch-models includes intelligence_map from Python estimator
        async def _fake_fetch(req):
            return ["gemini-4-hydrogen", "gemma-4-26b-a4b-it"]

        svc.model_router.fetch_router_provider_models = _fake_fetch
        r_fetch = client.post(
            "/api/llm-router/providers/fetch-models",
            json={"provider_type": "gemini", "provider_id": "gemini_free"},
        )
        assert r_fetch.status_code == 200
        imap = r_fetch.json()["intelligence_map"]
        assert imap["gemini-4-hydrogen"]["score"] == 5.0
        assert imap["gemma-4-26b-a4b-it"]["score"] == 3.5

        # UI smoke checks
        js = client.get("/static/app.js").text
        css = client.get("/static/style.css").text
        assert "renderBrainMeter" in js
        assert "im-intelligence" in js
        assert "brain-half-clip" in css
        assert "pool-chip-menu-btn" in js
        assert 'data-action="test"' in js
        assert 'data-action="reset-stats"' in js
        assert 'data-action="remove"' in js
        assert ".pool-chip-menu" in css


def test_provider_usage_capture_across_gemini_openai_anthropic_and_retries(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from app.core.llm_router import GeminiAdapter, OpenAICompatibleAdapter, TokenUsage

    # 1. Gemini adapter: usage_metadata incl. thoughts_token_count + MAX_TOKENS boost retry
    g_spec = ProviderSpec(type="gemini", api_key_env="TEST_GEM_KEY", timeout_sec=15.0)
    g_model = ModelSpec(provider="g", model_name="gemini-3.5-flash-lite", rpd=500)
    g_adapter = GeminiAdapter(g_spec, env={"TEST_GEM_KEY": "fake-key"})
    g_responses = [
        SimpleNamespace(
            text="",
            parsed=None,
            candidates=[SimpleNamespace(finish_reason="MAX_TOKENS")],
            usage_metadata=SimpleNamespace(
                prompt_token_count=100,
                candidates_token_count=0,
                thoughts_token_count=200,
                total_token_count=300,
            ),
        ),
        SimpleNamespace(
            text='{"reply":"ok"}',
            parsed=None,
            candidates=[SimpleNamespace(finish_reason="STOP")],
            usage_metadata=SimpleNamespace(
                prompt_token_count=100,
                candidates_token_count=12,
                thoughts_token_count=40,
                total_token_count=152,
            ),
        ),
    ]

    class _FakeGenAIModels:
        def generate_content(self, **kwargs: Any) -> Any:
            return g_responses.pop(0)

    g_adapter._clients["fake-key"] = SimpleNamespace(models=_FakeGenAIModels())

    # 2. OpenAI-compatible adapter: reasoning_tokens (no double-count) + finish_reason="length" boost retry
    o_calls: list[dict[str, Any]] = []

    def _o_handler(request: httpx.Request) -> httpx.Response:
        o_calls.append(json.loads(request.content.decode("utf-8")))
        if len(o_calls) == 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"content": "", "reasoning": "thinking..."},
                            "finish_reason": "length",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 50,
                        "completion_tokens": 80,
                        "completion_tokens_details": {"reasoning_tokens": 60},
                        "total_tokens": 130,
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"reply":"done"}'}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 50,
                    "completion_tokens": 30,
                    "completion_tokens_details": {"reasoning_tokens": 15},
                    "total_tokens": 80,
                },
            },
        )

    o_spec = ProviderSpec(
        type="openai_compatible", base_url="https://o.test/v1", api_key_env="", timeout_sec=15.0
    )
    o_model = ModelSpec(provider="o", model_name="reasoning-model", rpd=100)
    o_adapter = OpenAICompatibleAdapter(o_spec, http_transport=httpx.MockTransport(_o_handler))

    # 3. Anthropic-compatible adapter: input + cache + output tokens
    def _a_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": '{"reply":"anth"}'}],
                "usage": {
                    "input_tokens": 40,
                    "cache_creation_input_tokens": 10,
                    "cache_read_input_tokens": 5,
                    "output_tokens": 25,
                },
            },
        )

    a_spec = ProviderSpec(
        type="anthropic_compatible", base_url="https://a.test/v1", api_key_env="", timeout_sec=15.0
    )
    a_model = ModelSpec(provider="a", model_name="claude-test", rpd=100)
    a_adapter = AnthropicCompatibleAdapter(a_spec, http_transport=httpx.MockTransport(_a_handler))

    # 4. Fallback adapter returning plain text with no usage
    est_adapter = _ScriptedAdapter("est")

    cfg = LLMRouterConfig(
        providers={"g": g_spec, "o": o_spec, "a": a_spec, "e": o_spec},
        models={
            "m_gem": g_model,
            "m_oai": o_model,
            "m_ant": a_model,
            "m_est": ModelSpec(provider="e", model_name="est-model", rpd=100),
        },
        pools={
            "p_gem": PoolSpec(models=["m_gem"], strategy="priority"),
            "p_oai": PoolSpec(models=["m_oai"], strategy="priority"),
            "p_ant": PoolSpec(models=["m_ant"], strategy="priority"),
            "p_est": PoolSpec(models=["m_est"], strategy="priority"),
        },
    )
    clock = _MutableClock(datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc))
    router = LLMRouter(
        cfg,
        state_path=tmp_path / "usage_adapters.json",
        adapters={"g": g_adapter, "o": o_adapter, "a": a_adapter, "e": est_adapter},
        clock=clock,
    )

    r_gem = asyncio.run(
        router.generate_structured(_SimpleOutput, pool="p_gem", user_prompt="test gem")
    )
    assert r_gem.usage == {
        "input_tokens": 200,
        "output_tokens": 12,
        "thought_tokens": 240,
        "total_tokens": 452,
        "upstream_requests": 2,
        "source": "provider",
    }
    st_gem = router.get_status_payload()["models"]["m_gem"]
    assert st_gem["requests_today"] == 2
    assert st_gem["remaining_rpd"] == 498
    assert st_gem["tokens_today"] == 452
    assert st_gem["input_tokens_today"] == 200
    assert st_gem["output_tokens_today"] == 12
    assert st_gem["thought_tokens_today"] == 240
    assert st_gem["requests_last_min"] == 2
    assert st_gem["tokens_last_min"] == 452
    assert st_gem["reliability"]["provider_reported_calls"] == 1
    assert st_gem["reliability"]["usage_source"] == "provider"

    r_oai = asyncio.run(
        router.generate_structured(_SimpleOutput, pool="p_oai", user_prompt="test oai")
    )
    assert r_oai.usage == {
        "input_tokens": 100,
        "output_tokens": 110,
        "thought_tokens": 75,
        "total_tokens": 210,
        "upstream_requests": 2,
        "source": "provider",
    }
    st_oai = router.get_status_payload()["models"]["m_oai"]
    assert st_oai["requests_today"] == 2
    assert st_oai["tokens_today"] == 210
    assert st_oai["thought_tokens_today"] == 75
    assert st_oai["requests_last_min"] == 2
    assert st_oai["tokens_last_min"] == 210

    r_ant = asyncio.run(
        router.generate_structured(_SimpleOutput, pool="p_ant", user_prompt="test ant")
    )
    assert r_ant.usage == {
        "input_tokens": 55,
        "output_tokens": 25,
        "thought_tokens": 0,
        "total_tokens": 80,
        "upstream_requests": 1,
        "source": "provider",
    }
    st_ant = router.get_status_payload()["models"]["m_ant"]
    assert st_ant["requests_today"] == 1
    assert st_ant["tokens_today"] == 80
    assert st_ant["input_tokens_today"] == 55

    r_est = asyncio.run(
        router.generate_structured(_SimpleOutput, pool="p_est", user_prompt="test est")
    )
    assert r_est.usage is not None
    assert r_est.usage["source"] == "estimated"
    assert r_est.usage["upstream_requests"] == 1
    st_est = router.get_status_payload()["models"]["m_est"]
    assert st_est["reliability"]["estimated_calls"] == 1
    assert st_est["reliability"]["usage_source"] == "estimated"

    # Sanity check TokenUsage dataclass helper directly
    tu = TokenUsage(input_tokens=1, output_tokens=2, thought_tokens=3, total_tokens=6, upstream_requests=1, source="provider")
    assert tu.to_dict()["total_tokens"] == 6


def test_failed_billed_requests_update_usage_while_unbilled_errors_do_not(tmp_path: Path) -> None:
    class _UsageMockAdapter:
        def __init__(self) -> None:
            self.actions: list[Any] = []

        def queue(self, action: Any) -> None:
            self.actions.append(action)

        async def generate(self, prompt: str, system_prompt: str, model_config: ModelSpec, **kwargs: Any) -> str:
            usage_out = kwargs.get("usage_out")
            action = self.actions.pop(0)
            if isinstance(action, Exception):
                raise action
            mode, text, in_t, out_t, th_t, tot_t = action
            if usage_out is not None:
                usage_out.upstream_requests += 1
                usage_out.input_tokens += in_t
                usage_out.output_tokens += out_t
                usage_out.thought_tokens += th_t
                usage_out.total_tokens += tot_t
                usage_out.source = "provider"
            if mode == "raise_after_200":
                raise RuntimeError(text)
            return text

    cfg = LLMRouterConfig(
        providers={"p": ProviderSpec(type="openai_compatible", base_url="https://x.test/v1")},
        models={
            "m_val": ModelSpec(provider="p", model_name="val-model", rpd=20, default_cooldown_sec=30.0),
            "m_backup": ModelSpec(provider="p", model_name="backup-model", rpd=20),
            "m_empty": ModelSpec(provider="p", model_name="empty-model", rpd=20),
            "m_err": ModelSpec(provider="p", model_name="err-model", rpd=20, default_cooldown_sec=30.0),
        },
        pools={
            "evo": PoolSpec(models=["m_val", "m_backup"], strategy="priority"),
        },
    )
    adapter = _UsageMockAdapter()
    clock = _MutableClock(datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc))
    router = LLMRouter(cfg, state_path=tmp_path / "billed_fail.json", adapters={"p": adapter}, clock=clock)

    # 1. ValidationError after HTTP 200 counts usage + validation failure
    adapter.queue(("return", "not valid json", 80, 20, 10, 110))
    adapter.queue(("return", '{"reply":"ok"}', 80, 5, 0, 85))
    res = asyncio.run(router.generate_structured(_SimpleOutput, pool="evo", user_prompt="hi"))
    assert res.model_id == "m_backup"
    st_val = router.get_status_payload()["models"]["m_val"]
    assert st_val["requests_today"] == 1
    assert st_val["remaining_rpd"] == 19
    assert st_val["tokens_today"] == 110
    assert st_val["input_tokens_today"] == 80
    assert st_val["output_tokens_today"] == 20
    assert st_val["thought_tokens_today"] == 10
    assert st_val["reliability"]["total_tokens_est"] == 110
    assert st_val["reliability"]["failures"] == 1
    assert st_val["reliability"]["failure_counts"] == {"validation": 1}
    assert st_val["requests_last_min"] == 1
    assert st_val["tokens_last_min"] == 110

    # 2. Empty-text HTTP 200 in probe_model counts usage (incl. thought tokens) + marks failed
    adapter.queue(("return", "", 15, 0, 120, 135))
    p_empty = asyncio.run(router.probe_model("m_empty", force=True))
    assert p_empty["ok"] is False and p_empty["transient"] is False
    assert p_empty["usage"]["total_tokens"] == 135
    assert p_empty["usage"]["thought_tokens"] == 120
    st_empty = router.get_status_payload()["models"]["m_empty"]
    assert st_empty["requests_today"] == 1
    assert st_empty["tokens_today"] == 135
    assert st_empty["thought_tokens_today"] == 120
    assert st_empty["verified_ok"] is False
    assert st_empty["reliability"]["failures"] == 1

    # 3. Unbilled errors (429, 503, Timeout) do NOT increment requests_today or tokens_today
    for exc in (
        RateLimitError("429 RPM", kind="rpm", retry_after_sec=30.0),
        RuntimeError("503 UNAVAILABLE"),
        TimeoutError("timed out"),
    ):
        adapter.queue(exc)
        pr = asyncio.run(router.probe_model("m_err", force=True))
        assert pr["ok"] is False and pr["transient"] is True
        assert "usage" not in pr
        clock.advance(seconds=31)
    st_err = router.get_status_payload()["models"]["m_err"]
    assert st_err["requests_today"] == 0
    assert st_err["tokens_today"] == 0
    assert st_err["reliability"]["failures"] == 3
    assert st_err["reliability"]["total_tokens_est"] == 0

    # 4. Midnight rollover clears daily token counters while keeping total_tokens_est
    clock.advance(days=2)
    st_next = router.get_status_payload()["models"]["m_val"]
    assert st_next["requests_today"] == 0
    assert st_next["tokens_today"] == 0
    assert st_next["input_tokens_today"] == 0
    assert st_next["output_tokens_today"] == 0
    assert st_next["thought_tokens_today"] == 0
    assert st_next["reliability"]["total_tokens_est"] == 110

    # 5. New call + reset_reliability_stats clears total_tokens_est & last_usage while preserving today
    adapter.queue(("return", '{"reply":"ok"}', 20, 5, 0, 25))
    asyncio.run(router.probe_model("m_val", force=True))
    st_before = router.get_status_payload()["models"]["m_val"]
    assert st_before["tokens_today"] == 25
    assert st_before["last_usage"] is not None
    router.state.reset_reliability_stats("m_val")
    st_after = router.get_status_payload()["models"]["m_val"]
    assert st_after["tokens_today"] == 25
    assert st_after["input_tokens_today"] == 20
    assert st_after["output_tokens_today"] == 5
    assert st_after["reliability"]["total_tokens_est"] == 0
    assert st_after["last_usage"] is None
    assert st_after["reliability"]["provider_reported_calls"] == 0
    assert st_after["reliability"]["estimated_calls"] == 0


def test_probe_model_api_returns_exact_usage_and_updates_status(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings = Settings(
        data_dir=str(tmp_path / "data"),
        display_backend="mock",
        llm_router_config=str(PROJECT_ROOT / "config" / "llm_router.yaml"),
    )
    app = create_app(settings=settings, run_scheduler=False)

    class _ExactProbeAdapter:
        async def generate(self, prompt: str, system_prompt: str, model_config: ModelSpec, **kwargs: Any) -> str:
            usage_out = kwargs.get("usage_out")
            if usage_out is not None:
                usage_out.upstream_requests += 1
                usage_out.input_tokens += 14
                usage_out.output_tokens += 2
                usage_out.thought_tokens += 7
                usage_out.total_tokens += 23
                usage_out.source = "provider"
            return "A"

    with TestClient(app) as client:
        svc = app.state.service
        pool_router = svc.model_router.pool_router
        assert pool_router is not None
        pool_router._adapters["gemini_free"] = _ExactProbeAdapter()
        pool_router._provider_has_credentials = lambda pid: pid == "gemini_free"

        before = client.get("/api/llm-router").json()["models"]["gemini-3.5-flash-lite"]
        assert before["requests_today"] == 0
        assert before["tokens_today"] == 0

        resp = client.post("/api/llm-router/models/gemini-3.5-flash-lite/verify?force=true")
        assert resp.status_code == 200
        res = resp.json()["result"]
        assert res["ok"] is True
        assert res["sample"] == "A"
        assert res["usage"] == {
            "input_tokens": 14,
            "output_tokens": 2,
            "thought_tokens": 7,
            "total_tokens": 23,
            "upstream_requests": 1,
            "source": "provider",
        }
        assert res["requests_today"] == 1
        assert res["remaining_rpd"] == before["rpd_limit"] - 1
        assert res["tokens_today"] == 23
        assert res["total_tokens_est"] == 23

        after = client.get("/api/llm-router").json()["models"]["gemini-3.5-flash-lite"]
        assert after["requests_today"] == 1
        assert after["remaining_rpd"] == before["rpd_limit"] - 1
        assert after["tokens_today"] == 23
        assert after["input_tokens_today"] == 14
        assert after["output_tokens_today"] == 2
        assert after["thought_tokens_today"] == 7
        assert after["last_usage"] == {
            "input_tokens": 14,
            "output_tokens": 2,
            "thought_tokens": 7,
            "total_tokens": 23,
            "source": "provider",
        }
        assert after["reliability"]["total_tokens_est"] == 23
        assert after["reliability"]["provider_reported_calls"] == 1
        assert after["reliability"]["usage_source"] == "provider"


def test_pool_last_success_tracking_fallback_persistence_and_ui(tmp_path: Path) -> None:
    cfg = LLMRouterConfig(
        providers={"p": ProviderSpec(type="openai_compatible", base_url="https://x.test/v1")},
        models={
            "m_evo": ModelSpec(provider="p", model_name="evo-model", default_cooldown_sec=30.0),
            "m_smart": ModelSpec(provider="p", model_name="smart-model", default_cooldown_sec=30.0),
        },
        pools={
            "evolution": PoolSpec(models=["m_evo"], strategy="priority", fallback_pool="smart"),
            "smart": PoolSpec(models=["m_smart"], strategy="priority", fallback_pool=None),
        },
    )
    adapter = _ScriptedAdapter("ok")
    clock = _MutableClock(datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc))
    state_path = tmp_path / "pool_last_ok.json"
    router = LLMRouter(cfg, state_path=state_path, adapters={"p": adapter}, clock=clock)

    # 1. Initially none
    st0 = router.get_status_payload()
    assert st0["pools"]["evolution"]["last_success"] is None
    assert st0["pools"]["smart"]["last_success"] is None

    # 2. Direct success in evolution
    asyncio.run(router.generate("evo run", pool="evolution"))
    st1 = router.get_status_payload()
    evo_ok = st1["pools"]["evolution"]["last_success"]
    assert evo_ok is not None
    assert evo_ok["model_id"] == "m_evo"
    assert evo_ok["provider"] == "p"
    assert evo_ok["resolved_pool"] == "evolution"
    assert evo_ok["timestamp_utc"] == "2026-12-28T12:00:00+00:00"
    assert evo_ok["latency_ms"] is not None
    assert evo_ok["tokens"] is not None and evo_ok["tokens"] > 0
    assert evo_ok["usage_source"] == "estimated"
    assert st1["pools"]["smart"]["last_success"] is None

    # 3. Fallback evolution -> smart updates BOTH pools
    clock.advance(minutes=5)
    adapter.queue_error("evo-model", RuntimeError("503 UNAVAILABLE"))
    r_fb = asyncio.run(router.generate("evo fallback", pool="evolution"))
    assert r_fb.model_id == "m_smart"
    st2 = router.get_status_payload()
    evo_fb = st2["pools"]["evolution"]["last_success"]
    smart_fb = st2["pools"]["smart"]["last_success"]
    assert evo_fb["model_id"] == "m_smart"
    assert evo_fb["resolved_pool"] == "smart"
    assert evo_fb["timestamp_utc"] == "2026-12-28T12:05:00+00:00"
    assert smart_fb["model_id"] == "m_smart"
    assert smart_fb["resolved_pool"] == "smart"
    assert smart_fb["timestamp_utc"] == "2026-12-28T12:05:00+00:00"

    # 4. probe_model does NOT overwrite pool last_success
    clock.advance(minutes=5)
    asyncio.run(router.probe_model("m_evo", force=True))
    st3 = router.get_status_payload()
    assert st3["pools"]["evolution"]["last_success"]["model_id"] == "m_smart"
    assert st3["pools"]["evolution"]["last_success"]["timestamp_utc"] == "2026-12-28T12:05:00+00:00"

    # 5. Reload from disk preserves pool_last_success
    reloaded = LLMRouter(cfg, state_path=state_path, adapters={"p": adapter}, clock=clock)
    st_reload = reloaded.get_status_payload()
    assert st_reload["pools"]["evolution"]["last_success"] == evo_fb
    assert st_reload["pools"]["smart"]["last_success"] == smart_fb

    # 6. UI smoke checks
    js = (PROJECT_ROOT / "app" / "web" / "app.js").read_text(encoding="utf-8")
    css = (PROJECT_ROOT / "app" / "web" / "style.css").read_text(encoding="utf-8")
    assert "pool-last-ok" in js
    assert "pool-chip-last-used" in js
    assert "pool-chip-last-badge" in js
    assert ".pool-last-ok" in css
    assert ".pool-chip-last-badge" in css


def test_smart_pool_soft_timeout_transitions_to_pulse_and_blocks_legacy_bypass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.core.llm_router.router as router_mod

    # 1. Soft timeout budget reserves time for fallback pool (smart -> pulse)
    cfg = LLMRouterConfig(
        providers={
            "slow": ProviderSpec(
                type="openai_compatible", base_url="https://slow.test/v1", timeout_sec=25.0
            ),
            "fast": ProviderSpec(
                type="openai_compatible", base_url="https://fast.test/v1", timeout_sec=12.0
            ),
        },
        models={
            "s1": ModelSpec(provider="slow", model_name="slow-1"),
            "s2": ModelSpec(provider="slow", model_name="slow-2"),
            "s3": ModelSpec(provider="slow", model_name="slow-3"),
            "p1": ModelSpec(provider="fast", model_name="fast-1"),
        },
        pools={
            "smart": PoolSpec(models=["s1", "s2", "s3"], strategy="priority", fallback_pool="pulse"),
            "pulse": PoolSpec(models=["p1"], strategy="priority", fallback_pool=None),
        },
    )

    fake_now = {"t": 0.0}
    seen: list[tuple[str, float]] = []

    class _SlowThenFastAdapter:
        async def generate(
            self, prompt: str, system_prompt: str, model_config: ModelSpec, **kwargs: Any
        ) -> str:
            seen.append((model_config.model_name, round(float(kwargs.get("timeout_sec", 0.0)), 1)))
            if model_config.model_name.startswith("slow-"):
                fake_now["t"] += 13.0
                raise RuntimeError("empty content")
            return "pulse ok"

    monkeypatch.setattr(router_mod.time, "monotonic", lambda: fake_now["t"])
    router = LLMRouter(
        cfg,
        state_path=tmp_path / "soft_timeout.json",
        adapters={"slow": _SlowThenFastAdapter(), "fast": _SlowThenFastAdapter()},
    )
    resp = asyncio.run(router.generate("hi", pool="smart"))
    assert resp.resolved_pool == "pulse"
    assert resp.model_id == "p1"
    # s1 gets 24.5s (35 - 10.5 reserve), fails at 13s; s2 gets 11.5s, fails at 26s; s3 is skipped to preserve pulse budget!
    assert seen == [("slow-1", 24.5), ("slow-2", 11.5), ("fast-1", 9.0)]
    st = router.get_status_payload()
    assert st["pools"]["smart"]["last_success"]["model_id"] == "p1"
    assert st["pools"]["smart"]["last_success"]["resolved_pool"] == "pulse"
    assert st["pools"]["pulse"]["last_success"]["model_id"] == "p1"
    assert st["pools"]["pulse"]["last_success"]["resolved_pool"] == "pulse"

    # 2. Explicit total_timeout_sec remains strict (no soft reserve extension)
    router.state.clear_all()
    fake_now["t"] = 0.0
    seen.clear()
    with pytest.raises(RouterExhaustedError, match="wall-clock deadline reached"):
        asyncio.run(router.generate("hi", pool="smart", total_timeout_sec=10.0))
    assert seen == [("slow-1", 10.0)]

    # 3. ModelRouter must NOT bypass an enabled+configured pool_router into legacy auto-seeded Gemini Cloud
    mr_settings = Settings(
        data_dir=str(tmp_path / "mr_data"),
        gemini_api_key="test-gemini-key-123456",
        llm_router_config=str(PROJECT_ROOT / "config" / "llm_router.yaml"),
        llm_router_enabled=True,
    )
    mr = ModelRouter(mr_settings)
    assert any(p.id == "gemini_cloud" for p in mr.list_providers())

    legacy_calls = {"count": 0}

    async def _fake_legacy_gemini(*args: Any, **kwargs: Any) -> Any:
        legacy_calls["count"] += 1
        return _SimpleOutput(reply="legacy")

    async def _fake_pool_fail(*args: Any, **kwargs: Any) -> Any:
        return None

    mr._invoke_gemini_native = _fake_legacy_gemini  # type: ignore[method-assign]
    mr._try_pool_router_structured = _fake_pool_fail  # type: ignore[method-assign]
    assert mr.pool_router is not None
    mr.pool_router._provider_has_credentials = lambda pid: pid == "gemini_free"  # type: ignore[method-assign]

    res_blocked = asyncio.run(
        mr.generate_structured(
            _SimpleOutput,
            system_instruction="sys",
            user_prompt="hi",
            pool="smart",
        )
    )
    assert res_blocked is None
    assert legacy_calls["count"] == 0

    # When pool router is disabled, legacy Gemini Cloud still serves requests
    mr_off = ModelRouter(
        Settings(
            data_dir=str(tmp_path / "mr_off"),
            gemini_api_key="test-gemini-key-123456",
            llm_router_enabled=False,
        )
    )
    mr_off._invoke_gemini_native = _fake_legacy_gemini  # type: ignore[method-assign]
    res_legacy = asyncio.run(
        mr_off.generate_structured(
            _SimpleOutput,
            system_instruction="sys",
            user_prompt="hi",
            pool="smart",
        )
    )
    assert res_legacy is not None
    assert res_legacy.parsed.reply == "legacy"
    assert legacy_calls["count"] == 1


def test_scheduled_smart_cadence_promotion_and_compact_smart_prompt(tmp_path: Path) -> None:
    import shutil

    from app.core.memory_timeline import (
        TimelineNode,
        TimelineNodePayload,
        day_bounds,
        hour_bounds,
        month_bounds,
        week_bounds,
        year_bounds,
    )
    from app.core.service import ByteSlothService

    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins" / "core_hoodie", plugins_dir / "core_hoodie")

    settings = Settings(
        data_dir=str(tmp_path / "data"),
        plugins_dir=str(plugins_dir),
        gemini_api_key="",
        display_backend="mock",
        llm_router_config=str(PROJECT_ROOT / "config" / "llm_router.yaml"),
        llm_router_enabled=True,
        sleep_start="03:00",
        sleep_end="03:01",
    )
    svc = ByteSlothService(settings)
    svc._bg_maintenance_enabled = False
    pool_router = svc.model_router.pool_router
    assert pool_router is not None
    pool_router._provider_has_credentials = lambda pid: pid == "gemini_free"  # type: ignore[method-assign]

    assert svc.model_router.get_pool_smart_interval_minutes() == 15
    assert svc._should_promote_scheduled_to_smart(now_mono=100.0) is True

    # Seed > 6 hour/day nodes in timeline so compaction caps are verified
    tz = svc.soul.timeline._tz
    for h_idx in range(7):
        hk = f"2026-12-27T{10 + h_idx:02d}"
        s, e, pk = hour_bounds(hk, tz)
        svc.soul.timeline.upsert_node(
            TimelineNode(tier="hour", period_key=hk, parent_key=pk, started_at=s, ended_at=e, mood="coding", payload=TimelineNodePayload(facts=[f"h{h_idx}"]))
        )
    for d_idx in range(6):
        dk = f"2026-12-{20 + d_idx:02d}"
        s, e, pk = day_bounds(dk, tz)
        svc.soul.timeline.upsert_node(
            TimelineNode(tier="day", period_key=dk, parent_key=pk, started_at=s, ended_at=e, mood="idle", payload=TimelineNodePayload(facts=[f"d{d_idx}"]))
        )
    ws, we, wpk = week_bounds("2026-W52", tz)
    svc.soul.timeline.upsert_node(TimelineNode(tier="week", period_key="2026-W52", parent_key=wpk, started_at=ws, ended_at=we, mood="idle", payload=TimelineNodePayload(facts=["w"])))
    ms, me, mpk = month_bounds("2026-12", tz)
    svc.soul.timeline.upsert_node(TimelineNode(tier="month", period_key="2026-12", parent_key=mpk, started_at=ms, ended_at=me, mood="idle", payload=TimelineNodePayload(facts=["m"])))
    ys, ye, ypk = year_bounds("2026", tz)
    svc.soul.timeline.upsert_node(TimelineNode(tier="year", period_key="2026", parent_key=ypk, started_at=ys, ended_at=ye, mood="idle", payload=TimelineNodePayload(facts=["y"])))

    full_pyr = svc.soul.timeline.build_pyramid_context(detail="full")
    assert set(full_pyr.keys()) >= {"hour", "day", "week", "month", "year"}
    assert len(full_pyr["hour"]) <= 5
    assert len(full_pyr["day"]) <= 4
    assert len(full_pyr["week"]) <= 2
    assert len(full_pyr["month"]) <= 2
    assert len(full_pyr["year"]) <= 2

    seen_pools: list[str] = []
    seen_prompts: list[str] = []

    class _PoolSpyAdapter:
        async def generate(self, prompt: str, system_prompt: str, model_config: ModelSpec, **kwargs: Any) -> str:
            seen_prompts.append(prompt)
            return json.dumps({
                "emotion": "coding",
                "caption": "Smart cadence check.",
                "memory_note": "",
                "reason": "test",
            })

    orig_gen = pool_router.generate_structured

    async def _spy_gen(schema_cls: Any, *, pool: str, **kwargs: Any) -> Any:
        seen_pools.append(pool)
        return await orig_gen(schema_cls, pool=pool, **kwargs)

    pool_router._adapters["gemini_free"] = _PoolSpyAdapter()
    pool_router.generate_structured = _spy_gen  # type: ignore[method-assign]

    asyncio.run(svc.refresh(source="scheduled_smart"))
    assert seen_pools == ["smart"]
    assert svc._last_smart_refresh_mono > 0
    assert '\n  "vitals"' not in seen_prompts[0]
    assert '\n  "ambient"' not in seen_prompts[0]

    # 5 min later stays on pulse; after 15 min promotes to smart again
    assert svc._should_promote_scheduled_to_smart(now_mono=svc._last_smart_refresh_mono + 300.0) is False
    assert svc._should_promote_scheduled_to_smart(now_mono=svc._last_smart_refresh_mono + 901.0) is True
    svc.soul.close()


def _make_mixed_tpm_config(
    *,
    tight_tpm: int = 6000,
    tight_max_input: int = 4500,
) -> LLMRouterConfig:
    return LLMRouterConfig(
        providers={
            "big_prov": ProviderSpec(type="gemini", api_key_env="BIG_KEY"),
            "tight_prov": ProviderSpec(
                type="openai_compatible",
                api_key_env="TIGHT_KEY",
                base_url="https://api.example.com/v1",
            ),
        },
        models={
            "big-model": ModelSpec(
                provider="big_prov",
                model_name="big-model",
                tpm=250_000,
                max_input_tokens=200_000,
                rpd=20,
            ),
            "tight-model": ModelSpec(
                provider="tight_prov",
                model_name="tight-model",
                tpm=tight_tpm,
                max_input_tokens=tight_max_input,
                rpd=1000,
            ),
        },
        pools={
            "smart": PoolSpec(
                models=["big-model", "tight-model"],
                strategy="priority",
            ),
            "evolution": PoolSpec(
                models=["big-model", "tight-model"],
                strategy="priority",
            ),
        },
    )


def test_adaptive_prompt_builder_keeps_full_prompt_for_large_model_and_fits_tight_tpm_fallback(
    tmp_path: Path,
) -> None:
    cfg = _make_mixed_tpm_config(tight_tpm=6000, tight_max_input=4500)
    big_prompt = "X" * 24_000  # ~6,000 est tokens: fits big-model, exceeds tight-model
    compact_prompt = "C" * 4_000  # ~1,000 est tokens: fits tight-model safely

    seen_prompts: list[tuple[str, str]] = []
    builder_calls: list[int] = []

    class _CaptureAdapter:
        def __init__(self, fail_once: bool = False) -> None:
            self.fail_once = fail_once

        async def generate(
            self, prompt: str, system_prompt: str, model_config: ModelSpec, **kwargs: Any
        ) -> str:
            seen_prompts.append((model_config.model_name, prompt))
            if self.fail_once:
                self.fail_once = False
                raise RateLimitError("TPM spike", kind="tpm", retry_after_sec=30.0)
            return json.dumps({"reply": "ok"})

    def _builder(max_prompt_tokens: int) -> str:
        builder_calls.append(max_prompt_tokens)
        return compact_prompt

    # 1. When #1 large model succeeds, it gets the FULL prompt untouched and builder is never called
    clock = _MutableClock(datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc))
    router_ok = LLMRouter(
        cfg,
        state_path=tmp_path / "state_ok.json",
        adapters={"big_prov": _CaptureAdapter(False), "tight_prov": _CaptureAdapter(False)},
        env={"BIG_KEY": "k1", "TIGHT_KEY": "k2"},
        clock=clock,
    )
    resp_ok = asyncio.run(
        router_ok.generate_structured(
            _SimpleOutput,
            pool="smart",
            system_instruction="sys",
            user_prompt=big_prompt,
            max_output_tokens=900,
            prompt_builder=_builder,
        )
    )
    assert resp_ok.model_id == "big-model"
    assert resp_ok.prompt_fitted is False
    assert builder_calls == []
    assert seen_prompts[-1] == ("big-model", big_prompt)

    # 2. When #1 fails with 429, #2 tight-TPM model triggers builder, succeeds, and logs fitted token estimate
    seen_prompts.clear()
    router_fb = LLMRouter(
        cfg,
        state_path=tmp_path / "state_fb.json",
        adapters={"big_prov": _CaptureAdapter(True), "tight_prov": _CaptureAdapter(False)},
        env={"BIG_KEY": "k1", "TIGHT_KEY": "k2"},
        clock=clock,
    )
    resp_fb = asyncio.run(
        router_fb.generate_structured(
            _SimpleOutput,
            pool="smart",
            system_instruction="sys",
            user_prompt=big_prompt,
            max_output_tokens=900,
            prompt_builder=_builder,
        )
    )
    assert resp_fb.model_id == "tight-model"
    assert resp_fb.prompt_fitted is True
    assert len(builder_calls) == 1
    assert builder_calls[0] < 4500
    assert seen_prompts == [("big-model", big_prompt), ("tight-model", compact_prompt)]
    assert resp_fb.usage is not None
    assert resp_fb.usage["input_tokens"] < 1500


def test_adaptive_prompt_builder_hard_guard_still_skips_when_cannot_fit(tmp_path: Path) -> None:
    cfg = _make_mixed_tpm_config(tight_tpm=6000, tight_max_input=4500)
    cfg.pools["smart"] = PoolSpec(models=["tight-model"], strategy="priority")
    adapter = _ScriptedAdapter("tight")
    router = LLMRouter(
        cfg,
        state_path=tmp_path / "state.json",
        adapters={"tight_prov": adapter},
        env={"TIGHT_KEY": "k2"},
    )
    # Builder still returns an oversized prompt (> 4500 tokens) -> hard TPM guard must skip safely
    with pytest.raises(RouterExhaustedError):
        asyncio.run(
            router.generate(
                "Z" * 24_000,
                pool="smart",
                max_output_tokens=900,
                prompt_builder=lambda _max_tok: "Z" * 22_000,
            )
        )
    assert adapter.calls == []


def test_adaptive_prompt_builder_not_invoked_for_cooldown_or_exhausted_models(
    tmp_path: Path,
) -> None:
    cfg = _make_mixed_tpm_config(tight_tpm=6000, tight_max_input=4500)
    cfg.pools["smart"] = PoolSpec(models=["tight-model", "big-model"], strategy="priority")
    clock = _MutableClock(datetime(2026, 12, 27, 13, 0, tzinfo=timezone.utc))
    adapter_big = _ScriptedAdapter("big")
    adapter_tight = _ScriptedAdapter("tight")
    router = LLMRouter(
        cfg,
        state_path=tmp_path / "state.json",
        adapters={"big_prov": adapter_big, "tight_prov": adapter_tight},
        env={"BIG_KEY": "k1", "TIGHT_KEY": "k2"},
        clock=clock,
    )
    policy = cfg.effective_reset_policy("tight_prov")
    router.state.mark_cooldown("tight-model", cooldown_sec=120.0, error="429", now_utc=clock(), policy=policy)

    builder_calls = 0

    def _builder(_max_tok: int) -> str:
        nonlocal builder_calls
        builder_calls += 1
        return "short"

    resp = asyncio.run(
        router.generate(
            "Q" * 24_000,
            pool="smart",
            max_output_tokens=900,
            prompt_builder=_builder,
        )
    )
    assert resp.model_id == "big-model"
    assert builder_calls == 0

    # Also skip without calling builder when RPD is exhausted
    router.state.mark_exhausted_until_reset("tight-model", error="rpd", now_utc=clock(), policy=policy)
    resp2 = asyncio.run(
        router.generate(
            "Q" * 24_000,
            pool="smart",
            max_output_tokens=900,
            prompt_builder=_builder,
        )
    )
    assert resp2.model_id == "big-model"
    assert builder_calls == 0


def test_brain_decide_adaptive_prompt_fits_tight_tpm_model(tmp_path: Path) -> None:
    import shutil

    from app.core.llm_router import estimate_input_tokens
    from app.core.memory_timeline import TimelineNode, TimelineNodePayload, day_bounds, hour_bounds
    from app.core.service import ByteSlothService

    plugins_dir = tmp_path / "plugins"
    shutil.copytree(PROJECT_ROOT / "plugins" / "core_hoodie", plugins_dir / "core_hoodie")

    settings = Settings(
        data_dir=str(tmp_path / "data"),
        plugins_dir=str(plugins_dir),
        gemini_api_key="",
        display_backend="mock",
        llm_router_config=str(PROJECT_ROOT / "config" / "llm_router.yaml"),
        llm_router_enabled=True,
        sleep_start="03:00",
        sleep_end="03:01",
    )
    svc = ByteSlothService(settings)
    svc._bg_maintenance_enabled = False
    try:
        # Replace pool_router with mixed 250K -> 6K TPM (4500 max input) config
        cfg = _make_mixed_tpm_config(tight_tpm=6000, tight_max_input=4500)
        seen_prompts: list[tuple[str, str]] = []

        class _FailBigAdapter:
            async def generate(
                self, prompt: str, system_prompt: str, model_config: ModelSpec, **kwargs: Any
            ) -> str:
                seen_prompts.append((model_config.model_name, prompt))
                raise RateLimitError("simulated 429", kind="tpm", retry_after_sec=30.0)

        class _TightOkAdapter:
            async def generate(
                self, prompt: str, system_prompt: str, model_config: ModelSpec, **kwargs: Any
            ) -> str:
                seen_prompts.append((model_config.model_name, prompt))
                return json.dumps({
                    "emotion": "coding",
                    "caption": "Fitted tight prompt cleanly.",
                    "memory_note": "",
                    "reason": "Adaptive fit worked.",
                })

        pool_router = LLMRouter(
            cfg,
            state_path=tmp_path / "router_state.json",
            adapters={"big_prov": _FailBigAdapter(), "tight_prov": _TightOkAdapter()},
            env={"BIG_KEY": "k1", "TIGHT_KEY": "k2"},
        )
        svc.model_router.pool_router = pool_router

        # Seed heavy memories, timeline nodes, and 20 verbose history log entries (> 4500 est tokens)
        for i in range(30):
            svc.soul.add_memory(
                f"Long core memory entry {i}: " + ("Stockholm black coffee compiler lore " * 8),
                category="lore",
                source="user",
            )
        tz = svc.soul.timeline._tz
        for h_idx in range(6):
            hk = f"2026-12-27T{10 + h_idx:02d}"
            s, e, pk = hour_bounds(hk, tz)
            svc.soul.timeline.upsert_node(
                TimelineNode(
                    tier="hour",
                    period_key=hk,
                    parent_key=pk,
                    started_at=s,
                    ended_at=e,
                    mood="coding",
                    payload=TimelineNodePayload(
                        facts=[f"Verbose hour fact {h_idx} " + ("detail " * 25)],
                        reflection="Reflection " + ("notes " * 25),
                    ),
                )
            )
        for d_idx in range(4):
            dk = f"2026-12-{22 + d_idx:02d}"
            s, e, pk = day_bounds(dk, tz)
            svc.soul.timeline.upsert_node(
                TimelineNode(
                    tier="day",
                    period_key=dk,
                    parent_key=pk,
                    started_at=s,
                    ended_at=e,
                    mood="idle",
                    payload=TimelineNodePayload(
                        facts=[f"Verbose day fact {d_idx} " + ("detail " * 25)],
                        reflection="Day reflection " + ("notes " * 25),
                    ),
                )
            )
        log_entries = [
            {
                "time": f"2026-12-27T12:{i:02d}:00",
                "trigger": "scheduled",
                "to": "core_hoodie/coding",
                "caption": f"Caption {i} " + ("x" * 50),
                "reason": "Reason " + ("y" * 100),
            }
            for i in range(20)
        ]
        recent_log_json = json.dumps(log_entries, separators=(",", ":"))
        resolved = asyncio.run(svc.plugin_manager.poll_and_resolve(force=True, advance_rotation=False))
        active_lp = svc.plugin_manager.get_plugin(resolved.active_plugin_id)

        result = asyncio.run(
            svc.brain.decide(
                resolved,
                active_lp,
                ["Caption 19"],
                trigger="manual_refresh",
                recent_log_json=recent_log_json,
            )
        )
        assert result.used_llm is True
        assert result.model == "tight-model"
        assert len(seen_prompts) == 2
        big_sent = seen_prompts[0][1]
        tight_sent = seen_prompts[1][1]
        assert estimate_input_tokens(big_sent) > 4500
        assert estimate_input_tokens(tight_sent) < 4500
        assert len(tight_sent) < len(big_sent)
    finally:
        svc.soul.close()


def test_evolution_engine_adaptive_prompt_fits_tight_tpm_fallback(tmp_path: Path) -> None:
    from app.core.brain import BehaviorLogStore
    from app.core.evolution import EvolutionEngine
    from app.core.llm_router import estimate_input_tokens
    from app.core.soul import SoulEngine

    cfg = _make_mixed_tpm_config(tight_tpm=8000, tight_max_input=6000)
    seen_prompts: list[tuple[str, str]] = []

    class _FailBigAdapter:
        async def generate(
            self, prompt: str, system_prompt: str, model_config: ModelSpec, **kwargs: Any
        ) -> str:
            seen_prompts.append((model_config.model_name, prompt))
            raise RateLimitError("simulated 429", kind="tpm", retry_after_sec=30.0)

    class _TightEvoAdapter:
        async def generate(
            self, prompt: str, system_prompt: str, model_config: ModelSpec, **kwargs: Any
        ) -> str:
            seen_prompts.append((model_config.model_name, prompt))
            return json.dumps({
                "title": "Coffee Quip Variety",
                "category": "new_behavior",
                "tier": "micro",
                "target_scope": "local",
                "observations": [
                    "Repeated coding captions across long desk blocks.",
                    "High memory volume available for callbacks.",
                ],
                "expected_impact": "Higher caption variety.",
                "agy_prompt": "No code changes required for this micro rule.",
                "auto_patch": {
                    "add_rules": [
                        {
                            "id": "fit_test_rule",
                            "plugin_id": "core_hoodie",
                            "time_block": "any",
                            "directive": "Vary desk quips with dry Stockholm black coffee observations.",
                        }
                    ]
                },
            })

    settings = Settings(
        data_dir=str(tmp_path / "data"),
        gemini_api_key="",
        display_backend="mock",
        llm_router_config=str(PROJECT_ROOT / "config" / "llm_router.yaml"),
        llm_router_enabled=True,
    )
    pool_router = LLMRouter(
        cfg,
        state_path=tmp_path / "router_state.json",
        adapters={"big_prov": _FailBigAdapter(), "tight_prov": _TightEvoAdapter()},
        env={"BIG_KEY": "k1", "TIGHT_KEY": "k2"},
    )
    mr = ModelRouter(settings)
    mr.pool_router = pool_router

    soul = SoulEngine(tmp_path / "data" / "soul")
    try:
        for i in range(25):
            soul.add_memory(
                f"Evolution memory {i}: " + ("Detailed Stockholm desk coffee debugging story " * 4),
                category="lore",
                source="user",
            )
        from app.core.memory_timeline import TimelineNode, TimelineNodePayload, day_bounds, hour_bounds
        from app.models import BehaviorSnapshot, BehaviorTransition, HistoryEntry

        tz = soul.timeline._tz
        for h_idx in range(4):
            hk = f"2026-12-27T{10 + h_idx:02d}"
            s, e, pk = hour_bounds(hk, tz)
            soul.timeline.upsert_node(
                TimelineNode(
                    tier="hour",
                    period_key=hk,
                    parent_key=pk,
                    started_at=s,
                    ended_at=e,
                    mood="coding",
                    payload=TimelineNodePayload(
                        facts=[f"Hour fact {h_idx} " + ("verbose detail " * 25)],
                        reflection="Reflection " + ("notes " * 25),
                    ),
                )
            )
        for d_idx in range(3):
            dk = f"2026-12-{23 + d_idx:02d}"
            s, e, pk = day_bounds(dk, tz)
            soul.timeline.upsert_node(
                TimelineNode(
                    tier="day",
                    period_key=dk,
                    parent_key=pk,
                    started_at=s,
                    ended_at=e,
                    mood="idle",
                    payload=TimelineNodePayload(
                        facts=[f"Day fact {d_idx} " + ("verbose detail " * 25)],
                        reflection="Day reflection " + ("notes " * 25),
                    ),
                )
            )
        blog = BehaviorLogStore(tmp_path / "data" / "behavior_log.jsonl")
        for i in range(10):
            ts = f"2026-12-27T14:{i:02d}:00+00:00"
            blog.record(
                HistoryEntry(
                    timestamp=ts,
                    created_at=ts,
                    trigger="scheduled",
                    source="scheduled",
                    transition=BehaviorTransition(
                        to=BehaviorSnapshot(
                            plugin_id="core_hoodie",
                            emotion="coding",
                            caption=f"Desk log {i} " + ("c" * 40),
                            badge="CODING",
                        )
                    ),
                    plugin_id="core_hoodie",
                    emotion="coding",
                    caption=f"Desk log {i} " + ("c" * 40),
                    reason="Verbose behavior reason " + ("r" * 90),
                )
            )
        engine = EvolutionEngine(
            settings,
            blog,
            model_router=mr,
            soul=soul,
            signal_provider=lambda lim, since=None: [
                {
                    "timestamp": "2026-12-27T14:30:00+00:00",
                    "plugin": f"plugin_{i}",
                    "summary": f"Signal {i}: " + ("user feedback detail " * 12),
                }
                for i in range(min(6, lim))
            ],
        )
        installed_plugins = [
            {
                "id": f"plugin_{i}",
                "enabled": True,
                "priority": 50 + i,
                "sprites": {f"mood_{j}": f"desc {j}" for j in range(18)},
                "settings_schema": [{"key": "events", "type": "calendar_events"}],
                "settings": {
                    "events": [
                        {
                            "date": "12-28",
                            "time": "10:00",
                            "description": f"Scheduled event {i}-{k} " + ("notes " * 12),
                            "emotion": "mood_0",
                            "fit_quality": "partial",
                        }
                        for k in range(4)
                    ]
                },
            }
            for i in range(12)
        ]
        now_local = datetime(2026, 12, 27, 15, 0, tzinfo=timezone.utc)
        proposal = asyncio.run(
            engine.generate_proposal(installed_plugins=installed_plugins, now_local=now_local)
        )
        assert proposal.used_llm is True
        assert "tight-model" in proposal.model
        assert len(seen_prompts) == 2
        big_tokens = estimate_input_tokens(seen_prompts[0][1])
        tight_tokens = estimate_input_tokens(seen_prompts[1][1])
        assert tight_tokens < big_tokens
        assert tight_tokens < 4500
    finally:
        soul.close()


