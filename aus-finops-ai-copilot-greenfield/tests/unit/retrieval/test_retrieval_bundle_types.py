from uuid import uuid4

import pytest
from pydantic import ValidationError

from packages.schemas.retrieval_bundle_types import (
    QueryAttemptKind,
    RetrievalAttemptRef,
    RetrievalBundleRef,
)
from packages.schemas.retrieval_types import RetrievalPurpose


def _attempt(*, number: int, kind: QueryAttemptKind, parent: bool) -> RetrievalAttemptRef:
    return RetrievalAttemptRef(
        attempt_id=uuid4(),
        kind=kind,
        attempt_number=number,
        parent_attempt_id=uuid4() if parent else None,
        query_fingerprint="f" * 64,
        fingerprint_key_version="v1",
        canonicalization_version="v1",
        rewrite_reason_code="coverage_gap" if parent else None,
    )


def test_attempt_provenance_is_limited_to_original_and_one_controlled_rewrite() -> None:
    original = _attempt(number=1, kind=QueryAttemptKind.ORIGINAL, parent=False)
    rewrite = _attempt(number=2, kind=QueryAttemptKind.CONTROLLED_REWRITE, parent=True)

    assert original.rewrite_reason_code is None
    assert rewrite.rewrite_reason_code == "coverage_gap"

    with pytest.raises(ValidationError):
        _attempt(number=1, kind=QueryAttemptKind.CONTROLLED_REWRITE, parent=False)
    with pytest.raises(ValidationError):
        _attempt(number=2, kind=QueryAttemptKind.CONTROLLED_REWRITE, parent=False)


def test_bundle_is_reference_only_and_strict() -> None:
    bundle = RetrievalBundleRef(
        bundle_id=uuid4(),
        tenant_id=uuid4(),
        case_id=uuid4(),
        run_id=uuid4(),
        turn_id=uuid4(),
        purpose=RetrievalPurpose.POLICY_ISSUE,
        input_fingerprint="f" * 64,
        request_signature="s" * 64,
        attempts=(_attempt(number=1, kind=QueryAttemptKind.ORIGINAL, parent=False),),
        selected_chunk_ids=(uuid4(),),
        embedding_config_version="embedding-v1",
        retrieval_config_version="retrieval-v1",
        integrity_hash="i" * 64,
    )

    assert "query_text" not in RetrievalBundleRef.model_fields
    assert "canonical_text" not in RetrievalBundleRef.model_fields
    with pytest.raises(ValidationError):
        RetrievalBundleRef.model_validate(bundle.model_dump() | {"query_text": "must not persist"})
