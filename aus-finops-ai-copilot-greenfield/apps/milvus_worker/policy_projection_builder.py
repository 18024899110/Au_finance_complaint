"""Build restricted policy-family Milvus projections from PostgreSQL truth.

These records are rebuildable retrieval copies.  They deliberately exclude canonical
body text, Case scope, and every field not declared by the family-specific schema.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import TypedDict
from uuid import UUID

from apps.api.app.domain.search_index.idempotency import build_milvus_entity_id
from apps.api.app.models.attachment import SourceChunk
from packages.schemas.ownership_types import KnowledgeScopeKind
from packages.schemas.policy_types import (
    OfficialSnapshotRef,
    PolicyActivationStatus,
    PolicyApprovalStatus,
    PolicyVersionRef,
)
from packages.schemas.search_index_types import IndexVisibility, SearchCollectionFamily


class PolicyProjectionUnavailable(ValueError):
    """The authoritative inputs are not safe to project into the requested family."""


class _CommonProjectionFields(TypedDict):
    source_id: str
    source_version_id: str
    child_chunk_id: str
    parent_chunk_id: str
    content_hash: str
    chunk_config_version: str
    projection_config_version: str
    embedding_config_version: str
    retrieval_config_version: str
    approval_status: str
    activation_status: str
    index_visibility: str
    effective_from: int
    effective_to: int | None
    indexed_at: int
    page_start: int
    page_end: int
    search_text: str


@dataclass(frozen=True, slots=True)
class TenantPolicyProjection:
    entity_id: str
    tenant_id: str
    policy_id: str
    product_area: str
    jurisdiction: str
    source_id: str
    source_version_id: str
    child_chunk_id: str
    parent_chunk_id: str
    content_hash: str
    chunk_config_version: str
    projection_config_version: str
    embedding_config_version: str
    retrieval_config_version: str
    approval_status: str
    activation_status: str
    index_visibility: str
    effective_from: int
    effective_to: int | None
    indexed_at: int
    page_start: int
    page_end: int
    search_text: str

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 TenantPolicyProjection 所属的业务约束。
    # 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def to_milvus_record(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class OfficialPolicyProjection:
    entity_id: str
    official_policy_id: str
    authority: str
    jurisdiction: str
    snapshot_version: int
    source_id: str
    source_version_id: str
    child_chunk_id: str
    parent_chunk_id: str
    content_hash: str
    chunk_config_version: str
    projection_config_version: str
    embedding_config_version: str
    retrieval_config_version: str
    approval_status: str
    activation_status: str
    index_visibility: str
    effective_from: int
    effective_to: int | None
    indexed_at: int
    page_start: int
    page_end: int
    search_text: str

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 OfficialPolicyProjection 所属的业务约束。
    # 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def to_milvus_record(self) -> dict[str, object]:
        return asdict(self)


# 1. 输入：调用方传入的 chunk、policy、collection_family、embedding_config_version、retrieval_config_version、indexed_at。
# 2. 逻辑：组装任务、投影或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 TenantPolicyProjection；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def build_tenant_policy_projection(
    *,
    chunk: SourceChunk,
    policy: PolicyVersionRef,
    collection_family: SearchCollectionFamily,
    embedding_config_version: str,
    retrieval_config_version: str,
    indexed_at: datetime,
) -> TenantPolicyProjection:
    """Build a staged tenant-policy projection from an approved pending policy version."""
    _validate_family(
        collection_family=collection_family,
        expected=SearchCollectionFamily.TENANT_POLICY_CHUNKS,
    )
    _validate_chunk(
        chunk=chunk,
        source_id=policy.source_id,
        source_version_id=policy.source_version_id,
        expected_scope=KnowledgeScopeKind.TENANT,
    )
    _validate_staged_status(
        approval_status=policy.approval_status,
        activation_status=policy.activation_status,
    )
    _validate_effective_dates(
        effective_from=policy.applicability.effective_from,
        effective_to=policy.applicability.effective_to,
    )
    _validate_projection_config(
        chunk=chunk,
        embedding_config_version=embedding_config_version,
        retrieval_config_version=retrieval_config_version,
    )
    return TenantPolicyProjection(
        entity_id=_entity_id(
            collection_family=collection_family,
            source_version_id=policy.source_version_id,
            chunk_id=chunk.chunk_id,
            embedding_config_version=embedding_config_version,
        ),
        tenant_id=str(chunk.tenant_id),
        policy_id=str(policy.policy_id),
        product_area=policy.applicability.product_area,
        jurisdiction=policy.applicability.jurisdiction,
        **_common_fields(
            chunk=chunk,
            source_id=policy.source_id,
            source_version_id=policy.source_version_id,
            embedding_config_version=embedding_config_version,
            retrieval_config_version=retrieval_config_version,
            approval_status=policy.approval_status,
            activation_status=policy.activation_status,
            effective_from=policy.applicability.effective_from,
            effective_to=policy.applicability.effective_to,
            indexed_at=indexed_at,
        ),
    )


# 1. 输入：调用方传入的 chunk、snapshot、collection_family、embedding_config_version、retrieval_config_version、indexed_at。
# 2. 逻辑：组装任务、投影或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 OfficialPolicyProjection；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def build_official_policy_projection(
    *,
    chunk: SourceChunk,
    snapshot: OfficialSnapshotRef,
    collection_family: SearchCollectionFamily,
    embedding_config_version: str,
    retrieval_config_version: str,
    indexed_at: datetime,
) -> OfficialPolicyProjection:
    """Build a staged official-policy projection without tenant or Case scope."""
    _validate_family(
        collection_family=collection_family,
        expected=SearchCollectionFamily.OFFICIAL_POLICY_CHUNKS,
    )
    _validate_chunk(
        chunk=chunk,
        source_id=snapshot.source_id,
        source_version_id=snapshot.source_version_id,
        expected_scope=KnowledgeScopeKind.PLATFORM,
    )
    _validate_staged_status(
        approval_status=snapshot.approval_status,
        activation_status=snapshot.activation_status,
    )
    _validate_effective_dates(
        effective_from=snapshot.effective_from,
        effective_to=snapshot.effective_to,
    )
    _validate_projection_config(
        chunk=chunk,
        embedding_config_version=embedding_config_version,
        retrieval_config_version=retrieval_config_version,
    )
    return OfficialPolicyProjection(
        entity_id=_entity_id(
            collection_family=collection_family,
            source_version_id=snapshot.source_version_id,
            chunk_id=chunk.chunk_id,
            embedding_config_version=embedding_config_version,
        ),
        official_policy_id=str(snapshot.snapshot_id),
        authority=snapshot.authority,
        jurisdiction=snapshot.jurisdiction,
        snapshot_version=snapshot.snapshot_version,
        **_common_fields(
            chunk=chunk,
            source_id=snapshot.source_id,
            source_version_id=snapshot.source_version_id,
            embedding_config_version=embedding_config_version,
            retrieval_config_version=retrieval_config_version,
            approval_status=snapshot.approval_status,
            activation_status=snapshot.activation_status,
            effective_from=snapshot.effective_from,
            effective_to=snapshot.effective_to,
            indexed_at=indexed_at,
        ),
    )


# 1. 输入：调用方传入的 collection_family、expected。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _validate_family(
    *, collection_family: SearchCollectionFamily, expected: SearchCollectionFamily
) -> None:
    if collection_family is not expected:
        raise PolicyProjectionUnavailable("wrong_collection_family")


# 1. 输入：调用方传入的 chunk、source_id、source_version_id、expected_scope。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _validate_chunk(
    *,
    chunk: SourceChunk,
    source_id: UUID,
    source_version_id: UUID,
    expected_scope: KnowledgeScopeKind,
) -> None:
    if chunk.scope_kind != expected_scope.value:
        raise PolicyProjectionUnavailable("chunk_scope_mismatch")
    if (expected_scope is KnowledgeScopeKind.TENANT) != (chunk.tenant_id is not None):
        raise PolicyProjectionUnavailable("chunk_tenant_scope_mismatch")
    if chunk.case_id is not None:
        raise PolicyProjectionUnavailable("policy_chunk_cannot_have_case_scope")
    if chunk.chunk_kind != "child" or chunk.parent_chunk_id is None:
        raise PolicyProjectionUnavailable("policy_projection_requires_child_chunk")
    if chunk.lifecycle_status != "active" or chunk.index_visibility != IndexVisibility.STAGED.value:
        raise PolicyProjectionUnavailable("chunk_is_not_staged_and_active")
    if chunk.source_id != source_id or chunk.source_version_id != source_version_id:
        raise PolicyProjectionUnavailable("source_identity_mismatch")
    if not chunk.search_text or not chunk.search_text_hash:
        raise PolicyProjectionUnavailable("search_projection_is_missing")


# 1. 输入：调用方传入的 approval_status、activation_status。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _validate_staged_status(
    *, approval_status: PolicyApprovalStatus, activation_status: PolicyActivationStatus
) -> None:
    if approval_status is not PolicyApprovalStatus.APPROVED:
        raise PolicyProjectionUnavailable("policy_is_not_approved")
    if activation_status is not PolicyActivationStatus.PENDING_INDEX:
        raise PolicyProjectionUnavailable("policy_is_not_pending_index")


# 1. 输入：调用方传入的 effective_from、effective_to。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _validate_effective_dates(*, effective_from: date, effective_to: date | None) -> None:
    if effective_to is not None and effective_to < effective_from:
        raise PolicyProjectionUnavailable("invalid_effective_date_range")


# 1. 输入：调用方传入的 chunk、embedding_config_version、retrieval_config_version。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _validate_projection_config(
    *,
    chunk: SourceChunk,
    embedding_config_version: str,
    retrieval_config_version: str,
) -> None:
    if not embedding_config_version or not retrieval_config_version:
        raise PolicyProjectionUnavailable("projection_configuration_is_missing")
    if chunk.search_projection_config_version != retrieval_config_version:
        raise PolicyProjectionUnavailable("projection_config_mismatch")


# 1. 输入：调用方传入的 collection_family、source_version_id、chunk_id、embedding_config_version。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _entity_id(
    *,
    collection_family: SearchCollectionFamily,
    source_version_id: UUID,
    chunk_id: UUID,
    embedding_config_version: str,
) -> str:
    return build_milvus_entity_id(
        collection_family=collection_family,
        source_version_id=source_version_id,
        chunk_id=chunk_id,
        embedding_config_version=embedding_config_version,
    )


# 1. 输入：调用方传入的 chunk、source_id、source_version_id、embedding_config_version、retrieval_config_version、approval_status、activation_status、effective_from、effective_to、indexed_at。
# 2. 逻辑：执行该函数所属的后台处理职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 _CommonProjectionFields；异常场景按调用约定显式失败。
# 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
def _common_fields(
    *,
    chunk: SourceChunk,
    source_id: UUID,
    source_version_id: UUID,
    embedding_config_version: str,
    retrieval_config_version: str,
    approval_status: PolicyApprovalStatus,
    activation_status: PolicyActivationStatus,
    effective_from: date,
    effective_to: date | None,
    indexed_at: datetime,
) -> _CommonProjectionFields:
    return {
        "source_id": str(source_id),
        "source_version_id": str(source_version_id),
        "child_chunk_id": str(chunk.chunk_id),
        "parent_chunk_id": str(chunk.parent_chunk_id),
        "content_hash": chunk.search_text_hash,
        "chunk_config_version": chunk.chunk_config_version,
        "projection_config_version": chunk.search_projection_config_version,
        "embedding_config_version": embedding_config_version,
        "retrieval_config_version": retrieval_config_version,
        "approval_status": approval_status.value,
        "activation_status": activation_status.value,
        "index_visibility": IndexVisibility.STAGED.value,
        "effective_from": effective_from.toordinal(),
        "effective_to": effective_to.toordinal() if effective_to is not None else None,
        "indexed_at": int(indexed_at.timestamp() * 1000),
        "page_start": chunk.first_page_number,
        "page_end": chunk.last_page_number,
        "search_text": chunk.search_text,
    }
