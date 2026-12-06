import pytest

from packages.retrieval.milvus.collection_manager import CollectionManager
from packages.retrieval.milvus.schemas import AttachmentCollectionConfig
from packages.retrieval.milvus_access import MilvusServiceAccount


class _AdminClient:
    def __init__(self) -> None:
        self.created: list[str] = []

    def create_attachment_collection(self, *, config: AttachmentCollectionConfig) -> None:
        self.created.append(config.physical_collection)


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


def test_collection_manager_creates_only_a_physical_candidate_collection() -> None:
    client = _AdminClient()
    manager = CollectionManager(
        account=MilvusServiceAccount.COLLECTION_ADMIN,
        client=client,
    )

    manager.create_version(config=_config())

    assert client.created == ["case_attachment_chunks_test_v1"]


def test_index_worker_cannot_create_or_activate_collections() -> None:
    with pytest.raises(PermissionError):
        CollectionManager(account=MilvusServiceAccount.INDEX_WORKER, client=_AdminClient())
