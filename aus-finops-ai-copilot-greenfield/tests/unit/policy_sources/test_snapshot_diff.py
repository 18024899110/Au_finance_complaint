from datetime import date
from uuid import uuid4

import pytest
from pydantic import ValidationError

from packages.policy_sources.snapshot_diff import (
    SnapshotSectionHash,
    SnapshotStructure,
    build_snapshot_diff,
)


def _structure(*sections: tuple[str, str], effective_to: date | None = None) -> SnapshotStructure:
    return SnapshotStructure(
        sections=tuple(SnapshotSectionHash(section_key=key, content_hash=content_hash) for key, content_hash in sections),
        effective_from=date(2026, 1, 1),
        effective_to=effective_to,
        safety_finding_codes=("document_prompt_injection",),
    )


def test_snapshot_diff_is_deterministic_and_content_free() -> None:
    previous_id, candidate_id = uuid4(), uuid4()
    diff = build_snapshot_diff(
        previous_snapshot_id=previous_id,
        candidate_snapshot_id=candidate_id,
        previous=_structure(("one", "hash-1"), ("two", "hash-2")),
        candidate=_structure(("one", "hash-3"), ("three", "hash-4")),
    )

    assert diff.added_section_hashes == ("hash-4",)
    assert diff.removed_section_hashes == ("hash-2",)
    assert diff.changed_section_hashes == ("hash-3",)
    assert diff.safety_finding_codes == ("document_prompt_injection",)
    assert "one" not in diff.model_dump_json()
    assert "three" not in diff.model_dump_json()
    assert len(diff.integrity_hash) == 64


def test_first_snapshot_has_additions_without_a_date_change() -> None:
    diff = build_snapshot_diff(
        previous_snapshot_id=None,
        candidate_snapshot_id=uuid4(),
        previous=None,
        candidate=_structure(("one", "hash-1")),
    )

    assert diff.added_section_hashes == ("hash-1",)
    assert diff.effective_date_changed is False


def test_snapshot_structure_rejects_duplicate_section_keys() -> None:
    with pytest.raises(ValidationError, match="unique"):
        _structure(("one", "hash-1"), ("one", "hash-2"))
