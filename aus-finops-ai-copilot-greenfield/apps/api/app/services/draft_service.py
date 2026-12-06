"""Create and read immutable, Evidence-grounded Draft versions."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from typing import Protocol
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.drafts.canonicalization import (
    CanonicalDraftSection,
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
from apps.api.app.repositories.draft_repository import DraftRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import ActorType, AuthorizedActor, ResourceType
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.draft_basis_service import (
    CapturedDraftBasis,
    DraftBasisService,
    DraftBasisValidationError,
)
from apps.api.app.services.draft_invalidation_service import DraftInvalidationService
from apps.api.app.services.run_operation_service import DomainResultRef, RunOperationService
from packages.schemas.agent_output_types import (
    DraftAgentProposal,
    DraftCitationIntent,
    DraftSectionProposal,
)
from packages.schemas.agent_types import AgentName, AgentNodeId, TrustedRunContext
from packages.schemas.drafts import (
    DraftBasisSnapshotRef,
    DraftContentCapabilities,
    DraftLifecycleStatus,
    DraftOrigin,
    DraftSectionView,
    DraftVersionRef,
    DraftView,
)


class DraftScopeError(LookupError):
    """A Draft request escapes its trusted Run, tenant, or Case scope."""


class DraftValidationError(ValueError):
    """An untrusted Draft proposal cannot become an immutable Draft version."""


class DraftTemplateUnavailableError(DraftValidationError):
    """There is no single active, immutable Draft template to use."""


class PolicyApplicabilitySignatureProvider(Protocol):
    """Plan 04's trusted Policy selection boundary, deliberately separate from Agent output."""

    # 1. 输入：调用方传入的 self、context、policy_evidence_ids。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 PolicyApplicabilitySignatureProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 str | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def signature_for(
        self, *, context: TrustedRunContext, policy_evidence_ids: tuple[UUID, ...]
    ) -> str | None: ...


class UnavailablePolicyApplicabilitySignatureProvider:
    """Fail closed until a persisted Plan 04 Policy selection is available."""

    # 1. 输入：调用方传入的 self、context、policy_evidence_ids。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 UnavailablePolicyApplicabilitySignatureProvider 所属的业务约束。
    # 3. 输出：返回签名约定的 str | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def signature_for(
        self, *, context: TrustedRunContext, policy_evidence_ids: tuple[UUID, ...]
    ) -> str | None:
        del context, policy_evidence_ids
        return None


