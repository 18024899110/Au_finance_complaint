"""Reference-safe types used by deterministic compliance validation."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.compliance import FindingSeverity


class ComplianceRuleSet(BaseModel):
    """An approved, versioned severity policy supplied by configuration governance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ruleset_version: str = Field(min_length=1)
    finding_severity_floors: dict[str, FindingSeverity]
    reviewable_finding_types: frozenset[str]
    hard_block_finding_types: frozenset[str]
    ruleset_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class EffectiveFindingPolicy(BaseModel):
    """The deterministic policy after applying non-downgrade safety floors."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    severity: FindingSeverity
    blocking: bool
    reviewable: bool
    hard_block: bool
