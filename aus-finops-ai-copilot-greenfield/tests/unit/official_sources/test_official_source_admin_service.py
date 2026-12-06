from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import OutboxEvent
from apps.api.app.models.official_source import (
    OfficialSourceAllowlistVersion,
    OfficialSourceSyncJob,
)
from apps.api.app.models.security import ApprovalRequest, ApprovalRequestStatus, Tenant
from apps.api.app.schemas.official_sources import OfficialSourceProposal
from apps.api.app.security.policy import AuthorizationDenied
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.official_source_admin_service import (
    OfficialSourceAdminService,
    OfficialSourceConflict,
    OfficialSourceValidationError,
)
from packages.schemas.policy_types import OfficialSourceStatus


def _actor(*, tenant_id: UUID, user_id: UUID | None = None, role: HumanRole = HumanRole.SYSTEM_ADMINISTRATOR) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=user_id or uuid4(),
        tenant_id=tenant_id,
        membership_id=uuid4(),
        roles=frozenset({role}),
        direct_permissions=frozenset(),
        correlation_id="official-source-admin-test",
    )


async def _tenant(session: AsyncSession) -> Tenant:
    tenant = Tenant()
    session.add(tenant)
    await session.commit()
    return tenant


def _proposal(*, request_id: UUID | None = None, origin: str = "https://www.asic.gov.au") -> OfficialSourceProposal:
    return OfficialSourceProposal(
        client_request_id=request_id or uuid4(),
        authority="ASIC",
        jurisdiction="au",
        https_origin=origin,
        path_prefixes=("/regulatory-resources/",),
        entrypoint_url="https://www.asic.gov.au/regulatory-resources/current.pdf",
        expected_content_types=("application/pdf",),
        sync_schedule_ref="official-policy-daily-v1",
    )


@pytest.mark.asyncio
async def test_two_different_administrators_activate_normalized_source_and_preserve_metadata_only(
    session: AsyncSession,
) -> None:
    tenant = await _tenant(session)
    proposer, reviewer = _actor(tenant_id=tenant.tenant_id), _actor(tenant_id=tenant.tenant_id)
    service = OfficialSourceAdminService(session)

    proposed = await service.propose(
        actor=proposer,
        request=_proposal(origin="HTTPS://WWW.ASIC.GOV.AU/"),
    )

    assert proposed.status is OfficialSourceStatus.PENDING_APPROVAL
    assert proposed.https_origin == "https://www.asic.gov.au"
    assert proposed.entrypoint_url == "https://www.asic.gov.au/regulatory-resources/current.pdf"
    assert proposed.current_config_version_id is None
    with pytest.raises(AuthorizationDenied, match="proposer"):
        await service.decide(
            actor=proposer,
            source_id=proposed.source_id,
            decision="approve",
            expected_version=1,
            reason="self approval is forbidden",
        )

    active = await service.decide(
        actor=reviewer,
        source_id=proposed.source_id,
        decision="approve",
        expected_version=1,
        reason="independently reviewed",
    )

    assert active.status is OfficialSourceStatus.ACTIVE
    assert active.current_config_version_id == proposed.pending_config_version_id
    assert active.pending_config_version_id is None
    assert active.current_configuration_hash is not None
    assert "body" not in active.model_dump()
    version = await session.get(OfficialSourceAllowlistVersion, active.current_config_version_id)
    assert version is not None
    assert version.allowed_path_prefixes == ["/regulatory-resources"]
    assert version.entrypoint_url == "https://www.asic.gov.au/regulatory-resources/current.pdf"
    approval = await session.get(ApprovalRequest, version.approval_request_id)
    assert approval is not None and approval.status == ApprovalRequestStatus.APPROVED.value
    jobs = (await session.scalars(select(OfficialSourceSyncJob))).all()
    events = (await session.scalars(select(OutboxEvent))).all()
    assert len(jobs) == 1
    assert jobs[0].source_config_version == str(active.current_config_version_id)
    assert len(events) == 1
    assert events[0].event_type == "official.source.sync.requested"
    assert events[0].reference_id == jobs[0].sync_job_id
    assert events[0].tenant_id is None and events[0].scope_kind == "platform"


@pytest.mark.asyncio
async def test_change_retains_current_configuration_until_distinct_admin_approves(
    session: AsyncSession,
) -> None:
    tenant = await _tenant(session)
    proposer, reviewer = _actor(tenant_id=tenant.tenant_id), _actor(tenant_id=tenant.tenant_id)
    service = OfficialSourceAdminService(session)
    first = await service.propose(actor=proposer, request=_proposal())
    active = await service.decide(
        actor=reviewer, source_id=first.source_id, decision="approve", expected_version=1, reason="reviewed"
    )

    changed = await service.propose(
        actor=proposer,
        source_id=active.source_id,
        expected_version=active.version,
        request=_proposal(origin="https://www.asic.gov.au"),
    )

    assert changed.status is OfficialSourceStatus.ACTIVE
    assert changed.current_config_version_id == active.current_config_version_id
    assert changed.pending_config_version_id is not None
    assert changed.pending_config_version_id != active.current_config_version_id
    versions = (await session.scalars(select(OfficialSourceAllowlistVersion))).all()
    assert [version.version_number for version in versions] == [1, 2]
    assert versions[1].previous_allowlist_version_id == versions[0].allowlist_version_id


