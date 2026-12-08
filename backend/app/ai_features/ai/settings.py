"""
AI configuration. One env var switches the whole stack from laptop to production:

    development (default)   AI_MODEL=heuristic          offline, no keys, no network, deterministic
    local LLM               AI_MODEL=ollama:qwen2.5:7b  (+ OLLAMA_BASE_URL)
    production              AI_MODEL=anthropic:claude-sonnet-5-5   (+ ANTHROPIC_API_KEY)
                            AI_FALLBACK_MODELS=openai:gpt-5        (optional)

Any Pydantic AI model id works ("provider:model"). Production refuses the offline models.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator, Literal

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR = Path(__file__).resolve().parent
OFFLINE_MODELS = frozenset({"heuristic", "test"})


class AISettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AI_", env_file=".env", extra="ignore", populate_by_name=True
    )

    env: str = Field(
        "development", validation_alias=AliasChoices("AI_ENV", "APP_ENV", "ENVIRONMENT")
    )
    model: str = "heuristic"
    fast_model: str = ""  # lower-cost, low-latency tier for reasoning/verification/decision tasks
    nano_model: str = ""  # ultra-low-cost tier for high-volume micro-classification tasks
    fallback_models: str = ""  # comma separated, tried in order if the primary fails
    google_api_key: SecretStr | None = Field(default=None, validation_alias="GOOGLE_API_KEY")
    openai_api_key: SecretStr | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    engine: Literal["auto", "pydantic_ai", "dspy"] = "pydantic_ai"
    dspy_lm: str | None = None  # explicit LiteLLM name; default is derived from `model`

    timeout_seconds: float = 90.0
    max_tokens: int = 8192
    temperature: float | None = (
        None  # unset = deterministic 0.0 for non-reasoning models
    )
    thinking_budget_extraction: int = 0  # fast structured extraction on Gemini thinking models
    thinking_budget_reasoning: int = 256  # bounded reasoning for analysis/verification tasks
    reasoning_effort_extraction: Literal["none", "minimal", "low", "medium", "high"] = "low"
    reasoning_effort_reasoning: Literal["none", "minimal", "low", "medium", "high"] = "low"
    output_retries: int = 2  # Pydantic AI re-asks the model when output fails validation
    request_limit: int = 6  # hard cap on model calls per extraction

    cache_enabled: bool = True  # content-addressed L1 LRU + L2 Redis response cache
    cache_ttl_seconds: int = 86400

    use_compiled: bool = True  # load DSPy-optimized prompts from compiled_dir when present
    compiled_dir: Path = PACKAGE_DIR / "compiled"

    @property
    def is_production(self) -> bool:
        return self.env.strip().lower() in {"production", "prod"}

    @property
    def model_chain(self) -> list[str]:
        return [
            self.model.strip().strip("\"'"),
            *[
                m.strip().strip("\"'")
                for m in self.fallback_models.split(",")
                if m.strip().strip("\"'")
            ],
        ]

    def _inferred_tier_model(self, tier: Literal["primary", "fast", "nano"]) -> str | None:
        if tier == "primary" or self.offline:
            return None
        explicit = (self.fast_model if tier == "fast" else self.nano_model).strip().strip("\"'")
        if explicit:
            return explicit
        primary = self.model.strip().strip("\"'")
        low = primary.lower()
        if low in {"openai:gpt-5.4", "openai-chat:gpt-5.4"}:
            prefix = primary.split(":", 1)[0]
            return f"{prefix}:gpt-5.4-mini" if tier == "fast" else f"{prefix}:gpt-5.4-nano"
        if low in {"openai:gpt-5", "openai-chat:gpt-5"}:
            prefix = primary.split(":", 1)[0]
            return f"{prefix}:gpt-5-mini" if tier == "fast" else f"{prefix}:gpt-5-nano"
        if low in {"openai:gpt-4.1", "openai-chat:gpt-4.1"}:
            prefix = primary.split(":", 1)[0]
            return f"{prefix}:gpt-4.1-mini"
        return None

    def model_chain_for_tier(self, tier: Literal["primary", "fast", "nano"] = "primary") -> list[str]:
        base = self.model_chain
        if tier == "primary" or self.offline:
            return base
        ordered: list[str] = []
        if tier == "nano":
            nano = self._inferred_tier_model("nano")
            if nano:
                ordered.append(nano)
            fast = self._inferred_tier_model("fast")
            if fast and fast not in ordered:
                ordered.append(fast)
        elif tier == "fast":
            fast = self._inferred_tier_model("fast")
            if fast:
                ordered.append(fast)
        for m in base:
            if m and m not in ordered:
                ordered.append(m)
        return ordered

    @property
    def offline(self) -> bool:
        return self.model.strip().strip("\"'") in OFFLINE_MODELS


@lru_cache
def get_ai_settings() -> AISettings:
    return AISettings()


_company_ai_override: ContextVar[AISettings | None] = ContextVar("company_ai_override", default=None)


def get_effective_ai_settings() -> AISettings:
    """Return per-company BYOK AISettings override when active, else global platform AISettings."""
    override = _company_ai_override.get()
    return override if override is not None else get_ai_settings()


def build_company_ai_settings(company: Any | None) -> AISettings | None:
    """Construct a scoped AISettings using ONLY the company's own encrypted API key.

    Never falls back to host/developer API keys for live AI providers.
    When running offline (`heuristic`/`test` models), returns None so local/test runs continue cleanly.
    """
    base = get_ai_settings()
    if base.offline:
        return None

    encrypted = getattr(company, "byok_api_key_encrypted", None) if company is not None else None
    provider = (getattr(company, "byok_provider", None) or "").strip().lower() if company is not None else ""

    if not encrypted or provider not in {"openai", "google", "anthropic"}:
        from app.core.exceptions import AppException

        raise AppException(
            "Please add your own AI API key (OpenAI, Google Gemini, or Anthropic) in Billing & AI before running AI analysis.",
            status_code=402,
        )

    from app.modules.billing.service import DEFAULT_PROVIDER_MODELS, decrypt_byok_api_key

    raw_key = decrypt_byok_api_key(encrypted)
    if not raw_key:
        from app.core.exceptions import AppException

        raise AppException(
            "Your saved AI API key could not be decrypted. Please re-enter your API key in Billing & AI.",
            status_code=402,
        )

    # Explicitly strip all host/developer API keys so ONLY the company's own key can ever be used
    updates: dict[str, Any] = {
        "openai_api_key": None,
        "google_api_key": None,
        "anthropic_api_key": None,
        "fallback_models": "",
    }
    if provider == "openai":
        updates["openai_api_key"] = SecretStr(raw_key)
    elif provider == "google":
        updates["google_api_key"] = SecretStr(raw_key)
    elif provider == "anthropic":
        updates["anthropic_api_key"] = SecretStr(raw_key)

    custom_model = (getattr(company, "byok_model", None) or "").strip()
    target_model = custom_model or DEFAULT_PROVIDER_MODELS[provider]
    if target_model:
        updates["model"] = target_model
        if provider != "openai":
            updates["fast_model"] = target_model
            updates["nano_model"] = target_model
    return base.model_copy(update=updates)


@contextmanager
def company_ai_context(company: Any | None) -> Iterator[None]:
    """Activate a company's BYOK AI settings for the current async task or thread."""
    override = build_company_ai_settings(company)
    if override is None:
        yield
        return
    token = _company_ai_override.set(override)
    try:
        yield
    finally:
        _company_ai_override.reset(token)
