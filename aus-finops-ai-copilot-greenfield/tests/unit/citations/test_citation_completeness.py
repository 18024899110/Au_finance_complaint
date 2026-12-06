from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.services.draft_citation_service import (
    CitationClaimClassifier,
    CitationSentenceClass,
    DraftCitationService,
)
from packages.schemas.agent_output_types import DraftCitationIntent
from tests.unit.citations.support import seeded_draft


class OpeningOnlyClassifier(CitationClaimClassifier):
    version = "test_opening_only_v1"

    def classify(self, *, sentence: str) -> CitationSentenceClass:
        if sentence == "Claim opening.":
            return CitationSentenceClass.REQUIRED
        return CitationSentenceClass.ALLOWED_NON_CLAIM


@pytest.mark.asyncio
async def test_complete_validation_requires_citations_for_unknown_classification(
    session: AsyncSession,
) -> None:
    context, _, draft_version_id, evidence_id = await seeded_draft(session)
    citation_context = context.model_copy(update={"operation_id": uuid4()})
    service = DraftCitationService(session)
    await service.materialize(
        trusted_context=citation_context,
        draft_version_id=draft_version_id,
        citation_intents=(
            DraftCitationIntent(
                claim_text="Claim opening.",
                evidence_ids=(evidence_id,),
                policy_evidence_ids=(),
            ),
        ),
        operation_id=citation_context.operation_id,
    )

    unknown = await service.validate_complete(
        draft_version_id=draft_version_id, ruleset_version="unregistered"
    )
    assert not unknown.complete
    assert "missing_required_citation" in unknown.finding_codes

    configured = DraftCitationService(
        session, classifiers={OpeningOnlyClassifier.version: OpeningOnlyClassifier()}
    )
    complete = await configured.validate_complete(
        draft_version_id=draft_version_id, ruleset_version=OpeningOnlyClassifier.version
    )
    assert complete.complete
    assert complete.required_claim_count == 1
    assert complete.cited_claim_count == 1
