"""Priority-based LLM Model Router with circuit breaker, fast probes, and zero-breakage auto-seeding."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel

from app.config import Settings
from app.core.llm_router import (
    DEFAULT_POOL_BUDGETS,
    LLMRouter,
    LLMRouterConfig,
    ModelSpec,
    PoolBudget,
    PoolSpec,
    ProviderSpec,
    ResetPolicy,
    RouterExhaustedError,
    load_router_config,
    save_router_config,
)
from app.core.llm_router.adapters import ANTHROPIC_DEFAULT_BASE_URL, normalize_base_url
from app.core.persistence import atomic_write_json
from app.models import (
    ModelProviderConfig,
    ModelProviderCreateRequest,
    ModelProviderUpdateRequest,
    RouterFetchModelsRequest,
    RouterModelUpsertRequest,
    RouterPoolUpsertRequest,
    RouterProviderUpsertRequest,
)

logger = logging.getLogger(__name__)

TModel = TypeVar("TModel", bound=BaseModel)

GEMINI_OPENAI_COMPAT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
GEMINI_NATIVE_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
ROUTER_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
DEFAULT_COOLDOWN_SECONDS = 300.0  # 5-minute default circuit-breaker backoff
TRANSIENT_COOLDOWN_STEPS = (60.0, 120.0, 300.0)
QUOTA_COOLDOWN_STEPS = (900.0, 1800.0, 3600.0)  # 15m -> 30m -> 60m for 429/quota exhaustion
FAST_PROBE_TIMEOUT_SECONDS = 1.5
PROBE_CACHE_TTL_SECONDS = 25.0


def classify_failure_cooldown(
    error: str,
    consecutive_failures: int,
    default_cooldown: float = DEFAULT_COOLDOWN_SECONDS,
) -> float:
    """Choose error-aware circuit-breaker backoff: fast retry for blips, long backoff for 429 quotas."""
    # Respect custom explicit test/config cooldown overrides
    if abs(float(default_cooldown) - DEFAULT_COOLDOWN_SECONDS) > 0.01:
        return float(default_cooldown)
    low = (error or "").lower()
    idx = min(max(0, consecutive_failures - 1), 2)
    if any(
        tok in low
        for tok in (
            "429",
            "resource_exhausted",
            "quota",
            "rate limit",
            "rate_limit",
            "too many requests",
            "insufficient_quota",
        )
    ):
        return QUOTA_COOLDOWN_STEPS[idx]
    if any(
        tok in low
        for tok in (
            "timeout",
            "timed out",
            "connect",
            "network",
            "unreachable",
            "remoteprotocol",
            "readerror",
            "reset by peer",
            "name or service not known",
            "nodename nor servname",
        )
    ):
        return TRANSIENT_COOLDOWN_STEPS[idx]
    return float(default_cooldown)


@dataclass
class _ProviderHealth:
    status: str = "idle"  # "online" | "cooldown" | "offline" | "disabled" | "idle"
    cooldown_until: float = 0.0
    consecutive_failures: int = 0
    last_latency_ms: int | None = None
    last_error: str | None = None
    last_checked_iso: str | None = None
    last_probe_ok_mono: float = 0.0


@dataclass
class LLMCompletionResult:
    parsed: Any
    provider_id: str
    provider_name: str
    provider_type: str
    model: str
    latency_ms: int


def mask_api_key(key: str) -> str:
    clean = (key or "").strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return "*" * len(clean)
    return f"{clean[:4]}...{clean[-4:]}"


def normalize_openai_base_url(raw_url: str) -> str:
    """Normalize an OpenAI-compatible base URL (strips trailing slash and /chat/completions)."""
    url = (raw_url or "").strip().rstrip("/")
    if not url:
        return ""
    for suffix in ("/chat/completions", "/models"):
        if url.endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
    return url


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Resiliently parse a JSON object from small/local LLM responses (handles fences and <think> tags)."""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("Empty model response")

    # Strip reasoning blocks emitted by local reasoning models (e.g. DeepSeek-R1, Qwen3)
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()

    # Strip fenced markdown code blocks
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    # Fast path
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Balanced-brace scan for first JSON object in mixed output
    start = text.find("{")
    if start == -1:
        raise ValueError(f"No JSON object found in response: {text[:120]!r}")

    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                candidate = text[start : idx + 1]
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
                break

    raise ValueError(f"Malformed JSON object in response: {text[:120]!r}")


def gemini_safe_json_schema(schema_cls: type[BaseModel]) -> dict[str, Any]:
    """Build a JSON schema dict compatible with all google-genai versions (including 1.10.0).

    Older google-genai SDKs reject `default` and `additionalProperties` inside `response_schema`.
    """

    def _clean(node: Any) -> Any:
        if isinstance(node, dict):
            cleaned: dict[str, Any] = {}
            for k, v in node.items():
                if k in {"default", "additionalProperties", "additional_properties"}:
                    continue
                cleaned[k] = _clean(v)
            return cleaned
        if isinstance(node, list):
            return [_clean(item) for item in node]
        return node

    return _clean(schema_cls.model_json_schema())


