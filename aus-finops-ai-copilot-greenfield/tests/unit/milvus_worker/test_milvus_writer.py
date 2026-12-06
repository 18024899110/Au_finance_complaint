from typing import Any
from uuid import uuid4

import pytest

from apps.milvus_worker.milvus_writer import MilvusWriterConfigurationError, PyMilvusIndexWriter
from apps.milvus_worker.projection_builder import MilvusChunkProjection
from packages.retrieval.milvus_access import MilvusServiceAccount


class _Embedder:
    async def embed(self, *, text: str, config_version: str) -> list[float]:
        assert text == "search text"
        assert config_version == "embedding-v1"
        return [0.1, 0.2]


class _Client:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def upsert(self, **kwargs: Any) -> None:
        self.calls.append(("upsert", kwargs))

    def delete(self, **kwargs: Any) -> None:
        self.calls.append(("delete", kwargs))

    def query(self, **kwargs: Any) -> list[dict[str, object]]:
        self.calls.append(("query", kwargs))
        return [kwargs | {"entity_id": "entity"}]


def _projection() -> MilvusChunkProjection:
    return MilvusChunkProjection(
        entity_id="entity",
        tenant_id=str(uuid4()),
        case_id=str(uuid4()),
        attachment_id=str(uuid4()),
        source_version_id=str(uuid4()),
        child_chunk_id=str(uuid4()),
        parent_chunk_id=str(uuid4()),
        content_hash="a" * 64,
        canonical_version="1",
        chunk_config_version="chunk-v1",
        projection_config_version="projection-v1",
        embedding_config_version="embedding-v1",
        retrieval_config_version="retrieval-v1",
        index_visibility="staged",
        page_start=1,
        page_end=1,
        search_text="search text",
    )


@pytest.mark.asyncio
async def test_writer_only_upserts_and_strong_queries_by_primary_key() -> None:
    client = _Client()
    writer = PyMilvusIndexWriter(
        account=MilvusServiceAccount.INDEX_WORKER,
        client=client,
        embedder=_Embedder(),
        dense_dimension=2,
        managed_collections=frozenset({"case_attachment_chunks_eval_v1"}),
    )

    await writer.upsert(physical_collection="case_attachment_chunks_eval_v1", projection=_projection())
    result = await writer.query_by_entity_id(
        physical_collection="case_attachment_chunks_eval_v1", entity_id="entity"
    )

    assert [name for name, _ in client.calls] == ["upsert", "query"]
    assert client.calls[0][1]["consistency_level"] == "Strong"
    assert client.calls[0][1]["data"][0]["dense_vector"] == [0.1, 0.2]
    assert client.calls[1][1]["consistency_level"] == "Strong"
    assert result is not None


@pytest.mark.asyncio
async def test_writer_deletes_without_exposing_search() -> None:
    client = _Client()
    writer = PyMilvusIndexWriter(
        account=MilvusServiceAccount.INDEX_WORKER,
        client=client,
        embedder=_Embedder(),
        dense_dimension=2,
        managed_collections=frozenset({"tenant_experience_chunks_eval_v1"}),
    )

    await writer.delete_by_entity_id(
        physical_collection="tenant_experience_chunks_eval_v1", entity_id='x"y'
    )

    assert client.calls[0][0] == "delete"
    assert 'x\\"y' in client.calls[0][1]["filter"]
    assert not hasattr(writer, "search")


@pytest.mark.asyncio
async def test_writer_fails_closed_for_wrong_dimension_or_unmanaged_collection() -> None:
    writer = PyMilvusIndexWriter(
        account=MilvusServiceAccount.INDEX_WORKER,
        client=_Client(),
        embedder=_Embedder(),
        dense_dimension=3,
        managed_collections=frozenset({"case_attachment_chunks_eval_v1"}),
    )
    with pytest.raises(MilvusWriterConfigurationError, match="embedding_dimension"):
        await writer.upsert(physical_collection="case_attachment_chunks_eval_v1", projection=_projection())
    with pytest.raises(MilvusWriterConfigurationError, match="unmanaged_collection"):
        await writer.query_by_entity_id(physical_collection="unmanaged_v1", entity_id="entity")


def test_only_index_worker_can_construct_writer() -> None:
    with pytest.raises(PermissionError):
        PyMilvusIndexWriter(
            account=MilvusServiceAccount.RETRIEVAL_SERVICE,
            client=_Client(),
            embedder=_Embedder(),
            dense_dimension=2,
            managed_collections=frozenset({"case_attachment_chunks_eval_v1"}),
        )
