"""Provider abstraction layer and built-in LLM adapters (Gemini + OpenAI-compatible)."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

import httpx

from app.core.llm_router.config import ModelSpec, ProviderSpec


@dataclass
class TokenUsage:
    """Normalized token usage accumulated across one logical adapter call (including retries)."""

    input_tokens: int = 0
    output_tokens: int = 0
    thought_tokens: int = 0
    total_tokens: int = 0
    upstream_requests: int = 0
    source: Literal["provider", "estimated"] = "estimated"

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_tokens": int(self.input_tokens),
            "output_tokens": int(self.output_tokens),
            "thought_tokens": int(self.thought_tokens),
            "total_tokens": int(self.total_tokens),
            "upstream_requests": int(self.upstream_requests),
            "source": self.source,
        }


def _read_usage_int(obj: Any, *keys: str) -> int:
    """Safely extract a non-negative integer field from an object attribute or Mapping."""
    if obj is None:
        return 0
    for key in keys:
        val = obj.get(key) if isinstance(obj, Mapping) else getattr(obj, key, None)
        if val is None or isinstance(val, bool):
            continue
        try:
            iv = int(val)
        except (TypeError, ValueError):
            continue
        if iv > 0:
            return iv
    return 0


def _record_gemini_usage(usage_out: TokenUsage | None, response: Any) -> None:
    """Accumulate upstream request count and Gemini `usage_metadata` tokens into `usage_out`."""
    if usage_out is None:
        return
    usage_out.upstream_requests += 1
    um = getattr(response, "usage_metadata", None)
    if um is None:
        return
    p_tok = _read_usage_int(um, "prompt_token_count")
    c_tok = _read_usage_int(um, "candidates_token_count")
    th_tok = _read_usage_int(um, "thoughts_token_count")
    tot_tok = _read_usage_int(um, "total_token_count")
    if tot_tok > 0 or p_tok > 0 or c_tok > 0 or th_tok > 0:
        usage_out.input_tokens += p_tok
        usage_out.output_tokens += c_tok
        usage_out.thought_tokens += th_tok
        usage_out.total_tokens += tot_tok if tot_tok > 0 else (p_tok + c_tok + th_tok)
        usage_out.source = "provider"


def _strip_schema_keys(
    node: Any,
    *,
    strip_keys: set[str],
    in_properties: bool = False,
) -> Any:
    """Recursively remove schema metadata keys without ever deleting field names inside `properties`."""
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for k, v in node.items():
            if not in_properties and k in strip_keys:
                continue
            out[k] = _strip_schema_keys(
                v,
                strip_keys=strip_keys,
                in_properties=(not in_properties and k == "properties"),
            )
        return out
    if isinstance(node, list):
        return [_strip_schema_keys(item, strip_keys=strip_keys, in_properties=False) for item in node]
    return node


def compact_json_schema(schema: Mapping[str, Any]) -> str:
    """Serialize a JSON schema compactly without redundant Pydantic `title` or `description` metadata."""
    cleaned = _strip_schema_keys(dict(schema), strip_keys={"title", "description"})
    return json.dumps(cleaned, ensure_ascii=True, separators=(",", ":"))


def is_complex_json_schema(schema: Mapping[str, Any]) -> bool:
    """Return True for deeply nested/dynamic schemas that stall Gemini's constrained-decoding compiler."""
    compacted = compact_json_schema(schema)
    if "additionalProperties" in compacted:
        return True
    return "$defs" in schema and len(compacted) > 1800


def _append_schema_instruction(contents: Any, response_schema: Mapping[str, Any]) -> Any:
    schema_note = (
        "\n\nIMPORTANT: Reply ONLY with one compact single-line valid JSON object "
        "(no indentation, no markdown fences) matching this JSON Schema:\n"
        + compact_json_schema(response_schema)
    )
    if isinstance(contents, list):
        return [str(contents[0]) + schema_note, *contents[1:]]
    return str(contents) + schema_note

RateLimitKind = Literal["rpm", "tpm", "rpd", "unknown"]

_RETRY_AFTER_RE = re.compile(r"retry\s*(?:in|after)?\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(s|sec|seconds|m|min|h|hr)?", re.I)


