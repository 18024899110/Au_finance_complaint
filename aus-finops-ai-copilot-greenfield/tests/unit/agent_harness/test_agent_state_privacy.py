from uuid import uuid4

import pytest
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import ValidationError

from packages.schemas.agent_state import AgentGraphState, DomainObjectRef, RuntimeInterruptRef
from packages.schemas.runtime_state import TurnType


def _reference(object_type: str) -> DomainObjectRef:
    return DomainObjectRef(
        object_type=object_type,
        object_id=uuid4(),
        version=1,
        content_hash="d" * 64,
    )


def _state(**overrides: object) -> AgentGraphState:
    values: dict[str, object] = {
        "schema_version": "2",
        "run_id": uuid4(),
        "turn_id": uuid4(),
        "conversation_id": uuid4(),
        "tenant_id": uuid4(),
        "case_id": uuid4(),
        "triggering_actor_id": uuid4(),
        "turn_request_message_id": uuid4(),
        "turn_type": TurnType.CASE_QUESTION,
        "runtime_configuration_ref": _reference("runtime_configuration"),
        "budget_snapshot_ref": _reference("budget_snapshot"),
    }
    values.update(overrides)
    return AgentGraphState(**values)


@pytest.mark.parametrize(
    "forbidden_key",
    [
        "raw_query",
        "rewritten_query",
        "message_text",
        "prompt_text",
        "source_text",
        "draft_text",
        "tool_result",
        "embedding_vector",
        "secret_value",
        "hidden_reasoning",
    ],
)
def test_state_rejects_raw_or_sensitive_content_recursively(forbidden_key: str) -> None:
    with pytest.raises(ValidationError, match="reference-only"):
        _state(domain_refs=(_reference("evidence"),), **{forbidden_key: "must not persist"})


def test_state_rejects_an_arbitrary_dictionary_even_when_nested() -> None:
    with pytest.raises(ValidationError, match="reference-only"):
        _state(domain_refs=(_reference("evidence"), {"metadata": {"safe": "looking"}}))


def test_state_allows_only_reference_and_counter_values() -> None:
    state = _state(
        validated_plan_ref=_reference("validated_execution_plan"),
        domain_refs=(_reference("retrieval_bundle"),),
        context_manifest_refs=(_reference("context_manifest"),),
        interrupt_ref=RuntimeInterruptRef(
            interrupt_id=uuid4(),
            interrupt_type="human_review",
            domain_task_type="review_task",
            domain_task_id=uuid4(),
            version=1,
        ),
        completed_node_ids=("supervisor", "case_qa"),
        last_business_event_id=2,
    )
    assert state.model_dump(mode="json")["domain_refs"][0]["object_type"] == "retrieval_bundle"


def test_reference_only_state_round_trips_through_langgraph_serializer() -> None:
    state = _state(
        validated_plan_ref=_reference("validated_execution_plan"),
        domain_refs=(_reference("evidence"), _reference("retrieval_bundle")),
        context_manifest_refs=(_reference("context_manifest"),),
        completed_node_ids=("supervisor", "case_facts", "policy"),
        plan_step_index=3,
        replan_count=1,
        last_business_event_id=7,
    )

    serialized = JsonPlusSerializer().dumps_typed(state.model_dump(mode="json"))
    restored_payload = JsonPlusSerializer().loads_typed(serialized)
    restored = AgentGraphState.model_validate(restored_payload)

    assert serialized[0] == "msgpack"
    assert restored == state
    assert b"customer message" not in serialized[1]
    assert b"hidden reasoning" not in serialized[1]


@pytest.mark.parametrize(
    "unsafe_key",
    [
        "raw_query",
        "RAW-QUERY",
        "rewritten query",
        "message_text",
        "promptText",
        "source.text",
        "policy-text",
        "draft text",
        "tool_result",
        "tool arguments",
        "embedding_vector",
        "VECTOR",
        "secret_value",
        "hidden_reasoning",
        "chain of thought",
        "metadata",
        "payload",
        "output",
    ],
)
def test_state_rejects_sensitive_keys_at_arbitrary_nested_depth(unsafe_key: str) -> None:
    deeply_nested_payload = {
        "safe": [
            {
                "still_safe": (
                    {"one_more_level": {unsafe_key: "must never reach a checkpoint"}},
                )
            }
        ]
    }

    with pytest.raises(ValidationError, match="reference-only"):
        _state(domain_refs=(_reference("evidence"), deeply_nested_payload))


def test_state_rejects_nested_arbitrary_dictionary_without_a_sensitive_key() -> None:
    arbitrary_nested_payload = {"safe": [{"still_safe": {"untyped": "value"}}]}

    with pytest.raises(ValidationError):
        _state(domain_refs=(_reference("evidence"), arbitrary_nested_payload))
