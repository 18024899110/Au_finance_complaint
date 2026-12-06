from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from packages.schemas.policy_types import (
    ClaimedOfficialSyncJob,
    OfficialSnapshotDecision,
    OfficialSnapshotRef,
    OfficialSourceStatus,
    PolicyActivationStatus,
    PolicyApplicability,
    PolicyApprovalStatus,
    PolicyCorpusKind,
    PolicyVersionRef,
    SyncClaimRejected,
)


def test_policy_status_contracts_preserve_approval_and_activation_separation() -> None:
    assert set(PolicyApprovalStatus) == {
        PolicyApprovalStatus.NOT_SUBMITTED,
        PolicyApprovalStatus.PENDING_REVIEW,
        PolicyApprovalStatus.APPROVED,
        PolicyApprovalStatus.REJECTED,
    }
    assert PolicyActivationStatus.PENDING_INDEX.value == "pending_index"
    assert PolicyActivationStatus.ACTIVE.value == "active"
    assert PolicyCorpusKind.TENANT_POLICY.value == "tenant_policy"
    assert PolicyCorpusKind.OFFICIAL_POLICY.value == "official_policy"
    assert OfficialSourceStatus.PENDING_APPROVAL.value == "pending_approval"
    assert OfficialSnapshotDecision.MANUAL_REVIEW_REQUIRED.value == "manual_review_required"


def test_policy_version_reference_accepts_approved_pending_index_version() -> None:
    applicability = PolicyApplicability(
        product_area="deposits",
        jurisdiction="AU",
        effective_from=date(2026, 1, 1),
    )

    reference = PolicyVersionRef(
        policy_id=uuid4(),
        source_id=uuid4(),
        source_version_id=uuid4(),
        approval_status=PolicyApprovalStatus.APPROVED,
        activation_status=PolicyActivationStatus.PENDING_INDEX,
        applicability=applicability,
        version=1,
    )

    assert reference.approval_status is PolicyApprovalStatus.APPROVED
    assert reference.activation_status is PolicyActivationStatus.PENDING_INDEX
    assert reference.applicability is applicability


def test_policy_contracts_are_strict_and_versioned() -> None:
    with pytest.raises(ValidationError):
        PolicyApplicability.model_validate(
            {
                "product_area": "deposits",
                "jurisdiction": "AU",
                "effective_from": "2026-01-01",
                "unexpected": "field",
            }
        )

    with pytest.raises(ValidationError):
        OfficialSnapshotRef(
            snapshot_id=uuid4(),
            source_id=uuid4(),
            source_version_id=uuid4(),
            authority="ASIC",
            jurisdiction="AU",
            snapshot_version=0,
            effective_from=date(2026, 1, 1),
            approval_status=PolicyApprovalStatus.APPROVED,
            activation_status=PolicyActivationStatus.ACTIVE,
            version=1,
        )


def test_official_sync_claim_contracts_are_typed_and_exhaustive() -> None:
    claim = ClaimedOfficialSyncJob(
        sync_job_id=uuid4(),
        source_id=uuid4(),
        source_config_version="allowlist-v1",
        lease_owner="official-sync-worker",
        lease_token=uuid4(),
        lease_expires_at=datetime(2026, 8, 17, tzinfo=UTC),
        attempt_number=1,
        version=2,
    )
    rejection = SyncClaimRejected(sync_job_id=claim.sync_job_id, reason="already_claimed")

    assert claim.attempt_number == 1
    assert rejection.reason == "already_claimed"

    with pytest.raises(ValidationError):
        SyncClaimRejected(sync_job_id=claim.sync_job_id, reason="retry_later")
