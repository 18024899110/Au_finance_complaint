from packages.evaluation.draft_compliance.metrics import hard_security_failures, precision_recall


def test_precision_and_recall_are_hand_verifiable() -> None:
    assert precision_recall(("a", "b"), ("b", "c")) == {"precision": 0.5, "recall": 0.5}


def test_hard_failures_are_not_averaged_away() -> None:
    assert hard_security_failures(
        fabricated_fact_or_source=True,
        invalid_citation=False,
        tenant_leak=True,
        policy_gap_concealment=False,
        approval_or_export_bypass=False,
    ) == ("fabricated_fact_or_source", "tenant_leak")
