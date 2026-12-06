from datetime import UTC, datetime
from uuid import uuid4

from apps.api.app.domain.historical_experience.eligibility import evaluate_experience_eligibility
from packages.schemas.experience import CaseEligibilitySnapshot, TenantExperienceFeatureConfigRef


def _case(**overrides: object) -> CaseEligibilitySnapshot:
    values: dict[str, object] = {
        "tenant_id": uuid4(),
        "case_id": uuid4(),
        "case_version": 1,
        "case_status": "closed",
        "final_outcome_code": "resolved",
        "approved_draft_version_id": uuid4(),
        "approved_draft_content_hash": "a" * 64,
        "compliance_evaluation_id": uuid4(),
        "compliance_passed": True,
        "approval_current": True,
        "has_reopen_or_appeal": False,
        "has_reinvestigation": False,
        "has_legal_hold": False,
        "is_quarantined": False,
        "is_excluded": False,
    }
    values.update(overrides)
    return CaseEligibilitySnapshot(**values)


def _config(**overrides: object) -> TenantExperienceFeatureConfigRef:
    values: dict[str, object] = {
        "tenant_id": uuid4(),
        "config_version_id": uuid4(),
        "enabled": True,
        "kill_switch_active": False,
        "cooling_off_policy_id": uuid4(),
    }
    values.update(overrides)
    return TenantExperienceFeatureConfigRef(**values)


def test_inactivity_does_not_qualify_and_missing_cooling_policy_blocks() -> None:
    result = evaluate_experience_eligibility(
        case_snapshot=_case(case_status="open"),
        feature_config=_config(cooling_off_policy_id=None),
        now=datetime.now(UTC),
    )
    assert result.eligible is False
    assert "case_not_formally_closed" in result.reason_codes
    assert "cooling_off_policy_not_approved" in result.reason_codes


def test_valid_snapshot_binds_config_without_inventing_delay() -> None:
    now = datetime.now(UTC)
    result = evaluate_experience_eligibility(
        case_snapshot=_case(), feature_config=_config(), now=now
    )
    assert result.eligible is True
    assert result.available_at == now
    assert result.bound_config_version_id is not None
