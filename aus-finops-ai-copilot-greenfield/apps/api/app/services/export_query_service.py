"""Scoped, safe projections for durable export jobs."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.repositories.export_repository import ExportRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.exports import ExportJobView
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import AuthorizedActor, ResourceType
from packages.schemas.drafts import ExportFormat, ExportJobStatus


class ExportJobUnavailable(LookupError):
    """An export job is outside the caller's tenant or Case scope."""


class ExportQueryService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportQueryService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._repository = ExportRepository(session)
        self._authorization = AuthorizationService(SecurityRepository(session))

    # 1. 输入：调用方传入的 self、actor、export_job_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 ExportQueryService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportJobView；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get(self, *, actor: AuthorizedActor, export_job_id: UUID) -> ExportJobView:
        job = await self._repository.job_for_scope(
            tenant_id=actor.tenant_id, export_job_id=export_job_id
        )
        if job is None:
            raise ExportJobUnavailable("Export job is unavailable in this tenant")
        await self._authorization.require(
            actor, Permission.EXPORT_READ, ResourceRef(ResourceType.CASE, job.case_id)
        )
        return ExportJobView(
            export_job_id=job.export_job_id,
            draft_version_id=job.draft_version_id,
            status=ExportJobStatus(job.status),
            format=ExportFormat(job.format),
            attempt_no=job.attempt_no,
            error_code=job.error_code,
            version=job.version,
            created_at=job.created_at,
            updated_at=job.updated_at,
        )
