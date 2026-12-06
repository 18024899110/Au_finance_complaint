"""Governance metadata for versioned Milvus Collection aliases."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now().astimezone()


def _uuid(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), default=uuid4, primary_key=primary_key)


class SearchCollectionVersion(Base):
    __tablename__ = "search_collection_versions"

    collection_version_id: Mapped[UUID] = _uuid(primary_key=True)
    family: Mapped[str] = mapped_column(String(64), nullable=False)
    physical_collection: Mapped[str] = mapped_column(String(256), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(128), nullable=False)
    embedding_config_version: Mapped[str] = mapped_column(String(128), nullable=False)
    retrieval_config_version: Mapped[str] = mapped_column(String(128), nullable=False)
    source_manifest_ref: Mapped[str | None] = mapped_column(String(512))
    build_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reconciliation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    gold_set_report_ref: Mapped[str | None] = mapped_column(String(512))
    security_report_ref: Mapped[str | None] = mapped_column(String(512))
    capacity_report_ref: Mapped[str | None] = mapped_column(String(512))
    health_status: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class SearchCollectionFamilyState(Base):
    __tablename__ = "search_collection_family_states"

    family: Mapped[str] = mapped_column(String(64), primary_key=True)
    current_collection_version_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("search_collection_versions.collection_version_id")
    )
    current_physical_collection: Mapped[str | None] = mapped_column(String(256))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class SearchAliasActivation(Base):
    __tablename__ = "search_alias_activations"

    activation_id: Mapped[UUID] = _uuid(primary_key=True)
    family: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_collection_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    expected_current_collection_version_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    first_approver_user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    second_approver_user_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    first_approval_ref: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    second_approval_ref: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    hard_gate_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    executed_by: Mapped[str | None] = mapped_column(String(128))
    execution_receipt: Mapped[dict[str, object] | None] = mapped_column(JSON)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class SearchCollectionHealthEvent(Base):
    __tablename__ = "search_collection_health_events"

    health_event_id: Mapped[UUID] = _uuid(primary_key=True)
    family: Mapped[str] = mapped_column(String(64), nullable=False)
    collection_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    health_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    observation_source: Mapped[str] = mapped_column(String(128), nullable=False)
    observation: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
