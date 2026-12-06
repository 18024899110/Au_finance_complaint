import pytest

from apps.api.app.domain.drafts.canonicalization import CanonicalDraftSection
from apps.api.app.domain.drafts.policies import DEVELOPMENT_TEMPLATE_V1, DraftTemplateError


def test_development_template_has_the_confirmed_seven_ordered_sections() -> None:
    assert tuple(section.key for section in DEVELOPMENT_TEMPLATE_V1.sections) == (
        "opening",
        "complaint_summary",
        "timeline",
        "assessment",
        "outcome",
        "next_steps",
        "closing",
    )


def test_development_template_rejects_missing_required_section() -> None:
    sections = tuple(
        CanonicalDraftSection(section.key, section.ordinal, section.heading_key, "text")
        for section in DEVELOPMENT_TEMPLATE_V1.sections[:-1]
    )
    with pytest.raises(DraftTemplateError, match="exactly"):
        DEVELOPMENT_TEMPLATE_V1.validate_sections(sections)
