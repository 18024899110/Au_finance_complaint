"""Tenant-scoped persistence primitives for immutable Draft review work."""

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
    RunOperationStatus,
)
from apps.api.app.models.draft import DraftVersion, DraftVersionEvent, DraftVersionState
from apps.api.app.models.draft_review import (
    DraftReviewTask,
    DraftReviewTaskEvent,
    DraftReviewTaskState,
)
from apps.api.app.models.security import ReviewerAvailabilityState
from packages.schemas.compliance import DraftReviewTaskStatus

OPEN_REVIEW_TASK_STATUSES = (
    DraftReviewTaskStatus.OPEN.value,
    DraftReviewTaskStatus.ASSIGNED.value,
    DraftReviewTaskStatus.IN_REVIEW.value,
)


class DraftReviewRepository:
    """Keep every review read tenant-scoped and every projection update CAS-bound."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、task_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftReviewTask, DraftReviewTaskState] | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def task_for_tenant(
        self, *, tenant_id: UUID, task_id: UUID
    ) -> tuple[DraftReviewTask, DraftReviewTaskState] | None:
        row = await self._session.execute(
            select(DraftReviewTask, DraftReviewTaskState).where(
                DraftReviewTask.tenant_id == tenant_id,
                DraftReviewTask.task_id == task_id,
                DraftReviewTaskState.tenant_id == tenant_id,
                DraftReviewTaskState.task_id == task_id,
            )
        )
        return row.tuples().one_or_none()

    # 1. 输入：调用方传入的 self、tenant_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[tuple[DraftReviewTask, DraftReviewTaskState], ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def tasks_for_tenant(
        self, *, tenant_id: UUID
    ) -> tuple[tuple[DraftReviewTask, DraftReviewTaskState], ...]:
        rows = await self._session.execute(
            select(DraftReviewTask, DraftReviewTaskState)
            .where(
                DraftReviewTask.tenant_id == tenant_id,
                DraftReviewTaskState.tenant_id == tenant_id,
                DraftReviewTaskState.task_id == DraftReviewTask.task_id,
            )
            .order_by(DraftReviewTaskState.updated_at.desc(), DraftReviewTask.task_id)
        )
        return tuple(rows.tuples().all())

    # 1. 输入：调用方传入的 self、tenant_id、case_id、conversation_id、turn_id、run_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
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
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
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
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 Conversation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_conversation(self, *, conversation_id: UUID) -> Conversation | None:
        return cast(
            Conversation | None,
            await self._session.scalar(
                select(Conversation).where(Conversation.conversation_id == conversation_id).with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、evaluation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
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

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_draft(
        self, *, tenant_id: UUID, draft_version_id: UUID
    ) -> DraftVersion | None:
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
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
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
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[ComplianceFinding, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def reviewable_findings(
        self, *, tenant_id: UUID, evaluation_id: UUID
    ) -> tuple[ComplianceFinding, ...]:
        rows = await self._session.scalars(
            select(ComplianceFinding)
            .where(
                ComplianceFinding.tenant_id == tenant_id,
                ComplianceFinding.evaluation_id == evaluation_id,
                ComplianceFinding.is_blocking.is_(True),
                ComplianceFinding.is_reviewable.is_(True),
                ComplianceFinding.is_hard_block.is_(False),
                ComplianceFinding.final_severity != "critical",
                ComplianceFinding.finding_type.not_in(("unsupported_claim", "policy_gap")),
            )
            .order_by(ComplianceFinding.finding_id)
            .with_for_update()
        )
        return tuple(rows.all())

    # 1. 输入：调用方传入的 self、tenant_id、finding_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ComplianceFinding | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_finding(
        self, *, tenant_id: UUID, finding_id: UUID
    ) -> ComplianceFinding | None:
        return cast(
            ComplianceFinding | None,
            await self._session.scalar(
                select(ComplianceFinding)
                .where(
                    ComplianceFinding.tenant_id == tenant_id,
                    ComplianceFinding.finding_id == finding_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、domain_target_type、domain_target_id、task_type。
    # 2. 逻辑：按条件查询目标记录，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftReviewTask, DraftReviewTaskState] | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def find_open_task(
        self, *, tenant_id: UUID, domain_target_type: str, domain_target_id: UUID, task_type: str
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
                DraftReviewTask.domain_target_type == domain_target_type,
                DraftReviewTask.domain_target_id == domain_target_id,
                DraftReviewTask.task_type == task_type,
                DraftReviewTaskState.status.in_(OPEN_REVIEW_TASK_STATUSES),
            )
            .with_for_update()
        )
        result = row.one_or_none()
        return cast(tuple[DraftReviewTask, DraftReviewTaskState] | None, result)

    # 1. 输入：调用方传入的 self、tenant_id、task_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftReviewTask, DraftReviewTaskState] | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_task(
        self, *, tenant_id: UUID, task_id: UUID
    ) -> tuple[DraftReviewTask, DraftReviewTaskState] | None:
        row = await self._session.execute(
            select(DraftReviewTask, DraftReviewTaskState)
            .join(
                DraftReviewTaskState,
                (DraftReviewTaskState.tenant_id == DraftReviewTask.tenant_id)
                & (DraftReviewTaskState.task_id == DraftReviewTask.task_id),
            )
            .where(DraftReviewTask.tenant_id == tenant_id, DraftReviewTask.task_id == task_id)
            .with_for_update()
        )
        result = row.one_or_none()
        return cast(tuple[DraftReviewTask, DraftReviewTaskState] | None, result)

    # 1. 输入：调用方传入的 self、tenant_id、evaluation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def open_task_count_for_evaluation(self, *, tenant_id: UUID, evaluation_id: UUID) -> int:
        count = await self._session.scalar(
            select(func.count())
            .select_from(DraftReviewTaskState)
            .join(
                DraftReviewTask,
                (DraftReviewTask.tenant_id == DraftReviewTaskState.tenant_id)
                & (DraftReviewTask.task_id == DraftReviewTaskState.task_id),
            )
            .join(
                ComplianceFinding,
                (ComplianceFinding.tenant_id == DraftReviewTask.tenant_id)
                & (ComplianceFinding.finding_id == DraftReviewTask.domain_target_id),
            )
            .where(
                DraftReviewTaskState.tenant_id == tenant_id,
                DraftReviewTask.task_type == "reviewable_finding",
                ComplianceFinding.evaluation_id == evaluation_id,
                DraftReviewTaskState.status.in_(OPEN_REVIEW_TASK_STATUSES),
            )
        )
        return int(count or 0)

    # 1. 输入：调用方传入的 self、tenant_id、evaluation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def all_dispositions_accepted(
        self, *, tenant_id: UUID, evaluation_id: UUID
    ) -> bool:
        unresolved = await self._session.scalar(
            select(func.count())
            .select_from(DraftReviewTask)
            .join(
                ComplianceFinding,
                (ComplianceFinding.tenant_id == DraftReviewTask.tenant_id)
                & (ComplianceFinding.finding_id == DraftReviewTask.domain_target_id),
            )
            .outerjoin(
                ComplianceFindingDisposition,
                (ComplianceFindingDisposition.tenant_id == DraftReviewTask.tenant_id)
                & (ComplianceFindingDisposition.finding_id == DraftReviewTask.domain_target_id),
            )
            .where(
                DraftReviewTask.tenant_id == tenant_id,
                DraftReviewTask.task_type == "reviewable_finding",
                ComplianceFinding.evaluation_id == evaluation_id,
                (ComplianceFindingDisposition.disposition_id.is_(None))
                | (ComplianceFindingDisposition.decision != "accepted_reviewable_risk"),
            )
        )
        return int(unresolved or 0) == 0

    # 1. 输入：调用方传入的 self、tenant_id、finding_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ComplianceFindingDisposition | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def disposition_for_finding(
        self, *, tenant_id: UUID, finding_id: UUID
    ) -> ComplianceFindingDisposition | None:
        return cast(
            ComplianceFindingDisposition | None,
            await self._session.scalar(
                select(ComplianceFindingDisposition)
                .where(
                    ComplianceFindingDisposition.tenant_id == tenant_id,
                    ComplianceFindingDisposition.finding_id == finding_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、finding_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def evaluation_id_for_finding(self, *, tenant_id: UUID, finding_id: UUID) -> UUID | None:
        return cast(
            UUID | None,
            await self._session.scalar(
                select(ComplianceFinding.evaluation_id).where(
                    ComplianceFinding.tenant_id == tenant_id,
                    ComplianceFinding.finding_id == finding_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、membership_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewRepository 所属的业务约束。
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

    # 1. 输入：调用方传入的 self、tenant_id、task_id、expected_version、status。
    # 2. 逻辑：更新受版本或权限保护的数据，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def update_task_state_cas(
        self,
        *,
        tenant_id: UUID,
        task_id: UUID,
        expected_version: int,
        status: DraftReviewTaskStatus,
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
                .values(status=status.value, state_version=expected_version + 1)
                .execution_options(synchronize_session=False)
            ),
        )
        return result.rowcount == 1

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id、expected_version、lifecycle_status。
    # 2. 逻辑：更新受版本或权限保护的数据，并遵守 DraftReviewRepository 所属的业务约束。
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

    # 1. 输入：调用方传入的 self、task、state、event。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_task(
        self, *, task: DraftReviewTask, state: DraftReviewTaskState, event: DraftReviewTaskEvent
    ) -> None:
        self._session.add_all((task, state, event))

    # 1. 输入：调用方传入的 self、event。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_event(self, event: DraftReviewTaskEvent) -> None:
        self._session.add(event)

    # 1. 输入：调用方传入的 self、disposition。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_disposition(self, disposition: ComplianceFindingDisposition) -> None:
        self._session.add(disposition)

    # 1. 输入：调用方传入的 self、event。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_draft_event(self, event: DraftVersionEvent) -> None:
        self._session.add(event)

    # 1. 输入：调用方传入的 self、event。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_outbox(self, event: OutboxEvent) -> None:
        self._session.add(event)

    # 1. 输入：调用方传入的 self、tenant_id、run_id、task_id、disposition_id。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftReviewRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_resolution_result(
        self, *, tenant_id: UUID, run_id: UUID, task_id: UUID, disposition_id: UUID
    ) -> None:
        self._session.add(
            RunOperation(
                tenant_id=tenant_id,
                run_id=run_id,
                node_id="await_human",
                operation_key=f"review_resolution:{task_id}",
                status=RunOperationStatus.COMPLETED,
                result_type="compliance_finding_disposition",
                result_id=disposition_id,
                result_version=1,
            )
        )
