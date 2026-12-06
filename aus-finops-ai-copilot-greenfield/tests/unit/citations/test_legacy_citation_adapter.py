from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.evidence import DraftCitation
from apps.api.app.repositories.citation_repository import LegacyCitationAdapter
from tests.unit.citations.support import seeded_draft


@pytest.mark.asyncio
async def test_legacy_adapter_returns_only_labelled_reference_rows(session: AsyncSession) -> None:
    context, _, _, evidence_id = await seeded_draft(session)
    legacy = DraftCitation(
        tenant_id=context.tenant_id,
        case_id=context.case_id,
        draft_version_ref=uuid4(),
        claim_hash="a" * 64,
        span_hash="b" * 64,
        evidence_id=evidence_id,
        citation_role="fact",
    )
    session.add(legacy)
    await session.commit()

    records = await LegacyCitationAdapter(session).list_legacy_references(
        tenant_id=context.tenant_id, case_id=context.case_id
    )

    assert len(records) == 1
    assert records[0].citation_id == legacy.citation_id
    assert records[0].classification == "legacy_reference"
    assert not hasattr(records[0], "evidence_id")
