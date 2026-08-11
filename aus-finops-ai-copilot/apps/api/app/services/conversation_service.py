"""Creation and access rules for the single durable Case Conversation."""

from __future__ import annotations

from uuid import UUID

from packages.schemas.runtime_types import ConversationStatus
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.runtime.types import ConversationRef, ConversationResponse
from app.models.case import Case
from app.models.conversation import Conversation
from app.repositories.audit_repository import AuditRepository
from app.repositories.case_repository import CaseRepository
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.security_repository import SecurityRepository
from app.schemas.audit import AuditDataClassification, AuditEvent
from app.security.authorization import AuthorizationService, PermissionDeniedError
from app.security.permissions import Permission
from app.security.types import AuthorizedActor


class ConversationNotAvailableError(LookupError):
    """Raised without disclosing whether an inaccessible Case exists."""


class ConversationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.case_repository = CaseRepository(session)
        self.conversation_repository = ConversationRepository(session)
        self.audit_repository = AuditRepository(session)
        self.authorization = AuthorizationService(SecurityRepository(session))

    async def create_for_new_case(self, *, actor: AuthorizedActor, case_id: UUID) -> ConversationRef:
        self._require(actor, Permission.CASE_CREATE)
        case = await self.case_repository.get_by_id_and_tenant(case_id, actor.tenant_id)
        if case is None:
            raise ConversationNotAvailableError("case_not_found")
        conversation, _ = await self._get_or_create(case=case)
        return _to_ref(conversation)

    async def ensure_for_open_case(self, *, actor: AuthorizedActor, case_id: UUID) -> ConversationRef:
        self._require(actor, Permission.CASE_READ)
        case = await self.case_repository.get_authorized(
            case_id=case_id, actor=actor, permission=Permission.CASE_READ
        )
        if case is None:
            raise ConversationNotAvailableError("case_not_found")
        if case.status == "closed":
            raise ConversationNotAvailableError("case_is_closed")

        conversation, created = await self._get_or_create(case=case)
        if created:
            await self.audit_repository.append(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor,
                    action="conversation.legacy_open_case_migrated",
                    object_type="conversation",
                    object_id=str(conversation.conversation_id),
                    data_classification=AuditDataClassification.CASE,
                    before_summary=None,
                    after_summary={"source": "legacy_open_case", "case_id": str(case_id)},
                    metadata={},
                    request_id=None,
                )
            )
        return _to_ref(conversation)

    async def get_for_case(
        self, *, actor: AuthorizedActor, case_id: UUID
    ) -> ConversationResponse | None:
        self._require(actor, Permission.CASE_READ)
        case = await self.case_repository.get_authorized(
            case_id=case_id, actor=actor, permission=Permission.CASE_READ
        )
        if case is None:
            return None
        conversation = await self.conversation_repository.get_for_case(
            tenant_id=actor.tenant_id, case_id=case_id
        )
        if conversation is None:
            return None
        return ConversationResponse(
            conversation_id=conversation.conversation_id,
            case_id=conversation.case_id,
            status=ConversationStatus(conversation.status),
            active_turn_id=conversation.active_turn_id,
            summary_cursor=conversation.summary_cursor,
            version=conversation.version,
        )

    async def _get_or_create(self, *, case: Case) -> tuple[Conversation, bool]:
        case_id = case.case_id
        tenant_id = case.tenant_id
        conversation = await self.conversation_repository.get_for_case(
            tenant_id=tenant_id, case_id=case_id, for_update=True
        )
        if conversation is not None:
            return conversation, False

        try:
            async with self.session.begin_nested():
                conversation = Conversation(tenant_id=tenant_id, case_id=case_id)
                self.session.add(conversation)
                await self.session.flush()
        except IntegrityError:
            conversation = await self.conversation_repository.get_for_case(
                tenant_id=tenant_id, case_id=case_id, for_update=True
            )
            if conversation is None:
                raise
            return conversation, False
        return conversation, True

    def _require(self, actor: AuthorizedActor, permission: Permission) -> None:
        try:
            self.authorization.require(actor=actor, permission=permission)
        except PermissionDeniedError as exc:
            raise ConversationNotAvailableError("conversation_access_denied") from exc


def _to_ref(conversation: Conversation) -> ConversationRef:
    return ConversationRef(
        conversation_id=conversation.conversation_id,
        case_id=conversation.case_id,
        version=conversation.version,
    )
