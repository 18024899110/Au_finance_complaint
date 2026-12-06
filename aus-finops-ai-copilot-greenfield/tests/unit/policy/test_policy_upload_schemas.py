from datetime import date
from uuid import uuid4

import pytest
from pydantic import ValidationError

from apps.api.app.schemas.policies import TenantPolicyUploadRequest, TenantPolicyUploadResponse
from packages.schemas.policy_types import (
    PolicyActivationStatus,
    PolicyApplicability,
    PolicyApprovalStatus,
    PolicyVersionRef,
)


def _request_payload() -> dict[str, object]:
    return {
        "client_request_id": uuid4(),
        "title": "Deposits complaint policy",
        "applicability": {
            "product_area": "deposits",
            "jurisdiction": "AU",
            "effective_from": "2026-01-01",
        },
        "original_filename": "deposits-policy.pdf",
        "declared_content_type": "application/pdf",
        "declared_size_bytes": 1,
    }


def test_tenant_policy_upload_request_accepts_only_strict_nonempty_metadata() -> None:
    request = TenantPolicyUploadRequest.model_validate(_request_payload())

    assert request.declared_size_bytes == 1
    assert request.applicability.product_area == "deposits"

    with pytest.raises(ValidationError):
        TenantPolicyUploadRequest.model_validate(_request_payload() | {"storage_key": "forbidden"})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("title", ""),
        ("original_filename", ""),
        ("declared_content_type", ""),
        ("declared_size_bytes", 0),
    ],
)
def test_tenant_policy_upload_request_rejects_empty_or_nonpositive_metadata(
    field: str, value: str | int
) -> None:
    with pytest.raises(ValidationError):
        TenantPolicyUploadRequest.model_validate(_request_payload() | {field: value})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("title", "t" * 257),
        ("original_filename", "f" * 256),
        ("declared_content_type", "a" * 129),
    ],
)
def test_tenant_policy_upload_request_rejects_oversized_metadata(field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        TenantPolicyUploadRequest.model_validate(_request_payload() | {field: value})


def test_tenant_policy_upload_response_contains_only_policy_lifecycle_reference() -> None:
    response = TenantPolicyUploadResponse(
        policy=PolicyVersionRef(
            policy_id=uuid4(),
            source_id=uuid4(),
            source_version_id=uuid4(),
            approval_status=PolicyApprovalStatus.NOT_SUBMITTED,
            activation_status=PolicyActivationStatus.PROCESSING,
            applicability=PolicyApplicability(
                product_area="deposits",
                jurisdiction="AU",
                effective_from=date(2026, 1, 1),
            ),
            version=1,
        )
    )

    payload = response.model_dump(mode="json")

    assert set(payload) == {"policy"}
    assert {"storage_key", "raw_storage_ref", "sanitized_storage_ref", "original_filename"}.isdisjoint(
        payload["policy"]
    )
