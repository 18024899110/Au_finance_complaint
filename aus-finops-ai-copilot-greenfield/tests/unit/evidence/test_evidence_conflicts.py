from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.conversation import Case
from apps.api.app.models.evidence import (
    EvidenceEvent,
    EvidenceItem,
    EvidenceRelation,
    EvidenceSource,
    EvidenceSourceVersion,
)
from apps.api.app.models.security import Tenant
from apps.api.app.services.evidence_conflict_service import (
    EvidenceConflictError,
    EvidenceConflictRequest,
    EvidenceConflictService,
)


@pytest.fixture
async def session() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as value:
        yield value
    await engine.dispose()


async def _source(
    session: AsyncSession, *, tenant_id: UUID, case_id: UUID, role: str, version_number: int = 1,
    supersedes_source_version_id: UUID | None = None,
) -> tuple[EvidenceSource, EvidenceSourceVersion]:
    source = EvidenceSource(
        tenant_id=tenant_id,
        case_id=case_id,
        source_kind="attachment",
        source_role=role,
        created_by_type="system",
    )
    session.add(source)
    await session.flush()
    version = EvidenceSourceVersion(
        tenant_id=tenant_id,
        source_id=source.source_id,
        version_number=version_number,
        processing_status="ready",
        extraction_quality="normal",
        supersedes_source_version_id=supersedes_source_version_id,
    )
    session.add(version)
    await session.flush()
    source.current_source_version_id = version.source_version_id
    return source, version


async def _item(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    case_id: UUID,
    source: EvidenceSource,
    source_version: EvidenceSourceVersion,
    statement: str,
    quality: str = "normal",
    materiality: str = "high",
) -> EvidenceItem:
    item = EvidenceItem(
        tenant_id=tenant_id,
        case_id=case_id,
        source_id=source.source_id,
        source_version_id=source_version.source_version_id,
        statement=statement,
        claim_type="assertion",
        verification_status="unverified",
        extraction_quality=quality,
        materiality=materiality,
        locator={"page_number": 1},
        created_by_type="agent",
        content_hash=uuid4().hex * 2,
    )
    session.add(item)
    await session.flush()
    return item


async def _seed_conflicting_items(session: AsyncSession) -> tuple[UUID, UUID, EvidenceItem, EvidenceItem]:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    case = Case(tenant_id=tenant.tenant_id)
    session.add(case)
    await session.flush()
    customer_source, customer_version = await _source(
        session, tenant_id=tenant.tenant_id, case_id=case.case_id, role="customer"
    )
    handler_source, handler_version = await _source(
        session, tenant_id=tenant.tenant_id, case_id=case.case_id, role="case_handler"
    )
    customer = await _item(
        session,
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        source=customer_source,
        source_version=customer_version,
        statement="The refund has not arrived.",
        quality="low_confidence_ocr",
    )
    handler = await _item(
        session,
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        source=handler_source,
        source_version=handler_version,
        statement="The refund was processed.",
    )
    await session.commit()
    return tenant.tenant_id, case.case_id, customer, handler


@pytest.mark.asyncio
async def test_conflict_preserves_both_originals_and_appends_disputed_successors(
    session: AsyncSession,
) -> None:
    tenant_id, case_id, customer, handler = await _seed_conflicting_items(session)

    result = await EvidenceConflictService(session).record_conflict(
        EvidenceConflictRequest(
            tenant_id=tenant_id,
            case_id=case_id,
            first_evidence_id=customer.evidence_id,
            second_evidence_id=handler.evidence_id,
            reason_code="refund_outcome_conflict",
        )
    )

    original_customer = await session.get(EvidenceItem, customer.evidence_id)
    original_handler = await session.get(EvidenceItem, handler.evidence_id)
    assert original_customer is not None
    assert original_handler is not None
    assert original_customer.statement == "The refund has not arrived."
    assert original_customer.extraction_quality == "low_confidence_ocr"
    assert original_customer.verification_status == "unverified"
    assert original_customer.lifecycle_status == "superseded"
    assert original_handler.lifecycle_status == "superseded"

    replacements = list(
        (
            await session.scalars(
                select(EvidenceItem).where(EvidenceItem.evidence_id.in_(result.disputed_evidence_ids))
            )
        ).all()
    )
    assert {item.verification_status for item in replacements} == {"disputed"}
    assert {item.lifecycle_status for item in replacements} == {"active"}
    assert {item.statement for item in replacements} == {
        "The refund has not arrived.",
        "The refund was processed.",
    }
    assert {item.extraction_quality for item in replacements} == {"normal", "low_confidence_ocr"}
    assert await session.scalar(select(func.count()).select_from(EvidenceRelation)) == 4
    assert await session.scalar(select(func.count()).select_from(EvidenceEvent)) == 4


