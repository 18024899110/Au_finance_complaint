from uuid import uuid4

import pytest

from packages.retrieval.milvus.entity_ids import build_attachment_entity_id
from packages.retrieval.milvus.schemas import AttachmentCollectionConfig, build_attachment_schema


def _config() -> AttachmentCollectionConfig:
    return AttachmentCollectionConfig(
        physical_collection="case_attachment_chunks_test_v1",
        dense_vector_dimension=8,
        hnsw_m=8,
        hnsw_ef_construction=64,
        dense_metric_type="COSINE",
        bm25_analyzer_config_version="bm25-test-v1",
        chunk_config_version="chunking-test-v1",
        projection_config_version="projection-test-v1",
        embedding_config_version="embedding-test-v1",
        retrieval_config_version="retrieval-test-v1",
    )


def test_attachment_schema_disables_dynamic_fields_and_has_required_scope_fields() -> None:
    schema = build_attachment_schema(config=_config())

    assert schema.enable_dynamic_field is False
    assert schema.partition_key_field == "tenant_id"
    assert {field.name for field in schema.fields} >= {
        "entity_id",
        "tenant_id",
        "case_id",
        "source_version_id",
        "child_chunk_id",
        "parent_chunk_id",
        "dense_vector",
        "bm25_sparse_vector",
    }
    assert next(field for field in schema.fields if field.name == "case_id").nullable is False


def test_attachment_entity_id_changes_with_authoritative_projection_inputs() -> None:
    source_version_id, child_chunk_id = uuid4(), uuid4()
    baseline = build_attachment_entity_id(
        source_version_id=source_version_id,
        child_chunk_id=child_chunk_id,
        content_hash="a" * 64,
        chunk_config_version="chunking-v1",
        projection_config_version="projection-v1",
    )

    assert baseline != build_attachment_entity_id(
        source_version_id=source_version_id,
        child_chunk_id=child_chunk_id,
        content_hash="b" * 64,
        chunk_config_version="chunking-v1",
        projection_config_version="projection-v1",
    )
    assert baseline != build_attachment_entity_id(
        source_version_id=source_version_id,
        child_chunk_id=child_chunk_id,
        content_hash="a" * 64,
        chunk_config_version="chunking-v2",
        projection_config_version="projection-v1",
    )


def test_attachment_schema_rejects_missing_evaluated_vector_parameters() -> None:
    with pytest.raises(ValueError):
        AttachmentCollectionConfig.model_validate(_config().model_dump() | {"dense_vector_dimension": 0})
