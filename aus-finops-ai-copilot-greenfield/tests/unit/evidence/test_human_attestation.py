from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.db.base import Base
from apps.api.app.models.conversation import Case
from apps.api.app.models.evidence import (
    EvidenceItem,
    EvidenceRelation,
    EvidenceSource,
    EvidenceSourceVersion,
    EvidenceSourceViewReceipt,
    HumanAttestation,
)
from apps.api.app.models.security import Tenant
from apps.api.app.security.authorization import ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.human_attestation_service import (
    HumanAttestationConflict,
    HumanAttestationRequest,
    HumanAttestationService,
)


class _AllowingAuthorization:
    def __init__(self) -> None:
        self.calls: list[tuple[Permission, ResourceRef]] = []

    async def require(
        self, actor: AuthorizedActor, permission: Permission, resource: ResourceRef
    ) -> None:
        self.calls.append((permission, resource))


@pytest.fixture
async def session() -> AsyncSession:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as value:
        yield value
    await engine.dispose()


def _actor(*, tenant_id: UUID, user_id: UUID, role: HumanRole) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=user_id,
        actor_type=ActorType.HUMAN,
        user_id=user_id,
        tenant_id=tenant_id,
        membership_id=uuid4(),
        roles=frozenset({role}),
        direct_permissions=frozenset(),
        correlation_id="attestation-test",
    )


async def _seed_assertion(
    session: AsyncSession, *, assertion_author_id: UUID
) -> tuple[UUID, UUID, EvidenceItem]:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    case = Case(tenant_id=tenant.tenant_id)
    session.add(case)
    await session.flush()
    source = EvidenceSource(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        source_kind="attachment",
        source_role="case_handler",
        created_by_type="human",
        created_by_id=assertion_author_id,
    )
    session.add(source)
    await session.flush()
    source_version = EvidenceSourceVersion(
        tenant_id=tenant.tenant_id,
        source_id=source.source_id,
        version_number=1,
        processing_status="ready_with_warning",
        extraction_quality="low_confidence_ocr",
    )
    session.add(source_version)
    await session.flush()
    source.current_source_version_id = source_version.source_version_id
    assertion = EvidenceItem(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        source_id=source.source_id,
        source_version_id=source_version.source_version_id,
        statement="The refund has not arrived.",
        claim_type="assertion",
        verification_status="unverified",
        extraction_quality="low_confidence_ocr",
        materiality="high",
        locator={"page_number": 1},
        created_by_type="human",
        created_by_id=assertion_author_id,
        content_hash="a" * 64,
    )
    session.add(assertion)
    await session.commit()
    return tenant.tenant_id, case.case_id, assertion


@pytest.mark.asyncio
async def test_independent_reviewer_attestation_adds_support_without_erasing_ocr_risk(
    session: AsyncSession,
) -> None:
    assertion_author_id, reviewer_id = uuid4(), uuid4()
    tenant_id, case_id, assertion = await _seed_assertion(
        session, assertion_author_id=assertion_author_id
    )
    authorization = _AllowingAuthorization()
    service = HumanAttestationService(session=session, authorization=authorization)
    reviewer = _actor(
        tenant_id=tenant_id, user_id=reviewer_id, role=HumanRole.COMPLIANCE_REVIEWER
    )
    source_view = await service.record_source_version_view(
        actor=reviewer,
        source_version_id=assertion.source_version_id,
    )

    result = await service.attest(
        actor=reviewer,
        request=HumanAttestationRequest(
            target_evidence_id=assertion.evidence_id,
            source_view_receipt_id=source_view.source_view_receipt_id,
            external_system_category="payment_platform",
            external_reference="external-reference-1",
            signed_statement="I verified that the refund has not arrived.",
            signed_reason="Manual external-system verification completed.",
        ),
    )

    original = await session.get(EvidenceItem, assertion.evidence_id)
    attestation = await session.get(HumanAttestation, result.attestation_id)
    attestation_item = await session.get(EvidenceItem, result.attestation_evidence_id)
    assert original is not None
    assert attestation is not None
    assert attestation_item is not None
    assert original.verification_status == "unverified"
    assert original.extraction_quality == "low_confidence_ocr"
    assert attestation_item.verification_status == "verified"
    assert attestation_item.extraction_quality is None
    assert attestation.attester_id == reviewer_id
    assert attestation.external_system_category == "payment_platform"
    source = await session.get(EvidenceSource, attestation_item.source_id)
    assert source is not None
    assert source.source_kind == "human_attestation"
    assert source.source_role == "structured_system"
    relation = await session.scalar(
        select(EvidenceRelation).where(EvidenceRelation.from_evidence_id == result.attestation_evidence_id)
    )
    assert relation is not None
    assert relation.to_evidence_id == assertion.evidence_id
    assert relation.relation_type == "supports"
    assert [permission for permission, _ in authorization.calls] == [
        Permission.EVIDENCE_READ,
        Permission.EVIDENCE_ATTEST,
    ]


