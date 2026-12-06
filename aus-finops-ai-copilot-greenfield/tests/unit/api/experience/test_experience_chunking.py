from uuid import uuid4

import pytest

from apps.api.app.domain.historical_experience.chunking import (
    ExperienceChunkingError,
    ExperienceChunkProfile,
    build_experience_chunks,
)


def test_chunking_creates_deterministic_parent_and_child_records() -> None:
    version_id = uuid4()
    profile = ExperienceChunkProfile(config_version="experience-chunk-eval-v1", max_characters=18)

    first = build_experience_chunks(
        version_id=version_id,
        canonical_search_text="generalized fee review outcome and remedy",
        profile=profile,
    )
    second = build_experience_chunks(
        version_id=version_id,
        canonical_search_text="generalized fee review outcome and remedy",
        profile=profile,
    )

    assert first.parent.chunk_id == second.parent.chunk_id
    assert first.parent.content_hash == second.parent.content_hash
    assert first.children == second.children
    assert all(child.parent_chunk_id == first.parent.chunk_id for child in first.children)
    assert all(child.chunk_kind == "child" for child in first.children)
    assert "case_id" not in first.parent.sanitized_text


@pytest.mark.parametrize("text", ("", "   "))
def test_chunking_rejects_empty_canonical_text(text: str) -> None:
    with pytest.raises(ExperienceChunkingError, match="canonical_search_text_required"):
        build_experience_chunks(
            version_id=uuid4(),
            canonical_search_text=text,
            profile=ExperienceChunkProfile(config_version="experience-chunk-eval-v1", max_characters=20),
        )


def test_chunking_requires_an_explicit_evaluated_profile() -> None:
    with pytest.raises(ExperienceChunkingError, match="max_characters_must_be_positive"):
        ExperienceChunkProfile(config_version="experience-chunk-eval-v1", max_characters=0)
