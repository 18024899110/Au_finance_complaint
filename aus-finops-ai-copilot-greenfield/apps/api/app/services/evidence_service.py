"""Authoritative, append-only Evidence Ledger writes."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.attachment import SourcePage
from apps.api.app.models.conversation import AgentRun
from apps.api.app.models.evidence import (
    EvidenceEvent,
    EvidenceItem,
    EvidenceRelation,
    EvidenceSource,
    EvidenceSourceVersion,
)
from apps.api.app.security.types import ActorType, AuthorizedActor
from apps.api.app.services.audit_service import AuditEvent, AuditService
from apps.api.app.services.evidence_policy import EvidencePolicy, EvidencePolicyError
from apps.api.app.services.evidence_proposal_service import EvidenceProposalService
from apps.api.app.services.run_operation_service import DomainResultRef, RunOperationService
from packages.schemas.evidence_types import (
    ProposedEvidenceChangeSet,
    ProposedEvidenceItem,
    ProposedEvidenceRelation,
)


class EvidenceScopeError(LookupError):
    pass


class EvidenceProvenanceError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class TrustedEvidenceRunScope:
    tenant_id: UUID
    case_id: UUID
    run_id: UUID
    node_id: str

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 TrustedEvidenceRunScope 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __post_init__(self) -> None:
        if not self.node_id.strip() or len(self.node_id) > 128:
            raise ValueError("node_id must be between 1 and 128 characters")


@dataclass(frozen=True, slots=True)
class EvidenceApplicationResult:
    evidence_ids: tuple[UUID, ...]


class EvidenceService:
    """Apply Agent proposals only with trusted scope, provenance and operation idempotency."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 EvidenceService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._proposals = EvidenceProposalService()
        self._policy = EvidencePolicy()
        self._operations = RunOperationService(session)
        self._audit = AuditService(session)

    # 1. 输入：调用方传入的 self、actor、scope、changeset。
    # 2. 逻辑：应用既定领域规则，并遵守 EvidenceService 所属的业务约束。
    # 3. 输出：返回签名约定的 EvidenceApplicationResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def apply_agent_proposal(
        self,
        *,
        actor: AuthorizedActor,
        scope: TrustedEvidenceRunScope,
        changeset: ProposedEvidenceChangeSet,
    ) -> EvidenceApplicationResult:
        validated = self._proposals.validate(changeset)
        if actor.actor_type is not ActorType.AGENT or actor.tenant_id != scope.tenant_id:
            raise EvidenceScopeError("Evidence proposal actor is outside the trusted Run scope")
        operation_key = _operation_key(changeset=changeset)
        created_ids: tuple[UUID, ...] = ()

        # 1. 输入：调用方传入的 无显式参数。
        # 2. 逻辑：应用既定领域规则，并遵守 当前模块 所属的业务约束。
        # 3. 输出：返回签名约定的 DomainResultRef；异常场景按调用约定显式失败。
        # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
        async def apply() -> DomainResultRef:
            nonlocal created_ids
            await self._validate_run(scope)
            created_ids = await self._apply_items(
                actor=actor,
                scope=scope,
                changeset=validated.changeset,
            )
            await self._audit.record(
                AuditEvent(
                    tenant_id=scope.tenant_id,
                    actor=actor,
                    action="evidence.agent_proposal_applied",
                    object_type="evidence_proposal",
                    object_id=str(changeset.proposal_id),
                    data_classification="case_metadata",
                    before_summary=None,
                    after_summary={"item_count": len(created_ids)},
                    metadata={"run_id": str(scope.run_id), "node_id": scope.node_id},
                )
            )
            return DomainResultRef(
                result_type="evidence_proposal",
                result_id=created_ids[0],
                result_version=1,
            )

        reference = await self._operations.execute_once(
            tenant_id=scope.tenant_id,
            run_id=scope.run_id,
            node_id=scope.node_id,
            operation_key=operation_key,
            operation=apply,
        )
        return EvidenceApplicationResult(evidence_ids=created_ids or (reference.result_id,))

    # 1. 输入：调用方传入的 self、scope。
    # 2. 逻辑：验证输入和业务约束，并遵守 EvidenceService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _validate_run(self, scope: TrustedEvidenceRunScope) -> None:
        run = await self._session.scalar(
            select(AgentRun).where(
                AgentRun.tenant_id == scope.tenant_id,
                AgentRun.case_id == scope.case_id,
                AgentRun.run_id == scope.run_id,
            )
        )
        if run is None:
            raise EvidenceScopeError("Run is not available for this Case")

    # 1. 输入：调用方传入的 self、actor、scope、changeset。
    # 2. 逻辑：应用既定领域规则，并遵守 EvidenceService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[UUID, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _apply_items(
        self,
        *,
        actor: AuthorizedActor,
        scope: TrustedEvidenceRunScope,
        changeset: ProposedEvidenceChangeSet,
    ) -> tuple[UUID, ...]:
        evidence_ids: list[UUID] = []
        evidence_by_client_ref: dict[str, UUID] = {}
        for proposal in changeset.items:
            source, source_version = await self._load_attachment_source(scope=scope, proposal=proposal)
            try:
                decision = self._policy.decide_for_attachment(
                    source=source,
                    source_version=source_version,
                    proposal=proposal,
                )
            except EvidencePolicyError as error:
                raise EvidenceProvenanceError(str(error)) from error
            await self._validate_locator(scope=scope, proposal=proposal)
            item = EvidenceItem(
                tenant_id=scope.tenant_id,
                case_id=scope.case_id,
                source_id=proposal.source_id,
                source_version_id=proposal.source_version_id,
                statement=proposal.statement,
                claim_type=proposal.claim_type.value,
                verification_status=decision.verification_status.value,
                extraction_quality=decision.extraction_quality.value,
                materiality=proposal.materiality_proposal.value,
                locator=proposal.locator.model_dump(mode="json"),
                valid_from=proposal.valid_from,
                valid_to=proposal.valid_to,
                created_by_type=actor.actor_type.value,
                created_by_id=actor.user_id,
                content_hash=hashlib.sha256(proposal.statement.encode("utf-8")).hexdigest(),
            )
            self._session.add(item)
            await self._session.flush()
            self._session.add(
                EvidenceEvent(
                    tenant_id=scope.tenant_id,
                    case_id=scope.case_id,
                    evidence_id=item.evidence_id,
                    run_id=scope.run_id,
                    proposal_id=changeset.proposal_id,
                    event_type="recorded",
                    reason_code="agent_proposal",
                    created_by_type=actor.actor_type.value,
                    created_by_id=actor.user_id,
                )
            )
            evidence_ids.append(item.evidence_id)
            evidence_by_client_ref[proposal.client_ref] = item.evidence_id
        await self._apply_relations(
            actor=actor,
            scope=scope,
            relations=changeset.relations,
            evidence_by_client_ref=evidence_by_client_ref,
        )
        await self._session.flush()
        return tuple(evidence_ids)

    # 1. 输入：调用方传入的 self、actor、scope、relations、evidence_by_client_ref。
    # 2. 逻辑：应用既定领域规则，并遵守 EvidenceService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _apply_relations(
        self,
        *,
        actor: AuthorizedActor,
        scope: TrustedEvidenceRunScope,
        relations: tuple[ProposedEvidenceRelation, ...],
        evidence_by_client_ref: dict[str, UUID],
    ) -> None:
        for relation in relations:
            from_evidence_id = await self._resolve_relation_endpoint(
                client_ref=relation.from_client_ref,
                evidence_id=relation.from_evidence_id,
                scope=scope,
                evidence_by_client_ref=evidence_by_client_ref,
            )
            to_evidence_id = await self._resolve_relation_endpoint(
                client_ref=relation.to_client_ref,
                evidence_id=relation.to_evidence_id,
                scope=scope,
                evidence_by_client_ref=evidence_by_client_ref,
            )
            if from_evidence_id == to_evidence_id:
                raise EvidenceProvenanceError("Evidence relation cannot target itself")
            self._session.add(
                EvidenceRelation(
                    tenant_id=scope.tenant_id,
                    case_id=scope.case_id,
                    from_evidence_id=from_evidence_id,
                    to_evidence_id=to_evidence_id,
                    relation_type=relation.relation_type.value,
                    reason_code=relation.reason_code,
                    confidence=relation.confidence,
                    created_by_type=actor.actor_type.value,
                    created_by_id=actor.user_id,
                )
            )

    # 1. 输入：调用方传入的 self、client_ref、evidence_id、scope、evidence_by_client_ref。
    # 2. 逻辑：解析并确定领域结论，并遵守 EvidenceService 所属的业务约束。
    # 3. 输出：返回签名约定的 UUID；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _resolve_relation_endpoint(
        self,
        *,
        client_ref: str | None,
        evidence_id: UUID | None,
        scope: TrustedEvidenceRunScope,
        evidence_by_client_ref: dict[str, UUID],
    ) -> UUID:
        if client_ref is not None:
            resolved = evidence_by_client_ref.get(client_ref)
            if resolved is None:
                raise EvidenceProvenanceError("Evidence relation references an unknown proposal item")
            return resolved
        if evidence_id is None:
            raise EvidenceProvenanceError("Evidence relation endpoint is missing")
        item = await self._session.scalar(
            select(EvidenceItem.evidence_id)
            .where(
                EvidenceItem.tenant_id == scope.tenant_id,
                EvidenceItem.case_id == scope.case_id,
                EvidenceItem.evidence_id == evidence_id,
                EvidenceItem.lifecycle_status == "active",
            )
            .with_for_update()
        )
        if item is None:
            raise EvidenceProvenanceError("Evidence relation endpoint is outside the trusted Case scope")
        return item

    # 1. 输入：调用方传入的 self、scope、proposal。
    # 2. 逻辑：加载持久化或外部数据，并遵守 EvidenceService 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[EvidenceSource, EvidenceSourceVersion]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _load_attachment_source(
        self,
        *,
        scope: TrustedEvidenceRunScope,
        proposal: ProposedEvidenceItem,
    ) -> tuple[EvidenceSource, EvidenceSourceVersion]:
        source = await self._session.scalar(
            select(EvidenceSource)
            .where(
                EvidenceSource.tenant_id == scope.tenant_id,
                EvidenceSource.case_id == scope.case_id,
                EvidenceSource.source_id == proposal.source_id,
            )
            .with_for_update()
        )
        version = await self._session.scalar(
            select(EvidenceSourceVersion)
            .where(
                EvidenceSourceVersion.tenant_id == scope.tenant_id,
                EvidenceSourceVersion.source_id == proposal.source_id,
                EvidenceSourceVersion.source_version_id == proposal.source_version_id,
            )
            .with_for_update()
        )
        if source is None or version is None:
            raise EvidenceProvenanceError("Evidence source is unavailable in the trusted Case scope")
        return source, version

    # 1. 输入：调用方传入的 self、scope、proposal。
    # 2. 逻辑：验证输入和业务约束，并遵守 EvidenceService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _validate_locator(
        self, *, scope: TrustedEvidenceRunScope, proposal: ProposedEvidenceItem
    ) -> None:
        if proposal.locator.page_number is None:
            raise EvidenceProvenanceError("Attachment Evidence requires a page locator")
        page = await self._session.scalar(
            select(SourcePage.page_id).where(
                SourcePage.tenant_id == scope.tenant_id,
                SourcePage.case_id == scope.case_id,
                SourcePage.source_id == proposal.source_id,
                SourcePage.source_version_id == proposal.source_version_id,
                SourcePage.page_number == proposal.locator.page_number,
            )
        )
        if page is None:
            raise EvidenceProvenanceError("Evidence locator is not owned by the source version")


# 1. 输入：调用方传入的 changeset。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _operation_key(*, changeset: ProposedEvidenceChangeSet) -> str:
    versions = ",".join(sorted(str(item.source_version_id) for item in changeset.items))
    version_hash = hashlib.sha256(versions.encode("ascii")).hexdigest()[:16]
    return f"evidence_proposal:{changeset.proposal_id}:{version_hash}"
