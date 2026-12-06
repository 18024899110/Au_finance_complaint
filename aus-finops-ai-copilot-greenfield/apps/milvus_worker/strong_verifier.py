"""Validate exact Strong primary-key readback without vector Search."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass

from apps.milvus_worker.experience_projection_builder import MilvusExperienceProjection
from apps.milvus_worker.policy_projection_builder import (
    OfficialPolicyProjection,
    TenantPolicyProjection,
)
from apps.milvus_worker.projection_builder import MilvusChunkProjection

MilvusIndexProjection = (
    MilvusChunkProjection | TenantPolicyProjection | OfficialPolicyProjection | MilvusExperienceProjection
)


@dataclass(frozen=True, slots=True)
class StrongVerificationResult:
    verified: bool
    identity_hash: str
    projection_hash: str
    metadata: dict[str, object]


# 1. 输入：调用方传入的 expected、observed。
# 2. 逻辑：校验数据、权限或完整性，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 StrongVerificationResult；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def verify_strong_readback(
    *, expected: MilvusIndexProjection, observed: Mapping[str, object]
) -> StrongVerificationResult:
    expected_fields = _expected_fields(expected=expected)
    identity_hash = _hash(expected_fields)
    projection_hash = _hash({"search_text_hash": hashlib.sha256(expected.search_text.encode()).hexdigest()})
    verified = all(observed.get(field) == value for field, value in expected_fields.items())
    return StrongVerificationResult(
        verified=verified,
        identity_hash=identity_hash,
        projection_hash=projection_hash,
        metadata={"expected_fields": sorted(expected_fields), "observed_entity_id": observed.get("entity_id")},
    )


# 1. 输入：调用方传入的 entity_id、observed。
# 2. 逻辑：校验数据、权限或完整性，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 StrongVerificationResult；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def verify_strong_delete_readback(
    *, entity_id: str, observed: Mapping[str, object] | None
) -> StrongVerificationResult:
    """A deletion is complete only when Strong primary-key readback finds no entity."""
    expected = {"entity_id": entity_id}
    return StrongVerificationResult(
        verified=observed is None,
        identity_hash=_hash(expected),
        projection_hash=_hash({"deleted_entity_id": entity_id}),
        metadata={"expected_entity_id": entity_id, "observed_entity_id": None if observed is None else observed.get("entity_id")},
    )


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _hash(value: Mapping[str, object]) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


# 1. 输入：调用方传入的 expected。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _expected_fields(*, expected: MilvusIndexProjection) -> dict[str, object]:
    if isinstance(expected, MilvusChunkProjection):
        return {
            "entity_id": expected.entity_id,
            "tenant_id": expected.tenant_id,
            "case_id": expected.case_id,
            "attachment_id": expected.attachment_id,
            "source_version_id": expected.source_version_id,
            "child_chunk_id": expected.child_chunk_id,
            "parent_chunk_id": expected.parent_chunk_id,
            "content_hash": expected.content_hash,
            "canonical_version": expected.canonical_version,
            "chunk_config_version": expected.chunk_config_version,
            "projection_config_version": expected.projection_config_version,
            "embedding_config_version": expected.embedding_config_version,
            "retrieval_config_version": expected.retrieval_config_version,
            "index_visibility": expected.index_visibility,
            "page_start": expected.page_start,
            "page_end": expected.page_end,
        }
    if isinstance(expected, MilvusExperienceProjection):
        return {
            "entity_id": expected.entity_id,
            "tenant_id": expected.tenant_id,
            "authoritative_chunk_id": expected.authoritative_chunk_id,
            "parent_chunk_id": expected.parent_chunk_id,
            "experience_id": expected.experience_id,
            "experience_version_id": expected.experience_version_id,
            "content_hash": expected.content_hash,
            "chunk_config_version": expected.chunk_config_version,
            "projection_config_version": expected.projection_config_version,
            "embedding_config_version": expected.embedding_config_version,
            "retrieval_config_version": expected.retrieval_config_version,
            "privacy_assessment_id": expected.privacy_assessment_id,
            "privacy_approval_id": expected.privacy_approval_id,
            "knowledge_approval_id": expected.knowledge_approval_id,
            "publication_status": expected.publication_status,
        }
    fields = {
        "entity_id": expected.entity_id,
        "source_id": expected.source_id,
        "source_version_id": expected.source_version_id,
        "child_chunk_id": expected.child_chunk_id,
        "parent_chunk_id": expected.parent_chunk_id,
        "content_hash": expected.content_hash,
        "chunk_config_version": expected.chunk_config_version,
        "projection_config_version": expected.projection_config_version,
        "embedding_config_version": expected.embedding_config_version,
        "retrieval_config_version": expected.retrieval_config_version,
        "approval_status": expected.approval_status,
        "activation_status": expected.activation_status,
        "index_visibility": expected.index_visibility,
        "effective_from": expected.effective_from,
        "effective_to": expected.effective_to,
        "page_start": expected.page_start,
        "page_end": expected.page_end,
    }
    if isinstance(expected, TenantPolicyProjection):
        return fields | {
            "tenant_id": expected.tenant_id,
            "policy_id": expected.policy_id,
            "product_area": expected.product_area,
            "jurisdiction": expected.jurisdiction,
        }
    return fields | {
        "official_policy_id": expected.official_policy_id,
        "authority": expected.authority,
        "jurisdiction": expected.jurisdiction,
        "snapshot_version": expected.snapshot_version,
    }