class ModelRouter:
    """Ordered priority failover router across OpenAI-compatible endpoints and native Google Gemini."""

    def __init__(
        self,
        settings: Settings,
        *,
        chain_path: Path | None = None,
        cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        probe_timeout_seconds: float = FAST_PROBE_TIMEOUT_SECONDS,
        http_transport: httpx.AsyncBaseTransport | None = None,
        pool_router: LLMRouter | None = None,
    ) -> None:
        self.settings = settings
        self.chain_path = chain_path or (settings.data_path / "models_chain.json")
        self.cooldown_seconds = float(cooldown_seconds)
        self.probe_timeout_seconds = float(probe_timeout_seconds)
        self._http_transport = http_transport

        self._providers: list[ModelProviderConfig] = []
        self._health: dict[str, _ProviderHealth] = {}
        self._genai_clients: dict[str, Any] = {}

        self._active_provider_id: str | None = None
        self._active_provider_name: str = ""
        self._active_model: str = ""
        self._using_fallback: bool = True
        self._last_pool_errors: dict[str, str] = {}

        self.pool_router: LLMRouter | None = pool_router or self._init_pool_router()
        self._load_or_seed()

    def _env_map(self) -> dict[str, str]:
        env_map = dict(os.environ)
        # Keep Settings.gemini_api_key authoritative so offline tests with gemini_api_key="" stay isolated
        env_map["GEMINI_API_KEY"] = self.settings.gemini_api_key.strip()
        return env_map

    def _writable_pool_config_path(self) -> Path:
        return self.settings.data_path / "config" / "llm_router.yaml"

    def _resolve_pool_config_path(self) -> Path | None:
        """Prefer git-ignored `./data/config/llm_router.yaml` live override, else `LLM_ROUTER_CONFIG`."""
        data_override = self._writable_pool_config_path()
        if data_override.is_file():
            return data_override
        cfg_path = self.settings.llm_router_config_path
        if cfg_path.is_file():
            return cfg_path
        return None

    def _init_pool_router(self) -> LLMRouter | None:
        if not self.settings.llm_router_enabled:
            return None
        cfg_path = self._resolve_pool_config_path()
        if cfg_path is None:
            return None
        try:
            return LLMRouter.from_file(
                cfg_path,
                state_path=self.settings.data_path / "llm_router_state.json",
                env=self._env_map(),
                http_transport=self._http_transport,
            )
        except Exception as exc:
            logger.warning("Failed to initialize config-driven LLMRouter from %s: %s", cfg_path, exc)
            return None

    def reload_pool_router(self) -> dict[str, Any] | None:
        """Hot-reload `llm_router.yaml` (preserving persistent RPD/cursor state in `./data/`)."""
        if not self.settings.llm_router_enabled:
            self.pool_router = None
            return None
        cfg_path = self._resolve_pool_config_path()
        if cfg_path is None:
            raise FileNotFoundError("No llm_router.yaml configuration file found.")
        self.pool_router = LLMRouter.from_file(
            cfg_path,
            state_path=self.settings.data_path / "llm_router_state.json",
            env=self._env_map(),
            http_transport=self._http_transport,
        )
        return self.get_pool_router_status()

    # ---- Persistence & Zero-Breakage Auto-Seeding ----

    def _load_or_seed(self) -> None:
        self.chain_path.parent.mkdir(parents=True, exist_ok=True)
        if self.chain_path.exists():
            try:
                raw = json.loads(self.chain_path.read_text(encoding="utf-8"))
                items = raw.get("providers", raw) if isinstance(raw, dict) else raw
                loaded: list[ModelProviderConfig] = []
                if isinstance(items, list):
                    for item in items:
                        try:
                            loaded.append(ModelProviderConfig.model_validate(item))
                        except Exception as exc:
                            logger.warning("Skipping invalid provider entry in models_chain.json: %s", exc)
                self._providers = loaded
                self._normalize_priorities(save=False)
                self._sync_health_map()
                return
            except Exception as exc:
                logger.warning("Failed to read %s, re-seeding from .env: %s", self.chain_path, exc)

        # Auto-seed from .env on first startup
        seeded: list[ModelProviderConfig] = []
        next_prio = 1

        llm_url = normalize_openai_base_url(self.settings.llm_base_url)
        llm_model = self.settings.llm_model.strip()
        if llm_url and llm_model:
            seeded.append(
                ModelProviderConfig(
                    id="env_local_llm",
                    name=self.settings.llm_provider_name.strip() or "Local LLM",
                    provider_type="openai_compat",
                    base_url=llm_url,
                    api_key=self.settings.llm_api_key.strip(),
                    model=llm_model,
                    timeout_sec=10.0,
                    enabled=True,
                    priority=next_prio,
                )
            )
            next_prio += 1

        gemini_key = self.settings.gemini_api_key.strip()
        if gemini_key:
            gemini_model = self.settings.gemini_model.strip() or "gemini-2.5-flash-lite"
            seeded.append(
                ModelProviderConfig(
                    id="gemini_cloud",
                    name="Gemini Cloud",
                    provider_type="gemini_native",
                    base_url=GEMINI_OPENAI_COMPAT_BASE_URL,
                    api_key=gemini_key,
                    model=gemini_model,
                    timeout_sec=10.0,
                    enabled=True,
                    priority=next_prio,
                )
            )

        self._providers = seeded
        self._normalize_priorities(save=True)
        self._sync_health_map()

    def _normalize_priorities(self, *, save: bool = True) -> None:
        self._providers.sort(key=lambda p: (p.priority, p.name.lower(), p.id))
        for idx, prov in enumerate(self._providers, start=1):
            prov.priority = idx
        if save:
            self._save()

    def _save(self) -> None:
        payload = {
            "version": 2,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "providers": [p.model_dump() for p in self._providers],
        }
        atomic_write_json(self.chain_path, payload)

    def _sync_health_map(self) -> None:
        valid_ids = {p.id for p in self._providers}
        for pid in list(self._health):
            if pid not in valid_ids:
                self._health.pop(pid, None)
        for p in self._providers:
            h = self._health.setdefault(p.id, _ProviderHealth())
            if not p.enabled:
                h.status = "disabled"
            elif h.status == "disabled":
                h.status = "idle"

    # ---- CRUD & Reordering ----

    def list_providers(self) -> list[ModelProviderConfig]:
        return list(self._providers)

    def get_provider(self, provider_id: str) -> ModelProviderConfig:
        for p in self._providers:
            if p.id == provider_id:
                return p
        raise KeyError(f"Unknown model provider: {provider_id!r}")

    def has_enabled_providers(self) -> bool:
        if any(p.enabled for p in self._providers):
            return True
        if not self._providers and self.pool_router is not None:
            return self.pool_router.has_configured_credentials()
        return False

    def get_pool_router_status(self) -> dict[str, Any] | None:
        if self.pool_router is None:
            return None
        payload = self.pool_router.get_status_payload()
        override_path = self._writable_pool_config_path()
        is_override = bool(
            self.pool_router.config_path is not None
            and self.pool_router.config_path.resolve() == override_path.resolve()
        )
        payload["is_override"] = is_override
        payload["override_path"] = str(override_path)
        payload["has_legacy_chain_overrides"] = any(
            p.enabled and p.provider_type == "openai_compat" for p in self._providers
        )
        return payload

    # ---- Unified Pool Router Config Management (`./data/config/llm_router.yaml`) ----

    @staticmethod
    def _validate_router_slug(identifier: str, label: str = "ID") -> str:
        clean = (identifier or "").strip()
        if not ROUTER_SLUG_RE.match(clean):
            raise ValueError(
                f"Invalid {label} '{identifier}'. Use 1-64 chars: letters, digits, '.', '_', '-'."
            )
        return clean

    def _clone_pool_router_config(self) -> LLMRouterConfig:
        if self.pool_router is not None:
            src = self.pool_router.config
        else:
            cfg_path = self._resolve_pool_config_path()
            if cfg_path is not None:
                src = load_router_config(cfg_path)
            else:
                src = LLMRouterConfig(pools={"pulse": PoolSpec(description="Default pulse pool")})
        return LLMRouterConfig.model_validate(src.model_dump(mode="json", exclude_none=True))

    def _save_and_reload_pool_router(self, config: LLMRouterConfig) -> dict[str, Any]:
        target = self._writable_pool_config_path()
        save_router_config(config, target)
        status = self.reload_pool_router()
        assert status is not None
        return status

    def upsert_router_provider(
        self, provider_id: str, req: RouterProviderUpsertRequest
    ) -> dict[str, Any]:
        pid = self._validate_router_slug(provider_id, "provider ID")
        cfg = self._clone_pool_router_config()
        reset_pol = (
            ResetPolicy.model_validate(req.reset_policy.model_dump())
            if req.reset_policy is not None
            else None
        )
        spec = ProviderSpec(
            type=req.type,
            base_url=req.base_url.strip(),
            api_key_env=req.api_key_env.strip(),
            timeout_sec=req.timeout_sec,
            extra_headers={str(k).strip(): str(v).strip() for k, v in req.extra_headers.items() if str(k).strip()},
            extra_body={
                str(k).strip(): v
                for k, v in (req.extra_body or {}).items()
                if str(k).strip() and str(k).strip() not in {"model", "messages"}
            },
            reset_policy=reset_pol,
            enabled=req.enabled,
        )
        cfg.providers[pid] = spec
        return self._save_and_reload_pool_router(cfg)

    def delete_router_provider(self, provider_id: str) -> dict[str, Any]:
        cfg = self._clone_pool_router_config()
        if provider_id not in cfg.providers:
            raise KeyError(f"Unknown router provider: {provider_id!r}")
        cfg.providers.pop(provider_id)
        removed_models = {mid for mid, m in cfg.models.items() if m.provider == provider_id}
        for mid in removed_models:
            cfg.models.pop(mid, None)
        for pspec in cfg.pools.values():
            pspec.models = [m for m in pspec.models if m not in removed_models]
            pspec.weights = {k: v for k, v in pspec.weights.items() if k not in removed_models}
        return self._save_and_reload_pool_router(cfg)

    def upsert_router_model(
        self, model_id: str, req: RouterModelUpsertRequest
    ) -> dict[str, Any]:
        mid = self._validate_router_slug(model_id, "model ID")
        cfg = self._clone_pool_router_config()
        if req.provider not in cfg.providers:
            raise ValueError(f"Unknown provider '{req.provider}'. Create the provider first.")
        prev = cfg.models.get(mid)
        clean_name = req.model_name.strip()
        identity_changed = prev is not None and (
            prev.provider != req.provider or prev.model_name != clean_name
        )
        cfg.models[mid] = ModelSpec(
            provider=req.provider,
            model_name=clean_name,
            rpm=req.rpm,
            tpm=req.tpm,
            rpd=req.rpd,
            max_input_tokens=req.max_input_tokens,
            supports_vision=req.supports_vision,
            default_cooldown_sec=req.default_cooldown_sec,
            enabled=req.enabled,
            extra_body={
                str(k).strip(): v
                for k, v in (req.extra_body or {}).items()
                if str(k).strip() and str(k).strip() not in {"model", "messages"}
            },
            intelligence=req.intelligence,
        )
        if identity_changed and self.pool_router is not None:
            self.pool_router.state.clear_verification(mid)
        if req.pools is not None:
            wanted = set()
            for pname in req.pools:
                if pname not in cfg.pools:
                    raise ValueError(f"Unknown router pool '{pname}'.")
                wanted.add(pname)
            for pname, pspec in cfg.pools.items():
                if pname in wanted:
                    if mid not in pspec.models:
                        pspec.models.append(mid)
                else:
                    pspec.models = [m for m in pspec.models if m != mid]
                    pspec.weights.pop(mid, None)
        return self._save_and_reload_pool_router(cfg)

    def delete_router_model(self, model_id: str) -> dict[str, Any]:
        cfg = self._clone_pool_router_config()
        if model_id not in cfg.models:
            raise KeyError(f"Unknown router model: {model_id!r}")
        cfg.models.pop(model_id)
        for pspec in cfg.pools.values():
            pspec.models = [m for m in pspec.models if m != model_id]
            pspec.weights.pop(model_id, None)
        return self._save_and_reload_pool_router(cfg)

    def upsert_router_pool(
        self, pool_name: str, req: RouterPoolUpsertRequest
    ) -> dict[str, Any]:
        pname = self._validate_router_slug(pool_name, "pool name")
        cfg = self._clone_pool_router_config()
        existing_models = list(cfg.pools[pname].models) if pname in cfg.pools else []
        existing_budget = cfg.pools[pname].budget if pname in cfg.pools else None
        existing_strategy = cfg.pools[pname].strategy if pname in cfg.pools else None
        eff_strategy = req.strategy if req.strategy is not None else existing_strategy
        dedup_models = list(dict.fromkeys(m.strip() for m in req.models if m and m.strip()))
        fb = req.fallback_pool.strip() if req.fallback_pool else None
        if fb == "":
            fb = None
        cfg.pools[pname] = PoolSpec(
            models=dedup_models,
            weights=dict(req.weights),
            fallback_pool=fb,
            strategy=eff_strategy,
            budget=existing_budget,
            description=req.description.strip(),
        )
        status = self._save_and_reload_pool_router(cfg)
        if dedup_models != existing_models and self.pool_router is not None:
            self.pool_router.state.set_pool_cursor(pname, 0)
            status = self.get_pool_router_status() or status
        return status

    def reorder_router_pool(
        self, pool_name: str, ordered_models: list[str]
    ) -> dict[str, Any]:
        """Reorder models inside `pool_name`, preserving any hidden/omitted members at the end."""
        cfg = self._clone_pool_router_config()
        if pool_name not in cfg.pools:
            raise KeyError(f"Unknown router pool: {pool_name!r}")
        current = list(cfg.pools[pool_name].models)
        current_set = set(current)
        reordered: list[str] = []
        seen: set[str] = set()
        for raw_mid in ordered_models:
            mid = str(raw_mid or "").strip()
            if mid and mid in current_set and mid not in seen:
                reordered.append(mid)
                seen.add(mid)
        for mid in current:
            if mid not in seen:
                reordered.append(mid)
                seen.add(mid)
        cfg.pools[pool_name].models = reordered
        status = self._save_and_reload_pool_router(cfg)
        if self.pool_router is not None:
            self.pool_router.state.set_pool_cursor(pool_name, 0)
            status = self.get_pool_router_status() or status
        return status

    def reset_router_reliability_stats(self, model_id: str | None = None) -> dict[str, Any]:
        """Clear historical per-model reliability stats without resetting RPD or verification flags."""
        if self.pool_router is None:
            raise ValueError("Pool router is disabled.")
        if model_id is not None and model_id not in self.pool_router.config.models:
            raise KeyError(f"Unknown router model: {model_id!r}")
        self.pool_router.state.reset_reliability_stats(model_id)
        return self.get_pool_router_status() or {}

    def delete_router_pool(self, pool_name: str) -> dict[str, Any]:
        cfg = self._clone_pool_router_config()
        if pool_name not in cfg.pools:
            raise KeyError(f"Unknown router pool: {pool_name!r}")
        if len(cfg.pools) <= 1:
            raise ValueError("Cannot delete the last remaining router pool.")
        cfg.pools.pop(pool_name)
        for pspec in cfg.pools.values():
            if pspec.fallback_pool == pool_name:
                pspec.fallback_pool = None
        return self._save_and_reload_pool_router(cfg)

    def get_router_yaml_text(self) -> tuple[str, str]:
        cfg_path = self._resolve_pool_config_path()
        if cfg_path is not None and cfg_path.is_file():
            return str(cfg_path), cfg_path.read_text(encoding="utf-8")
        cfg = self._clone_pool_router_config()
        import yaml

        yaml_text = yaml.safe_dump(
            cfg.model_dump(mode="json", exclude_none=True),
            sort_keys=False,
            allow_unicode=False,
        )
        return str(self._writable_pool_config_path()), yaml_text

    def save_router_yaml_text(self, yaml_text: str) -> dict[str, Any]:
        import yaml

        raw = yaml.safe_load(yaml_text)
        if not isinstance(raw, dict):
            raise ValueError(f"Router config YAML must be a mapping, got {type(raw).__name__}.")
        cfg = LLMRouterConfig.model_validate(raw)
        return self._save_and_reload_pool_router(cfg)

    def reset_pool_router_override(self) -> dict[str, Any] | None:
        override = self._writable_pool_config_path()
        if override.is_file():
            override.unlink()
        if self._resolve_pool_config_path() is None:
            self.pool_router = None
            return None
        return self.reload_pool_router()

    async def ping_router_provider(self, provider_id: str) -> dict[str, Any]:
        """Actively test reachability for one provider configured in `llm_router.yaml`."""
        cfg = self._clone_pool_router_config()
        pspec = cfg.providers.get(provider_id)
        if pspec is None:
            raise KeyError(f"Unknown router provider: {provider_id!r}")

        env_map = self._env_map()
        env_var = pspec.api_key_env.strip()
        api_key = env_map.get(env_var, "").strip() if env_var else ""
        if env_var and not api_key:
            return {
                "ok": False,
                "latency_ms": 0,
                "status_code": None,
                "models_count": 0,
                "error": f"Environment variable '{env_var}' is not set.",
            }

        ptype = pspec.type
        timeout_sec = min(6.0, float(pspec.timeout_sec))
        t0 = time.perf_counter()
        try:
            async with self._make_async_client(timeout_sec) as client:
                if ptype == "gemini":
                    resp = await client.get(
                        f"{GEMINI_NATIVE_API_BASE}/models",
                        params={"key": api_key},
                    )
                    status_code = resp.status_code
                    resp.raise_for_status()
                    data = resp.json()
                    count = len(data.get("models", [])) if isinstance(data, dict) else 0
                elif ptype in {"anthropic_compatible", "anthropic"}:
                    base = normalize_base_url(pspec.base_url) or ANTHROPIC_DEFAULT_BASE_URL
                    headers = {
                        "Accept": "application/json",
                        "anthropic-version": "2023-06-01",
                        **pspec.extra_headers,
                    }
                    if api_key:
                        headers["x-api-key"] = api_key
                    resp = await client.get(f"{base}/models", headers=headers)
                    status_code = resp.status_code
                    resp.raise_for_status()
                    data = resp.json()
                    count = len(data.get("data", [])) if isinstance(data, dict) else 0
                elif ptype in {"openai_compatible", "openai_compat"}:
                    base = normalize_base_url(pspec.base_url)
                    if not base:
                        raise ValueError("Base URL is required for openai_compatible providers.")
                    headers = {"Accept": "application/json", **pspec.extra_headers}
                    if api_key:
                        headers["Authorization"] = f"Bearer {api_key}"
                    resp = await client.get(f"{base}/models", headers=headers)
                    if resp.status_code == 404 and not base.endswith("/v1"):
                        alt = await client.get(f"{base}/v1/models", headers=headers)
                        resp = alt if alt.is_success else resp
                    status_code = resp.status_code
                    resp.raise_for_status()
                    data = resp.json()
                    count = len(data.get("data", data.get("models", []))) if isinstance(data, dict) else 0
                else:
                    raise ValueError(f"Unsupported provider protocol '{ptype}'.")

            latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
            return {
                "ok": True,
                "latency_ms": latency_ms,
                "status_code": status_code,
                "models_count": count,
                "error": None,
            }
        except Exception as exc:
            latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
            return {
                "ok": False,
                "latency_ms": latency_ms,
                "status_code": getattr(getattr(exc, "response", None), "status_code", None),
                "models_count": 0,
                "error": f"{type(exc).__name__}: {exc}"[:220],
            }

    async def fetch_router_provider_models(
        self, req: RouterFetchModelsRequest, *, timeout_sec: float = 6.0
    ) -> list[str]:
        """Discover models from any configured/draft Pool Router provider using `api_key_env`."""
        cfg = self._clone_pool_router_config()
        pspec = cfg.providers.get(req.provider_id) if req.provider_id else None

        ptype = (req.provider_type or (pspec.type if pspec else "openai_compatible")).strip().lower()
        base_url = req.base_url.strip() or (pspec.base_url if pspec else "")
        api_key_env = req.api_key_env.strip() or (pspec.api_key_env if pspec else "")
        extra_headers = dict(pspec.extra_headers) if pspec else {}
        extra_headers.update(req.extra_headers or {})

        api_key = self._env_map().get(api_key_env, "").strip() if api_key_env else ""
        if api_key_env and not api_key:
            raise ValueError(f"Environment variable '{api_key_env}' is empty or not set on this host.")

        if ptype == "gemini":
            if not api_key:
                raise ValueError("Set `api_key_env` with a valid API key env var to fetch Gemini models.")
            return await self.fetch_available_models(
                provider_type="gemini_native",
                api_key=api_key,
                timeout_sec=timeout_sec,
            )

        if ptype in {"anthropic_compatible", "anthropic"}:
            norm_base = normalize_base_url(base_url) or ANTHROPIC_DEFAULT_BASE_URL
            headers: dict[str, str] = {
                "Accept": "application/json",
                "anthropic-version": "2023-06-01",
                **extra_headers,
            }
            if api_key:
                headers["x-api-key"] = api_key
            async with self._make_async_client(timeout_sec) as client:
                resp = await client.get(f"{norm_base}/models", headers=headers)
                resp.raise_for_status()
                payload = resp.json()
            return self._parse_models_list_payload(payload)

        if ptype in {"openai_compatible", "openai_compat"}:
            return await self.fetch_available_models(
                provider_type="openai_compat",
                base_url=base_url,
                api_key=api_key,
                extra_headers=extra_headers,
                timeout_sec=timeout_sec,
            )

        raise ValueError(f"Unsupported provider protocol '{ptype}'.")

    async def verify_router_model(
        self, model_id: str, *, force: bool = False
    ) -> dict[str, Any]:
        """Run a 1-letter smoke test for one configured Pool Router model."""
        if self.pool_router is None:
            raise ValueError("Pool router is not active.")
        return await self.pool_router.probe_model(model_id, force=force)

    async def verify_router_provider_models(
        self, provider_id: str | None = None, *, force: bool = False
    ) -> dict[str, Any]:
        """Verify all untested configured models (optionally scoped to one provider)."""
        if self.pool_router is None:
            raise ValueError("Pool router is not active.")
        return await self.pool_router.verify_untested_models(
            provider_id=provider_id, force=force
        )

    async def probe_discovered_provider_models(
        self,
        provider_id: str,
        models: list[str],
        *,
        force: bool = False,
    ) -> list[dict[str, Any]]:
        """Run capped (<=10) 1-letter smoke probes against discovered models on a provider."""
        if self.pool_router is None:
            raise ValueError("Pool router is not active.")
        clean_names = list(dict.fromkeys(str(m or "").strip() for m in models if str(m or "").strip()))[:10]
        sem = asyncio.Semaphore(2)

        async def _probe_one(mname: str) -> dict[str, Any]:
            async with sem:
                return await self.pool_router.probe_raw_model(  # type: ignore[union-attr]
                    provider_id, mname, force=force
                )

        return list(await asyncio.gather(*[_probe_one(m) for m in clean_names]))

    # ---- Pool-driven cadence (only when no local OpenAI-compatible provider is enabled) ----

    def pool_cadence_active(self) -> bool:
        """True when the config-driven `pulse` pool (not a local LLM) is driving the brain cadence."""
        if self.pool_router is None:
            return False
        if any(p.enabled and p.provider_type == "openai_compat" for p in self._providers):
            return False
        if "pulse" not in self.pool_router.config.pools:
            return False
        return self.pool_router.has_configured_credentials("pulse")

    def get_pool_refresh_minutes(self) -> int | None:
        if not self.pool_cadence_active() or self.pool_router is None:
            return None
        return self.pool_router.suggested_pulse_interval_minutes("pulse")

    def get_pool_smart_interval_minutes(self) -> int | None:
        if not self.pool_cadence_active() or self.pool_router is None:
            return None
        if "smart" not in self.pool_router.config.pools:
            return None
        if not self.pool_router.has_configured_credentials("smart"):
            return None
        return max(1, int(self.pool_router.config.scheduler.smart_interval_minutes))

    def get_pool_reflection_cycles(self, refresh_minutes: int, default_cycles: int) -> int:
        """Keep reflection time-based (~`reflection_target_minutes`) so fast cadences don't drain `smart` quota."""
        if not self.pool_cadence_active() or self.pool_router is None:
            return default_cycles
        target = int(self.pool_router.config.scheduler.reflection_target_minutes)
        return max(int(default_cycles), int(round(target / max(1, refresh_minutes))))

    def get_pool_evolution_time(self, local_tz: Any) -> tuple[int, int] | None:
        if not self.pool_cadence_active() or self.pool_router is None:
            return None
        try:
            return self.pool_router.local_evolution_time(local_tz)
        except Exception as exc:
            logger.debug("Pool evolution window unavailable: %s", exc)
            return None

    def add_provider(self, req: ModelProviderCreateRequest) -> ModelProviderConfig:
        slug = re.sub(r"[^a-z0-9]+", "_", req.name.lower()).strip("_")[:24] or "provider"
        pid = f"{slug}_{uuid.uuid4().hex[:6]}"
        base_url = (
            normalize_openai_base_url(req.base_url)
            if req.base_url.strip()
            else (GEMINI_OPENAI_COMPAT_BASE_URL if req.provider_type == "gemini_native" else "")
        )
        if req.provider_type == "openai_compat" and not base_url:
            raise ValueError("Base URL is required for OpenAI-compatible providers.")

        target_prio = req.priority if req.priority is not None else (len(self._providers) + 1)
        provider = ModelProviderConfig(
            id=pid,
            name=req.name.strip(),
            provider_type=req.provider_type,
            base_url=base_url,
            api_key=req.api_key.strip(),
            model=req.model.strip(),
            timeout_sec=float(req.timeout_sec),
            enabled=bool(req.enabled),
            priority=max(1, target_prio),
        )
        insert_idx = min(len(self._providers), max(0, provider.priority - 1))
        self._providers.insert(insert_idx, provider)
        for idx, p in enumerate(self._providers, start=1):
            p.priority = idx
        self._save()
        self._health[pid] = _ProviderHealth(status="idle" if provider.enabled else "disabled")
        return provider

    def update_provider(
        self, provider_id: str, req: ModelProviderUpdateRequest
    ) -> ModelProviderConfig:
        prov = self.get_provider(provider_id)
        if req.name is not None:
            prov.name = req.name.strip()
        if req.provider_type is not None:
            prov.provider_type = req.provider_type
        if req.base_url is not None:
            prov.base_url = normalize_openai_base_url(req.base_url)
        if req.clear_api_key:
            prov.api_key = ""
        elif req.api_key is not None and req.api_key.strip() != "":
            prov.api_key = req.api_key.strip()
        if req.model is not None:
            prov.model = req.model.strip()
        if req.timeout_sec is not None:
            prov.timeout_sec = float(req.timeout_sec)
        if req.enabled is not None:
            prov.enabled = bool(req.enabled)

        if prov.provider_type == "openai_compat" and not prov.base_url:
            raise ValueError("Base URL is required for OpenAI-compatible providers.")
        if prov.provider_type == "gemini_native" and not prov.base_url:
            prov.base_url = GEMINI_OPENAI_COMPAT_BASE_URL

        if req.priority is not None:
            self._providers = [p for p in self._providers if p.id != provider_id]
            idx = min(len(self._providers), max(0, int(req.priority) - 1))
            self._providers.insert(idx, prov)

        for idx, p in enumerate(self._providers, start=1):
            p.priority = idx
        self._save()

        # Reset cooldown on edit/toggle so updated settings take effect immediately
        self._health[provider_id] = _ProviderHealth(status="idle" if prov.enabled else "disabled")
        return prov

    def delete_provider(self, provider_id: str) -> None:
        before = len(self._providers)
        self._providers = [p for p in self._providers if p.id != provider_id]
        if len(self._providers) == before:
            raise KeyError(f"Unknown model provider: {provider_id!r}")
        self._health.pop(provider_id, None)
        if self._active_provider_id == provider_id:
            self._active_provider_id = None
        for idx, p in enumerate(self._providers, start=1):
            p.priority = idx
        self._save()

    def move_provider(self, provider_id: str, direction: str) -> list[ModelProviderConfig]:
        idx = next((i for i, p in enumerate(self._providers) if p.id == provider_id), None)
        if idx is None:
            raise KeyError(f"Unknown model provider: {provider_id!r}")
        if direction == "up" and idx > 0:
            self._providers[idx - 1], self._providers[idx] = (
                self._providers[idx],
                self._providers[idx - 1],
            )
        elif direction == "down" and idx < len(self._providers) - 1:
            self._providers[idx + 1], self._providers[idx] = (
                self._providers[idx],
                self._providers[idx + 1],
            )
        for i, p in enumerate(self._providers, start=1):
            p.priority = i
        self._save()
        return list(self._providers)

    def reorder_providers(self, ordered_ids: list[str]) -> list[ModelProviderConfig]:
        by_id = {p.id: p for p in self._providers}
        reordered: list[ModelProviderConfig] = []
        seen: set[str] = set()
        for pid in ordered_ids:
            if pid in by_id and pid not in seen:
                reordered.append(by_id[pid])
                seen.add(pid)
        for p in self._providers:
            if p.id not in seen:
                reordered.append(p)
        self._providers = reordered
        for i, p in enumerate(self._providers, start=1):
            p.priority = i
        self._save()
        return list(self._providers)

    # ---- Health & Circuit Breaker ----

    def is_in_cooldown(self, provider_id: str) -> bool:
        h = self._health.get(provider_id)
        if h is None:
            return False
        return time.monotonic() < h.cooldown_until

    def cooldown_remaining_sec(self, provider_id: str) -> int:
        h = self._health.get(provider_id)
        if h is None:
            return 0
        rem = h.cooldown_until - time.monotonic()
        return max(0, int(rem))

    def _mark_success(self, provider: ModelProviderConfig, latency_ms: int) -> None:
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        h = self._health.setdefault(provider.id, _ProviderHealth())
        h.status = "online"
        h.cooldown_until = 0.0
        h.consecutive_failures = 0
        h.last_latency_ms = latency_ms
        h.last_error = None
        h.last_checked_iso = now_iso
        h.last_probe_ok_mono = time.monotonic()
        self._active_provider_id = provider.id
        self._active_provider_name = provider.name
        self._active_model = provider.model
        self._using_fallback = False

    def _mark_failure(self, provider: ModelProviderConfig, error: str, *, cooldown: bool = True) -> None:
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        h = self._health.setdefault(provider.id, _ProviderHealth())
        h.consecutive_failures += 1
        eff_cooldown = (
            classify_failure_cooldown(error, h.consecutive_failures, self.cooldown_seconds)
            if cooldown
            else 0.0
        )
        h.status = "cooldown" if cooldown else "offline"
        h.cooldown_until = (time.monotonic() + eff_cooldown) if cooldown else 0.0
        h.last_error = error[:220]
        h.last_checked_iso = now_iso
        h.last_probe_ok_mono = 0.0

    def mark_fallback_active(self, label: str = "On-Device Autonomous Soul") -> None:
        self._using_fallback = True
        self._active_provider_id = None
        self._active_provider_name = label
        self._active_model = "autonomous-soul"

    def clear_all_cooldowns(self) -> None:
        for p in self._providers:
            h = self._health.setdefault(p.id, _ProviderHealth())
            h.cooldown_until = 0.0
            h.consecutive_failures = 0
            h.status = "idle" if p.enabled else "disabled"

    def get_active_provider(self) -> ModelProviderConfig | None:
        """Return currently active provider, or the highest-priority enabled non-cooldown provider."""
        if not self._using_fallback and self._active_provider_id:
            for p in self._providers:
                if p.id == self._active_provider_id and p.enabled:
                    return p
        ordered = sorted(
            (p for p in self._providers if p.enabled and not self.is_in_cooldown(p.id)),
            key=lambda p: (p.priority, p.id),
        )
        return ordered[0] if ordered else None

    def get_pool_budget(self, pool: str = "pulse") -> PoolBudget:
        """Return configured per-pool prompt/token budget (single source of truth)."""
        if self.pool_router is not None:
            return self.pool_router.get_pool_budget(pool)
        return DEFAULT_POOL_BUDGETS.get(pool, PoolBudget())

    def get_evolution_interval_hours(self) -> int:
        if self.pool_router is not None:
            return int(self.pool_router.config.scheduler.evolution_interval_hours)
        return 24

    def get_active_brain_info(self) -> dict[str, Any]:
        cadence_min = self.get_pool_refresh_minutes() or int(self.settings.refresh_interval_minutes)
        if not self._using_fallback and self._active_provider_name:
            return {
                "mode": "llm",
                "provider_id": self._active_provider_id,
                "provider_name": self._active_provider_name,
                "model": self._active_model,
                "cadence_minutes": cadence_min,
                "banner": f"Active Brain: {self._active_provider_name} [{self._active_model}] ({cadence_min}m)",
            }
        return {
            "mode": "fallback",
            "provider_id": None,
            "provider_name": "On-Device Autonomous Soul",
            "model": self._active_model or "autonomous-soul",
            "cadence_minutes": int(self.settings.refresh_interval_minutes),
            "banner": "Fallback: On-Device Autonomous Soul",
        }

    def serialize_provider(self, provider: ModelProviderConfig) -> dict[str, Any]:
        h = self._health.setdefault(provider.id, _ProviderHealth())
        rem = self.cooldown_remaining_sec(provider.id)
        if not provider.enabled:
            effective_status = "disabled"
        elif rem > 0:
            effective_status = "cooldown"
        else:
            effective_status = h.status if h.status != "cooldown" else "idle"

        return {
            "id": provider.id,
            "name": provider.name,
            "provider_type": provider.provider_type,
            "base_url": provider.base_url,
            "has_api_key": bool(provider.api_key.strip()),
            "api_key_masked": mask_api_key(provider.api_key),
            "model": provider.model,
            "timeout_sec": provider.timeout_sec,
            "enabled": provider.enabled,
            "priority": provider.priority,
            "status": effective_status,
            "cooldown_remaining_sec": rem,
            "last_latency_ms": h.last_latency_ms,
            "last_error": h.last_error,
            "last_checked_iso": h.last_checked_iso,
            "is_active": (not self._using_fallback and self._active_provider_id == provider.id),
        }

    def get_chain_payload(self) -> dict[str, Any]:
        return {
            "active_brain": self.get_active_brain_info(),
            "cooldown_seconds": int(self.cooldown_seconds),
            "providers": [self.serialize_provider(p) for p in self._providers],
            "pool_router": self.get_pool_router_status(),
            "fallback_tier": {
                "name": "On-Device Autonomous Soul",
                "model": "autonomous-soul",
                "enabled": True,
                "always_active": True,
                "description": "Built-in local memory, offline caption deck, and cabin-fever survival engine.",
            },
        }

    def _make_async_client(self, timeout_sec: float) -> httpx.AsyncClient:
        if self._http_transport is not None:
            return httpx.AsyncClient(timeout=timeout_sec, transport=self._http_transport)
        return httpx.AsyncClient(timeout=timeout_sec)

    # ---- Discovery & Ping Probes ----

    @staticmethod
    def _parse_models_list_payload(payload: Any) -> list[str]:
        models: list[str] = []
        if isinstance(payload, dict):
            for entry in payload.get("data", []):
                if isinstance(entry, dict) and entry.get("id"):
                    models.append(str(entry["id"]).strip())
            for entry in payload.get("models", []):
                if isinstance(entry, dict):
                    mid = entry.get("id") or entry.get("name")
                    if mid:
                        models.append(str(mid).strip())
        elif isinstance(payload, list):
            for entry in payload:
                if isinstance(entry, dict) and entry.get("id"):
                    models.append(str(entry["id"]).strip())
                elif isinstance(entry, str):
                    models.append(entry.strip())
        return sorted({m for m in models if m})

    async def fetch_available_models(
        self,
        *,
        provider_type: str,
        base_url: str = "",
        api_key: str = "",
        provider_id: str | None = None,
        extra_headers: dict[str, str] | None = None,
        timeout_sec: float = 5.0,
    ) -> list[str]:
        """Query `<base_url>/models` (or Gemini native models list) to populate UI dropdowns."""
        effective_key = (api_key or "").strip()
        if not effective_key and provider_id:
            try:
                effective_key = self.get_provider(provider_id).api_key.strip()
            except KeyError:
                pass

        if provider_type == "gemini_native":
            if not effective_key:
                raise ValueError("API key is required to fetch Gemini models.")
            url = f"{GEMINI_NATIVE_API_BASE}/models"
            async with self._make_async_client(timeout_sec) as client:
                resp = await client.get(url, params={"key": effective_key})
                resp.raise_for_status()
                data = resp.json()
            names: list[str] = []
            for m in data.get("models", []):
                methods = m.get("supportedGenerationMethods") or []
                if methods and "generateContent" not in methods:
                    continue
                raw_name = str(m.get("name", ""))
                if raw_name.startswith("models/"):
                    raw_name = raw_name[len("models/") :]
                if raw_name:
                    names.append(raw_name)
            return sorted(set(names))

        norm_base = normalize_openai_base_url(base_url)
        if not norm_base:
            raise ValueError("Base URL is required to fetch OpenAI-compatible models.")

        headers: dict[str, str] = {"Accept": "application/json", **(extra_headers or {})}
        if effective_key:
            headers["Authorization"] = f"Bearer {effective_key}"

        async with self._make_async_client(timeout_sec) as client:
            resp = await client.get(f"{norm_base}/models", headers=headers)
            if resp.status_code == 404 and not norm_base.endswith("/v1"):
                # Helpful fallback for raw Ollama host URLs like http://host.docker.internal:11434
                alt = await client.get(f"{norm_base}/v1/models", headers=headers)
                if alt.is_success:
                    resp = alt
                else:
                    tags = await client.get(f"{norm_base}/api/tags", headers=headers)
                    if tags.is_success:
                        tag_data = tags.json()
                        return sorted(
                            {
                                str(item.get("name", "")).strip()
                                for item in tag_data.get("models", [])
                                if item.get("name")
                            }
                        )
            resp.raise_for_status()
            payload = resp.json()

        return self._parse_models_list_payload(payload)

    async def _fast_probe_openai(self, provider: ModelProviderConfig) -> tuple[bool, int, str | None]:
        """Fast 1.5s GET /models reachability probe so sleeping local hosts never stall the loop."""
        norm_base = normalize_openai_base_url(provider.base_url)
        if not norm_base:
            return False, 0, "Missing base URL"

        headers: dict[str, str] = {"Accept": "application/json"}
        if provider.api_key.strip():
            headers["Authorization"] = f"Bearer {provider.api_key.strip()}"

        t0 = time.perf_counter()
        try:
            async with self._make_async_client(self.probe_timeout_seconds) as client:
                resp = await client.get(f"{norm_base}/models", headers=headers)
            latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
            if resp.status_code in (401, 403):
                return False, latency_ms, f"Auth rejected (HTTP {resp.status_code})"
            if resp.status_code >= 500:
                return False, latency_ms, f"Server error (HTTP {resp.status_code})"
            # 200 or 404/405 both confirm the host is awake and accepting HTTP
            return True, latency_ms, None
        except Exception as exc:
            latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
            return False, latency_ms, f"Probe failed ({type(exc).__name__}): {exc}"

    async def ping_provider(self, provider_id: str) -> dict[str, Any]:
        """Actively test reachability and measure real-time latency for one provider row."""
        provider = self.get_provider(provider_id)
        t0 = time.perf_counter()
        models_found: list[str] = []
        try:
            if provider.provider_type == "gemini_native":
                if not provider.api_key.strip():
                    raise ValueError("Missing Gemini API key")
                url = f"{GEMINI_NATIVE_API_BASE}/models/{provider.model}"
                async with self._make_async_client(min(5.0, provider.timeout_sec)) as client:
                    resp = await client.get(url, params={"key": provider.api_key.strip()})
                    if resp.status_code == 404:
                        # Check general API connectivity + model list so we give an actionable message
                        list_resp = await client.get(
                            f"{GEMINI_NATIVE_API_BASE}/models",
                            params={"key": provider.api_key.strip()},
                        )
                        list_resp.raise_for_status()
                        raise ValueError(f"Model '{provider.model}' not found on Gemini API (HTTP 404)")
                    resp.raise_for_status()
                latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
                h = self._health.setdefault(provider.id, _ProviderHealth())
                h.status = "online" if provider.enabled else "disabled"
                h.cooldown_until = 0.0
                h.last_latency_ms = latency_ms
                h.last_error = None
                h.last_checked_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
                h.last_probe_ok_mono = time.monotonic()
                return {
                    "ok": True,
                    "latency_ms": latency_ms,
                    "status": h.status,
                    "error": None,
                    "models_count": 1,
                    "provider": self.serialize_provider(provider),
                }

            # OpenAI-compatible ping
            norm_base = normalize_openai_base_url(provider.base_url)
            headers: dict[str, str] = {"Accept": "application/json"}
            if provider.api_key.strip():
                headers["Authorization"] = f"Bearer {provider.api_key.strip()}"
            async with self._make_async_client(min(5.0, provider.timeout_sec)) as client:
                resp = await client.get(f"{norm_base}/models", headers=headers)
                resp.raise_for_status()
                body = resp.json()
                if isinstance(body, dict) and isinstance(body.get("data"), list):
                    models_found = [str(m.get("id", "")) for m in body["data"] if isinstance(m, dict)]
            latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
            h = self._health.setdefault(provider.id, _ProviderHealth())
            h.status = "online" if provider.enabled else "disabled"
            h.cooldown_until = 0.0
            h.last_latency_ms = latency_ms
            h.last_error = None
            h.last_checked_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
            h.last_probe_ok_mono = time.monotonic()
            return {
                "ok": True,
                "latency_ms": latency_ms,
                "status": h.status,
                "error": None,
                "models_count": len(models_found),
                "provider": self.serialize_provider(provider),
            }
        except Exception as exc:
            latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
            err_msg = f"{type(exc).__name__}: {exc}"
            self._mark_failure(provider, err_msg, cooldown=True)
            return {
                "ok": False,
                "latency_ms": latency_ms,
                "status": "cooldown" if provider.enabled else "disabled",
                "error": err_msg[:220],
                "models_count": 0,
                "provider": self.serialize_provider(provider),
            }

    # ---- Provider Invocation Adapters ----

    def _get_genai_client(self, api_key: str) -> Any:
        key = api_key.strip()
        if key not in self._genai_clients:
            from google import genai
            from google.genai import types

            http_kw: dict[str, Any] = {}
            if hasattr(types, "HttpRetryOptions"):
                http_kw["retry_options"] = types.HttpRetryOptions(attempts=1)
            if http_kw and hasattr(types, "HttpOptions"):
                self._genai_clients[key] = genai.Client(
                    api_key=key,
                    http_options=types.HttpOptions(**http_kw),
                )
            else:
                self._genai_clients[key] = genai.Client(api_key=key)
        return self._genai_clients[key]

    async def _invoke_gemini_native(
        self,
        provider: ModelProviderConfig,
        schema_cls: type[TModel],
        *,
        system_instruction: str,
        user_prompt: str,
        temperature: float,
        max_output_tokens: int,
        timeout_sec: float,
        image_bytes: bytes | None = None,
        image_mime: str = "image/png",
    ) -> TModel:
        if not provider.api_key.strip():
            raise ValueError("Gemini API key is empty")
        from google.genai import types

        client = self._get_genai_client(provider.api_key)
        contents: Any = user_prompt
        if image_bytes is not None:
            contents = [user_prompt, types.Part.from_bytes(data=image_bytes, mime_type=image_mime)]

        safe_schema = gemini_safe_json_schema(schema_cls)
        cfg_kwargs: dict[str, Any] = {
            "system_instruction": system_instruction,
            "response_mime_type": "application/json",
            "response_schema": safe_schema,
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
        }
        if hasattr(types, "HttpOptions"):
            http_kw: dict[str, Any] = {"timeout": max(10000, int(float(timeout_sec) * 1000))}
            if hasattr(types, "HttpRetryOptions"):
                http_kw["retry_options"] = types.HttpRetryOptions(attempts=1)
            cfg_kwargs["http_options"] = types.HttpOptions(**http_kw)
        if hasattr(types, "AutomaticFunctionCallingConfig"):
            cfg_kwargs["automatic_function_calling"] = types.AutomaticFunctionCallingConfig(
                disable=True
            )
        coro = asyncio.to_thread(
            client.models.generate_content,
            model=provider.model,
            contents=contents,
            config=types.GenerateContentConfig(**cfg_kwargs),
        )
        response = await asyncio.wait_for(coro, timeout=timeout_sec)
        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, schema_cls):
            return parsed
        if isinstance(parsed, dict):
            return schema_cls.model_validate(parsed)
        raw_text = (getattr(response, "text", None) or "").strip()
        data = extract_json_object(raw_text)
        return schema_cls.model_validate(data)

    async def _invoke_openai_compat(
        self,
        provider: ModelProviderConfig,
        schema_cls: type[TModel],
        *,
        system_instruction: str,
        user_prompt: str,
        temperature: float,
        max_output_tokens: int,
        timeout_sec: float,
    ) -> TModel:
        norm_base = normalize_openai_base_url(provider.base_url)
        if not norm_base:
            raise ValueError("OpenAI-compatible base_url is empty")

        # Fast 1.5s reachability probe unless probed OK very recently
        h = self._health.setdefault(provider.id, _ProviderHealth())
        if (time.monotonic() - h.last_probe_ok_mono) > PROBE_CACHE_TTL_SECONDS:
            ok, _, probe_err = await self._fast_probe_openai(provider)
            if not ok:
                raise ConnectionError(probe_err or "Fast probe failed")
            h.last_probe_ok_mono = time.monotonic()

        schema_json = json.dumps(schema_cls.model_json_schema(), ensure_ascii=True)
        sys_prompt = (
            f"{system_instruction.strip()}\n\n"
            f"IMPORTANT: Respond ONLY with a single valid JSON object matching this JSON Schema "
            f"(no markdown fences, no commentary):\n{schema_json}"
        )

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if provider.api_key.strip():
            headers["Authorization"] = f"Bearer {provider.api_key.strip()}"

        payload: dict[str, Any] = {
            "model": provider.model,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_output_tokens,
            "response_format": {"type": "json_object"},
        }

        async with self._make_async_client(timeout_sec) as client:
            resp = await client.post(f"{norm_base}/chat/completions", headers=headers, json=payload)
            if resp.status_code in (400, 422) and "response_format" in payload:
                # Some minimal OpenAI-compatible servers reject response_format; retry cleanly once
                payload_retry = dict(payload)
                payload_retry.pop("response_format", None)
                resp = await client.post(
                    f"{norm_base}/chat/completions", headers=headers, json=payload_retry
                )
            resp.raise_for_status()
            body = resp.json()

        choices = body.get("choices") or []
        if not choices:
            raise ValueError("OpenAI-compatible response contained no choices")
        msg = choices[0].get("message") or {}
        content = msg.get("content") or ""
        if isinstance(content, list):
            content = "".join(
                str(part.get("text", "")) for part in content if isinstance(part, dict)
            )
        data = extract_json_object(str(content))
        return schema_cls.model_validate(data)

    # ---- Unified Pool + Priority Failover Entrypoints ----

    async def generate(
        self,
        prompt: str,
        *,
        pool: str = "pulse",
        system_prompt: str = "",
        temperature: float = 0.85,
        max_output_tokens: int = 260,
        timeout_override: float | None = None,
        image_bytes: bytes | None = None,
        image_mime: str = "image/png",
        prompt_builder: Callable[[int], str] | None = None,
    ) -> str | None:
        """Plain-text generation routed through the config-driven pool router."""
        if self.pool_router is None or not self.pool_router.has_configured_credentials(pool):
            return None
        try:
            resp = await self.pool_router.generate(
                prompt,
                pool=pool,
                system_prompt=system_prompt,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                timeout_sec=timeout_override,
                image_bytes=image_bytes,
                image_mime=image_mime,
                prompt_builder=prompt_builder,
            )
            self._active_provider_id = f"pool:{resp.provider_id}"
            self._active_provider_name = f"{resp.provider_id} ({resp.resolved_pool})"
            self._active_model = resp.model_id
            self._using_fallback = False
            return resp.text
        except RouterExhaustedError as exc:
            logger.warning("Pool router exhausted for plain generate (pool='%s'): %s", pool, exc)
            return None

    def get_last_pool_error(self, pool: str) -> str | None:
        return self._last_pool_errors.get(pool)

    async def _try_pool_router_structured(
        self,
        schema_cls: type[TModel],
        *,
        pool: str,
        system_instruction: str,
        user_prompt: str,
        temperature: float,
        max_output_tokens: int,
        timeout_override: float | None,
        image_bytes: bytes | None,
        image_mime: str,
        prompt_builder: Callable[[int], str] | None = None,
    ) -> LLMCompletionResult | None:
        if self.pool_router is None:
            return None
        if self._providers and not any(p.enabled for p in self._providers):
            return None
        eff_pool = (
            pool
            if pool in self.pool_router.config.pools
            else ("pulse" if "pulse" in self.pool_router.config.pools else next(iter(self.pool_router.config.pools), ""))
        )
        if not eff_pool or not self.pool_router.has_configured_credentials(eff_pool):
            return None
        try:
            resp = await self.pool_router.generate_structured(
                schema_cls,
                pool=eff_pool,
                system_instruction=system_instruction,
                user_prompt=user_prompt,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                timeout_sec=timeout_override,
                image_bytes=image_bytes,
                image_mime=image_mime,
                prompt_builder=prompt_builder,
            )
            self._last_pool_errors.pop(eff_pool, None)
            self._last_pool_errors.pop(pool, None)
            self._active_provider_id = f"pool:{resp.provider_id}"
            self._active_provider_name = f"{resp.provider_id} ({resp.resolved_pool})"
            self._active_model = resp.model_id
            self._using_fallback = False
            return LLMCompletionResult(
                parsed=resp.parsed,
                provider_id=f"pool:{resp.provider_id}",
                provider_name=f"{resp.provider_id} ({resp.resolved_pool})",
                provider_type=resp.provider_type,
                model=resp.model_id,
                latency_ms=resp.latency_ms,
            )
        except RouterExhaustedError as exc:
            self._last_pool_errors[eff_pool] = str(exc)
            self._last_pool_errors[pool] = str(exc)
            logger.warning("Config-driven LLMRouter exhausted for pool '%s': %s", eff_pool, exc)
            return None

    async def generate_structured(
        self,
        schema_cls: type[TModel],
        *,
        system_instruction: str,
        user_prompt: str,
        temperature: float = 0.85,
        max_output_tokens: int = 260,
        timeout_override: float | None = None,
        image_bytes: bytes | None = None,
        image_mime: str = "image/png",
        pool: str | None = None,
        prompt_builder: Callable[[int], str] | None = None,
    ) -> LLMCompletionResult | None:
        """Route across local/priority providers and the config-driven pool router with circuit-breaker failover."""
        target_pool = pool or "pulse"
        legacy_errors: list[str] = []
        ordered = sorted(
            (p for p in self._providers if p.enabled),
            key=lambda p: (p.priority, p.id),
        )
        local_openai = [p for p in ordered if p.provider_type == "openai_compat"]
        other_providers = [p for p in ordered if p.provider_type != "openai_compat"]

        # 1. Try any enabled local/custom OpenAI-compatible providers in models_chain.json first
        for provider in local_openai:
            if self.is_in_cooldown(provider.id):
                continue
            eff_timeout = float(
                min(provider.timeout_sec, timeout_override)
                if timeout_override is not None
                else provider.timeout_sec
            )
            t0 = time.perf_counter()
            try:
                parsed = await self._invoke_openai_compat(
                    provider,
                    schema_cls,
                    system_instruction=system_instruction,
                    user_prompt=user_prompt,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                    timeout_sec=eff_timeout,
                )
                latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
                self._last_pool_errors.pop(target_pool, None)
                self._mark_success(provider, latency_ms)
                return LLMCompletionResult(
                    parsed=parsed,
                    provider_id=provider.id,
                    provider_name=provider.name,
                    provider_type=provider.provider_type,
                    model=provider.model,
                    latency_ms=latency_ms,
                )
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
                legacy_errors.append(f"{provider.name} [{provider.model}]: {err_msg}")
                logger.warning(
                    "Provider '%s' (%s, priority %d) failed; entering cooldown: %s",
                    provider.name,
                    provider.model,
                    provider.priority,
                    err_msg,
                )
                self._mark_failure(provider, err_msg, cooldown=True)

        # 2. Route through the config-driven pool router (round-robin, TPM guard, 429 RPD/RPM breaker, fallback_pool)
        pool_router_handled = False
        if self.pool_router is not None and not (
            self._providers and not any(p.enabled for p in self._providers)
        ):
            eff_pool = (
                target_pool
                if target_pool in self.pool_router.config.pools
                else (
                    "pulse"
                    if "pulse" in self.pool_router.config.pools
                    else next(iter(self.pool_router.config.pools), "")
                )
            )
            pool_router_handled = bool(
                eff_pool and self.pool_router.has_configured_credentials(eff_pool)
            )

        pool_result = await self._try_pool_router_structured(
            schema_cls,
            pool=target_pool,
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            timeout_override=timeout_override,
            image_bytes=image_bytes,
            image_mime=image_mime,
            prompt_builder=prompt_builder,
        )
        if pool_result is not None:
            return pool_result

        # 3. Fallback to any remaining legacy chain providers ONLY when pool router is disabled or unconfigured
        if pool_router_handled:
            other_providers = []
        for provider in other_providers:
            if self.is_in_cooldown(provider.id):
                logger.debug(
                    "Skipping provider '%s' (priority %d): in cooldown for %ds",
                    provider.name,
                    provider.priority,
                    self.cooldown_remaining_sec(provider.id),
                )
                continue

            eff_timeout = float(
                min(provider.timeout_sec, timeout_override)
                if timeout_override is not None
                else provider.timeout_sec
            )
            t0 = time.perf_counter()
            try:
                parsed = await self._invoke_gemini_native(
                    provider,
                    schema_cls,
                    system_instruction=system_instruction,
                    user_prompt=user_prompt,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                    timeout_sec=eff_timeout,
                    image_bytes=image_bytes,
                    image_mime=image_mime,
                )
                latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
                self._last_pool_errors.pop(target_pool, None)
                self._mark_success(provider, latency_ms)
                return LLMCompletionResult(
                    parsed=parsed,
                    provider_id=provider.id,
                    provider_name=provider.name,
                    provider_type=provider.provider_type,
                    model=provider.model,
                    latency_ms=latency_ms,
                )
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
                legacy_errors.append(f"{provider.name} [{provider.model}]: {err_msg}")
                logger.warning(
                    "Provider '%s' (%s, priority %d) failed; entering %ds cooldown: %s",
                    provider.name,
                    provider.model,
                    provider.priority,
                    int(self.cooldown_seconds),
                    err_msg,
                )
                self._mark_failure(provider, err_msg, cooldown=True)

        if target_pool not in self._last_pool_errors and legacy_errors:
            self._last_pool_errors[target_pool] = "; ".join(legacy_errors[-4:])
        if pool != "evolution":
            self.mark_fallback_active()
        return None
