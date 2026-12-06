"""Capture and validate immutable, tenant-scoped Draft Evidence bases."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.draft import DraftBasisItem, DraftBasisSnapshot
from apps.api.app.models.evidence import EvidenceItem
from apps.api.app.repositories.draft_repository import DraftRepository
from apps.api.app.security.types import ActorType, AuthorizedActor
from apps.api.app.services.run_operation_service import DomainResultRef, RunOperationService
from packages.schemas.agent_types import AgentName, AgentNodeId, TrustedRunContext
from packages.schemas.drafts import BasisFreshnessResult, CitationRole, DraftBasisSnapshotRef
from packages.schemas.evidence_types import EvidenceClaimType


class DraftBasisScopeError(LookupError):
    """A Draft basis request did not resolve inside its trusted Case scope."""


class DraftBasisValidationError(ValueError):
    """Evidence is unavailable or has the wrong authoritative role for a Draft basis."""


@dataclass(frozen=True, slots=True)
class CapturedDraftBasis:
    reference: DraftBasisSnapshotRef
    fact_evidence: tuple[EvidenceItem, ...]
    policy_evidence: tuple[EvidenceItem, ...]


class DraftBasisService:
    """Own immutable basis capture; callers never write basis rows directly."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftBasisService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = DraftRepository(session)
        self._operations = RunOperationService(session)

    # 1. 输入：调用方传入的 self、actor、trusted_context、fact_evidence_ids、policy_evidence_ids、policy_applicability_signature、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftBasisService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftBasisSnapshotRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def capture(
        self,
        *,
        actor: AuthorizedActor,
        trusted_context: TrustedRunContext,
        fact_evidence_ids: Sequence[UUID],
        policy_evidence_ids: Sequence[UUID],
        policy_applicability_signature: str,
        operation_id: UUID,
    ) -> DraftBasisSnapshotRef:
        self._validate_capture_request(
            actor=actor,
            context=trusted_context,
            fact_evidence_ids=fact_evidence_ids,
            policy_evidence_ids=policy_evidence_ids,
            policy_applicability_signature=policy_applicability_signature,
            operation_id=operation_id,
        )
        captured: CapturedDraftBasis | None = None

        # 1. 输入：调用方传入的 无显式参数。
        # 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
        # 3. 输出：返回签名约定的 DomainResultRef；异常场景按调用约定显式失败。
        # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
        async def operation() -> DomainResultRef:
            nonlocal captured
            captured = await self.capture_in_transaction(
                actor=actor,
                trusted_context=trusted_context,
                fact_evidence_ids=fact_evidence_ids,
                policy_evidence_ids=policy_evidence_ids,
                policy_applicability_signature=policy_applicability_signature,
            )
            return DomainResultRef(
                result_type="draft_basis_snapshot",
                result_id=captured.reference.snapshot_id,
                result_version=captured.reference.case_version,
            )

        reference = await self._operations.execute_once(
            tenant_id=trusted_context.tenant_id,
            run_id=trusted_context.run_id,
            node_id=AgentNodeId.DRAFT.value,
            operation_key=f"draft_basis_capture:{operation_id}",
            operation=operation,
        )
        if captured is not None:
            return captured.reference
        snapshot = await self._repository.basis_for_scope(
            snapshot_id=reference.result_id,
            tenant_id=trusted_context.tenant_id,
            case_id=trusted_context.case_id,
        )
        if snapshot is None:
            raise DraftBasisScopeError("replayed Draft basis is outside the trusted Case scope")
        return _reference(snapshot)

    # 1. 输入：调用方传入的 self、actor、trusted_context、fact_evidence_ids、policy_evidence_ids、policy_applicability_signature。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftBasisService 所属的业务约束。
    # 3. 输出：返回签名约定的 CapturedDraftBasis；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def capture_in_transaction(
        self,
        *,
        actor: AuthorizedActor,
        trusted_context: TrustedRunContext,
        fact_evidence_ids: Sequence[UUID],
        policy_evidence_ids: Sequence[UUID],
        policy_applicability_signature: str,
    ) -> CapturedDraftBasis:
        """Stage a basis inside the caller's transaction, without its own replay record."""
        self._validate_capture_request(
            actor=actor,
            context=trusted_context,
            fact_evidence_ids=fact_evidence_ids,
            policy_evidence_ids=policy_evidence_ids,
            policy_applicability_signature=policy_applicability_signature,
            operation_id=trusted_context.operation_id,
        )
        run = await self._repository.lock_run(
            tenant_id=trusted_context.tenant_id,
            case_id=trusted_context.case_id,
            conversation_id=trusted_context.conversation_id,
            turn_id=trusted_context.turn_id,
            run_id=trusted_context.run_id,
        )
        if run is None:
            raise DraftBasisScopeError("Run is unavailable in the trusted Draft scope")
        case = await self._repository.lock_case(
            tenant_id=trusted_context.tenant_id, case_id=trusted_context.case_id
        )
        if case is None:
            raise DraftBasisScopeError("Case is unavailable in the trusted Draft scope")
        fact_ids = frozenset(fact_evidence_ids)
        policy_ids = frozenset(policy_evidence_ids)
        evidence = await self._repository.active_evidence(
            tenant_id=trusted_context.tenant_id,
            case_id=trusted_context.case_id,
            evidence_ids=fact_ids | policy_ids,
        )
        evidence_by_id = {item.evidence_id: item for item in evidence}
        fact = _require_role(evidence_by_id, fact_ids, CitationRole.FACT)
        policy = _require_role(evidence_by_id, policy_ids, CitationRole.POLICY)
        evidence_hash = _evidence_snapshot_hash(fact=fact, policy=policy)
        snapshot_hash = _snapshot_hash(
            case_version=case.version,
            evidence_snapshot_hash=evidence_hash,
            policy_applicability_signature=policy_applicability_signature,
            configuration_bundle_hash=trusted_context.runtime_configuration.bundle_hash,
            prompt_bundle_ref=str(trusted_context.runtime_configuration.prompt_bundle_id),
            model_policy_ref=str(trusted_context.runtime_configuration.model_policy_id),
        )
        existing = await self._repository.basis_for_hash(
            tenant_id=trusted_context.tenant_id, snapshot_hash=snapshot_hash
        )
        if existing is not None:
            return CapturedDraftBasis(_reference(existing), fact, policy)
        snapshot = DraftBasisSnapshot(
            snapshot_id=uuid4(),
            tenant_id=trusted_context.tenant_id,
            case_id=trusted_context.case_id,
            case_version=case.version,
            evidence_snapshot_hash=evidence_hash,
            fact_evidence_count=len(fact),
            policy_evidence_count=len(policy),
            policy_applicability_signature=policy_applicability_signature,
            configuration_bundle_hash=trusted_context.runtime_configuration.bundle_hash,
            prompt_bundle_ref=str(trusted_context.runtime_configuration.prompt_bundle_id),
            model_policy_ref=str(trusted_context.runtime_configuration.model_policy_id),
            snapshot_hash=snapshot_hash,
        )
        items = tuple(
            DraftBasisItem(
                basis_item_id=uuid4(),
                tenant_id=trusted_context.tenant_id,
                case_id=trusted_context.case_id,
                snapshot_id=snapshot.snapshot_id,
                evidence_id=item.evidence_id,
                evidence_version=item.version,
                evidence_content_hash=item.content_hash,
                citation_role=role.value,
            )
            for role, entries in ((CitationRole.FACT, fact), (CitationRole.POLICY, policy))
            for item in entries
        )
        # The models deliberately do not expose ORM relationships.  Flush the parent first so
        # PostgreSQL can enforce the tenant-leading composite foreign key for every basis item.
        self._repository.add_basis_snapshot(snapshot)
        await self._session.flush()
        self._repository.add_basis_items(items)
        await self._session.flush()
        return CapturedDraftBasis(_reference(snapshot), fact, policy)

    # 1. 输入：调用方传入的 self、snapshot_id、tenant_id、case_id。
    # 2. 逻辑：断言必要前置条件，并遵守 DraftBasisService 所属的业务约束。
    # 3. 输出：返回签名约定的 BasisFreshnessResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def assert_fresh(
        self,
        *,
        snapshot_id: UUID,
        tenant_id: UUID,
        case_id: UUID,
    ) -> BasisFreshnessResult:
        snapshot = await self._repository.basis_for_scope(
            snapshot_id=snapshot_id, tenant_id=tenant_id, case_id=case_id
        )
        if snapshot is None:
            raise DraftBasisScopeError("Draft basis is unavailable in this tenant and Case")
        case = await self._repository.lock_case(tenant_id=tenant_id, case_id=case_id)
        if case is None:
            raise DraftBasisScopeError("Case is unavailable in this tenant")
        changed: list[UUID] = []
        reasons: set[str] = set()
        if case.version != snapshot.case_version:
            reasons.add("case_version_changed")
        for item in await self._repository.basis_items(
            tenant_id=tenant_id, snapshot_id=snapshot.snapshot_id
        ):
            evidence = await self._repository.evidence_for_basis_item(
                tenant_id=tenant_id, case_id=case_id, evidence_id=item.evidence_id
            )
            if evidence is None or evidence.lifecycle_status != "active":
                reasons.add("evidence_unavailable")
                changed.append(item.evidence_id)
            elif evidence.version != item.evidence_version:
                reasons.add("evidence_version_changed")
                changed.append(item.evidence_id)
            elif evidence.content_hash != item.evidence_content_hash:
                reasons.add("evidence_content_changed")
                changed.append(item.evidence_id)
        return BasisFreshnessResult(
            fresh=not reasons,
            reason_codes=tuple(sorted(reasons)),
            current_case_version=case.version,
            changed_evidence_ids=tuple(sorted(set(changed), key=str)),
        )

    # 1. 输入：调用方传入的 actor、context、fact_evidence_ids、policy_evidence_ids、policy_applicability_signature、operation_id。
    # 2. 逻辑：验证输入和业务约束，并遵守 DraftBasisService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_capture_request(
        *,
        actor: AuthorizedActor,
        context: TrustedRunContext,
        fact_evidence_ids: Sequence[UUID],
        policy_evidence_ids: Sequence[UUID],
        policy_applicability_signature: str,
        operation_id: UUID,
    ) -> None:
        if context.agent is not AgentName.DRAFT or context.node_id is not AgentNodeId.DRAFT:
            raise DraftBasisScopeError("only Draft may capture a Draft basis")
        if actor.actor_type is not ActorType.AGENT or actor.tenant_id != context.tenant_id:
            raise DraftBasisScopeError("Draft basis actor is outside the trusted tenant")
        if operation_id != context.operation_id:
            raise DraftBasisScopeError("Draft basis operation ID does not match the trusted Run")
        if len(set(fact_evidence_ids)) != len(fact_evidence_ids):
            raise DraftBasisValidationError("fact Evidence IDs must be unique")
        if len(set(policy_evidence_ids)) != len(policy_evidence_ids):
            raise DraftBasisValidationError("policy Evidence IDs must be unique")
        if set(fact_evidence_ids).intersection(policy_evidence_ids):
            raise DraftBasisValidationError("Evidence cannot be both fact and policy basis")
        if len(policy_applicability_signature) != 64 or any(
            char not in "0123456789abcdef" for char in policy_applicability_signature
        ):
            raise DraftBasisValidationError("policy applicability signature must be a SHA-256 hash")


