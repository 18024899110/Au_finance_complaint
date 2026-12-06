"""Append immutable human Draft edits and start their full validation Run."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.drafts.canonicalization import (
    CanonicalDraftDocument,
    CanonicalDraftSection,
    DraftCanonicalizationError,
    canonical_section_hash,
    canonicalize_draft,
)
from apps.api.app.domain.drafts.policies import (
    DraftTemplateContract,
    DraftTemplateError,
    DraftTemplateSection,
)
from apps.api.app.models.draft import (
    DraftSection,
    DraftTemplateVersion,
    DraftVersion,
    DraftVersionEvent,
    DraftVersionState,
)
from apps.api.app.repositories.conversation_repository import AcceptedTurn, ConversationRepository
from apps.api.app.repositories.draft_repository import DraftRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.policy import require_human_actor
from apps.api.app.security.types import ActorType, AuthorizedActor, ResourceType
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.conversation_service import (
    ConversationService,
    IdempotencyConflictError,
    ReferenceTurnRequest,
)
from apps.api.app.services.draft_service import DraftScopeError, _version_ref
from packages.schemas.drafts import (
    DraftLifecycleStatus,
    DraftOrigin,
    DraftVersionRef,
    ManualSectionInput,
)


class ManualDraftEditError(ValueError):
    """An edit would violate the immutable Draft editing contract."""


class ManualDraftEditLimitsUnavailableError(RuntimeError):
    """The evaluation-approved text limits have not been provided."""


@dataclass(frozen=True, slots=True)
class ManualDraftEditLimits:
    """A versioned, evaluation-approved limit policy; values are never guessed in code."""

    max_total_characters: int
    max_section_characters: int
    configuration_ref: str

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ManualDraftEditLimits 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __post_init__(self) -> None:
        if (
            self.max_total_characters < 1
            or self.max_section_characters < 1
            or not self.configuration_ref.strip()
        ):
            raise ValueError("manual Draft edit limits require positive values and a configuration ref")


@dataclass(frozen=True, slots=True)
class ManualDraftEditAccepted:
    draft: DraftVersionRef
    accepted_turn: AcceptedTurn


class ManualDraftEditService:
    """Own the human-edit boundary without placing human Draft text in runtime records."""

    # 1. 输入：调用方传入的 self、session、conversation_service、limits。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ManualDraftEditService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self,
        session: AsyncSession,
        *,
        conversation_service: ConversationService,
        limits: ManualDraftEditLimits | None,
    ) -> None:
        self._session = session
        self._drafts = DraftRepository(session)
        self._conversations = ConversationRepository(session)
        self._authorization = AuthorizationService(SecurityRepository(session))
        self._audit = AuditService(session)
        self._conversation_service = conversation_service
        self._limits = limits

    # 1. 输入：调用方传入的 self、actor、base_draft_version_id、sections、base_content_hash、client_request_id。
    # 2. 逻辑：持久化受控的领域数据，并遵守 ManualDraftEditService 所属的业务约束。
    # 3. 输出：返回签名约定的 ManualDraftEditAccepted；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def save_and_start_validation(
        self,
        *,
        actor: AuthorizedActor,
        base_draft_version_id: UUID,
        sections: Sequence[ManualSectionInput],
        base_content_hash: str,
        client_request_id: UUID,
    ) -> ManualDraftEditAccepted:
        if self._limits is None:
            raise ManualDraftEditLimitsUnavailableError("manual Draft edit limits are not configured")
        _require_sha256(base_content_hash, "base_content_hash")
        require_human_actor(actor)
        provided_sections = tuple(sections)
        if not provided_sections:
            raise ManualDraftEditError("an edited Draft must include every template section")
        async with self._session.begin():
            return await self._save_in_transaction(
                actor=actor,
                base_draft_version_id=base_draft_version_id,
                sections=provided_sections,
                base_content_hash=base_content_hash,
                client_request_id=client_request_id,
            )

    # 1. 输入：调用方传入的 self、actor、base_draft_version_id、sections、base_content_hash、client_request_id。
    # 2. 逻辑：持久化受控的领域数据，并遵守 ManualDraftEditService 所属的业务约束。
    # 3. 输出：返回签名约定的 ManualDraftEditAccepted；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _save_in_transaction(
        self,
        *,
        actor: AuthorizedActor,
        base_draft_version_id: UUID,
        sections: tuple[ManualSectionInput, ...],
        base_content_hash: str,
        client_request_id: UUID,
    ) -> ManualDraftEditAccepted:
        limits = self._limits
        if limits is None:
            raise ManualDraftEditLimitsUnavailableError("manual Draft edit limits are not configured")
        base = await self._drafts.draft_for_tenant(
            tenant_id=actor.tenant_id, draft_version_id=base_draft_version_id
        )
        if base is None:
            raise DraftScopeError("Draft is unavailable in this tenant")
        await self._authorization.require(
            actor,
            Permission.DRAFT_EDIT,
            ResourceRef(ResourceType.CASE, base.case_id),
        )
        case = await self._drafts.lock_case(tenant_id=actor.tenant_id, case_id=base.case_id)
        if case is None:
            raise DraftScopeError("Draft Case is unavailable in this tenant")
        base = await self._drafts.draft_for_scope(
            tenant_id=actor.tenant_id,
            case_id=case.case_id,
            draft_version_id=base_draft_version_id,
        )
        if base is None:
            raise DraftScopeError("Draft is unavailable in this Case")
        if base.content_hash != base_content_hash:
            raise ManualDraftEditError("base Draft content hash is stale")
        template = await self._drafts.template_by_id(template_version_id=base.template_version_id)
        if template is None:
            raise DraftScopeError("base Draft template history is unavailable")
        document = _edited_document(template=template, sections=sections)
        _validate_limits(document.sections, document.canonical_content, limits)
        if document.content_hash == base.content_hash:
            raise ManualDraftEditError("manual Draft edit does not change canonical content")

        prior = await self._drafts.draft_for_creation_operation(
            tenant_id=actor.tenant_id, creation_operation_id=client_request_id
        )
        if prior is not None:
            return await self._replay(
                version=prior,
                base_draft_version_id=base_draft_version_id,
                content_hash=document.content_hash,
                client_request_id=client_request_id,
            )

        latest_version_no = await self._drafts.next_version_number(
            tenant_id=actor.tenant_id, case_id=case.case_id
        ) - 1
        if base.version_no != latest_version_no:
            raise ManualDraftEditError("base Draft is no longer the latest Case version")
        base_sections = await self._drafts.sections_for_draft(
            tenant_id=actor.tenant_id, draft_version_id=base.draft_version_id
        )
        _validate_base_sections(template=template, sections=base_sections)
        draft_version_id = uuid4()
        turn_request = ReferenceTurnRequest(
            conversation_id=base.conversation_id,
            turn_type="manual_draft_validation",
            reference_type="draft_version",
            reference_id=draft_version_id,
            reference_hash=document.content_hash,
            idempotency_key=str(client_request_id),
        )
        accepted_turn = await self._conversation_service._accept_reference_turn_in_transaction(
            actor=actor,
            request=turn_request,
            request_hash=turn_request.request_hash(),
        )
        version = DraftVersion(
            draft_version_id=draft_version_id,
            tenant_id=actor.tenant_id,
            case_id=case.case_id,
            conversation_id=base.conversation_id,
            turn_id=accepted_turn.turn.turn_id,
            run_id=accepted_turn.run.run_id,
            parent_version_id=base.draft_version_id,
            version_no=latest_version_no + 1,
            origin=DraftOrigin.HUMAN_EDITED.value,
            template_version_id=template.template_version_id,
            canonical_content=document.canonical_content,
            content_hash=document.content_hash,
            basis_snapshot_id=base.basis_snapshot_id,
            basis_snapshot_hash=base.basis_snapshot_hash,
            created_by_type=ActorType.HUMAN.value,
            created_by_id=actor.user_id,
            human_content_author_id=actor.user_id,
            creation_operation_id=client_request_id,
        )
        base_by_key = {section.section_key: section for section in base_sections}
        persisted_sections = tuple(
            DraftSection(
                section_id=uuid4(),
                tenant_id=actor.tenant_id,
                draft_version_id=version.draft_version_id,
                section_key=section.section_key,
                ordinal=section.ordinal,
                heading_key=section.heading_key,
                canonical_text=section.text,
                text_hash=canonical_section_hash(section),
                build_mode="human_edited",
                source_parent_section_id=base_by_key[section.section_key].section_id,
            )
            for section in document.sections
        )
        state = DraftVersionState(
            draft_version_id=version.draft_version_id,
            tenant_id=actor.tenant_id,
            lifecycle_status=DraftLifecycleStatus.GENERATED.value,
            state_version=1,
        )
        event = DraftVersionEvent(
            event_id=uuid4(),
            tenant_id=actor.tenant_id,
            draft_version_id=version.draft_version_id,
            from_status=None,
            to_status=DraftLifecycleStatus.GENERATED.value,
            reason_code="human_edited",
            actor_type=ActorType.HUMAN.value,
            actor_id=actor.user_id,
            operation_id=client_request_id,
            safe_metadata={
                "base_draft_version_id": str(base.draft_version_id),
                "base_content_hash": base.content_hash,
                "content_hash": document.content_hash,
                "limits_configuration_ref": limits.configuration_ref,
            },
        )
        self._drafts.add_version(version)
        await self._session.flush()
        self._drafts.add_version_dependents(persisted_sections, state, event)
        await self._audit.record(
            AuditEvent(
                tenant_id=actor.tenant_id,
                actor=actor,
                action="draft.human_edit_saved",
                object_type="draft_version",
                object_id=str(version.draft_version_id),
                data_classification="case_metadata",
                before_summary={"content_hash": base.content_hash},
                after_summary={"content_hash": document.content_hash, "version_no": version.version_no},
                metadata={
                    "parent_version_id": str(base.draft_version_id),
                    "validation_run_id": str(accepted_turn.run.run_id),
                    "limits_configuration_ref": limits.configuration_ref,
                },
                request_id=actor.correlation_id,
            )
        )
        await self._session.flush()
        return ManualDraftEditAccepted(
            draft=_version_ref(version, state), accepted_turn=accepted_turn
        )

    # 1. 输入：调用方传入的 self、version、base_draft_version_id、content_hash、client_request_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ManualDraftEditService 所属的业务约束。
    # 3. 输出：返回签名约定的 ManualDraftEditAccepted；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _replay(
        self,
        *,
        version: DraftVersion,
        base_draft_version_id: UUID,
        content_hash: str,
        client_request_id: UUID,
    ) -> ManualDraftEditAccepted:
        if (
            version.origin != DraftOrigin.HUMAN_EDITED.value
            or version.parent_version_id != base_draft_version_id
            or version.content_hash != content_hash
            or version.turn_id is None
        ):
            raise IdempotencyConflictError("client request ID was reused for different manual Draft input")
        turn = await self._conversations.find_turn_by_idempotency_key(
            conversation_id=version.conversation_id, idempotency_key=str(client_request_id)
        )
        state = await self._drafts.state_for_draft(
            tenant_id=version.tenant_id, draft_version_id=version.draft_version_id
        )
        if turn is None or turn.turn_id != version.turn_id or state is None:
            raise DraftScopeError("manual Draft idempotency history is incomplete")
        return ManualDraftEditAccepted(
            draft=_version_ref(version, state),
            accepted_turn=await self._conversations.load_accepted_turn(turn=turn),
        )


# 1. 输入：调用方传入的 template、sections。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 CanonicalDraftDocument；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _edited_document(
    *, template: DraftTemplateVersion, sections: tuple[ManualSectionInput, ...]
) -> CanonicalDraftDocument:
    contract = _template_contract(template)
    provided = {section.section_key: section for section in sections}
    if len(provided) != len(sections):
        raise ManualDraftEditError("manual Draft section keys must be unique")
    try:
        canonical_sections = tuple(
            CanonicalDraftSection(
                section_key=specification.key,
                ordinal=specification.ordinal,
                heading_key=provided[specification.key].heading_key,
                text=provided[specification.key].text,
            )
            for specification in contract.sections
        )
    except KeyError as error:
        raise ManualDraftEditError("manual Draft must include every template section") from error
    if set(provided) != {section.key for section in contract.sections}:
        raise ManualDraftEditError("manual Draft cannot add or remove template sections")
    try:
        document = canonicalize_draft(
            template_key=contract.template_key,
            template_version=contract.version,
            sections=canonical_sections,
        )
        contract.validate_sections(document.sections)
    except (DraftCanonicalizationError, DraftTemplateError) as error:
        raise ManualDraftEditError(str(error)) from error
    return document


# 1. 输入：调用方传入的 template。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftTemplateContract；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _template_contract(template: DraftTemplateVersion) -> DraftTemplateContract:
    raw_sections = template.section_contract.get("sections")
    if not isinstance(raw_sections, list):
        raise DraftScopeError("base Draft template history is invalid")
    try:
        sections = tuple(
            DraftTemplateSection(
                key=str(raw["key"]),
                ordinal=int(raw["ordinal"]),
                heading_key=str(raw["heading_key"]),
                required=raw["required"],
            )
            for raw in raw_sections
            if isinstance(raw, dict) and isinstance(raw.get("required"), bool)
        )
        if len(sections) != len(raw_sections):
            raise ValueError
        return DraftTemplateContract(
            template_key=template.template_key,
            version=template.version_no,
            rendering_config_ref=template.rendering_config_ref,
            sections=sections,
        )
    except (KeyError, TypeError, ValueError, DraftTemplateError) as error:
        raise DraftScopeError("base Draft template history is invalid") from error


# 1. 输入：调用方传入的 template、sections。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _validate_base_sections(*, template: DraftTemplateVersion, sections: tuple[DraftSection, ...]) -> None:
    contract = _template_contract(template)
    try:
        contract.validate_sections(
            tuple(
                CanonicalDraftSection(
                    section_key=section.section_key,
                    ordinal=section.ordinal,
                    heading_key=section.heading_key,
                    text=section.canonical_text,
                )
                for section in sections
            )
        )
    except DraftTemplateError as error:
        raise DraftScopeError("base Draft section history is invalid") from error


# 1. 输入：调用方传入的 sections、canonical_content、limits。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _validate_limits(
    sections: tuple[CanonicalDraftSection, ...], canonical_content: str, limits: ManualDraftEditLimits
) -> None:
    if any(len(section.text) > limits.max_section_characters for section in sections):
        raise ManualDraftEditError("manual Draft section exceeds the configured content limit")
    if len(canonical_content) > limits.max_total_characters:
        raise ManualDraftEditError("manual Draft exceeds the configured content limit")


# 1. 输入：调用方传入的 value、field_name。
# 2. 逻辑：拒绝不满足约束的请求，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _require_sha256(value: str, field_name: str) -> None:
    if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
        raise ManualDraftEditError(f"{field_name} must be a SHA-256 hash")