class DraftService:
    """Own Draft creation and controlled reads; repository methods never update history."""

    # 1. 输入：调用方传入的 self、session、policy_signature_provider。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self,
        session: AsyncSession,
        *,
        policy_signature_provider: PolicyApplicabilitySignatureProvider | None = None,
    ) -> None:
        self._session = session
        self._repository = DraftRepository(session)
        self._basis = DraftBasisService(session)
        self._operations = RunOperationService(session)
        self._audit = AuditService(session)
        self._policy_signature_provider = (
            policy_signature_provider or UnavailablePolicyApplicabilitySignatureProvider()
        )

    # 1. 输入：调用方传入的 self、trusted_context、proposal、operation_id。
    # 2. 逻辑：创建新的领域记录，并遵守 DraftService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersionRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def create_from_agent(
        self,
        *,
        trusted_context: TrustedRunContext,
        proposal: DraftAgentProposal,
        operation_id: UUID,
    ) -> DraftVersionRef:
        self._validate_context(trusted_context, operation_id)
        self._validate_proposal_shape(proposal)
        created: DraftVersionRef | None = None

        # 1. 输入：调用方传入的 无显式参数。
        # 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
        # 3. 输出：返回签名约定的 DomainResultRef；异常场景按调用约定显式失败。
        # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
        async def operation() -> DomainResultRef:
            nonlocal created
            created = await self._create_in_transaction(
                trusted_context=trusted_context,
                proposal=proposal,
                operation_id=operation_id,
            )
            return DomainResultRef(
                result_type="draft_version",
                result_id=created.draft_version_id,
                result_version=created.version_no,
            )

        reference = await self._operations.execute_once(
            tenant_id=trusted_context.tenant_id,
            run_id=trusted_context.run_id,
            node_id=AgentNodeId.DRAFT.value,
            operation_key=f"draft_create:{operation_id}",
            operation=operation,
        )
        if created is not None:
            return created
        version = await self._repository.draft_for_scope(
            tenant_id=trusted_context.tenant_id,
            case_id=trusted_context.case_id,
            draft_version_id=reference.result_id,
        )
        state = (
            await self._repository.state_for_draft(
                tenant_id=trusted_context.tenant_id, draft_version_id=reference.result_id
            )
            if version is not None
            else None
        )
        if version is None or state is None:
            raise DraftScopeError("replayed Draft is unavailable in the trusted Case scope")
        return _version_ref(version, state)

    # 1. 输入：调用方传入的 self、actor、draft_version_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 DraftService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftView；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_version(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
    ) -> DraftView:
        version = await self._repository.draft_for_tenant(
            tenant_id=actor.tenant_id, draft_version_id=draft_version_id
        )
        if version is None:
            raise DraftScopeError("Draft is unavailable in this tenant")
        authorization = AuthorizationService(SecurityRepository(self._session))
        await authorization.require(
            actor,
            Permission.DRAFT_READ,
            ResourceRef(resource_type=ResourceType.CASE, resource_id=version.case_id),
        )
        basis = await self._repository.basis_for_scope(
            snapshot_id=version.basis_snapshot_id,
            tenant_id=version.tenant_id,
            case_id=version.case_id,
        )
        state = await self._repository.state_for_draft(
            tenant_id=version.tenant_id, draft_version_id=version.draft_version_id
        )
        if basis is None or state is None:
            raise DraftScopeError("Draft history is incomplete")
        sections = await self._repository.sections_for_draft(
            tenant_id=version.tenant_id, draft_version_id=version.draft_version_id
        )
        return DraftView(
            version=_version_ref(version, state),
            origin=DraftOrigin(version.origin),
            parent_version_id=version.parent_version_id,
            basis=DraftBasisSnapshotRef(
                snapshot_id=basis.snapshot_id,
                snapshot_hash=basis.snapshot_hash,
                case_version=basis.case_version,
                fact_evidence_count=basis.fact_evidence_count,
                policy_evidence_count=basis.policy_evidence_count,
            ),
            sections=tuple(
                DraftSectionView(
                    section_id=section.section_id,
                    section_key=section.section_key,
                    ordinal=section.ordinal,
                    heading_key=section.heading_key,
                    text=section.canonical_text,
                    text_hash=section.text_hash,
                )
                for section in sections
            ),
            capabilities=_capabilities(state.lifecycle_status),
        )

    # 1. 输入：调用方传入的 self、actor、case_id。
    # 2. 逻辑：按范围列出目标记录，并遵守 DraftService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftView, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list_case_versions(
        self, *, actor: AuthorizedActor, case_id: UUID
    ) -> tuple[DraftView, ...]:
        authorization = AuthorizationService(SecurityRepository(self._session))
        await authorization.require(
            actor, Permission.DRAFT_READ, ResourceRef(ResourceType.CASE, case_id)
        )
        versions = await self._repository.drafts_for_case(
            tenant_id=actor.tenant_id, case_id=case_id
        )
        views: list[DraftView] = []
        for version in versions:
            views.append(await self.get_version(actor=actor, draft_version_id=version.draft_version_id))
        return tuple(views)

    # 1. 输入：调用方传入的 self、trusted_context、proposal、operation_id。
    # 2. 逻辑：创建新的领域记录，并遵守 DraftService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersionRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _create_in_transaction(
        self,
        *,
        trusted_context: TrustedRunContext,
        proposal: DraftAgentProposal,
        operation_id: UUID,
    ) -> DraftVersionRef:
        run = await self._repository.lock_run(
            tenant_id=trusted_context.tenant_id,
            case_id=trusted_context.case_id,
            conversation_id=trusted_context.conversation_id,
            turn_id=trusted_context.turn_id,
            run_id=trusted_context.run_id,
        )
        if run is None:
            raise DraftScopeError("Run is unavailable in the trusted Draft scope")
        # This serializes the Case-local sequence before allocating the next immutable version.
        case = await self._repository.lock_case(
            tenant_id=trusted_context.tenant_id, case_id=trusted_context.case_id
        )
        if case is None:
            raise DraftScopeError("Case is unavailable in the trusted Draft scope")
        template = await self._repository.active_template()
        if template is None:
            raise DraftTemplateUnavailableError("exactly one active Draft template is required")
        contract = _template_contract(template)
        parent, parent_sections = await self._load_parent(
            context=trusted_context, base_draft_version_id=proposal.base_draft_version_id
        )
        policy_signature = await self._trusted_policy_signature(
            context=trusted_context, proposal=proposal
        )
        try:
            basis = await self._basis.capture_in_transaction(
                actor=_draft_actor(trusted_context),
                trusted_context=trusted_context,
                fact_evidence_ids=proposal.required_evidence_ids,
                policy_evidence_ids=proposal.required_policy_evidence_ids,
                policy_applicability_signature=policy_signature,
            )
        except DraftBasisValidationError as error:
            raise DraftValidationError(str(error)) from error
        _validate_basis_matches_proposal(basis, proposal)
        sections = _build_sections(
            contract=contract,
            proposal=proposal,
            parent_sections=parent_sections,
        )
        document = canonicalize_draft(
            template_key=contract.template_key,
            template_version=contract.version,
            sections=sections,
        )
        try:
            contract.validate_sections(document.sections)
        except DraftTemplateError as error:
            raise DraftValidationError(str(error)) from error
        _reject_prohibited_commitments(document.canonical_content, proposal.prohibited_commitment_codes)
        version_no = await self._repository.next_version_number(
            tenant_id=trusted_context.tenant_id, case_id=trusted_context.case_id
        )
        version = DraftVersion(
            draft_version_id=uuid4(),
            tenant_id=trusted_context.tenant_id,
            case_id=trusted_context.case_id,
            conversation_id=trusted_context.conversation_id,
            turn_id=trusted_context.turn_id,
            run_id=trusted_context.run_id,
            parent_version_id=parent.draft_version_id if parent is not None else None,
            version_no=version_no,
            origin=(DraftOrigin.REPAIRED if parent is not None else DraftOrigin.AGENT_GENERATED).value,
            template_version_id=template.template_version_id,
            canonical_content=document.canonical_content,
            content_hash=document.content_hash,
            basis_snapshot_id=basis.reference.snapshot_id,
            basis_snapshot_hash=basis.reference.snapshot_hash,
            created_by_type=ActorType.AGENT.value,
            created_by_id=None,
            human_content_author_id=None,
            creation_operation_id=operation_id,
        )
        parent_by_key = {section.section_key: section for section in parent_sections}
        generated_keys = {section.section_key for section in document.sections} & set(
            proposal.affected_section_ids
        )
        persisted_sections = tuple(
            DraftSection(
                section_id=uuid4(),
                tenant_id=trusted_context.tenant_id,
                draft_version_id=version.draft_version_id,
                section_key=section.section_key,
                ordinal=section.ordinal,
                heading_key=section.heading_key,
                canonical_text=section.text,
                text_hash=canonical_section_hash(section),
                build_mode="generated" if section.section_key in generated_keys else "copied",
                source_parent_section_id=(
                    parent_by_key[section.section_key].section_id
                    if section.section_key not in generated_keys and section.section_key in parent_by_key
                    else None
                ),
            )
            for section in document.sections
        )
        state = DraftVersionState(
            draft_version_id=version.draft_version_id,
            tenant_id=trusted_context.tenant_id,
            lifecycle_status=DraftLifecycleStatus.GENERATED.value,
            state_version=1,
        )
        event = DraftVersionEvent(
            event_id=uuid4(),
            tenant_id=trusted_context.tenant_id,
            draft_version_id=version.draft_version_id,
            from_status=None,
            to_status=DraftLifecycleStatus.GENERATED.value,
            reason_code="agent_generated",
            actor_type=ActorType.AGENT.value,
            actor_id=None,
            operation_id=operation_id,
            safe_metadata={
                "basis_snapshot_hash": basis.reference.snapshot_hash,
                "content_hash": document.content_hash,
            },
        )
        self._repository.add_version(version)
        await self._session.flush()
        self._repository.add_version_dependents(persisted_sections, state, event)
        if parent is not None:
            await DraftInvalidationService(self._session).invalidate_for_dependency_change(
                actor=_draft_actor(trusted_context),
                dependency_type="draft_version",
                dependency_id=parent.draft_version_id,
                dependency_version=version.version_no,
                reason_code="child_draft_created",
                operation_id=operation_id,
            )
        await self._audit.record(
            AuditEvent(
                tenant_id=trusted_context.tenant_id,
                actor=_draft_actor(trusted_context),
                action="draft.version_created",
                object_type="draft_version",
                object_id=str(version.draft_version_id),
                data_classification="case_metadata",
                before_summary=None,
                after_summary={"version_no": version_no, "section_count": len(persisted_sections)},
                metadata={
                    "run_id": str(trusted_context.run_id),
                    "operation_id": str(operation_id),
                    "content_hash": document.content_hash,
                    "basis_snapshot_hash": basis.reference.snapshot_hash,
                },
            )
        )
        await self._session.flush()
        return _version_ref(version, state)

    # 1. 输入：调用方传入的 self、context、base_draft_version_id。
    # 2. 逻辑：加载持久化或外部数据，并遵守 DraftService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftVersion | None, tuple[DraftSection, ...]]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _load_parent(
        self, *, context: TrustedRunContext, base_draft_version_id: UUID | None
    ) -> tuple[DraftVersion | None, tuple[DraftSection, ...]]:
        if base_draft_version_id is None:
            return None, ()
        parent = await self._repository.draft_for_scope(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            draft_version_id=base_draft_version_id,
        )
        if parent is None:
            raise DraftScopeError("base Draft is unavailable in the trusted Case scope")
        return parent, await self._repository.sections_for_draft(
            tenant_id=context.tenant_id, draft_version_id=parent.draft_version_id
        )

    # 1. 输入：调用方传入的 context、operation_id。
    # 2. 逻辑：验证输入和业务约束，并遵守 DraftService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_context(context: TrustedRunContext, operation_id: UUID) -> None:
        if context.agent is not AgentName.DRAFT or context.node_id is not AgentNodeId.DRAFT:
            raise DraftScopeError("only Draft may create an agent Draft version")
        if context.operation_id != operation_id:
            raise DraftScopeError("Draft operation ID does not match the trusted Run")

    # 1. 输入：调用方传入的 proposal。
    # 2. 逻辑：验证输入和业务约束，并遵守 DraftService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_proposal_shape(proposal: DraftAgentProposal) -> None:
        generated = tuple(section.section_id for section in proposal.generated_sections)
        if len(set(generated)) != len(generated):
            raise DraftValidationError("generated Draft section IDs must be unique")
        if set(generated) != set(proposal.affected_section_ids):
            raise DraftValidationError("each affected Draft section must be generated exactly once")
        if len(set(proposal.required_evidence_ids)) != len(proposal.required_evidence_ids):
            raise DraftValidationError("required Evidence IDs must be unique")
        if len(set(proposal.required_policy_evidence_ids)) != len(proposal.required_policy_evidence_ids):
            raise DraftValidationError("required policy Evidence IDs must be unique")
        if set(proposal.required_evidence_ids).intersection(proposal.required_policy_evidence_ids):
            raise DraftValidationError("Evidence cannot be both fact and policy support")

    # 1. 输入：调用方传入的 self、context、proposal。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftService 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _trusted_policy_signature(
        self, *, context: TrustedRunContext, proposal: DraftAgentProposal
    ) -> str:
        if not proposal.required_policy_evidence_ids:
            return _no_policy_signature()
        signature = await self._policy_signature_provider.signature_for(
            context=context, policy_evidence_ids=proposal.required_policy_evidence_ids
        )
        if signature is None or not _is_sha256(signature):
            raise DraftValidationError("trusted policy applicability signature is unavailable")
        return signature


