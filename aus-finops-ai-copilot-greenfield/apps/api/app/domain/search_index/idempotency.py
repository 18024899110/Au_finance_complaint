"""Collision-resistant identifiers for idempotent Milvus operations."""

from hashlib import sha256
from uuid import UUID

from packages.schemas.search_index_types import SearchCollectionFamily, SearchIndexOperation


# 1. 输入：调用方传入的 *components。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _digest(*components: tuple[str, str]) -> str:
    hasher = sha256()
    for tag, value in components:
        for part in (tag, value):
            encoded = part.encode("utf-8")
            hasher.update(len(encoded).to_bytes(8, byteorder="big"))
            hasher.update(encoded)
    return hasher.hexdigest()


# 1. 输入：调用方传入的 operation、collection_family、physical_collection、source_version_id、chunk_id、embedding_config_version、retrieval_config_version。
# 2. 逻辑：组装领域对象或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def build_search_index_idempotency_key(
    *,
    operation: SearchIndexOperation,
    collection_family: SearchCollectionFamily,
    physical_collection: str,
    source_version_id: UUID,
    chunk_id: UUID | None,
    embedding_config_version: str,
    retrieval_config_version: str,
) -> str:
    chunk_component = ("chunk", str(chunk_id)) if chunk_id is not None else ("null_chunk", "")
    return _digest(
        ("operation", operation.value),
        ("collection_family", collection_family.value),
        ("physical_collection", physical_collection),
        ("source_version", str(source_version_id)),
        chunk_component,
        ("embedding_config", embedding_config_version),
        ("retrieval_config", retrieval_config_version),
    )


# 1. 输入：调用方传入的 collection_family、source_version_id、chunk_id、embedding_config_version。
# 2. 逻辑：组装领域对象或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def build_milvus_entity_id(
    *,
    collection_family: SearchCollectionFamily,
    source_version_id: UUID,
    chunk_id: UUID,
    embedding_config_version: str,
) -> str:
    return _digest(
        ("collection_family", collection_family.value),
        ("source_version", str(source_version_id)),
        ("chunk", str(chunk_id)),
        ("embedding_config", embedding_config_version),
    )


# 1. 输入：调用方传入的 experience_id、version_id、operation、chunk_id、physical_collection、processing_config_version。
# 2. 逻辑：组装领域对象或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def build_experience_search_index_idempotency_key(
    *,
    experience_id: UUID,
    version_id: UUID,
    operation: SearchIndexOperation,
    chunk_id: UUID | None,
    physical_collection: str,
    processing_config_version: str,
) -> str:
    return _digest(
        ("experience", str(experience_id)),
        ("version", str(version_id)),
        ("operation", operation.value),
        ("chunk", str(chunk_id) if chunk_id is not None else "null"),
        ("physical_collection", physical_collection),
        ("processing_config", processing_config_version),
    )


# 1. 输入：调用方传入的 experience_id、version_id、chunk_id、processing_config_version。
# 2. 逻辑：组装领域对象或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def build_experience_milvus_entity_id(
    *,
    experience_id: UUID,
    version_id: UUID,
    chunk_id: UUID,
    processing_config_version: str,
) -> str:
    return _digest(
        ("experience", str(experience_id)),
        ("version", str(version_id)),
        ("chunk", str(chunk_id)),
        ("processing_config", processing_config_version),
    )
