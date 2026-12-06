from tests.support.paths import repository_root


def test_greenfield_draft_domain_does_not_import_legacy_write_paths() -> None:
    project_root = repository_root(__file__)
    forbidden = (
        "aus-finops-ai-copilot",
        "legacy_draft",
        "legacy_citation",
        "legacy_review",
    )
    source_files = (
        *project_root.joinpath("apps", "api", "app", "domain", "drafts").glob("*.py"),
        project_root.joinpath("packages", "schemas", "drafts.py"),
        project_root.joinpath("packages", "schemas", "compliance.py"),
    )

    for source_file in source_files:
        content = source_file.read_text(encoding="utf-8").lower()
        assert not any(value in content for value in forbidden), source_file
