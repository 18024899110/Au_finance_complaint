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
from packages.agent_harness.capability_gate import ActivationEvidenceKind
from packages.schemas.agent_types import AgentName
from packages.schemas.budget_types import BudgetDimension


def _payload_hash(payload: dict[str, object]) -> str:
    value = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def _agent_map(value: object) -> dict[str, object]:
    return {agent.value: value for agent in AgentName}


def _plan06_evidence(*, bundle_hash: str) -> dict[str, object]:
    subject = {
        "configuration_bundle_hash": bundle_hash,
        "template_hash": "a" * 64,
        "citation_ruleset_hash": "b" * 64,
        "deterministic_compliance_ruleset_hash": "c" * 64,
        "semantic_compliance_evaluator_hash": "d" * 64,
        "dataset_hash": "e" * 64,
        "experiment_protocol_hash": "f" * 64,
        "renderer_dependency_hash": "0" * 64,
        "checkpointer_dependency_hash": "1" * 64,
    }
    subject_hash = _payload_hash(subject)
    return {
        "subject": subject,
        "validated_subject_hash": subject_hash,
        "evidence": [
            {
                "kind": kind.value,
                "artifact_id": f"test://{kind.value}",
                "content_hash": _payload_hash(kind.value),
                "validated_subject_hash": subject_hash,
            }
            for kind in ActivationEvidenceKind
        ],
    }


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
        AgentConfigurationKey.MODEL_POLICY: {
            "policies": [_model_policy(agent) for agent in AgentName]
        },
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
            payload_hash=_payload_hash(payload),
            status="approved",
            created_by=uuid4(),
        )
        for key, payload in payloads.items()
    }
    session.add_all(records.values())
    await session.flush()
    return records


@pytest.fixture
async def session() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as value:
        yield value
    await engine.dispose()


async def test_missing_activation_configuration_fails_closed(session: AsyncSession) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.commit()
    with pytest.raises(LookupError, match="agent_harness_inactive"):
        await AgentCapabilityService(session).require_interactive_snapshot(tenant_id=tenant.tenant_id)


async def test_approved_complete_activation_returns_a_snapshot(session: AsyncSession) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    bundle = await _approved_bundle(session, tenant_id=tenant.tenant_id)
    bundle_hash = agent_configuration_bundle_hash(bundle)
    configuration = ConfigurationVersion(
        tenant_id=tenant.tenant_id,
        key="agent.runtime_activation.v1",
        version=1,
        schema_version="v1",
        payload={
            "active_capabilities": ["plan05_harness", "facts_domain", "policy_domain", "draft_domain", "citation_domain", "compliance_domain"],
            "graph_configuration_id": str(bundle[AgentConfigurationKey.GRAPH].configuration_version_id),
            "prompt_bundle_id": str(bundle[AgentConfigurationKey.PROMPT_BUNDLE].configuration_version_id),
            "model_policy_id": str(bundle[AgentConfigurationKey.MODEL_POLICY].configuration_version_id),
            "budget_policy_id": str(bundle[AgentConfigurationKey.BUDGET_POLICY].configuration_version_id),
            "context_policy_id": str(bundle[AgentConfigurationKey.CONTEXT_POLICY].configuration_version_id),
            "tool_policy_id": str(bundle[AgentConfigurationKey.TOOL_POLICY].configuration_version_id),
            "bundle_hash": bundle_hash,
            "activation_evidence": _plan06_evidence(bundle_hash=bundle_hash),
        },
        payload_hash="b" * 64,
        status="approved",
        created_by=uuid4(),
    )
    session.add(configuration)
    await session.flush()
    session.add(ActiveConfiguration(tenant_id=tenant.tenant_id, key=configuration.key, configuration_version_id=configuration.configuration_version_id))
    await session.commit()
    snapshot = await AgentCapabilityService(session).require_interactive_snapshot(tenant_id=tenant.tenant_id)
    assert snapshot.activation_id == configuration.configuration_version_id
    assert snapshot.configuration_refs.bundle_hash == bundle_hash


