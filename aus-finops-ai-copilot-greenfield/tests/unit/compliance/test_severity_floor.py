from __future__ import annotations

from apps.api.app.domain.compliance.severity import apply_severity_floor
from apps.api.app.domain.compliance.types import ComplianceRuleSet
from packages.schemas.compliance import FindingSeverity


def _ruleset() -> ComplianceRuleSet:
    return ComplianceRuleSet(
        ruleset_version="compliance-v1",
        finding_severity_floors={
            "reviewable_high": FindingSeverity.HIGH,
            "nonreviewable_high": FindingSeverity.HIGH,
            "controlled_medium": FindingSeverity.MEDIUM,
            "warning_low": FindingSeverity.LOW,
            "hard_boundary": FindingSeverity.HIGH,
        },
        reviewable_finding_types=frozenset({"reviewable_high", "controlled_medium", "warning_low"}),
        hard_block_finding_types=frozenset({"hard_boundary"}),
        ruleset_hash="a" * 64,
    )


def test_severity_floors_do_not_allow_downgrades() -> None:
    ruleset = _ruleset()

    critical = apply_severity_floor(
        finding_type="reviewable_high", proposed=FindingSeverity.CRITICAL, ruleset=ruleset
    )
    configured_high = apply_severity_floor(
        finding_type="reviewable_high", proposed=FindingSeverity.LOW, ruleset=ruleset
    )
    hard_boundary = apply_severity_floor(
        finding_type="hard_boundary", proposed=FindingSeverity.LOW, ruleset=ruleset
    )

    assert (critical.severity, critical.blocking, critical.reviewable, critical.hard_block) == (
        FindingSeverity.CRITICAL,
        True,
        False,
        True,
    )
    assert (configured_high.severity, configured_high.blocking, configured_high.reviewable) == (
        FindingSeverity.HIGH,
        True,
        True,
    )
    assert (hard_boundary.severity, hard_boundary.blocking, hard_boundary.reviewable) == (
        FindingSeverity.CRITICAL,
        True,
        False,
    )


def test_reviewability_and_unknown_types_fail_closed() -> None:
    ruleset = _ruleset()

    nonreviewable_high = apply_severity_floor(
        finding_type="nonreviewable_high", proposed=FindingSeverity.LOW, ruleset=ruleset
    )
    medium = apply_severity_floor(
        finding_type="controlled_medium", proposed=FindingSeverity.LOW, ruleset=ruleset
    )
    low = apply_severity_floor(
        finding_type="warning_low", proposed=FindingSeverity.LOW, ruleset=ruleset
    )
    unknown = apply_severity_floor(
        finding_type="unregistered_type", proposed=FindingSeverity.LOW, ruleset=ruleset
    )

    assert (nonreviewable_high.blocking, nonreviewable_high.reviewable) == (True, False)
    assert (medium.blocking, medium.reviewable, medium.hard_block) == (False, True, False)
    assert (low.blocking, low.reviewable, low.hard_block) == (False, True, False)
    assert (unknown.severity, unknown.blocking, unknown.reviewable, unknown.hard_block) == (
        FindingSeverity.HIGH,
        True,
        False,
        True,
    )