@pytest.mark.asyncio
async def test_attestation_rejects_self_attestation_unauthorized_role_and_missing_exact_view(
    session: AsyncSession,
) -> None:
    assertion_author_id, reviewer_id = uuid4(), uuid4()
    tenant_id, _, assertion = await _seed_assertion(session, assertion_author_id=assertion_author_id)
    assertion_id, source_version_id = assertion.evidence_id, assertion.source_version_id
    authorization = _AllowingAuthorization()
    service = HumanAttestationService(session=session, authorization=authorization)
    self_reviewer = _actor(
        tenant_id=tenant_id, user_id=assertion_author_id, role=HumanRole.COMPLIANCE_REVIEWER
    )
    with pytest.raises(AuthorizationDenied, match="own assertion"):
        await service.attest(
            actor=self_reviewer,
            request=HumanAttestationRequest(
                target_evidence_id=assertion_id,
                source_view_receipt_id=uuid4(),
                external_system_category="payment_platform",
                external_reference="reference",
                signed_statement="I verified it.",
                signed_reason="Reason.",
            ),
        )

    handler = _actor(tenant_id=tenant_id, user_id=reviewer_id, role=HumanRole.CASE_HANDLER)
    with pytest.raises(AuthorizationDenied, match="Compliance Reviewer"):
        await service.record_source_version_view(
            actor=handler, source_version_id=source_version_id
        )

    reviewer = _actor(
        tenant_id=tenant_id, user_id=reviewer_id, role=HumanRole.COMPLIANCE_REVIEWER
    )
    with pytest.raises(HumanAttestationConflict, match="source-view receipt"):
        await service.attest(
            actor=reviewer,
            request=HumanAttestationRequest(
                target_evidence_id=assertion_id,
                source_view_receipt_id=uuid4(),
                external_system_category="payment_platform",
                external_reference="reference",
                signed_statement="I verified it.",
                signed_reason="Reason.",
            ),
        )


@pytest.mark.asyncio
async def test_duplicate_attestation_by_the_same_reviewer_is_rejected(session: AsyncSession) -> None:
    assertion_author_id, reviewer_id = uuid4(), uuid4()
    tenant_id, _, assertion = await _seed_assertion(session, assertion_author_id=assertion_author_id)
    service = HumanAttestationService(session=session, authorization=_AllowingAuthorization())
    reviewer = _actor(
        tenant_id=tenant_id, user_id=reviewer_id, role=HumanRole.COMPLIANCE_REVIEWER
    )
    source_view = await service.record_source_version_view(
        actor=reviewer, source_version_id=assertion.source_version_id
    )
    request = HumanAttestationRequest(
        target_evidence_id=assertion.evidence_id,
        source_view_receipt_id=source_view.source_view_receipt_id,
        external_system_category="payment_platform",
        external_reference="external-reference-1",
        signed_statement="I verified that the refund has not arrived.",
        signed_reason="Manual external-system verification completed.",
    )
    await service.attest(actor=reviewer, request=request)
    with pytest.raises(HumanAttestationConflict, match="already attested"):
        await service.attest(actor=reviewer, request=request)

    assert await session.scalar(select(func.count()).select_from(HumanAttestation)) == 1
    assert await session.scalar(select(func.count()).select_from(EvidenceSourceViewReceipt)) == 1


@pytest.mark.asyncio
async def test_attestation_rejects_a_receipt_for_a_different_source_version(session: AsyncSession) -> None:
    assertion_author_id, reviewer_id = uuid4(), uuid4()
    tenant_id, _, assertion = await _seed_assertion(session, assertion_author_id=assertion_author_id)
    assertion_id, source_id = assertion.evidence_id, assertion.source_id
    source = await session.get(EvidenceSource, source_id)
    assert source is not None
    other_version_id = uuid4()
    other_version = EvidenceSourceVersion(
        source_version_id=other_version_id,
        tenant_id=tenant_id,
        source_id=source_id,
        version_number=2,
        processing_status="ready_with_warning",
        extraction_quality="low_confidence_ocr",
    )
    session.add(other_version)
    await session.commit()
    service = HumanAttestationService(session=session, authorization=_AllowingAuthorization())
    reviewer = _actor(
        tenant_id=tenant_id, user_id=reviewer_id, role=HumanRole.COMPLIANCE_REVIEWER
    )
    other_receipt = await service.record_source_version_view(
        actor=reviewer, source_version_id=other_version_id
    )

    with pytest.raises(HumanAttestationConflict, match="source-view receipt"):
        await service.attest(
            actor=reviewer,
            request=HumanAttestationRequest(
                target_evidence_id=assertion_id,
                source_view_receipt_id=other_receipt.source_view_receipt_id,
                external_system_category="payment_platform",
                external_reference="reference",
                signed_statement="I verified it.",
                signed_reason="Reason.",
            ),
        )
