"""Reference-only PostgreSQL retrieval audit records."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now().astimezone()


def _uuid(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), default=uuid4, primary_key=primary_key)


class RetrievalBundle(Base):
    __tablename__ = "retrieval_bundles"

    bundle_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.tenant_id"), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    turn_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    # Policy Bundles are tied to one structured issue so an Agent cannot reuse a
    # finalized Bundle produced for another issue in the same Run.
    policy_issue_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    purpose: Mapped[str] = mapped_column(String(64), nullable=False)
    input_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    fingerprint_key_version: Mapped[str] = mapped_column(String(128), nullable=False)
    request_signature: Mapped[str] = mapped_column(String(128), nullable=False)
    authorization_policy_version: Mapped[str] = mapped_column(String(128), nullable=False)
    logical_collections: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False)
    physical_collections: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False)
    health_snapshot: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    embedding_config_version: Mapped[str] = mapped_column(String(128), nullable=False)
    retrieval_config_version: Mapped[str] = mapped_column(String(128), nullable=False)
    integrity_hash: Mapped[str | None] = mapped_column(String(64))
    finalized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RetrievalAttempt(Base):
    __tablename__ = "retrieval_attempts"

    attempt_id: Mapped[UUID] = _uuid(primary_key=True)
    bundle_id: Mapped[UUID] = mapped_column(ForeignKey("retrieval_bundles.bundle_id"), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    parent_attempt_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    query_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    fingerprint_key_version: Mapped[str] = mapped_column(String(128), nullable=False)
    canonicalization_version: Mapped[str] = mapped_column(String(128), nullable=False)
    rewrite_reason_code: Mapped[str | None] = mapped_column(String(64))
    route_provenance: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    timing_metadata: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RetrievalCandidate(Base):
    __tablename__ = "retrieval_candidates"

    candidate_id: Mapped[UUID] = _uuid(primary_key=True)
    attempt_id: Mapped[UUID] = mapped_column(ForeignKey("retrieval_attempts.attempt_id"), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    chunk_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    parent_chunk_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    fused_rank: Mapped[int] = mapped_column(Integer, nullable=False)
    score_observations: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    physical_collection: Mapped[str] = mapped_column(String(256), nullable=False)
    embedding_config_version: Mapped[str] = mapped_column(String(128), nullable=False)
    retrieval_config_version: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RetrievalCandidateValidation(Base):
    __tablename__ = "retrieval_candidate_validations"

    validation_id: Mapped[UUID] = _uuid(primary_key=True)
    candidate_id: Mapped[UUID] = mapped_column(
        ForeignKey("retrieval_candidates.candidate_id"), nullable=False
    )
    accepted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    drop_reason: Mapped[str | None] = mapped_column(String(64))
    authoritative_source_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    authoritative_content_hash: Mapped[str | None] = mapped_column(String(64))
    validation_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RetrievalSelection(Base):
    __tablename__ = "retrieval_selections"

    selection_id: Mapped[UUID] = _uuid(primary_key=True)
    bundle_id: Mapped[UUID] = mapped_column(ForeignKey("retrieval_bundles.bundle_id"), nullable=False)
    candidate_id: Mapped[UUID] = mapped_column(
        ForeignKey("retrieval_candidates.candidate_id"), nullable=False
    )
    child_chunk_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    parent_chunk_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    neighbor_chunk_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    rerank_observation: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    coverage_role: Mapped[str] = mapped_column(String(64), nullable=False)
    selection_order: Mapped[int] = mapped_column(Integer, nullable=False)
    token_estimate: Mapped[int] = mapped_column(Integer, nullable=False)
    citation_ref: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
