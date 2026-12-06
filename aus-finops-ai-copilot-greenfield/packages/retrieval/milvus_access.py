"""Closed service-account capability contracts for the Milvus integration."""

from enum import StrEnum


class MilvusServiceAccount(StrEnum):
    RETRIEVAL_SERVICE = "svc_retrieval_service"
    INDEX_WORKER = "svc_milvus_worker"
    COLLECTION_ADMIN = "svc_milvus_collection_admin"


class MilvusOperation(StrEnum):
    SEARCH = "search"
    QUERY_BY_ENTITY_ID = "query_by_entity_id"
    UPSERT = "upsert"
    DELETE = "delete"
    MANAGE_COLLECTION = "manage_collection"
    MANAGE_INDEX = "manage_index"
    SWITCH_ALIAS = "switch_alias"


MILVUS_CAPABILITIES: dict[MilvusServiceAccount, frozenset[MilvusOperation]] = {
    MilvusServiceAccount.RETRIEVAL_SERVICE: frozenset(
        {MilvusOperation.SEARCH, MilvusOperation.QUERY_BY_ENTITY_ID}
    ),
    MilvusServiceAccount.INDEX_WORKER: frozenset(
        {
            MilvusOperation.UPSERT,
            MilvusOperation.DELETE,
            MilvusOperation.QUERY_BY_ENTITY_ID,
        }
    ),
    MilvusServiceAccount.COLLECTION_ADMIN: frozenset(
        {
            MilvusOperation.MANAGE_COLLECTION,
            MilvusOperation.MANAGE_INDEX,
            MilvusOperation.SWITCH_ALIAS,
        }
    ),
}


# 1. 输入：调用方传入的 account、operation。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def require_milvus_capability(
    account: MilvusServiceAccount, operation: MilvusOperation
) -> None:
    if operation not in MILVUS_CAPABILITIES[account]:
        raise PermissionError(f"{account} cannot perform {operation}")
