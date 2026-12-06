from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import jwt
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.config import get_settings
from apps.api.app.db.base import Base
from apps.api.app.db.session import get_session
from apps.api.app.main import app
from apps.api.app.models.conversation import (
    AgentRun,
    Case,
    ConversationMessage,
    ConversationTurn,
    OutboxEvent,
)
from apps.api.app.models.security import (
    MembershipRoleAssignment,
    ResourcePermissionGrant,
    Tenant,
    TenantMembership,
    User,
)
from apps.api.app.repositories.run_event_repository import RunEventRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.schemas.run_events import RunEventInput, RunEventType
from apps.api.app.security.authorization import AuthorizationService
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import HumanRole, ResourceType
from apps.api.app.services.conversation_service import (
    ConversationService,
    ProtectedMessageContent,
    TurnRequest,
)
from apps.api.app.services.run_event_service import RunEventService
from tests.support.agent_harness import ActiveCapabilityService


class TestMessageProtector:
    def protect(self, *, tenant_id: UUID, plaintext: str) -> ProtectedMessageContent:
        return ProtectedMessageContent(
            ciphertext=f"test-ciphertext:{len(plaintext)}", key_ref="test-key"
        )


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as value:
        yield value
    await engine.dispose()


@pytest.fixture
async def client(session: AsyncSession) -> AsyncIterator[httpx.AsyncClient]:
    async def override_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = override_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as value:
        yield value
    app.dependency_overrides.clear()


def auth_headers(*, user_id: UUID, tenant_id: UUID) -> dict[str, str]:
    settings = get_settings()
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "sub": str(user_id),
            "tenant_id": str(tenant_id),
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "jti": "api-route-test",
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )
    return {"Authorization": f"Bearer {token}"}


async def create_case_run(session: AsyncSession) -> tuple[UUID, UUID, UUID, UUID]:
    tenant = Tenant()
    user = User()
    session.add_all((tenant, user))
    await session.flush()
    membership = TenantMembership(tenant_id=tenant.tenant_id, user_id=user.user_id)
    session.add(membership)
    await session.flush()
    session.add(
        MembershipRoleAssignment(
            membership_id=membership.membership_id,
            role=HumanRole.CASE_HANDLER.value,
        )
    )
    await session.commit()

    authorization = AuthorizationService(SecurityRepository(session))
    actor = await authorization.resolve_human_actor(
        user_id=user.user_id, tenant_id=tenant.tenant_id, correlation_id="api-route-test"
    )
    await session.commit()
    service = ConversationService(
        session,
        authorization,
        TestMessageProtector(),
        ActiveCapabilityService(),
    )
    case, conversation = await service.create_case_with_primary_conversation(actor=actor)
    session.add_all(
        (
            ResourcePermissionGrant(
                membership_id=membership.membership_id,
                resource_type=ResourceType.CASE.value,
                resource_id=case.case_id,
                permission=Permission.CASE_READ.value,
            ),
            ResourcePermissionGrant(
                membership_id=membership.membership_id,
                resource_type=ResourceType.CASE.value,
                resource_id=case.case_id,
                permission=Permission.CASE_RUN.value,
            ),
        )
    )
    await session.commit()
    accepted = await service.accept_turn(
        actor=actor,
        request=TurnRequest(
            conversation_id=conversation.conversation_id,
            turn_type="initial_analysis",
            user_content="Sensitive customer content is never part of an API projection.",
            idempotency_key="test-initial-turn",
        ),
    )
    await RunEventService(RunEventRepository(session)).append(
        run=accepted.run,
        event_key=f"run:{accepted.run.run_id}:queued",
        event=RunEventInput(event_type=RunEventType.RUN_QUEUED, payload={"attempt_no": 1}),
    )
    await session.commit()
    return tenant.tenant_id, user.user_id, case.case_id, accepted.run.run_id