# 1. 输入：调用方传入的 evidence_by_id、evidence_ids、role。
# 2. 逻辑：拒绝不满足约束的请求，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[EvidenceItem, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _require_role(
    evidence_by_id: dict[UUID, EvidenceItem], evidence_ids: frozenset[UUID], role: CitationRole
) -> tuple[EvidenceItem, ...]:
    missing = evidence_ids.difference(evidence_by_id)
    if missing:
        raise DraftBasisValidationError("required Evidence is not active in the current Case")
    records = tuple(sorted((evidence_by_id[item_id] for item_id in evidence_ids), key=lambda item: str(item.evidence_id)))
    if role is CitationRole.POLICY:
        invalid = [item for item in records if item.claim_type != EvidenceClaimType.POLICY_RULE.value]
    else:
        invalid = [item for item in records if item.claim_type == EvidenceClaimType.POLICY_RULE.value]
    if invalid:
        raise DraftBasisValidationError(f"Evidence does not have the required {role.value} role")
    return records


# 1. 输入：调用方传入的 fact、policy。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _evidence_snapshot_hash(
    *, fact: tuple[EvidenceItem, ...], policy: tuple[EvidenceItem, ...]
) -> str:
    return _hash(
        {
            "fact": [_evidence_identity(item) for item in fact],
            "policy": [_evidence_identity(item) for item in policy],
        }
    )


