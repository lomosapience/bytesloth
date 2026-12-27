"""Shared Pydantic schemas for ByteSloth core, AI brain, display drivers, and HTTP API."""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

MAX_CAPTION_LENGTH = 70


def sanitize_caption(text: str, max_length: int = MAX_CAPTION_LENGTH) -> str:
    """Normalize caption to clean printable ASCII suitable for 1-bit e-ink bitmap fonts."""
    if not text:
        return "Loading caffeine..."

    replacements = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2026": "...",
        "\u00b0": " deg ",
        "\u00e7": "c",
        "\u00c7": "C",
    }
    cleaned = text
    for src, dst in replacements.items():
        cleaned = cleaned.replace(src, dst)

    cleaned = unicodedata.normalize("NFKD", cleaned)
    cleaned = cleaned.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[\r\n\t]+", " ", cleaned)
    cleaned = re.sub(r"[^\x20-\x7e]", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    if not cleaned:
        return "Still compiling..."

    if len(cleaned) > max_length:
        truncated = cleaned[: max_length - 3].rstrip(" ,;:-")
        cleaned = f"{truncated}..."
    return cleaned


class BrainOutput(BaseModel):
    """Structured output returned by an LLM provider for every sloth behavior decision."""

    emotion: str = Field(description="Valid sprite emotion key from the active plugin's sprites map.")
    caption: str = Field(
        description="Witty, sarcastic-yet-cozy English quip, strictly <= 70 plain ASCII chars, no emojis."
    )
    memory_note: str = Field(
        default="",
        description="Optional short observation (<= 140 ASCII chars) worth remembering in episodic memory.",
    )
    reason: str = Field(
        default="",
        description="Concise 1-sentence factual reason explaining why ByteSloth switched to this emotion and caption.",
    )

    @field_validator("caption", mode="before")
    @classmethod
    def _clean_caption(cls, value: str) -> str:
        return sanitize_caption(str(value))

    @field_validator("memory_note", mode="before")
    @classmethod
    def _clean_memory_note(cls, value: Any) -> str:
        if value is None or str(value).strip() == "":
            return ""
        return sanitize_caption(str(value), max_length=140)

    @field_validator("reason", mode="before")
    @classmethod
    def _clean_reason(cls, value: Any) -> str:
        if value is None or str(value).strip() == "":
            return ""
        return sanitize_caption(str(value), max_length=220)


class ActiveFrameState(BaseModel):
    """Rendered frame decision combining the winning plugin, emotion, caption, and sleep flag."""

    plugin_id: str
    plugin_name: str
    emotion: str
    caption: str
    is_sleep: bool = False
    badge: str = "SLOTH"

    @field_validator("caption", mode="before")
    @classmethod
    def _clean_caption(cls, value: str) -> str:
        return sanitize_caption(str(value))


class DisplayStatus(BaseModel):
    backend: str
    width: int = 250
    height: int = 122
    last_refresh_mode: Literal["full", "partial", "none"] = "none"
    total_updates: int = 0
    partial_since_full: int = 0
    full_refresh_every: int = 8
    last_updated_iso: str | None = None


class BehaviorSnapshot(BaseModel):
    plugin_id: str
    emotion: str
    caption: str
    is_sleep: bool = False


class BehaviorTransition(BaseModel):
    from_state: BehaviorSnapshot | None = Field(default=None, alias="from")
    to_state: BehaviorSnapshot = Field(alias="to")

    model_config = {"populate_by_name": True}


class HistoryEntry(BaseModel):
    """AI-native structured behavior change log entry (persisted as JSONL in ./data/behavior_log.jsonl)."""

    timestamp: str
    created_at: str
    trigger: str
    source: str
    transition: BehaviorTransition
    reason: str
    plugin_id: str
    emotion: str
    caption: str
    is_sleep: bool = False
    used_llm: bool = False
    model: str = ""
    provider_name: str = ""
    memory_note: str = ""
    context_snapshot: dict[str, Any] = Field(default_factory=dict)
    context_summary: str = ""
    prompt_preview: str = ""


class PreviewRequest(BaseModel):
    plugin_id: str
    emotion: str
    caption: str | None = None
    is_sleep: bool | None = None


class CustomMessageRequest(BaseModel):
    caption: str = Field(min_length=1, max_length=140)
    plugin_id: str | None = None
    emotion: str | None = None


class DirectChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1200)
    source: str = Field(default="web_admin", max_length=32)
    sender_id: str = Field(default="admin", max_length=64)


