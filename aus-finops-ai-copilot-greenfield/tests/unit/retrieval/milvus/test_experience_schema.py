from packages.retrieval.milvus.schemas import (
    TenantExperienceCollectionConfig,
    build_tenant_experience_schema,
)


def test_experience_schema_is_explicit_partitioned_and_has_no_case_scope() -> None:
    config = TenantExperienceCollectionConfig(
        physical_collection="tenant_experience_chunks_eval_v1",
        dense_vector_dimension=1024,
        hnsw_m=16,
        hnsw_ef_construction=200,
        dense_metric_type="COSINE",
        bm25_analyzer_config_version="bm25-eval-v1",
        chunk_config_version="experience-chunk-eval-v1",
        projection_config_version="retrieval-eval-v1",
        embedding_config_version="embedding-eval-v1",
        retrieval_config_version="retrieval-eval-v1",
        varchar_max_lengths={
            "entity_id": 64,
            "tenant_id": 36,
            "authoritative_chunk_id": 36,
            "parent_chunk_id": 36,
            "experience_id": 36,
            "experience_version_id": 36,
            "content_hash": 64,
            "chunk_config_version": 128,
            "projection_config_version": 128,
            "embedding_config_version": 128,
            "retrieval_config_version": 128,
            "privacy_assessment_id": 36,
            "privacy_approval_id": 36,
            "knowledge_approval_id": 36,
            "publication_status": 40,
            "search_text": 16384,
        },
    )
    schema = build_tenant_experience_schema(config=config)
    field_names = {field.name for field in schema.fields}

    assert schema.enable_dynamic_field is False
    assert schema.partition_key_field == "tenant_id"
    assert "case_id" not in field_names
    assert "source_case_relation_ref" not in field_names
    assert {"dense_vector", "bm25_sparse_vector", "publication_status"} <= field_names
