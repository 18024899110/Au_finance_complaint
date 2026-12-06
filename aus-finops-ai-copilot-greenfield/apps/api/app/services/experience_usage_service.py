"""Append-only, tenant-scoped receipts for historical-experience retrieval and adoption."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.experience_usage import (
    ExperienceUsage,
    ExperienceUsageAdoption,
    ExperienceUsageItem,
)
from packages.schemas.agent_types import AgentName, TrustedRunContext
from packages.schemas.experience import ExperienceSearchResultItem


class ExperienceUsageConflict(RuntimeError):
    """A usage receipt or adoption is outside the trusted Run scope."""


class ExperienceUsageService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceUsageService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、trusted_context、retrieval_bundle_id、request_fingerprint、request_signature、items、degraded。
    # 2. 逻辑：写入审计或领域事件记录，并遵守 ExperienceUsageService 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def record_returned(
        self,
        *,
        trusted_context: TrustedRunContext,
        retrieval_bundle_id: UUID,
        request_fingerprint: str,
        request_signature: dict[str, object],
        items: tuple[ExperienceSearchResultItem, ...],
        degraded: bool,
    ) -> UUID:
        _require_experience_agent(trusted_context)
        _reject_text(request_signature)
        async with self._transaction():
            usage = ExperienceUsage(
                tenant_id=trusted_context.tenant_id,
                case_id=trusted_context.case_id,
                conversation_id=trusted_context.conversation_id,
                turn_id=trusted_context.turn_id,
                run_id=trusted_context.run_id,
                agent_purpose=trusted_context.agent.value,
                retrieval_bundle_id=retrieval_bundle_id,
                request_fingerprint=request_fingerprint,
                request_signature=request_signature,
                returned_count=len(items),
                degraded=degraded,
            )
            self._session.add(usage)
            await self._session.flush()
            self._session.add_all(
                ExperienceUsageItem(
                    tenant_id=trusted_context.tenant_id,
                    usage_id=usage.usage_id,
                    version_id=item.version_id,
                    rank=item.rank,
                    relevance_band=item.relevance_band,
                )
                for item in items
            )
            return usage.usage_id

    # 1. 输入：调用方传入的 self、trusted_context、usage_id、version_ids、draft_version_id、operation_id。
    # 2. 逻辑：写入审计或领域事件记录，并遵守 ExperienceUsageService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def record_adopted(
        self,
        *,
        trusted_context: TrustedRunContext,
        usage_id: UUID,
        version_ids: tuple[UUID, ...],
        draft_version_id: UUID | None,
        operation_id: UUID,
    ) -> tuple[UUID, ...]:
        _require_experience_agent(trusted_context)
        if not version_ids or len(set(version_ids)) != len(version_ids):
            raise ExperienceUsageConflict("experience_adoption_versions_invalid")
        async with self._transaction():
            derived_operations = tuple(
                _adoption_operation_id(operation_id, version_id) for version_id in version_ids
            )
            existing = tuple(
                (
                    await self._session.scalars(
                        select(ExperienceUsageAdoption).where(
                            ExperienceUsageAdoption.tenant_id == trusted_context.tenant_id,
                            ExperienceUsageAdoption.operation_id.in_(derived_operations),
                        )
                    )
                ).all()
            )
            if existing:
                if len(existing) == len(version_ids):
                    return tuple(item.adoption_id for item in existing)
                raise ExperienceUsageConflict("partial_experience_adoption_retry")
            usage = await self._session.scalar(
                select(ExperienceUsage)
                .where(
                    ExperienceUsage.usage_id == usage_id,
                    ExperienceUsage.tenant_id == trusted_context.tenant_id,
                    ExperienceUsage.case_id == trusted_context.case_id,
                    ExperienceUsage.conversation_id == trusted_context.conversation_id,
                    ExperienceUsage.turn_id == trusted_context.turn_id,
                    ExperienceUsage.run_id == trusted_context.run_id,
                    ExperienceUsage.agent_purpose == trusted_context.agent.value,
                )
                .with_for_update()
            )
            if usage is None:
                raise ExperienceUsageConflict("experience_usage_not_found_in_current_run")
            rows = tuple(
                (
                    await self._session.scalars(
                        select(ExperienceUsageItem).where(
                            ExperienceUsageItem.tenant_id == trusted_context.tenant_id,
                            ExperienceUsageItem.usage_id == usage_id,
                            ExperienceUsageItem.version_id.in_(version_ids),
                        )
                    )
                ).all()
            )
            by_version = {item.version_id: item for item in rows}
            if set(by_version) != set(version_ids):
                raise ExperienceUsageConflict("experience_version_was_not_returned_in_current_run")
            if any(item.adopted for item in rows):
                raise ExperienceUsageConflict("experience_version_already_adopted")
            receipts = tuple(
                ExperienceUsageAdoption(
                    tenant_id=trusted_context.tenant_id,
                    usage_id=usage_id,
                    usage_item_id=by_version[version_id].usage_item_id,
                    version_id=version_id,
                    draft_version_id=draft_version_id,
                    operation_id=_adoption_operation_id(operation_id, version_id),
                )
                for version_id in version_ids
            )
            self._session.add_all(receipts)
            for item in rows:
                item.adopted = True
                item.affected_draft = draft_version_id is not None
            usage.adopted_count += len(receipts)
            await self._session.flush()
            return tuple(receipt.adoption_id for receipt in receipts)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceUsageService 所属的业务约束。
    # 3. 输出：返回签名约定的 AsyncIterator[None]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[None]:
        if self._session.in_transaction():
            async with self._session.begin_nested():
                yield
            return
        async with self._session.begin():
            yield


# 1. 输入：调用方传入的 context。
# 2. 逻辑：拒绝不满足约束的请求，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _require_experience_agent(context: TrustedRunContext) -> None:
    if context.agent not in {AgentName.CASE_QA, AgentName.DRAFT}:
        raise ExperienceUsageConflict("experience_usage_agent_not_authorized")


# 1. 输入：调用方传入的 operation_id、version_id。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _adoption_operation_id(operation_id: UUID, version_id: UUID) -> UUID:
    from uuid import NAMESPACE_URL, uuid5

    return uuid5(NAMESPACE_URL, f"experience-adoption:{operation_id}:{version_id}")


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _reject_text(value: object) -> None:
    encoded = str(value).lower()
    if any(key in encoded for key in ("query", "message", "narrative", "account", "customer_name")):
        raise ExperienceUsageConflict("experience_usage_signature_contains_prohibited_text_key")