@pytest.mark.asyncio
async def test_single_administrator_suspends_and_reenable_requires_a_second_administrator(
    session: AsyncSession,
) -> None:
    tenant = await _tenant(session)
    proposer, reviewer = _actor(tenant_id=tenant.tenant_id), _actor(tenant_id=tenant.tenant_id)
    service = OfficialSourceAdminService(session)
    pending = await service.propose(actor=proposer, request=_proposal())
    active = await service.decide(
        actor=reviewer, source_id=pending.source_id, decision="approve", expected_version=1, reason="reviewed"
    )
    job = OfficialSourceSyncJob(
        source_id=active.source_id,
        source_config_version="v1",
        status="pending",
        cancel_requested=False,
        attempts=0,
        available_at=datetime.now(UTC),
        version=1,
    )
    session.add(job)
    await session.commit()

    suspended = await service.suspend(
        actor=proposer, source_id=active.source_id, expected_version=active.version, reason="safety pause"
    )
    await session.refresh(job)
    assert suspended.status is OfficialSourceStatus.SUSPENDED
    assert job.cancel_requested is True
    assert job.version == 2
    await session.rollback()

    reenable = await service.request_reenable(
        actor=proposer,
        source_id=suspended.source_id,
        request_id=uuid4(),
        expected_version=suspended.version,
    )
    with pytest.raises(AuthorizationDenied, match="proposer"):
        await service.decide(
            actor=proposer,
            source_id=reenable.source_id,
            decision="approve",
            expected_version=reenable.version,
            reason="self approval is forbidden",
        )
    restored = await service.decide(
        actor=reviewer,
        source_id=reenable.source_id,
        decision="approve",
        expected_version=reenable.version,
        reason="independently reviewed reenable",
    )
    assert restored.status is OfficialSourceStatus.ACTIVE


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "origin,path_prefix",
    [
        ("http://www.asic.gov.au", "/documents"),
        ("https://user@www.asic.gov.au", "/documents"),
        ("https://www.asic.gov.au#fragment", "/documents"),
        ("https://*.asic.gov.au", "/documents"),
        ("https://127.0.0.1", "/documents"),
        ("https://[::1]", "/documents"),
        ("https://localhost", "/documents"),
        ("https://www.аsic.gov.au", "/documents"),
        ("https://www.asic.gov.au", "/documents/%2e%2e/private"),
    ],
)
async def test_unsafe_official_source_addresses_are_rejected(
    session: AsyncSession, origin: str, path_prefix: str
) -> None:
    tenant = await _tenant(session)
    request = _proposal(origin=origin).model_copy(update={"path_prefixes": (path_prefix,)})

    with pytest.raises(OfficialSourceValidationError):
        await OfficialSourceAdminService(session).propose(actor=_actor(tenant_id=tenant.tenant_id), request=request)


@pytest.mark.asyncio
async def test_entrypoint_must_be_exactly_within_its_normalized_allowlist(session: AsyncSession) -> None:
    tenant = await _tenant(session)
    request = _proposal().model_copy(
        update={"entrypoint_url": "https://www.asic.gov.au/private/current.pdf"}
    )

    with pytest.raises(OfficialSourceValidationError, match="entrypoint_outside_allowlist"):
        await OfficialSourceAdminService(session).propose(
            actor=_actor(tenant_id=tenant.tenant_id), request=request
        )


@pytest.mark.asyncio
async def test_non_administrators_cannot_manage_or_read_official_source_metadata(session: AsyncSession) -> None:
    tenant = await _tenant(session)
    service = OfficialSourceAdminService(session)

    with pytest.raises(AuthorizationDenied):
        await service.propose(
            actor=_actor(tenant_id=tenant.tenant_id, role=HumanRole.CASE_HANDLER), request=_proposal()
        )


@pytest.mark.asyncio
async def test_stale_version_and_identity_changes_are_rejected(session: AsyncSession) -> None:
    tenant = await _tenant(session)
    proposer, reviewer = _actor(tenant_id=tenant.tenant_id), _actor(tenant_id=tenant.tenant_id)
    service = OfficialSourceAdminService(session)
    pending = await service.propose(actor=proposer, request=_proposal())
    active = await service.decide(
        actor=reviewer, source_id=pending.source_id, decision="approve", expected_version=1, reason="reviewed"
    )

    with pytest.raises(OfficialSourceConflict, match="stale"):
        await service.suspend(actor=proposer, source_id=active.source_id, expected_version=1, reason="pause")
    with pytest.raises(OfficialSourceConflict, match="identity"):
        await service.propose(
            actor=proposer,
            source_id=active.source_id,
            expected_version=active.version,
            request=_proposal().model_copy(update={"authority": "APRA"}),
        )
