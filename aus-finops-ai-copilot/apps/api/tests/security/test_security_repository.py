from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from app.repositories.security_repository import (
    MembershipContext,
    ResourceGrantRecord,
    SecurityRepository,
)
from app.security.permissions import Permission
from app.security.types import HumanRole, ResourceType


class ScalarResult:
    def __init__(self, value: object | None) -> None:
        self.value = value

    def scalar_one_or_none(self) -> object | None:
        return self.value


class ScalarRowsResult:
    def __init__(self, values: list[object]) -> None:
        self.values = values

    def scalars(self) -> ScalarRowsResult:
        return self

    def all(self) -> list[object]:
        return self.values


class RecordingSession:
    def __init__(self, results: list[object]) -> None:
        self.results = results
        self.statements: list[object] = []

    async def execute(self, statement: object) -> object:
        self.statements.append(statement)
        return self.results.pop(0)


class ActiveMembership:
    def __init__(self) -> None:
        self.membership_id = uuid4()
        self.user_id = uuid4()
        self.tenant_id = uuid4()
        self.version = 3


@pytest.mark.asyncio
async def test_active_membership_context_uses_only_active_roles_and_unexpired_grants() -> None:
    membership = ActiveMembership()
    session = RecordingSession(
        [
            ScalarResult(membership),
            ScalarRowsResult([HumanRole.CASE_HANDLER.value, HumanRole.COMPLIANCE_REVIEWER.value]),
            ScalarRowsResult([Permission.CASE_CREATE.value, Permission.CASE_RUN.value]),
        ]
    )

    context = await SecurityRepository(session).get_active_membership_context(
        user_id=membership.user_id,
        tenant_id=membership.tenant_id,
    )

    assert context == MembershipContext(
        membership_id=membership.membership_id,
        user_id=membership.user_id,
        tenant_id=membership.tenant_id,
        membership_version=3,
        roles=frozenset({HumanRole.CASE_HANDLER, HumanRole.COMPLIANCE_REVIEWER}),
        direct_permissions=frozenset({Permission.CASE_CREATE.value, Permission.CASE_RUN.value}),
    )
    compiled_grants = str(session.statements[2])
    assert "expires_at" in compiled_grants
    assert "status" in compiled_grants


@pytest.mark.asyncio
async def test_missing_or_inactive_membership_does_not_return_cross_tenant_context() -> None:
    session = RecordingSession([ScalarResult(None)])

    context = await SecurityRepository(session).get_active_membership_context(
        user_id=uuid4(),
        tenant_id=uuid4(),
    )

    assert context is None
    compiled_membership = str(session.statements[0])
    assert "tenant_id" in compiled_membership
    assert "status" in compiled_membership


@pytest.mark.asyncio
async def test_resource_grants_are_membership_scoped_and_exclude_expired_rows() -> None:
    membership_id = uuid4()
    resource_id = uuid4()
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    row = type(
        "Grant",
        (),
        {
            "grant_id": uuid4(),
            "membership_id": membership_id,
            "resource_type": ResourceType.CASE.value,
            "resource_id": resource_id,
            "permission": Permission.CASE_READ.value,
            "version": 2,
            "expires_at": expires_at,
        },
    )()
    session = RecordingSession([ScalarRowsResult([row])])

    grants = await SecurityRepository(session).list_active_resource_grants(
        membership_id=membership_id,
        permission=Permission.CASE_READ,
    )

    assert grants == [
        ResourceGrantRecord(
            grant_id=row.grant_id,
            membership_id=membership_id,
            resource_type=ResourceType.CASE,
            resource_id=resource_id,
            permission=Permission.CASE_READ.value,
            version=2,
            expires_at=expires_at,
        )
    ]
    compiled_grants = str(session.statements[0])
    assert "membership_id" in compiled_grants
    assert "expires_at" in compiled_grants


@pytest.mark.asyncio
async def test_approval_lock_requires_request_and_tenant_scope() -> None:
    request = object()
    request_id = uuid4()
    tenant_id = uuid4()
    session = RecordingSession([ScalarResult(request)])

    locked = await SecurityRepository(session).lock_approval_request(
        request_id=request_id,
        tenant_id=tenant_id,
    )

    assert locked is request
    compiled_request = str(session.statements[0])
    assert "tenant_id" in compiled_request
    assert "FOR UPDATE" in compiled_request


def test_security_repository_has_no_generic_id_lookup() -> None:
    assert "get_by_id" not in inspect.getsource(SecurityRepository)