@pytest.mark.asyncio
async def test_runtime_reads_require_auth_and_return_only_safe_projections(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    tenant_id, user_id, case_id, run_id = await create_case_run(session)

    unauthenticated = await client.get(f"/api/v1/cases/{case_id}/conversation")
    assert unauthenticated.status_code == 401

    headers = auth_headers(user_id=user_id, tenant_id=tenant_id)
    conversation = await client.get(f"/api/v1/cases/{case_id}/conversation", headers=headers)
    assert conversation.status_code == 200
    assert conversation.json()["case_id"] == str(case_id)
    assert "ciphertext" not in conversation.text

    run = await client.get(f"/api/v1/runs/{run_id}", headers=headers)
    assert run.status_code == 200
    assert run.json()["run_id"] == str(run_id)
    assert "error_code" not in run.json()
    assert "ciphertext" not in run.text


@pytest.mark.asyncio
async def test_runtime_sse_replays_authorized_safe_events_and_honours_cursor(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    tenant_id, user_id, _, run_id = await create_case_run(session)
    headers = auth_headers(user_id=user_id, tenant_id=tenant_id)

    response = await client.get(f"/api/v1/runs/{run_id}/events?after=0", headers=headers)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: run_queued" in response.text
    assert 'data: {"attempt_no":1}' in response.text
    assert "customer" not in response.text

    empty_replay = await client.get(
        f"/api/v1/runs/{run_id}/events?after=1",
        headers={**headers, "Last-Event-ID": "1"},
    )
    assert empty_replay.status_code == 200
    assert empty_replay.text == ""

    conflict = await client.get(
        f"/api/v1/runs/{run_id}/events?after=0",
        headers={**headers, "Last-Event-ID": "1"},
    )
    assert conflict.status_code == 400
    assert conflict.json() == {"detail": "invalid_event_cursor"}


@pytest.mark.asyncio
async def test_cross_tenant_run_access_is_not_disclosed(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    _, _, _, run_id = await create_case_run(session)
    other_tenant = Tenant()
    other_user = User()
    session.add_all((other_tenant, other_user))
    await session.flush()
    session.add(TenantMembership(tenant_id=other_tenant.tenant_id, user_id=other_user.user_id))
    await session.flush()
    await session.commit()

    response = await client.get(
        f"/api/v1/runs/{run_id}",
        headers=auth_headers(user_id=other_user.user_id, tenant_id=other_tenant.tenant_id),
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "not_found"}


@pytest.mark.asyncio
async def test_runtime_writes_fail_closed_without_persisting_user_content(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    tenant_id, user_id, case_id, run_id = await create_case_run(session)
    headers = {
        **auth_headers(user_id=user_id, tenant_id=tenant_id),
        "Idempotency-Key": "d6d4664c-941b-4c7a-88ae-1bd09bc82de6",
    }
    conversation_id = await session.scalar(
        select(AgentRun.conversation_id).where(AgentRun.run_id == run_id)
    )
    assert conversation_id is not None
    before = await _runtime_row_counts(session)

    start = await client.post(
        f"/api/v1/cases/{case_id}/conversation/start",
        headers=headers,
        json={"message": "This must not be stored."},
    )
    turn = await client.post(
        f"/api/v1/conversations/{conversation_id}/turns",
        headers=headers,
        json={"message": "This must not be stored.", "turn_type": "case_question"},
    )
    cancel = await client.post(f"/api/v1/runs/{run_id}/cancel", headers=headers)
    retry = await client.post(f"/api/v1/runs/{run_id}/retry", headers=headers)

    for response in (start, turn, cancel, retry):
        assert response.status_code == 503
        assert response.json() == {
            "code": "runtime_not_enabled",
            "message": "Conversation runtime execution is not enabled.",
        }
    after = await _runtime_row_counts(session)
    assert after == before


@pytest.mark.asyncio
async def test_closed_case_start_is_read_only_and_never_persists_the_command(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    tenant_id, user_id, case_id, _ = await create_case_run(session)
    case = await session.get(Case, case_id)
    assert case is not None
    case.technical_state = "closed"
    await session.commit()
    before = await _runtime_row_counts(session)

    response = await client.post(
        f"/api/v1/cases/{case_id}/conversation/start",
        headers={
            **auth_headers(user_id=user_id, tenant_id=tenant_id),
            "Idempotency-Key": "e9e9b9b1-ed52-4f85-9291-6a5a3c535092",
        },
        json={"message": "This command must not be stored."},
    )

    assert response.status_code == 409
    assert response.json() == {
        "code": "legacy_case_read_only",
        "message": "Closed legacy Cases are read-only.",
    }
    assert await _runtime_row_counts(session) == before


async def _runtime_row_counts(session: AsyncSession) -> tuple[int, int, int, int]:
    counts: list[int] = []
    for model in (ConversationMessage, ConversationTurn, AgentRun, OutboxEvent):
        count = await session.scalar(select(func.count()).select_from(model))
        counts.append(int(count or 0))
    return counts[0], counts[1], counts[2], counts[3]
