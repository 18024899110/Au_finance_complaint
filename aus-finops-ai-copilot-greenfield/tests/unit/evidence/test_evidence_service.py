from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.attachment import SourcePage
from apps.api.app.models.conversation import (
    AgentRun,
    Case,
    Conversation,
    ConversationMessage,
    ConversationTurn,
)
from apps.api.app.models.evidence import (
    EvidenceItem,
    EvidenceRelation,
    EvidenceSource,
    EvidenceSourceVersion,
)
from apps.api.app.models.security import Tenant
from apps.api.app.security.types import ActorType, AuthorizedActor
from apps.api.app.services.evidence_service import (
    EvidenceProvenanceError,
    EvidenceScopeError,
    EvidenceService,
    TrustedEvidenceRunScope,
)
from packages.schemas.evidence_types import (
    EvidenceClaimType,
    EvidenceLocator,
    Materiality,
    ProposedEvidenceChangeSet,
    ProposedEvidenceItem,
    ProposedEvidenceRelation,
    VerificationStatus,
)


def _agent(tenant_id: UUID) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.AGENT,
        user_id=None,
        tenant_id=tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id="evidence-test",
    )


def _changeset(*, source_id: UUID, source_version_id: UUID, page_number: int = 1) -> ProposedEvidenceChangeSet:
    return ProposedEvidenceChangeSet(
        schema_version="1",
        proposal_id=uuid4(),
        items=(
            ProposedEvidenceItem(
                client_ref="refund-request",
                source_id=source_id,
                source_version_id=source_version_id,
                statement="The customer requested a refund.",
                claim_type=EvidenceClaimType.FACT_CLAIM,
                verification_status_proposal=VerificationStatus.VERIFIED,
                materiality_proposal=Materiality.HIGH,
                locator=EvidenceLocator(page_number=page_number),
            ),
        ),
    )


@pytest.fixture
async def session() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as value:
        yield value
    await engine.dispose()


async def _seed_ready_attachment_source(
    session: AsyncSession, *, low_quality: bool = False
) -> tuple[UUID, UUID, UUID, UUID, UUID]:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    case = Case(tenant_id=tenant.tenant_id)
    session.add(case)
    await session.flush()
    conversation = Conversation(tenant_id=tenant.tenant_id, case_id=case.case_id)
    session.add(conversation)
    await session.flush()
    message = ConversationMessage(
        conversation_id=conversation.conversation_id,
        role="user",
        content_ciphertext="test",
        content_key_ref="test-key",
        message_type="user_request",
        sequence_no=1,
        content_hash="a" * 64,
    )
    session.add(message)
    await session.flush()
    turn = ConversationTurn(
        conversation_id=conversation.conversation_id,
        user_message_id=message.message_id,
        turn_type="initial_run",
        idempotency_key=uuid4().hex,
        request_hash="b" * 64,
    )
    session.add(turn)
    await session.flush()
    run = AgentRun(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        conversation_id=conversation.conversation_id,
        turn_id=turn.turn_id,
        attempt_no=1,
        checkpoint_thread_id=str(uuid4()),
    )
    session.add(run)
    source = EvidenceSource(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        source_kind="attachment",
        source_role="attachment",
        created_by_type="system",
    )
    session.add(source)
    await session.flush()
    version = EvidenceSourceVersion(
        tenant_id=tenant.tenant_id,
        source_id=source.source_id,
        version_number=1,
        processing_status="ready_with_warning" if low_quality else "ready",
        extraction_quality="low_confidence_ocr" if low_quality else "normal",
    )
    session.add(version)
    await session.flush()
    source.current_source_version_id = version.source_version_id
    session.add(
        SourcePage(
            tenant_id=tenant.tenant_id,
            case_id=case.case_id,
            source_id=source.source_id,
            source_version_id=version.source_version_id,
            page_number=1,
            canonical_text="The customer requested a refund.",
            search_text="the customer requested a refund",
            canonical_text_hash="c" * 64,
            search_text_hash="d" * 64,
            quality="low_confidence_ocr" if low_quality else "normal",
            structure_locator={},
        )
    )
    await session.commit()
    return tenant.tenant_id, case.case_id, run.run_id, source.source_id, version.source_version_id


