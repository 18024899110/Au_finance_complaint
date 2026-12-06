"""Tenant-scoped reads and inserts for durable Run business events."""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import AgentRun
from apps.api.app.models.runtime import RunEvent


class RunEventRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunEventRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、run_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 RunEventRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentRun | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_run_for_tenant(self, *, tenant_id: UUID, run_id: UUID) -> AgentRun | None:
        return cast(
            AgentRun | None,
            await self._session.scalar(
                select(AgentRun).where(AgentRun.tenant_id == tenant_id, AgentRun.run_id == run_id)
            ),
        )

    # 1. 输入：调用方传入的 self、event_key。
    # 2. 逻辑：读取目标记录或配置，并遵守 RunEventRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 RunEvent | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_by_key(self, *, event_key: str) -> RunEvent | None:
        return cast(
            RunEvent | None,
            await self._session.scalar(select(RunEvent).where(RunEvent.event_key == event_key)),
        )

    # 1. 输入：调用方传入的 self、tenant_id、run_id、after、limit。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunEventRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 Sequence[RunEvent]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def read_after(
        self, *, tenant_id: UUID, run_id: UUID, after: int, limit: int
    ) -> Sequence[RunEvent]:
        return tuple(
            (
                await self._session.scalars(
                    select(RunEvent)
                    .where(
                        RunEvent.tenant_id == tenant_id,
                        RunEvent.run_id == run_id,
                        RunEvent.event_id > after,
                    )
                    .order_by(RunEvent.event_id)
                    .limit(limit)
                )
            ).all()
        )
