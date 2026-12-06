"""Reference-only runtime state contracts shared by the Agent harness.

These types deliberately model identifiers and integrity metadata only.  Text-bearing runtime
values belong to bounded in-memory context objects and are never valid checkpoint state.
"""

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class TurnType(StrEnum):
    INITIAL_ANALYSIS = "initial_analysis"
    PENDING_CLASSIFICATION = "pending_classification"
    DRAFT_REVISION = "draft_revision"
    CASE_QUESTION = "case_question"
    MIXED_INTENT = "mixed_intent"
    MANUAL_EDIT_VALIDATION = "manual_draft_validation"


class DomainObjectType(StrEnum):
    RUNTIME_CONFIGURATION = "runtime_configuration"
    VALIDATED_EXECUTION_PLAN = "validated_execution_plan"
    BUDGET_SNAPSHOT = "budget_snapshot"
    CONTEXT_MANIFEST = "context_manifest"
    EVIDENCE = "evidence"
    EVIDENCE_SOURCE = "evidence_source"
    EVIDENCE_CHANGE_SET = "evidence_change_set"
    FACT_SCAN = "fact_scan"
    RETRIEVAL_BUNDLE = "retrieval_bundle"
    DRAFT_VERSION = "draft_version"
    COMPLIANCE_FINDING = "compliance_finding"
    POLICY_RESULT = "policy_result"
    QA_ANSWER = "qa_answer"
    DRAFT_CANDIDATE = "draft_candidate"
    COMPLIANCE_PROPOSAL = "compliance_proposal"
    TERMINAL_RESULT = "terminal_result"


class DomainObjectRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    object_type: DomainObjectType
    object_id: UUID
    version: int = Field(ge=1)
    content_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class RuntimeInterruptType(StrEnum):
    HUMAN_REVIEW = "human_review"
    POLICY_GAP = "policy_gap"
    CAPABILITY_UNAVAILABLE = "capability_unavailable"
    CANCELLATION = "cancellation"


class RuntimeInterruptTaskType(StrEnum):
    REVIEW_TASK = "review_task"
    POLICY_RESOLUTION = "policy_resolution"
    CAPABILITY_GATE = "capability_gate"
    RUN_CANCELLATION = "run_cancellation"


class RuntimeInterruptRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    interrupt_id: UUID
    interrupt_type: RuntimeInterruptType
    domain_task_type: RuntimeInterruptTaskType
    domain_task_id: UUID
    version: int = Field(ge=1)


RuntimeStateSchemaVersion = Literal["1"]
