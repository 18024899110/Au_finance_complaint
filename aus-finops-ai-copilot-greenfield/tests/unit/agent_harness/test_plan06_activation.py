"""Plan 06 activation is governed by immutable, evidence-bound references."""

import hashlib
import json
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.security import ActiveConfiguration, ConfigurationVersion, Tenant
from apps.api.app.services.agent_capability_service import AgentCapabilityService
from apps.api.app.services.agent_configuration_service import (
    AgentConfigurationKey,
    agent_configuration_bundle_hash,
)
from packages.agent_harness.capability_gate import AgentCapability
from packages.schemas.agent_types import AgentName
from packages.schemas.budget_types import BudgetDimension


def _hash(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def _agent_map(value: object) -> dict[str, object]:
    return {agent.value: value for agent in AgentName}


def _model_policy(agent: AgentName) -> dict[str, object]:
    return {
        "agent": agent.value,
        "primary": {
            "provider_id": "test-provider",
            "deployment_id": "test-deployment",
            "model_id": "test-model",
            "region": "test-region",
            "data_handling_policy_id": str(uuid4()),
            "configuration_version_id": str(uuid4()),
        },
        "fallback": None,
        "timeout_ms": 1,
        "max_output_tokens": 1,
        "transient_retry_limit": 0,
        "schema_correction_limit": 0,
        "circuit_failure_threshold": 1,
        "circuit_reset_ms": 1,
        "output_schema_version": "v1",
    }


async def _approved_bundle(
    session: AsyncSession, *, tenant_id: UUID
) -> dict[AgentConfigurationKey, ConfigurationVersion]:
    limits = {dimension.value: 1 for dimension in BudgetDimension}
    payloads: dict[AgentConfigurationKey, dict[str, object]] = {
        AgentConfigurationKey.GRAPH: {
            "graph_version": "v1",
            "agents": [agent.value for agent in AgentName],
            "allowed_edges": [["supervisor", "case_facts"], ["draft", "compliance"]],
        },
        AgentConfigurationKey.PROMPT_BUNDLE: {"prompt_versions": _agent_map("v1")},
        AgentConfigurationKey.MODEL_POLICY: {"policies": [_model_policy(agent) for agent in AgentName]},
        AgentConfigurationKey.BUDGET_POLICY: {
            "platform_limits": {"values": limits},
            "tenant_limits": {"values": limits},
        },
        AgentConfigurationKey.CONTEXT_POLICY: {"policy_versions": _agent_map("v1")},
        AgentConfigurationKey.TOOL_POLICY: {"allowlists": _agent_map([])},
    }
    records = {
        key: ConfigurationVersion(
            tenant_id=tenant_id,
            key=key.value,
            version=1,
            schema_version="v1",
            payload=payload,
            payload_hash=_hash(payload),
            status="approved",
            created_by=uuid4(),
        )
        for key, payload in payloads.items()
    }
    session.add_all(records.values())
    await session.flush()
    return records


def _activation_evidence(*, bundle_hash: str, protocol_hash: str = "a" * 64) -> dict[str, object]:
    subject = {
        "configuration_bundle_hash": bundle_hash,
        "template_hash": "a" * 64,
        "citation_ruleset_hash": "b" * 64,
        "deterministic_compliance_ruleset_hash": "c" * 64,
        "semantic_compliance_evaluator_hash": "d" * 64,
        "dataset_hash": "e" * 64,
        "experiment_protocol_hash": protocol_hash,
        "renderer_dependency_hash": "f" * 64,
        "checkpointer_dependency_hash": "0" * 64,
    }
    subject_hash = _hash(subject)
    return {
        "subject": subject,
        "validated_subject_hash": subject_hash,
        "evidence": [
            {
                "kind": kind,
                "artifact_id": f"test://{kind}",
                "content_hash": hashlib.sha256(kind.encode("ascii")).hexdigest(),
                "validated_subject_hash": subject_hash,
            }
            for kind in (
                "plan01_experiment_protocol",
                "plan05_graph_validation",
                "plan06_draft_compliance_gold_report",
                "model_configuration_approval",
                "renderer_dependency_validation",
                "checkpointer_validation",
                "migration_rehearsal",
                "end_to_end_validation",
                "security_validation",
                "business_uat_approval",
                "controlled_enablement_approval",
            )
        ],
    }


async def _activation(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    bundle: dict[AgentConfigurationKey, ConfigurationVersion],
    evidence: dict[str, object] | None,
) -> ConfigurationVersion:
    bundle_hash = agent_configuration_bundle_hash(bundle)
    payload: dict[str, object] = {
        "active_capabilities": [capability.value for capability in (
            AgentCapability.PLAN05_HARNESS,
            AgentCapability.FACTS_DOMAIN,
            AgentCapability.POLICY_DOMAIN,
            AgentCapability.DRAFT_DOMAIN,
            AgentCapability.CITATION_DOMAIN,
            AgentCapability.COMPLIANCE_DOMAIN,
        )],
        "graph_configuration_id": str(bundle[AgentConfigurationKey.GRAPH].configuration_version_id),
        "prompt_bundle_id": str(bundle[AgentConfigurationKey.PROMPT_BUNDLE].configuration_version_id),
        "model_policy_id": str(bundle[AgentConfigurationKey.MODEL_POLICY].configuration_version_id),
        "budget_policy_id": str(bundle[AgentConfigurationKey.BUDGET_POLICY].configuration_version_id),
        "context_policy_id": str(bundle[AgentConfigurationKey.CONTEXT_POLICY].configuration_version_id),
        "tool_policy_id": str(bundle[AgentConfigurationKey.TOOL_POLICY].configuration_version_id),
        "bundle_hash": bundle_hash,
    }
    if evidence is not None:
        payload["activation_evidence"] = evidence
    record = ConfigurationVersion(
        tenant_id=tenant_id,
        key="agent.runtime_activation.v1",
        version=1,
        schema_version="v1",
        payload=payload,
        payload_hash=_hash(payload),
        status="approved",
        created_by=uuid4(),
    )
    session.add(record)
    await session.flush()
    session.add(
        ActiveConfiguration(
            tenant_id=tenant_id,
            key=record.key,
            configuration_version_id=record.configuration_version_id,
        )
    )
    await session.commit()
    return record


@pytest.fixture
async def session() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as value:
        yield value
    await engine.dispose()


async def test_approved_configuration_without_plan06_evidence_remains_inactive(
    session: AsyncSession,
) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    bundle = await _approved_bundle(session, tenant_id=tenant.tenant_id)
    await _activation(session, tenant_id=tenant.tenant_id, bundle=bundle, evidence=None)

    with pytest.raises(LookupError, match="agent_harness_inactive"):
        await AgentCapabilityService(session).require_interactive_snapshot(tenant_id=tenant.tenant_id)


async def test_exact_complete_evidence_permits_an_isolated_plan06_snapshot(
    session: AsyncSession,
) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    bundle = await _approved_bundle(session, tenant_id=tenant.tenant_id)
    await _activation(
        session,
        tenant_id=tenant.tenant_id,
        bundle=bundle,
        evidence=_activation_evidence(bundle_hash=agent_configuration_bundle_hash(bundle)),
    )

    snapshot = await AgentCapabilityService(session).require_interactive_snapshot(tenant_id=tenant.tenant_id)

    assert snapshot.activation_evidence is not None
    assert snapshot.activation_evidence.subject.configuration_bundle_hash == snapshot.configuration_refs.bundle_hash


async def test_changed_protocol_hash_invalidates_the_approved_evidence(
    session: AsyncSession,
) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    bundle = await _approved_bundle(session, tenant_id=tenant.tenant_id)
    evidence = _activation_evidence(bundle_hash=agent_configuration_bundle_hash(bundle))
    subject = evidence["subject"]
    assert isinstance(subject, dict)
    subject["experiment_protocol_hash"] = "1" * 64
    await _activation(session, tenant_id=tenant.tenant_id, bundle=bundle, evidence=evidence)

    with pytest.raises(LookupError, match="agent_harness_inactive"):
        await AgentCapabilityService(session).require_interactive_snapshot(tenant_id=tenant.tenant_id)
