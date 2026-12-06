"""Evaluation-only authority validation before Milvus candidates reach scoring/context."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from packages.goldset.retrieval.corpus import RetrievalCorpus, RetrievalCorpusRecord
from packages.schemas.retrieval_types import RetrievalDomain


class AuthorityCandidateRejected(ValueError):
    """A Milvus candidate does not match the evaluation authority projection."""


@dataclass(frozen=True, slots=True)
class CandidateReference:
    """Metadata returned by Milvus; the content hash is checked against authority."""

    child_chunk_id: UUID
    source_version_id: UUID
    content_hash: str
    domain: RetrievalDomain


@dataclass(frozen=True, slots=True)
class AuthorityRequest:
    tenant_id: UUID | None
    case_id: UUID | None
    as_of: date


class EvaluationAuthorityProjection:
    """Read-only stand-in for PostgreSQL authority rows used by isolated Gold Set runs."""

    def __init__(self, corpus: RetrievalCorpus) -> None:
        self._records = corpus.by_chunk_id()

    def validate(
        self, *, candidate: CandidateReference, request: AuthorityRequest
    ) -> RetrievalCorpusRecord:
        record = self._records.get(candidate.child_chunk_id)
        if record is None:
            raise AuthorityCandidateRejected("candidate_not_in_authority_projection")
        if record.domain is not candidate.domain:
            raise AuthorityCandidateRejected("candidate_domain_mismatch")
        if record.source_version_id != candidate.source_version_id:
            raise AuthorityCandidateRejected("candidate_source_version_mismatch")
        if record.content_hash != candidate.content_hash:
            raise AuthorityCandidateRejected("candidate_content_hash_mismatch")
        if record.approval_status != "approved" or record.activation_status != "active":
            raise AuthorityCandidateRejected("candidate_not_approved_and_active")
        if record.index_visibility != "searchable" or record.lifecycle_status != "active":
            raise AuthorityCandidateRejected("candidate_not_searchable")
        if date.fromisoformat(record.effective_from) > request.as_of:
            raise AuthorityCandidateRejected("candidate_not_effective")
        if record.effective_to is not None and date.fromisoformat(record.effective_to) < request.as_of:
            raise AuthorityCandidateRejected("candidate_expired")
        self._validate_scope(record=record, request=request)
        return record

    @staticmethod
    def _validate_scope(*, record: RetrievalCorpusRecord, request: AuthorityRequest) -> None:
        if record.domain is RetrievalDomain.OFFICIAL_POLICY:
            if request.case_id is not None:
                raise AuthorityCandidateRejected("official_query_cannot_have_case_scope")
            return
        if request.tenant_id is None or record.tenant_id != request.tenant_id:
            raise AuthorityCandidateRejected("tenant_scope_mismatch")
        if record.domain is RetrievalDomain.CASE_ATTACHMENT and record.case_id != request.case_id:
            raise AuthorityCandidateRejected("case_scope_mismatch")
