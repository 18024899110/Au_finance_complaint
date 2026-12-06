from uuid import uuid4

from apps.milvus_worker.policy_projection_builder import OfficialPolicyProjection
from apps.milvus_worker.projection_builder import MilvusChunkProjection
from apps.milvus_worker.strong_verifier import verify_strong_readback
from packages.retrieval.milvus.schemas import AttachmentCollectionConfig, build_attachment_schema


def _projection() -> MilvusChunkProjection:
    return MilvusChunkProjection(
        entity_id="a" * 64,
        tenant_id=str(uuid4()),
        case_id=str(uuid4()),
        attachment_id=str(uuid4()),
        source_version_id=str(uuid4()),
        child_chunk_id=str(uuid4()),
        parent_chunk_id=str(uuid4()),
        content_hash="b" * 64,
        canonical_version="1",
        chunk_config_version="chunk-v1",
        projection_config_version="projection-v1",
        embedding_config_version="embedding-v1",
        retrieval_config_version="retrieval-v1",
        index_visibility="staged",
        page_start=1,
        page_end=1,
        search_text="authoritative child text",
    )


def test_strong_readback_requires_exact_identity_scope_hash_and_configuration() -> None:
    projection = _projection()
    observed = {
        "entity_id": projection.entity_id,
        "tenant_id": projection.tenant_id,
        "case_id": projection.case_id,
        "attachment_id": projection.attachment_id,
        "source_version_id": projection.source_version_id,
        "child_chunk_id": projection.child_chunk_id,
        "parent_chunk_id": projection.parent_chunk_id,
        "content_hash": projection.content_hash,
        "canonical_version": projection.canonical_version,
        "chunk_config_version": projection.chunk_config_version,
        "projection_config_version": projection.projection_config_version,
        "embedding_config_version": projection.embedding_config_version,
        "retrieval_config_version": projection.retrieval_config_version,
        "index_visibility": projection.index_visibility,
        "page_start": 1,
        "page_end": 1,
    }
    assert verify_strong_readback(expected=projection, observed=observed).verified is True
    assert verify_strong_readback(
        expected=projection, observed=observed | {"tenant_id": str(uuid4())}
    ).verified is False


def test_attachment_projection_contains_every_non_vector_schema_field() -> None:
    schema = build_attachment_schema(
        config=AttachmentCollectionConfig(
            physical_collection="case_attachment_chunks_test_v1",
            dense_vector_dimension=8,
            hnsw_m=8,
            hnsw_ef_construction=64,
            dense_metric_type="COSINE",
            bm25_analyzer_config_version="bm25-test-v1",
            chunk_config_version="chunk-test-v1",
            projection_config_version="projection-test-v1",
            embedding_config_version="embedding-test-v1",
            retrieval_config_version="retrieval-test-v1",
        )
    )
    expected = {
        field.name
        for field in schema.fields
        if field.name not in {"dense_vector", "bm25_sparse_vector"}
    }

    assert set(_projection().to_milvus_record()) == expected


def test_strong_readback_for_official_projection_has_no_tenant_or_case_contract() -> None:
    projection = OfficialPolicyProjection(
        entity_id="a" * 64,
        official_policy_id=str(uuid4()),
        authority="ASIC",
        jurisdiction="AU",
        snapshot_version=1,
        source_id=str(uuid4()),
        source_version_id=str(uuid4()),
        child_chunk_id=str(uuid4()),
        parent_chunk_id=str(uuid4()),
        content_hash="b" * 64,
        chunk_config_version="chunk-v1",
        projection_config_version="projection-v1",
        embedding_config_version="embedding-v1",
        retrieval_config_version="retrieval-v1",
        approval_status="approved",
        activation_status="pending_index",
        index_visibility="staged",
        effective_from=739617,
        effective_to=None,
        indexed_at=1,
        page_start=1,
        page_end=1,
        search_text="official policy text",
    )
    observed = projection.to_milvus_record()

    assert verify_strong_readback(expected=projection, observed=observed).verified is True
    assert verify_strong_readback(
        expected=projection, observed=observed | {"authority": "APRA"}
    ).verified is False
