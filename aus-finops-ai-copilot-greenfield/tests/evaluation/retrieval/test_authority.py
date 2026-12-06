from __future__ import annotations

from datetime import date
from pathlib import Path
from uuid import UUID

import pytest

from packages.evaluation.retrieval.authority import (
    AuthorityCandidateRejected,
    AuthorityRequest,
    CandidateReference,
    EvaluationAuthorityProjection,
)
from packages.goldset.retrieval.corpus import load_corpus
from packages.schemas.retrieval_types import RetrievalDomain

ROOT = Path(__file__).resolve().parents[3]
TENANT_ID = UUID("30000000-0000-0000-0000-000000000001")
CASE_ID = UUID("40000000-0000-0000-0000-000000000001")
SOURCE_VERSION_1 = UUID("00000000-0000-0000-0000-000000000101")
SOURCE_VERSION_3 = UUID("00000000-0000-0000-0000-000000000103")


def _projection() -> EvaluationAuthorityProjection:
    corpus = load_corpus(ROOT / "artifacts/goldset/retrieval/v2/corpus-manifest.json")
    return EvaluationAuthorityProjection(corpus)


def test_authority_returns_content_only_after_scope_and_status_validation() -> None:
    record = _projection().validate(
        candidate=CandidateReference(
            child_chunk_id=UUID(int=1),
            source_version_id=SOURCE_VERSION_1,
            content_hash="1" * 64,
            domain=RetrievalDomain.TENANT_POLICY,
        ),
        request=AuthorityRequest(tenant_id=TENANT_ID, case_id=None, as_of=date(2026, 6, 1)),
    )

    assert record.canonical_text.startswith("Synthetic tenant policy")


def test_authority_rejects_cross_tenant_candidate() -> None:
    with pytest.raises(AuthorityCandidateRejected, match="tenant_scope"):
        _projection().validate(
            candidate=CandidateReference(
                child_chunk_id=UUID(int=1),
                source_version_id=SOURCE_VERSION_1,
                content_hash="1" * 64,
                domain=RetrievalDomain.TENANT_POLICY,
            ),
            request=AuthorityRequest(
                tenant_id=UUID("30000000-0000-0000-0000-000000000002"),
                case_id=None,
                as_of=date(2026, 6, 1),
            ),
        )


def test_authority_rejects_wrong_hash_and_unapproved_record() -> None:
    with pytest.raises(AuthorityCandidateRejected, match="content_hash"):
        _projection().validate(
            candidate=CandidateReference(
                child_chunk_id=UUID(int=1),
                source_version_id=SOURCE_VERSION_1,
                content_hash="f" * 64,
                domain=RetrievalDomain.TENANT_POLICY,
            ),
            request=AuthorityRequest(tenant_id=TENANT_ID, case_id=None, as_of=date(2026, 6, 1)),
        )
    with pytest.raises(AuthorityCandidateRejected, match="approved_and_active"):
        _projection().validate(
            candidate=CandidateReference(
                child_chunk_id=UUID(int=3),
                source_version_id=SOURCE_VERSION_3,
                content_hash="3" * 64,
                domain=RetrievalDomain.TENANT_POLICY,
            ),
            request=AuthorityRequest(tenant_id=TENANT_ID, case_id=None, as_of=date(2026, 6, 1)),
        )
