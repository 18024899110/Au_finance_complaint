"""Plan 06 HTTP schemas keep trusted scope and storage details server-side."""

from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from apps.api.app.main import app
from apps.api.app.schemas.draft_reviews import ResolveReviewTaskRequest
from apps.api.app.schemas.drafts import (
    DraftApprovalDecisionRequest,
    DraftSubmissionRequest,
    ManualDraftEditRequest,
)
from apps.api.app.schemas.exports import CreateExportRequest


def test_plan06_write_requests_reject_trusted_scope_and_storage_fields() -> None:
    request = ManualDraftEditRequest(
        base_content_hash="a" * 64,
        client_request_id=uuid4(),
        sections=(
            {
                "section_key": "outcome",
                "heading_key": "outcome",
                "text": "Controlled replacement text.",
            },
        ),
    )
    assert request.sections[0].section_key == "outcome"

    for forbidden in ("tenant_id", "case_id", "approval_decision_id", "object_ref"):
        with pytest.raises(ValidationError):
            ManualDraftEditRequest(
                **request.model_dump(),
                **{forbidden: str(uuid4())},
            )


def test_export_request_is_strict_and_has_no_client_selected_scope_or_job_state() -> None:
    request = CreateExportRequest(format="docx", client_request_id=uuid4())
    assert request.format == "docx"

    with pytest.raises(ValidationError):
        CreateExportRequest(
            format="docx",
            client_request_id=uuid4(),
            status="completed",
        )


def test_draft_read_copy_and_export_routes_are_registered() -> None:
    paths = app.openapi()["paths"]
    assert "/api/v1/cases/{case_id}/drafts" in paths
    assert "/api/v1/drafts/{draft_version_id}" in paths
    assert "/api/v1/drafts/{draft_version_id}/diff" in paths
    assert "/api/v1/drafts/{draft_version_id}/copy" in paths
    assert "/api/v1/drafts/{draft_version_id}/compliance" in paths
    assert "/api/v1/drafts/{draft_version_id}/exports" in paths


def test_plan06_review_approval_and_download_routes_are_registered() -> None:
    paths = app.openapi()["paths"]
    expected = {
        "/api/v1/drafts/{draft_version_id}/manual-edits",
        "/api/v1/drafts/{draft_version_id}/submit",
        "/api/v1/draft-submissions/{submission_id}/decision",
        "/api/v1/review-tasks",
        "/api/v1/review-tasks/{task_id}",
        "/api/v1/review-tasks/{task_id}/claim",
        "/api/v1/review-tasks/{task_id}/resolve",
        "/api/v1/exports/{export_job_id}",
        "/api/v1/export-artifacts/{artifact_id}/download-grant",
        "/api/v1/export-downloads/{opaque_grant}",
    }
    assert expected <= set(paths)


def test_plan06_reason_requests_are_strict_and_bounded() -> None:
    request_id = uuid4()
    with pytest.raises(ValidationError):
        DraftSubmissionRequest(
            content_hash="b" * 64,
            compliance_evaluation_id=uuid4(),
            reason="ok",
            client_request_id=request_id,
            tenant_id=uuid4(),
        )
    with pytest.raises(ValidationError):
        DraftApprovalDecisionRequest(
            decision="approve",
            reason="x" * 4097,
            client_request_id=request_id,
        )
    with pytest.raises(ValidationError):
        ResolveReviewTaskRequest(
            resolution="accept_reviewable_risk",
            reason="ok",
            expected_task_version=1,
            client_request_id=request_id,
            finding_id=uuid4(),
        )