# 1. 输入：调用方传入的 template。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftTemplateContract；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _template_contract(template: DraftTemplateVersion) -> DraftTemplateContract:
    raw_sections = template.section_contract.get("sections")
    if not isinstance(raw_sections, list):
        raise DraftTemplateUnavailableError("Draft template section contract is invalid")
    try:
        sections = tuple(_template_section(raw) for raw in raw_sections)
    except (KeyError, TypeError, ValueError) as error:
        raise DraftTemplateUnavailableError("Draft template section contract is invalid") from error
    if len(sections) != len(raw_sections):
        raise DraftTemplateUnavailableError("Draft template section contract is invalid")
    try:
        return DraftTemplateContract(
            template_key=template.template_key,
            version=template.version_no,
            rendering_config_ref=template.rendering_config_ref,
            sections=sections,
        )
    except DraftTemplateError as error:
        raise DraftTemplateUnavailableError(str(error)) from error


# 1. 输入：调用方传入的 contract、proposal、parent_sections。
# 2. 逻辑：组装领域对象或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[CanonicalDraftSection, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _build_sections(
    *,
    contract: DraftTemplateContract,
    proposal: DraftAgentProposal,
    parent_sections: tuple[DraftSection, ...],
) -> tuple[CanonicalDraftSection, ...]:
    expected_keys = {section.key for section in contract.sections}
    affected = set(proposal.affected_section_ids)
    preserved = set(proposal.preserved_section_ids)
    if affected | preserved != expected_keys or affected & preserved:
        raise DraftValidationError("Draft proposal must partition every template section")
    generated = {section.section_id: section for section in proposal.generated_sections}
    if set(generated) != affected:
        raise DraftValidationError("Draft proposal generated sections do not match affected sections")
    parent_by_key = {section.section_key: section for section in parent_sections}
    if parent_sections:
        if set(parent_by_key) != expected_keys:
            raise DraftValidationError("base Draft does not match the active template")
    elif preserved:
        raise DraftValidationError("the first Draft cannot preserve a section")
    sections: list[CanonicalDraftSection] = []
    for specification in contract.sections:
        generated_section = generated.get(specification.key)
        if generated_section is not None:
            sections.append(_generated_section(specification, generated_section))
            continue
        parent = parent_by_key.get(specification.key)
        if parent is None:
            raise DraftValidationError("preserved Draft section is absent from the base Draft")
        sections.append(
            CanonicalDraftSection(
                section_key=parent.section_key,
                ordinal=parent.ordinal,
                heading_key=parent.heading_key,
                text=parent.canonical_text,
            )
        )
    return tuple(sections)


