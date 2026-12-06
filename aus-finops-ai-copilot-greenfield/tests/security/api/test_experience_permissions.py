from uuid import uuid4

import pytest

from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied, has_base_permission
from apps.api.app.security.types import ActorType, AuthorizedActor, HumanRole
from apps.api.app.services.historical_case_experience_service import (
    HistoricalCaseExperienceService,
)


def _actor(role: HumanRole, *, actor_type: ActorType = ActorType.HUMAN) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid4(),
        actor_type=actor_type,
        user_id=uuid4() if actor_type is ActorType.HUMAN else None,
        tenant_id=uuid4(),
        membership_id=uuid4() if actor_type is ActorType.HUMAN else None,
        roles=frozenset({role}),
        direct_permissions=frozenset(),
        correlation_id="test",
    )


def test_case_handler_cannot_browse_experience() -> None:
    actor = _actor(HumanRole.CASE_HANDLER)
    assert not has_base_permission(actor, Permission.EXPERIENCE_KNOWLEDGE_READ)
    with pytest.raises(AuthorizationDenied):
        HistoricalCaseExperienceService.authorize_knowledge_publication(actor)


def test_compliance_reviewer_can_review_privacy_but_not_publish() -> None:
    actor = _actor(HumanRole.COMPLIANCE_REVIEWER)
    HistoricalCaseExperienceService.authorize_privacy_review(actor)
    with pytest.raises(AuthorizationDenied):
        HistoricalCaseExperienceService.authorize_knowledge_publication(actor)


def test_knowledge_manager_can_publish_but_not_privacy_review() -> None:
    actor = _actor(HumanRole.KNOWLEDGE_MANAGER)
    HistoricalCaseExperienceService.authorize_knowledge_publication(actor)
    with pytest.raises(AuthorizationDenied):
        HistoricalCaseExperienceService.authorize_privacy_review(actor)


def test_service_account_cannot_approve_experience() -> None:
    actor = _actor(HumanRole.KNOWLEDGE_MANAGER, actor_type=ActorType.SERVICE_ACCOUNT)
    with pytest.raises(AuthorizationDenied):
        HistoricalCaseExperienceService.authorize_knowledge_publication(actor)
