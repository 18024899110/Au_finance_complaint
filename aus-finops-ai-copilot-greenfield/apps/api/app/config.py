from functools import lru_cache

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"
    database_url: str = "postgresql+asyncpg://copilot:copilot@postgres:5432/copilot"
    jwt_issuer: str = "aus-finops-local"
    jwt_audience: str = "aus-finops-api"
    jwt_algorithm: str = "HS256"
    jwt_secret: str = Field(min_length=32, default="local-development-secret-must-be-replaced")
    local_token_issuer_enabled: bool = False
    development_account_auth_enabled: bool = False
    development_auth_pepper: SecretStr = Field(
        default=SecretStr("development-auth-pepper-must-be-replaced-before-enabling")
    )
    development_session_idle_seconds: int = Field(default=43_200, ge=60, le=2_592_000)
    development_session_absolute_seconds: int = Field(default=2_592_000, ge=60, le=7_776_000)
    development_invitation_lifetime_seconds: int = Field(default=604_800, ge=60, le=2_592_000)
    development_invitation_max_uses: int = Field(default=1, ge=1, le=100)
    development_login_max_failures: int = Field(default=5, ge=1, le=20)
    development_login_lock_seconds: int = Field(default=900, ge=60, le=86_400)
    application_s3_endpoint_url: str | None = None
    application_s3_bucket: str = "case-attachments"
    application_s3_access_key_id: str | None = None
    application_s3_secret_access_key: SecretStr | None = None

    @model_validator(mode="after")
    def reject_local_auth_outside_development(self) -> "Settings":
        if (
            self.environment.lower() in {"staging", "production"}
            and (self.local_token_issuer_enabled or self.development_account_auth_enabled)
        ):
            raise ValueError("Local authentication cannot be enabled outside development")
        if self.development_session_idle_seconds > self.development_session_absolute_seconds:
            raise ValueError("Development session idle timeout cannot exceed absolute lifetime")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
