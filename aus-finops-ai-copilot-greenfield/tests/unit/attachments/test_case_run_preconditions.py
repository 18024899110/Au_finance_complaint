from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.attachment import CaseAttachment
from apps.api.app.models.conversation import Case
from apps.api.app.models.security import Tenant
from apps.api.app.services.case_run_precondition_service import CaseRunPreconditionService


async def _make_case_with_attachments(
    *statuses: str,
    inactive_statuses: tuple[str, ...] = (),
) -> tuple[UUID, UUID, CaseRunPreconditionService, object]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    session = factory()
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    case = Case(tenant_id=tenant.tenant_id)
    session.add(case)
    await session.flush()
    for status in statuses:
        session.add(
            CaseAttachment(
                tenant_id=tenant.tenant_id,
                case_id=case.case_id,
                source_id=uuid4(),
                processing_status=status,
                client_request_id=uuid4().hex,
            )
        )
    for status in inactive_statuses:
        session.add(
            CaseAttachment(
                tenant_id=tenant.tenant_id,
                case_id=case.case_id,
                source_id=uuid4(),
                processing_status=status,
                lifecycle_status="rejected_limit",
                client_request_id=uuid4().hex,
            )
        )
    await session.commit()
    return tenant.tenant_id, case.case_id, CaseRunPreconditionService(session), (session, engine)


@pytest.mark.asyncio
async def test_case_with_no_active_attachments_is_runnable() -> None:
    tenant_id, case_id, service, resources = await _make_case_with_attachments()
    session, engine = resources
    try:
        assert (await service.evaluate(tenant_id=tenant_id, case_id=case_id)).is_satisfied
    finally:
        await session.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_ready_and_warning_attachments_are_runnable() -> None:
    tenant_id, case_id, service, resources = await _make_case_with_attachments(
        "ready", "ready_with_warning"
    )
    session, engine = resources
    try:
        assert (await service.evaluate(tenant_id=tenant_id, case_id=case_id)).is_satisfied
    finally:
        await session.close()
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "expected_code"),
    (
        ("uploaded", "attachment_processing"),
        ("scanning", "attachment_processing"),
        ("parsing", "attachment_processing"),
        ("ocr", "attachment_processing"),
        ("indexing", "attachment_processing"),
        ("quarantined", "attachment_quarantined"),
        ("failed", "attachment_failed"),
        ("legacy_reference", "attachment_legacy_reference"),
        ("unexpected", "attachment_not_ready"),
    ),
)
async def test_non_ready_active_attachment_returns_machine_readable_blocker(
    status: str, expected_code: str
) -> None:
    tenant_id, case_id, service, resources = await _make_case_with_attachments(status)
    session, engine = resources
    try:
        result = await service.evaluate(tenant_id=tenant_id, case_id=case_id)
        assert not result.is_satisfied
        assert [blocker.code for blocker in result.blockers] == [expected_code]
        assert result.blockers[0].processing_status == status
    finally:
        await session.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_rejected_new_attachment_does_not_block_an_active_ready_attachment() -> None:
    tenant_id, case_id, service, resources = await _make_case_with_attachments(
        "ready", inactive_statuses=("failed",)
    )
    session, engine = resources
    try:
        assert (await service.evaluate(tenant_id=tenant_id, case_id=case_id)).is_satisfied
    finally:
        await session.close()
        await engine.dispose()


@pytest.mark.asyncio
async def test_attachment_from_another_tenant_cannot_block_this_case() -> None:
    tenant_id, case_id, service, resources = await _make_case_with_attachments("ready")
    session, engine = resources
    try:
        other_tenant = Tenant()
        session.add(other_tenant)
        await session.flush()
        session.add(
            CaseAttachment(
                tenant_id=other_tenant.tenant_id,
                case_id=case_id,
                source_id=uuid4(),
                processing_status="quarantined",
                client_request_id=uuid4().hex,
            )
        )
        await session.commit()

        assert (await service.evaluate(tenant_id=tenant_id, case_id=case_id)).is_satisfied
    finally:
        await session.close()
        await engine.dispose()
