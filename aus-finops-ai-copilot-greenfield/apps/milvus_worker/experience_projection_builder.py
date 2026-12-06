"""Build a Milvus-only projection for a published tenant experience version."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from uuid import UUID

from apps.api.app.domain.search_index.idempotency import build_experience_milvus_entity_id
from apps.api.app.models.historical_experience import (
    ExperienceChunk,
    ExperienceVersionLifecycleState,
)


class ExperienceProjectionUnavailable(ValueError):
    """The authoritative experience rows are not safe for indexing."""


@dataclass(frozen=True, slots=True)
class MilvusExperienceProjection:
    entity_id: str
    tenant_id: str
    authoritative_chunk_id: str
    parent_chunk_id: str
    experience_id: str
    experience_version_id: str
    content_hash: str
    chunk_config_version: str
    projection_config_version: str
    embedding_config_version: str
    retrieval_config_version: str
    privacy_assessment_id: str
    privacy_approval_id: str
    knowledge_approval_id: str
    publication_status: str
    search_text: str

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 MilvusExperienceProjection 所属的业务约束。
    # 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def to_milvus_record(self) -> dict[str, object]:
        return asdict(self)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 MilvusExperienceProjection 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    @property
    def child_chunk_id(self) -> str:
        """Common Worker contract name used by the generic index runner."""
        return self.authoritative_chunk_id

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 MilvusExperienceProjection 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    @property
    def source_version_id(self) -> str:
        return self.experience_version_id


# 1. 输入：调用方传入的 chunk、tenant_id、experience_id、lifecycle、embedding_config_version、retrieval_config_version、processing_config_version。
# 2. 逻辑：组装任务、投影或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 MilvusExperienceProjection；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def build_experience_projection(
    *,
    chunk: ExperienceChunk,
    tenant_id: UUID,
    experience_id: UUID,
    lifecycle: ExperienceVersionLifecycleState,
    embedding_config_version: str,
    retrieval_config_version: str,
    processing_config_version: str,
) -> MilvusExperienceProjection:
    if chunk.chunk_kind != "child" or chunk.parent_chunk_id is None:
        raise ExperienceProjectionUnavailable("experience_projection_requires_child")
    if chunk.tenant_id != tenant_id or lifecycle.tenant_id != tenant_id:
        raise ExperienceProjectionUnavailable("experience_projection_tenant_mismatch")
    if lifecycle.privacy_approval_id is None or lifecycle.knowledge_approval_id is None:
        raise ExperienceProjectionUnavailable("experience_approvals_missing")
    if lifecycle.privacy_assessment_id is None:
        raise ExperienceProjectionUnavailable("experience_privacy_assessment_missing")
    if not chunk.sanitized_text or not chunk.content_hash:
        raise ExperienceProjectionUnavailable("experience_chunk_content_missing")
    return MilvusExperienceProjection(
        entity_id=build_experience_milvus_entity_id(
            experience_id=experience_id,
            version_id=chunk.version_id,
            chunk_id=chunk.chunk_id,
            processing_config_version=processing_config_version,
        ),
        tenant_id=str(tenant_id),
        authoritative_chunk_id=str(chunk.chunk_id),
        parent_chunk_id=str(chunk.parent_chunk_id),
        experience_id=str(experience_id),
        experience_version_id=str(chunk.version_id),
        content_hash=chunk.content_hash,
        chunk_config_version=chunk.chunk_config_version,
        projection_config_version=retrieval_config_version,
        embedding_config_version=embedding_config_version,
        retrieval_config_version=retrieval_config_version,
        privacy_assessment_id=str(lifecycle.privacy_assessment_id),
        privacy_approval_id=str(lifecycle.privacy_approval_id),
        knowledge_approval_id=str(lifecycle.knowledge_approval_id),
        publication_status=lifecycle.lifecycle_status,
        search_text=chunk.sanitized_text,
    )
