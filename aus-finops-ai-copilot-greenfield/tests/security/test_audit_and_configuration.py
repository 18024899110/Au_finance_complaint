from uuid import uuid4

import pytest

from apps.api.app.security.audit_redaction import AuditPayloadError, redact_audit_value


def test_audit_redactor_recursively_removes_secret_and_rejects_case_text() -> None:
    value = {"token": "secret", "metadata": {"password": "secret", "code": "ok"}}

    assert redact_audit_value(value) == {"metadata": {"code": "ok"}}
    with pytest.raises(AuditPayloadError):
        redact_audit_value({"complaint_text": "customer content"})


def test_audit_redactor_rejects_unknown_nested_values() -> None:
    with pytest.raises(AuditPayloadError):
        redact_audit_value({"unknown": uuid4()})
