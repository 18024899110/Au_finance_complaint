"""Build rebuildable Milvus records from authoritative PostgreSQL Child chunks."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from apps.api.app.models.attachment import SourceChunk
from packages.retrieval.milvus.entity_ids import build_attachment_entity_id
from packages.schemas.search_index_types import SearchCollectionFamily


@dataclass(frozen=True, slots=True)
class MilvusChunkProjection:
    entity_id: str
    tenant_id: str
    case_id: str
    attachment_id: str
    source_version_id: str
    child_chunk_id: str
    parent_chunk_id: str
    content_hash: str
    canonical_version: str
    chunk_config_version: str
    projection_config_version: str
    embedding_config_version: str
    retrieval_config_version: str
    index_visibility: str
    page_start: int
    page_end: int
    search_text: str

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 MilvusChunkProjection 所属的业务约束。
    # 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def to_milvus_record(self) -> dict[str, object]:
        """Return only fields declared by the attachment Collection schema."""
        return asdict(self)


# 1. 输入：调用方传入的 chunk、attachment_id、canonical_version、embedding_config_version、collection_family。
# 2. 逻辑：组装任务、投影或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 MilvusChunkProjection；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def build_chunk_projection(
    *,
    chunk: SourceChunk,
    attachment_id: str,
    canonical_version: int,
    embedding_config_version: str,
    collection_family: SearchCollectionFamily,
) -> MilvusChunkProjection:
    if collection_family is not SearchCollectionFamily.CASE_ATTACHMENT_CHUNKS:
        raise ValueError("attachment projection requires the attachment collection family")
    if chunk.chunk_kind != "child" or chunk.parent_chunk_id is None:
        raise ValueError("only authoritative Child chunks are indexable")
    if chunk.tenant_id is None or chunk.case_id is None:
        raise ValueError("attachment Child chunks require tenant and Case scope")
    if not attachment_id or canonical_version < 1 or not embedding_config_version:
        raise ValueError("authoritative attachment identity and configuration are required")
    return MilvusChunkProjection(
        entity_id=build_attachment_entity_id(
            source_version_id=chunk.source_version_id,
            child_chunk_id=chunk.chunk_id,
            content_hash=chunk.search_text_hash,
            chunk_config_version=chunk.chunk_config_version,
            projection_config_version=chunk.search_projection_config_version,
        ),
        tenant_id=str(chunk.tenant_id),
        case_id=str(chunk.case_id),
        attachment_id=attachment_id,
        source_version_id=str(chunk.source_version_id),
        child_chunk_id=str(chunk.chunk_id),
        parent_chunk_id=str(chunk.parent_chunk_id),
        content_hash=chunk.search_text_hash,
        canonical_version=str(canonical_version),
        chunk_config_version=chunk.chunk_config_version,
        projection_config_version=chunk.search_projection_config_version,
        embedding_config_version=embedding_config_version,
        retrieval_config_version=chunk.search_projection_config_version,
        index_visibility=chunk.index_visibility,
        page_start=chunk.first_page_number,
        page_end=chunk.last_page_number,
        search_text=chunk.search_text,
    )
