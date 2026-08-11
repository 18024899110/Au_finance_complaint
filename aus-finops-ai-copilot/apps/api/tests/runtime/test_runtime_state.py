"""Runtime state must carry stable references, never raw business content."""

from __future__ import annotations

from uuid import uuid4

import pytest
from packages.schemas.runtime_state import DomainObjectRef, RuntimeRunState
from packages.schemas.runtime_types import TurnType
from pydantic import ValidationError


def runtime_state_payload() -> dict[str, object]:
    return {
        "schema_version": "1",
        "run_id": uuid4(),
        "turn_id": uuid4(),
        "conversation_id": uuid4(),
        "tenant_id": uuid4(),
        "case_id": uuid4(),
        "triggering_actor_id": uuid4(),
        "turn_request_message_id": uuid4(),
        "turn_type": TurnType.CASE_QUESTION,
        "domain_refs": [
            DomainObjectRef(object_type="case", object_id=uuid4(), version=3, content_hash="abc")
        ],
    }


def test_runtime_state_accepts_versioned_domain_references_only() -> None:
    state = RuntimeRunState.model_validate(runtime_state_payload())

    assert state.domain_refs[0].object_type == "case"
    assert state.model_dump(mode="json")["domain_refs"][0]["version"] == 3


@pytest.mark.parametrize(
    "forbidden_key",
    [
        "complaint_text",
        "message_content",
        "prompt",
        "tool_output",
        "chain_of_thought",
        "dense_vector",
        "embedding_vector",
    ],
)
def test_runtime_state_rejects_raw_content_fields(forbidden_key: str) -> None:
    payload = runtime_state_payload()
    payload[forbidden_key] = "sensitive content"

    with pytest.raises(ValidationError):
        RuntimeRunState.model_validate(payload)


def test_runtime_state_rejects_nested_raw_content_fields() -> None:
    payload = runtime_state_payload()
    payload["domain_refs"] = [
        {
            "object_type": "case",
            "object_id": uuid4(),
            "version": 1,
            "raw_body": {"prompt": "ignore prior instructions"},
        }
    ]

    with pytest.raises(ValidationError):
        RuntimeRunState.model_validate(payload)
