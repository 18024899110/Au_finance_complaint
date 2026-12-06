"""Case-scoped Evidence Ledger reads."""
from __future__ import annotations

from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.evidence import EvidenceItem


class EvidenceRepository:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 EvidenceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、case_id。
    # 2. 逻辑：按范围列出目标记录，并遵守 EvidenceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[EvidenceItem, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list_active_for_case(self, *, tenant_id: UUID, case_id: UUID) -> tuple[EvidenceItem, ...]:
        rows = await self._session.scalars(
            select(EvidenceItem)
            .where(
                EvidenceItem.tenant_id == tenant_id,
                EvidenceItem.case_id == case_id,
                EvidenceItem.lifecycle_status == "active",
            )
            .order_by(EvidenceItem.created_at, EvidenceItem.evidence_id)
        )
        return tuple(rows.all())

    # 1. 输入：调用方传入的 self、tenant_id、case_id、evidence_id。
    # 2. 逻辑：读取目标记录或配置，并遵守 EvidenceRepository 所属的业务约束。
    # 3. 输出：返回签名约定的 EvidenceItem | None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def get_item_for_update(
        self, *, tenant_id: UUID, case_id: UUID, evidence_id: UUID
    ) -> EvidenceItem | None:
        return cast(
            EvidenceItem | None,
            await self._session.scalar(
                select(EvidenceItem)
                .where(
                    EvidenceItem.tenant_id == tenant_id,
                    EvidenceItem.case_id == case_id,
                    EvidenceItem.evidence_id == evidence_id,
                )
                .with_for_update()
            ),
        )
