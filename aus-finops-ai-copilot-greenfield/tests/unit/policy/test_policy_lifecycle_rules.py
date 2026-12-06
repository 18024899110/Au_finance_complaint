from uuid import uuid4

import pytest

from apps.api.app.domain.policy.approval_rules import (
    PolicyApprovalDenied,
    decide_official_snapshot_automation,
    require_independent_policy_approval,
    require_legacy_reprocess,
)
from apps.api.app.domain.policy.state_machines import (
    IllegalPolicyActivationTransition,
    transition_policy_activation,
)
from packages.schemas.policy_types import (
    OfficialSnapshotDecision,
    PolicyActivationStatus,
)


def test_activation_requires_verified_manifest_and_preserves_active_version_until_switch() -> None:
    source_version_id = uuid4()
    with pytest.raises(IllegalPolicyActivationTransition):
        transition_policy_activation(
            current=PolicyActivationStatus.PENDING_INDEX,
            target=PolicyActivationStatus.ACTIVE,
            source_version_id=source_version_id,
            reason_code="index_verified",
        )

    assert (
        transition_policy_activation(
            current=PolicyActivationStatus.PENDING_INDEX,
            target=PolicyActivationStatus.ACTIVE,
            source_version_id=source_version_id,
            verified_source_manifest_id=uuid4(),
            reason_code="index_verified",
        )
        is PolicyActivationStatus.ACTIVE
    )
    assert (
        transition_policy_activation(
            current=PolicyActivationStatus.ACTIVE,
            target=PolicyActivationStatus.SUPERSEDED,
            source_version_id=source_version_id,
            reason_code="replaced_by_verified_version",
        )
        is PolicyActivationStatus.SUPERSEDED
    )


def test_policy_approval_reprocess_and_official_decision_fail_closed() -> None:
    user_id = uuid4()
    with pytest.raises(PolicyApprovalDenied):
        require_independent_policy_approval(uploader_id=user_id, reviewer_id=user_id)
    with pytest.raises(PolicyApprovalDenied):
        require_legacy_reprocess(current=PolicyActivationStatus.ACTIVE)

    require_legacy_reprocess(current=PolicyActivationStatus.LEGACY_REFERENCE)
    assert decide_official_snapshot_automation() is OfficialSnapshotDecision.MANUAL_REVIEW_REQUIRED
