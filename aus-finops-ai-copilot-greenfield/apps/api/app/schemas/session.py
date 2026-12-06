"""Safe, content-free browser session projection."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from apps.api.app.security.types import HumanRole


class SessionProjection(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    user_id: UUID
    tenant_id: UUID
    display_name: str = Field(min_length=1, max_length=160)
    roles: tuple[HumanRole, ...]
    capabilities: tuple[str, ...]
    environment: Literal["local_development"]
    expires_at: datetime
