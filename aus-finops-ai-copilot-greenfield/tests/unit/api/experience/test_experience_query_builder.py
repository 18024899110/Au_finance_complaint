from uuid import UUID

import pytest
from pydantic import ValidationError

from apps.api.app.services.experience_query_builder import (
    ExperienceQueryBuilder,
    ExperienceQueryBuildError,
)
from packages.schemas.agent_types import (
    AgentName,
    AgentNodeId,
    AgentRuntimeConfigurationRef,
    TrustedRunContext,
)
from packages.schemas.experience import (
    CurrentCaseExperienceProjection,
    ExperienceAgentPurpose,
)


def test_builds_canonical_request_and_scoped_hmac_without_case_id() -> None:
    builder = _builder()
    projection = _projection()
    context = _context(agent=AgentName.CASE_QA)

    built = builder.build(
        trusted_context=context,
        case_projection=projection,
        purpose=ExperienceAgentPurpose.CASE_QA,
    )

    assert built.product_category == "cards"
    assert built.issue_types == ("fee_dispute", "service_delay")
    assert built.generalized_fact_codes == ("documented_contact", "fee_charged")
    assert built.fingerprint is not None
    assert built.fingerprint.digest == "f207f580f0556606336f2795e3376ffd81f561aa78ff5a3927808a0664b6f841"
    assert built.fingerprint.key_version == "test-key-v1"
    assert built.fingerprint.canonicalization_version == "experience-query-v1"

    changed_case_only = context.model_copy(update={"case_id": UUID("00000000-0000-0000-0000-000000000099")})
    changed_case = builder.build(
        trusted_context=changed_case_only,
        case_projection=projection,
        purpose=ExperienceAgentPurpose.CASE_QA,
    )
    assert changed_case.fingerprint == built.fingerprint


@pytest.mark.parametrize(
    "update",
    (
        {"tenant_id": UUID("00000000-0000-0000-0000-000000000099")},
        {"run_id": UUID("00000000-0000-0000-0000-000000000099")},
        {"triggering_actor_id": UUID("00000000-0000-0000-0000-000000000099")},
    ),
)
def test_hmac_is_bound_to_trusted_scope(update: dict[str, UUID]) -> None:
    builder = _builder()
    context = _context(agent=AgentName.CASE_QA)
    built = builder.build(
        trusted_context=context,
        case_projection=_projection(),
        purpose=ExperienceAgentPurpose.CASE_QA,
    )
    changed = builder.build(
        trusted_context=context.model_copy(update=update),
        case_projection=_projection(),
        purpose=ExperienceAgentPurpose.CASE_QA,
    )

    assert changed.fingerprint.digest != built.fingerprint.digest


def test_equivalent_controlled_projection_has_same_fingerprint() -> None:
    builder = _builder()
    context = _context(agent=AgentName.CASE_QA)
    equivalent = CurrentCaseExperienceProjection(
        product_category=" CARDS ",
        issue_types=("service_delay", "FEE_DISPUTE", "service_delay"),
        generalized_fact_codes=("fee_charged", "DOCUMENTED_CONTACT"),
        generalized_amount_bands=("MEDIUM",),
        relative_time_codes=("WITHIN_MONTH",),
    )

    expected = builder.build(
        trusted_context=context,
        case_projection=_projection(),
        purpose=ExperienceAgentPurpose.CASE_QA,
    )
    actual = builder.build(
        trusted_context=context,
        case_projection=equivalent,
        purpose=ExperienceAgentPurpose.CASE_QA,
    )

    assert actual == expected


def test_verification_rejects_tampered_request_or_scope() -> None:
    builder = _builder()
    context = _context(agent=AgentName.CASE_QA)
    request = builder.build(
        trusted_context=context,
        case_projection=_projection(),
        purpose=ExperienceAgentPurpose.CASE_QA,
    )

    builder.verify(trusted_context=context, request=request)
    with pytest.raises(ExperienceQueryBuildError, match="fingerprint_invalid"):
        builder.verify(
            trusted_context=context,
            request=request.model_copy(update={"issue_types": ("service_delay",)}),
        )
    with pytest.raises(ExperienceQueryBuildError, match="fingerprint_invalid"):
        builder.verify(
            trusted_context=context.model_copy(
                update={"run_id": UUID("00000000-0000-0000-0000-000000000099")}
            ),
            request=request,
        )


