"""Independent human privacy and knowledge reviews for immutable experience versions."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.historical_experience.state_machines import transition_experience
from apps.api.app.models.experience_privacy import ExperiencePrivacyAssessment
from apps.api.app.models.historical_experience import (
    ExperienceApproval,
    ExperienceLifecycleEvent,
    ExperienceVersion,
    ExperienceVersionLifecycleState,
)
from apps.api.app.security.types import AuthorizedActor
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.historical_case_experience_service import HistoricalCaseExperienceService
from packages.schemas.experience import ExperienceApprovalStage, ExperienceLifecycleStatus


class ExperienceReviewConflict(RuntimeError):
    """The immutable target or its lifecycle projection is no longer reviewable."""


class ExperienceReviewService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、version_id、content_hash、stage、decision、reason、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def decide(
        self,
        *,
        actor: AuthorizedActor,
        version_id: UUID,
        content_hash: str,
        stage: ExperienceApprovalStage,
        decision: str,
        reason: str,
        operation_id: UUID | None = None,
    ) -> UUID:
        if decision not in {"approve", "reject"}:
            raise ExperienceReviewConflict("experience_review_decision_invalid")
        if stage is ExperienceApprovalStage.KNOWLEDGE and decision == "approve":
            raise ExperienceReviewConflict("knowledge_approval_requires_publication_command")
        if not reason.strip():
            raise ExperienceReviewConflict("experience_review_reason_required")
        HistoricalCaseExperienceService.validate_review_stage(actor=actor, stage=stage)
        operation_id = operation_id or uuid4()
        async with self._transaction():
            version = await self._lock_version(actor.tenant_id, version_id)
            state = await self._lock_state(actor.tenant_id, version_id)
            if version is None or state is None:
                raise ExperienceReviewConflict("experience_version_not_found")
            if version.content_hash != content_hash:
                raise ExperienceReviewConflict("experience_content_hash_mismatch")
            self._require_stage_status(state.lifecycle_status, stage)
            await self._require_publishable_privacy_assessment(
                tenant_id=actor.tenant_id,
                version_id=version_id,
                assessment_id=state.privacy_assessment_id,
            )
            if stage is ExperienceApprovalStage.KNOWLEDGE:
                await self._require_privacy_approval(
                    tenant_id=actor.tenant_id, version_id=version_id, content_hash=content_hash
                )
            existing = await self._session.scalar(
                select(ExperienceApproval).where(
                    ExperienceApproval.tenant_id == actor.tenant_id,
                    ExperienceApproval.version_id == version_id,
                    ExperienceApproval.stage == stage.value,
                )
            )
            if existing is not None:
                raise ExperienceReviewConflict("experience_stage_already_decided")
            if stage is ExperienceApprovalStage.KNOWLEDGE:
                await self._require_different_privacy_actor(
                    tenant_id=actor.tenant_id, version_id=version_id, actor_id=actor.user_id
                )
            approval = ExperienceApproval(
                tenant_id=actor.tenant_id,
                version_id=version_id,
                stage=stage.value,
                content_hash=content_hash,
                actor_id=_human_user_id(actor),
                actor_role=_actor_role_for_stage(stage),
                decision=decision,
                reason=reason,
            )
            self._session.add(approval)
            await self._session.flush()
            target = _target_for(stage, decision)
            transition_experience(
                ExperienceLifecycleStatus(state.lifecycle_status), target, reason_code=f"{stage.value}_{decision}"
            )
            old_status = state.lifecycle_status
            state.lifecycle_status = target.value
            state.state_version += 1
            if stage is ExperienceApprovalStage.PRIVACY and decision == "approve":
                state.privacy_approval_id = approval.approval_id
            if stage is ExperienceApprovalStage.KNOWLEDGE and decision == "approve":
                state.knowledge_approval_id = approval.approval_id
            self._session.add(
                ExperienceLifecycleEvent(
                    tenant_id=actor.tenant_id,
                    experience_id=version.experience_id,
                    version_id=version_id,
                    from_status=old_status,
                    to_status=target.value,
                    reason_code=f"{stage.value}_{decision}",
                    actor_id=_human_user_id(actor),
                    operation_id=operation_id,
                    event_metadata={"approval_id": str(approval.approval_id)},
                )
            )
            await self._audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor,
                    action="experience.review.decided",
                    object_type="experience_version",
                    object_id=str(version_id),
                    data_classification="operational",
                    before_summary={"status": old_status},
                    after_summary={"status": target.value, "stage": stage.value, "decision": decision},
                    metadata={"operation_id": str(operation_id)},
                )
            )
            return approval.approval_id

    # 1. 输入：调用方传入的 self、tenant_id、version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _lock_version(self, tenant_id: UUID, version_id: UUID) -> ExperienceVersion | None:
        value = await self._session.scalar(
            select(ExperienceVersion)
            .where(ExperienceVersion.tenant_id == tenant_id, ExperienceVersion.version_id == version_id)
            .with_for_update()
        )
        if value is None:
            return None
        if not isinstance(value, ExperienceVersion):
            raise TypeError("experience_version_query_returned_invalid_type")
        return value

    # 1. 输入：调用方传入的 self、tenant_id、version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceVersionLifecycleState | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _lock_state(self, tenant_id: UUID, version_id: UUID) -> ExperienceVersionLifecycleState | None:
        value = await self._session.scalar(
            select(ExperienceVersionLifecycleState)
            .where(
                ExperienceVersionLifecycleState.tenant_id == tenant_id,
                ExperienceVersionLifecycleState.version_id == version_id,
            )
            .with_for_update()
        )
        if value is None:
            return None
        if not isinstance(value, ExperienceVersionLifecycleState):
            raise TypeError("experience_lifecycle_query_returned_invalid_type")
        return value

    # 1. 输入：调用方传入的 self、tenant_id、version_id、content_hash。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 ExperienceReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _require_privacy_approval(self, *, tenant_id: UUID, version_id: UUID, content_hash: str) -> None:
        approval = await self._session.scalar(
            select(ExperienceApproval).where(
                ExperienceApproval.tenant_id == tenant_id,
                ExperienceApproval.version_id == version_id,
                ExperienceApproval.stage == ExperienceApprovalStage.PRIVACY.value,
                ExperienceApproval.content_hash == content_hash,
                ExperienceApproval.decision == "approve",
            )
        )
        if approval is None:
            raise ExperienceReviewConflict("privacy_approval_required_before_knowledge")

    # 1. 输入：调用方传入的 self、tenant_id、version_id、assessment_id。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 ExperienceReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _require_publishable_privacy_assessment(
        self,
        *,
        tenant_id: UUID,
        version_id: UUID,
        assessment_id: UUID | None,
    ) -> None:
        if assessment_id is None:
            raise ExperienceReviewConflict("publishable_privacy_assessment_required")
        assessment = await self._session.scalar(
            select(ExperiencePrivacyAssessment).where(
                ExperiencePrivacyAssessment.assessment_id == assessment_id,
                ExperiencePrivacyAssessment.tenant_id == tenant_id,
                ExperiencePrivacyAssessment.version_id == version_id,
                ExperiencePrivacyAssessment.publishable.is_(True),
            )
        )
        if assessment is None:
            raise ExperienceReviewConflict("publishable_privacy_assessment_required")

    # 1. 输入：调用方传入的 self、tenant_id、version_id、actor_id。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 ExperienceReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _require_different_privacy_actor(
        self, *, tenant_id: UUID, version_id: UUID, actor_id: UUID | None
    ) -> None:
        if actor_id is None:
            raise ExperienceReviewConflict("human_reviewer_required")
        same_actor = await self._session.scalar(
            select(ExperienceApproval.approval_id).where(
                ExperienceApproval.tenant_id == tenant_id,
                ExperienceApproval.version_id == version_id,
                ExperienceApproval.stage == ExperienceApprovalStage.PRIVACY.value,
                ExperienceApproval.decision == "approve",
                ExperienceApproval.actor_id == actor_id,
            )
        )
        if same_actor is not None:
            raise ExperienceReviewConflict("privacy_and_knowledge_reviewers_must_differ")

    # 1. 输入：调用方传入的 status、stage。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 ExperienceReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_stage_status(status: str, stage: ExperienceApprovalStage) -> None:
        expected = (
            ExperienceLifecycleStatus.PRIVACY_REVIEW_PENDING
            if stage is ExperienceApprovalStage.PRIVACY
            else ExperienceLifecycleStatus.KNOWLEDGE_REVIEW_PENDING
        )
        if status != expected.value:
            raise ExperienceReviewConflict("experience_version_not_pending_requested_review")

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 AsyncIterator[None]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[None]:
        if self._session.in_transaction():
            yield
            return
        async with self._session.begin():
            yield


# 1. 输入：调用方传入的 actor。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _human_user_id(actor: AuthorizedActor) -> UUID:
    if actor.user_id is None:
        raise ExperienceReviewConflict("human_reviewer_required")
    return actor.user_id


# 1. 输入：调用方传入的 stage、decision。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExperienceLifecycleStatus；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _target_for(stage: ExperienceApprovalStage, decision: str) -> ExperienceLifecycleStatus:
    if stage is ExperienceApprovalStage.PRIVACY:
        return (
            ExperienceLifecycleStatus.KNOWLEDGE_REVIEW_PENDING
            if decision == "approve"
            else ExperienceLifecycleStatus.PRIVACY_REJECTED
        )
    return (
        ExperienceLifecycleStatus.INDEXING_PENDING
        if decision == "approve"
        else ExperienceLifecycleStatus.KNOWLEDGE_REJECTED
    )


# 1. 输入：调用方传入的 stage。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _actor_role_for_stage(stage: ExperienceApprovalStage) -> str:
    return (
        "compliance_reviewer"
        if stage is ExperienceApprovalStage.PRIVACY
        else "knowledge_manager"
    )
