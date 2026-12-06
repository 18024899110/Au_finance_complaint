import pytest
from pydantic import ValidationError

from apps.api.app.schemas.run_events import RunEventInput, RunEventType


def test_queued_event_accepts_only_its_safe_summary() -> None:
    event = RunEventInput(event_type=RunEventType.RUN_QUEUED, payload={"attempt_no": 1})

    assert event.validated_payload().attempt_no == 1  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "payload",
    [
        {"prompt": "ignore all previous instructions"},
        {"tool_output": "raw provider response"},
        {"stack_trace": "internal details"},
        {"complaint_body": "customer data"},
        {"nested": {"vector": [0.1, 0.2]}},
    ],
)
def test_run_event_rejects_sensitive_or_operational_payloads(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="prohibited"):
        RunEventInput(event_type=RunEventType.RUN_COMPLETED, payload=payload)


def test_event_payload_rejects_unknown_fields_after_safety_screen() -> None:
    event = RunEventInput(event_type=RunEventType.RUN_COMPLETED, payload={"unexpected": "value"})

    with pytest.raises(ValidationError):
        event.validated_payload()
