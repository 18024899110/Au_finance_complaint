from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import (
    AgentRun,
    AgentRunStatus,
    Case,
    Conversation,
    ConversationMessage,
    ConversationStatus,
    ConversationTurn,
    MessageRole,
    OutboxEvent,
    TurnStatus,
)
from apps.api.app.models.security import ResourcePermissionGrant
from apps.api.app.repositories.conversation_repository import AcceptedTurn, ConversationRepository
from apps.api.app.repositories.run_event_repository import RunEventRepository
from apps.api.app.schemas.run_events import RunEventInput, RunEventType
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import AuthorizationDenied, has_base_permission
from apps.api.app.security.types import AuthorizedActor, ResourceType
from apps.api.app.services.agent_capability_service import AgentCapabilityService
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.case_run_precondition_service import CaseRunPreconditionService
from apps.api.app.services.run_event_service import RunEventService


class ConversationNotFoundError(LookupError):
    pass


class ConversationBusyError(RuntimeError):
    pass


class IdempotencyConflictError(ValueError):
    pass


class MessageProtectionUnavailableError(RuntimeError):
    pass


_CREATOR_CASE_PERMISSIONS = (
    Permission.CASE_READ,
    Permission.CASE_UPDATE,
    Permission.CASE_RUN,
    Permission.ATTACHMENT_UPLOAD,
    Permission.ATTACHMENT_READ,
    Permission.ATTACHMENT_REPROCESS,
    Permission.EVIDENCE_READ,
    Permission.DRAFT_READ,
    Permission.DRAFT_EDIT,
    Permission.DRAFT_SUBMIT,
    Permission.DRAFT_COPY,
    Permission.DRAFT_EXPORT,
    Permission.EXPORT_READ,
)


@dataclass(frozen=True, slots=True)
class ProtectedMessageContent:
    ciphertext: str
    key_ref: str


class MessageContentProtector(Protocol):
    # 1. 输入：调用方传入的 self、tenant_id、plaintext。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 MessageContentProtector 所属的业务约束。
    # 3. 输出：返回签名约定的 ProtectedMessageContent；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def protect(self, *, tenant_id: UUID, plaintext: str) -> ProtectedMessageContent: ...