class PluginUpdateRequest(BaseModel):
    enabled: bool | None = None
    settings: dict[str, Any] | None = None


class AnimationConfigRequest(BaseModel):
    enabled: bool | None = None
    interval_seconds: float | None = Field(default=None, ge=0.2, le=300.0)
    cadence_mode: Literal["web", "eink", "custom"] | None = None


class ProposalStatusRequest(BaseModel):
    status: Literal["pending", "applied", "dismissed", "rolled_back"]
    reason: str = Field(default="", max_length=200)


class EvolutionWishCreateRequest(BaseModel):
    """Add a 1-line owner steering wish consumed by the next Evolution cycle."""

    text: str = Field(min_length=3, max_length=220)


class PluginDateEventRequest(BaseModel):
    """Add a recurring date (`date_events`) or scheduled date+time (`calendar_events`) entry."""

    setting_key: str = "events"
    date: str = Field(min_length=4, max_length=16, description="Date as MM-DD or YYYY-MM-DD.")
    time: str | None = Field(
        default=None,
        max_length=8,
        description="Optional local time as HH:MM (required for calendar_events).",
    )
    description: str = Field(min_length=1, max_length=240)


class EventMappingOutput(BaseModel):
    """Structured AI suggestion returned when a user adds a custom date/occasion in Admin Dashboard."""

    emotion: str = Field(description="Best matching existing sprite emotion key from the plugin's sprites map.")
    badge: str = Field(description="Short uppercase ASCII badge <= 12 chars for the e-ink top bar.")
    fit_quality: Literal["great", "partial", "missing"] = Field(
        description="How well the plugin's existing sprites represent this occasion."
    )
    reason: str = Field(
        description="Concise 1-sentence explanation of why this face was chosen or what is missing."
    )
    suggest_proposal: bool = Field(
        default=False,
        description="True if creating a dedicated new sprite/emotion or plugin tweak would noticeably improve this occasion.",
    )
    proposal_title: str = Field(default="", description="Optional proposal title <= 80 chars if suggest_proposal is True.")
    proposal_category: Literal["new_sprites", "new_plugin", "system_prompt", "code_improvement"] = "new_sprites"
    proposal_expected_impact: str = Field(default="", description="Optional 1-sentence impact summary.")
    proposal_agy_prompt: str = Field(default="", description="Optional self-contained agy CLI prompt.")

    @field_validator("badge", mode="before")
    @classmethod
    def _clean_badge(cls, value: str) -> str:
        return sanitize_caption(str(value), max_length=12).upper()

    @field_validator("reason", mode="before")
    @classmethod
    def _clean_reason(cls, value: str) -> str:
        return sanitize_caption(str(value), max_length=220)


# ---- v2.0 Priority Model Router & Autonomous Soul Schemas ----


class ModelProviderConfig(BaseModel):
    """Single LLM provider entry persisted in `./data/models_chain.json`."""

    id: str
    name: str = Field(min_length=1, max_length=80)
    provider_type: Literal["openai_compat", "gemini_native"] = "openai_compat"
    base_url: str = ""
    api_key: str = ""
    model: str = Field(min_length=1, max_length=160)
    timeout_sec: float = Field(default=10.0, ge=1.0, le=120.0)
    enabled: bool = True
    priority: int = Field(default=1, ge=1)


class ModelProviderCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    provider_type: Literal["openai_compat", "gemini_native"] = "openai_compat"
    base_url: str = ""
    api_key: str = ""
    model: str = Field(min_length=1, max_length=160)
    timeout_sec: float = Field(default=10.0, ge=1.0, le=120.0)
    enabled: bool = True
    priority: int | None = Field(default=None, ge=1)


class ModelProviderUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    provider_type: Literal["openai_compat", "gemini_native"] | None = None
    base_url: str | None = None
    api_key: str | None = None
    clear_api_key: bool = False
    model: str | None = Field(default=None, min_length=1, max_length=160)
    timeout_sec: float | None = Field(default=None, ge=1.0, le=120.0)
    enabled: bool | None = None
    priority: int | None = Field(default=None, ge=1)


class ModelMoveRequest(BaseModel):
    direction: Literal["up", "down"]


class ModelReorderRequest(BaseModel):
    ordered_ids: list[str] = Field(min_length=1)


