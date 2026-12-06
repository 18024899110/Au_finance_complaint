"""Worker Plan 06 ports require an evidence-bound activation snapshot."""

from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apps.api.app.domain.compliance.types import ComplianceRuleSet
from apps.worker.worker.agent.plan06_domain_ports import (
    Plan06DomainConfiguration,
    Plan06RuntimeNotActive,
    build_plan06_domain_ports,
)
from packages.agent_harness.capability_gate import AgentCapability, CapabilitySnapshot
from packages.schemas.agent_types import AgentRuntimeConfigurationRef


def _snapshot(*, with_evidence: bool) -> CapabilitySnapshot:
    refs = AgentRuntimeConfigurationRef(
        graph_configuration_id=uuid4(),
        prompt_bundle_id=uuid4(),
        model_policy_id=uuid4(),
        budget_policy_id=uuid4(),
        context_policy_id=uuid4(),
        tool_policy_id=uuid4(),
        capability_activation_id=uuid4(),
        bundle_hash="a" * 64,
    )
    evidence = None
    if with_evidence:
        from packages.agent_harness.capability_gate import (
            ActivationEvidenceRef,
            ActivationEvidenceSubject,
            RuntimeActivationEvidence,
        )

        subject = ActivationEvidenceSubject(
            configuration_bundle_hash=refs.bundle_hash,
            template_hash="b" * 64,
            citation_ruleset_hash="c" * 64,
            deterministic_compliance_ruleset_hash="d" * 64,
            semantic_compliance_evaluator_hash="e" * 64,
            dataset_hash="f" * 64,
            experiment_protocol_hash="0" * 64,
            renderer_dependency_hash="1" * 64,
            checkpointer_dependency_hash="2" * 64,
        )
        evidence = RuntimeActivationEvidence(
            subject=subject,
            validated_subject_hash=subject.content_hash(),
            evidence=tuple(
                ActivationEvidenceRef(
                    kind=kind,
                    artifact_id=f"test://{kind}",
                    content_hash="3" * 64,
                    validated_subject_hash=subject.content_hash(),
                )
                for kind in RuntimeActivationEvidence.required_kinds()
            ),
        )
    return CapabilitySnapshot(
        activation_id=refs.capability_activation_id,
        active=frozenset(
            {
                AgentCapability.PLAN05_HARNESS,
                AgentCapability.FACTS_DOMAIN,
                AgentCapability.POLICY_DOMAIN,
                AgentCapability.DRAFT_DOMAIN,
                AgentCapability.CITATION_DOMAIN,
                AgentCapability.COMPLIANCE_DOMAIN,
            }
        ),
        configuration_refs=refs,
        snapshot_hash="4" * 64,
        activation_evidence=evidence,
    )


def _configuration() -> Plan06DomainConfiguration:
    ruleset = ComplianceRuleSet(
        ruleset_version="test-v1",
        finding_severity_floors={},
        reviewable_finding_types=frozenset(),
        hard_block_finding_types=frozenset(),
        ruleset_hash="5" * 64,
    )
    return Plan06DomainConfiguration(rulesets={ruleset.ruleset_version: ruleset})


def _unused_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker()


def test_worker_cannot_install_real_ports_without_activation_evidence() -> None:
    with pytest.raises(Plan06RuntimeNotActive, match="activation evidence"):
        build_plan06_domain_ports(
            snapshot=_snapshot(with_evidence=False),
            configuration=_configuration(),
            session_factory=_unused_session_factory(),
        )


def test_worker_allows_real_ports_only_for_an_evidence_bound_snapshot() -> None:
    ports = build_plan06_domain_ports(
        snapshot=_snapshot(with_evidence=True),
        configuration=_configuration(),
        session_factory=_unused_session_factory(),
    )

    assert ports.draft.__class__.__name__ == "Plan06DraftDomainAdapter"
    assert ports.compliance.__class__.__name__ == "Plan06ComplianceDomainAdapter"
