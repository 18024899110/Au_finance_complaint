"""Tenant- and Case-scoped reads and immutable inserts for Draft Citations."""

from __future__ import annotations

from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import AgentRun
from apps.api.app.models.draft import DraftSection, DraftVersion
from apps.api.app.models.evidence import DraftCitation, EvidenceItem


class DraftCitationRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、case_id、conversation_id、turn_id、run_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def draft_for_trusted_run(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        conversation_id: UUID,
        turn_id: UUID,
        run_id: UUID,
        draft_version_id: UUID,
    ) -> DraftVersion | None:
        return cast(
            DraftVersion | None,
            await self._session.scalar(
                select(DraftVersion)
                .join(
                    AgentRun,
                    (AgentRun.tenant_id == DraftVersion.tenant_id)
                    & (AgentRun.run_id == DraftVersion.run_id),
                )
                .where(
                    DraftVersion.tenant_id == tenant_id,
                    DraftVersion.case_id == case_id,
                    DraftVersion.conversation_id == conversation_id,
                    DraftVersion.turn_id == turn_id,
                    DraftVersion.run_id == run_id,
                    DraftVersion.draft_version_id == draft_version_id,
                    AgentRun.case_id == case_id,
                    AgentRun.conversation_id == conversation_id,
                    AgentRun.turn_id == turn_id,
                    AgentRun.run_id == run_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def draft_by_id(self, *, draft_version_id: UUID) -> DraftVersion | None:
        return cast(
            DraftVersion | None,
            await self._session.scalar(
                select(DraftVersion).where(DraftVersion.draft_version_id == draft_version_id)
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、case_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def draft_for_scope(
        self, *, tenant_id: UUID, case_id: UUID, draft_version_id: UUID
    ) -> DraftVersion | None:
        return cast(
            DraftVersion | None,
            await self._session.scalar(
                select(DraftVersion).where(
                    DraftVersion.tenant_id == tenant_id,
                    DraftVersion.case_id == case_id,
                    DraftVersion.draft_version_id == draft_version_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftSection, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def sections(
        self, *, tenant_id: UUID, draft_version_id: UUID
    ) -> tuple[DraftSection, ...]:
        rows = await self._session.scalars(
            select(DraftSection)
            .where(
                DraftSection.tenant_id == tenant_id,
                DraftSection.draft_version_id == draft_version_id,
            )
            .order_by(DraftSection.ordinal, DraftSection.section_id)
        )
        return tuple(rows.all())

    # 1. 输入：调用方传入的 self、tenant_id、case_id、evidence_ids。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationRepository 所属的业务约束。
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
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftCitation, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def citations_for_draft(
        self, *, tenant_id: UUID, draft_version_id: UUID
    ) -> tuple[DraftCitation, ...]:
        rows = await self._session.scalars(
            select(DraftCitation)
            .where(
                DraftCitation.tenant_id == tenant_id,
                DraftCitation.draft_version_id == draft_version_id,
            )
            .order_by(
                DraftCitation.section_id,
                DraftCitation.claim_start_offset,
                DraftCitation.claim_end_offset,
                DraftCitation.citation_role,
                DraftCitation.evidence_id,
            )
        )
        return tuple(rows.all())

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id、operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftCitationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftCitation, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def citations_for_operation(
        self, *, tenant_id: UUID, draft_version_id: UUID, operation_id: UUID
    ) -> tuple[DraftCitation, ...]:
        rows = await self._session.scalars(
            select(DraftCitation)
            .where(
                DraftCitation.tenant_id == tenant_id,
                DraftCitation.draft_version_id == draft_version_id,
                DraftCitation.validation_operation_id == operation_id,
            )
            .order_by(
                DraftCitation.section_id,
                DraftCitation.claim_start_offset,
                DraftCitation.claim_end_offset,
                DraftCitation.citation_role,
                DraftCitation.evidence_id,
            )
        )
        return tuple(rows.all())

    # 1. 输入：调用方传入的 self、citations。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftCitationRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_all(self, citations: tuple[DraftCitation, ...]) -> None:
        self._session.add_all(citations)
