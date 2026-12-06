from uuid import uuid4

from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import has_base_permission
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole


def make_actor(role: HumanRole) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=ActorType.HUMAN,
        user_id=uuid4(),
        tenant_id=uuid4(),
        membership_id=uuid4(),
        roles=frozenset({role}),
        direct_permissions=frozenset(),
        correlation_id="attachment-permissions-test",
    )


def test_attachment_and_evidence_permissions_follow_the_confirmed_matrix() -> None:
    handler = make_actor(HumanRole.CASE_HANDLER)
    reviewer = make_actor(HumanRole.COMPLIANCE_REVIEWER)
    auditor = make_actor(HumanRole.AUDIT_RISK_READER)
    manager = make_actor(HumanRole.KNOWLEDGE_MANAGER)
    administrator = make_actor(HumanRole.SYSTEM_ADMINISTRATOR)

    assert has_base_permission(handler, Permission.ATTACHMENT_REPROCESS)
    assert has_base_permission(handler, Permission.ATTACHMENT_QUARANTINE_REQUEST_RELEASE)
    assert has_base_permission(handler, Permission.EVIDENCE_READ)
    assert not has_base_permission(handler, Permission.EVIDENCE_ATTEST)

    assert has_base_permission(reviewer, Permission.ATTACHMENT_QUARANTINE_REVIEW)
    assert has_base_permission(reviewer, Permission.EVIDENCE_READ)
    assert has_base_permission(reviewer, Permission.EVIDENCE_ATTEST)

    assert has_base_permission(auditor, Permission.EVIDENCE_READ)
    assert not has_base_permission(auditor, Permission.EVIDENCE_ATTEST)

    for actor in (manager, administrator):
        assert not has_base_permission(actor, Permission.ATTACHMENT_REPROCESS)
        assert not has_base_permission(actor, Permission.ATTACHMENT_QUARANTINE_REVIEW)
        assert not has_base_permission(actor, Permission.EVIDENCE_READ)
