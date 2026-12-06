"""Build Milvus filters only from trusted scope and structured request fields."""
from __future__ import annotations

import json
from typing import cast

from packages.schemas.experience import ExperienceSearchRequest
from packages.schemas.retrieval_types import (
    CaseAttachmentQuery,
    DomainRetrievalRequest,
    PolicyIssueQuery,
    RetrievalDomain,
    TrustedFilterSummary,
    TrustedMilvusFilter,
    TrustedRetrievalScope,
)


class RetrievalFilterRejected(PermissionError):
    """The requested domain or request shape is unavailable for trusted retrieval."""


# 1. 输入：调用方传入的 scope、request、domain。
# 2. 逻辑：组装上下文、请求或领域对象，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 TrustedMilvusFilter；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def build_trusted_milvus_filter(
    *,
    scope: TrustedRetrievalScope,
    request: DomainRetrievalRequest | ExperienceSearchRequest,
    domain: RetrievalDomain,
) -> TrustedMilvusFilter:
    """Create a server-owned scalar expression without accepting query-supplied filters."""
    if domain not in scope.allowed_domains:
        raise RetrievalFilterRejected("domain_not_authorized")
    if domain is RetrievalDomain.CASE_ATTACHMENT:
        return _case_attachment_filter(scope=scope, request=cast(DomainRetrievalRequest, request))
    if domain is RetrievalDomain.TENANT_POLICY:
        return _tenant_policy_filter(scope=scope, request=cast(DomainRetrievalRequest, request))
    if domain is RetrievalDomain.OFFICIAL_POLICY:
        return _official_policy_filter(scope=scope, request=cast(DomainRetrievalRequest, request))
    if domain is RetrievalDomain.TENANT_EXPERIENCE:
        return _tenant_experience_filter(scope=scope, request=request)
    raise RetrievalFilterRejected("domain_not_available")


# 1. 输入：调用方传入的 scope、request。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 TrustedMilvusFilter；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _case_attachment_filter(
    *, scope: TrustedRetrievalScope, request: DomainRetrievalRequest
) -> TrustedMilvusFilter:
    if not isinstance(request, CaseAttachmentQuery):
        raise RetrievalFilterRejected("request_does_not_match_domain")
    expression = _and(
        _equals("tenant_id", str(scope.tenant_id)),
        _equals("case_id", str(scope.case_id)),
        _equals("index_visibility", "searchable"),
    )
    return TrustedMilvusFilter(
        domain=RetrievalDomain.CASE_ATTACHMENT,
        expression=expression,
        summary=TrustedFilterSummary(
            domain=RetrievalDomain.CASE_ATTACHMENT,
            tenant_id=scope.tenant_id,
            case_id=scope.case_id,
            product_area=None,
            jurisdiction=None,
            applicability_date=None,
        ),
    )


# 1. 输入：调用方传入的 scope、request。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 TrustedMilvusFilter；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _tenant_policy_filter(
    *, scope: TrustedRetrievalScope, request: DomainRetrievalRequest
) -> TrustedMilvusFilter:
    if not isinstance(request, PolicyIssueQuery):
        raise RetrievalFilterRejected("request_does_not_match_domain")
    applicability_ordinal = request.applicability_date.toordinal()
    expression = _and(
        _equals("tenant_id", str(scope.tenant_id)),
        _equals("product_area", request.product_area),
        _equals("jurisdiction", request.jurisdiction),
        _equals("approval_status", "approved"),
        _equals("activation_status", "active"),
        _equals("index_visibility", "searchable"),
        f"effective_from <= {applicability_ordinal}",
        f"(effective_to == null || effective_to >= {applicability_ordinal})",
    )
    return TrustedMilvusFilter(
        domain=RetrievalDomain.TENANT_POLICY,
        expression=expression,
        summary=TrustedFilterSummary(
            domain=RetrievalDomain.TENANT_POLICY,
            tenant_id=scope.tenant_id,
            case_id=None,
            product_area=request.product_area,
            jurisdiction=request.jurisdiction,
            applicability_date=request.applicability_date,
        ),
    )


# 1. 输入：调用方传入的 scope、request。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 TrustedMilvusFilter；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _official_policy_filter(
    *, scope: TrustedRetrievalScope, request: DomainRetrievalRequest
) -> TrustedMilvusFilter:
    if not isinstance(request, PolicyIssueQuery):
        raise RetrievalFilterRejected("request_does_not_match_domain")
    authority_scope = scope.official_authority_scope
    if authority_scope is None:
        raise RetrievalFilterRejected("official_authority_scope_unavailable")
    if (
        authority_scope.product_area != request.product_area
        or authority_scope.jurisdiction != request.jurisdiction
    ):
        raise RetrievalFilterRejected("official_authority_scope_does_not_match_request")
    applicability_ordinal = request.applicability_date.toordinal()
    expression = _and(
        _in("source_id", tuple(str(source_id) for source_id in authority_scope.source_ids)),
        _equals("jurisdiction", request.jurisdiction),
        _equals("approval_status", "approved"),
        _equals("activation_status", "active"),
        _equals("index_visibility", "searchable"),
        f"effective_from <= {applicability_ordinal}",
        f"(effective_to == null || effective_to >= {applicability_ordinal})",
    )
    return TrustedMilvusFilter(
        domain=RetrievalDomain.OFFICIAL_POLICY,
        expression=expression,
        summary=TrustedFilterSummary(
            domain=RetrievalDomain.OFFICIAL_POLICY,
            tenant_id=None,
            case_id=None,
            product_area=request.product_area,
            jurisdiction=request.jurisdiction,
            applicability_date=request.applicability_date,
            official_scope_configuration_version_id=authority_scope.configuration_version_id,
            official_source_ids=authority_scope.source_ids,
        ),
    )


# 1. 输入：调用方传入的 scope、request。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 TrustedMilvusFilter；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _tenant_experience_filter(
    *, scope: TrustedRetrievalScope, request: DomainRetrievalRequest | ExperienceSearchRequest
) -> TrustedMilvusFilter:
    if not isinstance(request, ExperienceSearchRequest):
        raise RetrievalFilterRejected("request_does_not_match_domain")
    expression = _and(
        _equals("tenant_id", str(scope.tenant_id)),
        _equals("publication_status", "published"),
    )
    return TrustedMilvusFilter(
        domain=RetrievalDomain.TENANT_EXPERIENCE,
        expression=expression,
        summary=TrustedFilterSummary(
            domain=RetrievalDomain.TENANT_EXPERIENCE,
            tenant_id=scope.tenant_id,
            case_id=None,
            product_area=None,
            jurisdiction=None,
            applicability_date=None,
        ),
    )


# 1. 输入：调用方传入的 field、value。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _equals(field: str, value: str) -> str:
    return f"{field} == {json.dumps(value)}"


# 1. 输入：调用方传入的 field、values。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _in(field: str, values: tuple[str, ...]) -> str:
    return f"{field} in [{', '.join(json.dumps(value) for value in values)}]"


# 1. 输入：调用方传入的 *clauses。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def _and(*clauses: str) -> str:
    return " && ".join(clauses)
