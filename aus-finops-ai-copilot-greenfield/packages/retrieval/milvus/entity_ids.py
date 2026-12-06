"""Deterministic identity for rebuildable attachment retrieval entities."""
from __future__ import annotations

from hashlib import sha256
from uuid import UUID


# 1. 输入：调用方传入的 source_version_id、child_chunk_id、content_hash、chunk_config_version、projection_config_version。
# 2. 逻辑：组装上下文、请求或领域对象，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def build_attachment_entity_id(
    *,
    source_version_id: UUID,
    child_chunk_id: UUID,
    content_hash: str,
    chunk_config_version: str,
    projection_config_version: str,
) -> str:
    parts = (
        ("source_version", str(source_version_id)),
        ("child_chunk", str(child_chunk_id)),
        ("content_hash", content_hash),
        ("chunk_config", chunk_config_version),
        ("projection_config", projection_config_version),
    )
    digest = sha256()
    for label, value in parts:
        for part in (label, value):
            encoded = part.encode("utf-8")
            digest.update(len(encoded).to_bytes(8, "big"))
            digest.update(encoded)
    return digest.hexdigest()


# 1. 输入：调用方传入的 source_version_id、child_chunk_id、content_hash、chunk_config_version、projection_config_version。
# 2. 逻辑：组装上下文、请求或领域对象，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def build_policy_entity_id(
    *,
    source_version_id: UUID,
    child_chunk_id: UUID,
    content_hash: str,
    chunk_config_version: str,
    projection_config_version: str,
) -> str:
    """Build an ID shared by tenant and official policy projections.

    Policy family is expressed by the physical Collection, so it must not become untrusted entity
    metadata or duplicate the same authoritative child projection within a Collection.
    """

    return build_attachment_entity_id(
        source_version_id=source_version_id,
        child_chunk_id=child_chunk_id,
        content_hash=content_hash,
        chunk_config_version=chunk_config_version,
        projection_config_version=projection_config_version,
    )