async def test_activation_with_a_changed_bundle_hash_fails_closed(session: AsyncSession) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    bundle = await _approved_bundle(session, tenant_id=tenant.tenant_id)
    activation = ConfigurationVersion(
        tenant_id=tenant.tenant_id,
        key="agent.runtime_activation.v1",
        version=1,
        schema_version="v1",
        payload={
            "active_capabilities": [capability for capability in ("plan05_harness", "facts_domain", "policy_domain", "draft_domain", "citation_domain", "compliance_domain")],
            "graph_configuration_id": str(bundle[AgentConfigurationKey.GRAPH].configuration_version_id),
            "prompt_bundle_id": str(bundle[AgentConfigurationKey.PROMPT_BUNDLE].configuration_version_id),
            "model_policy_id": str(bundle[AgentConfigurationKey.MODEL_POLICY].configuration_version_id),
            "budget_policy_id": str(bundle[AgentConfigurationKey.BUDGET_POLICY].configuration_version_id),
            "context_policy_id": str(bundle[AgentConfigurationKey.CONTEXT_POLICY].configuration_version_id),
            "tool_policy_id": str(bundle[AgentConfigurationKey.TOOL_POLICY].configuration_version_id),
            "bundle_hash": "0" * 64,
        },
        payload_hash="c" * 64,
        status="approved",
        created_by=uuid4(),
    )
    session.add(activation)
    await session.flush()
    session.add(
        ActiveConfiguration(
            tenant_id=tenant.tenant_id,
            key=activation.key,
            configuration_version_id=activation.configuration_version_id,
        )
    )
    await session.commit()

    with pytest.raises(LookupError, match="agent_harness_inactive"):
        await AgentCapabilityService(session).require_interactive_snapshot(tenant_id=tenant.tenant_id)


async def test_activation_fails_closed_when_an_approved_prompt_version_is_not_installed(
    session: AsyncSession,
) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    bundle = await _approved_bundle(session, tenant_id=tenant.tenant_id)
    prompt = bundle[AgentConfigurationKey.PROMPT_BUNDLE]
    prompt.payload = {"prompt_versions": _agent_map("v2")}
    prompt.payload_hash = _payload_hash(prompt.payload)
    activation = ConfigurationVersion(
        tenant_id=tenant.tenant_id,
        key="agent.runtime_activation.v1",
        version=1,
        schema_version="v1",
        payload={
            "active_capabilities": [
                "plan05_harness",
                "facts_domain",
                "policy_domain",
                "draft_domain",
                "citation_domain",
                "compliance_domain",
            ],
            "graph_configuration_id": str(bundle[AgentConfigurationKey.GRAPH].configuration_version_id),
            "prompt_bundle_id": str(prompt.configuration_version_id),
            "model_policy_id": str(bundle[AgentConfigurationKey.MODEL_POLICY].configuration_version_id),
            "budget_policy_id": str(bundle[AgentConfigurationKey.BUDGET_POLICY].configuration_version_id),
            "context_policy_id": str(bundle[AgentConfigurationKey.CONTEXT_POLICY].configuration_version_id),
            "tool_policy_id": str(bundle[AgentConfigurationKey.TOOL_POLICY].configuration_version_id),
            "bundle_hash": agent_configuration_bundle_hash(bundle),
        },
        payload_hash="d" * 64,
        status="approved",
        created_by=uuid4(),
    )
    session.add(activation)
    await session.flush()
    session.add(
        ActiveConfiguration(
            tenant_id=tenant.tenant_id,
            key=activation.key,
            configuration_version_id=activation.configuration_version_id,
        )
    )
    await session.commit()

    with pytest.raises(LookupError, match="agent_harness_inactive"):
        await AgentCapabilityService(session).require_interactive_snapshot(tenant_id=tenant.tenant_id)
