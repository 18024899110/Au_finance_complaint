from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)
    tenant_id: UUID | None = None


class RegisterRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=256)
    display_name: str = Field(min_length=1, max_length=160)
    invitation_code: str = Field(min_length=20, max_length=256)


class SessionTokenResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    session_token: str
    expires_at: datetime
    user_id: UUID
    tenant_id: UUID


class RegistrationResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    user_id: UUID
    display_name: str
    role: str = "case_handler"
