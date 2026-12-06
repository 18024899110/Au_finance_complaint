from dataclasses import fields
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pytest

from apps.api.app.models.attachment import SourceChunk
from apps.milvus_worker.policy_projection_builder import (
    OfficialPolicyProjection,
    PolicyProjectionUnavailable,
    TenantPolicyProjection,
    build_official_policy_projection,
    build_tenant_policy_projection,
)
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.policy_types import (
    OfficialSnapshotRef,
    PolicyActivationStatus,
    PolicyApplicability,
    PolicyApprovalStatus,
    PolicyVersionRef,
)
from packages.schemas.search_index_types import IndexVisibility, SearchCollectionFamily

_INDEXED_AT = datetime(2026, 8, 17, 12, tzinfo=UTC)


def _chunk(*, scope_kind: KnowledgeScopeKind = KnowledgeScopeKind.TENANT, case_id: UUID | None = None, source_id: UUID | None = None, source_version_id: UUID | None = None, lifecycle_status: str = "active", index_visibility: str = IndexVisibility.STAGED.value) -> SourceChunk:
    return SourceChunk(
        chunk_id=uuid4(),
        scope_kind=scope_kind.value,
        tenant_id=uuid4() if scope_kind is KnowledgeScopeKind.TENANT else None,
        case_id=case_id,
        source_id=source_id or uuid4(),
        source_version_id=source_version_id or uuid4(),
        chunk_kind="child",
        parent_chunk_id=uuid4(),
        ordinal=1,
        canonical_text="raw authoritative policy content must not be projected",
        search_text="sanitized policy retrieval content",
        canonical_text_hash="a" * 64,
        search_text_hash="b" * 64,
        token_count=5,
        first_page_number=2,
        last_page_number=3,
        extraction_quality="normal",
        chunk_config_version="chunk-eval-v1",
        search_projection_config_version="retrieval-eval-v1",
        lifecycle_status=lifecycle_status,
        index_visibility=index_visibility,
    )


def _policy(*, source_id: UUID, source_version_id: UUID, approval_status: PolicyApprovalStatus = PolicyApprovalStatus.APPROVED, activation_status: PolicyActivationStatus = PolicyActivationStatus.PENDING_INDEX) -> PolicyVersionRef:
    return PolicyVersionRef(
        policy_id=uuid4(),
        source_id=source_id,
        source_version_id=source_version_id,
        approval_status=approval_status,
        activation_status=activation_status,
        applicability=PolicyApplicability(
            product_area="credit_cards",
            jurisdiction="AU",
            effective_from=date(2026, 1, 1),
        ),
        version=1,
    )


def _snapshot(*, source_id: UUID, source_version_id: UUID, approval_status: PolicyApprovalStatus = PolicyApprovalStatus.APPROVED, activation_status: PolicyActivationStatus = PolicyActivationStatus.PENDING_INDEX) -> OfficialSnapshotRef:
    return OfficialSnapshotRef(
        snapshot_id=uuid4(),
        source_id=source_id,
        source_version_id=source_version_id,
        authority="ASIC",
        jurisdiction="AU",
        snapshot_version=2,
        effective_from=date(2026, 1, 1),
        approval_status=approval_status,
        activation_status=activation_status,
        version=2,
    )


def test_tenant_policy_projection_has_deterministic_id_and_no_case_or_canonical_body() -> None:
    chunk = _chunk()
    policy = _policy(source_id=chunk.source_id, source_version_id=chunk.source_version_id)

    first = build_tenant_policy_projection(
        chunk=chunk,
        policy=policy,
        collection_family=SearchCollectionFamily.TENANT_POLICY_CHUNKS,
        embedding_config_version="embedding-eval-v1",
        retrieval_config_version="retrieval-eval-v1",
        indexed_at=_INDEXED_AT,
    )
    second = build_tenant_policy_projection(
        chunk=chunk,
        policy=policy,
        collection_family=SearchCollectionFamily.TENANT_POLICY_CHUNKS,
        embedding_config_version="embedding-eval-v1",
        retrieval_config_version="retrieval-eval-v1",
        indexed_at=_INDEXED_AT,
    )

    assert first.entity_id == second.entity_id
    assert first.index_visibility == "staged"
    record = first.to_milvus_record()
    assert record["tenant_id"] == str(chunk.tenant_id)
    assert "case_id" not in record
    assert "canonical_text" not in record
    assert "raw authoritative policy content" not in record.values()


def test_official_policy_projection_has_no_tenant_or_case_fields() -> None:
    chunk = _chunk(scope_kind=KnowledgeScopeKind.PLATFORM)
    snapshot = _snapshot(source_id=chunk.source_id, source_version_id=chunk.source_version_id)

    projection = build_official_policy_projection(
        chunk=chunk,
        snapshot=snapshot,
        collection_family=SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS,
        embedding_config_version="embedding-eval-v1",
        retrieval_config_version="retrieval-eval-v1",
        indexed_at=_INDEXED_AT,
    )

    record = projection.to_milvus_record()
    assert record["official_policy_id"] == str(snapshot.snapshot_id)
    assert record["snapshot_version"] == snapshot.snapshot_version
    assert isinstance(record["snapshot_version"], int)
    assert "tenant_id" not in record
    assert "case_id" not in record
    assert record["index_visibility"] == "staged"


