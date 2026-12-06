from apps.api.app.models.retrieval_bundle import (
    RetrievalAttempt,
    RetrievalBundle,
    RetrievalCandidate,
    RetrievalCandidateValidation,
    RetrievalSelection,
)
from apps.api.app.models.search_collection import (
    SearchAliasActivation,
    SearchCollectionHealthEvent,
    SearchCollectionVersion,
)


def test_retrieval_models_are_reference_only() -> None:
    tables = (
        RetrievalBundle,
        RetrievalAttempt,
        RetrievalCandidate,
        RetrievalCandidateValidation,
        RetrievalSelection,
    )
    forbidden = {"query_text", "canonical_text", "search_text", "dense_vector", "bm25_vector"}

    assert {model.__tablename__ for model in tables} == {
        "retrieval_bundles",
        "retrieval_attempts",
        "retrieval_candidates",
        "retrieval_candidate_validations",
        "retrieval_selections",
    }
    assert all(forbidden.isdisjoint(model.__table__.c.keys()) for model in tables)
    assert {"input_fingerprint", "request_signature", "integrity_hash"}.issubset(
        RetrievalBundle.__table__.c.keys()
    )


def test_collection_governance_records_proofs_not_collection_content() -> None:
    versions = SearchCollectionVersion.__table__.c.keys()
    activations = SearchAliasActivation.__table__.c.keys()
    events = SearchCollectionHealthEvent.__table__.c.keys()

    assert {"family", "physical_collection", "gold_set_report_ref", "health_status"}.issubset(
        versions
    )
    assert {"first_approver_user_id", "second_approver_user_id", "hard_gate_snapshot_hash"}.issubset(
        activations
    )
    assert {"family", "health_status", "reason_code", "observation"}.issubset(events)
    assert "search_text" not in versions
