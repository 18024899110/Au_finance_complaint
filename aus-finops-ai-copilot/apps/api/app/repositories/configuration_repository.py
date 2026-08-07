"""Tenant-scoped configuration projections with optimistic activation updates."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.configuration import ActiveConfiguration


@dataclass(frozen=True, slots=True)
class ActiveConfigRecord:
    configuration_version_id: UUID
    version: int


class ConfigurationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_active(self, *, tenant_id: UUID | None, key: str) -> ActiveConfigRecord | None:
        from sqlalchemy import select

        scope = ActiveConfiguration.tenant_id.is_(None) if tenant_id is None else ActiveConfiguration.tenant_id == tenant_id
        result = await self.session.execute(select(ActiveConfiguration).where(scope, ActiveConfiguration.key == key))
        active = result.scalar_one_or_none()
        if active is None:
            return None
        return ActiveConfigRecord(active.configuration_version_id, active.version)

    async def compare_and_swap_active(
        self, *, expected_version: int, configuration_version_id: UUID
    ) -> bool:
        result = await self.session.execute(
            update(ActiveConfiguration)
            .where(ActiveConfiguration.version == expected_version)
            .values(configuration_version_id=configuration_version_id, version=expected_version + 1)
        )
        return result.rowcount == 1
