"""Config-driven schema and YAML/JSON loader for the provider-agnostic ByteSloth LLM Router."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_PARAM_SIZE_RE = re.compile(r"(?<![a-z0-9])(\d+(?:\.\d+)?)\s*([bm])(?![a-z0-9])", re.I)


def round_half_brain(value: float) -> float:
    """Clamp a brain smartness score into [0.5, 5.0] rounded to the nearest 0.5 step."""
    clamped = max(0.5, min(5.0, float(value)))
    return max(0.5, min(5.0, round(clamped * 2.0) / 2.0))


def estimate_model_intelligence(model_name: str, model_id: str = "") -> tuple[float, str]:
    """Heuristically estimate a model's smartness on a 0.5..5.0 brain scale (0.5 steps)."""
    text = f"{model_name or ''} {model_id or ''}".lower()

    # 1. Prefer explicit total parameter size (ignoring MoE active counts like `a4b`, `a3b`, `a55b`)
    sizes: list[tuple[float, str]] = []
    for m in _PARAM_SIZE_RE.finditer(text):
        num = float(m.group(1))
        unit = m.group(2).lower()
        size_b = num / 1000.0 if unit == "m" else num
        raw_lbl = f"{m.group(1)}{unit.upper()}"
        sizes.append((size_b, raw_lbl))

    if sizes:
        size_b, lbl = max(sizes, key=lambda pair: pair[0])
        if size_b >= 300:
            score, tier = 5.0, f"Ultra ({lbl})"
        elif size_b >= 100:
            score, tier = 4.5, f"Heavy ({lbl})"
        elif size_b >= 60:
            score, tier = 4.0, f"Large ({lbl})"
        elif size_b >= 24:
            score, tier = 3.5, f"Mid-Large ({lbl})"
        elif size_b >= 12:
            score, tier = 3.0, f"Medium ({lbl})"
        elif size_b >= 6.5:
            score, tier = 2.5, f"Compact ({lbl})"
        elif size_b >= 3.0:
            score, tier = 2.0, f"Small ({lbl})"
        elif size_b >= 1.3:
            score, tier = 1.5, f"Tiny ({lbl})"
        elif size_b >= 0.5:
            score, tier = 1.0, f"Micro ({lbl})"
        else:
            score, tier = 0.5, f"Nano ({lbl})"

        if any(tok in text for tok in ("reasoning", "deepseek-r1", "-r1", "think")):
            score += 0.5
        if "nano" in text and size_b < 40 and ("a3b" in text or size_b < 15):
            score -= 0.5
        return round_half_brain(score), tier

    # 2. Fallback to well-known model family names when no explicit param size is present
    if any(
        tok in text
        for tok in ("hydrogen", "helium", "neon", "carbon", "opus", "gpt-5", "gpt-4.5", "ultra", "deepseek-r1")
    ) or re.search(r"\b(?:o3|o1)\b(?!-mini)", text):
        return 5.0, "Frontier"
    if any(tok in text for tok in ("gemini-3.8", "gemini-3.9", "gemini-3-flash", "sonnet")) or re.search(
        r"gpt-4o(?!-mini)|gpt-4\.1(?!-mini|-nano)|\b(?:pro|super)\b", text
    ):
        return 4.5, "Pro / Flagship Flash"
    if any(
        tok in text
        for tok in ("gemini-3.7", "gemini-3.6", "deepseek-v3", "deepseek-chat")
    ) or re.search(r"gemini-(?:3\.5|2\.5)-flash(?!-lite)|\blarge\b", text):
        return 4.0, "Strong Flash"
    if any(
        tok in text
        for tok in ("haiku", "o3-mini", "o4-mini", "o1-mini", "gpt-4o-mini", "gpt-4.1-mini", "lightning", "flint")
    ) or re.search(r"\bmedium\b", text):
        return 3.5, "Fast Smart"
    if "openrouter/free" in text or re.search(r"\b(?:auto|router)\b", text):
        return 3.0, "Auto / General"
    if any(tok in text for tok in ("flash-lite", "flash_lite", "gpt-4.1-nano")) or re.search(
        r"\b(?:lite|small|mini)\b", text
    ):
        return 2.5, "Flash-Lite"
    if re.search(r"\b(?:tiny|micro)\b", text):
        return 1.5, "Tiny"
    if re.search(r"\bnano\b", text):
        return 1.0, "Nano"
    return 3.0, "Estimated"


