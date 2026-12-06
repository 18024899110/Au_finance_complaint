"""Collection-admin-only creation of versioned physical Milvus Collections."""
from __future__ import annotations

from typing import Protocol

from packages.retrieval.milvus.schemas import (
    AttachmentCollectionConfig,
    OfficialPolicyCollectionConfig,
    TenantExperienceCollectionConfig,
    TenantPolicyCollectionConfig,
)
from packages.retrieval.milvus_access import (
    MilvusOperation,
    MilvusServiceAccount,
    require_milvus_capability,
)


class AttachmentCollectionAdminClient(Protocol):
    # 1. 输入：调用方传入的 self、config。
    # 2. 逻辑：创建新的领域对象或调用请求，并遵守 AttachmentCollectionAdminClient 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def create_attachment_collection(self, *, config: AttachmentCollectionConfig) -> None: ...

    # 1. 输入：调用方传入的 self、config。
    # 2. 逻辑：创建新的领域对象或调用请求，并遵守 AttachmentCollectionAdminClient 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def create_tenant_policy_collection(
        self, *, config: TenantPolicyCollectionConfig
    ) -> None: ...

    # 1. 输入：调用方传入的 self、config。
    # 2. 逻辑：创建新的领域对象或调用请求，并遵守 AttachmentCollectionAdminClient 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def create_official_policy_collection(
        self, *, config: OfficialPolicyCollectionConfig
    ) -> None: ...

    # 1. 输入：调用方传入的 self、config。
    # 2. 逻辑：创建新的领域对象或调用请求，并遵守 AttachmentCollectionAdminClient 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def create_tenant_experience_collection(
        self, *, config: TenantExperienceCollectionConfig
    ) -> None: ...


class CollectionManager:
    """Creates candidates only; Alias approval and activation are a separate four-eyes workflow."""

    # 1. 输入：调用方传入的 self、account、client。
    # 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 CollectionManager 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def __init__(
        self, *, account: MilvusServiceAccount, client: AttachmentCollectionAdminClient
    ) -> None:
        require_milvus_capability(account, MilvusOperation.MANAGE_COLLECTION)
        self._client = client

    # 1. 输入：调用方传入的 self、config。
    # 2. 逻辑：创建新的领域对象或调用请求，并遵守 CollectionManager 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def create_version(self, *, config: AttachmentCollectionConfig) -> None:
        self._client.create_attachment_collection(config=config)

    # 1. 输入：调用方传入的 self、config。
    # 2. 逻辑：创建新的领域对象或调用请求，并遵守 CollectionManager 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def create_tenant_policy_version(self, *, config: TenantPolicyCollectionConfig) -> None:
        self._client.create_tenant_policy_collection(config=config)

    # 1. 输入：调用方传入的 self、config。
    # 2. 逻辑：创建新的领域对象或调用请求，并遵守 CollectionManager 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def create_official_policy_version(self, *, config: OfficialPolicyCollectionConfig) -> None:
        self._client.create_official_policy_collection(config=config)

    # 1. 输入：调用方传入的 self、config。
    # 2. 逻辑：创建新的领域对象或调用请求，并遵守 CollectionManager 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
    def create_tenant_experience_version(self, *, config: TenantExperienceCollectionConfig) -> None:
        self._client.create_tenant_experience_collection(config=config)
