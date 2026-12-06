from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.evidence import EvidenceItem, EvidenceRelation, EvidenceSource
from apps.api.app.repositories.evidence_repository import EvidenceRepository


def test_evidence_repository_has_only_case_scoped_reads() -> None:
    assert EvidenceSource.__tablename__ == "evidence_sources"
    assert EvidenceItem.__tablename__ == "evidence_items"
    assert EvidenceRelation.__tablename__ == "evidence_relations"
    assert callable(EvidenceRepository.list_active_for_case)
    assert callable(EvidenceRepository.get_item_for_update)


@pytest.mark.asyncio
async def test_evidence_repository_filters_by_tenant_and_case() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    tenant_id, other_tenant_id, case_id = uuid4(), uuid4(), uuid4()
    item = EvidenceItem(
        tenant_id=tenant_id,
        case_id=case_id,
        source_id=uuid4(),
        source_version_id=uuid4(),
        statement="test evidence",
        claim_type="fact_claim",
        verification_status="unverified",
        materiality="low",
        created_by_type="system",
        content_hash="a" * 64,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    try:
        async with factory() as session:
            session.add(item)
            await session.commit()
            repository = EvidenceRepository(session)
            assert await repository.list_active_for_case(
                tenant_id=other_tenant_id, case_id=case_id
            ) == ()
            assert await repository.get_item_for_update(
                tenant_id=other_tenant_id, case_id=case_id, evidence_id=item.evidence_id
            ) is None
    finally:
        await engine.dispose()