class ResetPolicy(BaseModel):
    """Timezone-aware daily quota reset policy (e.g., Midnight PT + 1 minute buffer)."""

    model_config = ConfigDict(extra="forbid")

    timezone: str = Field(
        default="America/Los_Angeles",
        description="IANA timezone name for daily quota resets (e.g. 'America/Los_Angeles', 'UTC').",
    )
    reset_time: str = Field(
        default="00:00",
        description="Local 24-hour HH:MM reset time in `timezone`.",
    )
    buffer_minutes: int = Field(
        default=1,
        ge=0,
        le=60,
        description="Safety buffer added after reset_time before re-enabling exhausted models.",
    )

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        tz_name = str(value or "").strip()
        try:
            ZoneInfo(tz_name)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Invalid IANA timezone in reset_policy: {value!r}") from exc
        return tz_name

    @field_validator("reset_time")
    @classmethod
    def _validate_reset_time(cls, value: str) -> str:
        clean = str(value or "").strip()
        if not HHMM_RE.match(clean):
            raise ValueError(f"reset_time must be HH:MM (00:00-23:59), got {value!r}")
        return clean

    @property
    def reset_hour_minute(self) -> tuple[int, int]:
        hh, mm = self.reset_time.split(":")
        return int(hh), int(mm)


class ProviderSpec(BaseModel):
    """Connection config for one LLM provider; API keys are ALWAYS referenced via env var name."""

    model_config = ConfigDict(extra="forbid")

    type: str = Field(
        min_length=1,
        description="Adapter type (e.g. 'gemini', 'openai_compatible', or custom registered adapter).",
    )
    api_key_env: str = Field(
        default="",
        description="Environment variable name holding the API key (e.g. 'GEMINI_API_KEY'). Empty for keyless local servers.",
    )
    base_url: str = Field(
        default="",
        description="Optional base URL for OpenAI-compatible endpoints (OpenRouter, Groq, DeepSeek, Ollama).",
    )
    timeout_sec: float = Field(default=15.0, ge=1.0, le=180.0)
    extra_headers: dict[str, str] = Field(default_factory=dict)
    extra_body: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional provider-specific extra JSON request fields merged into request payloads.",
    )
    reset_policy: ResetPolicy | None = Field(
        default=None,
        description="Optional provider-specific reset policy overriding the global reset_policy.",
    )
    enabled: bool = Field(
        default=True,
        description="Disable a provider temporarily without deleting its configuration.",
    )

    @model_validator(mode="before")
    @classmethod
    def _reject_inline_secrets(cls, data: Any) -> Any:
        if isinstance(data, dict) and ("api_key" in data or "secret" in data):
            raise ValueError(
                "Do not store raw API keys in router config; set `api_key_env` to an environment variable name instead."
            )
        return data

    @field_validator("type")
    @classmethod
    def _normalize_type(cls, value: str) -> str:
        clean = str(value or "").strip().lower()
        if not clean:
            raise ValueError("Provider type cannot be empty.")
        return clean


class ModelSpec(BaseModel):
    """Single model definition with optional rate limits and input token safety cap."""

    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1, description="Key inside `providers`.")
    model_name: str = Field(min_length=1, description="Exact model identifier expected by the provider.")
    rpm: int | None = Field(default=None, ge=1, description="Optional requests per minute limit (None = unlimited).")
    tpm: int | None = Field(default=None, ge=1000, description="Optional tokens per minute limit (None = unlimited).")
    rpd: int | None = Field(default=None, ge=1, description="Optional requests per day limit (None = unlimited).")
    max_input_tokens: int | None = Field(
        default=None,
        ge=100,
        description="Optional explicit input token safety cap (bounded by 85% of TPM if TPM is set).",
    )
    supports_vision: bool = Field(
        default=True,
        description="Whether this model accepts image attachments (multimodal).",
    )
    default_cooldown_sec: float = Field(
        default=60.0,
        ge=1.0,
        le=3600.0,
        description="Cooldown seconds after a per-minute 429 (RPM/TPM) error when Retry-After is absent.",
    )
    enabled: bool = Field(
        default=True,
        description="Disable a model temporarily without removing it from pools.",
    )
    extra_body: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional model-specific extra JSON request fields merged over provider extra_body.",
    )
    intelligence: float | None = Field(
        default=None,
        ge=0.5,
        le=5.0,
        description="Optional manual smartness rating from 0.5 to 5.0 brains (0.5 steps). Auto-estimated when omitted.",
    )

    @field_validator("intelligence")
    @classmethod
    def _validate_intelligence(cls, value: float | None) -> float | None:
        if value is None:
            return None
        return round_half_brain(value)

    def effective_intelligence(self, model_id: str = "") -> tuple[float, bool, str]:
        """Return `(score_0_5_to_5_0, is_manual, label)`."""
        if self.intelligence is not None:
            return round_half_brain(self.intelligence), True, "Custom"
        score, label = estimate_model_intelligence(self.model_name, model_id)
        return score, False, label

    def effective_max_input_tokens(self) -> int | None:
        """Compute strict input-token guard (leaves headroom under TPM for response tokens)."""
        if self.tpm is not None:
            tpm_guard = max(256, int(self.tpm * 0.85))
            if self.max_input_tokens is not None:
                return min(int(self.max_input_tokens), tpm_guard)
            return tpm_guard
        if self.max_input_tokens is not None:
            return int(self.max_input_tokens)
        return None


