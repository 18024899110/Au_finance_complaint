"""Open and resolve typed human-review tasks without exposing Draft content to runtime state."""

from __future__ import annotations

from typing import Protocol
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.drafts.state_machines import transition_draft, transition_review_task
from apps.api.app.domain.reviews.types import DraftReviewTaskRef
from apps.api.app.domain.runtime.state_machines import TransitionReason, require_run_transition
from apps.api.app.models.compliance import (
    ComplianceEvaluation,
    ComplianceFinding,
    ComplianceFindingDisposition,
)
from apps.api.app.models.conversation import AgentRun, AgentRunStatus, OutboxEvent, TurnStatus
from apps.api.app.models.draft import DraftVersion, DraftVersionEvent, DraftVersionState
from apps.api.app.models.draft_review import (
    DraftReviewTask,
    DraftReviewTaskEvent,
    DraftReviewTaskState,
)
from apps.api.app.repositories.draft_review_repository import DraftReviewRepository
from apps.api.app.repositories.run_event_repository import RunEventRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.run_events import RunEventInput, RunEventType
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied, require_human_actor
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole, ResourceType
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.run_event_service import RunEventService
from packages.schemas.agent_types import AgentName, AgentNodeId, TrustedRunContext
from packages.schemas.compliance import (
    ComplianceStatus,
    DraftReviewResolution,
    DraftReviewResolutionRequest,
    DraftReviewTaskStatus,
    DraftReviewTaskType,
    FindingDisposition,
    FindingSeverity,
)
from packages.schemas.drafts import DraftLifecycleStatus
from packages.schemas.runtime_state import (
    RuntimeInterruptRef,
    RuntimeInterruptTaskType,
    RuntimeInterruptType,
)


class DraftReviewError(RuntimeError):
    """A typed human-review request cannot change trusted Draft state."""


class DraftReviewConflictError(DraftReviewError):
    """The task, Draft, or Run changed after the caller's CAS snapshot."""


class ReviewReasonProtectionUnavailable(DraftReviewError):
    """Review dispositions fail closed when the approved reason protector is absent."""


class ReviewReasonProtector(Protocol):
    """Protect reviewer-entered reasons before immutable persistence."""

    # 1. 输入：调用方传入的 self、tenant_id、plaintext。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ReviewReasonProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def protect(self, *, tenant_id: UUID, plaintext: str) -> str: ...


class _UnavailableReviewReasonProtector:
    # 1. 输入：调用方传入的 self、tenant_id、plaintext。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 _UnavailableReviewReasonProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def protect(self, *, tenant_id: UUID, plaintext: str) -> str:
        del tenant_id, plaintext
        raise ReviewReasonProtectionUnavailable("review reason protection is not configured")


