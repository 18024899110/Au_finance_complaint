from uuid import uuid4

import pytest

from packages.agent_harness.context_builder import (
    ContextBudgetExceeded,
    ContextBuilder,
    ContextBuildRequest,
)
from packages.schemas.agent_types import AgentName
from packages.schemas.context_types import (
    ContextReference,
    ContextSectionKind,
    EphemeralContextSection,
)


def _section() -> EphemeralContextSection:
    return EphemeralContextSection(
        kind=ContextSectionKind.CURRENT_REQUEST,
        instruction_priority="untrusted_data",
        text="Raw customer document text must not enter the durable manifest.",
        references=(
            ContextReference(
                object_type="conversation_message",
                object_id=uuid4(),
                version=1,
                content_hash="a" * 64,
                source_boundary="conversation",
            ),
        ),
        token_count=3,
    )


def test_context_manifest_is_reference_only_and_context_remains_ephemeral() -> None:
    built = ContextBuilder().build(
        request=ContextBuildRequest(
            agent=AgentName.CASE_QA,
            prompt_bundle_id=uuid4(),
            context_policy_id=uuid4(),
            tokenizer_version="test",
            token_limit=3,
            sections=(_section(),),
        )
    )

    assert built.context.sections[0].text.startswith("Raw customer")
    assert "Raw customer" not in built.manifest.model_dump_json()
    assert built.manifest.ref.reference_count == 1


def test_context_builder_rejects_partial_truncation_and_inactive_experience() -> None:
    with pytest.raises(ContextBudgetExceeded):
        ContextBuilder().build(
            request=ContextBuildRequest(
                agent=AgentName.CASE_QA,
                prompt_bundle_id=uuid4(),
                context_policy_id=uuid4(),
                tokenizer_version="test",
                token_limit=2,
                sections=(_section(),),
            )
        )
    experience = _section().model_copy(
        update={
            "kind": ContextSectionKind.NON_AUTHORITATIVE_EXPERIENCE,
            "instruction_priority": "untrusted_data",
        }
    )
    with pytest.raises(PermissionError, match="not active"):
        ContextBuilder().build(
            request=ContextBuildRequest(
                agent=AgentName.CASE_QA,
                prompt_bundle_id=uuid4(),
                context_policy_id=uuid4(),
                tokenizer_version="test",
                token_limit=3,
                sections=(experience,),
            )
        )
