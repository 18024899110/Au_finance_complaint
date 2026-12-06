"""Reference-safe persistence models for the six-Agent harness.

These mappings deliberately contain no ORM relationships.  Harness readers must use explicit,
tenant-scoped repository queries instead of accidentally hydrating content-bearing records.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from apps.api.app.db.base import Base


def _now() -> datetime:
    return datetime.now().astimezone()


def _uuid(*, primary_key: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), primary_key=primary_key, default=uuid4)


class AgentPlanVersion(Base):
    __tablename__ = "agent_plan_versions"

    plan_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_plan_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    turn_intents: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    ordered_steps: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False)
    step_count: Mapped[int] = mapped_column(Integer, nullable=False)
    graph_configuration_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    prompt_bundle_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    model_policy_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    budget_policy_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    context_policy_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tool_policy_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    capability_activation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    configuration_bundle_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    validation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    validation_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    replan_reason_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AgentBudgetAccount(Base):
    __tablename__ = "agent_budget_accounts"

    budget_account_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    budget_policy_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    limits_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    effective_limits: Mapped[dict[str, int] | None] = mapped_column(JSON, nullable=True)
    model_calls_used: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens_used: Mapped[int] = mapped_column(BigInteger, default=0)
    output_tokens_used: Mapped[int] = mapped_column(BigInteger, default=0)
    tool_calls_used: Mapped[int] = mapped_column(Integer, default=0)
    graph_nodes_used: Mapped[int] = mapped_column(Integer, default=0)
    retrieval_attempts_used: Mapped[int] = mapped_column(Integer, default=0)
    draft_repairs_used: Mapped[int] = mapped_column(Integer, default=0)
    wall_time_ms_used: Mapped[int] = mapped_column(BigInteger, default=0)
    context_tokens_used: Mapped[int] = mapped_column(BigInteger, default=0)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AgentBudgetEvent(Base):
    __tablename__ = "agent_budget_events"

    budget_event_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    budget_account_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    operation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    dimension: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    before_value: Mapped[int] = mapped_column(BigInteger, nullable=False)
    after_value: Mapped[int] = mapped_column(BigInteger, nullable=False)
    agent_name: Mapped[str] = mapped_column(String(32), nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    accepted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    exhausted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AgentContextManifest(Base):
    __tablename__ = "agent_context_manifests"

    context_manifest_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(32), nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    call_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    prompt_bundle_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    context_policy_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tokenizer_version: Mapped[str] = mapped_column(String(128), nullable=False)
    reference_count: Mapped[int] = mapped_column(Integer, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    manifest_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AgentContextManifestEntry(Base):
    __tablename__ = "agent_context_manifest_entries"

    context_manifest_entry_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    context_manifest_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    entry_number: Mapped[int] = mapped_column(Integer, nullable=False)
    object_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    object_version: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_boundary: Mapped[str] = mapped_column(String(64), nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AgentModelInvocation(Base):
    __tablename__ = "agent_model_invocations"

    invocation_event_id: Mapped[UUID] = _uuid(primary_key=True)
    invocation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    operation_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    call_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(32), nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    phase: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    model_policy_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    primary_model_configuration_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    fallback_model_configuration_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    prompt_bundle_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    context_manifest_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    output_schema_name: Mapped[str] = mapped_column(String(128), nullable=False)
    output_schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    actual_provider_id: Mapped[str | None] = mapped_column(String(128))
    actual_deployment_id: Mapped[str | None] = mapped_column(String(256))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    corrected_schema_once: Mapped[bool] = mapped_column(Boolean, default=False)
    used_fallback: Mapped[bool] = mapped_column(Boolean, default=False)
    input_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    output_fingerprint: Mapped[str | None] = mapped_column(String(128))
    latency_ms: Mapped[int | None] = mapped_column(BigInteger)
    cost_class: Mapped[str | None] = mapped_column(String(64))
    reason_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AgentToolInvocation(Base):
    __tablename__ = "agent_tool_invocations"

    invocation_event_id: Mapped[UUID] = _uuid(primary_key=True)
    invocation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    operation_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    call_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(32), nullable=False)
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    phase: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False)
    input_schema_name: Mapped[str] = mapped_column(String(128), nullable=False)
    output_schema_name: Mapped[str] = mapped_column(String(128), nullable=False)
    tool_policy_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    tool_configuration_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    argument_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    result_fingerprint: Mapped[str | None] = mapped_column(String(128))
    result_reference_count: Mapped[int] = mapped_column(Integer, default=0)
    timeout_ms: Mapped[int | None] = mapped_column(Integer)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    reason_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ConversationSummary(Base):
    __tablename__ = "conversation_summaries"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "created_by_run_id"],
            ["agent_runs.tenant_id", "agent_runs.run_id"],
            name="fk_conversation_summaries_tenant_created_by_run",
        ),
        UniqueConstraint(
            "tenant_id", "created_by_run_id", name="uq_conversation_summaries_tenant_created_by_run"
        ),
    )

    summary_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    conversation_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_by_run_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    summary_version: Mapped[int] = mapped_column(Integer, nullable=False)
    first_message_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    last_message_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    first_sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    last_sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    source_message_manifest: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False)
    structured_payload_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    natural_payload_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    content_key_ref: Mapped[str] = mapped_column(String(256), nullable=False)
    summary_schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    model_policy_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    prompt_bundle_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    summary_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    supersedes_summary_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class CaseFactScan(Base):
    __tablename__ = "case_fact_scans"

    fact_scan_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    scan_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    expected_case_version: Mapped[int] = mapped_column(Integer, nullable=False)
    source_manifest_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    field_coverage: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    source_count: Mapped[int] = mapped_column(Integer, default=0)
    covered_source_count: Mapped[int] = mapped_column(Integer, default=0)
    proposal_result_type: Mapped[str | None] = mapped_column(String(64))
    proposal_result_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    proposal_result_version: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="open")
    configuration_bundle_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CaseFactScanSource(Base):
    __tablename__ = "case_fact_scan_sources"

    fact_scan_source_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    fact_scan_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_version_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    batch_count: Mapped[int] = mapped_column(Integer, default=0)
    coverage_status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class CaseFactCurrentManifest(Base):
    __tablename__ = "case_fact_current_manifests"

    current_manifest_id: Mapped[UUID] = _uuid(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    case_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    fact_scan_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_manifest_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
