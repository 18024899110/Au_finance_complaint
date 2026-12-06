"""Safe, scoped projections for immutable Draft review work."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.draft_review import DraftReviewTask, DraftReviewTaskState
from apps.api.app.repositories.draft_review_repository import DraftReviewRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.draft_reviews import ReviewTaskView
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import AuthorizedActor, ResourceType
from packages.schemas.compliance import DraftReviewTaskStatus, DraftReviewTaskType


class DraftReviewTaskUnavailable(LookupError):
    """A review task is outside the caller's tenant or Case scope."""


class DraftReviewQueryService:
    """Keep router code out of review repositories and preserve Case authorization."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewQueryService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._repository = DraftReviewRepository(session)
        self._authorization = AuthorizationService(SecurityRepository(session))

    # 1. 输入：调用方传入的 self、actor、task_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 DraftReviewQueryService 所属的业务约束。
    # 3. 输出：返回签名约定的 ReviewTaskView；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get(self, *, actor: AuthorizedActor, task_id: UUID) -> ReviewTaskView:
        record = await self._repository.task_for_tenant(tenant_id=actor.tenant_id, task_id=task_id)
        if record is None:
            raise DraftReviewTaskUnavailable("Review task is unavailable in this tenant")
        return await self._authorized_projection(actor=actor, record=record)

    # 1. 输入：调用方传入的 self、actor。
    # 2. 逻辑：按范围列出目标记录，并遵守 DraftReviewQueryService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[ReviewTaskView, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list(self, *, actor: AuthorizedActor) -> tuple[ReviewTaskView, ...]:
        records = await self._repository.tasks_for_tenant(tenant_id=actor.tenant_id)
        projected: list[ReviewTaskView] = []
        for record in records:
            try:
                projected.append(await self._authorized_projection(actor=actor, record=record))
            except AuthorizationDenied:
                continue
        return tuple(projected)

    # 1. 输入：调用方传入的 self、actor、record。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftReviewQueryService 所属的业务约束。
    # 3. 输出：返回签名约定的 ReviewTaskView；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _authorized_projection(
        self,
        *,
        actor: AuthorizedActor,
        record: tuple[DraftReviewTask, DraftReviewTaskState],
    ) -> ReviewTaskView:
        task, state = record
        await self._authorization.require(
            actor, Permission.REVIEW_READ, ResourceRef(ResourceType.CASE, task.case_id)
        )
        return ReviewTaskView(
            task_id=task.task_id,
            case_id=task.case_id,
            draft_version_id=task.draft_version_id,
            task_type=DraftReviewTaskType(task.task_type),
            status=DraftReviewTaskStatus(state.status),
            state_version=state.state_version,
            assigned_to=task.assigned_to,
            created_at=task.created_at,
            updated_at=state.updated_at,
        )
