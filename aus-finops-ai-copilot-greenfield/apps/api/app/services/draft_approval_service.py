"""Business-specific four-eyes approval for an exact immutable Draft version."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal, Protocol
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.drafts.state_machines import transition_draft, transition_review_task
from apps.api.app.domain.runtime.state_machines import TransitionReason, require_run_transition
from apps.api.app.models.compliance import ComplianceEvaluation
from apps.api.app.models.conversation import (
    AgentRunStatus,
    OutboxEvent,
    RunOperation,
    RunOperationStatus,
    TurnStatus,
)
from apps.api.app.models.draft import DraftVersion, DraftVersionEvent, DraftVersionState
from apps.api.app.models.draft_review import (
    DraftApprovalDecision,
    DraftApprovalSubmission,
    DraftReviewTask,
    DraftReviewTaskEvent,
    DraftReviewTaskState,
)
from apps.api.app.repositories.draft_approval_repository import DraftApprovalRepository
from apps.api.app.repositories.run_event_repository import RunEventRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.run_events import RunEventInput, RunEventType
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied, require_human_actor
from apps.api.app.security.types import AuthorizedActor, HumanRole, ResourceType
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.draft_basis_service import DraftBasisService
from apps.api.app.services.run_event_service import RunEventService
from packages.schemas.compliance import DraftReviewTaskStatus, DraftReviewTaskType
from packages.schemas.drafts import (
    DraftApprovalDecisionRef,
    DraftApprovalSubmissionRef,
    DraftLifecycleStatus,
)


class DraftApprovalError(RuntimeError):
    """An approval request is outside the exact, current business target."""


class DraftApprovalConflictError(DraftApprovalError):
    """A competing change invalidated the approval target or task projection."""


class ApprovalReasonProtector(Protocol):
    """Protect human-entered reasons before their immutable persistence."""

    # 1. 输入：调用方传入的 self、tenant_id、plaintext。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ApprovalReasonProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def protect(self, *, tenant_id: UUID, plaintext: str) -> str: ...


class _UnavailableApprovalReasonProtector:
    # 1. 输入：调用方传入的 self、tenant_id、plaintext。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 _UnavailableApprovalReasonProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def protect(self, *, tenant_id: UUID, plaintext: str) -> str:
        del tenant_id, plaintext
        raise DraftApprovalError("approval reason protection is not configured")


class DraftApprovalService:
    """Submit and decide immutable Draft approvals without exposing Draft content to runtime state."""

    # 1. 输入：调用方传入的 self、session、reason_protector。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self, session: AsyncSession, *, reason_protector: ApprovalReasonProtector | None = None
    ) -> None:
        self._session = session
        self._repository = DraftApprovalRepository(session)
        self._authorization = AuthorizationService(SecurityRepository(session))
        self._basis = DraftBasisService(session)
        self._audit = AuditService(session)
        self._events = RunEventService(RunEventRepository(session))
        self._reason_protector = reason_protector or _UnavailableApprovalReasonProtector()

    # 1. 输入：调用方传入的 self、actor、draft_version_id、content_hash、compliance_evaluation_id、reason、client_request_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftApprovalSubmissionRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def submit(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
        content_hash: str,
        compliance_evaluation_id: UUID,
        reason: str,
        client_request_id: UUID,
    ) -> DraftApprovalSubmissionRef:
        """Create one exact, independently reviewable final-approval submission."""

        async with self._transaction():
            handler = await self._current_handler(actor)
            draft, state, evaluation = await self._load_submission_target(
                actor=handler,
                draft_version_id=draft_version_id,
                content_hash=content_hash,
                compliance_evaluation_id=compliance_evaluation_id,
            )
            if await self._repository.existing_submission(
                tenant_id=handler.tenant_id,
                draft_version_id=draft_version_id,
                content_hash=content_hash,
                compliance_evaluation_id=compliance_evaluation_id,
            ):
                raise DraftApprovalConflictError("Draft already has an approval submission")
            protected_reason = self._protected_reason(tenant_id=handler.tenant_id, reason=reason)
            submission = DraftApprovalSubmission(
                submission_id=uuid4(),
                tenant_id=handler.tenant_id,
                case_id=draft.case_id,
                draft_version_id=draft.draft_version_id,
                content_hash=draft.content_hash,
                compliance_evaluation_id=evaluation.evaluation_id,
                basis_snapshot_hash=draft.basis_snapshot_hash,
                submitted_by_id=handler.user_id,
                signed_reason_ciphertext=protected_reason,
                operation_id=client_request_id,
            )
            task = DraftReviewTask(
                task_id=uuid4(),
                tenant_id=handler.tenant_id,
                case_id=draft.case_id,
                draft_version_id=draft.draft_version_id,
                task_type=DraftReviewTaskType.FINAL_APPROVAL.value,
                domain_target_type="draft_approval_submission",
                domain_target_id=submission.submission_id,
                assigned_to=None,
                snapshot_hash=evaluation.evaluation_hash,
            )
            task_state = DraftReviewTaskState(
                task_id=task.task_id,
                tenant_id=handler.tenant_id,
                case_id=draft.case_id,
                draft_version_id=draft.draft_version_id,
                task_type=task.task_type,
                domain_target_type=task.domain_target_type,
                domain_target_id=task.domain_target_id,
                status=DraftReviewTaskStatus.OPEN.value,
                state_version=1,
            )
            self._repository.add_submission(submission)
            self._repository.add_task(
                task,
                task_state,
                DraftReviewTaskEvent(
                    tenant_id=handler.tenant_id,
                    task_id=task.task_id,
                    event_type="task_opened",
                    from_status=None,
                    to_status=DraftReviewTaskStatus.OPEN.value,
                    actor_id=handler.user_id,
                    reason_code="final_approval_requested",
                    operation_id=client_request_id,
                ),
            )
            await self._transition_draft(
                actor=handler,
                draft=draft,
                state=state,
                target=DraftLifecycleStatus.APPROVAL_PENDING,
                reason_code="draft_submitted_for_approval",
                operation_id=client_request_id,
                safe_metadata={"submission_id": str(submission.submission_id)},
            )
            await self._interrupt_run(actor=handler, draft=draft)
            await self._audit.record(
                AuditEvent(
                    tenant_id=handler.tenant_id,
                    actor=handler,
                    action="draft_approval.submitted",
                    object_type="draft_approval_submission",
                    object_id=str(submission.submission_id),
                    data_classification="case_metadata",
                    before_summary={"draft_status": DraftLifecycleStatus.PASSED.value},
                    after_summary={"draft_status": DraftLifecycleStatus.APPROVAL_PENDING.value},
                    metadata={
                        "case_id": str(draft.case_id),
                        "draft_version_id": str(draft.draft_version_id),
                        "compliance_evaluation_id": str(evaluation.evaluation_id),
                    },
                    request_id=str(client_request_id),
                )
            )
            await self._session.flush()
            return DraftApprovalSubmissionRef(
                submission_id=submission.submission_id,
                draft_version_id=draft.draft_version_id,
                content_hash=draft.content_hash,
                compliance_evaluation_id=evaluation.evaluation_id,
            )

    # 1. 输入：调用方传入的 self、actor、submission_id、decision、reason、client_request_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftApprovalDecisionRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def decide(
        self,
        *,
        actor: AuthorizedActor,
        submission_id: UUID,
        decision: Literal["approve", "reject", "request_revision"],
        reason: str,
        client_request_id: UUID,
    ) -> DraftApprovalDecisionRef:
        """Record one independent decision and resume the original paused Run by reference."""

        if decision not in {"approve", "reject", "request_revision"}:
            raise DraftApprovalError("Approval decision is not recognized")
        async with self._transaction():
            reviewer = await self._current_reviewer(actor)
            submission = await self._repository.lock_submission(
                tenant_id=reviewer.tenant_id, submission_id=submission_id
            )
            if submission is None:
                raise DraftApprovalError("Draft approval submission is unavailable in this tenant")
            draft = await self._repository.lock_draft(
                tenant_id=reviewer.tenant_id, draft_version_id=submission.draft_version_id
            )
            state = await self._repository.lock_draft_state(
                tenant_id=reviewer.tenant_id, draft_version_id=submission.draft_version_id
            )
            evaluation = await self._repository.lock_evaluation(
                tenant_id=reviewer.tenant_id,
                evaluation_id=submission.compliance_evaluation_id,
            )
            task_record = await self._repository.lock_final_approval_task(
                tenant_id=reviewer.tenant_id, submission_id=submission.submission_id
            )
            self._validate_decision_target(
                reviewer=reviewer,
                submission=submission,
                draft=draft,
                state=state,
                evaluation=evaluation,
                task_record=task_record,
            )
            assert draft is not None and state is not None and evaluation is not None and task_record is not None
            task, task_state = task_record
            await self._authorization.require(
                reviewer, Permission.DRAFT_APPROVE, ResourceRef(ResourceType.CASE, draft.case_id)
            )
            if await self._repository.decision_for_submission(
                tenant_id=reviewer.tenant_id, submission_id=submission.submission_id
            ):
                raise DraftApprovalConflictError("Draft approval submission already has a decision")
            await self._claim_task_for_decision(
                reviewer=reviewer, task=task, state=task_state, operation_id=client_request_id
            )
            await self._assert_current_target(
                draft=draft,
                state=state,
                evaluation=evaluation,
                submission=submission,
            )
            protected_reason = self._protected_reason(tenant_id=reviewer.tenant_id, reason=reason)
            record = DraftApprovalDecision(
                decision_id=uuid4(),
                tenant_id=reviewer.tenant_id,
                submission_id=submission.submission_id,
                draft_version_id=draft.draft_version_id,
                content_hash=draft.content_hash,
                compliance_evaluation_id=evaluation.evaluation_id,
                basis_snapshot_hash=draft.basis_snapshot_hash,
                actor_id=reviewer.user_id,
                decision=decision,
                signed_reason_ciphertext=protected_reason,
                operation_id=client_request_id,
            )
            self._repository.add_decision(record)
            reviewer_id = _human_user_id(reviewer)
            await self._move_task(
                task=task,
                state=task_state,
                target=DraftReviewTaskStatus.IN_REVIEW,
                actor_id=reviewer_id,
                reason_code="final_approval_review_started",
                operation_id=client_request_id,
            )
            await self._move_task(
                task=task,
                state=task_state,
                target=DraftReviewTaskStatus.RESOLVED,
                actor_id=reviewer_id,
                reason_code=f"final_approval_{decision}",
                operation_id=client_request_id,
            )
            target = {
                "approve": DraftLifecycleStatus.APPROVED,
                "reject": DraftLifecycleStatus.BLOCKED,
                "request_revision": DraftLifecycleStatus.PASSED,
            }[decision]
            await self._transition_draft(
                actor=reviewer,
                draft=draft,
                state=state,
                target=target,
                reason_code=f"final_approval_{decision}",
                operation_id=client_request_id,
                safe_metadata={"decision_id": str(record.decision_id)},
            )
            self._repository.add_run_operation(
                RunOperation(
                    tenant_id=reviewer.tenant_id,
                    run_id=draft.run_id,
                    node_id="await_human",
                    operation_key=f"draft_approval_decision:{submission.submission_id}",
                    status=RunOperationStatus.COMPLETED,
                    result_type="draft_approval_decision",
                    result_id=record.decision_id,
                    result_version=1,
                )
            )
            await self._resume_run(actor=reviewer, draft=draft)
            await self._audit.record(
                AuditEvent(
                    tenant_id=reviewer.tenant_id,
                    actor=reviewer,
                    action="draft_approval.decided",
                    object_type="draft_approval_decision",
                    object_id=str(record.decision_id),
                    data_classification="case_metadata",
                    before_summary={"draft_status": DraftLifecycleStatus.APPROVAL_PENDING.value},
                    after_summary={"draft_status": target.value},
                    metadata={
                        "case_id": str(draft.case_id),
                        "draft_version_id": str(draft.draft_version_id),
                        "submission_id": str(submission.submission_id),
                        "decision": decision,
                    },
                    request_id=str(client_request_id),
                )
            )
            await self._session.flush()
            return DraftApprovalDecisionRef(
                decision_id=record.decision_id,
                submission_id=submission.submission_id,
                decision=decision,
                effective=True,
            )

    # 1. 输入：调用方传入的 self、actor。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 AuthorizedActor；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _current_handler(self, actor: AuthorizedActor) -> AuthorizedActor:
        require_human_actor(actor)
        if actor.user_id is None:
            raise AuthorizationDenied("A human Case Handler identity is required")
        handler = await self._authorization.resolve_human_actor(
            user_id=actor.user_id, tenant_id=actor.tenant_id, correlation_id=actor.correlation_id
        )
        if HumanRole.CASE_HANDLER not in handler.roles:
            raise AuthorizationDenied("A Case Handler is required")
        return handler

    # 1. 输入：调用方传入的 self、actor。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 AuthorizedActor；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _current_reviewer(self, actor: AuthorizedActor) -> AuthorizedActor:
        require_human_actor(actor)
        if actor.user_id is None:
            raise AuthorizationDenied("A human Compliance Reviewer identity is required")
        reviewer = await self._authorization.resolve_human_actor(
            user_id=actor.user_id, tenant_id=actor.tenant_id, correlation_id=actor.correlation_id
        )
        if HumanRole.COMPLIANCE_REVIEWER not in reviewer.roles:
            raise AuthorizationDenied("A Compliance Reviewer is required")
        if reviewer.membership_id is None or not await self._repository.reviewer_is_available(
            tenant_id=reviewer.tenant_id, membership_id=reviewer.membership_id
        ):
            raise AuthorizationDenied("Reviewer is not available for assignment")
        return reviewer

    # 1. 输入：调用方传入的 self、actor、draft_version_id、content_hash、compliance_evaluation_id。
    # 2. 逻辑：加载持久化或外部数据，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftVersion, DraftVersionState, ComplianceEvaluation]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _load_submission_target(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
        content_hash: str,
        compliance_evaluation_id: UUID,
    ) -> tuple[DraftVersion, DraftVersionState, ComplianceEvaluation]:
        draft = await self._repository.lock_draft(
            tenant_id=actor.tenant_id, draft_version_id=draft_version_id
        )
        state = await self._repository.lock_draft_state(
            tenant_id=actor.tenant_id, draft_version_id=draft_version_id
        )
        evaluation = await self._repository.lock_evaluation(
            tenant_id=actor.tenant_id, evaluation_id=compliance_evaluation_id
        )
        if draft is None or state is None or evaluation is None:
            raise DraftApprovalError("Draft approval target is unavailable in this tenant")
        await self._authorization.require(
            actor, Permission.DRAFT_SUBMIT, ResourceRef(ResourceType.CASE, draft.case_id)
        )
        if (
            draft.content_hash != content_hash
            or state.lifecycle_status != DraftLifecycleStatus.PASSED.value
            or state.latest_compliance_evaluation_id != evaluation.evaluation_id
            or evaluation.draft_version_id != draft.draft_version_id
            or evaluation.draft_content_hash != draft.content_hash
            or evaluation.basis_snapshot_hash != draft.basis_snapshot_hash
        ):
            raise DraftApprovalConflictError("Draft approval submission target is stale or unvalidated")
        await self._assert_fresh_and_effective(
            tenant_id=actor.tenant_id,
            case_id=draft.case_id,
            draft=draft,
            evaluation=evaluation,
        )
        return draft, state, evaluation

    # 1. 输入：调用方传入的 self、draft、state、evaluation、submission。
    # 2. 逻辑：断言必要前置条件，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _assert_current_target(
        self,
        *,
        draft: DraftVersion,
        state: DraftVersionState,
        evaluation: ComplianceEvaluation,
        submission: DraftApprovalSubmission,
    ) -> None:
        if (
            state.lifecycle_status != DraftLifecycleStatus.APPROVAL_PENDING.value
            or state.latest_compliance_evaluation_id != evaluation.evaluation_id
            or draft.content_hash != submission.content_hash
            or draft.basis_snapshot_hash != submission.basis_snapshot_hash
            or evaluation.draft_version_id != draft.draft_version_id
            or evaluation.draft_content_hash != draft.content_hash
            or evaluation.basis_snapshot_hash != draft.basis_snapshot_hash
            or evaluation.evaluation_id != submission.compliance_evaluation_id
        ):
            raise DraftApprovalConflictError("Draft approval target changed after submission")
        await self._assert_fresh_and_effective(
            tenant_id=draft.tenant_id, case_id=draft.case_id, draft=draft, evaluation=evaluation
        )

    # 1. 输入：调用方传入的 self、tenant_id、case_id、draft、evaluation。
    # 2. 逻辑：断言必要前置条件，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _assert_fresh_and_effective(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        draft: DraftVersion,
        evaluation: ComplianceEvaluation,
    ) -> None:
        freshness = await self._basis.assert_fresh(
            snapshot_id=draft.basis_snapshot_id, tenant_id=tenant_id, case_id=case_id
        )
        if not freshness.fresh:
            raise DraftApprovalConflictError("Draft basis is no longer fresh")
        if await self._repository.blocking_findings(
            tenant_id=tenant_id, evaluation_id=evaluation.evaluation_id
        ):
            raise DraftApprovalConflictError("Draft has effective blocking Compliance Findings")

    # 1. 输入：调用方传入的 reviewer、submission、draft、state、evaluation、task_record。
    # 2. 逻辑：验证输入和业务约束，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_decision_target(
        *,
        reviewer: AuthorizedActor,
        submission: DraftApprovalSubmission,
        draft: DraftVersion | None,
        state: DraftVersionState | None,
        evaluation: ComplianceEvaluation | None,
        task_record: tuple[DraftReviewTask, DraftReviewTaskState] | None,
    ) -> None:
        if draft is None or state is None or evaluation is None or task_record is None:
            raise DraftApprovalError("Draft approval decision target is unavailable")
        task, task_state = task_record
        if (
            submission.submitted_by_id == reviewer.user_id
            or draft.human_content_author_id == reviewer.user_id
        ):
            raise AuthorizationDenied("Draft approval requires an independent natural person")
        if (
            submission.case_id != draft.case_id
            or task.draft_version_id != draft.draft_version_id
            or task.snapshot_hash != evaluation.evaluation_hash
            or task_state.status not in {DraftReviewTaskStatus.OPEN.value, DraftReviewTaskStatus.ASSIGNED.value}
            or (task.assigned_to is not None and task.assigned_to != reviewer.user_id)
        ):
            raise DraftApprovalConflictError("Final approval task is stale or assigned to another reviewer")

    # 1. 输入：调用方传入的 self、reviewer、task、state、operation_id。
    # 2. 逻辑：原子申领待处理工作，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _claim_task_for_decision(
        self,
        *,
        reviewer: AuthorizedActor,
        task: DraftReviewTask,
        state: DraftReviewTaskState,
        operation_id: UUID,
    ) -> None:
        if task.assigned_to is None:
            task.assigned_to = reviewer.user_id
            await self._move_task(
                task=task,
                state=state,
                target=DraftReviewTaskStatus.ASSIGNED,
                actor_id=_human_user_id(reviewer),
                reason_code="final_approval_reviewer_claimed",
                operation_id=operation_id,
            )
        if task.assigned_to != reviewer.user_id or state.status != DraftReviewTaskStatus.ASSIGNED.value:
            raise DraftApprovalConflictError("Final approval task is not assigned to this reviewer")

    # 1. 输入：调用方传入的 self、task、state、target、actor_id、reason_code、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _move_task(
        self,
        *,
        task: DraftReviewTask,
        state: DraftReviewTaskState,
        target: DraftReviewTaskStatus,
        actor_id: UUID,
        reason_code: str,
        operation_id: UUID,
    ) -> None:
        current = DraftReviewTaskStatus(state.status)
        transition_review_task(current=current, target=target, reason_code=reason_code)
        if not await self._repository.update_task_state_cas(
            tenant_id=task.tenant_id,
            task_id=task.task_id,
            expected_version=state.state_version,
            status=target.value,
        ):
            raise DraftApprovalConflictError("Final approval task state CAS failed")
        await self._session.refresh(state)
        self._repository.add_task_event(
            DraftReviewTaskEvent(
                tenant_id=task.tenant_id,
                task_id=task.task_id,
                event_type="task_state_changed",
                from_status=current.value,
                to_status=target.value,
                actor_id=actor_id,
                reason_code=reason_code,
                operation_id=operation_id,
            )
        )

    # 1. 输入：调用方传入的 self、actor、draft、state、target、reason_code、operation_id、safe_metadata。
    # 2. 逻辑：校验并执行状态迁移，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _transition_draft(
        self,
        *,
        actor: AuthorizedActor,
        draft: DraftVersion,
        state: DraftVersionState,
        target: DraftLifecycleStatus,
        reason_code: str,
        operation_id: UUID,
        safe_metadata: dict[str, str],
    ) -> None:
        current = DraftLifecycleStatus(state.lifecycle_status)
        transition_draft(current=current, target=target, reason_code=reason_code)
        if not await self._repository.update_draft_state_cas(
            tenant_id=actor.tenant_id,
            draft_version_id=draft.draft_version_id,
            expected_version=state.state_version,
            lifecycle_status=target.value,
        ):
            raise DraftApprovalConflictError("Draft state CAS failed")
        await self._session.refresh(state)
        self._repository.add_draft_event(
            DraftVersionEvent(
                tenant_id=actor.tenant_id,
                draft_version_id=draft.draft_version_id,
                from_status=current.value,
                to_status=target.value,
                reason_code=reason_code,
                actor_type=actor.actor_type.value,
                actor_id=actor.user_id,
                operation_id=operation_id,
                safe_metadata=safe_metadata,
            )
        )

    # 1. 输入：调用方传入的 self、actor、draft。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _interrupt_run(self, *, actor: AuthorizedActor, draft: DraftVersion) -> None:
        if draft.run_id is None or draft.turn_id is None:
            raise DraftApprovalConflictError("Draft has no resumable Run")
        run = await self._repository.lock_run(
            tenant_id=actor.tenant_id,
            case_id=draft.case_id,
            conversation_id=draft.conversation_id,
            turn_id=draft.turn_id,
            run_id=draft.run_id,
        )
        turn = await self._repository.lock_turn(turn_id=draft.turn_id)
        conversation = await self._repository.lock_conversation(conversation_id=draft.conversation_id)
        if (
            run is None
            or turn is None
            or conversation is None
            or run.status != AgentRunStatus.RUNNING
            or turn.status != TurnStatus.RUNNING
            or conversation.active_turn_id != turn.turn_id
        ):
            raise DraftApprovalConflictError("Draft Run is not available for final approval")
        require_run_transition(
            current=AgentRunStatus(run.status),
            target=AgentRunStatus.INTERRUPTED,
            reason=TransitionReason.HUMAN_REVIEW_REQUESTED,
        )
        run.status = AgentRunStatus.INTERRUPTED
        run.version += 1
        require_run_transition(
            current=AgentRunStatus.INTERRUPTED,
            target=AgentRunStatus.AWAITING_HUMAN,
            reason=TransitionReason.HUMAN_REVIEW_REQUESTED,
        )
        run.status = AgentRunStatus.AWAITING_HUMAN
        run.lease_owner = None
        run.lease_expires_at = None
        run.version += 1
        await self._events.append(
            run=run,
            event_key=f"run:{run.run_id}:status:{run.version}:final_approval_required",
            event=RunEventInput(
                event_type=RunEventType.HUMAN_REVIEW_REQUIRED,
                payload={"code": "final_approval"},
            ),
        )

    # 1. 输入：调用方传入的 self、actor、draft。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _resume_run(self, *, actor: AuthorizedActor, draft: DraftVersion) -> None:
        if draft.run_id is None or draft.turn_id is None:
            raise DraftApprovalConflictError("Draft has no resumable Run")
        run = await self._repository.lock_run(
            tenant_id=actor.tenant_id,
            case_id=draft.case_id,
            conversation_id=draft.conversation_id,
            turn_id=draft.turn_id,
            run_id=draft.run_id,
        )
        turn = await self._repository.lock_turn(turn_id=draft.turn_id)
        conversation = await self._repository.lock_conversation(conversation_id=draft.conversation_id)
        if (
            run is None
            or turn is None
            or conversation is None
            or run.status != AgentRunStatus.AWAITING_HUMAN
            or turn.status != TurnStatus.RUNNING
            or conversation.active_turn_id != turn.turn_id
        ):
            raise DraftApprovalConflictError("Draft Run is not awaiting this final approval")
        require_run_transition(
            current=AgentRunStatus.AWAITING_HUMAN,
            target=AgentRunStatus.QUEUED,
            reason=TransitionReason.HUMAN_REVIEW_RESOLVED,
        )
        run.status = AgentRunStatus.QUEUED
        run.version += 1
        self._repository.add_outbox(
            OutboxEvent(
                tenant_id=actor.tenant_id,
                event_type="agent.run.resumed",
                reference_type="agent_run",
                reference_id=run.run_id,
                routing_key="agent_interactive",
                idempotency_key=f"agent.run.resumed:{run.run_id}:{run.version}",
            )
        )
        await self._events.append(
            run=run,
            event_key=f"run:{run.run_id}:resume:{run.version}:run_queued",
            event=RunEventInput(
                event_type=RunEventType.RUN_QUEUED,
                payload={"attempt_no": run.attempt_no},
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、reason。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _protected_reason(self, *, tenant_id: UUID, reason: str) -> str:
        if not reason.strip():
            raise DraftApprovalError("A signed approval reason is required")
        protected = self._reason_protector.protect(tenant_id=tenant_id, plaintext=reason)
        if not protected.strip():
            raise DraftApprovalError("approval reason protection returned an empty value")
        return protected

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalService 所属的业务约束。
    # 3. 输出：返回签名约定的 AsyncIterator[None]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[None]:
        """Join an authenticated request transaction through a savepoint when necessary."""

        if self._session.in_transaction():
            async with self._session.begin_nested():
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
        raise AuthorizationDenied("A human user identity is required")
    return actor.user_id
