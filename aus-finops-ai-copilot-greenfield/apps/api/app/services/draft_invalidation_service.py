"""Invalidate effective Draft approvals when an exact dependency changes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from sqlalchemy import exists, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.draft import (
    DraftBasisItem,
    DraftBasisSnapshot,
    DraftVersion,
    DraftVersionEvent,
    DraftVersionState,
)
from apps.api.app.models.draft_review import DraftApprovalDecision, DraftApprovalInvalidation
from apps.api.app.models.evidence import EvidenceItem
from apps.api.app.models.experience_usage import ExperienceUsage, ExperienceUsageItem
from apps.api.app.models.policy import TenantPolicyVersion
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.audit_service import AuditEvent, AuditService
from packages.schemas.drafts import DraftLifecycleStatus


class DraftInvalidationError(ValueError):
    """An invalidation request is malformed or outside a trusted dependency scope."""


_DEPENDENCY_TYPES = frozenset(
    {"draft_version", "case_ai_version", "evidence", "policy_version", "experience_version"}
)


class DraftInvalidationService:
    """Append one invalidation for every still-effective approval affected by a change."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftInvalidationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、dependency_type、dependency_id、dependency_version、reason_code、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftInvalidationService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def invalidate_for_dependency_change(
        self,
        *,
        actor: AuthorizedActor,
        dependency_type: str,
        dependency_id: UUID,
        dependency_version: int,
        reason_code: str,
        operation_id: UUID,
    ) -> tuple[UUID, ...]:
        self._validate_request(
            dependency_type=dependency_type,
            dependency_version=dependency_version,
            reason_code=reason_code,
        )
        async with self._transaction():
            decision_ids = await self._affected_decision_ids(
                tenant_id=actor.tenant_id,
                dependency_type=dependency_type,
                dependency_id=dependency_id,
                dependency_version=dependency_version,
            )
            invalidated: list[UUID] = []
            for decision_id in decision_ids:
                if await self._invalidate_decision(
                    actor=actor,
                    decision_id=decision_id,
                    dependency_type=dependency_type,
                    dependency_id=dependency_id,
                    dependency_version=dependency_version,
                    reason_code=reason_code,
                    operation_id=operation_id,
                ):
                    invalidated.append(decision_id)
            await self._session.flush()
            return tuple(invalidated)

    # 1. 输入：调用方传入的 self、tenant_id、dependency_type、dependency_id、dependency_version。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftInvalidationService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _affected_decision_ids(
        self,
        *,
        tenant_id: UUID,
        dependency_type: str,
        dependency_id: UUID,
        dependency_version: int,
    ) -> tuple[UUID, ...]:
        query = (
            select(DraftApprovalDecision.decision_id)
            .join(
                DraftVersion,
                (DraftVersion.tenant_id == DraftApprovalDecision.tenant_id)
                & (DraftVersion.draft_version_id == DraftApprovalDecision.draft_version_id),
            )
            .where(
                DraftApprovalDecision.tenant_id == tenant_id,
                DraftApprovalDecision.decision == "approve",
                ~exists(
                    select(DraftApprovalInvalidation.invalidation_id).where(
                        DraftApprovalInvalidation.tenant_id == DraftApprovalDecision.tenant_id,
                        DraftApprovalInvalidation.decision_id == DraftApprovalDecision.decision_id,
                    )
                ),
            )
            .order_by(DraftApprovalDecision.decision_id)
        )
        if dependency_type == "draft_version":
            query = query.where(DraftVersion.draft_version_id == dependency_id)
        elif dependency_type == "case_ai_version":
            query = query.join(
                DraftBasisSnapshot,
                (DraftBasisSnapshot.tenant_id == DraftVersion.tenant_id)
                & (DraftBasisSnapshot.snapshot_id == DraftVersion.basis_snapshot_id),
            ).where(
                DraftBasisSnapshot.case_id == dependency_id,
                DraftBasisSnapshot.case_version < dependency_version,
            )
        elif dependency_type == "evidence":
            query = query.join(
                DraftBasisItem,
                (DraftBasisItem.tenant_id == DraftVersion.tenant_id)
                & (DraftBasisItem.snapshot_id == DraftVersion.basis_snapshot_id),
            ).where(
                DraftBasisItem.evidence_id == dependency_id,
                DraftBasisItem.evidence_version < dependency_version,
            )
        elif dependency_type == "policy_version":
            policy = await self._policy_version(
                tenant_id=tenant_id,
                policy_version_id=dependency_id,
                version_number=dependency_version,
            )
            if policy is None:
                return ()
            query = (
                query.join(
                    DraftBasisItem,
                    (DraftBasisItem.tenant_id == DraftVersion.tenant_id)
                    & (DraftBasisItem.snapshot_id == DraftVersion.basis_snapshot_id),
                )
                .join(
                    EvidenceItem,
                    (EvidenceItem.tenant_id == DraftBasisItem.tenant_id)
                    & (EvidenceItem.case_id == DraftBasisItem.case_id)
                    & (EvidenceItem.evidence_id == DraftBasisItem.evidence_id),
                )
                .where(
                    DraftBasisItem.citation_role == "policy",
                    EvidenceItem.source_id == policy.source_id,
                    EvidenceItem.source_version_id == policy.source_version_id,
                )
            )
        elif dependency_type == "experience_version":
            query = (
                query.join(
                    ExperienceUsage,
                    (ExperienceUsage.tenant_id == DraftVersion.tenant_id)
                    & (ExperienceUsage.run_id == DraftVersion.run_id),
                )
                .join(
                    ExperienceUsageItem,
                    (ExperienceUsageItem.tenant_id == ExperienceUsage.tenant_id)
                    & (ExperienceUsageItem.usage_id == ExperienceUsage.usage_id),
                )
                .where(
                    ExperienceUsageItem.version_id == dependency_id,
                    ExperienceUsageItem.adopted.is_(True),
                    ExperienceUsageItem.affected_draft.is_(True),
                )
            )
        else:
            return ()
        rows = await self._session.scalars(query)
        return tuple(rows.unique().all())

    # 1. 输入：调用方传入的 self、tenant_id、policy_version_id、version_number。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftInvalidationService 所属的业务约束。
    # 3. 输出：返回签名约定的 TenantPolicyVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _policy_version(
        self, *, tenant_id: UUID, policy_version_id: UUID, version_number: int
    ) -> TenantPolicyVersion | None:
        policy = await self._session.scalar(
            select(TenantPolicyVersion).where(
                TenantPolicyVersion.tenant_id == tenant_id,
                TenantPolicyVersion.policy_version_id == policy_version_id,
                TenantPolicyVersion.version_number == version_number,
            )
        )
        return policy if isinstance(policy, TenantPolicyVersion) else None

    # 1. 输入：调用方传入的 self、actor、decision_id、dependency_type、dependency_id、dependency_version、reason_code、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftInvalidationService 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _invalidate_decision(
        self,
        *,
        actor: AuthorizedActor,
        decision_id: UUID,
        dependency_type: str,
        dependency_id: UUID,
        dependency_version: int,
        reason_code: str,
        operation_id: UUID,
    ) -> bool:
        decision = await self._session.scalar(
            select(DraftApprovalDecision)
            .where(
                DraftApprovalDecision.tenant_id == actor.tenant_id,
                DraftApprovalDecision.decision_id == decision_id,
                DraftApprovalDecision.decision == "approve",
            )
            .with_for_update()
        )
        if decision is None or await self._has_invalidation(
            tenant_id=actor.tenant_id, decision_id=decision_id
        ):
            return False
        state = await self._session.scalar(
            select(DraftVersionState)
            .where(
                DraftVersionState.tenant_id == actor.tenant_id,
                DraftVersionState.draft_version_id == decision.draft_version_id,
            )
            .with_for_update()
        )
        if state is None or state.lifecycle_status != DraftLifecycleStatus.APPROVED.value:
            return False
        invalidation = DraftApprovalInvalidation(
            invalidation_id=uuid4(),
            tenant_id=actor.tenant_id,
            decision_id=decision.decision_id,
            dependency_type=dependency_type,
            dependency_id=dependency_id,
            dependency_version=dependency_version,
            reason_code=reason_code,
            source_operation_id=operation_id,
        )
        self._session.add(invalidation)
        updated = await self._session.execute(
            update(DraftVersionState)
            .where(
                DraftVersionState.tenant_id == actor.tenant_id,
                DraftVersionState.draft_version_id == decision.draft_version_id,
                DraftVersionState.lifecycle_status == DraftLifecycleStatus.APPROVED.value,
                DraftVersionState.state_version == state.state_version,
            )
            .values(
                lifecycle_status=DraftLifecycleStatus.SUPERSEDED.value,
                state_version=state.state_version + 1,
            )
            .execution_options(synchronize_session=False)
        )
        if not isinstance(updated, CursorResult) or updated.rowcount != 1:
            raise DraftInvalidationError("Draft state changed while invalidating its approval")
        self._session.add(
            DraftVersionEvent(
                event_id=uuid4(),
                tenant_id=actor.tenant_id,
                draft_version_id=decision.draft_version_id,
                from_status=DraftLifecycleStatus.APPROVED.value,
                to_status=DraftLifecycleStatus.SUPERSEDED.value,
                reason_code=reason_code,
                actor_type=actor.actor_type.value,
                actor_id=actor.user_id,
                operation_id=operation_id,
                safe_metadata={
                    "dependency_type": dependency_type,
                    "dependency_id": str(dependency_id),
                    "dependency_version": dependency_version,
                    "invalidation_id": str(invalidation.invalidation_id),
                },
            )
        )
        await self._audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                actor=actor,
                action="draft_approval.invalidated",
                object_type="draft_approval_decision",
                object_id=str(decision.decision_id),
                data_classification="case_metadata",
                before_summary={"draft_status": DraftLifecycleStatus.APPROVED.value},
                after_summary={"draft_status": DraftLifecycleStatus.SUPERSEDED.value},
                metadata={
                    "draft_version_id": str(decision.draft_version_id),
                    "dependency_type": dependency_type,
                    "dependency_id": str(dependency_id),
                    "dependency_version": dependency_version,
                    "reason_code": reason_code,
                },
                request_id=str(operation_id),
            )
        )
        return True

    # 1. 输入：调用方传入的 self、tenant_id、decision_id。
    # 2. 逻辑：判断目标状态或关系是否存在，并遵守 DraftInvalidationService 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _has_invalidation(self, *, tenant_id: UUID, decision_id: UUID) -> bool:
        return bool(
            await self._session.scalar(
                select(DraftApprovalInvalidation.invalidation_id).where(
                    DraftApprovalInvalidation.tenant_id == tenant_id,
                    DraftApprovalInvalidation.decision_id == decision_id,
                )
            )
        )

    # 1. 输入：调用方传入的 dependency_type、dependency_version、reason_code。
    # 2. 逻辑：验证输入和业务约束，并遵守 DraftInvalidationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_request(
        *, dependency_type: str, dependency_version: int, reason_code: str
    ) -> None:
        if dependency_type not in _DEPENDENCY_TYPES:
            raise DraftInvalidationError("Draft invalidation dependency type is not recognized")
        if dependency_version <= 0:
            raise DraftInvalidationError("Draft invalidation dependency version must be positive")
        if not reason_code.strip():
            raise DraftInvalidationError("Draft invalidation reason_code is required")

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftInvalidationService 所属的业务约束。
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
