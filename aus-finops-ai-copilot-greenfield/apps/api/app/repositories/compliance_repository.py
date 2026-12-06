"""Tenant-scoped persistence for immutable Compliance evaluations."""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.compliance import (
    ComplianceEvaluation,
    ComplianceFinding,
    ComplianceFindingDisposition,
    ComplianceFindingEvidence,
)
from apps.api.app.models.draft import (
    DraftSection,
    DraftVersion,
    DraftVersionEvent,
    DraftVersionState,
)
from apps.api.app.models.evidence import EvidenceItem


class ComplianceRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、case_id、conversation_id、turn_id、run_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_draft(
        self, *, tenant_id: UUID, case_id: UUID, conversation_id: UUID, turn_id: UUID, run_id: UUID, draft_version_id: UUID
    ) -> DraftVersion | None:
        return cast(
            DraftVersion | None,
            await self._session.scalar(
                select(DraftVersion)
                .where(
                    DraftVersion.tenant_id == tenant_id,
                    DraftVersion.case_id == case_id,
                    DraftVersion.conversation_id == conversation_id,
                    DraftVersion.turn_id == turn_id,
                    DraftVersion.run_id == run_id,
                    DraftVersion.draft_version_id == draft_version_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersionState | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_state(self, *, tenant_id: UUID, draft_version_id: UUID) -> DraftVersionState | None:
        return cast(
            DraftVersionState | None,
            await self._session.scalar(
                select(DraftVersionState)
                .where(
                    DraftVersionState.tenant_id == tenant_id,
                    DraftVersionState.draft_version_id == draft_version_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def draft_for_tenant(self, *, tenant_id: UUID, draft_version_id: UUID) -> DraftVersion | None:
        return cast(
            DraftVersion | None,
            await self._session.scalar(
                select(DraftVersion).where(
                    DraftVersion.tenant_id == tenant_id,
                    DraftVersion.draft_version_id == draft_version_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftSection, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def sections(self, *, tenant_id: UUID, draft_version_id: UUID) -> tuple[DraftSection, ...]:
        rows = await self._session.scalars(
            select(DraftSection)
            .where(
                DraftSection.tenant_id == tenant_id,
                DraftSection.draft_version_id == draft_version_id,
            )
            .order_by(DraftSection.ordinal)
        )
        return tuple(rows.all())

    # 1. 输入：调用方传入的 self、tenant_id、case_id、evidence_ids。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[EvidenceItem, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def active_evidence(
        self, *, tenant_id: UUID, case_id: UUID, evidence_ids: frozenset[UUID]
    ) -> tuple[EvidenceItem, ...]:
        if not evidence_ids:
            return ()
        rows = await self._session.scalars(
            select(EvidenceItem)
            .where(
                EvidenceItem.tenant_id == tenant_id,
                EvidenceItem.case_id == case_id,
                EvidenceItem.lifecycle_status == "active",
                EvidenceItem.evidence_id.in_(evidence_ids),
            )
            .with_for_update()
        )
        return tuple(rows.all())

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def next_attempt_no(self, *, tenant_id: UUID, draft_version_id: UUID) -> int:
        current = await self._session.scalar(
            select(func.max(ComplianceEvaluation.attempt_no)).where(
                ComplianceEvaluation.tenant_id == tenant_id,
                ComplianceEvaluation.draft_version_id == draft_version_id,
            )
        )
        return int(current or 0) + 1

    # 1. 输入：调用方传入的 self、evaluation、findings、evidence_links、event。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 ComplianceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_evaluation(
        self,
        *,
        evaluation: ComplianceEvaluation,
        findings: Sequence[ComplianceFinding],
        evidence_links: Sequence[ComplianceFindingEvidence],
        event: DraftVersionEvent,
    ) -> None:
        self._session.add(evaluation)
        self._session.add_all(findings)
        self._session.add_all(evidence_links)
        self._session.add(event)

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id、expected_version、lifecycle_status、evaluation_id。
    # 2. 逻辑：更新受版本或权限保护的数据，并遵守 ComplianceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def update_state_cas(
        self,
        *,
        tenant_id: UUID,
        draft_version_id: UUID,
        expected_version: int,
        lifecycle_status: str,
        evaluation_id: UUID | None,
    ) -> bool:
        result = cast(
            CursorResult[object],
            await self._session.execute(
                update(DraftVersionState)
                .where(
                    DraftVersionState.tenant_id == tenant_id,
                    DraftVersionState.draft_version_id == draft_version_id,
                    DraftVersionState.state_version == expected_version,
                )
                .values(
                    lifecycle_status=lifecycle_status,
                    latest_compliance_evaluation_id=evaluation_id,
                    state_version=expected_version + 1,
                )
            ),
        )
        return result.rowcount == 1

    # 1. 输入：调用方传入的 self、tenant_id、evaluation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ComplianceEvaluation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def evaluation(self, *, tenant_id: UUID, evaluation_id: UUID) -> ComplianceEvaluation | None:
        return cast(
            ComplianceEvaluation | None,
            await self._session.scalar(
                select(ComplianceEvaluation).where(
                    ComplianceEvaluation.tenant_id == tenant_id,
                    ComplianceEvaluation.evaluation_id == evaluation_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 ComplianceEvaluation | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def latest_evaluation(self, *, tenant_id: UUID, draft_version_id: UUID) -> ComplianceEvaluation | None:
        return cast(
            ComplianceEvaluation | None,
            await self._session.scalar(
                select(ComplianceEvaluation)
                .where(
                    ComplianceEvaluation.tenant_id == tenant_id,
                    ComplianceEvaluation.draft_version_id == draft_version_id,
                )
                .order_by(ComplianceEvaluation.attempt_no.desc())
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、evaluation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[ComplianceFinding, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def findings(self, *, tenant_id: UUID, evaluation_id: UUID) -> tuple[ComplianceFinding, ...]:
        rows = await self._session.scalars(
            select(ComplianceFinding)
            .where(
                ComplianceFinding.tenant_id == tenant_id,
                ComplianceFinding.evaluation_id == evaluation_id,
            )
            .order_by(ComplianceFinding.finding_id)
        )
        return tuple(rows.all())

    # 1. 输入：调用方传入的 self、tenant_id、finding_ids。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ComplianceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[ComplianceFindingDisposition, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def dispositions(self, *, tenant_id: UUID, finding_ids: frozenset[UUID]) -> tuple[ComplianceFindingDisposition, ...]:
        if not finding_ids:
            return ()
        rows = await self._session.scalars(
            select(ComplianceFindingDisposition).where(
                ComplianceFindingDisposition.tenant_id == tenant_id,
                ComplianceFindingDisposition.finding_id.in_(finding_ids),
            )
        )
        return tuple(rows.all())
