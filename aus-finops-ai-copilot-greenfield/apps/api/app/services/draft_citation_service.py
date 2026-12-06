"""Materialize immutable, Evidence-bound Draft Citations and validate coverage."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.domain.drafts.canonicalization import (
    CanonicalDraftSection,
    canonical_section_hash,
)
from apps.api.app.models.draft import DraftSection
from apps.api.app.models.evidence import DraftCitation, EvidenceItem
from apps.api.app.repositories.draft_citation_repository import DraftCitationRepository
from apps.api.app.security.types import ActorType, AuthorizedActor
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.run_operation_service import DomainResultRef, RunOperationService
from packages.schemas.agent_output_types import DraftAgentProposal, DraftCitationIntent
from packages.schemas.agent_types import AgentName, AgentNodeId, TrustedRunContext
from packages.schemas.drafts import CitationRole, CitationValidationResult, DraftCitationSetRef
from packages.schemas.evidence_types import EvidenceClaimType


class DraftCitationScopeError(LookupError):
    """A Citation request did not resolve inside the trusted Draft Run scope."""


class DraftCitationValidationError(ValueError):
    """An untrusted Citation intent cannot be materialized safely."""


class CitationSentenceClass(StrEnum):
    REQUIRED = "citation_required"
    ALLOWED_NON_CLAIM = "allowed_non_claim"


class CitationClaimClassifier:
    """Versioned deterministic classifier supplied by approved configuration."""

    version: str

    # 1. 输入：调用方传入的 self、sentence。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 CitationClaimClassifier 所属的业务约束。
    # 3. 输出：返回签名约定的 CitationSentenceClass；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def classify(self, *, sentence: str) -> CitationSentenceClass:
        raise NotImplementedError


class FailClosedCitationClaimClassifier(CitationClaimClassifier):
    """Fallback classifier: unknown prose always requires a Citation."""

    version = "fail_closed_v1"

    # 1. 输入：调用方传入的 self、sentence。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 FailClosedCitationClaimClassifier 所属的业务约束。
    # 3. 输出：返回签名约定的 CitationSentenceClass；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def classify(self, *, sentence: str) -> CitationSentenceClass:
        del sentence
        return CitationSentenceClass.REQUIRED


@dataclass(frozen=True, slots=True)
class _ClaimSpan:
    section_id: UUID
    start: int
    end: int
    text: str


class DraftCitationService:
    """Keep Citation scope, role, exact span, and replay controls deterministic."""

    # 1. 输入：调用方传入的 self、session、classifiers。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(
        self,
        session: AsyncSession,
        *,
        classifiers: Mapping[str, CitationClaimClassifier] | None = None,
    ) -> None:
        self._session = session
        self._repository = DraftCitationRepository(session)
        self._operations = RunOperationService(session)
        self._audit = AuditService(session)
        fallback = FailClosedCitationClaimClassifier()
        configured = dict(classifiers or {})
        configured.setdefault(fallback.version, fallback)
        self._classifiers = configured

    # 1. 输入：调用方传入的 self、trusted_context、draft_version_id、citation_intents、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftCitationSetRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def materialize(
        self,
        *,
        trusted_context: TrustedRunContext,
        draft_version_id: UUID,
        citation_intents: Sequence[DraftCitationIntent],
        operation_id: UUID,
    ) -> DraftCitationSetRef:
        self._validate_context(trusted_context, operation_id)
        intents = tuple(citation_intents)
        self._reject_duplicate_intents(intents)
        created: DraftCitationSetRef | None = None

        # 1. 输入：调用方传入的 无显式参数。
        # 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
        # 3. 输出：返回签名约定的 DomainResultRef；异常场景按调用约定显式失败。
        # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
        async def operation() -> DomainResultRef:
            nonlocal created
            created = await self._materialize_in_transaction(
                context=trusted_context,
                draft_version_id=draft_version_id,
                citation_intents=intents,
                operation_id=operation_id,
            )
            return DomainResultRef(
                result_type="draft_citation_set",
                result_id=created.citation_set_id,
                result_version=1,
            )

        reference = await self._operations.execute_once(
            tenant_id=trusted_context.tenant_id,
            run_id=trusted_context.run_id,
            node_id=AgentNodeId.DRAFT.value,
            operation_key=f"draft_citations:{draft_version_id}:{operation_id}",
            operation=operation,
        )
        if created is not None:
            return created
        if reference.result_id != _citation_set_id(draft_version_id, operation_id):
            raise DraftCitationScopeError("replayed Citation operation returned the wrong result")
        citations = await self._repository.citations_for_operation(
            tenant_id=trusted_context.tenant_id,
            draft_version_id=draft_version_id,
            operation_id=operation_id,
        )
        return _citation_set_ref(
            draft_version_id=draft_version_id,
            operation_id=operation_id,
            citations=citations,
        )

    # 1. 输入：调用方传入的 self、trusted_context、draft_version_id、proposal、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftCitationSetRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def materialize_for_agent_draft(
        self,
        *,
        trusted_context: TrustedRunContext,
        draft_version_id: UUID,
        proposal: DraftAgentProposal,
        operation_id: UUID,
    ) -> DraftCitationSetRef:
        """Materialize generated citations and verified exact copies for preserved sections.

        A repaired Draft is a new immutable version.  Its copied sections therefore need new
        Citation rows bound to the new version, rather than silently relying on parent rows.
        """
        self._validate_context(trusted_context, operation_id)
        async with self._session.begin():
            intents = await self._candidate_intents(
                context=trusted_context,
                draft_version_id=draft_version_id,
                proposal=proposal,
            )
        return await self.materialize(
            trusted_context=trusted_context,
            draft_version_id=draft_version_id,
            citation_intents=intents,
            operation_id=operation_id,
        )

    # 1. 输入：调用方传入的 self、draft_version_id、ruleset_version。
    # 2. 逻辑：验证输入和业务约束，并遵守 DraftCitationService 所属的业务约束。
    # 3. 输出：返回签名约定的 CitationValidationResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def validate_complete(
        self,
        *,
        draft_version_id: UUID,
        ruleset_version: str,
    ) -> CitationValidationResult:
        draft = await self._repository.draft_by_id(draft_version_id=draft_version_id)
        if draft is None:
            raise DraftCitationScopeError("Draft is unavailable")
        sections = await self._repository.sections(
            tenant_id=draft.tenant_id, draft_version_id=draft_version_id
        )
        citations = await self._repository.citations_for_draft(
            tenant_id=draft.tenant_id, draft_version_id=draft_version_id
        )
        classifier = self._classifiers.get(ruleset_version)
        if classifier is None:
            classifier = FailClosedCitationClaimClassifier()
        finding_codes: set[str] = set()
        required_count = 0
        cited_count = 0
        citations_by_section: dict[UUID, list[DraftCitation]] = {}
        for citation in citations:
            section_id = citation.section_id
            if not _has_complete_span(citation) or section_id is None:
                finding_codes.add("legacy_citation_not_valid_for_draft")
                continue
            citations_by_section.setdefault(section_id, []).append(citation)
        evidence = await self._repository.active_evidence(
            tenant_id=draft.tenant_id,
            case_id=draft.case_id,
            evidence_ids=frozenset(citation.evidence_id for citation in citations),
        )
        active_by_id = {item.evidence_id: item for item in evidence}
        for section in sections:
            if canonical_section_hash(
                CanonicalDraftSection(
                    section_key=section.section_key,
                    ordinal=section.ordinal,
                    heading_key=section.heading_key,
                    text=section.canonical_text,
                )
            ) != section.text_hash:
                finding_codes.add("draft_section_hash_mismatch")
            for sentence_start, sentence_end, sentence in _sentences(section.canonical_text):
                classification = classifier.classify(sentence=sentence)
                if classification is not CitationSentenceClass.ALLOWED_NON_CLAIM:
                    required_count += 1
                    supported = [
                        citation
                        for citation in citations_by_section.get(section.section_id, ())
                        if _citation_overlaps(
                            citation,
                            sentence_start=sentence_start,
                            sentence_end=sentence_end,
                        )
                    ]
                    if not supported:
                        finding_codes.add("missing_required_citation")
                        continue
                    valid_support = [
                        citation
                        for citation in supported
                        if _citation_matches_active_evidence(citation, active_by_id)
                    ]
                    if not valid_support:
                        finding_codes.add("stale_or_inactive_citation_evidence")
                        continue
                    cited_count += 1
        for citation in citations:
            if citation.section_id is None or citation.claim_start_offset is None or citation.claim_end_offset is None:
                finding_codes.add("legacy_citation_not_valid_for_draft")
                continue
            referenced_section = next(
                (item for item in sections if item.section_id == citation.section_id), None
            )
            if referenced_section is None or not _valid_span(
                referenced_section.canonical_text, citation
            ):
                finding_codes.add("invalid_citation_span")
        return CitationValidationResult(
            complete=not finding_codes,
            citation_set_hash=_citation_set_hash(citations),
            required_claim_count=required_count,
            cited_claim_count=cited_count,
            finding_codes=tuple(sorted(finding_codes)),
        )

    # 1. 输入：调用方传入的 self、context、draft_version_id、citation_intents、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftCitationSetRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _materialize_in_transaction(
        self,
        *,
        context: TrustedRunContext,
        draft_version_id: UUID,
        citation_intents: tuple[DraftCitationIntent, ...],
        operation_id: UUID,
    ) -> DraftCitationSetRef:
        draft = await self._repository.draft_for_trusted_run(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            conversation_id=context.conversation_id,
            turn_id=context.turn_id,
            run_id=context.run_id,
            draft_version_id=draft_version_id,
        )
        if draft is None:
            raise DraftCitationScopeError("Draft is outside the trusted Run scope")
        sections = await self._repository.sections(
            tenant_id=context.tenant_id, draft_version_id=draft_version_id
        )
        self._validate_sections(sections)
        evidence_ids = frozenset(
            evidence_id
            for intent in citation_intents
            for evidence_id in (*intent.evidence_ids, *intent.policy_evidence_ids)
        )
        evidence = await self._repository.active_evidence(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            evidence_ids=evidence_ids,
        )
        evidence_by_id = {item.evidence_id: item for item in evidence}
        if set(evidence_by_id) != evidence_ids:
            raise DraftCitationValidationError("Citation Evidence is not active in the trusted Case")
        citations: list[DraftCitation] = []
        for intent in citation_intents:
            span = _resolve_exact_span(sections=sections, claim_text=intent.claim_text)
            citations.extend(
                self._citation_rows(
                    context=context,
                    draft_version_id=draft_version_id,
                    span=span,
                    evidence_ids=intent.evidence_ids,
                    role=CitationRole.FACT,
                    evidence_by_id=evidence_by_id,
                    operation_id=operation_id,
                )
            )
            citations.extend(
                self._citation_rows(
                    context=context,
                    draft_version_id=draft_version_id,
                    span=span,
                    evidence_ids=intent.policy_evidence_ids,
                    role=CitationRole.POLICY,
                    evidence_by_id=evidence_by_id,
                    operation_id=operation_id,
                )
            )
        persisted = tuple(citations)
        self._repository.add_all(persisted)
        await self._session.flush()
        reference = _citation_set_ref(
            draft_version_id=draft_version_id,
            operation_id=operation_id,
            citations=persisted,
        )
        await self._audit.record(
            AuditEvent(
                tenant_id=context.tenant_id,
                actor=_draft_actor(context),
                action="draft.citations_materialized",
                object_type="draft_citation_set",
                object_id=str(reference.citation_set_id),
                data_classification="case_metadata",
                before_summary=None,
                after_summary={"citation_count": len(persisted)},
                metadata={
                    "run_id": str(context.run_id),
                    "operation_id": str(operation_id),
                    "draft_version_id": str(draft_version_id),
                    "citation_set_hash": reference.set_hash,
                },
            )
        )
        return reference

    # 1. 输入：调用方传入的 self、context、draft_version_id、proposal。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftCitationIntent, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _candidate_intents(
        self,
        *,
        context: TrustedRunContext,
        draft_version_id: UUID,
        proposal: DraftAgentProposal,
    ) -> tuple[DraftCitationIntent, ...]:
        draft = await self._repository.draft_for_trusted_run(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            conversation_id=context.conversation_id,
            turn_id=context.turn_id,
            run_id=context.run_id,
            draft_version_id=draft_version_id,
        )
        if draft is None:
            raise DraftCitationScopeError("Draft is outside the trusted Run scope")
        generated = tuple(
            intent for section in proposal.generated_sections for intent in section.citation_intents
        )
        if draft.parent_version_id is None:
            return generated
        parent = await self._repository.draft_for_scope(
            tenant_id=context.tenant_id,
            case_id=context.case_id,
            draft_version_id=draft.parent_version_id,
        )
        if parent is None:
            raise DraftCitationScopeError("Draft parent is outside the trusted Case scope")
        child_sections = {
            section.section_key: section
            for section in await self._repository.sections(
                tenant_id=context.tenant_id, draft_version_id=draft_version_id
            )
        }
        parent_sections = {
            section.section_key: section
            for section in await self._repository.sections(
                tenant_id=context.tenant_id, draft_version_id=parent.draft_version_id
            )
        }
        preserved = set(proposal.preserved_section_ids)
        for key in preserved:
            parent_section = parent_sections.get(key)
            child_section = child_sections.get(key)
            if parent_section is None or child_section is None:
                raise DraftCitationValidationError("preserved Draft section is unavailable")
            if parent_section.canonical_text != child_section.canonical_text:
                raise DraftCitationValidationError("preserved Draft section was modified")
        carried = _carried_intents(
            citations=await self._repository.citations_for_draft(
                tenant_id=context.tenant_id, draft_version_id=parent.draft_version_id
            ),
            parent_sections=parent_sections,
            preserved_section_keys=preserved,
        )
        return (*generated, *carried)

    # 1. 输入：调用方传入的 context、operation_id。
    # 2. 逻辑：验证输入和业务约束，并遵守 DraftCitationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_context(context: TrustedRunContext, operation_id: UUID) -> None:
        if context.agent is not AgentName.DRAFT or context.node_id is not AgentNodeId.DRAFT:
            raise DraftCitationScopeError("only Draft may materialize Draft Citations")
        if context.operation_id != operation_id:
            raise DraftCitationScopeError("Citation operation ID does not match the trusted Run")

    # 1. 输入：调用方传入的 intents。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _reject_duplicate_intents(intents: tuple[DraftCitationIntent, ...]) -> None:
        identities = {
            (
                intent.claim_text,
                tuple(sorted(intent.evidence_ids)),
                tuple(sorted(intent.policy_evidence_ids)),
            )
            for intent in intents
        }
        if len(identities) != len(intents):
            raise DraftCitationValidationError("duplicate Draft Citation intent")

    # 1. 输入：调用方传入的 sections。
    # 2. 逻辑：验证输入和业务约束，并遵守 DraftCitationService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_sections(sections: tuple[DraftSection, ...]) -> None:
        if not sections:
            raise DraftCitationScopeError("Draft has no canonical sections")
        for section in sections:
            candidate = CanonicalDraftSection(
                section_key=section.section_key,
                ordinal=section.ordinal,
                heading_key=section.heading_key,
                text=section.canonical_text,
            )
            if canonical_section_hash(candidate) != section.text_hash:
                raise DraftCitationValidationError("Draft section hash is stale")

    # 1. 输入：调用方传入的 context、draft_version_id、span、evidence_ids、role、evidence_by_id、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftCitation, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _citation_rows(
        *,
        context: TrustedRunContext,
        draft_version_id: UUID,
        span: _ClaimSpan,
        evidence_ids: tuple[UUID, ...],
        role: CitationRole,
        evidence_by_id: Mapping[UUID, EvidenceItem],
        operation_id: UUID,
    ) -> tuple[DraftCitation, ...]:
        rows: list[DraftCitation] = []
        for evidence_id in evidence_ids:
            evidence = evidence_by_id[evidence_id]
            _validate_evidence_role(evidence=evidence, role=role)
            if not evidence.locator:
                raise DraftCitationValidationError("Citation Evidence has no source locator")
            rows.append(
                DraftCitation(
                    citation_id=uuid4(),
                    tenant_id=context.tenant_id,
                    case_id=context.case_id,
                    draft_version_ref=draft_version_id,
                    draft_version_id=draft_version_id,
                    section_id=span.section_id,
                    claim_hash=_hash(span.text),
                    span_hash=_span_hash(span),
                    claim_start_offset=span.start,
                    claim_end_offset=span.end,
                    evidence_id=evidence.evidence_id,
                    evidence_version=evidence.version,
                    evidence_content_hash=evidence.content_hash,
                    citation_role=role.value,
                    validation_operation_id=operation_id,
                )
            )
        return tuple(rows)


# 1. 输入：调用方传入的 sections、claim_text。
# 2. 逻辑：解析并确定领域结论，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 _ClaimSpan；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _resolve_exact_span(*, sections: tuple[DraftSection, ...], claim_text: str) -> _ClaimSpan:
    matches: list[_ClaimSpan] = []
    for section in sections:
        start = section.canonical_text.find(claim_text)
        while start != -1:
            matches.append(
                _ClaimSpan(
                    section_id=section.section_id,
                    start=start,
                    end=start + len(claim_text),
                    text=claim_text,
                )
            )
            start = section.canonical_text.find(claim_text, start + 1)
    if not matches:
        raise DraftCitationValidationError("Citation claim is outside the canonical Draft")
    if len(matches) != 1:
        raise DraftCitationValidationError("Citation claim is ambiguous; explicit offsets are required")
    return matches[0]


# 1. 输入：调用方传入的 citations、parent_sections、preserved_section_keys。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[DraftCitationIntent, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _carried_intents(
    *,
    citations: Sequence[DraftCitation],
    parent_sections: Mapping[str, DraftSection],
    preserved_section_keys: set[str],
) -> tuple[DraftCitationIntent, ...]:
    """Rebind only valid parent support for byte-for-byte copied sections."""
    sections_by_id = {section.section_id: section for section in parent_sections.values()}
    grouped: dict[str, dict[CitationRole, set[UUID]]] = {}
    for citation in citations:
        section_id = citation.section_id
        if section_id is None:
            raise DraftCitationValidationError("preserved Draft Citation has no parent section")
        section = sections_by_id.get(section_id)
        if section is None or section.section_key not in preserved_section_keys:
            continue
        if not _has_complete_span(citation) or not _valid_span(section.canonical_text, citation):
            raise DraftCitationValidationError("preserved Draft Citation has an invalid parent span")
        start = citation.claim_start_offset
        end = citation.claim_end_offset
        if start is None or end is None:
            raise AssertionError("complete Citation span requires offsets")
        claim_text = section.canonical_text[start:end]
        role = CitationRole(citation.citation_role)
        grouped.setdefault(claim_text, {}).setdefault(role, set()).add(citation.evidence_id)
    return tuple(
        DraftCitationIntent(
            claim_text=claim_text,
            evidence_ids=tuple(sorted(by_role.get(CitationRole.FACT, ()), key=str)),
            policy_evidence_ids=tuple(sorted(by_role.get(CitationRole.POLICY, ()), key=str)),
        )
        for claim_text, by_role in sorted(grouped.items())
    )


# 1. 输入：调用方传入的 evidence、role。
# 2. 逻辑：验证输入和业务约束，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _validate_evidence_role(*, evidence: EvidenceItem, role: CitationRole) -> None:
    is_policy = evidence.claim_type == EvidenceClaimType.POLICY_RULE.value
    if (role is CitationRole.POLICY) != is_policy:
        raise DraftCitationValidationError("Citation Evidence does not match its requested role")


# 1. 输入：调用方传入的 citation、active_by_id。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _citation_matches_active_evidence(
    citation: DraftCitation, active_by_id: Mapping[UUID, EvidenceItem]
) -> bool:
    evidence = active_by_id.get(citation.evidence_id)
    if evidence is None:
        return False
    if citation.evidence_version != evidence.version or citation.evidence_content_hash != evidence.content_hash:
        return False
    try:
        _validate_evidence_role(evidence=evidence, role=CitationRole(citation.citation_role))
    except (DraftCitationValidationError, ValueError):
        return False
    return bool(evidence.locator)


# 1. 输入：调用方传入的 section_text、citation。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _valid_span(section_text: str, citation: DraftCitation) -> bool:
    section_id = citation.section_id
    start = citation.claim_start_offset
    end = citation.claim_end_offset
    if (
        section_id is None
        or start is None
        or end is None
        or start < 0
        or end <= start
        or end > len(section_text)
    ):
        return False
    text = section_text[start:end]
    return _hash(text) == citation.claim_hash and _span_hash(
        _ClaimSpan(section_id=section_id, start=start, end=end, text=text)
    ) == citation.span_hash


# 1. 输入：调用方传入的 citation。
# 2. 逻辑：判断目标状态或关系是否存在，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _has_complete_span(citation: DraftCitation) -> bool:
    return (
        citation.section_id is not None
        and citation.claim_start_offset is not None
        and citation.claim_end_offset is not None
    )


# 1. 输入：调用方传入的 citation、sentence_start、sentence_end。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _citation_overlaps(
    citation: DraftCitation, *, sentence_start: int, sentence_end: int
) -> bool:
    start = citation.claim_start_offset
    end = citation.claim_end_offset
    return start is not None and end is not None and start < sentence_end and end > sentence_start


# 1. 输入：调用方传入的 text。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[tuple[int, int, str], ...]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _sentences(text: str) -> tuple[tuple[int, int, str], ...]:
    result: list[tuple[int, int, str]] = []
    for match in re.finditer(r"[^.!?\n]+(?:[.!?]+|$)", text):
        sentence = match.group().strip()
        if not sentence:
            continue
        start = match.start() + (len(match.group()) - len(match.group().lstrip()))
        result.append((start, start + len(sentence), sentence))
    return tuple(result)


# 1. 输入：调用方传入的 draft_version_id、operation_id。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _citation_set_id(draft_version_id: UUID, operation_id: UUID) -> UUID:
    return uuid5(NAMESPACE_URL, f"draft-citation-set:{draft_version_id}:{operation_id}")


# 1. 输入：调用方传入的 draft_version_id、operation_id、citations。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftCitationSetRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _citation_set_ref(
    *, draft_version_id: UUID, operation_id: UUID, citations: tuple[DraftCitation, ...]
) -> DraftCitationSetRef:
    return DraftCitationSetRef(
        citation_set_id=_citation_set_id(draft_version_id, operation_id),
        draft_version_id=draft_version_id,
        operation_id=operation_id,
        citation_count=len(citations),
        set_hash=_citation_set_hash(citations),
    )


# 1. 输入：调用方传入的 citations。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _citation_set_hash(citations: Sequence[DraftCitation]) -> str:
    payload = "\n".join(
        "|".join(
            (
                str(citation.section_id),
                str(citation.claim_start_offset),
                str(citation.claim_end_offset),
                citation.claim_hash,
                str(citation.evidence_id),
                str(citation.evidence_version),
                str(citation.evidence_content_hash),
                citation.citation_role,
            )
        )
        for citation in sorted(
            citations,
            key=lambda item: (
                str(item.section_id),
                item.claim_start_offset or -1,
                item.claim_end_offset or -1,
                item.citation_role,
                str(item.evidence_id),
            ),
        )
    )
    return _hash(payload)


# 1. 输入：调用方传入的 span。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _span_hash(span: _ClaimSpan) -> str:
    return _hash(f"{span.section_id}:{span.start}:{span.end}:{span.text}")


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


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
