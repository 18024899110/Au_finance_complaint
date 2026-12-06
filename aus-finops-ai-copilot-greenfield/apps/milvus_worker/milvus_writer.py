"""Restricted asynchronous adapter for Milvus index writes and Strong primary-key reads."""
from __future__ import annotations

import asyncio
import math
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from apps.milvus_worker.experience_projection_builder import MilvusExperienceProjection
from apps.milvus_worker.policy_projection_builder import (
    OfficialPolicyProjection,
    TenantPolicyProjection,
)
from apps.milvus_worker.projection_builder import MilvusChunkProjection
from packages.retrieval.milvus_access import (
    MilvusOperation,
    MilvusServiceAccount,
    require_milvus_capability,
)

MilvusIndexProjection = (
    MilvusChunkProjection | TenantPolicyProjection | OfficialPolicyProjection | MilvusExperienceProjection
)


class EmbeddingProvider(Protocol):
    # 1. 输入：调用方传入的 self、text、config_version。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 EmbeddingProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 Sequence[float]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def embed(self, *, text: str, config_version: str) -> Sequence[float]: ...


class MilvusWriteClient(Protocol):
    # 1. 输入：调用方传入的 self、collection_name、data、consistency_level。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 MilvusWriteClient 所属的业务约束。
    # 3. 输出：返回签名约定的 Any；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def upsert(self, *, collection_name: str, data: list[dict[str, object]], consistency_level: str) -> Any: ...

    # 1. 输入：调用方传入的 self、collection_name、filter、consistency_level。
    # 2. 逻辑：删除或撤销目标记录，并遵守 MilvusWriteClient 所属的业务约束。
    # 3. 输出：返回签名约定的 Any；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def delete(self, *, collection_name: str, filter: str, consistency_level: str) -> Any: ...

    # 1. 输入：调用方传入的 self、collection_name、filter、output_fields、consistency_level。
    # 2. 逻辑：按受控条件查询数据，并遵守 MilvusWriteClient 所属的业务约束。
    # 3. 输出：返回签名约定的 list[Mapping[str, object]]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def query(
        self,
        *,
        collection_name: str,
        filter: str,
        output_fields: list[str],
        consistency_level: str,
    ) -> list[Mapping[str, object]]: ...


class MilvusWriterConfigurationError(ValueError):
    """The configured writer cannot safely construct a managed index record."""


class PyMilvusIndexWriter:
    """Expose only upsert/delete/primary-key query for the Milvus Worker identity."""

    # 1. 输入：调用方传入的 self、account、client、embedder、dense_dimension、managed_collections。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PyMilvusIndexWriter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def __init__(
        self,
        *,
        account: MilvusServiceAccount,
        client: MilvusWriteClient,
        embedder: EmbeddingProvider,
        dense_dimension: int,
        managed_collections: frozenset[str],
    ) -> None:
        require_milvus_capability(account, MilvusOperation.UPSERT)
        require_milvus_capability(account, MilvusOperation.DELETE)
        require_milvus_capability(account, MilvusOperation.QUERY_BY_ENTITY_ID)
        if dense_dimension <= 0 or not managed_collections or any(
            not collection.strip() for collection in managed_collections
        ):
            raise MilvusWriterConfigurationError("managed_collection_configuration_invalid")
        self._client = client
        self._embedder = embedder
        self._dense_dimension = dense_dimension
        self._managed_collections = managed_collections

    # 1. 输入：调用方传入的 self、physical_collection、projection。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 PyMilvusIndexWriter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def upsert(self, *, physical_collection: str, projection: MilvusIndexProjection) -> None:
        self._validate_collection(physical_collection)
        record = projection.to_milvus_record()
        vector = list(
            await self._embedder.embed(
                text=projection.search_text,
                config_version=projection.embedding_config_version,
            )
        )
        if len(vector) != self._dense_dimension or any(
            isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value)
            for value in vector
        ):
            raise MilvusWriterConfigurationError("embedding_dimension_or_values_invalid")
        record["dense_vector"] = vector
        await asyncio.to_thread(
            self._client.upsert,
            collection_name=physical_collection,
            data=[record],
            consistency_level="Strong",
        )

    # 1. 输入：调用方传入的 self、physical_collection、entity_id。
    # 2. 逻辑：删除或撤销目标记录，并遵守 PyMilvusIndexWriter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def delete_by_entity_id(self, *, physical_collection: str, entity_id: str) -> None:
        self._validate_collection(physical_collection)
        if not entity_id:
            raise MilvusWriterConfigurationError("entity_id_required")
        await asyncio.to_thread(
            self._client.delete,
            collection_name=physical_collection,
            filter=f'entity_id == "{_escape(entity_id)}"',
            consistency_level="Strong",
        )

    # 1. 输入：调用方传入的 self、physical_collection、entity_id。
    # 2. 逻辑：按受控条件查询数据，并遵守 PyMilvusIndexWriter 所属的业务约束。
    # 3. 输出：返回签名约定的 dict[str, object] | None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    async def query_by_entity_id(
        self, *, physical_collection: str, entity_id: str
    ) -> dict[str, object] | None:
        self._validate_collection(physical_collection)
        if not entity_id:
            raise MilvusWriterConfigurationError("entity_id_required")
        rows = await asyncio.to_thread(
            self._client.query,
            collection_name=physical_collection,
            filter=f'entity_id == "{_escape(entity_id)}"',
            output_fields=["*"],
            consistency_level="Strong",
        )
        if not rows:
            return None
        if len(rows) != 1:
            raise MilvusWriterConfigurationError("primary_key_query_returned_multiple_rows")
        return dict(rows[0])

    # 1. 输入：调用方传入的 self、physical_collection。
    # 2. 逻辑：验证输入和业务约束，并遵守 PyMilvusIndexWriter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def _validate_collection(self, physical_collection: str) -> None:
        if physical_collection not in self._managed_collections:
            raise MilvusWriterConfigurationError("unmanaged_collection")


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')