# 1. 输入：调用方传入的 case_version、evidence_snapshot_hash、policy_applicability_signature、configuration_bundle_hash、prompt_bundle_ref、model_policy_ref。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _snapshot_hash(
    *,
    case_version: int,
    evidence_snapshot_hash: str,
    policy_applicability_signature: str,
    configuration_bundle_hash: str,
    prompt_bundle_ref: str,
    model_policy_ref: str,
) -> str:
    return _hash(
        {
            "case_version": case_version,
            "evidence_snapshot_hash": evidence_snapshot_hash,
            "policy_applicability_signature": policy_applicability_signature,
            "configuration_bundle_hash": configuration_bundle_hash,
            "prompt_bundle_ref": prompt_bundle_ref,
            "model_policy_ref": model_policy_ref,
        }
    )


# 1. 输入：调用方传入的 item。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, object]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _evidence_identity(item: EvidenceItem) -> dict[str, object]:
    return {
        "evidence_id": str(item.evidence_id),
        "version": item.version,
        "content_hash": item.content_hash,
    }


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _hash(value: object) -> str:
    payload = json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# 1. 输入：调用方传入的 snapshot。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftBasisSnapshotRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _reference(snapshot: DraftBasisSnapshot) -> DraftBasisSnapshotRef:
    return DraftBasisSnapshotRef(
        snapshot_id=snapshot.snapshot_id,
        snapshot_hash=snapshot.snapshot_hash,
        case_version=snapshot.case_version,
        fact_evidence_count=snapshot.fact_evidence_count,
        policy_evidence_count=snapshot.policy_evidence_count,
    )
