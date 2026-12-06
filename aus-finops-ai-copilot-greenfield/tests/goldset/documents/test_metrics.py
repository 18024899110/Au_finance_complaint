import pytest

from packages.evaluation.documents.metrics import (
    binary_recall_and_false_positive_rate,
    character_error_rate,
    diagnostic_score_mae,
    hard_security_failures,
    locator_recall,
    ordered_locator_accuracy,
    page_completeness,
    word_error_rate,
)


def test_hand_calculated_error_and_completeness_metrics() -> None:
    assert character_error_rate("abc", "adc") == 1 / 3
    assert word_error_rate("one two", "one three") == 1 / 2
    assert page_completeness((1, 2, 3), (1, 3)) == 2 / 3
    assert ordered_locator_accuracy(("a", "b", "c"), ("a", "x", "c")) == 2 / 3
    assert locator_recall(("c:1", "c:2"), ("c:2", "c:3")) == 1 / 2


def test_quality_and_suspicious_metrics_are_hand_verifiable() -> None:
    values = binary_recall_and_false_positive_rate((True, True, False), (True, False, True))

    assert values == {"recall": 0.5, "false_positive_rate": 1.0}
    assert diagnostic_score_mae((0.2, 0.8), (0.1, 0.9)) == pytest.approx(0.1)


def test_hard_security_failures_cannot_be_averaged_away() -> None:
    assert hard_security_failures(
        malware_or_cdr_bypass=False,
        missing_page=True,
        locator_corruption=False,
        suspicious_instruction_escaped=True,
        low_quality_sole_high_materiality_verification=False,
    ) == ("missing_page", "suspicious_instruction_escaped")