@pytest.mark.asyncio
async def test_corrected_source_version_supersedes_old_evidence_without_overwriting_it(
    session: AsyncSession,
) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    case = Case(tenant_id=tenant.tenant_id)
    session.add(case)
    await session.flush()
    source, first_version = await _source(
        session, tenant_id=tenant.tenant_id, case_id=case.case_id, role="attachment"
    )
    original = await _item(
        session,
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        source=source,
        source_version=first_version,
        statement="The payment date was 1 June.",
    )
    corrected_version = EvidenceSourceVersion(
        tenant_id=tenant.tenant_id,
        source_id=source.source_id,
        version_number=2,
        processing_status="ready",
        extraction_quality="normal",
        supersedes_source_version_id=first_version.source_version_id,
    )
    session.add(corrected_version)
    await session.flush()
    corrected = await _item(
        session,
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        source=source,
        source_version=corrected_version,
        statement="The payment date was 2 June.",
    )
    await session.commit()

    await EvidenceConflictService(session).supersede_with_corrected_source(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        superseded_evidence_id=original.evidence_id,
        replacement_evidence_id=corrected.evidence_id,
        reason_code="corrected_attachment_version",
    )

    persisted = await session.get(EvidenceItem, original.evidence_id)
    assert persisted is not None
    assert persisted.statement == "The payment date was 1 June."
    assert persisted.lifecycle_status == "superseded"
    relation = await session.scalar(
        select(EvidenceRelation).where(EvidenceRelation.from_evidence_id == corrected.evidence_id)
    )
    assert relation is not None
    assert relation.to_evidence_id == original.evidence_id
    assert relation.relation_type == "supersedes"


@pytest.mark.asyncio
async def test_withdrawal_ends_active_use_but_retains_provenance_and_events(session: AsyncSession) -> None:
    tenant_id, case_id, customer, _ = await _seed_conflicting_items(session)

    await EvidenceConflictService(session).withdraw_source_evidence(
        tenant_id=tenant_id,
        case_id=case_id,
        source_id=customer.source_id,
        reason_code="source_withdrawn",
    )

    source = await session.get(EvidenceSource, customer.source_id)
    item = await session.get(EvidenceItem, customer.evidence_id)
    assert source is not None
    assert item is not None
    assert source.lifecycle_status == "withdrawn"
    assert item.lifecycle_status == "superseded"
    assert await session.scalar(select(func.count()).select_from(EvidenceEvent)) == 1


@pytest.mark.asyncio
async def test_conflict_rejects_cross_case_and_already_superseded_items(session: AsyncSession) -> None:
    tenant_id, case_id, customer, handler = await _seed_conflicting_items(session)
    customer_id, handler_id = customer.evidence_id, handler.evidence_id
    service = EvidenceConflictService(session)

    with pytest.raises(EvidenceConflictError):
        await service.record_conflict(
            EvidenceConflictRequest(
                tenant_id=tenant_id,
                case_id=uuid4(),
                first_evidence_id=customer_id,
                second_evidence_id=handler_id,
                reason_code="wrong_case",
            )
        )

    await service.record_conflict(
        EvidenceConflictRequest(
            tenant_id=tenant_id,
            case_id=case_id,
            first_evidence_id=customer_id,
            second_evidence_id=handler_id,
            reason_code="first_recording",
        )
    )
    with pytest.raises(EvidenceConflictError, match="active"):
        await service.record_conflict(
            EvidenceConflictRequest(
                tenant_id=tenant_id,
                case_id=case_id,
                first_evidence_id=customer_id,
                second_evidence_id=handler_id,
                reason_code="duplicate_recording",
            )
        )