# 1. 输入：调用方传入的 raw。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftTemplateSection；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _template_section(raw: object) -> DraftTemplateSection:
    if not isinstance(raw, dict) or not isinstance(raw.get("required"), bool):
        raise DraftTemplateUnavailableError("Draft template section contract is invalid")
    return DraftTemplateSection(
        key=str(raw["key"]),
        ordinal=int(raw["ordinal"]),
        heading_key=str(raw["heading_key"]),
        required=raw["required"],
    )


# 1. 输入：调用方传入的 specification、proposal。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 CanonicalDraftSection；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _generated_section(
    specification: DraftTemplateSection, proposal: DraftSectionProposal
) -> CanonicalDraftSection:
    return CanonicalDraftSection(
        section_key=proposal.section_id,
        ordinal=specification.ordinal,
        heading_key=specification.heading_key,
        text=proposal.text,
    )


# 1. 输入：调用方传入的 basis、proposal。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _validate_basis_matches_proposal(
    basis: CapturedDraftBasis, proposal: DraftAgentProposal
) -> None:
    if {item.evidence_id for item in basis.fact_evidence} != set(proposal.required_evidence_ids):
        raise DraftValidationError("Draft basis does not contain all required fact Evidence")
    if {item.evidence_id for item in basis.policy_evidence} != set(
        proposal.required_policy_evidence_ids
    ):
        raise DraftValidationError("Draft basis does not contain all required policy Evidence")
    allowed_fact = set(proposal.required_evidence_ids)
    allowed_policy = set(proposal.required_policy_evidence_ids)
    for citation in _citations(proposal.generated_sections):
        if not set(citation.evidence_ids).issubset(allowed_fact):
            raise DraftValidationError("Draft citation names Evidence outside its fact basis")
        if not set(citation.policy_evidence_ids).issubset(allowed_policy):
            raise DraftValidationError("Draft citation names Evidence outside its policy basis")


