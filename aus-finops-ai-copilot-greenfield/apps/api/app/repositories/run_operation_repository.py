"""PostgreSQL access for durable graph-node operation idempotency."""

from __future__ import annotations

from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import AgentRun, RunOperation


class RunOperationRepository:
    """Loads a tenant-scoped Run and its completed operation records under row locks."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunOperationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、run_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunOperationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentRun | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_run(self, *, tenant_id: UUID, run_id: UUID) -> AgentRun | None:
        return cast(
            AgentRun | None,
            await self._session.scalar(
                select(AgentRun)
                .where(AgentRun.tenant_id == tenant_id, AgentRun.run_id == run_id)
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、run_id、node_id、operation_key。
    # 2. 逻辑：按条件查询目标记录，并遵守 RunOperationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 RunOperation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def find_completed(
        self, *, run_id: UUID, node_id: str, operation_key: str
    ) -> RunOperation | None:
        return cast(
            RunOperation | None,
            await self._session.scalar(
                select(RunOperation).where(
                    RunOperation.run_id == run_id,
                    RunOperation.node_id == node_id,
                    RunOperation.operation_key == operation_key,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、operation。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 RunOperationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add(self, operation: RunOperation) -> None:
        self._session.add(operation)
