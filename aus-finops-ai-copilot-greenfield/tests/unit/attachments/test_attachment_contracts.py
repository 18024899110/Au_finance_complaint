import pytest
from pydantic import ValidationError

from apps.api.app.domain.attachments.limits import (
    TenantLimitExceedsPlatform,
    resolve_attachment_limits,
)
from apps.api.app.domain.attachments.state_machines import (
    IllegalAttachmentTransition,
    transition_attachment,
)
from packages.schemas.attachment_types import (
    AttachmentLimits,
    AttachmentProcessingStatus,
    ExtractionQuality,
)


def test_platform_limits_are_exact_decimal_bytes() -> None:
    assert AttachmentLimits() == AttachmentLimits(
        max_files_per_case=10,
        max_file_bytes=20_000_000,
        max_case_bytes=100_000_000,
        max_case_pages=300,
    )


def test_tenant_limits_cannot_expand_platform_limit() -> None:
    with pytest.raises(TenantLimitExceedsPlatform):
        resolve_attachment_limits(
            tenant_candidate=AttachmentLimits(
                max_files_per_case=11,
                max_file_bytes=20_000_000,
                max_case_bytes=100_000_000,
                max_case_pages=300,
            )
        )


@pytest.mark.parametrize(
    ("current", "target"),
    [
        ("uploaded", "ready"),
        ("scanning", "ready"),
        ("quarantined", "parsing"),
        ("failed", "ready"),
        ("ready", "indexing"),
    ],
)
def test_illegal_attachment_transition_is_rejected(current: str, target: str) -> None:
    with pytest.raises(IllegalAttachmentTransition):
        transition_attachment(
            current=AttachmentProcessingStatus(current),
            target=AttachmentProcessingStatus(target),
            reason_code="test",
        )


@pytest.mark.parametrize(
    ("current", "target"),
    [
        ("uploaded", "scanning"),
        ("scanning", "parsing"),
        ("parsing", "ocr"),
        ("parsing", "indexing"),
        ("ocr", "indexing"),
        ("indexing", "ready"),
        ("indexing", "ready_with_warning"),
        ("scanning", "quarantined"),
        ("parsing", "failed"),
    ],
)
def test_legal_attachment_transition_is_returned(
    current: str, target: str
) -> None:
    assert transition_attachment(
        current=AttachmentProcessingStatus(current),
        target=AttachmentProcessingStatus(target),
        reason_code="test",
    ) is AttachmentProcessingStatus(target)


def test_contracts_reject_unknown_fields_and_unknown_quality() -> None:
    with pytest.raises(ValidationError):
        AttachmentLimits.model_validate({"unexpected": 1})

    with pytest.raises(ValueError):
        ExtractionQuality("unknown")
