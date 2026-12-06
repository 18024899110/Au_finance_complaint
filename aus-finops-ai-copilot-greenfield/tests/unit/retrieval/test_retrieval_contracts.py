from uuid import uuid4

import pytest
from pydantic import ValidationError

from packages.schemas.retrieval_bundle_types import (
    QueryAttemptKind,
    RetrievalAttemptRef,
    RetrievalBundleRef,
)
from packages.schemas.retrieval_types import (
    CandidateDropReason,
    CandidateValidationRecord,
    PolicyIssueQuery,
    RetrievalDomain,
    RetrievalPurpose,
    ScoreAvailability,
    ScoreObservation,
    TrustedRetrievalScope,
)


def _attempt_one() -> RetrievalAttemptRef:
    return RetrievalAttemptRef(
        attempt_id=uuid4(),
        kind=QueryAttemptKind.ORIGINAL,
        attempt_number=1,
        parent_attempt_id=None,
        query_fingerprint="hmac-v1",
        fingerprint_key_version="key-v1",
        canonicalization_version="canonical-v1",
        rewrite_reason_code=None,
    )


def test_score_observation_requires_value_only_when_exposed() -> None:
    assert ScoreObservation(availability=ScoreAvailability.VALUE, value=0.9).value == 0.9
    assert ScoreObservation(availability=ScoreAvailability.NOT_EXPOSED).value is None

    with pytest.raises(ValidationError, match="availability=value"):
        ScoreObservation(availability=ScoreAvailability.VALUE)
    with pytest.raises(ValidationError, match="availability=value"):
        ScoreObservation(availability=ScoreAvailability.NOT_COLLECTED, value=0.9)


def test_trusted_scope_requires_explicit_domains_and_rejects_extra_fields() -> None:
    scope = TrustedRetrievalScope(
        tenant_id=uuid4(),
        case_id=uuid4(),
        run_id=uuid4(),
        turn_id=uuid4(),
        actor_id=uuid4(),
        agent_name="policy_agent",
        tool_name="retrieve_policy",
        allowed_domains=frozenset({RetrievalDomain.TENANT_POLICY}),
        authorization_policy_version="rbac-v1",
    )
    assert scope.allowed_domains == frozenset({RetrievalDomain.TENANT_POLICY})

    with pytest.raises(ValidationError):
        TrustedRetrievalScope.model_validate(scope.model_dump() | {"top_k": 10})
    with pytest.raises(ValidationError):
        TrustedRetrievalScope.model_validate(scope.model_dump() | {"allowed_domains": []})


@pytest.mark.parametrize(
    "payload",
    [
        {"attempt_number": 1, "parent_attempt_id": uuid4()},
        {"attempt_number": 1, "rewrite_reason_code": "coverage_gap"},
        {"attempt_number": 2},
        {"attempt_number": 2, "parent_attempt_id": uuid4()},
    ],
)
def test_policy_query_enforces_two_attempt_provenance(payload: dict[str, object]) -> None:
    base: dict[str, object] = {
        "issue_id": uuid4(),
        "query_text": "Which policy applies?",
        "product_area": "cards",
        "jurisdiction": "AU",
        "applicability_date": "2026-08-17",
    }
    with pytest.raises(ValidationError):
        PolicyIssueQuery.model_validate(base | payload)


def test_policy_query_accepts_controlled_second_attempt() -> None:
    query = PolicyIssueQuery(
        issue_id=uuid4(),
        query_text="Which policy applies?",
        product_area="cards",
        jurisdiction="AU",
        applicability_date="2026-08-17",
        attempt_number=2,
        parent_attempt_id=uuid4(),
        rewrite_reason_code="missing_applicable_policy",
    )

    assert query.attempt_number == 2


def test_bundle_references_fingerprints_but_rejects_raw_query_fields() -> None:
    attempt = _attempt_one()
    bundle = RetrievalBundleRef(
        bundle_id=uuid4(),
        tenant_id=uuid4(),
        case_id=uuid4(),
        run_id=uuid4(),
        turn_id=uuid4(),
        purpose=RetrievalPurpose.POLICY_ISSUE,
        input_fingerprint="input-hmac-v1",
        request_signature="signature-v1",
        attempts=(attempt,),
        selected_chunk_ids=(),
        embedding_config_version="embedding-config-v1",
        retrieval_config_version="retrieval-config-v1",
        integrity_hash="integrity-v1",
    )
    assert "query_text" not in RetrievalBundleRef.model_fields

    with pytest.raises(ValidationError):
        RetrievalBundleRef.model_validate(bundle.model_dump() | {"query_text": "do not persist"})


def test_bundle_second_attempt_must_have_first_attempt_as_parent() -> None:
    attempt_one = _attempt_one()
    attempt_two = RetrievalAttemptRef(
        attempt_id=uuid4(),
        kind=QueryAttemptKind.CONTROLLED_REWRITE,
        attempt_number=2,
        parent_attempt_id=uuid4(),
        query_fingerprint="rewrite-hmac-v1",
        fingerprint_key_version="key-v1",
        canonicalization_version="canonical-v1",
        rewrite_reason_code="missing_applicable_policy",
    )
    payload: dict[str, object] = {
        "bundle_id": uuid4(),
        "tenant_id": uuid4(),
        "case_id": uuid4(),
        "run_id": uuid4(),
        "turn_id": uuid4(),
        "purpose": RetrievalPurpose.POLICY_ISSUE,
        "input_fingerprint": "input-hmac-v1",
        "request_signature": "signature-v1",
        "attempts": (attempt_one, attempt_two),
        "selected_chunk_ids": (),
        "embedding_config_version": "embedding-config-v1",
        "retrieval_config_version": "retrieval-config-v1",
        "integrity_hash": "integrity-v1",
    }

    with pytest.raises(ValidationError, match="parented"):
        RetrievalBundleRef.model_validate(payload)


def test_candidate_validation_requires_a_reason_for_rejection_only() -> None:
    accepted = CandidateValidationRecord(
        entity_id="entity-1",
        accepted=True,
        drop_reason=None,
        authoritative_source_version_id=uuid4(),
        authoritative_content_hash="hash",
    )
    assert accepted.accepted is True

    with pytest.raises(ValidationError, match="drop reason"):
        CandidateValidationRecord(
            entity_id="entity-1",
            accepted=False,
            drop_reason=None,
            authoritative_source_version_id=None,
            authoritative_content_hash=None,
        )
    with pytest.raises(ValidationError, match="drop reason"):
        CandidateValidationRecord(
            entity_id="entity-1",
            accepted=True,
            drop_reason=CandidateDropReason.WRONG_TENANT,
            authoritative_source_version_id=uuid4(),
            authoritative_content_hash="hash",
        )