def test_policy_projection_dtos_match_their_family_field_allowlists() -> None:
    tenant_fields = {field.name for field in fields(TenantPolicyProjection)}
    official_fields = {field.name for field in fields(OfficialPolicyProjection)}

    assert tenant_fields - official_fields == {"tenant_id", "policy_id", "product_area"}
    assert official_fields - tenant_fields == {"official_policy_id", "authority", "snapshot_version"}
    assert {"case_id", "canonical_text", "canonical_text_hash"}.isdisjoint(tenant_fields | official_fields)


@pytest.mark.parametrize(
    ("builder", "metadata_factory", "family"),
    [
        (build_tenant_policy_projection, _policy, SearchCollectionFamily.TENANT_POLICY_CHUNKS),
        (build_official_policy_projection, _snapshot, SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS),
    ],
)
def test_projection_rejects_case_scope_and_mismatched_source_identity(
    builder: object, metadata_factory: object, family: SearchCollectionFamily
) -> None:
    scope_kind = (
        KnowledgeScopeKind.TENANT
        if family is SearchCollectionFamily.TENANT_POLICY_CHUNKS
        else KnowledgeScopeKind.PLATFORM
    )
    chunk = _chunk(scope_kind=scope_kind, case_id=uuid4())
    metadata = metadata_factory(source_id=chunk.source_id, source_version_id=chunk.source_version_id)  # type: ignore[operator]
    with pytest.raises(PolicyProjectionUnavailable, match="case_scope"):
        builder(  # type: ignore[operator]
            chunk=chunk,
            **({"policy": metadata} if family is SearchCollectionFamily.TENANT_POLICY_CHUNKS else {"snapshot": metadata}),
            collection_family=family,
            embedding_config_version="embedding-eval-v1",
            retrieval_config_version="retrieval-eval-v1",
            indexed_at=_INDEXED_AT,
        )

    source_mismatch = _chunk(scope_kind=scope_kind)
    with pytest.raises(PolicyProjectionUnavailable, match="source_identity_mismatch"):
        builder(  # type: ignore[operator]
            chunk=source_mismatch,
            **({"policy": metadata} if family is SearchCollectionFamily.TENANT_POLICY_CHUNKS else {"snapshot": metadata}),
            collection_family=family,
            embedding_config_version="embedding-eval-v1",
            retrieval_config_version="retrieval-eval-v1",
            indexed_at=_INDEXED_AT,
        )


@pytest.mark.parametrize(
    ("builder", "metadata_factory", "expected_family", "wrong_family"),
    [
        (
            build_tenant_policy_projection,
            _policy,
            SearchCollectionFamily.TENANT_POLICY_CHUNKS,
            SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS,
        ),
        (
            build_official_policy_projection,
            _snapshot,
            SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS,
            SearchCollectionFamily.TENANT_POLICY_CHUNKS,
        ),
    ],
)
def test_projection_rejects_wrong_family_and_non_staged_policy_status(
    builder: object,
    metadata_factory: object,
    expected_family: SearchCollectionFamily,
    wrong_family: SearchCollectionFamily,
) -> None:
    scope_kind = (
        KnowledgeScopeKind.TENANT
        if expected_family is SearchCollectionFamily.TENANT_POLICY_CHUNKS
        else KnowledgeScopeKind.PLATFORM
    )
    chunk = _chunk(scope_kind=scope_kind)
    metadata = metadata_factory(source_id=chunk.source_id, source_version_id=chunk.source_version_id)  # type: ignore[operator]
    metadata_key = "policy" if expected_family is SearchCollectionFamily.TENANT_POLICY_CHUNKS else "snapshot"
    shared = {
        "chunk": chunk,
        metadata_key: metadata,
        "embedding_config_version": "embedding-eval-v1",
        "retrieval_config_version": "retrieval-eval-v1",
        "indexed_at": _INDEXED_AT,
    }
    with pytest.raises(PolicyProjectionUnavailable, match="wrong_collection_family"):
        builder(**shared, collection_family=wrong_family)  # type: ignore[operator]

    rejected = metadata_factory(  # type: ignore[operator]
        source_id=chunk.source_id,
        source_version_id=chunk.source_version_id,
        approval_status=PolicyApprovalStatus.PENDING_REVIEW,
    )
    with pytest.raises(PolicyProjectionUnavailable, match="not_approved"):
        builder(**(shared | {metadata_key: rejected}), collection_family=expected_family)  # type: ignore[operator]


def test_official_projection_rejects_a_tenant_scoped_chunk() -> None:
    chunk = _chunk(scope_kind=KnowledgeScopeKind.TENANT)
    snapshot = _snapshot(source_id=chunk.source_id, source_version_id=chunk.source_version_id)

    with pytest.raises(PolicyProjectionUnavailable, match="chunk_scope_mismatch"):
        build_official_policy_projection(
            chunk=chunk,
            snapshot=snapshot,
            collection_family=SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS,
            embedding_config_version="embedding-eval-v1",
            retrieval_config_version="retrieval-eval-v1",
            indexed_at=_INDEXED_AT,
        )
