from uuid import uuid4

import pytest
from pydantic import ValidationError

from apps.api.app.domain.drafts.types import CitationRole, DraftLifecycleStatus, DraftOrigin
from packages.schemas.agent_output_types import ComplianceAgentProposal, DraftAgentProposal
from packages.schemas.compliance import (
    ComplianceEvaluationRef,
    ComplianceStatus,
    DraftReviewResolution,
    DraftReviewTaskStatus,
    DraftReviewTaskType,
    FindingDisposition,
    FindingSeverity,
)
from packages.schemas.drafts import (
    BasisFreshnessResult,
    DraftBasisSnapshotRef,
    DraftContentCapabilities,
    DraftSectionView,
    DraftVersionRef,
    DraftView,
    ExportFormat,
    ExportJobStatus,
)


def test_draft_and_compliance_vocabularies_are_closed_and_exact() -> None:
    assert {member.value for member in DraftOrigin} == {
        "agent_generated",
        "human_edited",
        "repaired",
    }
    assert {member.value for member in DraftLifecycleStatus} == {
        "generated",
        "validating",
        "requires_human_review",
        "passed",
        "approval_pending",
        "approved",
        "blocked",
        "superseded",
    }
    assert {member.value for member in CitationRole} == {"fact", "policy"}
    assert {member.value for member in ComplianceStatus} == {
        "running",
        "requires_human_review",
        "passed",
        "blocked",
    }
    assert {member.value for member in FindingSeverity} == {"low", "medium", "high", "critical"}
    assert {member.value for member in FindingDisposition} == {
        "accepted_reviewable_risk",
        "remediated_by_new_draft",
        "rejected",
    }
    assert {member.value for member in DraftReviewTaskType} == {
        "fact_conflict",
        "policy_gap",
        "reviewable_finding",
        "final_approval",
    }
    assert {member.value for member in DraftReviewTaskStatus} == {
        "open",
        "assigned",
        "in_review",
        "resolved",
        "cancelled",
        "superseded",
    }
    assert {member.value for member in DraftReviewResolution} == {
        "provide_domain_input",
        "request_revision",
        "accept_reviewable_risk",
        "reject_draft",
    }
    assert {member.value for member in ExportFormat} == {"docx", "pdf"}
    assert {member.value for member in ExportJobStatus} == {
        "pending",
        "processing",
        "retry_pending",
        "completed",
        "failed",
        "cancelled",
        "blocked",
    }


def test_reference_contracts_are_frozen_extra_forbid_and_deterministic() -> None:
    version = DraftVersionRef(
        draft_version_id=uuid4(), version_no=1, content_hash="a" * 64, state_version=1
    )
    basis = DraftBasisSnapshotRef(
        snapshot_id=uuid4(),
        snapshot_hash="b" * 64,
        case_version=1,
        fact_evidence_count=2,
        policy_evidence_count=3,
    )
    view = DraftView(
        version=version,
        origin=DraftOrigin.AGENT_GENERATED,
        parent_version_id=None,
        basis=basis,
        sections=(
            DraftSectionView(
                section_id=uuid4(),
                section_key="outcome",
                ordinal=1,
                heading_key="outcome",
                text="We will investigate the complaint.",
                text_hash="c" * 64,
            ),
        ),
        capabilities=DraftContentCapabilities(
            can_copy=False,
            can_download=False,
            can_export=False,
            denial_reason_codes=("approval_required",),
        ),
    )

    assert view.model_dump_json() == DraftView.model_validate_json(view.model_dump_json()).model_dump_json()
    with pytest.raises(ValidationError):
        DraftVersionRef.model_validate({**version.model_dump(), "tenant_id": str(uuid4())})


def test_reference_dtos_do_not_contain_raw_draft_content_or_scope() -> None:
    reference_types = (DraftVersionRef, DraftBasisSnapshotRef, ComplianceEvaluationRef)
    forbidden = {"canonical_content", "text", "tenant_id", "case_id", "run_id", "actor_id"}

    for reference_type in reference_types:
        assert not forbidden.intersection(reference_type.model_fields)


def test_agent_proposals_cannot_claim_trusted_scope_or_approval() -> None:
    forbidden = {"tenant_id", "case_id", "run_id", "actor_id", "approval_status", "approved_by"}

    for proposal_type in (DraftAgentProposal, ComplianceAgentProposal):
        assert not forbidden.intersection(proposal_type.model_fields)


def test_freshness_contract_is_reference_only() -> None:
    result = BasisFreshnessResult(
        fresh=False,
        reason_codes=("evidence_changed",),
        current_case_version=3,
        changed_evidence_ids=(uuid4(),),
    )

    assert result.changed_evidence_ids
