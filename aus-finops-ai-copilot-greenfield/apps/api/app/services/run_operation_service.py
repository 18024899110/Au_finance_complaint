"""Commit graph-node domain operations exactly once per durable Run identity."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import RunOperation, RunOperationStatus
from apps.api.app.repositories.run_operation_repository import RunOperationRepository


class RunOperationScopeError(LookupError):
    """The trusted tenant and Run scope does not identify a durable Run."""


@dataclass(frozen=True, slots=True)
class DomainResultRef:
    """A lightweight, versioned reference to a committed domain result."""

    result_type: str
    result_id: UUID
    result_version: int

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DomainResultRef 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __post_init__(self) -> None:
        if not self.result_type.strip() or len(self.result_type) > 64:
            raise ValueError("result_type must be between 1 and 64 characters")
        if self.result_version < 1:
            raise ValueError("result_version must be positive")


DomainOperation = Callable[[], Awaitable[DomainResultRef]]


class RunOperationService:
    """Own the atomic boundary between a domain write and its replay record.

    The callback may stage domain writes in this service's ``AsyncSession``, but must not commit or
    roll back it.  This service commits both the callback's work and the result reference before a
    graph checkpoint is allowed to advance.
    """

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunOperationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = RunOperationRepository(session)

    # 1. 输入：调用方传入的 self、tenant_id、run_id、node_id、operation_key、operation。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 RunOperationService 所属的业务约束。
    # 3. 输出：返回签名约定的 DomainResultRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def execute_once(
        self,
        *,
        tenant_id: UUID,
        run_id: UUID,
        node_id: str,
        operation_key: str,
        operation: DomainOperation,
    ) -> DomainResultRef:
        self._validate_identity(node_id=node_id, operation_key=operation_key)
        async with self._session.begin():
            run = await self._repository.lock_run(tenant_id=tenant_id, run_id=run_id)
            if run is None:
                raise RunOperationScopeError("Run is not available in this tenant")
            completed = await self._repository.find_completed(
                run_id=run_id, node_id=node_id, operation_key=operation_key
            )
            if completed is not None:
                return _result_ref(completed)
            result = await operation()
            if not isinstance(result, DomainResultRef):
                raise TypeError("operation must return DomainResultRef")
            record = RunOperation(
                tenant_id=tenant_id,
                run_id=run_id,
                node_id=node_id,
                operation_key=operation_key,
                status=RunOperationStatus.COMPLETED,
                result_type=result.result_type,
                result_id=result.result_id,
                result_version=result.result_version,
            )
            self._repository.add(record)
            await self._session.flush()
            return result

    # 1. 输入：调用方传入的 node_id、operation_key。
    # 2. 逻辑：验证输入和业务约束，并遵守 RunOperationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_identity(*, node_id: str, operation_key: str) -> None:
        if not node_id.strip() or len(node_id) > 128:
            raise ValueError("node_id must be between 1 and 128 characters")
        if not operation_key.strip() or len(operation_key) > 255:
            raise ValueError("operation_key must be between 1 and 255 characters")


# 1. 输入：调用方传入的 record。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DomainResultRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _result_ref(record: RunOperation) -> DomainResultRef:
    return DomainResultRef(
        result_type=record.result_type,
        result_id=record.result_id,
        result_version=record.result_version,
    )
