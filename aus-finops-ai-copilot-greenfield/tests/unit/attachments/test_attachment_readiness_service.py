from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.attachment import CaseAttachment
from apps.api.app.models.conversation import Case
from apps.api.app.models.evidence import EvidenceSource, EvidenceSourceVersion
from apps.api.app.models.security import Tenant
from apps.api.app.services.attachment_readiness_service import AttachmentReadinessService


@pytest.mark.asyncio
async def test_reconciliation_promotes_only_the_exact_pending_source_version() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session, session.begin():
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
                processing_status="indexing",
            )
            session.add(version)
            await session.flush()
            attachment = CaseAttachment(
                tenant_id=tenant.tenant_id,
                case_id=case.case_id,
                source_id=source.source_id,
                pending_source_version_id=version.source_version_id,
                processing_status="indexing",
                extraction_quality="low_confidence_ocr",
                client_request_id=uuid4().hex,
            )
            session.add(attachment)
            await session.flush()

            promoted = await AttachmentReadinessService(session).promote(
                tenant_id=tenant.tenant_id,
                source_id=source.source_id,
                source_version_id=version.source_version_id,
            )

            assert promoted is True
            assert attachment.current_source_version_id == version.source_version_id
            assert attachment.pending_source_version_id is None
            assert attachment.processing_status == "ready_with_warning"
            assert source.current_source_version_id == version.source_version_id
    finally:
        await engine.dispose()
