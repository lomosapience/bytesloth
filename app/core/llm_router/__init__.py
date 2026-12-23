"""Provider-agnostic, config-driven LLM router package for ByteSloth."""

from app.core.llm_router.adapters import (
    AnthropicCompatibleAdapter,
    GeminiAdapter,
    LLMProviderAdapter,
    MissingCredentialsError,
    OpenAICompatibleAdapter,
    ProviderError,
    RateLimitError,
    RateLimitKind,
    classify_rate_limit_kind,
    is_transient_provider_error,
)
from app.core.llm_router.config import (
    DEFAULT_POOL_BUDGETS,
    LLMRouterConfig,
    ModelSpec,
    PoolBudget,
    PoolSpec,
    ProviderSpec,
    ResetPolicy,
    SchedulerHints,
    load_router_config,
    save_router_config,
)
from app.core.llm_router.router import (
    LLMRouter,
    RouterExhaustedError,
    RouterResponse,
    RouterStructuredResponse,
    estimate_input_tokens,
)
from app.core.llm_router.state import RouterStateStore, compute_reset_window

__all__ = [
    "AnthropicCompatibleAdapter",
    "DEFAULT_POOL_BUDGETS",
    "GeminiAdapter",
    "LLMProviderAdapter",
    "LLMRouter",
    "LLMRouterConfig",
    "MissingCredentialsError",
    "ModelSpec",
    "OpenAICompatibleAdapter",
    "PoolBudget",
    "PoolSpec",
    "ProviderError",
    "ProviderSpec",
    "RateLimitError",
    "RateLimitKind",
    "ResetPolicy",
    "RouterExhaustedError",
    "RouterResponse",
    "RouterStateStore",
    "RouterStructuredResponse",
    "SchedulerHints",
    "classify_rate_limit_kind",
    "compute_reset_window",
    "estimate_input_tokens",
    "is_transient_provider_error",
    "load_router_config",
    "save_router_config",
]
