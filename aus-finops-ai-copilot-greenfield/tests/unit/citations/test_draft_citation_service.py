from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import RunOperation
from apps.api.app.models.evidence import DraftCitation
from apps.api.app.services.draft_citation_service import (
    DraftCitationService,
    DraftCitationValidationError,
)
from packages.schemas.agent_output_types import DraftCitationIntent
from tests.unit.citations.support import seeded_draft


@pytest.mark.asyncio
async def test_materialize_binds_exact_span_active_evidence_and_replays(
    session: AsyncSession,
) -> None:
    context, tenant_id, draft_version_id, evidence_id = await seeded_draft(session)
    citation_context = context.model_copy(update={"operation_id": uuid4()})
    service = DraftCitationService(session)
    intent = DraftCitationIntent(
        claim_text="Claim opening.", evidence_ids=(evidence_id,), policy_evidence_ids=()
    )

    first = await service.materialize(
        trusted_context=citation_context,
        draft_version_id=draft_version_id,
        citation_intents=(intent,),
        operation_id=citation_context.operation_id,
    )
    replay = await service.materialize(
        trusted_context=citation_context,
        draft_version_id=draft_version_id,
        citation_intents=(intent,),
        operation_id=citation_context.operation_id,
    )

    assert replay == first
    citations = list(await session.scalars(select(DraftCitation)))
    assert len(citations) == 1
    assert citations[0].draft_version_id == draft_version_id
    assert citations[0].claim_start_offset == 0
    assert citations[0].claim_end_offset == len("Claim opening.")
    assert citations[0].evidence_content_hash == "f" * 64
    operations = list(await session.scalars(select(RunOperation).order_by(RunOperation.created_at)))
    assert [operation.result_type for operation in operations] == [
        "draft_version",
        "draft_citation_set",
    ]
    assert {citation.tenant_id for citation in citations} == {tenant_id}


@pytest.mark.asyncio
async def test_materialize_rejects_ambiguous_duplicate_role_and_wrong_scope(
    session: AsyncSession,
) -> None:
    context, _, draft_version_id, evidence_id = await seeded_draft(session)
    service = DraftCitationService(session)
    citation_context = context.model_copy(update={"operation_id": uuid4()})
    ambiguous = DraftCitationIntent(
        claim_text="Claim", evidence_ids=(evidence_id,), policy_evidence_ids=()
    )
    duplicate = DraftCitationIntent(
        claim_text="Claim opening.", evidence_ids=(evidence_id,), policy_evidence_ids=()
    )
    with pytest.raises(DraftCitationValidationError, match="duplicate"):
        await service.materialize(
            trusted_context=citation_context,
            draft_version_id=draft_version_id,
            citation_intents=(duplicate, duplicate),
            operation_id=citation_context.operation_id,
        )
    with pytest.raises(DraftCitationValidationError, match="ambiguous"):
        await service.materialize(
            trusted_context=citation_context,
            draft_version_id=draft_version_id,
            citation_intents=(ambiguous,),
            operation_id=citation_context.operation_id,
        )

    wrong_role_context = context.model_copy(update={"operation_id": uuid4()})
    wrong_role = DraftCitationIntent(
        claim_text="Claim opening.", evidence_ids=(), policy_evidence_ids=(evidence_id,)
    )
    with pytest.raises(DraftCitationValidationError, match="requested role"):
        await service.materialize(
            trusted_context=wrong_role_context,
            draft_version_id=draft_version_id,
            citation_intents=(wrong_role,),
            operation_id=wrong_role_context.operation_id,
        )

    wrong_run_context = context.model_copy(update={"run_id": uuid4(), "operation_id": uuid4()})
    with pytest.raises(Exception, match="trusted Run scope|tenant"):
        await service.materialize(
            trusted_context=wrong_run_context,
            draft_version_id=draft_version_id,
            citation_intents=(),
            operation_id=wrong_run_context.operation_id,
        )
