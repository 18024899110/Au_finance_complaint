"""Append-only conflict, correction, and withdrawal operations for Evidence."""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.evidence import (
    EvidenceEvent,
    EvidenceItem,
    EvidenceRelation,
    EvidenceSource,
    EvidenceSourceVersion,
)


class EvidenceConflictError(ValueError):
    """An Evidence conflict or lifecycle transition is not valid for the requested Case."""


@dataclass(frozen=True, slots=True)
class EvidenceConflictRequest:
    tenant_id: UUID
    case_id: UUID
    first_evidence_id: UUID
    second_evidence_id: UUID
    reason_code: str


@dataclass(frozen=True, slots=True)
class EvidenceConflictResult:
    disputed_evidence_ids: tuple[UUID, UUID]


class EvidenceConflictService:
    """Materialize disputes as new Evidence versions instead of changing immutable content."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 EvidenceConflictService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：写入审计或领域事件记录，并遵守 EvidenceConflictService 所属的业务约束。
    # 3. 输出：返回签名约定的 EvidenceConflictResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def record_conflict(self, request: EvidenceConflictRequest) -> EvidenceConflictResult:
        self._require_reason(request.reason_code)
        if request.first_evidence_id == request.second_evidence_id:
            raise EvidenceConflictError("A conflict requires two distinct Evidence items")
        async with self._session.begin():
            first = await self._load_active_item(
                tenant_id=request.tenant_id, case_id=request.case_id, evidence_id=request.first_evidence_id
            )
            second = await self._load_active_item(
                tenant_id=request.tenant_id, case_id=request.case_id, evidence_id=request.second_evidence_id
            )
            first_disputed = self._append_disputed_successor(first)
            second_disputed = self._append_disputed_successor(second)
            self._session.add_all((first_disputed, second_disputed))
            await self._session.flush()
            self._add_relation(
                tenant_id=request.tenant_id,
                case_id=request.case_id,
                from_evidence_id=first_disputed.evidence_id,
                to_evidence_id=second_disputed.evidence_id,
                relation_type="contradicts",
                reason_code=request.reason_code,
            )
            self._add_relation(
                tenant_id=request.tenant_id,
                case_id=request.case_id,
                from_evidence_id=second_disputed.evidence_id,
                to_evidence_id=first_disputed.evidence_id,
                relation_type="contradicts",
                reason_code=request.reason_code,
            )
            self._supersede_item(first, reason_code="conflict_recorded")
            self._supersede_item(second, reason_code="conflict_recorded")
            self._add_relation(
                tenant_id=request.tenant_id,
                case_id=request.case_id,
                from_evidence_id=first_disputed.evidence_id,
                to_evidence_id=first.evidence_id,
                relation_type="supersedes",
                reason_code="conflict_recorded",
            )
            self._add_relation(
                tenant_id=request.tenant_id,
                case_id=request.case_id,
                from_evidence_id=second_disputed.evidence_id,
                to_evidence_id=second.evidence_id,
                relation_type="supersedes",
                reason_code="conflict_recorded",
            )
            self._add_event(first_disputed, event_type="recorded", reason_code="disputed_successor")
            self._add_event(second_disputed, event_type="recorded", reason_code="disputed_successor")
            return EvidenceConflictResult(
                disputed_evidence_ids=(first_disputed.evidence_id, second_disputed.evidence_id)
            )

    # 1. 输入：调用方传入的 self、tenant_id、case_id、superseded_evidence_id、replacement_evidence_id、reason_code。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 EvidenceConflictService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def supersede_with_corrected_source(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        superseded_evidence_id: UUID,
        replacement_evidence_id: UUID,
        reason_code: str,
    ) -> None:
        self._require_reason(reason_code)
        async with self._session.begin():
            superseded = await self._load_active_item(
                tenant_id=tenant_id, case_id=case_id, evidence_id=superseded_evidence_id
            )
            replacement = await self._load_active_item(
                tenant_id=tenant_id, case_id=case_id, evidence_id=replacement_evidence_id
            )
            version = await self._session.scalar(
                select(EvidenceSourceVersion)
                .where(
                    EvidenceSourceVersion.tenant_id == tenant_id,
                    EvidenceSourceVersion.source_id == replacement.source_id,
                    EvidenceSourceVersion.source_version_id == replacement.source_version_id,
                    EvidenceSourceVersion.supersedes_source_version_id == superseded.source_version_id,
                )
                .with_for_update()
            )
            if version is None or replacement.source_id != superseded.source_id:
                raise EvidenceConflictError("Replacement Evidence is not from a corrected source version")
            self._supersede_item(superseded, reason_code=reason_code)
            self._add_relation(
                tenant_id=tenant_id,
                case_id=case_id,
                from_evidence_id=replacement.evidence_id,
                to_evidence_id=superseded.evidence_id,
                relation_type="supersedes",
                reason_code=reason_code,
            )

    # 1. 输入：调用方传入的 self、tenant_id、case_id、source_id、reason_code。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 EvidenceConflictService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def withdraw_source_evidence(
        self, *, tenant_id: UUID, case_id: UUID, source_id: UUID, reason_code: str
    ) -> None:
        self._require_reason(reason_code)
        async with self._session.begin():
            source = await self._session.scalar(
                select(EvidenceSource)
                .where(
                    EvidenceSource.tenant_id == tenant_id,
                    EvidenceSource.case_id == case_id,
                    EvidenceSource.source_id == source_id,
                    EvidenceSource.lifecycle_status == "active",
                )
                .with_for_update()
            )
            if source is None:
                raise EvidenceConflictError("Evidence source is not active in the requested Case")
            items = tuple(
                (
                    await self._session.scalars(
                        select(EvidenceItem)
                        .where(
                            EvidenceItem.tenant_id == tenant_id,
                            EvidenceItem.case_id == case_id,
                            EvidenceItem.source_id == source_id,
                            EvidenceItem.lifecycle_status == "active",
                        )
                        .with_for_update()
                    )
                ).all()
            )
            source.lifecycle_status = "withdrawn"
            source.version += 1
            for item in items:
                self._supersede_item(item, reason_code=reason_code)

    # 1. 输入：调用方传入的 self、tenant_id、case_id、evidence_id。
    # 2. 逻辑：加载持久化或外部数据，并遵守 EvidenceConflictService 所属的业务约束。
    # 3. 输出：返回签名约定的 EvidenceItem；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _load_active_item(
        self, *, tenant_id: UUID, case_id: UUID, evidence_id: UUID
    ) -> EvidenceItem:
        item = await self._session.scalar(
            select(EvidenceItem)
            .where(
                EvidenceItem.tenant_id == tenant_id,
                EvidenceItem.case_id == case_id,
                EvidenceItem.evidence_id == evidence_id,
                EvidenceItem.lifecycle_status == "active",
            )
            .with_for_update()
        )
        if item is None:
            raise EvidenceConflictError("Evidence item is not active in the requested Case")
        return item

    # 1. 输入：调用方传入的 item。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 EvidenceConflictService 所属的业务约束。
    # 3. 输出：返回签名约定的 EvidenceItem；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _append_disputed_successor(item: EvidenceItem) -> EvidenceItem:
        return EvidenceItem(
            tenant_id=item.tenant_id,
            case_id=item.case_id,
            source_id=item.source_id,
            source_version_id=item.source_version_id,
            statement=item.statement,
            claim_type=item.claim_type,
            verification_status="disputed",
            extraction_quality=item.extraction_quality,
            materiality=item.materiality,
            locator=dict(item.locator),
            valid_from=item.valid_from,
            valid_to=item.valid_to,
            created_by_type="system",
            content_hash=item.content_hash,
            version=item.version + 1,
        )

    # 1. 输入：调用方传入的 self、item、reason_code。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 EvidenceConflictService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _supersede_item(self, item: EvidenceItem, *, reason_code: str) -> None:
        item.lifecycle_status = "superseded"
        item.version += 1
        self._add_event(item, event_type="superseded", reason_code=reason_code)

    # 1. 输入：调用方传入的 self、tenant_id、case_id、from_evidence_id、to_evidence_id、relation_type、reason_code。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 EvidenceConflictService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _add_relation(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        from_evidence_id: UUID,
        to_evidence_id: UUID,
        relation_type: str,
        reason_code: str,
    ) -> None:
        self._session.add(
            EvidenceRelation(
                tenant_id=tenant_id,
                case_id=case_id,
                from_evidence_id=from_evidence_id,
                to_evidence_id=to_evidence_id,
                relation_type=relation_type,
                reason_code=reason_code,
                created_by_type="system",
            )
        )

    # 1. 输入：调用方传入的 self、item、event_type、reason_code。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 EvidenceConflictService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def _add_event(self, item: EvidenceItem, *, event_type: str, reason_code: str) -> None:
        self._session.add(
            EvidenceEvent(
                tenant_id=item.tenant_id,
                case_id=item.case_id,
                evidence_id=item.evidence_id,
                event_type=event_type,
                reason_code=reason_code,
                created_by_type="system",
            )
        )

    # 1. 输入：调用方传入的 reason_code。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 EvidenceConflictService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _require_reason(reason_code: str) -> None:
        if not reason_code.strip() or len(reason_code) > 64:
            raise EvidenceConflictError("reason_code must be between 1 and 64 characters")
