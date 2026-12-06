from __future__ import annotations

from scripts import verify_plan07


def test_plan07_static_verifier_contracts_match_the_current_source_tree() -> None:
    checks = verify_plan07.static_checks()

    assert all(check.passed for check in checks), checks
    assert verify_plan07._migration_heads() == frozenset({verify_plan07.EXPECTED_MIGRATION_HEAD})


def test_plan07_requires_current_non_optional_evidence_nodes() -> None:
    collected = verify_plan07.collect_test_nodes()

    assert verify_plan07.test_node_check(collected).passed


def test_activation_blockers_are_explicit_without_governed_evidence() -> None:
    blockers = verify_plan07.activation_blockers(report=None)

    assert any("four-eyes" in blocker for blocker in blockers)
    assert any("Gold Set" in blocker for blocker in blockers)
    assert any("production topology" in blocker for blocker in blockers)
