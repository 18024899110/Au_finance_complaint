import pytest
from pydantic import ValidationError

from apps.api.app.domain.evidence.rules import apply_evidence_floors
from packages.schemas.attachment_types import ExtractionQuality
from packages.schemas.evidence_types import (
    EvidenceClaimType,
    EvidenceLocator,
    Materiality,
    VerificationStatus,
)


def test_low_confidence_ocr_cannot_verify_high_materiality_item() -> None:
    result = apply_evidence_floors(
        source_quality=ExtractionQuality.LOW_CONFIDENCE_OCR,
        claim_type=EvidenceClaimType.FACT_CLAIM,
        proposed_verification=VerificationStatus.VERIFIED,
        proposed_materiality=Materiality.HIGH,
    )

    assert result.verification_status is VerificationStatus.UNVERIFIED
    assert result.materiality is Materiality.HIGH
    assert result.requires_human_review is True


def test_normal_quality_preserves_a_valid_proposal() -> None:
    result = apply_evidence_floors(
        source_quality=ExtractionQuality.NORMAL,
        claim_type=EvidenceClaimType.FACT_CLAIM,
        proposed_verification=VerificationStatus.VERIFIED,
        proposed_materiality=Materiality.MEDIUM,
    )

    assert result.verification_status is VerificationStatus.VERIFIED
    assert result.materiality is Materiality.MEDIUM
    assert result.requires_human_review is False


def test_locator_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        EvidenceLocator.model_validate({"page_number": 1, "word_confidence": 0.7})
