"""
Application configuration — environment-based, loaded via pydantic-settings.
All secrets must be provided via environment variables; no defaults for sensitive values.
"""
from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, RedisDsn, ValidationInfo, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Application ──────────────────────────────────────────────────────────
    app_name: str = "AUS FinOps AI Copilot API"
    app_version: str = "0.1.0"
    environment: Literal["local", "staging", "production"] = "local"
    debug: bool = False
    log_level: str = "INFO"
    api_prefix: str = "/api/v1"

    # ── Security ─────────────────────────────────────────────────────────────
    secret_key: str = Field(..., description="JWT signing secret — must be set in env")
    access_token_expire_minutes: int = 60
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_issuer: str = "aus-finops-api"
    jwt_audience: str = "aus-finops-api"
    local_token_issuer_enabled: bool = False
    local_token_max_lifetime_minutes: int = Field(default=60, gt=0, le=60)
    message_cipher_provider: Literal["local"] | None = None
    message_cipher_local_keyring: dict[str, str] = Field(default_factory=dict)
    message_cipher_active_key_version: str | None = None
    allowed_origins: list[str] = [
        "http://localhost:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:3001",
    ]

    # ── Database ─────────────────────────────────────────────────────────────
    database_url: PostgresDsn = Field(
        ..., description="PostgreSQL DSN including pgvector-enabled DB"
    )
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout: int = 30

    # ── Redis ────────────────────────────────────────────────────────────────
    redis_url: RedisDsn = Field(..., description="Redis DSN for cache and task queue")

    # ── Object Storage (S3 / MinIO) ───────────────────────────────────────────
    s3_endpoint_url: str | None = None  # None → use real AWS S3
    s3_bucket_documents: str = "finops-documents"
    s3_bucket_attachments: str = "finops-attachments"
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    aws_region: str = "ap-southeast-2"  # Sydney

    # ── AI / LLM ─────────────────────────────────────────────────────────────
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    default_model: str = "gpt-4o"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536

    # ── LangSmith ────────────────────────────────────────────────────────────
    langsmith_api_key: str | None = None
    langsmith_project: str = "aus-finops-ai-copilot"
    langsmith_tracing_enabled: bool = False

    # ── Retrieval ─────────────────────────────────────────────────────────────
    retrieval_top_k: int = 10
    retrieval_rerank_top_k: int = 5
    chunk_size: int = 800
    chunk_overlap: int = 100

    # ── Worker ────────────────────────────────────────────────────────────────
    celery_broker_url: str | None = None  # Defaults to redis_url if not set

    @field_validator("celery_broker_url", mode="before")
    @classmethod
    def set_celery_broker(
        cls, v: str | None, info: ValidationInfo
    ) -> str | None:
        if v is None and "redis_url" in info.data:
            return str(info.data["redis_url"])
        return v

    @model_validator(mode="after")
    def validate_local_security_providers(self) -> "Settings":
        if self.environment != "local" and self.local_token_issuer_enabled:
            raise ValueError("local token issuing is only permitted in the local environment")
        if self.environment != "local" and self.message_cipher_provider == "local":
            raise ValueError("local message cipher is only permitted in the local environment")
        if self.environment != "local" and self.message_cipher_local_keyring:
            raise ValueError("local message cipher keys are only permitted in the local environment")
        if self.message_cipher_provider == "local" and self.message_cipher_active_key_version is None:
            raise ValueError("local message cipher requires an active key version")
        if self.access_token_expire_minutes > self.local_token_max_lifetime_minutes:
            raise ValueError("access token lifetime exceeds the configured local maximum")
        return self

    # ── Feature flags ─────────────────────────────────────────────────────────
    pii_redaction_enabled: bool = True
    citation_verification_enabled: bool = True
    human_review_auto_routing: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
