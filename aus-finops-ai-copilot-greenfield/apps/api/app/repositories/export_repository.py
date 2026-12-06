"""Tenant-scoped persistence for durable export jobs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import exists, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.compliance import ComplianceEvaluation, ComplianceFinding
from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.draft import DraftVersion, DraftVersionState
from apps.api.app.models.draft_review import DraftApprovalDecision, DraftApprovalInvalidation
from apps.api.app.models.evidence import DraftCitation
from apps.api.app.models.export import (
    ExportArtifact,
    ExportAttempt,
    ExportDownloadGrant,
    ExportDownloadReceipt,
    ExportJob,
)
from packages.schemas.drafts import ExportJobStatus


class ExportRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def draft_for_scope(self, *, tenant_id: UUID, draft_version_id: UUID) -> DraftVersion | None:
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
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersionState | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def state_for_draft(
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

    # 1. 输入：调用方传入的 self、tenant_id、decision_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftApprovalDecision | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def decision(
        self, *, tenant_id: UUID, decision_id: UUID
    ) -> DraftApprovalDecision | None:
        return cast(
            DraftApprovalDecision | None,
            await self._session.scalar(
                select(DraftApprovalDecision)
                .where(
                    DraftApprovalDecision.tenant_id == tenant_id,
                    DraftApprovalDecision.decision_id == decision_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id、content_hash。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftApprovalDecision | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def current_approval(
        self, *, tenant_id: UUID, draft_version_id: UUID, content_hash: str
    ) -> DraftApprovalDecision | None:
        return cast(
            DraftApprovalDecision | None,
            await self._session.scalar(
                select(DraftApprovalDecision)
                .where(
                    DraftApprovalDecision.tenant_id == tenant_id,
                    DraftApprovalDecision.draft_version_id == draft_version_id,
                    DraftApprovalDecision.content_hash == content_hash,
                    DraftApprovalDecision.decision == "approve",
                    ~exists(
                        select(DraftApprovalInvalidation.invalidation_id).where(
                            DraftApprovalInvalidation.tenant_id == tenant_id,
                            DraftApprovalInvalidation.decision_id
                            == DraftApprovalDecision.decision_id,
                        )
                    ),
                )
                .order_by(DraftApprovalDecision.created_at.desc())
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、decision_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def decision_is_invalidated(self, *, tenant_id: UUID, decision_id: UUID) -> bool:
        return bool(
            await self._session.scalar(
                select(DraftApprovalInvalidation.invalidation_id).where(
                    DraftApprovalInvalidation.tenant_id == tenant_id,
                    DraftApprovalInvalidation.decision_id == decision_id,
                )
            )
        )

    # 1. 输入：调用方传入的 self、tenant_id、evaluation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ComplianceEvaluation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def evaluation(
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
    # 2. 逻辑：判断目标状态或关系是否存在，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def has_blocking_finding(self, *, tenant_id: UUID, evaluation_id: UUID) -> bool:
        return bool(
            await self._session.scalar(
                select(ComplianceFinding.finding_id).where(
                    ComplianceFinding.tenant_id == tenant_id,
                    ComplianceFinding.evaluation_id == evaluation_id,
                    ComplianceFinding.is_blocking.is_(True),
                )
            )
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def citations_complete(
        self, *, tenant_id: UUID, draft_version_id: UUID
    ) -> bool:
        sections = await self._session.scalars(
            select(DraftCitation.section_id)
            .where(
                DraftCitation.tenant_id == tenant_id,
                DraftCitation.draft_version_id == draft_version_id,
            )
            .distinct()
        )
        cited_sections = frozenset(sections.all())
        required = await self._session.scalars(
            select(DraftVersion.draft_version_id).where(
                DraftVersion.tenant_id == tenant_id,
                DraftVersion.draft_version_id == draft_version_id,
            )
        )
        if required.first() is None:
            return False
        from apps.api.app.models.draft import DraftSection

        section_rows = await self._session.scalars(
            select(DraftSection.section_id).where(
                DraftSection.tenant_id == tenant_id,
                DraftSection.draft_version_id == draft_version_id,
            )
        )
        required_sections = frozenset(section_rows.all())
        return bool(required_sections) and required_sections.issubset(cited_sections)

    # 1. 输入：调用方传入的 self、idempotency_key。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def job_by_idempotency_key(
        self, *, idempotency_key: str
    ) -> ExportJob | None:
        return cast(
            ExportJob | None,
            await self._session.scalar(
                select(ExportJob).where(ExportJob.idempotency_key == idempotency_key)
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、export_job_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def job_for_scope(self, *, tenant_id: UUID, export_job_id: UUID) -> ExportJob | None:
        return cast(
            ExportJob | None,
            await self._session.scalar(
                select(ExportJob).where(
                    ExportJob.tenant_id == tenant_id,
                    ExportJob.export_job_id == export_job_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、artifact_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportArtifact | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def artifact_for_scope(
        self, *, tenant_id: UUID, artifact_id: UUID
    ) -> ExportArtifact | None:
        return cast(
            ExportArtifact | None,
            await self._session.scalar(
                select(ExportArtifact)
                .where(
                    ExportArtifact.tenant_id == tenant_id,
                    ExportArtifact.artifact_id == artifact_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportArtifact | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def artifact_for_draft(
        self, *, tenant_id: UUID, draft_version_id: UUID
    ) -> ExportArtifact | None:
        return cast(
            ExportArtifact | None,
            await self._session.scalar(
                select(ExportArtifact)
                .where(
                    ExportArtifact.tenant_id == tenant_id,
                    ExportArtifact.draft_version_id == draft_version_id,
                )
                .order_by(ExportArtifact.created_at.desc())
            ),
        )

    # 1. 输入：调用方传入的 self、token_hash。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportDownloadGrant | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def grant_by_token_hash(self, *, token_hash: str) -> ExportDownloadGrant | None:
        return cast(
            ExportDownloadGrant | None,
            await self._session.scalar(
                select(ExportDownloadGrant)
                .where(ExportDownloadGrant.token_hash == token_hash)
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、grant。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_download_grant(self, grant: ExportDownloadGrant) -> None:
        self._session.add(grant)

    # 1. 输入：调用方传入的 self、receipt。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_download_receipt(self, receipt: ExportDownloadReceipt) -> None:
        self._session.add(receipt)

    # 1. 输入：调用方传入的 self、tenant_id、export_job_id、worker_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def claim(
        self,
        *,
        tenant_id: UUID,
        export_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> ExportJob | None:
        result = await self._session.execute(
            update(ExportJob)
            .where(
                ExportJob.tenant_id == tenant_id,
                ExportJob.export_job_id == export_job_id,
                ExportJob.status.in_(
                    (ExportJobStatus.PENDING.value, ExportJobStatus.RETRY_PENDING.value)
                ),
                ExportJob.available_at <= now,
            )
            .values(
                status=ExportJobStatus.PROCESSING.value,
                lease_owner=worker_id,
                lease_token=lease_token,
                lease_expires_at=lease_until,
                heartbeat_at=now,
                attempt_no=ExportJob.attempt_no + 1,
                version=ExportJob.version + 1,
            )
            .execution_options(synchronize_session=False, populate_existing=True)
            .returning(ExportJob)
        )
        job = result.scalar_one_or_none()
        if job is not None:
            self._session.add(
                ExportAttempt(
                    tenant_id=job.tenant_id,
                    export_job_id=job.export_job_id,
                    attempt_no=job.attempt_no,
                    worker_id=worker_id,
                    renderer_version="not_started",
                    renderer_config_hash="0" * 64,
                    outcome="claimed",
                )
            )
            await self._session.flush()
        return job

    # 1. 输入：调用方传入的 self、tenant_id、export_job_id、worker_id、lease_token、expected_version、now、lease_until。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def heartbeat(
        self,
        *,
        tenant_id: UUID,
        export_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
        lease_until: datetime,
    ) -> ExportJob | None:
        result = await self._session.execute(
            update(ExportJob)
            .where(
                ExportJob.tenant_id == tenant_id,
                ExportJob.export_job_id == export_job_id,
                ExportJob.status == ExportJobStatus.PROCESSING.value,
                ExportJob.lease_owner == worker_id,
                ExportJob.lease_token == lease_token,
                ExportJob.version == expected_version,
                ExportJob.lease_expires_at > now,
            )
            .values(
                heartbeat_at=now,
                lease_expires_at=lease_until,
                version=ExportJob.version + 1,
            )
            .execution_options(synchronize_session=False, populate_existing=True)
            .returning(ExportJob)
        )
        return result.scalar_one_or_none()

    # 1. 输入：调用方传入的 self、tenant_id、export_job_id、worker_id、lease_token、expected_version、now、status、error_code。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def finish(
        self,
        *,
        tenant_id: UUID,
        export_job_id: UUID,
        worker_id: str,
        lease_token: UUID,
        expected_version: int,
        now: datetime,
        status: ExportJobStatus,
        error_code: str | None,
    ) -> bool:
        if status not in {
            ExportJobStatus.RETRY_PENDING,
            ExportJobStatus.COMPLETED,
            ExportJobStatus.FAILED,
            ExportJobStatus.CANCELLED,
            ExportJobStatus.BLOCKED,
        }:
            raise ValueError("Export finish status is not terminal or retryable")
        values: dict[str, object] = {
            "status": status.value,
            "error_code": error_code,
            "lease_owner": None,
            "lease_token": None,
            "lease_expires_at": None,
            "heartbeat_at": None,
            "version": ExportJob.version + 1,
        }
        if status is ExportJobStatus.COMPLETED:
            values["completed_at"] = now
        result = cast(
            CursorResult[Any],
            await self._session.execute(
            update(ExportJob)
            .where(
                ExportJob.tenant_id == tenant_id,
                ExportJob.export_job_id == export_job_id,
                ExportJob.status == ExportJobStatus.PROCESSING.value,
                ExportJob.lease_owner == worker_id,
                ExportJob.lease_token == lease_token,
                ExportJob.version == expected_version,
                ExportJob.lease_expires_at > now,
            )
            .values(**values)
            .execution_options(synchronize_session=False)
            ),
        )
        return bool(result.rowcount)

    # 1. 输入：调用方传入的 self、now、batch_size。
    # 2. 逻辑：按范围列出目标记录，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list_expired(self, *, now: datetime, batch_size: int) -> tuple[UUID, ...]:
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        rows = await self._session.scalars(
            select(ExportJob.export_job_id)
            .where(
                ExportJob.status == ExportJobStatus.PROCESSING.value,
                ExportJob.lease_expires_at <= now,
            )
            .order_by(ExportJob.lease_expires_at, ExportJob.export_job_id)
            .limit(batch_size)
        )
        return tuple(rows.all())

    # 1. 输入：调用方传入的 self、export_job_id、watchdog_id、now、max_attempts。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def recover_expired(
        self,
        *,
        export_job_id: UUID,
        watchdog_id: str,
        now: datetime,
        max_attempts: int,
    ) -> bool:
        if max_attempts <= 0:
            raise ValueError("max_attempts must be positive")
        job = await self._session.scalar(
            select(ExportJob)
            .where(
                ExportJob.export_job_id == export_job_id,
                ExportJob.status == ExportJobStatus.PROCESSING.value,
                ExportJob.lease_expires_at <= now,
            )
            .with_for_update()
        )
        if job is None:
            return False
        if job.attempt_no >= max_attempts:
            job.status = ExportJobStatus.FAILED.value
            job.error_code = "worker_lease_expired_retry_exhausted"
        else:
            job.status = ExportJobStatus.RETRY_PENDING.value
            job.error_code = "worker_lease_expired"
            self._session.add(
                OutboxEvent(
                    tenant_id=job.tenant_id,
                    event_type="draft.export.retry.requested",
                    reference_type="export_job",
                    reference_id=job.export_job_id,
                    routing_key="export_render",
                    idempotency_key=(
                        f"draft.export.retry.requested:{job.export_job_id}:dispatch:{job.version + 1}"
                    ),
                )
            )
        job.lease_owner = None
        job.lease_token = None
        job.lease_expires_at = None
        job.heartbeat_at = None
        job.version += 1
        self._session.add(
            ExportAttempt(
                tenant_id=job.tenant_id,
                export_job_id=job.export_job_id,
                attempt_no=job.attempt_no,
                worker_id=watchdog_id,
                renderer_version="not_started",
                renderer_config_hash="0" * 64,
                outcome="lease_expired",
                error_code=job.error_code,
            )
        )
        await self._session.flush()
        return True
