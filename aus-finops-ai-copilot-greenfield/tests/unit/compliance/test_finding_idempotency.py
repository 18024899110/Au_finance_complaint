from __future__ import annotations

from apps.api.app.domain.compliance.severity import apply_severity_floor
from apps.api.app.domain.compliance.types import ComplianceRuleSet
from packages.schemas.compliance import FindingSeverity


def test_unknown_semantic_finding_type_is_nonreviewable_hard_block() -> None:
    ruleset = ComplianceRuleSet(ruleset_version="compliance-v1", finding_severity_floors={}, reviewable_finding_types=frozenset(), hard_block_finding_types=frozenset(), ruleset_hash="c" * 64)
    policy = apply_severity_floor(finding_type="unregistered_semantic_finding", proposed=FindingSeverity.LOW, ruleset=ruleset)
    assert (policy.severity, policy.blocking, policy.reviewable, policy.hard_block) == (FindingSeverity.HIGH, True, False, True)
