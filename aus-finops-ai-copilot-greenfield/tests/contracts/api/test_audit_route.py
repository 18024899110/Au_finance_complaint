from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.dependencies import get_current_actor
from apps.api.app.main import app
from apps.api.app.models.attachment import CaseAttachment
from apps.api.app.models.conversation import Case
from apps.api.app.models.security import AuditLog, ResourcePermissionGrant, Tenant
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole, ResourceType


def _actor(tenant_id, *, role=HumanRole.SYSTEM_ADMINISTRATOR, membership_id=None):
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=tenant_id,
        membership_id=membership_id or uuid4(),
        roles=frozenset({role}),
        direct_permissions=frozenset(),
        correlation_id="audit-route-test",
    )


@pytest.mark.asyncio
async def test_operational_audit_projection_excludes_sensitive_summaries(client, session: AsyncSession) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    session.add(
        AuditLog(
            tenant_id=tenant.tenant_id,
            actor_id=uuid4(),
            actor_type="human",
            action="configuration.read",
            object_type="configuration",
            object_id="config-1",
            data_classification="operational",
            before_summary={"secret": "hidden"},
            after_summary={"body": "hidden"},
            metadata_json={"safe": True},
        )
    )
    await session.commit()
    app.dependency_overrides[get_current_actor] = lambda: _actor(tenant.tenant_id)

    response = await client.get("/api/v1/audit/events")

    assert response.status_code == 200
    body = response.json()["events"][0]
    assert body["action"] == "configuration.read"
    assert "before_summary" not in body and "after_summary" not in body
    assert "metadata_json" not in body
    app.dependency_overrides.pop(get_current_actor, None)


@pytest.mark.asyncio
async def test_case_audit_resolves_attachment_scope_without_leaking_unassigned_objects(
    client, session: AsyncSession
) -> None:
    tenant = Tenant()
    session.add(tenant)
    await session.flush()
    case = Case(tenant_id=tenant.tenant_id)
    session.add(case)
    await session.flush()
    attachment = CaseAttachment(
        tenant_id=tenant.tenant_id,
        case_id=case.case_id,
        source_id=uuid4(),
        client_request_id=str(uuid4()),
    )
    unassigned_attachment = CaseAttachment(
        tenant_id=tenant.tenant_id,
        case_id=uuid4(),
        source_id=uuid4(),
        client_request_id=str(uuid4()),
    )
    session.add_all([attachment, unassigned_attachment])
    await session.flush()
    membership_id = uuid4()
    session.add(
        ResourcePermissionGrant(
            membership_id=membership_id,
            resource_type=ResourceType.CASE.value,
            resource_id=case.case_id,
            permission=Permission.AUDIT_READ_CASE.value,
            status="active",
        )
    )
    session.add_all(
        [
            AuditLog(
                tenant_id=tenant.tenant_id,
                actor_id=uuid4(),
                actor_type="human",
                action="attachment.read",
                object_type="case_attachment",
                object_id=str(attachment.attachment_id),
                data_classification="case_metadata",
            ),
            AuditLog(
                tenant_id=tenant.tenant_id,
                actor_id=uuid4(),
                actor_type="human",
                action="attachment.read",
                object_type="case_attachment",
                object_id=str(unassigned_attachment.attachment_id),
                data_classification="case_metadata",
            ),
        ]
    )
    await session.commit()
    app.dependency_overrides[get_current_actor] = lambda: _actor(
        tenant.tenant_id,
        role=HumanRole.AUDIT_RISK_READER,
        membership_id=membership_id,
    )

    response = await client.get("/api/v1/audit/events")

    assert response.status_code == 200
    events = response.json()["events"]
    assert [event["object_id"] for event in events] == [str(attachment.attachment_id)]
    app.dependency_overrides.pop(get_current_actor, None)
