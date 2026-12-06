"""CAS persistence for governed Milvus Collection Alias activation."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.search_collection import (
    SearchAliasActivation,
    SearchCollectionFamilyState,
    SearchCollectionVersion,
)
from packages.schemas.retrieval_types import (
    AliasActivationStatus,
)
from packages.schemas.retrieval_types import (
    SearchCollectionFamilyState as SearchCollectionFamilyStateRef,
)
from packages.schemas.search_index_types import SearchCollectionFamily


class SearchCollectionRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchCollectionRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、family。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchCollectionRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchCollectionFamilyStateRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def family_state(
        self, *, family: SearchCollectionFamily
    ) -> SearchCollectionFamilyStateRef:
        state = await self._state_for_update(family, lock=False)
        return _state_ref(state)

    # 1. 输入：调用方传入的 self、family、candidate_collection_version_id、first_approver_user_id、first_approval_ref、hard_gate_snapshot_hash。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchCollectionRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchAliasActivation；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def propose_activation(
        self,
        *,
        family: SearchCollectionFamily,
        candidate_collection_version_id: UUID,
        first_approver_user_id: UUID,
        first_approval_ref: UUID,
        hard_gate_snapshot_hash: str,
    ) -> SearchAliasActivation:
        state = await self._state_for_update(family, lock=True)
        candidate: SearchCollectionVersion | None = await self._session.scalar(
            select(SearchCollectionVersion)
            .where(SearchCollectionVersion.collection_version_id == candidate_collection_version_id)
            .with_for_update()
        )
        if candidate is None or candidate.family != family.value:
            raise ValueError("candidate Collection does not belong to the requested Alias family")
        if not _candidate_is_eligible(candidate):
            raise ValueError("candidate Collection has not passed its technical readiness gates")
        activation = SearchAliasActivation(
            family=family.value,
            candidate_collection_version_id=candidate.collection_version_id,
            expected_current_collection_version_id=state.current_collection_version_id,
            first_approver_user_id=first_approver_user_id,
            first_approval_ref=first_approval_ref,
            hard_gate_snapshot_hash=hard_gate_snapshot_hash,
            status=AliasActivationStatus.PENDING_SECOND_APPROVAL.value,
            version=1,
        )
        self._session.add(activation)
        await self._session.flush()
        return activation

    # 1. 输入：调用方传入的 self、activation_id、second_approver_user_id、second_approval_ref、expected_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchCollectionRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchAliasActivation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def approve_second(
        self,
        *,
        activation_id: UUID,
        second_approver_user_id: UUID,
        second_approval_ref: UUID,
        expected_version: int,
    ) -> SearchAliasActivation | None:
        result = await self._session.execute(
            update(SearchAliasActivation)
            .where(
                SearchAliasActivation.activation_id == activation_id,
                SearchAliasActivation.status == AliasActivationStatus.PENDING_SECOND_APPROVAL.value,
                SearchAliasActivation.version == expected_version,
                SearchAliasActivation.first_approver_user_id != second_approver_user_id,
            )
            .values(
                second_approver_user_id=second_approver_user_id,
                second_approval_ref=second_approval_ref,
                status=AliasActivationStatus.APPROVED.value,
                version=SearchAliasActivation.version + 1,
            )
            .returning(SearchAliasActivation)
        )
        activation: SearchAliasActivation | None = result.scalar_one_or_none()
        return activation

    # 1. 输入：调用方传入的 self、activation_id、expected_version、executed_by、execution_receipt、now。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchCollectionRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchCollectionFamilyStateRef | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def execute_activation(
        self,
        *,
        activation_id: UUID,
        expected_version: int,
        executed_by: str,
        execution_receipt: dict[str, object],
        now: datetime,
    ) -> SearchCollectionFamilyStateRef | None:
        if executed_by != "svc_milvus_collection_admin":
            raise PermissionError("only the Collection Admin service account can execute an Alias switch")
        activation: SearchAliasActivation | None = await self._session.scalar(
            select(SearchAliasActivation)
            .where(
                SearchAliasActivation.activation_id == activation_id,
                SearchAliasActivation.status == AliasActivationStatus.APPROVED.value,
                SearchAliasActivation.version == expected_version,
            )
            .with_for_update()
        )
        if activation is None:
            return None
        family = SearchCollectionFamily(activation.family)
        state = await self._state_for_update(family, lock=True)
        if state.current_collection_version_id != activation.expected_current_collection_version_id:
            return None
        candidate: SearchCollectionVersion | None = await self._session.scalar(
            select(SearchCollectionVersion).where(
                SearchCollectionVersion.collection_version_id == activation.candidate_collection_version_id,
                SearchCollectionVersion.family == family.value,
            )
        )
        if candidate is None or not _candidate_is_eligible(candidate):
            return None
        state_result = await self._session.execute(
            update(SearchCollectionFamilyState)
            .where(
                SearchCollectionFamilyState.family == family.value,
                SearchCollectionFamilyState.version == state.version,
                SearchCollectionFamilyState.current_collection_version_id
                == activation.expected_current_collection_version_id,
            )
            .values(
                current_collection_version_id=candidate.collection_version_id,
                current_physical_collection=candidate.physical_collection,
                version=SearchCollectionFamilyState.version + 1,
                updated_at=now,
            )
            .returning(SearchCollectionFamilyState)
        )
        updated_state: SearchCollectionFamilyState | None = state_result.scalar_one_or_none()
        if updated_state is None:
            return None
        activation_result = await self._session.execute(
            update(SearchAliasActivation)
            .where(
                SearchAliasActivation.activation_id == activation_id,
                SearchAliasActivation.status == AliasActivationStatus.APPROVED.value,
                SearchAliasActivation.version == expected_version,
            )
            .values(
                status=AliasActivationStatus.EXECUTED.value,
                executed_by=executed_by,
                execution_receipt=execution_receipt,
                version=SearchAliasActivation.version + 1,
                updated_at=now,
            )
            .returning(SearchAliasActivation.activation_id)
        )
        if activation_result.scalar_one_or_none() is None:
            raise RuntimeError("Alias activation changed while its Collection state was locked")
        await self._session.flush()
        return _state_ref(updated_state)

    # 1. 输入：调用方传入的 self、family、lock。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 SearchCollectionRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 SearchCollectionFamilyState；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _state_for_update(
        self, family: SearchCollectionFamily, *, lock: bool
    ) -> SearchCollectionFamilyState:
        query = select(SearchCollectionFamilyState).where(
            SearchCollectionFamilyState.family == family.value
        )
        if lock:
            query = query.with_for_update()
        state: SearchCollectionFamilyState | None = await self._session.scalar(query)
        if state is None:
            raise ValueError("Collection family state is not initialized")
        return state


# 1. 输入：调用方传入的 candidate。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _candidate_is_eligible(candidate: SearchCollectionVersion) -> bool:
    return (
        candidate.build_status == "ready"
        and candidate.reconciliation_status == "complete"
        and candidate.health_status == "healthy"
        and candidate.gold_set_report_ref is not None
        and candidate.security_report_ref is not None
        and candidate.capacity_report_ref is not None
    )


# 1. 输入：调用方传入的 state。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 SearchCollectionFamilyStateRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _state_ref(state: SearchCollectionFamilyState) -> SearchCollectionFamilyStateRef:
    return SearchCollectionFamilyStateRef(
        family=SearchCollectionFamily(state.family),
        current_version_id=state.current_collection_version_id,
        current_physical_collection=state.current_physical_collection,
        state_version=state.version,
    )
