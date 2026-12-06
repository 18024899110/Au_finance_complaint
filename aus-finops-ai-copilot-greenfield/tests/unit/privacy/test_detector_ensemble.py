from uuid import uuid4

import pytest

from packages.privacy.australian_identifiers import AustralianIdentifierRecognizer
from packages.privacy.detector import HybridPrivacyDetector
from packages.schemas.experience import (
    MinimizedExperienceInput,
    PrivacyDetectorPolicy,
    PrivacyFinding,
)


class _Ner:
    def __init__(self) -> None:
        self.masked_text = ""

    async def detect_entities(self, *, masked_text: str) -> tuple[PrivacyFinding, ...]:
        self.masked_text = masked_text
        return ()


@pytest.mark.asyncio
async def test_ner_receives_masked_projection_and_critical_is_blocked() -> None:
    ner = _Ner()
    detector = HybridPrivacyDetector(
        recognizer=AustralianIdentifierRecognizer(fingerprint_key=b"k" * 32), local_ner=ner
    )
    result = await detector.detect(
        minimized_input=MinimizedExperienceInput(
            snapshot_id=uuid4(),
            structured_case_categories={"contact": "jane@example.com"},
            verified_fact_statements=("TFN 123 456 789",),
            final_outcome_category="resolved",
            necessary_approved_draft_sections=(),
            compliance_categories=(),
            historical_policy_refs=(),
        ),
        policy=PrivacyDetectorPolicy(
            policy_version_id=uuid4(),
            deterministic_ruleset_hash="a" * 64,
            local_ner_bundle_hash="b" * 64,
            hard_block_categories=("tfn",),
        ),
    )
    assert result.hard_blocked is True
    assert "jane@example.com" not in ner.masked_text