class ProviderError(RuntimeError):
    """Base error raised by any LLM provider adapter."""


class MissingCredentialsError(ProviderError):
    """Raised when a provider's required `api_key_env` environment variable is unset/empty."""


class RateLimitError(ProviderError):
    """Generic 429 / quota-limit error normalized across all provider adapters."""

    def __init__(
        self,
        message: str,
        *,
        kind: RateLimitKind = "unknown",
        retry_after_sec: float | None = None,
    ) -> None:
        super().__init__(message)
        self.kind: RateLimitKind = kind
        self.retry_after_sec: float | None = retry_after_sec


def parse_retry_after_seconds(raw_header: str | None, error_text: str = "") -> float | None:
    """Extract Retry-After duration in seconds from HTTP header or error body."""
    if raw_header:
        val = str(raw_header).strip()
        try:
            return max(1.0, float(val))
        except ValueError:
            pass
    m = _RETRY_AFTER_RE.search(error_text or "")
    if m:
        num = float(m.group(1))
        unit = (m.group(2) or "s").lower()
        if unit.startswith("h"):
            return max(1.0, num * 3600.0)
        if unit.startswith("m"):
            return max(1.0, num * 60.0)
        return max(1.0, num)
    return None


def classify_rate_limit_kind(
    error_text: str, retry_after_sec: float | None = None
) -> RateLimitKind:
    """Distinguish daily quota exhaustion (RPD) from per-minute limits (RPM / TPM)."""
    low = (error_text or "").lower()
    if any(
        tok in low
        for tok in (
            "per day",
            "per_day",
            "requestsperday",
            "generaterequestsperday",
            "daily limit",
            "daily quota",
            "daily request",
            "rpd",
            "quota exceeded for metric",
            "free_tier_requests",
            "limit_rpd",
        )
    ):
        # Distinguish minute-level metric names that also contain "quota exceeded for metric"
        if "perminute" in low or "per_minute" in low or "per minute" in low:
            return "tpm" if "token" in low else "rpm"
        return "rpd"

    if retry_after_sec is not None and retry_after_sec >= 1800.0:
        return "rpd"

    if any(
        tok in low
        for tok in (
            "tokens per minute",
            "tokens_per_minute",
            "input_token_count",
            "tokensperminute",
            "tpm",
            "token limit",
        )
    ):
        return "tpm"

    if any(
        tok in low
        for tok in (
            "per minute",
            "per_minute",
            "requestsperminute",
            "rpm",
            "rate limit",
            "rate_limit",
            "too many requests",
            "429",
            "resource_exhausted",
        )
    ):
        return "rpm"

    return "unknown"


def is_rate_limit_exception(exc: BaseException) -> bool:
    if isinstance(exc, RateLimitError):
        return True
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if status == 429:
        return True
    low = f"{type(exc).__name__}: {exc}".lower()
    return any(
        tok in low
        for tok in (
            "429",
            "resource_exhausted",
            "rate limit",
            "rate_limit",
            "too many requests",
            "quota exceeded",
            "insufficient_quota",
        )
    )


def is_transient_provider_error(exc: BaseException) -> bool:
    """Return True when an error reflects a temporary upstream/network issue rather than a broken model."""
    if is_rate_limit_exception(exc):
        return True
    if isinstance(
        exc,
        (
            TimeoutError,
            asyncio.TimeoutError,
            httpx.TimeoutException,
            httpx.ConnectError,
            httpx.RemoteProtocolError,
        ),
    ):
        return True
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if status in {429, 502, 503, 504}:
        return True
    low = f"{type(exc).__name__}: {exc}".lower()
    return any(
        tok in low
        for tok in (
            "502",
            "503",
            "504",
            "unavailable",
            "high demand",
            "overloaded",
            "temporarily unavailable",
            "connecterror",
            "connecttimeout",
            "readtimeout",
            "timeouterror",
            "remoteprotocolerror",
            "networkerror",
            "connection reset",
            "broken pipe",
            "all connection attempts failed",
        )
    )


def resolve_api_key(
    provider: ProviderSpec,
    env: Mapping[str, str] | None = None,
) -> str:
    """Resolve a provider's API key strictly from its configured `api_key_env` variable."""
    env_var = (provider.api_key_env or "").strip()
    if not env_var:
        return ""
    source = env if env is not None else os.environ
    return str(source.get(env_var, "") or "").strip()


