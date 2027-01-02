"""Provider-agnostic, config-driven LLM router with pools, round-robin, TPM guard, and circuit breaker."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel

from app.core.llm_router.adapters import (
    LLMProviderAdapter,
    MissingCredentialsError,
    OpenAICompatibleAdapter,
    RateLimitError,
    TokenUsage,
    classify_rate_limit_kind,
    compact_json_schema,
    create_adapter,
    is_complex_json_schema,
    is_rate_limit_exception,
    is_transient_provider_error,
    parse_retry_after_seconds,
    resolve_api_key,
)
from app.core.llm_router.config import (
    LLMRouterConfig,
    ModelSpec,
    PoolBudget,
    PoolSpec,
    load_router_config,
)
from app.core.llm_router.state import RouterStateStore

logger = logging.getLogger(__name__)

TModel = TypeVar("TModel", bound=BaseModel)

POOL_THINKING_LEVELS: dict[str, str] = {
    "pulse": "MINIMAL",
    "smart": "LOW",
    "evolution": "LOW",
}


def _is_model_not_found_error(err_str: str) -> bool:
    """Return True when the upstream reports an invalid/non-existent model ID (HTTP 404)."""
    low = (err_str or "").lower()
    return "404" in low and any(
        tok in low for tok in ("not_found", "not found", "is not supported for generatecontent")
    )


class RouterExhaustedError(RuntimeError):
    """Raised when no model in the requested pool or its fallback chain can serve the request."""


@dataclass
class RouterResponse:
    """Normalized plain-text completion response returned by `LLMRouter.generate()`."""

    text: str
    requested_pool: str
    resolved_pool: str
    model_id: str
    model_name: str
    provider_id: str
    provider_type: str
    latency_ms: int
    remaining_rpd: int | None
    usage: dict[str, Any] | None = None
    prompt_fitted: bool = False


@dataclass
class RouterStructuredResponse:
    """Normalized Pydantic-validated response returned by `LLMRouter.generate_structured()`."""

    parsed: Any
    text: str
    requested_pool: str
    resolved_pool: str
    model_id: str
    model_name: str
    provider_id: str
    provider_type: str
    latency_ms: int
    remaining_rpd: int | None
    usage: dict[str, Any] | None = None
    prompt_fitted: bool = False


def _resolve_usage(
    usage_sink: TokenUsage,
    *,
    est_input_tokens: int,
    raw_text: str = "",
) -> TokenUsage:
    """Return provider-reported usage when present, otherwise a deterministic `chars // 4` estimate."""
    req_n = max(1, int(usage_sink.upstream_requests))
    if usage_sink.source == "provider" and usage_sink.total_tokens > 0:
        return TokenUsage(
            input_tokens=int(usage_sink.input_tokens),
            output_tokens=int(usage_sink.output_tokens),
            thought_tokens=int(usage_sink.thought_tokens),
            total_tokens=int(usage_sink.total_tokens),
            upstream_requests=req_n,
            source="provider",
        )
    in_est = max(1, int(est_input_tokens))
    out_est = max(1, len(raw_text) // 4) if raw_text else 0
    return TokenUsage(
        input_tokens=in_est,
        output_tokens=out_est,
        thought_tokens=0,
        total_tokens=in_est + out_est,
        upstream_requests=req_n,
        source="estimated",
    )


def estimate_input_tokens(
    prompt: str,
    system_prompt: str = "",
    *,
    image_bytes: bytes | None = None,
) -> int:
    """Lightweight deterministic token estimator (~4 chars/token + modest vision overhead)."""
    chars = len(prompt or "") + len(system_prompt or "")
    est = max(1, (chars + 3) // 4)
    if image_bytes:
        est += 512
    return est


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract a single JSON object from raw LLM output (handles markdown fences & <think> blocks)."""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("Empty model response")
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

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
                parsed = json.loads(text[start : idx + 1])
                if isinstance(parsed, dict):
                    return parsed
                break
    raise ValueError(f"Malformed JSON object in response: {text[:120]!r}")