# 1. 输入：调用方传入的 sections。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 Iterable[DraftCitationIntent]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _citations(sections: Iterable[DraftSectionProposal]) -> Iterable[DraftCitationIntent]:
    for section in sections:
        yield from section.citation_intents


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _no_policy_signature() -> str:
    """The only local signature: an explicit immutable statement that no policy was selected."""
    payload = json.dumps([], ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# 1. 输入：调用方传入的 value。
# 2. 逻辑：判断目标是否满足状态条件，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _is_sha256(value: str | None) -> bool:
    return value is not None and len(value) == 64 and all(char in "0123456789abcdef" for char in value)


# 1. 输入：调用方传入的 content、codes。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _reject_prohibited_commitments(content: str, codes: tuple[str, ...]) -> None:
    words = set(re.findall(r"[a-z0-9]+", content.casefold()))
    for code in codes:
        code_words = tuple(part for part in re.split(r"[^a-z0-9]+", code.casefold()) if part)
        if code_words and all(word in words for word in code_words):
            raise DraftValidationError(f"Draft contains prohibited commitment: {code}")


# 1. 输入：调用方传入的 context。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AuthorizedActor；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _draft_actor(context: TrustedRunContext) -> AuthorizedActor:
    return AuthorizedActor(
        actor_id=uuid5(NAMESPACE_URL, f"agent:draft:{context.tenant_id}"),
        actor_type=ActorType.AGENT,
        user_id=None,
        tenant_id=context.tenant_id,
        membership_id=None,
        roles=frozenset(),
        direct_permissions=frozenset(),
        correlation_id=str(context.operation_id),
    )


# 1. 输入：调用方传入的 version、state。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftVersionRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _version_ref(version: DraftVersion, state: DraftVersionState) -> DraftVersionRef:
    return DraftVersionRef(
        draft_version_id=version.draft_version_id,
        version_no=version.version_no,
        content_hash=version.content_hash,
        state_version=state.state_version,
    )


# 1. 输入：调用方传入的 status。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftContentCapabilities；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _capabilities(status: str) -> DraftContentCapabilities:
    del status
    # The lifecycle projection is not export eligibility. Plan 06 later binds an exact compliant
    # content hash, independent approval, and fresh basis before any controlled content is released.
    return DraftContentCapabilities(
        can_copy=False,
        can_download=False,
        can_export=False,
        denial_reason_codes=("approval_eligibility_not_evaluated",),
    )
