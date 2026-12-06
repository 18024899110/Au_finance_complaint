import pytest

from apps.api.app.domain.drafts.state_machines import (
    DraftTransitionError,
    transition_draft,
    transition_review_task,
)
from packages.schemas.compliance import DraftReviewTaskStatus
from packages.schemas.drafts import DraftLifecycleStatus


def test_draft_state_machine_accepts_confirmed_edges() -> None:
    transition = transition_draft(
        current=DraftLifecycleStatus.VALIDATING,
        target=DraftLifecycleStatus.PASSED,
        reason_code="all_checks_passed",
    )
    assert transition.target is DraftLifecycleStatus.PASSED


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (DraftLifecycleStatus.GENERATED, DraftLifecycleStatus.APPROVED),
        (DraftLifecycleStatus.BLOCKED, DraftLifecycleStatus.APPROVED),
        (DraftLifecycleStatus.APPROVED, DraftLifecycleStatus.APPROVED),
    ],
)
def test_draft_state_machine_rejects_illegal_or_repeated_edges(current, target) -> None:
    with pytest.raises(DraftTransitionError):
        transition_draft(current=current, target=target, reason_code="test")


def test_review_task_state_machine_accepts_confirmed_edges() -> None:
    transition = transition_review_task(
        current=DraftReviewTaskStatus.ASSIGNED,
        target=DraftReviewTaskStatus.IN_REVIEW,
        reason_code="review_started",
    )
    assert transition.target is DraftReviewTaskStatus.IN_REVIEW


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (DraftReviewTaskStatus.OPEN, DraftReviewTaskStatus.RESOLVED),
        (DraftReviewTaskStatus.RESOLVED, DraftReviewTaskStatus.OPEN),
        (DraftReviewTaskStatus.CANCELLED, DraftReviewTaskStatus.ASSIGNED),
        (DraftReviewTaskStatus.ASSIGNED, DraftReviewTaskStatus.ASSIGNED),
    ],
)
def test_review_task_state_machine_rejects_illegal_or_terminal_edges(current, target) -> None:
    with pytest.raises(DraftTransitionError):
        transition_review_task(current=current, target=target, reason_code="test")