class PoolBudget(BaseModel):
    """Per-pool prompt context & output token budget (single source of truth replacing BrainPowerProfile)."""

    model_config = ConfigDict(extra="forbid")

    memory_limit: int = Field(default=14, ge=1, le=80)
    recent_log_limit: int = Field(default=14, ge=1, le=60)
    max_output_tokens: int = Field(default=380, ge=64, le=4096)
    shared_sprite_limit: int = Field(default=40, ge=4, le=128)
    deck_refresh_hours: int = Field(default=4, ge=1, le=24)
    deck_items_per_bucket: int = Field(default=12, ge=3, le=12)


DEFAULT_POOL_BUDGETS: dict[str, PoolBudget] = {
    "evolution": PoolBudget(
        memory_limit=45,
        recent_log_limit=25,
        max_output_tokens=2400,
        shared_sprite_limit=64,
        deck_refresh_hours=6,
        deck_items_per_bucket=12,
    ),
    "smart": PoolBudget(
        memory_limit=30,
        recent_log_limit=20,
        max_output_tokens=900,
        shared_sprite_limit=64,
        deck_refresh_hours=4,
        deck_items_per_bucket=12,
    ),
    "pulse": PoolBudget(
        memory_limit=14,
        recent_log_limit=14,
        max_output_tokens=380,
        shared_sprite_limit=40,
        deck_refresh_hours=4,
        deck_items_per_bucket=12,
    ),
}


class PoolSpec(BaseModel):
    """Named capability tier containing round-robin models, context budget, and optional fallback_pool."""

    model_config = ConfigDict(extra="forbid")

    models: list[str] = Field(default_factory=list, description="Ordered list of model IDs from `models`.")
    weights: dict[str, int] = Field(
        default_factory=dict,
        description="Optional positive integer weights per model ID for weighted round-robin.",
    )
    fallback_pool: str | None = Field(
        default=None,
        description="Optional next pool name if all models in this pool are unavailable/exhausted.",
    )
    strategy: Literal["round_robin", "priority"] | None = Field(
        default=None,
        description=(
            "Model selection strategy: 'priority' always starts from index 0; "
            "'round_robin' rotates across calls. Defaults to 'priority' for 'evolution' "
            "and 'round_robin' for other pools."
        ),
    )
    budget: PoolBudget | None = Field(
        default=None,
        description="Optional per-pool prompt depth & token budget overriding built-in tier defaults.",
    )
    description: str = Field(default="")

    @field_validator("weights")
    @classmethod
    def _validate_weights(cls, value: dict[str, int]) -> dict[str, int]:
        cleaned: dict[str, int] = {}
        for k, v in (value or {}).items():
            iv = int(v)
            if iv < 1:
                raise ValueError(f"Pool weight for '{k}' must be >= 1, got {v}")
            cleaned[str(k)] = iv
        return cleaned


class SchedulerHints(BaseModel):
    """Optional scheduling hints exposed to ByteSloth runtime & cron helpers."""

    model_config = ConfigDict(extra="forbid")

    timezone: str = Field(default="America/Los_Angeles")
    evolution_window: str = Field(
        default="00:05",
        description="Preferred HH:MM time (in `timezone`) shortly after quota reset for daily evolution.",
    )
    evolution_cron: str = Field(
        default="5 0 * * *",
        description="Optional cron hint for daily evolution reflection.",
    )
    evolution_interval_hours: int = Field(
        default=24,
        ge=1,
        le=168,
        description="Hours between evolution runs (24 = daily at evolution_window; <24 for local/unlimited setups).",
    )
    smart_interval_minutes: int = Field(default=15, ge=1, le=1440)
    pulse_interval_minutes: int = Field(
        default=5,
        ge=1,
        le=1440,
        description="Base routine e-ink refresh cadence (minutes) when the `pulse` pool drives the brain loop.",
    )
    reflection_target_minutes: int = Field(
        default=90,
        ge=10,
        le=1440,
        description="Target wall-clock gap between soul reflections (keeps `smart` quota stable at fast cadences).",
    )
    adaptive_cadence: bool = Field(
        default=True,
        description="Stretch the pulse cadence automatically as the pool's remaining daily quota shrinks.",
    )
    max_pulse_interval_minutes: int = Field(
        default=30,
        ge=1,
        le=1440,
        description="Upper bound for the adaptive pulse cadence when quota is nearly exhausted.",
    )