def normalize_base_url(raw_url: str) -> str:
    url = (raw_url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/messages", "/models"):
        if url.endswith(suffix):
            url = url[: -len(suffix)].rstrip("/")
    return url


@runtime_checkable
class LLMProviderAdapter(Protocol):
    """Minimal provider-agnostic interface implemented by every LLM backend adapter."""

    async def generate(
        self,
        prompt: str,
        system_prompt: str,
        model_config: ModelSpec,
        **kwargs: Any,
    ) -> str:
        """Generate a raw text (or JSON text) completion for `prompt` using `model_config`."""
        ...


_THINKING_MIN_OUTPUT_TOKENS: dict[str, int] = {
    "MINIMAL": 512,
    "LOW": 1024,
    "MEDIUM": 2048,
    "HIGH": 2048,
    "XHIGH": 2048,
}


def _build_gemini_http_options(types_mod: Any, timeout_sec: float | None = None) -> Any | None:
    """Build single-attempt HttpOptions so LLMRouter controls failover instead of SDK retries."""
    if not hasattr(types_mod, "HttpOptions"):
        return None
    kw: dict[str, Any] = {}
    if hasattr(types_mod, "HttpRetryOptions"):
        kw["retry_options"] = types_mod.HttpRetryOptions(attempts=1)
    if timeout_sec is not None:
        # Gemini API enforces a 10s minimum server deadline; asyncio.wait_for handles shorter client timeouts.
        kw["timeout"] = max(10000, int(float(timeout_sec) * 1000))
    return types_mod.HttpOptions(**kw) if kw else None


class GeminiAdapter:
    """Google AI Studio (`google-genai` SDK) adapter resolving credentials from `api_key_env`."""

    def __init__(
        self,
        provider_spec: ProviderSpec,
        *,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.provider_spec = provider_spec
        self._env = env
        self._clients: dict[str, Any] = {}
        self._unsupported_thinking_models: set[str] = set()

    def _get_client(self, api_key: str) -> Any:
        if api_key not in self._clients:
            from google import genai
            from google.genai import types

            http_opts = _build_gemini_http_options(types)
            if http_opts is not None:
                self._clients[api_key] = genai.Client(api_key=api_key, http_options=http_opts)
            else:
                self._clients[api_key] = genai.Client(api_key=api_key)
        return self._clients[api_key]

    @staticmethod
    def _clean_schema(node: Any) -> Any:
        return _strip_schema_keys(
            node,
            strip_keys={"default", "additionalProperties", "additional_properties"},
        )

    async def generate(
        self,
        prompt: str,
        system_prompt: str,
        model_config: ModelSpec,
        **kwargs: Any,
    ) -> str:
        api_key = resolve_api_key(self.provider_spec, self._env)
        if not api_key:
            raise MissingCredentialsError(
                f"Environment variable '{self.provider_spec.api_key_env}' is not set for Gemini provider."
            )

        from google.genai import types

        client = self._get_client(api_key)
        temperature = float(kwargs.get("temperature", 0.85))
        max_output_tokens = int(kwargs.get("max_output_tokens", 260))
        timeout_sec = float(kwargs.get("timeout_sec") or self.provider_spec.timeout_sec)
        image_bytes: bytes | None = kwargs.get("image_bytes")
        image_mime: str = str(kwargs.get("image_mime") or "image/png")
        response_schema: dict[str, Any] | None = kwargs.get("response_schema")
        usage_out: TokenUsage | None = kwargs.get("usage_out")

        contents: Any = prompt
        if image_bytes is not None and model_config.supports_vision:
            contents = [prompt, types.Part.from_bytes(data=image_bytes, mime_type=image_mime)]

        cfg_kwargs: dict[str, Any] = {
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
        }
        http_opts = _build_gemini_http_options(types, timeout_sec=timeout_sec)
        if http_opts is not None:
            cfg_kwargs["http_options"] = http_opts
        if hasattr(types, "AutomaticFunctionCallingConfig"):
            cfg_kwargs["automatic_function_calling"] = types.AutomaticFunctionCallingConfig(
                disable=True
            )

        # Some Gemma models reject system_instruction; prepend safely if needed or pass normally
        is_gemma = model_config.model_name.lower().startswith("gemma-")
        if system_prompt.strip():
            if is_gemma:
                prefix = f"Instructions:\n{system_prompt.strip()}\n\nUser Request:\n"
                if isinstance(contents, list):
                    contents = [prefix + str(contents[0]), *contents[1:]]
                else:
                    contents = prefix + str(contents)
            else:
                cfg_kwargs["system_instruction"] = system_prompt.strip()

        thinking_level = str(kwargs.get("thinking_level") or "").strip().upper()
        model_low = model_config.model_name.lower()
        supports_thinking = (
            not is_gemma
            and not model_low.startswith(("gemini-1.5-", "gemini-2.0-"))
            and model_config.model_name not in self._unsupported_thinking_models
        )
        if (
            thinking_level
            and supports_thinking
            and hasattr(types, "ThinkingConfig")
            and hasattr(types, "ThinkingLevel")
            and hasattr(types.ThinkingLevel, thinking_level)
        ):
            cfg_kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_level=getattr(types.ThinkingLevel, thinking_level)
            )
            min_toks = _THINKING_MIN_OUTPUT_TOKENS.get(thinking_level, 1024)
            cur_toks = int(cfg_kwargs["max_output_tokens"])
            if cur_toks < min_toks:
                cfg_kwargs["max_output_tokens"] = min_toks
            elif cur_toks >= 1024:
                headroom = {"MINIMAL": 512, "LOW": 2048, "MEDIUM": 4096, "HIGH": 4096}.get(
                    thinking_level, 2048
                )
                cfg_kwargs["max_output_tokens"] = min(8192, cur_toks + headroom)

        supports_json_schema = hasattr(types, "GenerateContentConfig") and (
            "response_json_schema" in getattr(types.GenerateContentConfig, "model_fields", {})
        )
        if response_schema is not None and not is_gemma:
            cfg_kwargs["response_mime_type"] = "application/json"
            if is_complex_json_schema(response_schema):
                contents = _append_schema_instruction(contents, response_schema)
            elif supports_json_schema:
                cfg_kwargs["response_json_schema"] = response_schema
            else:
                cfg_kwargs["response_schema"] = self._clean_schema(response_schema)
        elif response_schema is not None and is_gemma:
            contents = _append_schema_instruction(contents, response_schema)

        t_start = time.monotonic()
        try:
            response = None
            for _attempt in range(3):
                rem_timeout = (
                    timeout_sec
                    if _attempt == 0
                    else max(1.5, timeout_sec - (time.monotonic() - t_start))
                )
                if _attempt > 0:
                    retry_http = _build_gemini_http_options(types, timeout_sec=rem_timeout)
                    if retry_http is not None:
                        cfg_kwargs["http_options"] = retry_http
                try:
                    coro = asyncio.to_thread(
                        client.models.generate_content,
                        model=model_config.model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(**cfg_kwargs),
                    )
                    response = await asyncio.wait_for(coro, timeout=rem_timeout)
                    break
                except Exception as exc:
                    low_err = f"{type(exc).__name__}: {exc}".lower()
                    is_bad_arg = any(
                        tok in low_err
                        for tok in (
                            "400",
                            "invalid_argument",
                            "not supported",
                            "unsupported",
                            "unknown field",
                        )
                    )
                    if "thinking_config" in cfg_kwargs and "thinking" in low_err and is_bad_arg:
                        self._unsupported_thinking_models.add(model_config.model_name)
                        cfg_kwargs.pop("thinking_config", None)
                        continue
                    has_cfg_schema = (
                        "response_json_schema" in cfg_kwargs or "response_schema" in cfg_kwargs
                    )
                    if (
                        has_cfg_schema
                        and response_schema is not None
                        and is_bad_arg
                        and any(
                            tok in low_err
                            for tok in (
                                "schema",
                                "additionalproperties",
                                "non-empty",
                                "object type",
                                "nesting",
                            )
                        )
                    ):
                        cfg_kwargs.pop("response_json_schema", None)
                        cfg_kwargs.pop("response_schema", None)
                        contents = _append_schema_instruction(contents, response_schema)
                        continue
                    raise
        except Exception as exc:
            err_str = f"{type(exc).__name__}: {exc}"
            if is_rate_limit_exception(exc):
                retry_sec = parse_retry_after_seconds(None, err_str)
                kind = classify_rate_limit_kind(err_str, retry_sec)
                raise RateLimitError(err_str, kind=kind, retry_after_sec=retry_sec) from exc
            raise ProviderError(err_str) from exc

        _record_gemini_usage(usage_out, response)

        text = (getattr(response, "text", None) or "").strip()
        if not text:
            parsed = getattr(response, "parsed", None)
            if parsed is not None:
                if hasattr(parsed, "model_dump_json"):
                    return str(parsed.model_dump_json())
                return json.dumps(parsed, ensure_ascii=True)

        finish_reason = None
        cands = getattr(response, "candidates", None)
        if isinstance(cands, (list, tuple)) and cands:
            finish_reason = getattr(cands[0], "finish_reason", None)

        is_max_tokens = finish_reason is not None and "MAX_TOKENS" in str(finish_reason).upper()
        is_truncated_json = False
        if text and response_schema is not None and is_max_tokens:
            try:
                json.loads(text)
            except ValueError:
                is_truncated_json = True

        if not text or is_truncated_json:
            rem_timeout = timeout_sec - (time.monotonic() - t_start)
            if (
                is_max_tokens
                and int(cfg_kwargs["max_output_tokens"]) < 8192
                and rem_timeout >= 2.5
            ):
                cfg_kwargs["max_output_tokens"] = min(
                    8192, max(2048, int(cfg_kwargs["max_output_tokens"]) * 2)
                )
                retry_http = _build_gemini_http_options(types, timeout_sec=rem_timeout)
                if retry_http is not None:
                    cfg_kwargs["http_options"] = retry_http
                try:
                    coro_boost = asyncio.to_thread(
                        client.models.generate_content,
                        model=model_config.model_name,
                        contents=contents,
                        config=types.GenerateContentConfig(**cfg_kwargs),
                    )
                    response = await asyncio.wait_for(coro_boost, timeout=rem_timeout)
                except Exception as exc:
                    err_str = f"{type(exc).__name__}: {exc}"
                    if is_rate_limit_exception(exc):
                        retry_sec = parse_retry_after_seconds(None, err_str)
                        kind = classify_rate_limit_kind(err_str, retry_sec)
                        raise RateLimitError(
                            err_str, kind=kind, retry_after_sec=retry_sec
                        ) from exc
                    raise ProviderError(err_str) from exc
                _record_gemini_usage(usage_out, response)
                text = (getattr(response, "text", None) or "").strip()
                if text:
                    return text
                parsed = getattr(response, "parsed", None)
                if parsed is not None:
                    if hasattr(parsed, "model_dump_json"):
                        return str(parsed.model_dump_json())
                    return json.dumps(parsed, ensure_ascii=True)
                cands = getattr(response, "candidates", None)
                if isinstance(cands, (list, tuple)) and cands:
                    finish_reason = getattr(cands[0], "finish_reason", None)
            if not text:
                detail = f" (finish_reason={finish_reason})" if finish_reason is not None else ""
                raise ProviderError(
                    f"Gemini model '{model_config.model_name}' returned empty text{detail}."
                )
        return text


class OpenAICompatibleAdapter:
    """Generic HTTP OpenAI-compatible adapter (OpenRouter, Groq, DeepSeek, Ollama, LM Studio, etc.)."""

    def __init__(
        self,
        provider_spec: ProviderSpec,
        *,
        env: Mapping[str, str] | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.provider_spec = provider_spec
        self._env = env
        self._http_transport = http_transport

    def _make_client(self, timeout_sec: float) -> httpx.AsyncClient:
        if self._http_transport is not None:
            return httpx.AsyncClient(timeout=timeout_sec, transport=self._http_transport)
        return httpx.AsyncClient(timeout=timeout_sec)

    async def generate(
        self,
        prompt: str,
        system_prompt: str,
        model_config: ModelSpec,
        **kwargs: Any,
    ) -> str:
        base_url = normalize_base_url(self.provider_spec.base_url)
        if not base_url:
            raise ProviderError("OpenAI-compatible provider requires a non-empty `base_url`.")

        api_key = resolve_api_key(self.provider_spec, self._env)
        if self.provider_spec.api_key_env.strip() and not api_key:
            raise MissingCredentialsError(
                f"Environment variable '{self.provider_spec.api_key_env}' is not set."
            )

        temperature = float(kwargs.get("temperature", 0.85))
        max_output_tokens = int(kwargs.get("max_output_tokens", 260))
        timeout_sec = float(kwargs.get("timeout_sec") or self.provider_spec.timeout_sec)
        response_schema: dict[str, Any] | None = kwargs.get("response_schema")
        usage_out: TokenUsage | None = kwargs.get("usage_out")

        sys_text = system_prompt.strip()
        if response_schema is not None:
            schema_json = compact_json_schema(response_schema)
            sys_text = (
                f"{sys_text}\n\n"
                f"IMPORTANT: Respond ONLY with a single valid JSON object matching this JSON Schema "
                f"(no markdown fences, no commentary):\n{schema_json}"
            ).strip()

        messages: list[dict[str, str]] = []
        if sys_text:
            messages.append({"role": "system", "content": sys_text})
        messages.append({"role": "user", "content": prompt})

        headers: dict[str, str] = {"Content-Type": "application/json", "Accept": "application/json"}
        headers.update(self.provider_spec.extra_headers)
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        payload: dict[str, Any] = {
            "model": model_config.model_name,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_output_tokens,
        }
        if response_schema is not None:
            payload["response_format"] = {"type": "json_object"}

        merged_extra_body: dict[str, Any] = {}
        for src_extra in (self.provider_spec.extra_body, model_config.extra_body):
            if isinstance(src_extra, dict):
                for ek, ev in src_extra.items():
                    if ek not in {"model", "messages"}:
                        merged_extra_body[ek] = ev
        extra_keys = set(merged_extra_body.keys())
        payload.update(merged_extra_body)

        t_start = time.monotonic()

        async def _post_completion(req_payload: dict[str, Any]) -> tuple[httpx.Response, dict[str, Any]]:
            active_payload = dict(req_payload)
            rem = max(1.5, timeout_sec - (time.monotonic() - t_start))
            async with self._make_client(rem) as client:
                r = await asyncio.wait_for(
                    client.post(
                        f"{base_url}/chat/completions", headers=headers, json=active_payload
                    ),
                    timeout=rem,
                )
                if r.status_code in (400, 422) and (
                    "response_format" in active_payload or any(k in active_payload for k in extra_keys)
                ):
                    retry_payload = dict(active_payload)
                    retry_payload.pop("response_format", None)
                    for ek in extra_keys:
                        retry_payload.pop(ek, None)
                    rem_retry = max(1.5, timeout_sec - (time.monotonic() - t_start))
                    r = await asyncio.wait_for(
                        client.post(
                            f"{base_url}/chat/completions", headers=headers, json=retry_payload
                        ),
                        timeout=rem_retry,
                    )
                    active_payload = retry_payload
            return r, active_payload

        try:
            resp, sent_payload = await _post_completion(payload)
        except Exception as exc:
            raise ProviderError(f"{type(exc).__name__}: {exc}") from exc

        def _extract_choice_text(resp_obj: httpx.Response) -> tuple[str, Any, bool]:
            if resp_obj.status_code == 429:
                body_text = resp_obj.text[:400]
                retry_sec = parse_retry_after_seconds(resp_obj.headers.get("Retry-After"), body_text)
                kind = classify_rate_limit_kind(body_text, retry_sec)
                raise RateLimitError(
                    f"HTTP 429 from {base_url} ({model_config.model_name}): {body_text}",
                    kind=kind,
                    retry_after_sec=retry_sec,
                )
            if resp_obj.status_code >= 400:
                raise ProviderError(
                    f"HTTP {resp_obj.status_code} from {base_url} ({model_config.model_name}): {resp_obj.text[:300]}"
                )
            body = resp_obj.json()
            if usage_out is not None:
                usage_out.upstream_requests += 1
                usage = body.get("usage")
                if isinstance(usage, Mapping):
                    p_tok = _read_usage_int(usage, "prompt_tokens", "input_tokens")
                    c_tok = _read_usage_int(usage, "completion_tokens", "output_tokens")
                    details = usage.get("completion_tokens_details")
                    th_tok = (
                        _read_usage_int(details, "reasoning_tokens")
                        if isinstance(details, Mapping)
                        else 0
                    )
                    tot_tok = _read_usage_int(usage, "total_tokens")
                    if tot_tok > 0 or p_tok > 0 or c_tok > 0:
                        usage_out.input_tokens += p_tok
                        usage_out.output_tokens += c_tok
                        usage_out.thought_tokens += th_tok
                        # OpenAI completion_tokens already includes reasoning_tokens; do not double-count.
                        usage_out.total_tokens += tot_tok if tot_tok > 0 else (p_tok + c_tok)
                        usage_out.source = "provider"
            choices = body.get("choices") or []
            if not choices:
                raise ProviderError("OpenAI-compatible response contained no choices.")
            msg = choices[0].get("message") or {}
            content = msg.get("content") or ""
            if isinstance(content, list):
                content = "".join(
                    str(part.get("text", "")) for part in content if isinstance(part, dict)
                )
            return (
                str(content).strip(),
                choices[0].get("finish_reason"),
                bool(msg.get("reasoning") or msg.get("reasoning_content")),
            )

        text, finish_reason, reasoning_present = _extract_choice_text(resp)

        # Protocol-level recovery: reasoning models that hit finish_reason=length before emitting
        # final content often just need slightly higher max_tokens headroom.
        if (
            not text
            and reasoning_present
            and finish_reason == "length"
            and max_output_tokens < 4096
            and (timeout_sec - (time.monotonic() - t_start)) >= 5.0
        ):
            boosted_tokens = min(4096, max(1024, max_output_tokens * 2))
            retry_budget_payload = dict(sent_payload)
            retry_budget_payload["max_tokens"] = boosted_tokens
            try:
                resp2, _ = await _post_completion(retry_budget_payload)
            except Exception as exc:
                raise ProviderError(f"{type(exc).__name__}: {exc}") from exc
            text, finish_reason, reasoning_present = _extract_choice_text(resp2)

        if not text:
            raise ProviderError(
                "OpenAI-compatible response returned empty message content "
                f"(finish_reason={finish_reason}, reasoning_present={reasoning_present})."
            )
        return text


ANTHROPIC_DEFAULT_BASE_URL = "https://api.anthropic.com/v1"


class AnthropicCompatibleAdapter:
    """Generic HTTP Anthropic-compatible (`/v1/messages`) adapter with configurable `base_url`."""

    def __init__(
        self,
        provider_spec: ProviderSpec,
        *,
        env: Mapping[str, str] | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.provider_spec = provider_spec
        self._env = env
        self._http_transport = http_transport

    def _make_client(self, timeout_sec: float) -> httpx.AsyncClient:
        if self._http_transport is not None:
            return httpx.AsyncClient(timeout=timeout_sec, transport=self._http_transport)
        return httpx.AsyncClient(timeout=timeout_sec)

    async def generate(
        self,
        prompt: str,
        system_prompt: str,
        model_config: ModelSpec,
        **kwargs: Any,
    ) -> str:
        base_url = normalize_base_url(self.provider_spec.base_url) or ANTHROPIC_DEFAULT_BASE_URL
        api_key = resolve_api_key(self.provider_spec, self._env)
        if self.provider_spec.api_key_env.strip() and not api_key:
            raise MissingCredentialsError(
                f"Environment variable '{self.provider_spec.api_key_env}' is not set."
            )

        temperature = float(kwargs.get("temperature", 0.85))
        max_output_tokens = int(kwargs.get("max_output_tokens", 260))
        timeout_sec = float(kwargs.get("timeout_sec") or self.provider_spec.timeout_sec)
        image_bytes: bytes | None = kwargs.get("image_bytes")
        image_mime: str = str(kwargs.get("image_mime") or "image/png")
        response_schema: dict[str, Any] | None = kwargs.get("response_schema")
        usage_out: TokenUsage | None = kwargs.get("usage_out")

        sys_text = system_prompt.strip()
        if response_schema is not None:
            schema_json = compact_json_schema(response_schema)
            sys_text = (
                f"{sys_text}\n\n"
                f"IMPORTANT: Respond ONLY with a single valid JSON object matching this JSON Schema "
                f"(no markdown fences, no commentary):\n{schema_json}"
            ).strip()

        user_content: Any = prompt
        if image_bytes is not None and model_config.supports_vision:
            b64 = base64.b64encode(image_bytes).decode("ascii")
            user_content = [
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": image_mime, "data": b64},
                },
                {"type": "text", "text": prompt},
            ]

        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "anthropic-version": "2023-06-01",
        }
        headers.update(self.provider_spec.extra_headers)
        if api_key:
            headers["x-api-key"] = api_key

        payload: dict[str, Any] = {
            "model": model_config.model_name,
            "max_tokens": max_output_tokens,
            "temperature": temperature,
            "messages": [{"role": "user", "content": user_content}],
        }
        if sys_text:
            payload["system"] = sys_text

        try:
            async with self._make_client(timeout_sec) as client:
                resp = await asyncio.wait_for(
                    client.post(f"{base_url}/messages", headers=headers, json=payload),
                    timeout=timeout_sec,
                )
        except Exception as exc:
            raise ProviderError(f"{type(exc).__name__}: {exc}") from exc

        if resp.status_code == 429:
            body_text = resp.text[:400]
            retry_sec = parse_retry_after_seconds(resp.headers.get("Retry-After"), body_text)
            kind = classify_rate_limit_kind(body_text, retry_sec)
            raise RateLimitError(
                f"HTTP 429 from {base_url} ({model_config.model_name}): {body_text}",
                kind=kind,
                retry_after_sec=retry_sec,
            )

        if resp.status_code >= 400:
            raise ProviderError(
                f"HTTP {resp.status_code} from {base_url} ({model_config.model_name}): {resp.text[:300]}"
            )

        body = resp.json()
        if usage_out is not None:
            usage_out.upstream_requests += 1
            usage = body.get("usage")
            if isinstance(usage, Mapping):
                p_tok = _read_usage_int(usage, "input_tokens")
                c_tok = _read_usage_int(usage, "output_tokens")
                cache_create = _read_usage_int(usage, "cache_creation_input_tokens")
                cache_read = _read_usage_int(usage, "cache_read_input_tokens")
                eff_in = p_tok + cache_create + cache_read
                tot_tok = eff_in + c_tok
                if tot_tok > 0:
                    usage_out.input_tokens += eff_in
                    usage_out.output_tokens += c_tok
                    usage_out.total_tokens += tot_tok
                    usage_out.source = "provider"
        blocks = body.get("content") or []
        parts = [
            str(block.get("text", ""))
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        text = "".join(parts).strip()
        if not text:
            raise ProviderError("Anthropic-compatible response returned empty content.")
        return text


def create_adapter(
    provider_spec: ProviderSpec,
    *,
    env: Mapping[str, str] | None = None,
    http_transport: httpx.AsyncBaseTransport | None = None,
    custom_adapters: Mapping[str, LLMProviderAdapter] | None = None,
    provider_id: str = "",
) -> LLMProviderAdapter:
    """Instantiate or resolve an adapter cleanly by provider_id or `provider_spec.type`."""
    if custom_adapters:
        if provider_id and provider_id in custom_adapters:
            return custom_adapters[provider_id]
        if provider_spec.type in custom_adapters:
            return custom_adapters[provider_spec.type]

    if provider_spec.type == "gemini":
        return GeminiAdapter(provider_spec, env=env)
    if provider_spec.type in {"openai_compatible", "openai_compat"}:
        return OpenAICompatibleAdapter(provider_spec, env=env, http_transport=http_transport)
    if provider_spec.type in {"anthropic_compatible", "anthropic"}:
        return AnthropicCompatibleAdapter(provider_spec, env=env, http_transport=http_transport)
    raise ValueError(
        f"Unsupported LLM provider type '{provider_spec.type}'. "
        "Use 'openai_compatible', 'gemini', 'anthropic_compatible', or register a custom adapter."
    )
