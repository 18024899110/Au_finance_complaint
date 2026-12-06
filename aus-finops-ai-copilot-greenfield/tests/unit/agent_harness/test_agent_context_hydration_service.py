from dataclasses import dataclass
from datetime import date
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from apps.api.app.models.agent_harness import AgentContextManifest
from apps.api.app.models.conversation import ConversationMessage
from apps.api.app.models.evidence import EvidenceItem, EvidenceSource, EvidenceSourceVersion
from apps.api.app.services.agent_context_hydration_service import (
    AgentContextHydrationService,
    ContextHydrationUnavailable,
)
from packages.agent_harness.context_builder import AgentContextRequest
from packages.schemas.agent_output_types import PolicyIssueInput
from packages.schemas.agent_types import AgentDomainResultRef, AgentName, AgentNodeId
from packages.schemas.context_types import ContextSectionKind
from tests.unit.agent_harness.test_harness_services import _run_and_context


@dataclass(frozen=True)
class PlaintextMessageDecryptor:
    """Test-only adapter; production composition must supply tenant-bound decryption."""

    def unprotect(self, *, tenant_id: UUID, ciphertext: str, key_ref: str) -> str:
        assert key_ref == "test-key"
        return ciphertext.removeprefix(f"{tenant_id}:")


@dataclass(frozen=True)
class WordCounter:
    def count(self, *, text: str, tokenizer_version: str) -> int:
        assert tokenizer_version == "test-tokenizer-v1"
        return len(text.split())


async def _add_case_evidence(session, context, *, source_role: str = "case_attachment") -> EvidenceItem:
    source_version_id = uuid4()
    source = EvidenceSource(
        tenant_id=context.tenant_id,
        case_id=context.case_id,
        source_kind="attachment",
        source_role=source_role,
        current_source_version_id=source_version_id,
        lifecycle_status="active",
        created_by_type="system",
    )
    session.add(source)
    await session.flush()
    session.add(
        EvidenceSourceVersion(
            source_version_id=source_version_id,
            source_id=source.source_id,
            tenant_id=context.tenant_id,
            version_number=1,
            processing_status="ready",
            page_count=1,
        )
    )
    evidence = EvidenceItem(
        tenant_id=context.tenant_id,
        case_id=context.case_id,
        source_id=source.source_id,
        source_version_id=source_version_id,
        statement="The customer reports an unrecognised fee.",
        claim_type="customer_statement",
        verification_status="unverified",
        extraction_quality="normal",
        materiality="high",
        lifecycle_status="active",
        locator={"page_number": 1},
        created_by_type="agent",
        content_hash="e" * 64,
        version=1,
    )
    session.add(evidence)
    await session.flush()
    return evidence


def _service(session) -> AgentContextHydrationService:
    return AgentContextHydrationService(
        session,
        message_decryptor=PlaintextMessageDecryptor(),
        token_counter=WordCounter(),
    )


@pytest.mark.asyncio
async def test_hydration_scopes_messages_and_evidence_by_role_and_persists_no_text(session) -> None:
    async with session.begin():
        context, _ = await _run_and_context(session, agent=AgentName.CASE_QA)
        current_message = await session.scalar(
            select(ConversationMessage).where(
                ConversationMessage.conversation_id == context.conversation_id,
                ConversationMessage.sequence_no == 1,
            )
        )
        assert current_message is not None
        evidence = await _add_case_evidence(session, context)

        built = await _service(session).build(
            request=AgentContextRequest(
                context=context,
                turn_message_id=current_message.message_id,
                domain_refs=(
                    AgentDomainResultRef(
                        result_type="evidence_item",
                        result_id=evidence.evidence_id,
                        result_version=1,
                        content_hash=evidence.content_hash,
                    ),
                ),
                token_limit=100,
            ),
            call_id=uuid4(),
            tokenizer_version="test-tokenizer-v1",
        )

        assert {section.kind for section in built.context.sections} >= {
            ContextSectionKind.ROLE_CONTRACT,
            ContextSectionKind.CURRENT_REQUEST,
            ContextSectionKind.RETRIEVAL_CONTEXT,
        }
        assert all("sealed" not in entry.model_dump_json() for entry in built.manifest.entries)
        stored = await session.scalar(select(AgentContextManifest))
        assert stored is not None
        assert "unrecognised" not in str(stored.__dict__)


@pytest.mark.asyncio
async def test_policy_receives_only_structured_issue_and_experience_is_disabled(session) -> None:
    async with session.begin():
        policy_context, _ = await _run_and_context(session, agent=AgentName.POLICY)
        message = await session.scalar(
            select(ConversationMessage).where(
                ConversationMessage.conversation_id == policy_context.conversation_id
            )
        )
        assert message is not None
        built = await _service(session).build(
            request=AgentContextRequest(
                context=policy_context,
                turn_message_id=message.message_id,
                policy_issues=(
                    PolicyIssueInput(
                        issue_id=uuid4(),
                        issue_summary="Assess fee disclosure.",
                        product_area="cards",
                        jurisdiction="AU",
                        applicability_date=date(2026, 1, 1),
                        applicability_date_basis="case event date",
                        supporting_evidence_ids=(),
                    ),
                ),
                token_limit=100,
            ),
            call_id=uuid4(),
            tokenizer_version="test-tokenizer-v1",
        )
        assert {section.kind for section in built.context.sections} == {
            ContextSectionKind.ROLE_CONTRACT,
            ContextSectionKind.DURABLE_PROJECTION,
        }
        assert all(section.kind is not ContextSectionKind.CURRENT_REQUEST for section in built.context.sections)

        qa_context = policy_context.model_copy(
            update={"agent": AgentName.CASE_QA, "node_id": AgentNodeId.CASE_QA}
        )
        with pytest.raises(ContextHydrationUnavailable, match="experience capability is not active"):
            await _service(session).build(
                request=AgentContextRequest(
                    context=qa_context,
                    turn_message_id=message.message_id,
                    domain_refs=(
                        AgentDomainResultRef(
                            result_type="tenant_experience",
                            result_id=uuid4(),
                            result_version=1,
                            content_hash="f" * 64,
                        ),
                    ),
                    token_limit=100,
                ),
                call_id=uuid4(),
                tokenizer_version="test-tokenizer-v1",
            )
