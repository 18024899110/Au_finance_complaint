"""Create idempotent export jobs with durable delivery records."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.export import ExportJob
from apps.api.app.repositories.export_repository import ExportRepository
from apps.api.app.repositories.run_event_repository import RunEventRepository
from apps.api.app.schemas.run_events import RunEventInput, RunEventType
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import ActorType, AuthorizedActor
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.export_eligibility_service import ExportEligibilityService
from apps.api.app.services.run_event_service import RunEventService
from packages.schemas.drafts import ClaimedExportJob, ExportFormat, ExportJobRef, ExportJobStatus


class ExportService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = ExportRepository(session)
        self._eligibility = ExportEligibilityService(session)
        self._audit = AuditService(session)
        self._events = RunEventService(RunEventRepository(session))

    # 1. 输入：调用方传入的 self、actor、draft_version_id、format、client_request_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExportJobRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def request(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
        format: ExportFormat,
        client_request_id: UUID,
    ) -> ExportJobRef:
        async with self._transaction():
            draft = await self._repository.draft_for_scope(
                tenant_id=actor.tenant_id, draft_version_id=draft_version_id
            )
            if draft is None:
                raise LookupError("Draft is unavailable in this tenant")
            decision = await self._repository.current_approval(
                tenant_id=actor.tenant_id,
                draft_version_id=draft_version_id,
                content_hash=draft.content_hash,
            )
            if decision is None:
                from apps.api.app.services.export_eligibility_service import ExportEligibilityError

                raise ExportEligibilityError("Draft has no current approval")
            proof = await self._eligibility.assert_eligible(
                actor=actor,
                draft_version_id=draft_version_id,
                expected_content_hash=draft.content_hash,
                expected_approval_decision_id=decision.decision_id,
            )
            idempotency_key = _request_key(
                actor=actor, draft_version_id=draft_version_id, format=format, client_request_id=client_request_id
            )
            existing = await self._repository.job_by_idempotency_key(idempotency_key=idempotency_key)
            if existing is not None:
                return _reference(existing)
            if draft.run_id is None or draft.turn_id is None:
                raise RuntimeError("Export requires a Draft associated with a durable Run")
            job = ExportJob(
                export_job_id=uuid4(),
                tenant_id=actor.tenant_id,
                case_id=draft.case_id,
                draft_version_id=draft.draft_version_id,
                content_hash=draft.content_hash,
                approval_decision_id=proof.approval_decision_id,
                format=format.value,
                status=ExportJobStatus.PENDING.value,
                idempotency_key=idempotency_key,
                version=1,
            )
            self._session.add(job)
            self._session.add(
                OutboxEvent(
                    tenant_id=actor.tenant_id,
                    event_type="draft.export.requested",
                    reference_type="export_job",
                    reference_id=job.export_job_id,
                    routing_key="export_render",
                    idempotency_key=f"draft.export.requested:{job.export_job_id}:dispatch:1",
                )
            )
            await self._audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor,
                    action="draft.export.requested",
                    object_type="export_job",
                    object_id=str(job.export_job_id),
                    data_classification="case_metadata",
                    before_summary=None,
                    after_summary={"format": format.value, "status": job.status},
                    metadata={
                        "draft_version_id": str(draft.draft_version_id),
                        "approval_decision_id": str(proof.approval_decision_id),
                    },
                    request_id=str(client_request_id),
                )
            )
            run = await self._events._repository.get_run_for_tenant(
                tenant_id=actor.tenant_id, run_id=draft.run_id
            )
            if run is None:
                raise RuntimeError("Export Run is unavailable")
            await self._events.append(
                run=run,
                event_key=f"export_queued:{job.export_job_id}",
                event=RunEventInput(
                    event_type=RunEventType.EXPORT_QUEUED,
                    payload={"export_job_id": str(job.export_job_id)},
                ),
            )
            await self._session.flush()
            return _reference(job)

    # 1. 输入：调用方传入的 self、worker、export_job_id、lease_token、now、lease_until。
    # 2. 逻辑：原子申领待处理工作，并遵守 ExportService 所属的业务约束。
    # 3. 输出：返回签名约定的 ClaimedExportJob | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def claim(
        self,
        *,
        worker: AuthorizedActor,
        export_job_id: UUID,
        lease_token: UUID,
        now: datetime,
        lease_until: datetime,
    ) -> ClaimedExportJob | None:
        if worker.actor_type is not ActorType.SERVICE_ACCOUNT:
            raise AuthorizationDenied("Only an export Worker service account may claim an export job")
        async with self._transaction():
            job = await self._repository.claim(
                tenant_id=worker.tenant_id,
                export_job_id=export_job_id,
                worker_id=str(worker.actor_id),
                lease_token=lease_token,
                now=now,
                lease_until=lease_until,
            )
            if job is None:
                return None
            try:
                proof = await self._eligibility.assert_job_eligible(
                    tenant_id=job.tenant_id,
                    draft_version_id=job.draft_version_id,
                    expected_content_hash=job.content_hash,
                    expected_approval_decision_id=job.approval_decision_id,
                )
            except AuthorizationDenied:
                blocked = await self._repository.finish(
                    tenant_id=job.tenant_id,
                    export_job_id=job.export_job_id,
                    worker_id=str(worker.actor_id),
                    lease_token=lease_token,
                    expected_version=job.version,
                    now=now,
                    status=ExportJobStatus.BLOCKED,
                    error_code="export_eligibility_lost",
                )
                if not blocked:
                    raise RuntimeError(
                        "Export job lease was lost while blocking stale eligibility"
                    ) from None
                return None
            return ClaimedExportJob(
                export_job_id=job.export_job_id,
                draft_version_id=job.draft_version_id,
                format=ExportFormat(job.format),
                lease_token=lease_token,
                attempt_no=job.attempt_no,
                eligibility_proof=proof,
            )

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExportService 所属的业务约束。
    # 3. 输出：返回签名约定的 AsyncIterator[None]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[None]:
        if self._session.in_transaction():
            async with self._session.begin_nested():
                yield
            return
        async with self._session.begin():
            yield


# 1. 输入：调用方传入的 actor、draft_version_id、format、client_request_id。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _request_key(
    *, actor: AuthorizedActor, draft_version_id: UUID, format: ExportFormat, client_request_id: UUID
) -> str:
    return f"draft.export.request:{actor.tenant_id}:{actor.actor_id}:{draft_version_id}:{format.value}:{client_request_id}"


# 1. 输入：调用方传入的 job。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExportJobRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _reference(job: ExportJob) -> ExportJobRef:
    return ExportJobRef(
        export_job_id=job.export_job_id,
        status=ExportJobStatus(job.status),
        format=ExportFormat(job.format),
        version=job.version,
    )
