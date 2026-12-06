import pytest

from apps.api.app.domain.historical_experience.capacity import evaluate_capacity


def test_capacity_is_deferred_without_auto_eviction() -> None:
    result = evaluate_capacity(active_count=10, quota=10)
    assert result.allowed is False
    assert result.reason_code == "capacity_deferred"


def test_capacity_available_below_quota() -> None:
    result = evaluate_capacity(active_count=2, quota=10)
    assert result.allowed is True


def test_negative_capacity_is_invalid() -> None:
    with pytest.raises(ValueError):
        evaluate_capacity(active_count=-1, quota=10)
