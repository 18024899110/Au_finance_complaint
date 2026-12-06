from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.attachment import (
    AttachmentProcessingJob,
    AttachmentQuarantineReview,
    AttachmentSafetyFinding,
    CaseAttachment,
)
from apps.api.app.models.conversation import Case, OutboxEvent
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.security import Decision, Tenant
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.attachment_quarantine_service import (
    AttachmentQuarantineConflict,
    AttachmentQuarantineService,
    QuarantineReleaseRequest,
)
from packages.schemas.attachment_types import ProcessingStage


class _Authorization:
    def __init__(self) -> None:
        self.permissions: list[Permission] = []

    async def require(self, actor: AuthorizedActor, permission: Permission, resource: object) -> None:
        self.permissions.append(permission)


def _actor(*, tenant_id, role: HumanRole) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=tenant_id,
        membership_id=uuid4(),
        roles=frozenset({role}),
        direct_permissions=frozenset(),
        correlation_id="quarantine-test",
    )


async def _seed(
    session: AsyncSession, *, reviewability: str = "human_reviewable"
) -> tuple[CaseAttachment, EvidenceSourceVersion, AttachmentProcessingJob]:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    case = Case(tenant_id=tenant.tenant_id)
    session.add(case)
    await session.flush()
    source = EvidenceSource(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        source_kind="attachment",
        source_role="attachment",
        created_by_type="system",
    )
    session.add(source)
    await session.flush()
    version = EvidenceSourceVersion(
        tenant_id=tenant.tenant_id,
        source_id=source.source_id,
        version_number=1,
        processing_status="quarantined",
    )
    attachment = CaseAttachment(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        source_id=source.source_id,
        pending_source_version_id=version.source_version_id,
        client_request_id=uuid4().hex,
        processing_status="quarantined",
    )
    session.add(version)
    await session.flush()
    session.add(attachment)
    await session.flush()
    job = AttachmentProcessingJob(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        attachment_id=attachment.attachment_id,
        source_id=source.source_id,
        source_version_id=version.source_version_id,
        current_stage=ProcessingStage.MALWARE_SCAN.value,
        status="failed",
        error_code="suspicious_instruction_content",
    )
    session.add_all(
        (
            job,
            AttachmentSafetyFinding(
                tenant_id=tenant.tenant_id,
                source_version_id=version.source_version_id,
                finding_type="suspicious_instruction_content",
                detector_version="untrusted-content-v1",
                reviewability=reviewability,
                severity="human_reviewable",
                content_hash="a" * 64,
            ),
        )
    )
    await session.flush()
    return attachment, version, job


@pytest.mark.asyncio
async def test_independent_reviewer_approval_restarts_human_reviewable_quarantine() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            attachment, version, job = await _seed(session)
            await session.commit()
            tenant_id = attachment.tenant_id
            authorization = _Authorization()
            service = AttachmentQuarantineService(session=session, authorization=authorization)
            requester = _actor(tenant_id=tenant_id, role=HumanRole.CASE_HANDLER)
            request = await service.request_release(
                actor=requester,
                request=QuarantineReleaseRequest(
                    source_version_id=version.source_version_id,
                    safe_preview_view_proof="preview-proof-v1",
                    signed_reason="Requester reviewed the safe preview.",
                    expires_at=datetime.now(UTC) + timedelta(minutes=5),
                ),
            )
            reviewer = _actor(tenant_id=tenant_id, role=HumanRole.COMPLIANCE_REVIEWER)
            await service.decide_release(
                actor=reviewer,
                approval_request_id=request.request_id,
                decision=Decision.APPROVE,
                safe_preview_view_proof="preview-proof-v1",
                signed_reason="Independent reviewer approved restart.",
            )
            await session.refresh(job)
            await session.refresh(attachment)
            review = await session.scalar(select(AttachmentQuarantineReview))
            event = await session.scalar(select(OutboxEvent))

            assert job.status == "retry_pending"
            assert job.current_stage == ProcessingStage.MALWARE_SCAN.value
            assert attachment.processing_status == "scanning"
            assert review is not None and review.requester_id == requester.user_id
            assert event is not None and event.reference_id == job.processing_job_id
            assert authorization.permissions == [
                Permission.ATTACHMENT_QUARANTINE_REQUEST_RELEASE,
                Permission.ATTACHMENT_QUARANTINE_REVIEW,
            ]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_hard_reject_finding_cannot_request_release() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            attachment, version, _ = await _seed(session, reviewability="hard_reject")
            await session.commit()
            with pytest.raises(AttachmentQuarantineConflict):
                await AttachmentQuarantineService(session=session, authorization=_Authorization()).request_release(
                    actor=_actor(tenant_id=attachment.tenant_id, role=HumanRole.CASE_HANDLER),
                    request=QuarantineReleaseRequest(
                        source_version_id=version.source_version_id,
                        safe_preview_view_proof="preview-proof-v1",
                        signed_reason="Requesting a prohibited release.",
                        expires_at=datetime.now(UTC) + timedelta(minutes=5),
                    ),
                )
    finally:
        await engine.dispose()
