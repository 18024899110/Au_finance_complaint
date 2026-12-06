import pytest

from apps.api.app.domain.historical_experience.state_machines import (
    ExperienceTransitionError,
    transition_experience,
)
from packages.schemas.experience import ExperienceLifecycleStatus


def test_published_can_be_suspended_or_withdrawn() -> None:
    result = transition_experience(
        ExperienceLifecycleStatus.PUBLISHED,
        ExperienceLifecycleStatus.SUSPENDED,
        reason_code="privacy_rescan_failed",
    )
    assert result.allowed is True


def test_review_cannot_skip_privacy_or_knowledge() -> None:
    with pytest.raises(ExperienceTransitionError):
        transition_experience(
            ExperienceLifecycleStatus.PRIVACY_REVIEW_PENDING,
            ExperienceLifecycleStatus.PUBLISHED,
            reason_code="shortcut",
        )


def test_withdrawn_is_terminal() -> None:
    with pytest.raises(ExperienceTransitionError):
        transition_experience(
            ExperienceLifecycleStatus.WITHDRAWN,
            ExperienceLifecycleStatus.PUBLISHED,
            reason_code="restore",
        )
