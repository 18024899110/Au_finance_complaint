"""Deterministic façade for tenant historical experience operations.

Persistence, privacy providers, and retrieval adapters are deliberately not wired here yet.  This
façade centralizes the authorization and lifecycle rules so later implementations cannot expose a
raw repository or let an Agent/Worker act as a human approver.
"""

from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.historical_experience.chunking import ExperienceChunkProfile
from apps.api.app.domain.historical_experience.state_machines import transition_experience
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import (
    AuthorizationDenied,
    has_base_permission,
    require_human_actor,
)
from apps.api.app.security.types import AuthorizedActor, HumanRole
from packages.schemas.experience import (
    ExperienceApprovalStage,
    ExperienceLifecycleStatus,
    ExperiencePublicationRef,
    ExperienceTransition,
)


class ExperienceCommandUnavailable(RuntimeError):
    """Raised while the feature remains unimplemented or disabled by design."""


class HistoricalCaseExperienceService:
    """Small policy façade; it never treats a provider proposal as an approval."""

    # 1. 输入：调用方传入的 actor。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 HistoricalCaseExperienceService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def authorize_privacy_review(actor: AuthorizedActor) -> None:
        require_human_actor(actor)
        if HumanRole.COMPLIANCE_REVIEWER not in actor.roles or not has_base_permission(
            actor, Permission.EXPERIENCE_PRIVACY_REVIEW
        ):
            raise AuthorizationDenied("An assigned Compliance Reviewer is required")

    # 1. 输入：调用方传入的 actor。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 HistoricalCaseExperienceService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def authorize_knowledge_publication(actor: AuthorizedActor) -> None:
        require_human_actor(actor)
        if HumanRole.KNOWLEDGE_MANAGER not in actor.roles or not has_base_permission(
            actor, Permission.EXPERIENCE_KNOWLEDGE_PUBLISH
        ):
            raise AuthorizationDenied("An authorized Knowledge Manager is required")

    # 1. 输入：调用方传入的 actor。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 HistoricalCaseExperienceService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def authorize_emergency_stop(actor: AuthorizedActor) -> None:
        require_human_actor(actor)
        if not (
            has_base_permission(actor, Permission.EXPERIENCE_SUSPEND)
            or has_base_permission(actor, Permission.EXPERIENCE_WITHDRAW)
        ):
            raise AuthorizationDenied("An authorized experience reviewer is required")

    # 1. 输入：调用方传入的 actor、stage。
    # 2. 逻辑：验证输入和业务约束，并遵守 HistoricalCaseExperienceService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def validate_review_stage(*, actor: AuthorizedActor, stage: ExperienceApprovalStage) -> None:
        if stage is ExperienceApprovalStage.PRIVACY:
            HistoricalCaseExperienceService.authorize_privacy_review(actor)
            return
        if stage is ExperienceApprovalStage.KNOWLEDGE:
            HistoricalCaseExperienceService.authorize_knowledge_publication(actor)
            return
        raise AuthorizationDenied("Unknown experience approval stage")

    # 1. 输入：调用方传入的 source、target、reason_code。
    # 2. 逻辑：校验并执行状态迁移，并遵守 HistoricalCaseExperienceService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceTransition；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def transition(
        *,
        source: ExperienceLifecycleStatus,
        target: ExperienceLifecycleStatus,
        reason_code: str,
    ) -> ExperienceTransition:
        if not reason_code.strip():
            raise ValueError("A lifecycle transition requires a reason code")
        return transition_experience(source, target, reason_code=reason_code)

    # 1. 输入：调用方传入的 无显式参数。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 HistoricalCaseExperienceService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def require_runtime_enabled() -> None:
        """Keep retrieval and candidate generation fail-closed until formal activation."""

        raise ExperienceCommandUnavailable(
            "tenant historical experience is not active; approved configuration and gates are required"
        )

    # 1. 输入：调用方传入的 session、actor、version_id、expected_content_hash、privacy_approval_id、reason_code、operation_id、chunk_profile。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 HistoricalCaseExperienceService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperiencePublicationRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    async def approve_knowledge_and_schedule_index(
        *,
        session: AsyncSession,
        actor: AuthorizedActor,
        version_id: UUID,
        expected_content_hash: str,
        privacy_approval_id: UUID,
        reason_code: str,
        operation_id: UUID | None = None,
        chunk_profile: ExperienceChunkProfile | None = None,
    ) -> ExperiencePublicationRef:
        """Enter the single publication transaction through the domain façade."""
        from apps.api.app.services.experience_publication_service import (
            ExperiencePublicationService,
        )

        return await ExperiencePublicationService(session, chunk_profile=chunk_profile).approve_knowledge_and_schedule_index(
            actor=actor,
            version_id=version_id,
            expected_content_hash=expected_content_hash,
            privacy_approval_id=privacy_approval_id,
            reason_code=reason_code,
            operation_id=operation_id or uuid4(),
        )

    # 1. 输入：调用方传入的 session、tenant_id、version_id、reconciliation_id、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 HistoricalCaseExperienceService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceLifecycleStatus；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    async def activate_after_index_reconciliation(
        *,
        session: AsyncSession,
        tenant_id: UUID,
        version_id: UUID,
        reconciliation_id: UUID,
        operation_id: UUID | None = None,
    ) -> ExperienceLifecycleStatus:
        """Activate only after the dedicated Worker has committed reconciliation proof."""
        from apps.api.app.services.experience_publication_service import (
            ExperiencePublicationService,
        )

        return await ExperiencePublicationService(session).activate_after_index_reconciliation(
            tenant_id=tenant_id,
            version_id=version_id,
            reconciliation_id=reconciliation_id,
            operation_id=operation_id or uuid4(),
        )