class LLMRouterConfig(BaseModel):
    """Top-level provider-agnostic router configuration loaded from YAML or JSON."""

    model_config = ConfigDict(extra="forbid")

    version: int = Field(default=1, ge=1)
    reset_policy: ResetPolicy = Field(default_factory=ResetPolicy)
    providers: dict[str, ProviderSpec] = Field(default_factory=dict)
    models: dict[str, ModelSpec] = Field(default_factory=dict)
    pools: dict[str, PoolSpec] = Field(default_factory=dict)
    scheduler: SchedulerHints = Field(default_factory=SchedulerHints)

    @model_validator(mode="after")
    def _validate_references_and_cycles(self) -> "LLMRouterConfig":
        for model_id, mspec in self.models.items():
            if mspec.provider not in self.providers:
                raise ValueError(
                    f"Model '{model_id}' references unknown provider '{mspec.provider}'."
                )

        for pool_name, pspec in self.pools.items():
            for mid in pspec.models:
                if mid not in self.models:
                    raise ValueError(
                        f"Pool '{pool_name}' references unknown model '{mid}'."
                    )
            for mid in pspec.weights:
                if mid not in pspec.models:
                    raise ValueError(
                        f"Pool '{pool_name}' weight references model '{mid}' not listed in pool.models."
                    )
            if pspec.fallback_pool is not None and pspec.fallback_pool not in self.pools:
                raise ValueError(
                    f"Pool '{pool_name}' fallback_pool references unknown pool '{pspec.fallback_pool}'."
                )

        # Detect fallback_pool cycles
        for start_pool in self.pools:
            visited: set[str] = set()
            cur: str | None = start_pool
            while cur is not None:
                if cur in visited:
                    raise ValueError(f"Cyclic fallback_pool chain detected involving '{cur}'.")
                visited.add(cur)
                cur = self.pools[cur].fallback_pool

        return self

    def effective_reset_policy(self, provider_id: str) -> ResetPolicy:
        pspec = self.providers.get(provider_id)
        if pspec is not None and pspec.reset_policy is not None:
            return pspec.reset_policy
        return self.reset_policy

    def effective_pool_budget(self, pool_name: str) -> PoolBudget:
        pspec = self.pools.get(pool_name)
        if pspec is not None and pspec.budget is not None:
            return pspec.budget
        return DEFAULT_POOL_BUDGETS.get(pool_name, PoolBudget())

    def effective_pool_strategy(self, pool_name: str) -> Literal["round_robin", "priority"]:
        pspec = self.pools.get(pool_name)
        if pspec is not None and pspec.strategy is not None:
            return pspec.strategy
        return "priority" if pool_name == "evolution" else "round_robin"


def load_router_config(path: Path) -> LLMRouterConfig:
    """Load and validate an `LLMRouterConfig` from a `.yaml`, `.yml`, or `.json` file."""
    if not path.exists():
        raise FileNotFoundError(f"LLM router config file not found: {path}")
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        raw = json.loads(text)
    else:
        raw = yaml.safe_load(text)
    if not isinstance(raw, dict):
        raise ValueError(f"LLM router config must be a mapping, got {type(raw).__name__}")
    return LLMRouterConfig.model_validate(raw)


def save_router_config(config: LLMRouterConfig, path: Path) -> None:
    """Validate and atomically write an `LLMRouterConfig` to a YAML or JSON file."""
    payload = config.model_dump(mode="json", exclude_none=True)
    validated = LLMRouterConfig.model_validate(payload)
    clean_payload = validated.model_dump(mode="json", exclude_none=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() == ".json":
        text = json.dumps(clean_payload, indent=2, ensure_ascii=True) + "\n"
    else:
        text = yaml.safe_dump(clean_payload, sort_keys=False, allow_unicode=False)

    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
