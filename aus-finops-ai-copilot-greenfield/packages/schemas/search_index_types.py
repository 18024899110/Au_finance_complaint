"""Typed contracts for durable Milvus index work."""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, PositiveInt

from packages.schemas.ownership_types import KnowledgeScopeKind


class SearchIndexOperation(StrEnum):
    UPSERT_CHUNK = "upsert_chunk"
    DELETE_CHUNK = "delete_chunk"
    REINDEX_SOURCE = "reindex_source"
    RECONCILE_SOURCE = "reconcile_source"
    REBUILD_COLLECTION = "rebuild_collection"


class SearchIndexJobStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    RETRY_PENDING = "retry_pending"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class IndexVisibility(StrEnum):
    STAGED = "staged"
    SEARCHABLE = "searchable"
    RETIRED = "retired"


class SearchCollectionFamily(StrEnum):
    CASE_ATTACHMENT_CHUNKS = "case_attachment_chunks"
    TENANT_POLICY_CHUNKS = "tenant_policy_chunks"
    OFFICIAL_POLICY_CHUNKS = "official_policy_chunks"
    TENANT_EXPERIENCE_CHUNKS = "tenant_experience_chunks"


class ClaimedSearchIndexJob(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    job_id: UUID
    scope_kind: KnowledgeScopeKind
    tenant_id: UUID | None
    operation: SearchIndexOperation
    collection_family: SearchCollectionFamily
    physical_collection: str
    source_id: UUID
    source_version_id: UUID
    chunk_id: UUID | None
    expected_content_hash: str
    embedding_config_version: str
    retrieval_config_version: str
    lease_owner: str
    lease_token: UUID
    lease_expires_at: datetime
    version: PositiveInt


class JobClaimRejected(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    job_id: UUID
    reason: Literal["already_completed", "lease_held", "not_dispatchable", "not_found"]


SearchIndexClaimResult = ClaimedSearchIndexJob | JobClaimRejected