class ModelFetchRequest(BaseModel):
    provider_type: Literal["openai_compat", "gemini_native"] = "openai_compat"
    base_url: str = ""
    api_key: str = ""
    provider_id: str | None = None


class AddMemoryRequest(BaseModel):
    text: str = Field(min_length=2, max_length=220)
    category: str = Field(default="custom", max_length=40)


class SimulateIsolationRequest(BaseModel):
    offline_minutes: int | None = Field(default=None, ge=1, le=10080)
    cabin_fever: int | None = Field(default=None, ge=0, le=100)


class SimulateReconnectionRequest(BaseModel):
    offline_minutes: int | None = Field(default=None, ge=30, le=10080)


class PluginActionRequest(BaseModel):
    """Generic JSON payload dispatched to `POST /api/plugins/{plugin_id}/action/{action}`."""

    payload: dict[str, Any] = Field(default_factory=dict)


class RotationConfigRequest(BaseModel):
    """Configure how often all-day high-priority spotlight plugins win over rotating plugins."""

    spotlight_every_n_cycles: int = Field(ge=1, le=20)


# ---- Unified Generic LLM Pool Router Schemas (`./data/config/llm_router.yaml`) ----


class RouterResetPolicyInput(BaseModel):
    """Timezone-aware daily quota reset policy for the unified LLM router."""

    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    reset_time: str = Field(default="00:00", pattern=r"^([01]\d|2[0-3]):([0-5]\d)$")
    buffer_minutes: int = Field(default=1, ge=0, le=60)


class RouterProviderUpsertRequest(BaseModel):
    """Create or update a generic LLM protocol provider in the Pool Router config."""

    type: str = Field(min_length=1, max_length=40)
    base_url: str = ""
    api_key_env: str = Field(default="", max_length=100)
    timeout_sec: float = Field(default=15.0, ge=1.0, le=180.0)
    extra_headers: dict[str, str] = Field(default_factory=dict)
    extra_body: dict[str, Any] = Field(default_factory=dict)
    reset_policy: RouterResetPolicyInput | None = None
    enabled: bool = True

    @model_validator(mode="before")
    @classmethod
    def _reject_inline_secrets(cls, data: Any) -> Any:
        if isinstance(data, dict) and ("api_key" in data or "secret" in data):
            raise ValueError(
                "Do not pass raw API keys; configure `api_key_env` with the environment variable name instead."
            )
        return data


class RouterFetchModelsRequest(BaseModel):
    """Fetch remote/local model IDs for any Pool Router protocol using `api_key_env`."""

    provider_type: str = Field(default="", max_length=40)
    base_url: str = ""
    api_key_env: str = ""
    provider_id: str | None = None
    extra_headers: dict[str, str] = Field(default_factory=dict)


class RouterProbeDiscoveredRequest(BaseModel):
    """Run capped 1-letter smoke probes against discovered models on a provider."""

    models: list[str] = Field(default_factory=list, max_length=10)
    force: bool = False


class RouterModelUpsertRequest(BaseModel):
    """Create or update a model entry and its optional limits/pool memberships."""

    provider: str = Field(min_length=1, max_length=64)
    model_name: str = Field(min_length=1, max_length=180)
    rpm: int | None = Field(default=None, ge=1)
    tpm: int | None = Field(default=None, ge=1000)
    rpd: int | None = Field(default=None, ge=1)
    max_input_tokens: int | None = Field(default=None, ge=100)
    supports_vision: bool = True
    default_cooldown_sec: float = Field(default=60.0, ge=1.0, le=3600.0)
    enabled: bool = True
    pools: list[str] | None = None
    extra_body: dict[str, Any] = Field(default_factory=dict)
    intelligence: float | None = Field(default=None, ge=0.5, le=5.0)
    verify: bool = False


class RouterPoolUpsertRequest(BaseModel):
    """Create or update a routing pool and its model list/weights/strategy/fallback."""

    models: list[str] = Field(default_factory=list)
    weights: dict[str, int] = Field(default_factory=dict)
    strategy: Literal["round_robin", "priority"] | None = None
    fallback_pool: str | None = None
    description: str = Field(default="", max_length=240)


class RouterPoolReorderRequest(BaseModel):
    """Reorder the model list of an existing routing pool without altering other fields."""

    models: list[str] = Field(min_length=1)


class RouterYamlUpdateRequest(BaseModel):
    """Replace `./data/config/llm_router.yaml` after full Pydantic validation."""

    yaml_text: str = Field(min_length=1)