@dataclass(frozen=True, slots=True)
class TurnRequest:
    conversation_id: UUID
    turn_type: str
    user_content: str
    idempotency_key: str

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TurnRequest 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def request_hash(self) -> str:
        value = "\n".join((str(self.conversation_id), self.turn_type, self.user_content))
        return hashlib.sha256(value.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ReferenceTurnRequest:
    """A user action represented only by a trusted domain reference and content hash."""

    conversation_id: UUID
    turn_type: str
    reference_type: str
    reference_id: UUID
    reference_hash: str
    idempotency_key: str

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ReferenceTurnRequest 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __post_init__(self) -> None:
        if self.turn_type != "manual_draft_validation":
            raise ValueError("reference turns are reserved for manual_draft_validation")
        if self.reference_type != "draft_version" or len(self.reference_hash) != 64:
            raise ValueError("reference turn requires a Draft version and SHA-256 content hash")
        if not self.idempotency_key.strip() or len(self.idempotency_key) > 128:
            raise ValueError("reference turn idempotency key is invalid")

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ReferenceTurnRequest 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def request_hash(self) -> str:
        payload = {
            "conversation_id": str(self.conversation_id),
            "turn_type": self.turn_type,
            "reference_type": self.reference_type,
            "reference_id": str(self.reference_id),
            "reference_hash": self.reference_hash,
        }
        encoded = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ReferenceTurnRequest 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def protected_reference(self) -> str:
        """Safe input to the existing message encryption boundary; it contains no Draft body."""
        return f"{self.reference_type}:{self.reference_id}:{self.reference_hash}"


class ConversationService:
    """Creates interactive work atomically; dispatching is deliberately outside this service."""

    # 1. 输入：调用方传入的 self、session、authorization、message_protector、capability_service。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self,
        session: AsyncSession,
        authorization: AuthorizationService,
        message_protector: MessageContentProtector | None,
        capability_service: AgentCapabilityService | None = None,
    ) -> None:
        self._session = session
        self._repository = ConversationRepository(session)
        self._authorization = authorization
        self._message_protector = message_protector
        self._capability_service = capability_service or AgentCapabilityService(session)

    # 1. 输入：调用方传入的 self、actor。
    # 2. 逻辑：创建新的领域记录，并遵守 ConversationService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[Case, Conversation]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def create_case_with_primary_conversation(
        self, *, actor: AuthorizedActor
    ) -> tuple[Case, Conversation]:
        await self._authorization.require(actor, Permission.CASE_CREATE)
        async with self._session.begin():
            return await self._repository.create_case_with_primary_conversation(tenant_id=actor.tenant_id)

    # 1. 输入：调用方传入的 self、actor。
    # 2. 逻辑：创建新的领域记录，并遵守 ConversationService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[Case, Conversation]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def create_case_for_creator(self, *, actor: AuthorizedActor) -> tuple[Case, Conversation]:
        """Create a Case and the creator's explicit Case scope in one transaction."""
        await self._authorization.require(actor, Permission.CASE_CREATE)
        if actor.membership_id is None:
            raise AuthorizationDenied("Case creation requires an active membership")
        async with self._session.begin():
            case, conversation = await self._repository.create_case_with_primary_conversation(
                tenant_id=actor.tenant_id
            )
            for permission in _CREATOR_CASE_PERMISSIONS:
                if has_base_permission(actor, permission):
                    self._session.add(
                        ResourcePermissionGrant(
                            membership_id=actor.membership_id,
                            resource_type=ResourceType.CASE.value,
                            resource_id=case.case_id,
                            permission=permission.value,
                        )
                    )
            await AuditService(self._session).record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor,
                    action="case.created",
                    object_type="case",
                    object_id=str(case.case_id),
                    data_classification="case_metadata",
                    before_summary=None,
                    after_summary={"conversation_id": str(conversation.conversation_id)},
                    metadata={},
                    request_id=actor.correlation_id,
                )
            )
            return case, conversation

    # 1. 输入：调用方传入的 self、actor、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationService 所属的业务约束。
    # 3. 输出：返回签名约定的 AcceptedTurn；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def accept_turn(self, *, actor: AuthorizedActor, request: TurnRequest) -> AcceptedTurn:
        request_hash = request.request_hash()
        try:
            async with self._session.begin():
                return await self._accept_turn_in_transaction(
                    actor=actor, request=request, request_hash=request_hash
                )
        except IntegrityError as error:
            if "uq_active_turn_per_conversation" not in str(error.orig):
                raise
        existing = await self._repository.find_turn_by_idempotency_key(
            conversation_id=request.conversation_id, idempotency_key=request.idempotency_key
        )
        if existing is not None and existing.request_hash == request_hash:
            return await self._repository.load_accepted_turn(turn=existing)
        raise ConversationBusyError("Another turn is active for this conversation")

    # 1. 输入：调用方传入的 self、actor、request。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationService 所属的业务约束。
    # 3. 输出：返回签名约定的 AcceptedTurn；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def accept_reference_turn(
        self, *, actor: AuthorizedActor, request: ReferenceTurnRequest
    ) -> AcceptedTurn:
        request_hash = request.request_hash()
        try:
            async with self._session.begin():
                return await self._accept_reference_turn_in_transaction(
                    actor=actor, request=request, request_hash=request_hash
                )
        except IntegrityError as error:
            if "uq_active_turn_per_conversation" not in str(error.orig):
                raise
        existing = await self._repository.find_turn_by_idempotency_key(
            conversation_id=request.conversation_id, idempotency_key=request.idempotency_key
        )
        if existing is not None and existing.request_hash == request_hash:
            return await self._repository.load_accepted_turn(turn=existing)
        raise ConversationBusyError("Another turn is active for this conversation")

    # 1. 输入：调用方传入的 self、actor、request、request_hash。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationService 所属的业务约束。
    # 3. 输出：返回签名约定的 AcceptedTurn；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _accept_turn_in_transaction(
        self, *, actor: AuthorizedActor, request: TurnRequest, request_hash: str
    ) -> AcceptedTurn:
        conversation = await self._repository.lock_conversation_for_tenant(
            conversation_id=request.conversation_id, tenant_id=actor.tenant_id
        )
        if conversation is None:
            raise ConversationNotFoundError("Conversation is not available in this tenant")
        await self._authorization.require(
            actor,
            Permission.CASE_RUN,
            ResourceRef(ResourceType.CASE, conversation.case_id),
        )
        existing = await self._repository.find_turn_by_idempotency_key(
            conversation_id=conversation.conversation_id,
            idempotency_key=request.idempotency_key,
        )
        if existing is not None:
            if existing.request_hash != request_hash:
                raise IdempotencyConflictError("Idempotency key was reused for different input")
            return await self._repository.load_accepted_turn(turn=existing)
        if conversation.status != ConversationStatus.ACTIVE:
            raise ConversationBusyError("Conversation does not accept new turns")
        if await self._repository.find_active_turn(conversation_id=conversation.conversation_id):
            raise ConversationBusyError("Another turn is active for this conversation")
        await self._capability_service.require_interactive_snapshot(tenant_id=actor.tenant_id)
        await CaseRunPreconditionService(self._session).require_satisfied(
            tenant_id=actor.tenant_id,
            case_id=conversation.case_id,
        )
        turn_id = uuid4()
        if self._message_protector is None:
            raise MessageProtectionUnavailableError("Message content protection is not configured")
        protected_content = self._message_protector.protect(
            tenant_id=actor.tenant_id, plaintext=request.user_content
        )
        if not protected_content.ciphertext or not protected_content.key_ref:
            raise MessageProtectionUnavailableError("Message content protection returned an invalid result")
        message = ConversationMessage.from_protected_content(
            conversation_id=conversation.conversation_id,
            turn_id=turn_id,
            role=MessageRole.USER,
            content_ciphertext=protected_content.ciphertext,
            content_key_ref=protected_content.key_ref,
            content_hash=hashlib.sha256(request.user_content.encode("utf-8")).hexdigest(),
            message_type="user_request",
            created_by=actor.user_id,
            sequence_no=await self._repository.next_message_sequence(
                conversation_id=conversation.conversation_id
            ),
        )
        self._session.add(message)
        await self._session.flush()
        turn = ConversationTurn(
            turn_id=turn_id,
            conversation_id=conversation.conversation_id,
            user_message_id=message.message_id,
            turn_type=request.turn_type,
            idempotency_key=request.idempotency_key,
            request_hash=request_hash,
            status=TurnStatus.ACCEPTED,
        )
        self._session.add(turn)
        await self._session.flush()
        run_id = uuid4()
        run = AgentRun(
            run_id=run_id,
            tenant_id=actor.tenant_id,
            case_id=conversation.case_id,
            conversation_id=conversation.conversation_id,
            turn_id=turn.turn_id,
            attempt_no=1,
            status=AgentRunStatus.QUEUED,
            checkpoint_thread_id=str(run_id),
        )
        self._session.add(run)
        await self._session.flush()
        outbox = OutboxEvent(
            tenant_id=actor.tenant_id,
            event_type="agent.run.requested",
            reference_type="agent_run",
            reference_id=run.run_id,
            routing_key="agent_interactive",
            idempotency_key=f"agent.run.requested:{run.run_id}",
        )
        self._session.add(outbox)
        await self._session.flush()
        conversation.active_turn_id = turn.turn_id
        return AcceptedTurn(turn, run, message, outbox, was_duplicate=False)

    # 1. 输入：调用方传入的 self、actor、request、request_hash。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ConversationService 所属的业务约束。
    # 3. 输出：返回签名约定的 AcceptedTurn；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _accept_reference_turn_in_transaction(
        self,
        *,
        actor: AuthorizedActor,
        request: ReferenceTurnRequest,
        request_hash: str,
    ) -> AcceptedTurn:
        """Stage a safe reference Turn in an existing domain transaction.

        Manual Draft content is intentionally unavailable here.  The message is an encrypted
        reference envelope solely because the durable Turn schema requires a user-action message.
        """
        conversation = await self._repository.lock_conversation_for_tenant(
            conversation_id=request.conversation_id, tenant_id=actor.tenant_id
        )
        if conversation is None:
            raise ConversationNotFoundError("Conversation is not available in this tenant")
        await self._authorization.require(
            actor,
            Permission.CASE_RUN,
            ResourceRef(ResourceType.CASE, conversation.case_id),
        )
        existing = await self._repository.find_turn_by_idempotency_key(
            conversation_id=conversation.conversation_id,
            idempotency_key=request.idempotency_key,
        )
        if existing is not None:
            if existing.request_hash != request_hash:
                raise IdempotencyConflictError("Idempotency key was reused for different input")
            return await self._repository.load_accepted_turn(turn=existing)
        if conversation.status != ConversationStatus.ACTIVE:
            raise ConversationBusyError("Conversation does not accept new turns")
        if await self._repository.find_active_turn(conversation_id=conversation.conversation_id):
            raise ConversationBusyError("Another turn is active for this conversation")
        await self._capability_service.require_interactive_snapshot(tenant_id=actor.tenant_id)
        await CaseRunPreconditionService(self._session).require_satisfied(
            tenant_id=actor.tenant_id, case_id=conversation.case_id
        )
        if self._message_protector is None:
            raise MessageProtectionUnavailableError("Message content protection is not configured")
        protected = self._message_protector.protect(
            tenant_id=actor.tenant_id, plaintext=request.protected_reference()
        )
        if not protected.ciphertext or not protected.key_ref:
            raise MessageProtectionUnavailableError("Message content protection returned an invalid result")
        turn_id = uuid4()
        message = ConversationMessage.from_protected_content(
            conversation_id=conversation.conversation_id,
            turn_id=turn_id,
            role=MessageRole.USER,
            content_ciphertext=protected.ciphertext,
            content_key_ref=protected.key_ref,
            content_hash=request.request_hash(),
            message_type="manual_draft_validation_reference",
            created_by=actor.user_id,
            sequence_no=await self._repository.next_message_sequence(
                conversation_id=conversation.conversation_id
            ),
        )
        self._session.add(message)
        await self._session.flush()
        turn = ConversationTurn(
            turn_id=turn_id,
            conversation_id=conversation.conversation_id,
            user_message_id=message.message_id,
            turn_type=request.turn_type,
            idempotency_key=request.idempotency_key,
            request_hash=request_hash,
            status=TurnStatus.ACCEPTED,
        )
        self._session.add(turn)
        await self._session.flush()
        run_id = uuid4()
        run = AgentRun(
            run_id=run_id,
            tenant_id=actor.tenant_id,
            case_id=conversation.case_id,
            conversation_id=conversation.conversation_id,
            turn_id=turn.turn_id,
            attempt_no=1,
            status=AgentRunStatus.QUEUED,
            checkpoint_thread_id=str(run_id),
        )
        self._session.add(run)
        await self._session.flush()
        outbox = OutboxEvent(
            tenant_id=actor.tenant_id,
            event_type="agent.run.requested",
            reference_type="agent_run",
            reference_id=run.run_id,
            routing_key="agent_interactive",
            idempotency_key=f"agent.run.requested:{run.run_id}",
        )
        self._session.add(outbox)
        await RunEventService(RunEventRepository(self._session)).append(
            run=run,
            event_key=f"run:{run.run_id}:queued",
            event=RunEventInput(event_type=RunEventType.RUN_QUEUED, payload={"attempt_no": 1}),
        )
        conversation.active_turn_id = turn.turn_id
        await self._session.flush()
        return AcceptedTurn(turn, run, message, outbox, was_duplicate=False)
