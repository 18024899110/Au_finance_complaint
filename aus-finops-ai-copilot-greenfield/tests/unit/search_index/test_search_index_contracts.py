from uuid import uuid4

from apps.api.app.domain.search_index.idempotency import (
    build_milvus_entity_id,
    build_search_index_idempotency_key,
)
from packages.schemas.search_index_types import SearchCollectionFamily, SearchIndexOperation

INDEX_KEY_ARGS = {
    "operation": SearchIndexOperation.UPSERT_CHUNK,
    "collection_family": SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS,
    "physical_collection": "case_attachment_chunks_v1",
    "source_version_id": uuid4(),
    "chunk_id": uuid4(),
    "embedding_config_version": "embed-v1",
    "retrieval_config_version": "retrieval-v1",
}

ENTITY_ARGS = {
    "collection_family": SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS,
    "source_version_id": INDEX_KEY_ARGS["source_version_id"],
    "chunk_id": INDEX_KEY_ARGS["chunk_id"],
    "embedding_config_version": "embed-v1",
}


def test_search_job_identity_changes_with_source_or_config() -> None:
    base = build_search_index_idempotency_key(**INDEX_KEY_ARGS)

    assert base != build_search_index_idempotency_key(
        **(INDEX_KEY_ARGS | {"embedding_config_version": "embed-v2"})
    )
    assert base != build_search_index_idempotency_key(
        **(INDEX_KEY_ARGS | {"source_version_id": uuid4()})
    )


def test_entity_id_is_stable_for_duplicate_delivery() -> None:
    first = build_milvus_entity_id(**ENTITY_ARGS)
    second = build_milvus_entity_id(**ENTITY_ARGS)

    assert first == second
    assert len(first) == 64
    assert first.islower()


def test_reconcile_job_uses_a_distinct_tagged_null_chunk() -> None:
    reconcile = build_search_index_idempotency_key(
        **(INDEX_KEY_ARGS | {"operation": SearchIndexOperation.RECONCILE_SOURCE, "chunk_id": None})
    )
    chunk = build_search_index_idempotency_key(
        **(INDEX_KEY_ARGS | {"operation": SearchIndexOperation.RECONCILE_SOURCE})
    )

    assert reconcile != chunk
