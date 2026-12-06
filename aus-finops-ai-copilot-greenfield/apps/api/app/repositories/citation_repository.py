"""Explicit read-only adapter for pre-Plan-06 Citation rows.

New Draft workflows must use :class:`DraftCitationRepository`; this adapter deliberately returns
only labelled legacy references and has no API that can claim they support a current Draft.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.evidence import DraftCitation


@dataclass(frozen=True, slots=True)
class LegacyCitationReference:
    citation_id: UUID
    classification: str = "legacy_reference"


class LegacyCitationAdapter:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 LegacyCitationAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、case_id。
    # 2. 逻辑：按范围列出目标记录，并遵守 LegacyCitationAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[LegacyCitationReference, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def list_legacy_references(
        self, *, tenant_id: UUID, case_id: UUID
    ) -> tuple[LegacyCitationReference, ...]:
        rows = await self._session.scalars(
            select(DraftCitation.citation_id)
            .where(
                DraftCitation.tenant_id == tenant_id,
                DraftCitation.case_id == case_id,
                DraftCitation.draft_version_id.is_(None),
            )
            .order_by(DraftCitation.created_at, DraftCitation.citation_id)
        )
        return tuple(LegacyCitationReference(citation_id=item) for item in rows.all())