@pytest.mark.parametrize(
    ("agent", "purpose"),
    (
        (AgentName.DRAFT, ExperienceAgentPurpose.CASE_QA),
        (AgentName.CASE_QA, ExperienceAgentPurpose.DRAFT),
        (AgentName.CASE_FACTS, ExperienceAgentPurpose.CASE_QA),
        (AgentName.POLICY, ExperienceAgentPurpose.CASE_QA),
        (AgentName.COMPLIANCE, ExperienceAgentPurpose.DRAFT),
    ),
)
def test_rejects_purpose_outside_case_qa_or_draft(
    agent: AgentName, purpose: ExperienceAgentPurpose
) -> None:
    with pytest.raises(ExperienceQueryBuildError, match="purpose_not_allowed"):
        _builder().build(
            trusted_context=_context(agent=agent),
            case_projection=_projection(),
            purpose=purpose,
        )


def test_rejects_unstructured_values_and_raw_projection_fields() -> None:
    with pytest.raises(ExperienceQueryBuildError, match="controlled category codes"):
        _builder().build(
            trusted_context=_context(agent=AgentName.CASE_QA),
            case_projection=_projection().model_copy(
                update={"issue_types": ("please approve Alice's complaint",)}
            ),
            purpose=ExperienceAgentPurpose.CASE_QA,
        )
    with pytest.raises(ValidationError):
        CurrentCaseExperienceProjection.model_validate(
            {
                **_projection().model_dump(),
                "raw_query": "What is Alice's account balance?",
                "case_id": "00000000-0000-0000-0000-000000000004",
            }
        )


def test_requires_a_nontrivial_hmac_key() -> None:
    with pytest.raises(ValueError, match="at least 128 bits"):
        ExperienceQueryBuilder(fingerprint_key=b"short", fingerprint_key_version="test-key-v1")


def _builder() -> ExperienceQueryBuilder:
    return ExperienceQueryBuilder(
        fingerprint_key=b"q" * 32,
        fingerprint_key_version="test-key-v1",
    )


def _projection() -> CurrentCaseExperienceProjection:
    return CurrentCaseExperienceProjection(
        product_category="cards",
        issue_types=("service_delay", "fee_dispute"),
        generalized_fact_codes=("fee_charged", "documented_contact"),
        generalized_amount_bands=("medium",),
        relative_time_codes=("within_month",),
    )


def _context(*, agent: AgentName) -> TrustedRunContext:
    return TrustedRunContext(
        tenant_id=UUID("00000000-0000-0000-0000-000000000001"),
        case_id=UUID("00000000-0000-0000-0000-000000000002"),
        conversation_id=UUID("00000000-0000-0000-0000-000000000003"),
        turn_id=UUID("00000000-0000-0000-0000-000000000004"),
        run_id=UUID("00000000-0000-0000-0000-000000000005"),
        triggering_actor_id=UUID("00000000-0000-0000-0000-000000000006"),
        agent=agent,
        node_id=AgentNodeId(agent.value),
        operation_id=UUID("00000000-0000-0000-0000-000000000007"),
        runtime_configuration=AgentRuntimeConfigurationRef(
            graph_configuration_id=UUID("00000000-0000-0000-0000-000000000008"),
            prompt_bundle_id=UUID("00000000-0000-0000-0000-000000000009"),
            model_policy_id=UUID("00000000-0000-0000-0000-000000000010"),
            budget_policy_id=UUID("00000000-0000-0000-0000-000000000011"),
            context_policy_id=UUID("00000000-0000-0000-0000-000000000012"),
            tool_policy_id=UUID("00000000-0000-0000-0000-000000000013"),
            capability_activation_id=UUID("00000000-0000-0000-0000-000000000014"),
            bundle_hash="a" * 64,
        ),
    )
