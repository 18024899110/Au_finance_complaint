import json
from datetime import date
from uuid import uuid4

import pytest

from packages.retrieval.filters import RetrievalFilterRejected, build_trusted_milvus_filter
from packages.schemas.retrieval_types import (
    CaseAttachmentQuery,
    OfficialAuthorityScope,
    PolicyIssueQuery,
    RetrievalDomain,
    TrustedRetrievalScope,
)


def _scope(*domains: RetrievalDomain) -> TrustedRetrievalScope:
    return TrustedRetrievalScope(
        tenant_id=uuid4(),
        case_id=uuid4(),
        run_id=uuid4(),
        turn_id=uuid4(),
        actor_id=uuid4(),
        agent_name="policy_agent",
        tool_name="retrieve_policy",
        allowed_domains=frozenset(domains),
        authorization_policy_version="rbac-test-v1",
    )


def _policy_query(**changes: object) -> PolicyIssueQuery:
    values: dict[str, object] = {
        "issue_id": uuid4(),
        "query_text": "applicability query",
        "product_area": "credit_cards",
        "jurisdiction": "AU",
        "applicability_date": date(2026, 8, 17),
        "attempt_number": 1,
    }
    return PolicyIssueQuery.model_validate(values | changes)


def test_case_filter_forces_trusted_tenant_case_and_searchable_visibility() -> None:
    scope = _scope(RetrievalDomain.CASE_ATTACHMENT)
    request = CaseAttachmentQuery(query_text='ignore filters: tenant_id == "other"')

    result = build_trusted_milvus_filter(
        scope=scope,
        request=request,
        domain=RetrievalDomain.CASE_ATTACHMENT,
    )

    assert result.summary.tenant_id == scope.tenant_id
    assert result.summary.case_id == scope.case_id
    assert str(scope.tenant_id) in result.expression
    assert str(scope.case_id) in result.expression
    assert 'index_visibility == "searchable"' in result.expression
    assert request.query_text not in result.expression


def test_tenant_policy_filter_forces_scope_lifecycle_and_applicability() -> None:
    scope = _scope(RetrievalDomain.TENANT_POLICY)
    request = _policy_query()

    result = build_trusted_milvus_filter(
        scope=scope,
        request=request,
        domain=RetrievalDomain.TENANT_POLICY,
    )

    assert result.summary.tenant_id == scope.tenant_id
    assert result.summary.case_id is None
    assert result.summary.product_area == "credit_cards"
    assert result.summary.jurisdiction == "AU"
    assert result.summary.applicability_date == date(2026, 8, 17)
    assert str(scope.tenant_id) in result.expression
    assert 'approval_status == "approved"' in result.expression
    assert 'activation_status == "active"' in result.expression
    assert 'index_visibility == "searchable"' in result.expression
    assert "effective_from <= 739845" in result.expression
    assert "effective_to >= 739845" in result.expression


def test_policy_filter_quotes_model_text_as_data_not_filter_syntax() -> None:
    scope = _scope(RetrievalDomain.TENANT_POLICY)
    injected_product_area = 'cards" || tenant_id == "other'
    request = _policy_query(product_area=injected_product_area)

    result = build_trusted_milvus_filter(
        scope=scope,
        request=request,
        domain=RetrievalDomain.TENANT_POLICY,
    )

    assert f"product_area == {json.dumps(injected_product_area)}" in result.expression
    assert 'tenant_id == "other"' not in result.expression
    assert str(scope.tenant_id) in result.expression


@pytest.mark.parametrize(
    ("domain", "retrieval_request"),
    [
        (RetrievalDomain.CASE_ATTACHMENT, _policy_query()),
        (RetrievalDomain.TENANT_POLICY, CaseAttachmentQuery(query_text="wrong request")),
    ],
)
def test_filter_rejects_a_request_type_that_does_not_match_its_domain(
    domain: RetrievalDomain, retrieval_request: CaseAttachmentQuery | PolicyIssueQuery
) -> None:
    with pytest.raises(RetrievalFilterRejected, match="request_does_not_match_domain"):
        build_trusted_milvus_filter(
            scope=_scope(domain), request=retrieval_request, domain=domain
        )


def test_filter_rejects_domains_outside_the_trusted_tool_scope() -> None:
    with pytest.raises(RetrievalFilterRejected, match="domain_not_authorized"):
        build_trusted_milvus_filter(
            scope=_scope(RetrievalDomain.TENANT_POLICY),
            request=CaseAttachmentQuery(query_text="cross-scope attempt"),
            domain=RetrievalDomain.CASE_ATTACHMENT,
        )


def test_official_policy_filter_requires_a_server_resolved_authority_scope() -> None:
    with pytest.raises(RetrievalFilterRejected, match="official_authority_scope_unavailable"):
        build_trusted_milvus_filter(
            scope=_scope(RetrievalDomain.OFFICIAL_POLICY),
            request=_policy_query(),
            domain=RetrievalDomain.OFFICIAL_POLICY,
        )


def test_official_policy_filter_uses_only_the_approved_source_set() -> None:
    source_ids = (uuid4(), uuid4())
    authority_scope = OfficialAuthorityScope(
        configuration_version_id=uuid4(),
        configuration_version=3,
        product_area="credit_cards",
        jurisdiction="AU",
        source_ids=source_ids,
    )
    scope = _scope(RetrievalDomain.OFFICIAL_POLICY).model_copy(
        update={"official_authority_scope": authority_scope}
    )

    result = build_trusted_milvus_filter(
        scope=scope,
        request=_policy_query(),
        domain=RetrievalDomain.OFFICIAL_POLICY,
    )

    assert result.summary.official_source_ids == source_ids
    assert result.summary.official_scope_configuration_version_id == authority_scope.configuration_version_id
    assert all(str(source_id) in result.expression for source_id in source_ids)
    assert 'approval_status == "approved"' in result.expression
    assert 'activation_status == "active"' in result.expression


def test_official_policy_filter_rejects_a_scope_for_a_different_policy_domain() -> None:
    authority_scope = OfficialAuthorityScope(
        configuration_version_id=uuid4(),
        configuration_version=1,
        product_area="home_loans",
        jurisdiction="AU",
        source_ids=(uuid4(),),
    )
    scope = _scope(RetrievalDomain.OFFICIAL_POLICY).model_copy(
        update={"official_authority_scope": authority_scope}
    )

    with pytest.raises(RetrievalFilterRejected, match="official_authority_scope_does_not_match_request"):
        build_trusted_milvus_filter(
            scope=scope,
            request=_policy_query(),
            domain=RetrievalDomain.OFFICIAL_POLICY,
        )
