"""Runtime configuration, read from environment variables (see .env.example)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- core ---
    app_env: str = Field("dev", description="dev | test | prod")
    database_url: str = Field("sqlite+aiosqlite:///./data/ndr.db", description="SQLAlchemy async URL")
    public_base_url: str = Field("http://localhost:8000", description="Base URL used in links and webhooks")
    pii_encryption_key: str = Field(
        "",
        description="Fernet key for raw PII columns. Empty in dev = derived from a fixed dev secret (never in prod).",
    )

    # --- TMS ---
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_api_key: str = Field(
        "", description="Key used by the poller/webhook path (eval hooks bring their own)"
    )
    tms_rate_per_minute: float = Field(25.0, description="Token-bucket refill; TMS hard limit is 30/min/key")
    tms_bucket_capacity: int = Field(
        5, description="Burst size; capacity + 25 must stay <= 30 per rolling minute"
    )
    tms_request_timeout_s: float = 8.0
    tms_write_budget_s: float = Field(25.0, description="Total time budget for one write inside a request")
    tms_max_attempts: int = 6
    tms_poll_interval_s: int = Field(120, description="Open-NDR poll interval (0 disables the poller)")

    # --- agent ---
    eval_hooks_enabled: bool = Field(False, description="Expose /api/eval/* grader hooks")
    reminder_delay_seconds: int = Field(4 * 3600, description="No-reply delay before the single reminder")
    llm_enabled: bool = Field(True, description="False = templates only (the bot must still work)")
    llm_provider: str = Field(
        "groq", description="groq (free tier) | xai (Grok) | openai (any OpenAI-compatible URL) | anthropic"
    )
    llm_api_key: str = Field("", description="Key for the xai / groq / openai providers")
    llm_base_url: str = Field("", description="Override the provider's base URL, ending in /v1")
    llm_json_mode: bool = Field(
        True, description="Send response_format=json_object (turn off if the host rejects it)"
    )
    llm_reasoning_effort: str = Field(
        "", description="low|medium|high for reasoning models (gpt-oss); empty = not sent"
    )
    llm_min_interval_s: float = Field(0.0, description="Minimum seconds between LLM calls (free-tier pacing)")
    llm_price_usd_in: float = Field(0.0, description="USD per million input tokens, for cost tracking")
    llm_price_usd_out: float = Field(0.0, description="USD per million output tokens")
    anthropic_api_key: str = ""
    llm_use_profile: bool = Field(
        False, description="No key: use the SDK's own credentials (local `ant auth login`; never on a server)"
    )
    llm_model_nlu: str = Field(
        "", description="Model id for understanding; empty = claude-opus-5-5 on anthropic"
    )
    llm_model_nlg: str = Field(
        "", description="Model id for rephrasing; empty = claude-opus-5-5 on anthropic"
    )
    llm_nlg_enabled: bool = Field(True, description="Let the LLM phrase non-transactional replies (guarded)")
    llm_timeout_s: float = 12.0
    usd_inr: float = 85.0
    channel_cost_inr_per_message: float = Field(0.0, description="Per outbound message (web chat = 0)")
    voice_fallback_enabled: bool = False

    # --- console ---
    console_token: str = Field(
        "", description="If set, console/API calls need 'Authorization: Bearer <token>'"
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
