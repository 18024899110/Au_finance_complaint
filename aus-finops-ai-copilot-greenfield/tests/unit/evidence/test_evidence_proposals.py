from uuid import uuid4

import pytest
from pydantic import ValidationError

from apps.api.app.services.evidence_proposal_service import (
    EvidenceProposalError,
    EvidenceProposalService,
)
from packages.schemas.evidence_types import (
    EvidenceClaimType,
    EvidenceLocator,
    Materiality,
    ProposedEvidenceChangeSet,
    ProposedEvidenceItem,
    ProposedEvidenceRelation,
    VerificationStatus,
)


def _item(*, client_ref: str = "fact-1") -> ProposedEvidenceItem:
    return ProposedEvidenceItem(
        client_ref=client_ref,
        source_id=uuid4(),
        source_version_id=uuid4(),
        statement="The customer requested a refund.",
        claim_type=EvidenceClaimType.FACT_CLAIM,
        verification_status_proposal=VerificationStatus.UNVERIFIED,
        materiality_proposal=Materiality.MEDIUM,
        locator=EvidenceLocator(page_number=1),
    )


def test_untrusted_changeset_rejects_model_supplied_scope_fields() -> None:
    with pytest.raises(ValidationError):
        ProposedEvidenceChangeSet.model_validate(
            {
                "schema_version": "1",
                "proposal_id": str(uuid4()),
                "tenant_id": str(uuid4()),
                "items": [],
            }
        )


def test_proposal_validation_rejects_duplicate_client_references() -> None:
    changeset = ProposedEvidenceChangeSet(
        schema_version="1",
        proposal_id=uuid4(),
        items=(_item(), _item()),
    )

    with pytest.raises(EvidenceProposalError, match="client_ref"):
        EvidenceProposalService().validate(changeset)


def test_proposal_validation_requires_each_relation_endpoint_to_be_unambiguous() -> None:
    changeset = ProposedEvidenceChangeSet(
        schema_version="1",
        proposal_id=uuid4(),
        items=(_item(),),
        relations=(
            ProposedEvidenceRelation(
                relation_type="supports",
                from_client_ref="fact-1",
                from_evidence_id=uuid4(),
                to_evidence_id=uuid4(),
                reason_code="derived_support",
            ),
        ),
    )

    with pytest.raises(EvidenceProposalError, match="exactly one"):
        EvidenceProposalService().validate(changeset)
