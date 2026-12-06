from uuid import uuid4

import pytest

from packages.privacy.australian_identifiers import AustralianIdentifierRecognizer
from packages.privacy.detector import HybridPrivacyDetector, PrivacyDetectorUnavailable
from packages.schemas.experience import MinimizedExperienceInput, PrivacyDetectorPolicy


@pytest.mark.asyncio
async def test_missing_local_ner_fails_closed() -> None:
    detector = HybridPrivacyDetector(
        recognizer=AustralianIdentifierRecognizer(fingerprint_key=b"k" * 32), local_ner=None
    )
    with pytest.raises(PrivacyDetectorUnavailable):
        await detector.detect(
            minimized_input=MinimizedExperienceInput(
                snapshot_id=uuid4(),
                structured_case_categories={},
                verified_fact_statements=(),
                final_outcome_category="resolved",
                necessary_approved_draft_sections=(),
                compliance_categories=(),
                historical_policy_refs=(),
            ),
            policy=PrivacyDetectorPolicy(
                policy_version_id=uuid4(),
                deterministic_ruleset_hash="a" * 64,
                local_ner_bundle_hash="b" * 64,
                hard_block_categories=(),
            ),
        )