class LLMRouter:
    """Generic config-driven router: pools, weighted round-robin, TPM guard & 429 circuit breaker."""

    def __init__(
        self,
        config: LLMRouterConfig,
        *,
        state_path: Path | None = None,
        adapters: Mapping[str, LLMProviderAdapter] | None = None,
        env: Mapping[str, str] | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config
        self.config_path: Path | None = None
        self.state = RouterStateStore(state_path=state_path)
        self._env = env
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._custom_adapters = dict(adapters or {})
        self._adapters: dict[str, LLMProviderAdapter] = {}

        for pid, pspec in config.providers.items():
            self._adapters[pid] = create_adapter(
                pspec,
                env=env,
                http_transport=http_transport,
                custom_adapters=self._custom_adapters,
                provider_id=pid,
            )

    @classmethod
    def from_file(
        cls,
        config_path: Path,
        *,
        state_path: Path | None = None,
        adapters: Mapping[str, LLMProviderAdapter] | None = None,
        env: Mapping[str, str] | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> "LLMRouter":
        cfg = load_router_config(config_path)
        inst = cls(
            cfg,
            state_path=state_path,
            adapters=adapters,
            env=env,
            http_transport=http_transport,
            clock=clock,
        )
        inst.config_path = config_path
        return inst

    def get_pool_budget(self, pool: str) -> PoolBudget:
        return self.config.effective_pool_budget(pool)

    def _now_utc(self) -> datetime:
        dt = self._clock()
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    def _provider_has_credentials(self, provider_id: str) -> bool:
        if provider_id in self._custom_adapters:
            return True
        pspec = self.config.providers.get(provider_id)
        if pspec is None:
            return False
        if pspec.type in self._custom_adapters:
            return True
        if not pspec.api_key_env.strip():
            # Keyless local OpenAI-compatible server (e.g., local Ollama)
            return bool(pspec.base_url.strip())
        return bool(resolve_api_key(pspec, self._env))

    def has_configured_credentials(self, pool: str | None = None) -> bool:
        """Return True if at least one enabled provider referenced by `pool` (or any pool) has credentials."""
        if pool is not None:
            pool_names = self._pool_chain(pool)
        else:
            pool_names = list(self.config.pools.keys())
        for pname in pool_names:
            pspec = self.config.pools.get(pname)
            if pspec is None:
                continue
            for mid in pspec.models:
                mspec = self.config.models.get(mid)
                if mspec is None or not mspec.enabled:
                    continue
                prov = self.config.providers.get(mspec.provider)
                if prov is not None and prov.enabled and self._provider_has_credentials(mspec.provider):
                    return True
        return False

    def pool_quota_ratio(self, pool: str) -> float:
        """Fraction (0..1) of daily RPD still available across enabled credentialed models in `pool`."""
        pspec = self.config.pools.get(pool)
        if pspec is None:
            return 0.0
        now_utc = self._now_utc()
        total = 0
        remaining = 0
        for mid in pspec.models:
            mspec = self.config.models.get(mid)
            if mspec is None or not mspec.enabled:
                continue
            prov = self.config.providers.get(mspec.provider)
            if prov is None or not prov.enabled or not self._provider_has_credentials(mspec.provider):
                continue
            policy = self.config.effective_reset_policy(mspec.provider)
            if mspec.rpd is None:
                if not self.state.is_exhausted(mid, rpd_limit=None, now_utc=now_utc, policy=policy):
                    return 1.0
                continue
            total += mspec.rpd
            rem = self.state.remaining_rpd(
                mid, rpd_limit=mspec.rpd, now_utc=now_utc, policy=policy
            )
            remaining += int(rem or 0)
        if total <= 0:
            return 0.0
        return max(0.0, min(1.0, remaining / total))

    def suggested_pulse_interval_minutes(self, pool: str = "pulse") -> int:
        """Quota-aware routine cadence: base interval, stretched as remaining daily quota shrinks."""
        sched = self.config.scheduler
        base = int(sched.pulse_interval_minutes)
        if not sched.adaptive_cadence:
            return base
        ratio = self.pool_quota_ratio(pool)
        if ratio >= 0.5:
            factor = 1
        elif ratio >= 0.25:
            factor = 2
        elif ratio >= 0.10:
            factor = 4
        else:
            factor = 8
        return max(1, min(int(sched.max_pulse_interval_minutes), base * factor))

    def local_evolution_time(self, local_tz: Any) -> tuple[int, int]:
        """Convert the scheduler's `evolution_window` (in scheduler tz, today) to `(hour, minute)` in `local_tz`."""
        from zoneinfo import ZoneInfo

        sched = self.config.scheduler
        window = sched.evolution_window
        hh, mm = (int(x) for x in window.split(":")) if ":" in window else (0, 5)
        src_tz = ZoneInfo(sched.timezone)
        now_src = self._now_utc().astimezone(src_tz)
        target_src = now_src.replace(hour=hh, minute=mm, second=0, microsecond=0)
        target_local = target_src.astimezone(local_tz)
        return target_local.hour, target_local.minute

    def _pool_chain(self, start_pool: str) -> list[str]:
        if start_pool not in self.config.pools:
            raise KeyError(f"Unknown LLM router pool: {start_pool!r}")
        chain: list[str] = []
        seen: set[str] = set()
        cur: str | None = start_pool
        while cur is not None and cur not in seen:
            seen.add(cur)
            chain.append(cur)
            cur = self.config.pools[cur].fallback_pool
        return chain

    @staticmethod
    def _build_weighted_ring(pool_spec: PoolSpec) -> list[str]:
        ring: list[str] = []
        for mid in pool_spec.models:
            weight = max(1, int(pool_spec.weights.get(mid, 1)))
            ring.extend([mid] * weight)
        return ring

    def _ordered_pool_candidates(self, pool_name: str) -> list[tuple[str, int]]:
        """Return deduplicated `(model_id, next_cursor)` pairs ordered by pool strategy."""
        pool_spec = self.config.pools[pool_name]
        strategy = self.config.effective_pool_strategy(pool_name)
        if strategy == "priority":
            ordered_prio: list[tuple[str, int]] = []
            seen_prio: set[str] = set()
            for mid in pool_spec.models:
                if mid not in seen_prio:
                    seen_prio.add(mid)
                    ordered_prio.append((mid, 0))
            return ordered_prio
        ring = self._build_weighted_ring(pool_spec)
        n = len(ring)
        if n == 0:
            return []
        start = self.state.get_pool_cursor(pool_name) % n
        ordered: list[tuple[str, int]] = []
        seen: set[str] = set()
        for offset in range(n):
            idx = (start + offset) % n
            mid = ring[idx]
            if mid not in seen:
                seen.add(mid)
                ordered.append((mid, (idx + 1) % n))
        return ordered

    def _check_model_non_token_eligibility(
        self,
        model_id: str,
        mspec: ModelSpec,
        *,
        now_utc: datetime,
    ) -> str | None:
        """Return skip reason string if `model_id` is unavailable regardless of prompt size."""
        pspec = self.config.providers[mspec.provider]
        if not pspec.enabled:
            return f"provider '{mspec.provider}' disabled"
        if not mspec.enabled:
            return "model disabled"
        if not self._provider_has_credentials(mspec.provider):
            return f"missing credentials ({pspec.api_key_env})"

        policy = self.config.effective_reset_policy(mspec.provider)
        if self.state.is_exhausted(model_id, rpd_limit=mspec.rpd, now_utc=now_utc, policy=policy):
            until = self.state.exhausted_until_iso(model_id, now_utc, policy) or "next reset"
            return f"RPD exhausted until {until}"

        if self.state.is_in_cooldown(model_id, now_utc, policy):
            rem = self.state.cooldown_remaining_sec(model_id, now_utc, policy)
            return f"in cooldown ({rem}s remaining)"

        if self.state.is_verification_failed(model_id):
            return "failed smoke test (re-test to re-enable)"

        req_m, _ = self.state.minute_usage(model_id, now_utc)
        if mspec.rpm is not None and req_m >= mspec.rpm:
            return f"local RPM cap reached ({req_m}/{mspec.rpm} in last 60s)"

        return None

    def _check_model_token_eligibility(
        self,
        model_id: str,
        mspec: ModelSpec,
        *,
        est_tokens: int,
        now_utc: datetime,
    ) -> str | None:
        """Return skip reason string if `est_tokens` exceeds `model_id`'s input or 60s TPM guard."""
        max_in = mspec.effective_max_input_tokens()
        if max_in is not None and est_tokens > max_in:
            return f"estimated input {est_tokens} tokens exceeds limit {max_in} (tpm={mspec.tpm})"

        _, tok_m = self.state.minute_usage(model_id, now_utc)
        if mspec.tpm is not None and tok_m > 0 and (tok_m + est_tokens) > mspec.tpm:
            return f"local TPM cap reached ({tok_m}+{est_tokens}/{mspec.tpm} in last 60s)"

        return None

    def _check_model_eligibility(
        self,
        model_id: str,
        mspec: ModelSpec,
        *,
        est_tokens: int,
        now_utc: datetime,
    ) -> str | None:
        """Return skip reason string if `model_id` cannot serve this request right now, else None."""
        skip = self._check_model_non_token_eligibility(model_id, mspec, now_utc=now_utc)
        if skip is not None:
            return skip
        return self._check_model_token_eligibility(
            model_id, mspec, est_tokens=est_tokens, now_utc=now_utc
        )

    async def _generate_impl(
        self,
        prompt: str,
        *,
        pool: str,
        system_prompt: str = "",
        temperature: float = 0.85,
        max_output_tokens: int = 260,
        image_bytes: bytes | None = None,
        image_mime: str = "image/png",
        response_schema: dict[str, Any] | None = None,
        timeout_sec: float | None = None,
        total_timeout_sec: float | None = None,
        validator: Callable[[str], Any] | None = None,
        prompt_builder: Callable[[int], str] | None = None,
        **kwargs: Any,
    ) -> tuple[RouterResponse, Any]:
        """Route a prompt through `pool` (with round-robin, adaptive fit, TPM guard, 429 breaker & fallback)."""
        pool_chain = self._pool_chain(pool)
        base_text_tokens = estimate_input_tokens(prompt, system_prompt, image_bytes=None)
        system_tokens = max(1, (len(system_prompt) + 3) // 4) if system_prompt else 0
        schema_tokens = (
            max(1, (len(compact_json_schema(response_schema)) + 3) // 4)
            if response_schema is not None
            else 0
        )
        fitted_cache: dict[int, str] = {}
        attempted_models: set[str] = set()
        errors: list[str] = []
        explicit_thinking = kwargs.pop("thinking_level", None)
        if total_timeout_sec is not None:
            eff_total_timeout = float(total_timeout_sec)
        elif pool == "evolution":
            eff_total_timeout = 240.0
        elif timeout_sec is not None:
            eff_total_timeout = max(float(timeout_sec) * 2.0, 22.0)
        else:
            eff_total_timeout = 35.0
        deadline = time.monotonic() + max(1.5, eff_total_timeout)
        deadline_exceeded = False

        for pool_idx, current_pool in enumerate(pool_chain):
            if deadline_exceeded:
                break
            if pool_idx > 0:
                logger.info(
                    "LLMRouter fallback transition: pool '%s' -> '%s' (requested='%s')",
                    pool_chain[pool_idx - 1],
                    current_pool,
                    pool,
                )

            has_fallback = pool_idx < len(pool_chain) - 1
            if total_timeout_sec is None and has_fallback:
                fallback_reserve = min(12.0, eff_total_timeout * 0.3)
                pool_deadline = deadline - fallback_reserve
            else:
                pool_deadline = deadline

            candidates = self._ordered_pool_candidates(current_pool)
            pool_thinking = explicit_thinking or POOL_THINKING_LEVELS.get(current_pool, "LOW")
            for model_id, next_cursor in candidates:
                if model_id in attempted_models:
                    continue

                pool_remaining = pool_deadline - time.monotonic()
                if pool_remaining < 1.5:
                    if total_timeout_sec is None and has_fallback:
                        logger.info(
                            "LLMRouter pool '%s' soft timeout budget reached; transitioning to fallback pool '%s' (%.1fs left)",
                            current_pool,
                            pool_chain[pool_idx + 1],
                            max(0.0, deadline - time.monotonic()),
                        )
                        errors.append(f"{current_pool}: pool timeout budget reached")
                        break
                    errors.append("wall-clock deadline reached")
                    deadline_exceeded = True
                    break

                mspec = self.config.models[model_id]
                pspec = self.config.providers[mspec.provider]
                policy = self.config.effective_reset_policy(mspec.provider)
                now_utc = self._now_utc()

                non_tok_skip = self._check_model_non_token_eligibility(
                    model_id, mspec, now_utc=now_utc
                )
                if non_tok_skip is not None:
                    logger.debug(
                        "LLMRouter skipping model '%s' (%s) in pool '%s': %s",
                        model_id,
                        mspec.provider,
                        current_pool,
                        non_tok_skip,
                    )
                    errors.append(f"{model_id}: skipped ({non_tok_skip})")
                    continue

                vision_tokens = (
                    512
                    if (
                        image_bytes is not None
                        and mspec.supports_vision
                        and pspec.type in {"gemini", "anthropic_compatible"}
                    )
                    else 0
                )
                model_schema_tokens = (
                    schema_tokens
                    if (
                        response_schema is not None
                        and (
                            pspec.type != "gemini"
                            or mspec.model_name.lower().startswith("gemma-")
                            or is_complex_json_schema(response_schema)
                        )
                    )
                    else 0
                )

                candidate_prompt = prompt
                candidate_est_tokens = base_text_tokens + vision_tokens + model_schema_tokens
                was_fitted = False
                if prompt_builder is not None:
                    fit_ceiling = mspec.effective_max_input_tokens()
                    _, tok_m = self.state.minute_usage(model_id, now_utc)
                    if mspec.tpm is not None:
                        output_reserve = min(int(max_output_tokens), int(mspec.tpm // 3))
                        tpm_safe = int((mspec.tpm - tok_m - output_reserve) * 0.80)
                        fit_ceiling = (
                            min(fit_ceiling, tpm_safe) if fit_ceiling is not None else tpm_safe
                        )
                    if fit_ceiling is not None and candidate_est_tokens > fit_ceiling:
                        overhead_tokens = system_tokens + vision_tokens + model_schema_tokens
                        allowed_prompt_tokens = fit_ceiling - overhead_tokens
                        if allowed_prompt_tokens >= 256:
                            if allowed_prompt_tokens in fitted_cache:
                                candidate_prompt = fitted_cache[allowed_prompt_tokens]
                            else:
                                try:
                                    built = prompt_builder(allowed_prompt_tokens)
                                    candidate_prompt = built if isinstance(built, str) and built else prompt
                                except Exception as exc:
                                    logger.warning(
                                        "LLMRouter prompt_builder failed for '%s' (allowed=%d): %s",
                                        model_id,
                                        allowed_prompt_tokens,
                                        exc,
                                    )
                                    candidate_prompt = prompt
                                fitted_cache[allowed_prompt_tokens] = candidate_prompt
                            orig_est_tokens = candidate_est_tokens
                            candidate_est_tokens = (
                                estimate_input_tokens(
                                    candidate_prompt, system_prompt, image_bytes=None
                                )
                                + vision_tokens
                                + model_schema_tokens
                            )
                            was_fitted = candidate_prompt != prompt
                            if was_fitted:
                                logger.info(
                                    "LLMRouter adaptive prompt fit for '%s' (pool='%s'): %d -> %d est tokens (ceiling=%d)",
                                    model_id,
                                    current_pool,
                                    orig_est_tokens,
                                    candidate_est_tokens,
                                    fit_ceiling,
                                )

                tok_skip = self._check_model_token_eligibility(
                    model_id, mspec, est_tokens=candidate_est_tokens, now_utc=now_utc
                )
                if tok_skip is not None:
                    logger.debug(
                        "LLMRouter skipping model '%s' (%s) in pool '%s': %s",
                        model_id,
                        mspec.provider,
                        current_pool,
                        tok_skip,
                    )
                    errors.append(f"{model_id}: skipped ({tok_skip})")
                    continue

                attempted_models.add(model_id)
                # Advance round-robin cursor immediately so consecutive calls rotate evenly
                if self.config.effective_pool_strategy(current_pool) == "round_robin":
                    self.state.set_pool_cursor(current_pool, next_cursor)

                adapter = self._adapters[mspec.provider]
                if timeout_sec is not None:
                    base_timeout = float(timeout_sec)
                elif pool == "evolution":
                    base_timeout = min(max(float(pspec.timeout_sec), 45.0), 60.0)
                else:
                    base_timeout = float(pspec.timeout_sec)
                eff_timeout = min(base_timeout, pool_remaining)
                usage_sink = TokenUsage()
                t0 = time.perf_counter()
                try:
                    raw_text = await adapter.generate(
                        candidate_prompt,
                        system_prompt,
                        mspec,
                        temperature=temperature,
                        max_output_tokens=max_output_tokens,
                        timeout_sec=eff_timeout,
                        image_bytes=image_bytes,
                        image_mime=image_mime,
                        response_schema=response_schema,
                        thinking_level=pool_thinking,
                        usage_out=usage_sink,
                        **kwargs,
                    )
                except MissingCredentialsError as exc:
                    errors.append(f"{model_id}: {exc}")
                    logger.debug("LLMRouter missing credentials for '%s': %s", model_id, exc)
                    continue
                except Exception as exc:
                    err_str = f"{type(exc).__name__}: {exc}"
                    errors.append(f"{model_id}: {err_str}")
                    now_fail = self._now_utc()
                    consumed = (
                        _resolve_usage(usage_sink, est_input_tokens=candidate_est_tokens, raw_text="")
                        if usage_sink.upstream_requests > 0
                        else None
                    )
                    if isinstance(exc, RateLimitError) or is_rate_limit_exception(exc):
                        if isinstance(exc, RateLimitError):
                            kind = exc.kind
                            retry_sec = exc.retry_after_sec
                        else:
                            retry_sec = parse_retry_after_seconds(None, err_str)
                            kind = classify_rate_limit_kind(err_str, retry_sec)

                        if kind == "rpd":
                            until_dt = self.state.mark_exhausted_until_reset(
                                model_id,
                                error=err_str,
                                now_utc=now_fail,
                                policy=policy,
                                failure_category="rate_limit",
                                consumed_usage=consumed,
                            )
                            logger.warning(
                                "LLMRouter 429 RPD exhausted: pool='%s' provider='%s' model='%s' -> disabled until %s",
                                current_pool,
                                mspec.provider,
                                model_id,
                                until_dt.isoformat(timespec="seconds"),
                            )
                        else:
                            cd_sec = (
                                float(retry_sec)
                                if retry_sec is not None
                                else float(mspec.default_cooldown_sec)
                            )
                            self.state.mark_cooldown(
                                model_id,
                                cooldown_sec=cd_sec,
                                error=err_str,
                                now_utc=now_fail,
                                policy=policy,
                                failure_category="rate_limit",
                                consumed_usage=consumed,
                            )
                            logger.warning(
                                "LLMRouter 429 %s cooldown (%ds): pool='%s' provider='%s' model='%s'",
                                kind.upper(),
                                int(cd_sec),
                                current_pool,
                                mspec.provider,
                                model_id,
                            )
                    else:
                        is_404 = _is_model_not_found_error(err_str)
                        cd_sec = (
                            max(float(mspec.default_cooldown_sec), 21600.0)
                            if is_404
                            else float(mspec.default_cooldown_sec)
                        )
                        self.state.mark_cooldown(
                            model_id,
                            cooldown_sec=cd_sec,
                            error=err_str,
                            now_utc=now_fail,
                            policy=policy,
                            consumed_usage=consumed,
                        )
                        logger.warning(
                            "LLMRouter %s (%ds cooldown): pool='%s' provider='%s' model='%s': %s",
                            "404 model not found" if is_404 else "provider error",
                            int(cd_sec),
                            current_pool,
                            mspec.provider,
                            model_id,
                            err_str[:180],
                        )
                    continue

                resolved_usage = _resolve_usage(
                    usage_sink, est_input_tokens=candidate_est_tokens, raw_text=raw_text
                )
                parsed_obj: Any = None
                if validator is not None:
                    try:
                        parsed_obj = validator(raw_text)
                    except Exception as exc:
                        err_str = f"ValidationError: {exc}"
                        cd_sec = min(float(mspec.default_cooldown_sec), 60.0)
                        self.state.mark_cooldown(
                            model_id,
                            cooldown_sec=cd_sec,
                            error=err_str,
                            now_utc=self._now_utc(),
                            policy=policy,
                            failure_category="validation",
                            consumed_usage=resolved_usage,
                        )
                        logger.warning(
                            "LLMRouter structured validation error (%ds cooldown): pool='%s' provider='%s' model='%s': %s",
                            int(cd_sec),
                            current_pool,
                            mspec.provider,
                            model_id,
                            str(exc)[:180],
                        )
                        errors.append(f"{model_id}: {err_str}")
                        continue

                latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
                now_ok = self._now_utc()
                self.state.record_success(
                    model_id,
                    estimated_tokens=resolved_usage.total_tokens,
                    now_utc=now_ok,
                    policy=policy,
                    latency_ms=latency_ms,
                    input_tokens=resolved_usage.input_tokens,
                    output_tokens=resolved_usage.output_tokens,
                    thought_tokens=resolved_usage.thought_tokens,
                    usage_source=resolved_usage.source,
                    request_count=resolved_usage.upstream_requests,
                )
                self.state.record_pool_success(
                    pool,
                    model_id=model_id,
                    provider=mspec.provider,
                    resolved_pool=current_pool,
                    now_utc=now_ok,
                    latency_ms=latency_ms,
                    tokens=resolved_usage.total_tokens,
                    usage_source=resolved_usage.source,
                )
                if current_pool != pool:
                    self.state.record_pool_success(
                        current_pool,
                        model_id=model_id,
                        provider=mspec.provider,
                        resolved_pool=current_pool,
                        now_utc=now_ok,
                        latency_ms=latency_ms,
                        tokens=resolved_usage.total_tokens,
                        usage_source=resolved_usage.source,
                    )
                rem_rpd = self.state.remaining_rpd(
                    model_id, rpd_limit=mspec.rpd, now_utc=now_ok, policy=policy
                )
                rpd_disp = f"{rem_rpd}/{mspec.rpd}" if mspec.rpd is not None else "unlimited"
                logger.info(
                    "LLMRouter OK: pool='%s'%s provider='%s' model='%s' latency=%dms tokens=%d (%s) est_remaining_rpd=%s",
                    current_pool,
                    f" (fallback from '{pool}')" if current_pool != pool else "",
                    mspec.provider,
                    model_id,
                    latency_ms,
                    resolved_usage.total_tokens,
                    resolved_usage.source,
                    rpd_disp,
                )
                return (
                    RouterResponse(
                        text=raw_text,
                        requested_pool=pool,
                        resolved_pool=current_pool,
                        model_id=model_id,
                        model_name=mspec.model_name,
                        provider_id=mspec.provider,
                        provider_type=pspec.type,
                        latency_ms=latency_ms,
                        remaining_rpd=rem_rpd,
                        usage=resolved_usage.to_dict(),
                        prompt_fitted=was_fitted,
                    ),
                    parsed_obj,
                )

        detail = "; ".join(errors[-6:]) if errors else "no models configured"
        raise RouterExhaustedError(
            f"All pools exhausted for request pool='{pool}' (chain={' -> '.join(pool_chain)}): {detail}"
        )

    async def generate(
        self,
        prompt: str,
        *,
        pool: str,
        system_prompt: str = "",
        temperature: float = 0.85,
        max_output_tokens: int = 260,
        image_bytes: bytes | None = None,
        image_mime: str = "image/png",
        response_schema: dict[str, Any] | None = None,
        timeout_sec: float | None = None,
        total_timeout_sec: float | None = None,
        prompt_builder: Callable[[int], str] | None = None,
        **kwargs: Any,
    ) -> RouterResponse:
        """Route a prompt through `pool` (with round-robin, TPM guard, 429 breaker & fallback pools)."""
        resp, _ = await self._generate_impl(
            prompt,
            pool=pool,
            system_prompt=system_prompt,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            image_bytes=image_bytes,
            image_mime=image_mime,
            response_schema=response_schema,
            timeout_sec=timeout_sec,
            total_timeout_sec=total_timeout_sec,
            prompt_builder=prompt_builder,
            **kwargs,
        )
        return resp

    async def generate_structured(
        self,
        schema_cls: type[TModel],
        *,
        pool: str,
        system_instruction: str = "",
        user_prompt: str,
        temperature: float = 0.85,
        max_output_tokens: int = 260,
        image_bytes: bytes | None = None,
        image_mime: str = "image/png",
        timeout_sec: float | None = None,
        total_timeout_sec: float | None = None,
        prompt_builder: Callable[[int], str] | None = None,
        **kwargs: Any,
    ) -> RouterStructuredResponse:
        """Route a structured JSON request through `pool` and validate against Pydantic `schema_cls`."""
        resp, parsed = await self._generate_impl(
            user_prompt,
            pool=pool,
            system_prompt=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            image_bytes=image_bytes,
            image_mime=image_mime,
            response_schema=schema_cls.model_json_schema(),
            timeout_sec=timeout_sec,
            total_timeout_sec=total_timeout_sec,
            validator=lambda raw_text: schema_cls.model_validate(_extract_json_object(raw_text)),
            prompt_builder=prompt_builder,
            **kwargs,
        )
        return RouterStructuredResponse(
            parsed=parsed,
            text=resp.text,
            requested_pool=resp.requested_pool,
            resolved_pool=resp.resolved_pool,
            model_id=resp.model_id,
            model_name=resp.model_name,
            provider_id=resp.provider_id,
            provider_type=resp.provider_type,
            latency_ms=resp.latency_ms,
            remaining_rpd=resp.remaining_rpd,
            usage=resp.usage,
            prompt_fitted=resp.prompt_fitted,
        )

    async def probe_model(
        self,
        model_id: str,
        *,
        force: bool = False,
        timeout_sec: float = 15.0,
    ) -> dict[str, Any]:
        """Run a 1-letter smoke test against a configured model (skipping already-used/verified models unless forced)."""
        if model_id not in self.config.models:
            raise KeyError(f"Unknown router model: {model_id!r}")
        mspec = self.config.models[model_id]
        pspec = self.config.providers[mspec.provider]
        if not force and not self.state.needs_verification(model_id):
            eff = self.state.effective_verified_ok(model_id)
            if eff is True:
                return {"model_id": model_id, "ok": True, "skipped": True, "reason": "already_verified"}
            return {
                "model_id": model_id,
                "ok": False,
                "skipped": True,
                "reason": "previously_failed",
                "error": self.state._model_state(model_id).verified_error,
            }
        if not pspec.enabled or not mspec.enabled or not self._provider_has_credentials(mspec.provider):
            return {
                "model_id": model_id,
                "ok": False,
                "skipped": True,
                "reason": "disabled_or_missing_credentials",
            }

        adapter = self._adapters[mspec.provider]
        now_utc = self._now_utc()
        policy = self.config.effective_reset_policy(mspec.provider)
        eff_timeout = min(float(timeout_sec), float(pspec.timeout_sec))
        probe_prompt = "Reply with the single letter A."
        probe_sys = "Reply with A."
        probe_in_tokens = estimate_input_tokens(probe_prompt, probe_sys)
        usage_sink = TokenUsage()
        t0 = time.perf_counter()
        try:
            text = await adapter.generate(
                probe_prompt,
                probe_sys,
                mspec,
                temperature=0.0,
                max_output_tokens=256,
                timeout_sec=eff_timeout,
                thinking_level="MINIMAL",
                usage_out=usage_sink,
            )
        except Exception as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            err_str = f"{type(exc).__name__}: {exc}"
            consumed = (
                _resolve_usage(usage_sink, est_input_tokens=probe_in_tokens, raw_text="")
                if usage_sink.upstream_requests > 0
                else None
            )
            if is_rate_limit_exception(exc) or is_transient_provider_error(exc):
                if is_rate_limit_exception(exc):
                    if isinstance(exc, RateLimitError) and exc.kind == "rpd":
                        self.state.mark_exhausted_until_reset(
                            model_id,
                            error=err_str,
                            now_utc=now_utc,
                            policy=policy,
                            failure_category="rate_limit",
                            consumed_usage=consumed,
                        )
                    else:
                        cd_sec = (
                            exc.retry_after_sec
                            if isinstance(exc, RateLimitError) and exc.retry_after_sec
                            else mspec.default_cooldown_sec
                        )
                        self.state.mark_cooldown(
                            model_id,
                            cooldown_sec=cd_sec,
                            error=err_str,
                            now_utc=now_utc,
                            policy=policy,
                            failure_category="rate_limit",
                            consumed_usage=consumed,
                        )
                else:
                    self.state.mark_cooldown(
                        model_id,
                        cooldown_sec=mspec.default_cooldown_sec,
                        error=err_str,
                        now_utc=now_utc,
                        policy=policy,
                        consumed_usage=consumed,
                    )
                logger.info(
                    "LLMRouter smoke test transient error (cooldown only): model='%s' provider='%s' (%s)",
                    model_id,
                    mspec.provider,
                    err_str[:160],
                )
                out_transient: dict[str, Any] = {
                    "model_id": model_id,
                    "ok": False,
                    "skipped": False,
                    "transient": True,
                    "latency_ms": latency_ms,
                    "error": err_str[:220],
                }
                if consumed is not None:
                    out_transient["usage"] = consumed.to_dict()
                return out_transient
            self.state.record_verification(
                model_id,
                ok=False,
                error=err_str,
                now_utc=now_utc,
                policy=policy,
                consumed_usage=consumed,
            )
            self.state.record_discovered_probe(
                mspec.provider,
                mspec.model_name,
                ok=False,
                error=err_str,
                latency_ms=latency_ms,
                now_utc=now_utc,
            )
            logger.warning(
                "LLMRouter smoke test FAILED: model='%s' provider='%s' (%s)",
                model_id,
                mspec.provider,
                err_str[:180],
            )
            out_fail: dict[str, Any] = {
                "model_id": model_id,
                "ok": False,
                "skipped": False,
                "transient": False,
                "latency_ms": latency_ms,
                "error": err_str[:220],
            }
            if consumed is not None:
                out_fail["usage"] = consumed.to_dict()
            return out_fail

        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        clean_sample = str(text or "").strip()
        if not clean_sample:
            err_str = "ProviderError: Smoke test returned empty response."
            consumed = _resolve_usage(usage_sink, est_input_tokens=probe_in_tokens, raw_text="")
            self.state.record_verification(
                model_id,
                ok=False,
                error=err_str,
                now_utc=now_utc,
                policy=policy,
                consumed_usage=consumed,
            )
            self.state.record_discovered_probe(
                mspec.provider,
                mspec.model_name,
                ok=False,
                error=err_str,
                latency_ms=latency_ms,
                now_utc=now_utc,
            )
            return {
                "model_id": model_id,
                "ok": False,
                "skipped": False,
                "transient": False,
                "latency_ms": latency_ms,
                "error": err_str,
                "usage": consumed.to_dict(),
            }

        resolved_usage = _resolve_usage(
            usage_sink, est_input_tokens=probe_in_tokens, raw_text=clean_sample
        )
        self.state.record_verification(model_id, ok=True, now_utc=now_utc, policy=policy)
        self.state.record_success(
            model_id,
            estimated_tokens=resolved_usage.total_tokens,
            now_utc=now_utc,
            policy=policy,
            latency_ms=latency_ms,
            input_tokens=resolved_usage.input_tokens,
            output_tokens=resolved_usage.output_tokens,
            thought_tokens=resolved_usage.thought_tokens,
            usage_source=resolved_usage.source,
            request_count=resolved_usage.upstream_requests,
        )
        self.state.record_discovered_probe(
            mspec.provider,
            mspec.model_name,
            ok=True,
            error=None,
            latency_ms=latency_ms,
            now_utc=now_utc,
        )
        status_after = self.state.get_model_status(
            model_id, rpd_limit=mspec.rpd, now_utc=now_utc, policy=policy
        )
        logger.info(
            "LLMRouter smoke test OK: model='%s' provider='%s' latency=%dms tokens=%d (%s) sample=%r",
            model_id,
            mspec.provider,
            latency_ms,
            resolved_usage.total_tokens,
            resolved_usage.source,
            clean_sample[:24],
        )
        return {
            "model_id": model_id,
            "ok": True,
            "skipped": False,
            "latency_ms": latency_ms,
            "sample": clean_sample[:24],
            "usage": resolved_usage.to_dict(),
            "requests_today": status_after["requests_today"],
            "remaining_rpd": status_after["remaining_rpd"],
            "tokens_today": status_after["tokens_today"],
            "total_tokens_est": status_after["reliability"]["total_tokens_est"],
        }

    async def verify_untested_models(
        self,
        *,
        provider_id: str | None = None,
        force: bool = False,
        max_concurrency: int = 2,
        stagger_sec: float = 0.25,
    ) -> dict[str, Any]:
        """Verify all untested configured models (serialized per provider to avoid Pi connection bursts)."""
        if provider_id is not None and provider_id not in self.config.providers:
            raise KeyError(f"Unknown router provider: {provider_id!r}")
        candidates = [
            (mid, mspec.provider)
            for mid, mspec in self.config.models.items()
            if (provider_id is None or mspec.provider == provider_id)
        ]
        sem = asyncio.Semaphore(max(1, int(max_concurrency)))
        provider_locks: dict[str, asyncio.Lock] = {}

        async def _run_one(mid: str, pid: str) -> dict[str, Any]:
            plock = provider_locks.setdefault(pid, asyncio.Lock())
            async with plock:
                async with sem:
                    res = await self.probe_model(mid, force=force)
                if not res.get("skipped") and stagger_sec > 0:
                    await asyncio.sleep(stagger_sec)
                return res

        results = list(await asyncio.gather(*[_run_one(mid, pid) for mid, pid in candidates]))
        tested = sum(1 for r in results if not r.get("skipped"))
        passed = sum(1 for r in results if not r.get("skipped") and r.get("ok"))
        failed = sum(1 for r in results if not r.get("skipped") and not r.get("ok") and not r.get("transient"))
        skipped = sum(1 for r in results if r.get("skipped"))
        return {
            "tested": tested,
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "results": results,
        }

    async def probe_raw_model(
        self,
        provider_id: str,
        model_name: str,
        *,
        force: bool = False,
        timeout_sec: float = 15.0,
    ) -> dict[str, Any]:
        """Run a 1-letter smoke test on a discovered (not yet configured) remote/local model name."""
        if provider_id not in self.config.providers:
            raise KeyError(f"Unknown router provider: {provider_id!r}")
        clean_name = str(model_name or "").strip()
        if not clean_name:
            raise ValueError("Model name cannot be empty.")

        for mid, mspec in self.config.models.items():
            if mspec.provider == provider_id and mspec.model_name == clean_name and not force:
                eff = self.state.effective_verified_ok(mid)
                if eff is True:
                    return {
                        "provider": provider_id,
                        "model_name": clean_name,
                        "ok": True,
                        "skipped": True,
                        "reason": "already_verified",
                    }
                if eff is False:
                    return {
                        "provider": provider_id,
                        "model_name": clean_name,
                        "ok": False,
                        "skipped": True,
                        "reason": "previously_failed",
                        "error": self.state._model_state(mid).verified_error,
                    }

        if not force:
            cached = self.state.get_discovered_probe(provider_id, clean_name)
            if cached is not None:
                return {**cached, "skipped": True, "reason": "cached"}

        pspec = self.config.providers[provider_id]
        if not pspec.enabled or not self._provider_has_credentials(provider_id):
            return {
                "provider": provider_id,
                "model_name": clean_name,
                "ok": False,
                "skipped": True,
                "reason": "disabled_or_missing_credentials",
            }

        adapter = self._adapters[provider_id]
        temp_spec = ModelSpec(provider=provider_id, model_name=clean_name)
        now_utc = self._now_utc()
        eff_timeout = min(float(timeout_sec), float(pspec.timeout_sec))
        t0 = time.perf_counter()
        try:
            text = await adapter.generate(
                "Reply with the single letter A.",
                "Reply with A.",
                temp_spec,
                temperature=0.0,
                max_output_tokens=256,
                timeout_sec=eff_timeout,
                thinking_level="MINIMAL",
            )
        except Exception as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            err_str = f"{type(exc).__name__}: {exc}"
            if is_rate_limit_exception(exc) or is_transient_provider_error(exc):
                return {
                    "provider": provider_id,
                    "model_name": clean_name,
                    "ok": False,
                    "skipped": False,
                    "transient": True,
                    "latency_ms": latency_ms,
                    "error": err_str[:220],
                }
            entry = self.state.record_discovered_probe(
                provider_id,
                clean_name,
                ok=False,
                error=err_str,
                latency_ms=latency_ms,
                now_utc=now_utc,
            )
            return {**entry, "skipped": False, "transient": False}

        latency_ms = int((time.perf_counter() - t0) * 1000)
        clean_sample = str(text or "").strip()
        if not clean_sample:
            entry = self.state.record_discovered_probe(
                provider_id,
                clean_name,
                ok=False,
                error="ProviderError: Smoke test returned empty response.",
                latency_ms=latency_ms,
                now_utc=now_utc,
            )
            return {**entry, "skipped": False, "transient": False}

        entry = self.state.record_discovered_probe(
            provider_id,
            clean_name,
            ok=True,
            error=None,
            latency_ms=latency_ms,
            now_utc=now_utc,
        )
        return {**entry, "skipped": False, "sample": clean_sample[:24]}

    def get_status_payload(self) -> dict[str, Any]:
        """Return lightweight status telemetry for all configured providers, models, and pools."""
        now_utc = self._now_utc()
        providers_status: dict[str, Any] = {}
        for pid, pspec in self.config.providers.items():
            providers_status[pid] = {
                "id": pid,
                "type": pspec.type,
                "base_url": pspec.base_url,
                "api_key_env": pspec.api_key_env,
                "timeout_sec": pspec.timeout_sec,
                "extra_headers": dict(pspec.extra_headers),
                "extra_body": dict(pspec.extra_body),
                "reset_policy": pspec.reset_policy.model_dump() if pspec.reset_policy else None,
                "enabled": pspec.enabled,
                "credentials_ready": self._provider_has_credentials(pid),
                "model_count": sum(1 for m in self.config.models.values() if m.provider == pid),
            }

        models_status: dict[str, Any] = {}
        for mid, mspec in self.config.models.items():
            pspec = self.config.providers[mspec.provider]
            policy = self.config.effective_reset_policy(mspec.provider)
            st = self.state.get_model_status(
                mid, rpd_limit=mspec.rpd, now_utc=now_utc, policy=policy
            )
            eff_enabled = bool(mspec.enabled and pspec.enabled)
            if not eff_enabled:
                st["status"] = "disabled"
            intel_score, intel_manual, intel_label = mspec.effective_intelligence(model_id=mid)
            models_status[mid] = {
                "provider": mspec.provider,
                "provider_type": pspec.type,
                "model_name": mspec.model_name,
                "enabled": eff_enabled,
                "model_enabled": bool(mspec.enabled),
                "provider_enabled": bool(pspec.enabled),
                "supports_vision": mspec.supports_vision,
                "default_cooldown_sec": mspec.default_cooldown_sec,
                "extra_body": dict(mspec.extra_body),
                "intelligence": intel_score,
                "intelligence_override": mspec.intelligence,
                "intelligence_source": "manual" if intel_manual else "auto",
                "intelligence_label": intel_label,
                "credentials_ready": self._provider_has_credentials(mspec.provider),
                "limits": {
                    "rpm": mspec.rpm,
                    "tpm": mspec.tpm,
                    "rpd": mspec.rpd,
                    "max_input_tokens": mspec.max_input_tokens,
                    "effective_max_input_tokens": mspec.effective_max_input_tokens(),
                },
                **st,
            }

        pools_status: dict[str, Any] = {}
        for pname, pspec in self.config.pools.items():
            ready_count = sum(
                1
                for mid in pspec.models
                if mid in models_status
                and models_status[mid]["credentials_ready"]
                and models_status[mid]["status"] == "ready"
            )
            pools_status[pname] = {
                "models": list(pspec.models),
                "weights": dict(pspec.weights),
                "strategy": self.config.effective_pool_strategy(pname),
                "fallback_pool": pspec.fallback_pool,
                "description": pspec.description,
                "budget": self.get_pool_budget(pname).model_dump(),
                "thinking_level": POOL_THINKING_LEVELS.get(pname, "LOW"),
                "cursor": self.state.get_pool_cursor(pname),
                "ready_models": ready_count,
                "total_models": len(pspec.models),
                "last_success": self.state.get_pool_last_success(pname),
            }

        return {
            "config_path": str(self.config_path) if self.config_path else None,
            "effective_pulse_interval_minutes": (
                self.suggested_pulse_interval_minutes("pulse")
                if "pulse" in self.config.pools
                else int(self.config.scheduler.pulse_interval_minutes)
            ),
            "reset_policy": self.config.reset_policy.model_dump(),
            "scheduler": self.config.scheduler.model_dump(),
            "providers": providers_status,
            "pools": pools_status,
            "models": models_status,
            "discovered_probes": self.state.list_discovered_probes(),
        }