@pytest.mark.asyncio
async def test_agent_proposal_uses_trusted_scope_and_never_self_verifies(
    session: AsyncSession,
) -> None:
    tenant_id, case_id, run_id, source_id, source_version_id = await _seed_ready_attachment_source(
        session, low_quality=True
    )
    changeset = _changeset(source_id=source_id, source_version_id=source_version_id)

    result = await EvidenceService(session).apply_agent_proposal(
        actor=_agent(tenant_id),
        scope=TrustedEvidenceRunScope(tenant_id=tenant_id, case_id=case_id, run_id=run_id, node_id="facts"),
        changeset=changeset,
    )
    item = await session.get(EvidenceItem, result.evidence_ids[0])

    assert item is not None
    assert item.verification_status == "unverified"
    assert item.extraction_quality == "low_confidence_ocr"
    assert item.materiality == "high"


@pytest.mark.asyncio
async def test_repeated_proposal_delivery_does_not_create_duplicate_evidence(
    session: AsyncSession,
) -> None:
    tenant_id, case_id, run_id, source_id, source_version_id = await _seed_ready_attachment_source(session)
    changeset = _changeset(source_id=source_id, source_version_id=source_version_id)
    scope = TrustedEvidenceRunScope(tenant_id=tenant_id, case_id=case_id, run_id=run_id, node_id="facts")
    service = EvidenceService(session)

    await service.apply_agent_proposal(actor=_agent(tenant_id), scope=scope, changeset=changeset)
    await service.apply_agent_proposal(actor=_agent(tenant_id), scope=scope, changeset=changeset)

    assert await session.scalar(select(func.count()).select_from(EvidenceItem)) == 1


@pytest.mark.asyncio
async def test_agent_proposal_appends_relations_only_between_evidence_in_the_same_case(
    session: AsyncSession,
) -> None:
    tenant_id, case_id, run_id, source_id, source_version_id = await _seed_ready_attachment_source(session)
    changeset = ProposedEvidenceChangeSet(
        schema_version="1",
        proposal_id=uuid4(),
        items=(
            _changeset(source_id=source_id, source_version_id=source_version_id).items[0],
            ProposedEvidenceItem(
                client_ref="refund-evidence",
                source_id=source_id,
                source_version_id=source_version_id,
                statement="The attachment records the refund request.",
                claim_type=EvidenceClaimType.ASSERTION,
                verification_status_proposal=VerificationStatus.UNVERIFIED,
                materiality_proposal=Materiality.MEDIUM,
                locator=EvidenceLocator(page_number=1),
            ),
        ),
        relations=(
            ProposedEvidenceRelation(
                relation_type="supports",
                from_client_ref="refund-evidence",
                to_client_ref="refund-request",
                reason_code="same_attachment",
            ),
        ),
    )

    await EvidenceService(session).apply_agent_proposal(
        actor=_agent(tenant_id),
        scope=TrustedEvidenceRunScope(tenant_id=tenant_id, case_id=case_id, run_id=run_id, node_id="facts"),
        changeset=changeset,
    )

    relation = await session.scalar(select(EvidenceRelation))
    assert relation is not None
    assert relation.tenant_id == tenant_id
    assert relation.case_id == case_id
    assert relation.relation_type == "supports"


@pytest.mark.asyncio
async def test_wrong_case_or_locator_is_rejected_before_evidence_is_created(
    session: AsyncSession,
) -> None:
    tenant_id, case_id, run_id, source_id, source_version_id = await _seed_ready_attachment_source(session)
    service = EvidenceService(session)
    actor = _agent(tenant_id)

    with pytest.raises(EvidenceScopeError):
        await service.apply_agent_proposal(
            actor=actor,
            scope=TrustedEvidenceRunScope(
                tenant_id=tenant_id,
                case_id=uuid4(),
                run_id=run_id,
                node_id="facts",
            ),
            changeset=_changeset(source_id=source_id, source_version_id=source_version_id),
        )
    with pytest.raises(EvidenceProvenanceError):
        await service.apply_agent_proposal(
            actor=actor,
            scope=TrustedEvidenceRunScope(
                tenant_id=tenant_id, case_id=case_id, run_id=run_id, node_id="facts"
            ),
            changeset=_changeset(
                source_id=source_id,
                source_version_id=source_version_id,
                page_number=2,
            ),
        )

    assert await session.scalar(select(func.count()).select_from(EvidenceItem)) == 0
