"""Runtime configuration, read from environment variables (see .env.example)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEMO_TMS_KEY = "tms_demo0000fake"  # only ever accepted by the in-memory fake


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- core ---
    app_env: str = Field("dev", description="dev | test | prod")
    database_url: str = Field(
        "sqlite+aiosqlite:///./data/ndr.db",
        description="SQLAlchemy async URL; a plain postgres:// URL from a host is accepted too",
    )
    public_base_url: str = Field(
        "http://localhost:8000",
        validation_alias=AliasChoices("PUBLIC_BASE_URL", "RENDER_EXTERNAL_URL"),
        description="Base URL used in links and webhooks (Render's own URL if not set)",
    )
    pii_encryption_key: str = Field(
        "",
        description="Fernet key for raw PII columns. Empty in dev = derived from a fixed dev secret (never in prod).",
    )

    # --- TMS ---
    tms_base_url: str = "https://d2fx6o52qv8n2b.cloudfront.net"
    tms_api_key: str = Field(
        "", description="Key used by the poller/webhook path (eval hooks bring their own)"
    )
    tms_fake: bool = Field(
        False,
        description="Demo only: talk to an in-memory fake TMS instead of the sandbox (no key needed)",
    )
    tms_rate_per_minute: float = Field(25.0, description="Token-bucket refill; TMS hard limit is 30/min/key")
    tms_bucket_capacity: int = Field(
        5, description="Burst size; capacity + 25 must stay <= 30 per rolling minute"
    )
    tms_request_timeout_s: float = 8.0
    tms_write_budget_s: float = Field(25.0, description="Total time budget for one write inside a request")
    tms_max_attempts: int = 6
    tms_poll_interval_s: int = Field(120, description="Open-NDR poll interval (0 disables the poller)")
    poll_lookback_hours: float = Field(24.0, description="Only NDRs attempted this recently are contacted")
    poll_max_new: int = Field(10, description="Most conversations the poller opens per cycle")
    tms_webhook_token: str = Field(
        "", description="Secret path segment for /api/tms/webhook/<token>; empty = off"
    )
    tms_register_webhook: bool = Field(False, description="Register the webhook with the TMS at startup")

    # --- agent ---
    eval_hooks_enabled: bool = Field(False, description="Expose /api/eval/* grader hooks")
    reminder_delay_seconds: int = Field(4 * 3600, description="No-reply delay before the single reminder")
    contact_window_ist: str = Field("08:00-21:00", description="Hours (IST) in which we may start a message")
    scheduler_tick_s: float = Field(30.0, description="How often reminders / no-reply / poll are checked")
    scheduler_enabled: bool = Field(True, description="Run reminders, no-reply hand-off and the poller")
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

    @field_validator("database_url")
    @classmethod
    def _async_driver(cls, url: str) -> str:
        """Hosts hand out postgres://...?sslmode=require; asyncpg wants its own scheme and ssl=."""
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                url = "postgresql+asyncpg://" + url[len(prefix) :]
        if url.startswith("postgresql+asyncpg://"):
            url = url.replace("sslmode=", "ssl=").replace("&channel_binding=require", "")
        return url

    @model_validator(mode="after")
    def _checks(self) -> Settings:
        if self.app_env == "prod":
            problems = []
            if self.tms_fake:
                problems.append("TMS_FAKE must be off")
            if len(self.pii_encryption_key) < 32:
                problems.append("PII_ENCRYPTION_KEY must be set (a Fernet key or a 32+ char secret)")
            if len(self.console_token) < 16:
                problems.append("CONSOLE_TOKEN must be set (16+ characters)")
            if self.tms_webhook_token and len(self.tms_webhook_token) < 16:
                problems.append("TMS_WEBHOOK_TOKEN must be 16+ characters")
            if problems:
                raise ValueError("APP_ENV=prod: " + "; ".join(problems))
        if self.tms_fake and not self.tms_api_key:
            self.tms_api_key = DEMO_TMS_KEY
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
