"""Tenant-scoped reads and append-only inserts for immutable Drafts."""

from __future__ import annotations

from typing import cast
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.conversation import AgentRun, Case
from apps.api.app.models.draft import (
    DraftBasisItem,
    DraftBasisSnapshot,
    DraftSection,
    DraftTemplateVersion,
    DraftVersion,
    DraftVersionEvent,
    DraftVersionState,
)
from apps.api.app.models.evidence import EvidenceItem


class DraftRepository:
    """Keep Draft writes append-only and require a tenant in every query."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、case_id、conversation_id、turn_id、run_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 AgentRun | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_run(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        conversation_id: UUID,
        turn_id: UUID,
        run_id: UUID,
    ) -> AgentRun | None:
        return cast(
            AgentRun | None,
            await self._session.scalar(
                select(AgentRun)
                .where(
                    AgentRun.tenant_id == tenant_id,
                    AgentRun.case_id == case_id,
                    AgentRun.conversation_id == conversation_id,
                    AgentRun.turn_id == turn_id,
                    AgentRun.run_id == run_id,
                )
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、case_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 Case | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def lock_case(self, *, tenant_id: UUID, case_id: UUID) -> Case | None:
        return cast(
            Case | None,
            await self._session.scalar(
                select(Case)
                .where(Case.tenant_id == tenant_id, Case.case_id == case_id)
                .with_for_update()
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、case_id、evidence_ids。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[EvidenceItem, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def active_evidence(
        self, *, tenant_id: UUID, case_id: UUID, evidence_ids: frozenset[UUID]
    ) -> tuple[EvidenceItem, ...]:
        if not evidence_ids:
            return ()
        records = await self._session.scalars(
            select(EvidenceItem)
            .where(
                EvidenceItem.tenant_id == tenant_id,
                EvidenceItem.case_id == case_id,
                EvidenceItem.lifecycle_status == "active",
                EvidenceItem.evidence_id.in_(evidence_ids),
            )
            .order_by(EvidenceItem.evidence_id)
            .with_for_update()
        )
        return tuple(records.all())

    # 1. 输入：调用方传入的 self、tenant_id、snapshot_hash。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftBasisSnapshot | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def basis_for_hash(
        self, *, tenant_id: UUID, snapshot_hash: str
    ) -> DraftBasisSnapshot | None:
        return cast(
            DraftBasisSnapshot | None,
            await self._session.scalar(
                select(DraftBasisSnapshot).where(
                    DraftBasisSnapshot.tenant_id == tenant_id,
                    DraftBasisSnapshot.snapshot_hash == snapshot_hash,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、snapshot_id、tenant_id、case_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftBasisSnapshot | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def basis_for_scope(
        self, *, snapshot_id: UUID, tenant_id: UUID, case_id: UUID
    ) -> DraftBasisSnapshot | None:
        return cast(
            DraftBasisSnapshot | None,
            await self._session.scalar(
                select(DraftBasisSnapshot).where(
                    DraftBasisSnapshot.snapshot_id == snapshot_id,
                    DraftBasisSnapshot.tenant_id == tenant_id,
                    DraftBasisSnapshot.case_id == case_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、snapshot_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftBasisItem, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def basis_items(
        self, *, tenant_id: UUID, snapshot_id: UUID
    ) -> tuple[DraftBasisItem, ...]:
        records = await self._session.scalars(
            select(DraftBasisItem)
            .where(
                DraftBasisItem.tenant_id == tenant_id,
                DraftBasisItem.snapshot_id == snapshot_id,
            )
            .order_by(DraftBasisItem.citation_role, DraftBasisItem.evidence_id)
        )
        return tuple(records.all())

    # 1. 输入：调用方传入的 self、tenant_id、case_id、evidence_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 EvidenceItem | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def evidence_for_basis_item(
        self, *, tenant_id: UUID, case_id: UUID, evidence_id: UUID
    ) -> EvidenceItem | None:
        return cast(
            EvidenceItem | None,
            await self._session.scalar(
                select(EvidenceItem).where(
                    EvidenceItem.tenant_id == tenant_id,
                    EvidenceItem.case_id == case_id,
                    EvidenceItem.evidence_id == evidence_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftTemplateVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def active_template(self) -> DraftTemplateVersion | None:
        records = await self._session.scalars(
            select(DraftTemplateVersion)
            .where(DraftTemplateVersion.lifecycle_status == "active")
            .order_by(DraftTemplateVersion.template_key, DraftTemplateVersion.version_no.desc())
        )
        templates = tuple(records.all())
        if len(templates) != 1:
            return None
        return templates[0]

    # 1. 输入：调用方传入的 self、template_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftTemplateVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def template_by_id(self, *, template_version_id: UUID) -> DraftTemplateVersion | None:
        return cast(
            DraftTemplateVersion | None,
            await self._session.scalar(
                select(DraftTemplateVersion).where(
                    DraftTemplateVersion.template_version_id == template_version_id
                )
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、case_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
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
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def draft_for_tenant(
        self, *, tenant_id: UUID, draft_version_id: UUID
    ) -> DraftVersion | None:
        return cast(
            DraftVersion | None,
            await self._session.scalar(
                select(DraftVersion).where(
                    DraftVersion.tenant_id == tenant_id,
                    DraftVersion.draft_version_id == draft_version_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、case_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftVersion, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def drafts_for_case(self, *, tenant_id: UUID, case_id: UUID) -> tuple[DraftVersion, ...]:
        records = await self._session.scalars(
            select(DraftVersion)
            .where(DraftVersion.tenant_id == tenant_id, DraftVersion.case_id == case_id)
            .order_by(DraftVersion.version_no.desc())
        )
        return tuple(records.all())

    # 1. 输入：调用方传入的 self、tenant_id、creation_operation_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def draft_for_creation_operation(
        self, *, tenant_id: UUID, creation_operation_id: UUID
    ) -> DraftVersion | None:
        return cast(
            DraftVersion | None,
            await self._session.scalar(
                select(DraftVersion).where(
                    DraftVersion.tenant_id == tenant_id,
                    DraftVersion.creation_operation_id == creation_operation_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[DraftSection, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def sections_for_draft(
        self, *, tenant_id: UUID, draft_version_id: UUID
    ) -> tuple[DraftSection, ...]:
        records = await self._session.scalars(
            select(DraftSection)
            .where(
                DraftSection.tenant_id == tenant_id,
                DraftSection.draft_version_id == draft_version_id,
            )
            .order_by(DraftSection.ordinal)
        )
        return tuple(records.all())

    # 1. 输入：调用方传入的 self、tenant_id、draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersionState | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def state_for_draft(
        self, *, tenant_id: UUID, draft_version_id: UUID
    ) -> DraftVersionState | None:
        return cast(
            DraftVersionState | None,
            await self._session.scalar(
                select(DraftVersionState).where(
                    DraftVersionState.tenant_id == tenant_id,
                    DraftVersionState.draft_version_id == draft_version_id,
                )
            ),
        )

    # 1. 输入：调用方传入的 self、tenant_id、case_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def next_version_number(self, *, tenant_id: UUID, case_id: UUID) -> int:
        maximum = await self._session.scalar(
            select(func.max(DraftVersion.version_no)).where(
                DraftVersion.tenant_id == tenant_id,
                DraftVersion.case_id == case_id,
            )
        )
        return int(maximum or 0) + 1

    # 1. 输入：调用方传入的 self、snapshot。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_basis_snapshot(self, snapshot: DraftBasisSnapshot) -> None:
        self._session.add(snapshot)

    # 1. 输入：调用方传入的 self、items。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_basis_items(self, items: tuple[DraftBasisItem, ...]) -> None:
        self._session.add_all(items)

    # 1. 输入：调用方传入的 self、version。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_version(self, version: DraftVersion) -> None:
        self._session.add(version)

    # 1. 输入：调用方传入的 self、sections、state、event。
    # 2. 逻辑：新增领域记录或关联数据，并遵守 DraftRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def add_version_dependents(
        self,
        sections: tuple[DraftSection, ...],
        state: DraftVersionState,
        event: DraftVersionEvent,
    ) -> None:
        self._session.add_all(sections)
        self._session.add(state)
        self._session.add(event)
