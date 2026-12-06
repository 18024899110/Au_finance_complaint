"""Transient command envelopes for the two Plan 06 Agent-domain ports."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from packages.schemas.agent_output_types import ComplianceAgentProposal, DraftAgentProposal
from packages.schemas.agent_types import TrustedRunContext


class CreateDraftCandidateCommand(BaseModel):
    """Trusted context and one untrusted Agent proposal for a deterministic service."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    context: TrustedRunContext
    proposal: DraftAgentProposal
    operation_id: UUID


class EvaluateComplianceCandidateCommand(BaseModel):
    """Trusted context and one untrusted Agent proposal for a deterministic service."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    context: TrustedRunContext
    proposal: ComplianceAgentProposal
    operation_id: UUID
