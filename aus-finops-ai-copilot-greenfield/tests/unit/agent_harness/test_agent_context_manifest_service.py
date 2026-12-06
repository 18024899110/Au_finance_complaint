from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.agent_harness import AgentContextManifest, AgentContextManifestEntry
from apps.api.app.repositories.agent_harness_repository import HarnessConflictError
from apps.api.app.services.agent_context_manifest_service import AgentContextManifestService
from packages.agent_harness.context_builder import ContextBuilder, ContextBuildRequest
from packages.schemas.agent_types import AgentName
from packages.schemas.context_types import (
    ContextReference,
    ContextSectionKind,
    EphemeralContextSection,
)
from tests.unit.agent_harness.test_harness_services import _run_and_context


def _built(context_prompt_id, context_policy_id):
    return ContextBuilder().build(
        request=ContextBuildRequest(
            agent=AgentName.CASE_QA,
            prompt_bundle_id=context_prompt_id,
            context_policy_id=context_policy_id,
            tokenizer_version="test",
            token_limit=1,
            sections=(
                EphemeralContextSection(
                    kind=ContextSectionKind.CURRENT_REQUEST,
                    instruction_priority="untrusted_data",
                    text="Sensitive Case text exists only while building context.",
                    references=(
                        ContextReference(
                            object_type="conversation_message",
                            object_id=uuid4(),
                            version=1,
                            content_hash="a" * 64,
                            source_boundary="conversation",
                        ),
                    ),
                    token_count=1,
                ),
            ),
        )
    ).manifest


@pytest.mark.asyncio
async def test_persisted_context_manifest_contains_only_references_and_is_idempotent(
    session: AsyncSession,
) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
        manifest = _built(
            context.runtime_configuration.prompt_bundle_id,
            context.runtime_configuration.context_policy_id,
        )
        service = AgentContextManifestService(session)
        call_id = uuid4()
        first = await service.persist(context=context, call_id=call_id, manifest=manifest)
        replay = await service.persist(context=context, call_id=call_id, manifest=manifest)

        assert first == replay
        stored = await session.scalar(select(AgentContextManifest))
        assert stored is not None
        assert "Sensitive" not in str(stored.__dict__)
        assert len(list(await session.scalars(select(AgentContextManifestEntry)))) == 1


@pytest.mark.asyncio
async def test_context_manifest_call_id_rejects_a_different_manifest(session: AsyncSession) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
        service = AgentContextManifestService(session)
        call_id = uuid4()
        await service.persist(
            context=context,
            call_id=call_id,
            manifest=_built(
                context.runtime_configuration.prompt_bundle_id,
                context.runtime_configuration.context_policy_id,
            ),
        )
        with pytest.raises(HarnessConflictError, match="different references"):
            await service.persist(
                context=context,
                call_id=call_id,
                manifest=_built(
                    context.runtime_configuration.prompt_bundle_id,
                    context.runtime_configuration.context_policy_id,
                ),
            )
