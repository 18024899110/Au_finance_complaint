import pytest

from packages.retrieval.milvus_access import (
    MilvusOperation,
    MilvusServiceAccount,
    require_milvus_capability,
)


def test_index_worker_can_only_write_and_read_back_by_entity_id() -> None:
    require_milvus_capability(MilvusServiceAccount.INDEX_WORKER, MilvusOperation.UPSERT)
    require_milvus_capability(
        MilvusServiceAccount.INDEX_WORKER, MilvusOperation.QUERY_BY_ENTITY_ID
    )
    with pytest.raises(PermissionError):
        require_milvus_capability(MilvusServiceAccount.INDEX_WORKER, MilvusOperation.SEARCH)


def test_collection_admin_cannot_search_or_write_documents() -> None:
    require_milvus_capability(
        MilvusServiceAccount.COLLECTION_ADMIN, MilvusOperation.SWITCH_ALIAS
    )
    with pytest.raises(PermissionError):
        require_milvus_capability(MilvusServiceAccount.COLLECTION_ADMIN, MilvusOperation.UPSERT)
