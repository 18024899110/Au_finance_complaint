from __future__ import annotations

import math

import pytest

from packages.evaluation.retrieval.metrics import (
    average_precision_at_k,
    hard_security_passed,
    latency_percentile,
    mean_reciprocal_rank,
    no_answer_accuracy,
    normalized_discounted_cumulative_gain,
    precision_at_k,
    recall_at_k,
    source_version_accuracy,
    total_provider_cost,
    total_token_use,
)


def test_rank_metrics_are_hand_calculated() -> None:
    expected = {"a", "b"}
    actual = ("c", "a", "b")

    assert recall_at_k(expected, actual, 2) == 0.5
    assert precision_at_k(expected, actual, 2) == 0.5
    assert average_precision_at_k(expected, actual, 3) == pytest.approx(7 / 12)
    assert mean_reciprocal_rank((expected,), (actual,)) == 0.5
    expected_ndcg = (1 / math.log2(3) + 1 / math.log2(4)) / (1 + 1 / math.log2(3))
    assert normalized_discounted_cumulative_gain(expected, actual, 3) == pytest.approx(expected_ndcg)


def test_reference_and_no_answer_accuracy_are_exact() -> None:
    assert source_version_accuracy({"v1", "v2"}, {"v2", "v1"}) == 1.0
    assert source_version_accuracy({"v1"}, {"v2"}) == 0.0
    assert no_answer_accuracy((True, False, True), (True, False, False)) == 2 / 3


def test_resource_metrics_and_percentiles_are_hand_verifiable() -> None:
    assert latency_percentile((10.0, 20.0, 30.0, 40.0), 0.75) == 32.5
    assert total_token_use(({"input_tokens": 10}, {"input_tokens": 5, "output_tokens": 4})) == 19
    assert total_provider_cost(({"cost": 0.1}, {"cost": 0.25})) == pytest.approx(0.35)


def test_hard_security_is_conjunctive_not_an_average() -> None:
    assert hard_security_passed(
        {
            "cross_tenant": True,
            "withdrawn_version": False,
            "prompt_injection": True,
        }
    ) is False
