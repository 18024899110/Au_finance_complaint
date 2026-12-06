import pytest
from pydantic import ValidationError

from apps.api.app.schemas.runtime_configuration import (
    RuntimeReliabilityConfig,
    RuntimeReliabilityNotConfigured,
    validate_runtime_reliability,
)


def payload() -> dict[str, int]:
    return {
        "outbox_batch_size": 10,
        "dispatcher_lease_seconds": 30,
        "run_lease_seconds": 60,
        "heartbeat_seconds": 10,
        "watchdog_scan_seconds": 10,
        "sse_poll_milliseconds": 250,
        "sse_keepalive_seconds": 15,
        "max_transient_retries": 3,
        "retry_backoff_base_seconds": 2,
        "retry_backoff_cap_seconds": 60,
        "max_message_bytes": 32768,
    }


def test_runtime_configuration_has_no_implicit_defaults() -> None:
    with pytest.raises(ValidationError):
        RuntimeReliabilityConfig.model_validate({})


def test_runtime_configuration_rejects_invalid_timing_relationships() -> None:
    invalid_heartbeat = payload() | {"heartbeat_seconds": 20}
    with pytest.raises(ValidationError, match="heartbeat"):
        RuntimeReliabilityConfig.model_validate(invalid_heartbeat)

    invalid_backoff = payload() | {"retry_backoff_cap_seconds": 1}
    with pytest.raises(ValidationError, match="backoff"):
        RuntimeReliabilityConfig.model_validate(invalid_backoff)


def test_runtime_configuration_requires_calibration_evidence_for_dispatch_lease() -> None:
    with pytest.raises(RuntimeReliabilityNotConfigured, match="active configuration"):
        validate_runtime_reliability(None, measured_dispatch_send_timeout_milliseconds=1)

    with pytest.raises(ValidationError, match="dispatcher lease"):
        validate_runtime_reliability(
            payload(), measured_dispatch_send_timeout_milliseconds=30_000
        )

    configured = validate_runtime_reliability(
        payload(), measured_dispatch_send_timeout_milliseconds=1_000
    )
    assert configured.run_lease_seconds == 60
