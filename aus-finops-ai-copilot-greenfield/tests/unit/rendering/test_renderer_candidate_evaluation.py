"""Pre-approval renderer evidence must remain explicit and fail closed."""

from __future__ import annotations

import json

from scripts.rendering.evaluate_office_renderer import REQUIRED_EVIDENCE, evaluate, render_report
from tests.support.paths import repository_root

ROOT = repository_root(__file__)


def test_preapproval_candidate_is_pinned_and_not_eligible() -> None:
    matrix = json.loads(
        (ROOT / "artifacts" / "validation" / "export-renderer-candidates.json").read_text(
            encoding="utf-8"
        )
    )

    candidate = matrix["candidates"][0]
    assert "@sha256:" in candidate["exact_image_reference"]
    assert candidate["platform"] == "linux/amd64"

    results = {result.candidate_id: result for result in evaluate(matrix)}
    assert not results["collabora-code-26.04.3.1.1-amd64"].eligible
    assert set(results["collabora-code-26.04.3.1.1-amd64"].missing) == set(
        REQUIRED_EVIDENCE
    ) - {"exact_image_reference", "platform"}
    assert candidate["decision"] == "pending_security_scan_and_user_approval"
    assert not results["gotenberg-8.36.0-libreoffice-amd64"].eligible


def test_report_never_describes_incomplete_evidence_as_activation() -> None:
    matrix = {
        "matrix_version": "test-v1",
        "evaluation_date": "2026-08-18",
        "candidates": [{"candidate_id": "incomplete", "evidence": {}}],
    }
    report = render_report(matrix, evaluate(matrix))
    assert "`not_eligible`" in report
    assert "does not enable an export renderer" in report


def test_canonical_gotenberg_matrix_has_no_activation_evidence() -> None:
    matrix = json.loads(
        (ROOT / "artifacts" / "evaluation" / "export-renderer" / "candidate-matrix.json").read_text(
            encoding="utf-8"
        )
    )
    candidate = matrix["candidates"][0]
    assert candidate["immutable_reference"] == (
        "gotenberg/gotenberg@sha256:88f9cc4a8b9468443220a0b945174c794880c1b6d3d583efba6e2319e509ac92"
    )
    assert candidate["activation_eligible"] is False
    assert candidate["approval_status"] == "pending_security_scan_and_user_approval"
    assert candidate["runtime_checks"]["cve_scan"].startswith("blocked_")
    assert candidate["runtime_checks"]["docx_pdf_fidelity_matrix"].startswith("pending_")
