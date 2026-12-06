from uuid import uuid4

import pytest

from packages.retrieval.milvus.collection_manager import CollectionManager
from packages.retrieval.milvus.entity_ids import build_policy_entity_id
from packages.retrieval.milvus.schemas import (
    OfficialPolicyCollectionConfig,
    TenantPolicyCollectionConfig,
    build_official_policy_schema,
    build_tenant_policy_schema,
)
from packages.retrieval.milvus_access import MilvusServiceAccount


def _varchar_lengths(*fields: str) -> dict[str, int]:
    return {field: 512 for field in fields}


def _tenant_config() -> TenantPolicyCollectionConfig:
    return TenantPolicyCollectionConfig(
        physical_collection="tenant_policy_chunks_test_v1",
        dense_vector_dimension=8,
        hnsw_m=8,
        hnsw_ef_construction=64,
        dense_metric_type="COSINE",
        bm25_analyzer_config_version="bm25-test-v1",
        chunk_config_version="chunking-test-v1",
        projection_config_version="projection-test-v1",
        embedding_config_version="embedding-test-v1",
        retrieval_config_version="retrieval-test-v1",
        varchar_max_lengths=_varchar_lengths(
            "entity_id",
            "tenant_id",
            "policy_id",
            "product_area",
            "jurisdiction",
            "source_id",
            "source_version_id",
            "child_chunk_id",
            "parent_chunk_id",
            "content_hash",
            "chunk_config_version",
            "projection_config_version",
            "embedding_config_version",
            "retrieval_config_version",
            "approval_status",
            "activation_status",
            "index_visibility",
            "search_text",
        ),
    )


def _official_config() -> OfficialPolicyCollectionConfig:
    return OfficialPolicyCollectionConfig(
        physical_collection="official_policy_chunks_test_v1",
        dense_vector_dimension=8,
        hnsw_m=8,
        hnsw_ef_construction=64,
        dense_metric_type="COSINE",
        bm25_analyzer_config_version="bm25-test-v1",
        chunk_config_version="chunking-test-v1",
        projection_config_version="projection-test-v1",
        embedding_config_version="embedding-test-v1",
        retrieval_config_version="retrieval-test-v1",
        varchar_max_lengths=_varchar_lengths(
            "entity_id",
            "official_policy_id",
            "authority",
            "jurisdiction",
            "source_id",
            "source_version_id",
            "child_chunk_id",
            "parent_chunk_id",
            "content_hash",
            "chunk_config_version",
            "projection_config_version",
            "embedding_config_version",
            "retrieval_config_version",
            "approval_status",
            "activation_status",
            "index_visibility",
            "search_text",
        ),
    )


def test_tenant_policy_schema_has_only_policy_scope_and_search_projection() -> None:
    schema = build_tenant_policy_schema(config=_tenant_config())
    fields = {field.name: field for field in schema.fields}

    assert schema.enable_dynamic_field is False
    assert schema.partition_key_field == "tenant_id"
    assert fields.keys() == {
        "entity_id",
        "tenant_id",
        "policy_id",
        "product_area",
        "jurisdiction",
        "source_id",
        "source_version_id",
        "child_chunk_id",
        "parent_chunk_id",
        "content_hash",
        "chunk_config_version",
        "projection_config_version",
        "embedding_config_version",
        "retrieval_config_version",
        "approval_status",
        "activation_status",
        "index_visibility",
        "effective_from",
        "effective_to",
        "indexed_at",
        "page_start",
        "page_end",
        "search_text",
        "dense_vector",
        "bm25_sparse_vector",
    }
    assert fields["effective_to"].nullable is True
    assert fields["dense_vector"].dimension == 8
    assert fields["bm25_sparse_vector"].data_type == "SPARSE_FLOAT_VECTOR"
    assert all(
        field.max_length is not None
        for field in fields.values()
        if field.data_type == "VARCHAR"
    )


def test_official_policy_schema_has_no_tenant_or_case_scope() -> None:
    schema = build_official_policy_schema(config=_official_config())
    fields = {field.name: field for field in schema.fields}

    assert schema.enable_dynamic_field is False
    assert schema.partition_key_field is None
    assert fields.keys() == {
        "entity_id",
        "official_policy_id",
        "authority",
        "jurisdiction",
        "snapshot_version",
        "source_id",
        "source_version_id",
        "child_chunk_id",
        "parent_chunk_id",
        "content_hash",
        "chunk_config_version",
        "projection_config_version",
        "embedding_config_version",
        "retrieval_config_version",
        "approval_status",
        "activation_status",
        "index_visibility",
        "effective_from",
        "effective_to",
        "indexed_at",
        "page_start",
        "page_end",
        "search_text",
        "dense_vector",
        "bm25_sparse_vector",
    }
    assert fields["authority"].nullable is False
    assert fields["jurisdiction"].nullable is False
    assert fields["snapshot_version"].data_type == "INT64"


def test_policy_entity_id_is_deterministic_and_changes_with_projection_inputs() -> None:
    source_version_id, child_chunk_id = uuid4(), uuid4()
    baseline = build_policy_entity_id(
        source_version_id=source_version_id,
        child_chunk_id=child_chunk_id,
        content_hash="a" * 64,
        chunk_config_version="chunking-v1",
        projection_config_version="projection-v1",
    )

    assert baseline == build_policy_entity_id(
        source_version_id=source_version_id,
        child_chunk_id=child_chunk_id,
        content_hash="a" * 64,
        chunk_config_version="chunking-v1",
        projection_config_version="projection-v1",
    )
    assert baseline != build_policy_entity_id(
        source_version_id=source_version_id,
        child_chunk_id=child_chunk_id,
        content_hash="b" * 64,
        chunk_config_version="chunking-v1",
        projection_config_version="projection-v1",
    )


def test_policy_schema_rejects_missing_explicit_varchar_length() -> None:
    invalid = _tenant_config().model_dump()
    invalid["varchar_max_lengths"].pop("search_text")

    with pytest.raises(ValueError, match="VARCHAR lengths"):
        TenantPolicyCollectionConfig.model_validate(invalid)


class _CollectionAdminClient:
    def __init__(self) -> None:
        self.created: list[str] = []

    def create_attachment_collection(self, **_: object) -> None:
        self.created.append("attachment")

    def create_tenant_policy_collection(self, *, config: TenantPolicyCollectionConfig) -> None:
        self.created.append(config.physical_collection)

    def create_official_policy_collection(self, *, config: OfficialPolicyCollectionConfig) -> None:
        self.created.append(config.physical_collection)


def test_collection_manager_uses_family_specific_policy_creation_methods() -> None:
    client = _CollectionAdminClient()
    manager = CollectionManager(
        account=MilvusServiceAccount.COLLECTION_ADMIN,
        client=client,
    )

    manager.create_tenant_policy_version(config=_tenant_config())
    manager.create_official_policy_version(config=_official_config())

    assert client.created == [
        "tenant_policy_chunks_test_v1",
        "official_policy_chunks_test_v1",
    ]