class DraftReviewService:
    """Own typed review work, Finding dispositions, and same-Run resume delivery."""

    # 1. 输入：调用方传入的 self、session、reason_protector。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self, session: AsyncSession, *, reason_protector: ReviewReasonProtector | None = None
    ) -> None:
        self._session = session
        self._repository = DraftReviewRepository(session)
        self._authorization = AuthorizationService(SecurityRepository(session))
        self._audit = AuditService(session)
        self._events = RunEventService(RunEventRepository(session))
        self._reason_protector = reason_protector or _UnavailableReviewReasonProtector()

    # 1. 输入：调用方传入的 self、trusted_context、evaluation_id、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 RuntimeInterruptRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def open_for_compliance(
        self,
        *,
        trusted_context: TrustedRunContext,
        evaluation_id: UUID,
        operation_id: UUID,
    ) -> RuntimeInterruptRef:
        """Open one immutable task per reviewable Finding and suspend the current Run."""

        self._validate_compliance_context(context=trusted_context, operation_id=operation_id)
        async with self._session.begin():
            evaluation, draft, state, run = await self._load_opening_scope(
                context=trusted_context, evaluation_id=evaluation_id
            )
            findings = await self._repository.reviewable_findings(
                tenant_id=trusted_context.tenant_id, evaluation_id=evaluation_id
            )
            if not findings:
                raise DraftReviewError("Compliance evaluation has no reviewable Findings")
            task_refs: list[DraftReviewTaskRef] = []
            for finding in findings:
                task_refs.append(
                    await self._open_or_load_task(
                        context=trusted_context,
                        evaluation_id=evaluation_id,
                        evaluation_hash=evaluation.evaluation_hash,
                        draft_version_id=draft.draft_version_id,
                        finding_id=finding.finding_id,
                        operation_id=operation_id,
                    )
                )
            if run.status == AgentRunStatus.RUNNING:
                await self._interrupt_run(run=run, state=state, context=trusted_context)
            elif run.status != AgentRunStatus.AWAITING_HUMAN:
                raise DraftReviewError("Compliance Run is not available for human review")
            await self._session.flush()
            return _interrupt_ref(task_refs[0])

    # 1. 输入：调用方传入的 self、actor、task_id、expected_task_version。
    # 2. 逻辑：原子申领待处理工作，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftReviewTaskRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def claim(
        self, *, actor: AuthorizedActor, task_id: UUID, expected_task_version: int
    ) -> DraftReviewTaskRef:
        """Atomically let an eligible Compliance Reviewer claim an unassigned task."""

        async with self._session.begin():
            reviewer = await self._current_reviewer(actor)
            if reviewer.membership_id is None or not await self._repository.reviewer_is_available(
                tenant_id=reviewer.tenant_id, membership_id=reviewer.membership_id
            ):
                raise AuthorizationDenied("Reviewer is not available for assignment")
            task, state = await self._require_task_for_reviewer(
                reviewer=reviewer, task_id=task_id, expected_version=expected_task_version
            )
            if DraftReviewTaskStatus(state.status) is not DraftReviewTaskStatus.OPEN:
                raise DraftReviewConflictError("Review task is no longer available to claim")
            if task.assigned_to is not None:
                raise DraftReviewConflictError("Review task is already assigned")
            await self._move_task(
                task=task,
                state=state,
                target=DraftReviewTaskStatus.ASSIGNED,
                actor_id=reviewer.user_id,
                reason_code="reviewer_claimed",
                operation_id=uuid4(),
            )
            task.assigned_to = reviewer.user_id
            await self._audit.record(
                AuditEvent(
                    tenant_id=reviewer.tenant_id,
                    actor=reviewer,
                    action="draft_review.task_claimed",
                    object_type="draft_review_task",
                    object_id=str(task.task_id),
                    data_classification="case_metadata",
                    before_summary={"status": DraftReviewTaskStatus.OPEN.value},
                    after_summary={"status": DraftReviewTaskStatus.ASSIGNED.value},
                    metadata={"case_id": str(task.case_id)},
                )
            )
            await self._session.flush()
            evaluation_id = await self._repository.evaluation_id_for_finding(
                tenant_id=reviewer.tenant_id, finding_id=task.domain_target_id
            )
            if evaluation_id is None:
                raise DraftReviewConflictError("Review task Finding has no Compliance evaluation")
            return _task_ref(
                task=task,
                status=DraftReviewTaskStatus(state.status),
                state_version=state.state_version,
                evaluation_id=evaluation_id,
            )

    # 1. 输入：调用方传入的 self、actor、task_id、resolution、client_request_id。
    # 2. 逻辑：解析并确定领域结论，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def resolve(
        self,
        *,
        actor: AuthorizedActor,
        task_id: UUID,
        resolution: DraftReviewResolutionRequest,
        client_request_id: UUID,
    ) -> UUID:
        """Append one controlled Finding disposition and resume only the exact paused Run."""

        async with self._session.begin():
            reviewer = await self._current_reviewer(actor)
            task, state = await self._require_task_for_reviewer(
                reviewer=reviewer,
                task_id=task_id,
                expected_version=resolution.expected_task_version,
            )
            if task.assigned_to != reviewer.user_id:
                raise AuthorizationDenied("Only the assigned Compliance Reviewer can resolve this task")
            if DraftReviewTaskStatus(state.status) is not DraftReviewTaskStatus.ASSIGNED:
                raise DraftReviewConflictError("Review task must be assigned before it can be resolved")
            evaluation, draft, draft_state, finding = await self._validate_resolution_target(
                reviewer=reviewer, task=task
            )
            if await self._repository.disposition_for_finding(
                tenant_id=reviewer.tenant_id, finding_id=finding.finding_id
            ):
                raise DraftReviewConflictError("Finding already has a terminal disposition")
            disposition = ComplianceFindingDisposition(
                disposition_id=uuid4(),
                tenant_id=reviewer.tenant_id,
                finding_id=finding.finding_id,
                draft_version_id=draft.draft_version_id,
                evaluation_id=evaluation.evaluation_id,
                decision=_disposition_for(resolution.resolution).value,
                actor_id=reviewer.user_id,
                signed_reason_ciphertext=self._protected_reason(
                    tenant_id=reviewer.tenant_id, reason=resolution.reason
                ),
                supporting_material_ref=(
                    f"artifact:{resolution.support_artifact_id}"
                    if resolution.support_artifact_id is not None
                    else None
                ),
            )
            self._repository.add_disposition(disposition)
            if evaluation.run_id is None:
                raise DraftReviewConflictError("Compliance evaluation has no resumable Run")
            self._repository.add_resolution_result(
                tenant_id=reviewer.tenant_id,
                run_id=evaluation.run_id,
                task_id=task.task_id,
                disposition_id=disposition.disposition_id,
            )
            await self._move_task(
                task=task,
                state=state,
                target=DraftReviewTaskStatus.IN_REVIEW,
                actor_id=reviewer.user_id,
                reason_code="review_started",
                operation_id=client_request_id,
            )
            await self._move_task(
                task=task,
                state=state,
                target=DraftReviewTaskStatus.RESOLVED,
                actor_id=reviewer.user_id,
                reason_code=_resolution_reason_code(resolution.resolution),
                operation_id=client_request_id,
            )
            open_count = await self._repository.open_task_count_for_evaluation(
                tenant_id=reviewer.tenant_id, evaluation_id=evaluation.evaluation_id
            )
            if open_count == 0:
                if await self._repository.all_dispositions_accepted(
                    tenant_id=reviewer.tenant_id, evaluation_id=evaluation.evaluation_id
                ):
                    await self._mark_draft_passed(
                        reviewer=reviewer,
                        draft=draft,
                        state=draft_state,
                        evaluation_id=evaluation.evaluation_id,
                        operation_id=client_request_id,
                    )
                await self._resume_run(
                    reviewer=reviewer,
                    evaluation_id=evaluation.evaluation_id,
                )
            await self._audit.record(
                AuditEvent(
                    tenant_id=reviewer.tenant_id,
                    actor=reviewer,
                    action="draft_review.task_resolved",
                    object_type="draft_review_task",
                    object_id=str(task.task_id),
                    data_classification="case_metadata",
                    before_summary={"status": DraftReviewTaskStatus.ASSIGNED.value},
                    after_summary={"status": DraftReviewTaskStatus.RESOLVED.value},
                    metadata={
                        "case_id": str(task.case_id),
                        "evaluation_id": str(evaluation.evaluation_id),
                        "finding_id": str(finding.finding_id),
                        "resolution": resolution.resolution.value,
                        "support_artifact_id": str(resolution.support_artifact_id)
                        if resolution.support_artifact_id
                        else None,
                    },
                    request_id=str(client_request_id),
                )
            )
            await self._session.flush()
            return task.task_id

    # 1. 输入：调用方传入的 self、context、evaluation_id。
    # 2. 逻辑：加载持久化或外部数据，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[ComplianceEvaluation, DraftVersion, DraftVersionState, AgentRun]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _load_opening_scope(
        self, *, context: TrustedRunContext, evaluation_id: UUID
    ) -> tuple[ComplianceEvaluation, DraftVersion, DraftVersionState, AgentRun]:
        evaluation = await self._repository.lock_evaluation(
            tenant_id=context.tenant_id, evaluation_id=evaluation_id
        )
        if (
            evaluation is None
            or evaluation.run_id != context.run_id
            or evaluation.status != ComplianceStatus.REQUIRES_HUMAN_REVIEW.value
        ):
            raise DraftReviewError("Compliance evaluation is outside the trusted Run")
        draft = await self._repository.lock_draft(
            tenant_id=context.tenant_id, draft_version_id=evaluation.draft_version_id
        )
        if (
            draft is None
            or draft.case_id != context.case_id
            or draft.conversation_id != context.conversation_id
            or draft.turn_id != context.turn_id
            or draft.run_id != context.run_id
            or draft.content_hash != evaluation.draft_content_hash
        ):
            raise DraftReviewError("Compliance Draft is outside the trusted Run")
        state = await self._repository.lock_draft_state(
            tenant_id=context.tenant_id, draft_version_id=draft.draft_version_id
        )
        if (
            state is None
            or state.latest_compliance_evaluation_id != evaluation.evaluation_id
            or state.lifecycle_status != DraftLifecycleStatus.REQUIRES_HUMAN_REVIEW.value
        ):
            raise DraftReviewConflictError("Compliance evaluation is not the active Draft result")
        run = await self._repository.lock_run(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            conversation_id=context.conversation_id,
            turn_id=context.turn_id,
            run_id=context.run_id,
        )
        if run is None:
            raise DraftReviewError("Run is outside the trusted scope")
        return evaluation, draft, state, run

    # 1. 输入：调用方传入的 self、context、evaluation_id、evaluation_hash、draft_version_id、finding_id、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftReviewTaskRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _open_or_load_task(
        self,
        *,
        context: TrustedRunContext,
        evaluation_id: UUID,
        evaluation_hash: str,
        draft_version_id: UUID,
        finding_id: UUID,
        operation_id: UUID,
    ) -> DraftReviewTaskRef:
        existing = await self._repository.find_open_task(
            tenant_id=context.tenant_id,
            domain_target_type="compliance_finding",
            domain_target_id=finding_id,
            task_type=DraftReviewTaskType.REVIEWABLE_FINDING.value,
        )
        if existing is not None:
            task, state = existing
            if task.snapshot_hash != evaluation_hash or task.draft_version_id != draft_version_id:
                raise DraftReviewConflictError("Open review task has a stale target snapshot")
            return _task_ref(
                task=task,
                status=DraftReviewTaskStatus(state.status),
                state_version=state.state_version,
                evaluation_id=evaluation_id,
            )
        task = DraftReviewTask(
            task_id=uuid4(),
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            draft_version_id=draft_version_id,
            task_type=DraftReviewTaskType.REVIEWABLE_FINDING.value,
            domain_target_type="compliance_finding",
            domain_target_id=finding_id,
            assigned_to=None,
            snapshot_hash=evaluation_hash,
        )
        state = DraftReviewTaskState(
            task_id=task.task_id,
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            draft_version_id=draft_version_id,
            task_type=DraftReviewTaskType.REVIEWABLE_FINDING.value,
            domain_target_type="compliance_finding",
            domain_target_id=finding_id,
            status=DraftReviewTaskStatus.OPEN.value,
            state_version=1,
        )
        event = DraftReviewTaskEvent(
            tenant_id=context.tenant_id,
            task_id=task.task_id,
            event_type="task_opened",
            from_status=None,
            to_status=DraftReviewTaskStatus.OPEN.value,
            actor_id=None,
            reason_code="compliance_review_required",
            operation_id=operation_id,
        )
        self._repository.add_task(task=task, state=state, event=event)
        return _task_ref(
            task=task,
            status=DraftReviewTaskStatus.OPEN,
            state_version=1,
            evaluation_id=evaluation_id,
        )

    # 1. 输入：调用方传入的 self、run、state、context。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _interrupt_run(
        self, *, run: AgentRun, state: DraftVersionState, context: TrustedRunContext
    ) -> None:
        from apps.api.app.models.conversation import ConversationTurn
        turn = await self._repository.lock_turn(turn_id=run.turn_id)
        conversation = await self._repository.lock_conversation(conversation_id=run.conversation_id)
        if (
            not isinstance(turn, ConversationTurn)
            or conversation is None
            or turn.status != TurnStatus.RUNNING
            or conversation.active_turn_id != turn.turn_id
        ):
            raise DraftReviewConflictError("Run no longer owns the active Conversation Turn")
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
            event_key=f"run:{run.run_id}:status:{run.version}:human_review_required",
            event=RunEventInput(
                event_type=RunEventType.HUMAN_REVIEW_REQUIRED,
                payload={"code": "compliance_review"},
            ),
        )
        await self._audit.record(
            AuditEvent(
                tenant_id=context.tenant_id,
                actor=_compliance_agent_actor(context),
                action="draft_review.interrupt_opened",
                object_type="agent_run",
                object_id=str(run.run_id),
                data_classification="case_metadata",
                before_summary={"status": AgentRunStatus.RUNNING.value},
                after_summary={"status": AgentRunStatus.AWAITING_HUMAN.value},
                metadata={"draft_state_version": state.state_version},
            )
        )

    # 1. 输入：调用方传入的 self、actor。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 AuthorizedActor；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _current_reviewer(self, actor: AuthorizedActor) -> AuthorizedActor:
        require_human_actor(actor)
        if actor.user_id is None:
            raise AuthorizationDenied("A human reviewer identity is required")
        reviewer = await self._authorization.resolve_human_actor(
            user_id=actor.user_id,
            tenant_id=actor.tenant_id,
            correlation_id=actor.correlation_id,
        )
        if HumanRole.COMPLIANCE_REVIEWER not in reviewer.roles:
            raise AuthorizationDenied("A Compliance Reviewer is required")
        return reviewer

    # 1. 输入：调用方传入的 self、reviewer、task_id、expected_version。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftReviewTask, DraftReviewTaskState]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _require_task_for_reviewer(
        self, *, reviewer: AuthorizedActor, task_id: UUID, expected_version: int
    ) -> tuple[DraftReviewTask, DraftReviewTaskState]:
        record = await self._repository.lock_task(tenant_id=reviewer.tenant_id, task_id=task_id)
        if record is None:
            raise DraftReviewError("Review task is unavailable in this tenant")
        task, state = record
        if state.state_version != expected_version:
            raise DraftReviewConflictError("Review task state version is stale")
        await self._authorization.require(
            reviewer,
            Permission.COMPLIANCE_FINDING_RESOLVE,
            ResourceRef(ResourceType.CASE, task.case_id),
        )
        return task, state

    # 1. 输入：调用方传入的 self、reviewer、task。
    # 2. 逻辑：验证输入和业务约束，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[ComplianceEvaluation, DraftVersion, DraftVersionState, ComplianceFinding]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _validate_resolution_target(
        self, *, reviewer: AuthorizedActor, task: DraftReviewTask
    ) -> tuple[ComplianceEvaluation, DraftVersion, DraftVersionState, ComplianceFinding]:
        if (
            task.task_type != DraftReviewTaskType.REVIEWABLE_FINDING.value
            or task.domain_target_type != "compliance_finding"
        ):
            raise DraftReviewError("Review task is not a reviewable Compliance Finding")
        finding = await self._repository.lock_finding(
            tenant_id=reviewer.tenant_id, finding_id=task.domain_target_id
        )
        evaluation = await self._repository.lock_evaluation(
            tenant_id=reviewer.tenant_id, evaluation_id=finding.evaluation_id
        ) if finding else None
        draft = await self._repository.lock_draft(
            tenant_id=reviewer.tenant_id, draft_version_id=task.draft_version_id
        )
        state = await self._repository.lock_draft_state(
            tenant_id=reviewer.tenant_id, draft_version_id=task.draft_version_id
        )
        if (
            finding is None
            or evaluation is None
            or draft is None
            or state is None
            or finding.draft_version_id != draft.draft_version_id
            or evaluation.draft_version_id != draft.draft_version_id
            or evaluation.evaluation_hash != task.snapshot_hash
            or evaluation.draft_content_hash != draft.content_hash
            or state.latest_compliance_evaluation_id != evaluation.evaluation_id
            or state.lifecycle_status != DraftLifecycleStatus.REQUIRES_HUMAN_REVIEW.value
        ):
            raise DraftReviewConflictError("Review task target is stale")
        if (
            not finding.is_blocking
            or not finding.is_reviewable
            or finding.is_hard_block
            or finding.final_severity == FindingSeverity.CRITICAL.value
            or finding.finding_type in {"unsupported_claim", "policy_gap"}
        ):
            raise DraftReviewError("Finding is not eligible for human risk disposition")
        if draft.human_content_author_id == reviewer.user_id:
            raise AuthorizationDenied("A reviewer cannot dispose a Finding on their own human Draft")
        return evaluation, draft, state, finding

    # 1. 输入：调用方传入的 self、task、state、target、actor_id、reason_code、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _move_task(
        self,
        *,
        task: DraftReviewTask,
        state: DraftReviewTaskState,
        target: DraftReviewTaskStatus,
        actor_id: UUID | None,
        reason_code: str,
        operation_id: UUID,
    ) -> None:
        current = DraftReviewTaskStatus(state.status)
        transition_review_task(current=current, target=target, reason_code=reason_code)
        if not await self._repository.update_task_state_cas(
            tenant_id=task.tenant_id,
            task_id=task.task_id,
            expected_version=state.state_version,
            status=target,
        ):
            raise DraftReviewConflictError("Review task state CAS failed")
        await self._session.refresh(state)
        self._repository.add_event(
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

    # 1. 输入：调用方传入的 self、reviewer、draft、state、evaluation_id、operation_id。
    # 2. 逻辑：更新记录的处理标记或状态，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _mark_draft_passed(
        self,
        *,
        reviewer: AuthorizedActor,
        draft: DraftVersion,
        state: DraftVersionState,
        evaluation_id: UUID,
        operation_id: UUID,
    ) -> None:
        transition_draft(
            current=DraftLifecycleStatus(state.lifecycle_status),
            target=DraftLifecycleStatus.PASSED,
            reason_code="reviewable_risks_accepted",
        )
        if not await self._repository.update_draft_state_cas(
            tenant_id=reviewer.tenant_id,
            draft_version_id=draft.draft_version_id,
            expected_version=state.state_version,
            lifecycle_status=DraftLifecycleStatus.PASSED.value,
        ):
            raise DraftReviewConflictError("Draft state CAS failed")
        await self._session.refresh(state)
        self._repository.add_draft_event(
            DraftVersionEvent(
                tenant_id=reviewer.tenant_id,
                draft_version_id=draft.draft_version_id,
                from_status=DraftLifecycleStatus.REQUIRES_HUMAN_REVIEW.value,
                to_status=DraftLifecycleStatus.PASSED.value,
                reason_code="reviewable_risks_accepted",
                actor_type=reviewer.actor_type.value,
                actor_id=reviewer.user_id,
                operation_id=operation_id,
                safe_metadata={"evaluation_id": str(evaluation_id)},
            )
        )

    # 1. 输入：调用方传入的 self、reviewer、evaluation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _resume_run(self, *, reviewer: AuthorizedActor, evaluation_id: UUID) -> UUID:
        evaluation = await self._repository.lock_evaluation(
            tenant_id=reviewer.tenant_id, evaluation_id=evaluation_id
        )
        if evaluation is None or evaluation.run_id is None:
            raise DraftReviewConflictError("Compliance evaluation has no resumable Run")
        draft = await self._repository.lock_draft(
            tenant_id=reviewer.tenant_id, draft_version_id=evaluation.draft_version_id
        )
        if draft is None or draft.turn_id is None or draft.run_id != evaluation.run_id:
            raise DraftReviewConflictError("Compliance evaluation Draft cannot resume its Run")
        run = await self._repository.lock_run(
            tenant_id=reviewer.tenant_id,
            case_id=draft.case_id,
            conversation_id=draft.conversation_id,
            turn_id=draft.turn_id,
            run_id=evaluation.run_id,
        )
        if run is None or run.status != AgentRunStatus.AWAITING_HUMAN:
            raise DraftReviewConflictError("Run is not awaiting this human review")
        turn = await self._repository.lock_turn(turn_id=run.turn_id)
        conversation = await self._repository.lock_conversation(conversation_id=run.conversation_id)
        if (
            turn is None
            or conversation is None
            or turn.status != TurnStatus.RUNNING
            or conversation.active_turn_id != turn.turn_id
        ):
            raise DraftReviewConflictError("Run no longer owns the active Conversation Turn")
        require_run_transition(
            current=AgentRunStatus.AWAITING_HUMAN,
            target=AgentRunStatus.QUEUED,
            reason=TransitionReason.HUMAN_REVIEW_RESOLVED,
        )
        run.status = AgentRunStatus.QUEUED
        run.version += 1
        self._repository.add_outbox(
            OutboxEvent(
                tenant_id=reviewer.tenant_id,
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
        return run.run_id

    # 1. 输入：调用方传入的 context、operation_id。
    # 2. 逻辑：验证输入和业务约束，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_compliance_context(*, context: TrustedRunContext, operation_id: UUID) -> None:
        if (
            context.agent is not AgentName.COMPLIANCE
            or context.node_id is not AgentNodeId.COMPLIANCE
            or context.operation_id != operation_id
        ):
            raise DraftReviewError("Only the trusted Compliance node can open human review")

    # 1. 输入：调用方传入的 self、tenant_id、reason。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewService 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _protected_reason(self, *, tenant_id: UUID, reason: str) -> str:
        if not reason.strip():
            raise DraftReviewError("A signed review reason is required")
        protected = self._reason_protector.protect(tenant_id=tenant_id, plaintext=reason)
        if not protected.strip():
            raise ReviewReasonProtectionUnavailable("review reason protection returned an empty value")
        return protected


# 1. 输入：调用方传入的 task、status、state_version、evaluation_id。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftReviewTaskRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _task_ref(
    *, task: DraftReviewTask, status: DraftReviewTaskStatus, state_version: int, evaluation_id: UUID
) -> DraftReviewTaskRef:
    return DraftReviewTaskRef(
        task_id=task.task_id,
        draft_version_id=task.draft_version_id,
        evaluation_id=evaluation_id,
        finding_id=task.domain_target_id,
        task_type=DraftReviewTaskType(task.task_type),
        status=status,
        state_version=state_version,
    )


# 1. 输入：调用方传入的 task。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 RuntimeInterruptRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _interrupt_ref(task: DraftReviewTaskRef) -> RuntimeInterruptRef:
    return RuntimeInterruptRef(
        interrupt_id=task.task_id,
        interrupt_type=RuntimeInterruptType.HUMAN_REVIEW,
        domain_task_type=RuntimeInterruptTaskType.REVIEW_TASK,
        domain_task_id=task.task_id,
        version=task.state_version,
    )


# 1. 输入：调用方传入的 resolution。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 FindingDisposition；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _disposition_for(resolution: DraftReviewResolution) -> FindingDisposition:
    if resolution is DraftReviewResolution.ACCEPT_REVIEWABLE_RISK:
        return FindingDisposition.ACCEPTED_REVIEWABLE_RISK
    return FindingDisposition.REJECTED


# 1. 输入：调用方传入的 resolution。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _resolution_reason_code(resolution: DraftReviewResolution) -> str:
    return {
        DraftReviewResolution.ACCEPT_REVIEWABLE_RISK: "reviewable_risk_accepted",
        DraftReviewResolution.REQUEST_REVISION: "revision_requested",
        DraftReviewResolution.REJECT_DRAFT: "draft_rejected",
        DraftReviewResolution.PROVIDE_DOMAIN_INPUT: "domain_input_provided",
    }[resolution]


# 1. 输入：调用方传入的 context。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AuthorizedActor；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _compliance_agent_actor(context: TrustedRunContext) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid5(NAMESPACE_URL, f"aus-finops:compliance-agent:{context.tenant_id}"),
        actor_type=ActorType.AGENT,
        user_id=None,
        tenant_id=context.tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id=f"run:{context.run_id}",
    )
