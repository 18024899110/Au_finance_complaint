"""Artifact downloads must remain bound to a currently approved Draft."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.export import ExportArtifact, ExportDownloadGrant, ExportDownloadReceipt
from apps.api.app.models.security import AuditLog
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import HumanRole
from apps.api.app.services.draft_invalidation_service import DraftInvalidationService
from apps.api.app.services.export_download_service import DownloadGrantPolicy, ExportDownloadService
from apps.api.app.services.export_service import ExportService
from packages.schemas.drafts import ExportFormat
from tests.unit.approvals.conftest import ApprovalReadyDraft
from tests.unit.approvals.test_approval_invalidation import _system_actor
from tests.unit.exports.test_export_eligibility import _approved_exportable_draft


class _ObjectStore:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects
        self.read_references: list[str] = []

    async def read(self, *, object_ref: str) -> bytes:
        self.read_references.append(object_ref)
        return self.objects[object_ref]


async def _reader(actor_factory, draft: ApprovalReadyDraft, *, case_id=None):
    return await actor_factory(
        tenant_id=draft.tenant_id,
        case_id=case_id or draft.case_id,
        role=HumanRole.CASE_HANDLER,
        permissions=(Permission.EXPORT_READ,),
    )


async def _published_artifact(session, draft, actor_factory) -> tuple[ExportArtifact, _ObjectStore]:
    decision_id, exporter = await _approved_exportable_draft(session, draft, actor_factory)
    job_ref = await ExportService(session).request(
        actor=exporter,
        draft_version_id=draft.draft_version_id,
        format=ExportFormat.DOCX,
        client_request_id=uuid4(),
    )
    content = b"approved document bytes"
    object_ref = "exports/opaque-artifact"
    artifact = ExportArtifact(
        artifact_id=uuid4(),
        tenant_id=draft.tenant_id,
        export_job_id=job_ref.export_job_id,
        draft_version_id=draft.draft_version_id,
        content_hash=draft.content_hash,
        approval_decision_id=decision_id,
        format=ExportFormat.DOCX.value,
        object_ref=object_ref,
        checksum=hashlib.sha256(content).hexdigest(),
        size_bytes=len(content),
        renderer_version="test-renderer",
        template_version="test-template",
        font_config_version="test-fonts",
    )
    session.add(artifact)
    await session.commit()
    return artifact, _ObjectStore({object_ref: content})


def _service(session, store, *, now):
    return ExportDownloadService(
        session,
        object_store=store,
        policy=DownloadGrantPolicy(
            configuration_ref="evaluation-download-grants-v1",
            configuration_hash="d" * 64,
            lifetime=timedelta(minutes=5),
        ),
        clock=lambda: now,
    )


@pytest.mark.asyncio
async def test_download_grant_stores_only_a_hash_and_streams_verified_bytes(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    artifact, store = await _published_artifact(session, approval_ready_draft, actor_factory)
    actor = await _reader(actor_factory, approval_ready_draft)
    now = datetime(2026, 8, 17, tzinfo=UTC)
    service = _service(session, store, now=now)

    grant = await service.authorize_download(actor=actor, artifact_id=artifact.artifact_id)
    stored_grant = await session.get(ExportDownloadGrant, grant.grant_id)
    stream = await service.stream_download(actor=actor, plaintext_grant=grant.plaintext_grant)
    content = b"".join([chunk async for chunk in stream.iter_bytes()])
    receipt = await session.scalar(
        select(ExportDownloadReceipt).where(ExportDownloadReceipt.artifact_id == artifact.artifact_id)
    )
    audit = await session.scalar(
        select(AuditLog).where(AuditLog.action == "export.download.granted")
    )

    assert content == b"approved document bytes"
    assert stored_grant is not None and stored_grant.token_hash != grant.plaintext_grant
    assert stored_grant.token_hash == hashlib.sha256(grant.plaintext_grant.encode("ascii")).hexdigest()
    assert receipt is not None and receipt.result == "granted"
    assert audit is not None
    assert artifact.object_ref not in str(audit.metadata_json)
    assert artifact.object_ref not in str(audit.after_summary)


@pytest.mark.asyncio
async def test_download_rechecks_approval_after_grant_creation_and_denies_stale_content(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    artifact, store = await _published_artifact(session, approval_ready_draft, actor_factory)
    actor = await _reader(actor_factory, approval_ready_draft)
    now = datetime(2026, 8, 17, tzinfo=UTC)
    service = _service(session, store, now=now)
    grant = await service.authorize_download(actor=actor, artifact_id=artifact.artifact_id)
    artifact_id = artifact.artifact_id
    await DraftInvalidationService(session).invalidate_for_dependency_change(
        actor=_system_actor(approval_ready_draft.tenant_id),
        dependency_type="case_ai_version",
        dependency_id=approval_ready_draft.case_id,
        dependency_version=2,
        reason_code="case_ai_input_changed",
        operation_id=uuid4(),
    )

    with pytest.raises(AuthorizationDenied):
        await service.stream_download(actor=actor, plaintext_grant=grant.plaintext_grant)

    receipt = await session.scalar(
        select(ExportDownloadReceipt).where(ExportDownloadReceipt.artifact_id == artifact_id)
    )
    assert receipt is not None and receipt.result == "denied"
    assert store.read_references == []


@pytest.mark.asyncio
async def test_download_checks_artifact_checksum_and_range_after_reauthorization(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    artifact, store = await _published_artifact(session, approval_ready_draft, actor_factory)
    actor = await _reader(actor_factory, approval_ready_draft)
    service = _service(session, store, now=datetime(2026, 8, 17, tzinfo=UTC))
    grant = await service.authorize_download(actor=actor, artifact_id=artifact.artifact_id)

    stream = await service.stream_download(
        actor=actor, plaintext_grant=grant.plaintext_grant, byte_range=(1, 3)
    )
    assert b"".join([chunk async for chunk in stream.iter_bytes()]) == b"ppr"

    store.objects[artifact.object_ref] = b"tampered"
    with pytest.raises(AuthorizationDenied):
        await service.stream_download(actor=actor, plaintext_grant=grant.plaintext_grant)


@pytest.mark.asyncio
async def test_download_grant_never_allows_another_case_scope_to_enumerate_artifacts(
    session: AsyncSession, approval_ready_draft: ApprovalReadyDraft, actor_factory
) -> None:
    artifact, store = await _published_artifact(session, approval_ready_draft, actor_factory)
    unscoped = await _reader(actor_factory, approval_ready_draft, case_id=uuid4())

    with pytest.raises(AuthorizationDenied):
        await _service(session, store, now=datetime(2026, 8, 17, tzinfo=UTC)).authorize_download(
            actor=unscoped, artifact_id=artifact.artifact_id
        )
