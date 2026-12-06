"""Tenant-scoped persistence for immutable, exact-version Draft approval."""

from __future__ import annotations

from typing import Any, cast
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.compliance import (
    ComplianceEvaluation,
    ComplianceFinding,
    ComplianceFindingDisposition,
)
from apps.api.app.models.conversation import (
    AgentRun,
    Conversation,
    ConversationTurn,
    OutboxEvent,
    RunOperation,
)
from apps.api.app.models.draft import DraftVersion, DraftVersionEvent, DraftVersionState
from apps.api.app.models.draft_review import (
    DraftApprovalDecision,
    DraftApprovalSubmission,
    DraftReviewTask,
    DraftReviewTaskEvent,
    DraftReviewTaskState,
)
from apps.api.app.models.security import ReviewerAvailabilityState


class DraftApprovalRepository:
    """Keep approval reads tenant-scoped and projections guarded by compare-and-swap."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、submission_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftApprovalSubmission | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_submission(
        self, *, tenant_id: UUID, submission_id: UUID
    ) -> DraftApprovalSubmission | None:
        return cast(
            DraftApprovalSubmission | None,
            await self._session.scalar(
                select(DraftApprovalSubmission)
                .where(
                    DraftApprovalSubmission.tenant_id == tenant_id,
                    DraftApprovalSubmission.submission_id == submission_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_draft(self, *, tenant_id: UUID, draft_version_id: UUID) -> DraftVersion | None:
        return cast(
            DraftVersion | None,
            await self._session.scalar(
                select(DraftVersion)
                .where(
                    DraftVersion.tenant_id == tenant_id,
                    DraftVersion.draft_version_id == draft_version_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersionState | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_draft_state(
        self, *, tenant_id: UUID, draft_version_id: UUID
    ) -> DraftVersionState | None:
        return cast(
            DraftVersionState | None,
            await self._session.scalar(
                select(DraftVersionState)
                .where(
                    DraftVersionState.tenant_id == tenant_id,
                    DraftVersionState.draft_version_id == draft_version_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、evaluation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ComplianceEvaluation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_evaluation(
        self, *, tenant_id: UUID, evaluation_id: UUID
    ) -> ComplianceEvaluation | None:
        return cast(
            ComplianceEvaluation | None,
            await self._session.scalar(
                select(ComplianceEvaluation)
                .where(
                    ComplianceEvaluation.tenant_id == tenant_id,
                    ComplianceEvaluation.evaluation_id == evaluation_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、evaluation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def blocking_findings(self, *, tenant_id: UUID, evaluation_id: UUID) -> int:
        accepted = select(ComplianceFindingDisposition.finding_id).where(
            ComplianceFindingDisposition.tenant_id == tenant_id,
            ComplianceFindingDisposition.decision == "accepted_reviewable_risk",
        )
        count = await self._session.scalar(
            select(func.count()).select_from(ComplianceFinding).where(
                ComplianceFinding.tenant_id == tenant_id,
                ComplianceFinding.evaluation_id == evaluation_id,
                ComplianceFinding.is_blocking.is_(True),
                ComplianceFinding.finding_id.not_in(accepted),
            )
        )
        return int(count or 0)

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id、content_hash、compliance_evaluation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftApprovalSubmission | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def existing_submission(
        self,
        *,
        tenant_id: UUID,
        draft_version_id: UUID,
        content_hash: str,
        compliance_evaluation_id: UUID,
    ) -> DraftApprovalSubmission | None:
        return cast(
            DraftApprovalSubmission | None,
            await self._session.scalar(
                select(DraftApprovalSubmission)
                .where(
                    DraftApprovalSubmission.tenant_id == tenant_id,
                    DraftApprovalSubmission.draft_version_id == draft_version_id,
                    DraftApprovalSubmission.content_hash == content_hash,
                    DraftApprovalSubmission.compliance_evaluation_id == compliance_evaluation_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、submission_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftReviewTask, DraftReviewTaskState] | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_final_approval_task(
        self, *, tenant_id: UUID, submission_id: UUID
    ) -> tuple[DraftReviewTask, DraftReviewTaskState] | None:
        row = await self._session.execute(
            select(DraftReviewTask, DraftReviewTaskState)
            .join(
                DraftReviewTaskState,
                (DraftReviewTaskState.tenant_id == DraftReviewTask.tenant_id)
                & (DraftReviewTaskState.task_id == DraftReviewTask.task_id),
            )
            .where(
                DraftReviewTask.tenant_id == tenant_id,
                DraftReviewTask.task_type == "final_approval",
                DraftReviewTask.domain_target_type == "draft_approval_submission",
                DraftReviewTask.domain_target_id == submission_id,
            )
            .with_for_update()
        )
        return cast(tuple[DraftReviewTask, DraftReviewTaskState] | None, row.one_or_none())

    # 1. 输入：调用方传入的 self、tenant_id、submission_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftApprovalDecision | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def decision_for_submission(
        self, *, tenant_id: UUID, submission_id: UUID
    ) -> DraftApprovalDecision | None:
        return cast(
            DraftApprovalDecision | None,
            await self._session.scalar(
                select(DraftApprovalDecision)
                .where(
                    DraftApprovalDecision.tenant_id == tenant_id,
                    DraftApprovalDecision.submission_id == submission_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、membership_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def reviewer_is_available(self, *, tenant_id: UUID, membership_id: UUID) -> bool:
        return bool(
            await self._session.scalar(
                select(ReviewerAvailabilityState.membership_id).where(
                    ReviewerAvailabilityState.tenant_id == tenant_id,
                    ReviewerAvailabilityState.membership_id == membership_id,
                    ReviewerAvailabilityState.available_for_assignment.is_(True),
                )
            )
        )

    # 1. 输入：调用方传入的 self、tenant_id、case_id、conversation_id、turn_id、run_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentRun | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_run(
        self, *, tenant_id: UUID, case_id: UUID, conversation_id: UUID, turn_id: UUID, run_id: UUID
    ) -> AgentRun | None:
        return cast(
            AgentRun | None,
            await self._session.scalar(
                select(AgentRun)
                .where(
                    AgentRun.tenant_id == tenant_id,
                    AgentRun.case_id == case_id,
                    AgentRun.conversation_id == conversation_id,
                    AgentRun.turn_id == turn_id,
                    AgentRun.run_id == run_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、turn_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ConversationTurn | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_turn(self, *, turn_id: UUID) -> ConversationTurn | None:
        return cast(
            ConversationTurn | None,
            await self._session.scalar(
                select(ConversationTurn).where(ConversationTurn.turn_id == turn_id).with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、conversation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 Conversation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_conversation(self, *, conversation_id: UUID) -> Conversation | None:
        return cast(
            Conversation | None,
            await self._session.scalar(
                select(Conversation)
                .where(Conversation.conversation_id == conversation_id)
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id、expected_version、lifecycle_status。
    # 2. 逻辑：更新受版本或权限保护的数据，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def update_draft_state_cas(
        self,
        *,
        tenant_id: UUID,
        draft_version_id: UUID,
        expected_version: int,
        lifecycle_status: str,
    ) -> bool:
        result = cast(
            CursorResult[Any],
            await self._session.execute(
                update(DraftVersionState)
                .where(
                    DraftVersionState.tenant_id == tenant_id,
                    DraftVersionState.draft_version_id == draft_version_id,
                    DraftVersionState.state_version == expected_version,
                )
                .values(lifecycle_status=lifecycle_status, state_version=expected_version + 1)
                .execution_options(synchronize_session=False)
            ),
        )
        return result.rowcount == 1

    # 1. 输入：调用方传入的 self、tenant_id、task_id、expected_version、status。
    # 2. 逻辑：更新受版本或权限保护的数据，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def update_task_state_cas(
        self, *, tenant_id: UUID, task_id: UUID, expected_version: int, status: str
    ) -> bool:
        result = cast(
            CursorResult[Any],
            await self._session.execute(
                update(DraftReviewTaskState)
                .where(
                    DraftReviewTaskState.tenant_id == tenant_id,
                    DraftReviewTaskState.task_id == task_id,
                    DraftReviewTaskState.state_version == expected_version,
                )
                .values(status=status, state_version=expected_version + 1)
                .execution_options(synchronize_session=False)
            ),
        )
        return result.rowcount == 1

    # 1. 输入：调用方传入的 self、submission。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_submission(self, submission: DraftApprovalSubmission) -> None:
        self._session.add(submission)

    # 1. 输入：调用方传入的 self、decision。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_decision(self, decision: DraftApprovalDecision) -> None:
        self._session.add(decision)

    # 1. 输入：调用方传入的 self、task、state、event。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_task(self, task: DraftReviewTask, state: DraftReviewTaskState, event: DraftReviewTaskEvent) -> None:
        self._session.add_all((task, state, event))

    # 1. 输入：调用方传入的 self、event。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_task_event(self, event: DraftReviewTaskEvent) -> None:
        self._session.add(event)

    # 1. 输入：调用方传入的 self、event。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_draft_event(self, event: DraftVersionEvent) -> None:
        self._session.add(event)

    # 1. 输入：调用方传入的 self、operation。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_run_operation(self, operation: RunOperation) -> None:
        self._session.add(operation)

    # 1. 输入：调用方传入的 self、event。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftApprovalRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_outbox(self, event: OutboxEvent) -> None:
        self._session.add(event)
