"""Fail-closed eligibility checks for export and rendering."""

from __future__ import annotations

import hashlib
import json
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.draft import DraftVersion
from apps.api.app.repositories.export_repository import ExportRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor, ResourceType
from apps.api.app.services.draft_basis_service import DraftBasisService
from apps.api.app.services.kill_switch_service import KillSwitchService
from packages.schemas.compliance import ComplianceStatus
from packages.schemas.drafts import DraftLifecycleStatus, ExportEligibilityProof


class ExportEligibilityError(AuthorizationDenied):
    """Export is unavailable because an exact business dependency is stale."""


class ExportEligibilityService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportEligibilityService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._repository = ExportRepository(session)
        self._authorization = AuthorizationService(SecurityRepository(session))
        self._basis = DraftBasisService(session)
        self._kill_switch = KillSwitchService(session, SecurityRepository(session))

    # 1. 输入：调用方传入的 self、actor、draft_version_id、expected_content_hash、expected_approval_decision_id。
    # 2. 逻辑：断言必要前置条件，并遵守 ExportEligibilityService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportEligibilityProof；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def assert_eligible(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
        expected_content_hash: str,
        expected_approval_decision_id: UUID,
    ) -> ExportEligibilityProof:
        draft = await self._repository.draft_for_scope(
            tenant_id=actor.tenant_id, draft_version_id=draft_version_id
        )
        if draft is None:
            raise ExportEligibilityError("Draft is unavailable in this tenant")
        await self._authorization.require(
            actor, Permission.DRAFT_EXPORT, ResourceRef(ResourceType.CASE, draft.case_id)
        )
        return await self.assert_approved_target(
            tenant_id=actor.tenant_id,
            draft_version_id=draft.draft_version_id,
            expected_content_hash=expected_content_hash,
            expected_approval_decision_id=expected_approval_decision_id,
            require_export_enabled=True,
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id、expected_content_hash、expected_approval_decision_id。
    # 2. 逻辑：断言必要前置条件，并遵守 ExportEligibilityService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportEligibilityProof；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def assert_job_eligible(
        self,
        *,
        tenant_id: UUID,
        draft_version_id: UUID,
        expected_content_hash: str,
        expected_approval_decision_id: UUID,
    ) -> ExportEligibilityProof:
        """Recheck a queued job without treating a Worker as a human exporter."""

        return await self.assert_approved_target(
            tenant_id=tenant_id,
            draft_version_id=draft_version_id,
            expected_content_hash=expected_content_hash,
            expected_approval_decision_id=expected_approval_decision_id,
            require_export_enabled=True,
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id、expected_content_hash、expected_approval_decision_id、require_export_enabled。
    # 2. 逻辑：断言必要前置条件，并遵守 ExportEligibilityService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportEligibilityProof；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def assert_approved_target(
        self,
        *,
        tenant_id: UUID,
        draft_version_id: UUID,
        expected_content_hash: str,
        expected_approval_decision_id: UUID,
        require_export_enabled: bool,
    ) -> ExportEligibilityProof:
        """Validate the immutable approval target for copy, download, or export."""

        if require_export_enabled:
            await self._kill_switch.require_enabled(tenant_id=tenant_id, feature_key="draft_export")
        draft = await self._repository.draft_for_scope(
            tenant_id=tenant_id, draft_version_id=draft_version_id
        )
        if draft is None:
            raise ExportEligibilityError("Draft no longer exists")
        return await self._assert_exact_target(
            tenant_id=tenant_id,
            draft=draft,
            expected_content_hash=expected_content_hash,
            expected_approval_decision_id=expected_approval_decision_id,
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft、expected_content_hash、expected_approval_decision_id。
    # 2. 逻辑：断言必要前置条件，并遵守 ExportEligibilityService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportEligibilityProof；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _assert_exact_target(
        self,
        *,
        tenant_id: UUID,
        draft: DraftVersion,
        expected_content_hash: str,
        expected_approval_decision_id: UUID,
    ) -> ExportEligibilityProof:
        if draft.content_hash != expected_content_hash:
            raise ExportEligibilityError("Draft content hash does not match the approved target")
        state = await self._repository.state_for_draft(
            tenant_id=tenant_id, draft_version_id=draft.draft_version_id
        )
        if state is None or state.lifecycle_status != DraftLifecycleStatus.APPROVED.value:
            raise ExportEligibilityError("Draft is not currently approved")
        decision = await self._repository.decision(
            tenant_id=tenant_id, decision_id=expected_approval_decision_id
        )
        if (
            decision is None
            or decision.decision != "approve"
            or decision.draft_version_id != draft.draft_version_id
            or decision.content_hash != draft.content_hash
            or decision.basis_snapshot_hash != draft.basis_snapshot_hash
            or await self._repository.decision_is_invalidated(
                tenant_id=tenant_id, decision_id=expected_approval_decision_id
            )
        ):
            raise ExportEligibilityError("Draft approval is not currently effective")
        evaluation = await self._repository.evaluation(
            tenant_id=tenant_id, evaluation_id=decision.compliance_evaluation_id
        )
        if (
            evaluation is None
            or state.latest_compliance_evaluation_id != evaluation.evaluation_id
            or evaluation.draft_version_id != draft.draft_version_id
            or evaluation.draft_content_hash != draft.content_hash
            or evaluation.basis_snapshot_hash != draft.basis_snapshot_hash
            or evaluation.status != ComplianceStatus.PASSED.value
        ):
            raise ExportEligibilityError("Current passed Compliance evaluation is required")
        basis = await self._basis.assert_fresh(
            snapshot_id=draft.basis_snapshot_id, tenant_id=tenant_id, case_id=draft.case_id
        )
        if not basis.fresh:
            raise ExportEligibilityError("Draft Evidence basis is stale")
        if not await self._repository.citations_complete(
            tenant_id=tenant_id, draft_version_id=draft.draft_version_id
        ):
            raise ExportEligibilityError("Draft Citations are incomplete")
        if await self._repository.has_blocking_finding(
            tenant_id=tenant_id, evaluation_id=evaluation.evaluation_id
        ):
            raise ExportEligibilityError("Compliance contains an effective blocking Finding")
        return ExportEligibilityProof(
            draft_version_id=draft.draft_version_id,
            content_hash=draft.content_hash,
            approval_decision_id=decision.decision_id,
            compliance_evaluation_id=evaluation.evaluation_id,
            basis_snapshot_hash=draft.basis_snapshot_hash,
            proof_hash=_proof_hash(draft=draft, decision_id=decision.decision_id, evaluation_id=evaluation.evaluation_id),
        )


# 1. 输入：调用方传入的 draft、decision_id、evaluation_id。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _proof_hash(*, draft: DraftVersion, decision_id: UUID, evaluation_id: UUID) -> str:
    payload = {
        "approval_decision_id": str(decision_id),
        "basis_snapshot_hash": draft.basis_snapshot_hash,
        "content_hash": draft.content_hash,
        "draft_version_id": str(draft.draft_version_id),
        "evaluation_id": str(evaluation_id),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()
