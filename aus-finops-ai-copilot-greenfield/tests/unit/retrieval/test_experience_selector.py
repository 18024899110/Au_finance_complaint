from uuid import uuid4

from packages.retrieval.experience_selector import (
    ExperienceSelectionCandidate,
    select_representative_experiences,
)


def _candidate(*, rank: int, outcome: str, difference: str) -> ExperienceSelectionCandidate:
    return ExperienceSelectionCandidate(
        version_id=uuid4(),
        rank=rank,
        outcome_category=outcome,
        material_difference=difference,
        policy_context=(),
        applicability_limits=(),
        sanitized_text="generalized internal pattern",
        content_hash="a" * 64,
    )


def test_selection_is_ranked_unique_and_diverse_without_desired_outcome() -> None:
    first = _candidate(rank=1, outcome="remedy", difference="delay")
    duplicate_coverage = _candidate(rank=2, outcome="remedy", difference="delay")
    distinct = _candidate(rank=3, outcome="explanation", difference="fee")

    selected = select_representative_experiences(
        (duplicate_coverage, distinct, first), maximum=2
    )

    assert selected == (first, distinct)
