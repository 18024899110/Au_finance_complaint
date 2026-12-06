from uuid import uuid4

import pytest
from pydantic import ValidationError

from packages.schemas.experience import (
    ExperienceAgentPurpose,
    ExperienceLifecycleStatus,
    ExperienceSearchRequest,
    ExperienceVersionRef,
    PrivacyFinding,
    PrivacyRiskLevel,
)


def test_experience_reference_is_frozen_and_rejects_extra_fields() -> None:
    ref = ExperienceVersionRef(
        experience_id=uuid4(),
        version_id=uuid4(),
        version_no=1,
        content_hash="a" * 64,
        lifecycle_status=ExperienceLifecycleStatus.PUBLISHED,
    )
    with pytest.raises((ValidationError, TypeError)):
        ref.version_no = 2  # type: ignore[misc]
    with pytest.raises(ValidationError):
        ExperienceVersionRef.model_validate({**ref.model_dump(), "source_case_id": uuid4()})


def test_search_request_has_no_trusted_scope_or_raw_query_fields() -> None:
    request = ExperienceSearchRequest(
        product_category="cards",
        issue_types=("fee_dispute",),
        generalized_fact_codes=("relative_time:recent",),
        generalized_amount_bands=("medium",),
        relative_time_codes=("within_month",),
        task_purpose=ExperienceAgentPurpose.CASE_QA,
    )
    assert "tenant_id" not in request.model_dump()
    assert "query" not in request.model_dump()
    with pytest.raises(ValidationError):
        ExperienceSearchRequest.model_validate({**request.model_dump(), "query": "raw complaint"})


def test_high_and_critical_findings_can_be_hard_blocked() -> None:
    finding = PrivacyFinding(
        finding_id=uuid4(),
        category="account_number",
        location_code="facts.0",
        severity=PrivacyRiskLevel.CRITICAL,
        hard_block=True,
        value_fingerprint="b" * 64,
    )
    assert finding.hard_block is True
