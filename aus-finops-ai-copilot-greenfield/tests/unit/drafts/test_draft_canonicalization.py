from apps.api.app.domain.drafts.canonicalization import (
    CanonicalDraftSection,
    DraftCanonicalizationError,
    canonical_section_hash,
    canonicalize_draft,
)


def test_canonicalization_normalizes_equivalent_text_and_orders_sections() -> None:
    document = canonicalize_draft(
        template_key="template",
        template_version=1,
        sections=(
            CanonicalDraftSection("second", 2, "heading", "Cafe\u0301\r\nvalue  "),
            CanonicalDraftSection("first", 1, "heading", "first"),
        ),
    )
    repeated = canonicalize_draft(
        template_key="template",
        template_version=1,
        sections=(
            CanonicalDraftSection("first", 1, "heading", "first"),
            CanonicalDraftSection("second", 2, "heading", "Caf\u00e9\nvalue"),
        ),
    )
    assert document == repeated
    assert canonical_section_hash(document.sections[1]) == canonical_section_hash(repeated.sections[1])


def test_canonicalization_rejects_ambiguous_structure() -> None:
    duplicate = CanonicalDraftSection("same", 1, "heading", "text")
    try:
        canonicalize_draft(template_key="template", template_version=1, sections=(duplicate, duplicate))
    except DraftCanonicalizationError as error:
        assert "unique" in str(error)
    else:
        raise AssertionError("duplicate sections must be rejected")
