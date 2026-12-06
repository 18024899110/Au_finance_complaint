from __future__ import annotations

import json

from scripts.validate_final_delivery_status import validate_status
from tests.support.paths import repository_root

ROOT = repository_root(__file__)


def _read(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def test_chinese_manual_links_to_the_current_handoff_and_file_safety_profile() -> None:
    manual = _read("docs/中文使用说明书.md")

    assert "[最终验收清单.md](最终验收清单.md)" in manual
    assert "docker compose --profile file-safety up -d --build --wait clamav document-sanitizer" in manual
    assert "not_ready_for_feature_activation" in manual


def test_handoff_checklist_preserves_current_evidence_and_fail_closed_rules() -> None:
    checklist = _read("docs/最终验收清单.md")

    assert "808 passed, 0 failed, 0 errors, 0 skipped, 0 deselected" in checklist
    assert "full-suite-final-delivery-all-20260824.xml" in checklist
    assert "verify_plan07.py" in checklist
    assert "verify_plan06_gates.py" in checklist
    assert "不得绕过" in checklist
    assert "not_ready_for_feature_activation" in checklist


def test_plan09_points_to_the_handoff_checklist_and_current_junit() -> None:
    report = _read("docs/validation/plan09-final-readiness.md")

    assert "docs/最终验收清单.md" in report
    assert "full-suite-final-delivery-all-20260824.xml" in report
    assert "808 passed, 0 failed, 0 errors, 0 skipped, 0 deselected" in report


def test_approval_and_drill_template_requires_real_evidence_without_presetting_approval() -> None:
    template = _read("docs/人工审批与生产演练记录模板.md")

    assert "四眼审批记录" in template
    assert "生产迁移与切流演练" in template
    assert "配置哈希" in template
    assert "待审" in template
    assert "not_ready_for_feature_activation" in template


def test_machine_readable_delivery_status_is_fail_closed_and_binds_current_junit() -> None:
    status = json.loads(_read("docs/validation/final-delivery-status.json"))

    assert status["overall_status"] == "not_ready_for_feature_activation"
    assert status["evidence"]["python_full_suite"]["result"].startswith("808 passed")
    assert status["evidence"]["python_full_suite"]["junit"].endswith(
        "full-suite-final-delivery-all-20260824.xml"
    )
    assert "milvus_alias_four_eyes_activation" in status["pending_human_approval"]
    assert status["rules"]["service_accounts_cannot_approve"] is True
    assert status["rules"]["unconfigured_capabilities_fail_closed"] is True


def test_final_delivery_status_validator_matches_the_current_junit() -> None:
    assert validate_status(ROOT / "docs/validation/final-delivery-status.json") == ()


def test_readme_exposes_the_chinese_handoff_entry_points() -> None:
    readme = _read("README.md")

    for path in (
        "docs/中文使用说明书.md",
        "docs/最终验收清单.md",
        "docs/人工审批与生产演练记录模板.md",
        "docs/validation/final-delivery-status.json",
    ):
        assert path in readme
    assert "not_ready_for_feature_activation" in readme
