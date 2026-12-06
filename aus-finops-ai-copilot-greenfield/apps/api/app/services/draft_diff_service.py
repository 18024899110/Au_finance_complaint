"""Deterministic, tenant-scoped comparisons of immutable Draft versions."""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.draft import DraftSection, DraftVersion
from apps.api.app.repositories.draft_repository import DraftRepository
from apps.api.app.repositories.security_repository import SecurityRepository
from apps.api.app.security.authorization import AuthorizationService, ResourceRef
from apps.api.app.security.permissions import Permission
from apps.api.app.security.types import AuthorizedActor, ResourceType


class DraftDiffScopeError(LookupError):
    """A requested comparison is unavailable in the caller's tenant or Case scope."""


class DraftSectionDiff(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    section_key: str = Field(min_length=1)
    change: Literal["added", "removed", "modified", "unchanged"]
    base_text_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    target_text_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    operations: tuple[str, ...]


class DraftDiff(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    base_draft_version_id: UUID
    target_draft_version_id: UUID
    base_content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    target_content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    sections: tuple[DraftSectionDiff, ...]


class DraftDiffService:
    """Read canonical Draft sections without model calls or persistent side effects."""

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftDiffService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._repository = DraftRepository(session)
        self._authorization = AuthorizationService(SecurityRepository(session))

    # 1. 输入：调用方传入的 self、actor、base_draft_version_id、target_draft_version_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DraftDiffService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftDiff；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def compare(
        self,
        *,
        actor: AuthorizedActor,
        base_draft_version_id: UUID,
        target_draft_version_id: UUID,
    ) -> DraftDiff:
        base = await self._load_authorized_version(actor=actor, draft_version_id=base_draft_version_id)
        target = await self._load_authorized_version(
            actor=actor, draft_version_id=target_draft_version_id
        )
        if base.case_id != target.case_id:
            raise DraftDiffScopeError("Draft versions must belong to the same Case")
        base_sections = await self._repository.sections_for_draft(
            tenant_id=actor.tenant_id, draft_version_id=base.draft_version_id
        )
        target_sections = await self._repository.sections_for_draft(
            tenant_id=actor.tenant_id, draft_version_id=target.draft_version_id
        )
        return build_draft_diff(
            base=base,
            target=target,
            base_sections=base_sections,
            target_sections=target_sections,
        )

    # 1. 输入：调用方传入的 self、actor、draft_version_id。
    # 2. 逻辑：加载持久化或外部数据，并遵守 DraftDiffService 所属的业务约束。
    # 3. 输出：返回签名约定的 DraftVersion；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def _load_authorized_version(
        self, *, actor: AuthorizedActor, draft_version_id: UUID
    ) -> DraftVersion:
        version = await self._repository.draft_for_tenant(
            tenant_id=actor.tenant_id, draft_version_id=draft_version_id
        )
        if version is None:
            raise DraftDiffScopeError("Draft is unavailable in this tenant")
        await self._authorization.require(
            actor,
            Permission.DRAFT_READ,
            ResourceRef(resource_type=ResourceType.CASE, resource_id=version.case_id),
        )
        return version


# 1. 输入：调用方传入的 base、target、base_sections、target_sections。
# 2. 逻辑：组装领域对象或请求数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftDiff；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def build_draft_diff(
    *,
    base: DraftVersion,
    target: DraftVersion,
    base_sections: tuple[DraftSection, ...],
    target_sections: tuple[DraftSection, ...],
) -> DraftDiff:
    """Build a stable content-free change projection from canonical stored sections."""

    base_by_key = _sections_by_key(base_sections)
    target_by_key = _sections_by_key(target_sections)
    sections = tuple(
        _section_diff(
            section_key=section_key,
            base=base_by_key.get(section_key),
            target=target_by_key.get(section_key),
        )
        for section_key in sorted(set(base_by_key) | set(target_by_key))
    )
    return DraftDiff(
        base_draft_version_id=base.draft_version_id,
        target_draft_version_id=target.draft_version_id,
        base_content_hash=base.content_hash,
        target_content_hash=target.content_hash,
        sections=sections,
    )


# 1. 输入：调用方传入的 sections。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, DraftSection]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _sections_by_key(sections: tuple[DraftSection, ...]) -> dict[str, DraftSection]:
    result = {section.section_key: section for section in sections}
    if len(result) != len(sections):
        raise DraftDiffScopeError("Draft has duplicate section keys")
    return result


# 1. 输入：调用方传入的 section_key、base、target。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftSectionDiff；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _section_diff(
    *, section_key: str, base: DraftSection | None, target: DraftSection | None
) -> DraftSectionDiff:
    if base is None:
        assert target is not None
        return DraftSectionDiff(
            section_key=section_key,
            change="added",
            base_text_hash=None,
            target_text_hash=target.text_hash,
            operations=(f"insert:0:0:0:{len(target.canonical_text)}",),
        )
    if target is None:
        return DraftSectionDiff(
            section_key=section_key,
            change="removed",
            base_text_hash=base.text_hash,
            target_text_hash=None,
            operations=(f"delete:0:{len(base.canonical_text)}:0:0",),
        )
    if base.text_hash == target.text_hash and base.canonical_text == target.canonical_text:
        return DraftSectionDiff(
            section_key=section_key,
            change="unchanged",
            base_text_hash=base.text_hash,
            target_text_hash=target.text_hash,
            operations=(),
        )
    return DraftSectionDiff(
        section_key=section_key,
        change="modified",
        base_text_hash=base.text_hash,
        target_text_hash=target.text_hash,
        operations=_operations(base.canonical_text, target.canonical_text),
    )


# 1. 输入：调用方传入的 base_text、target_text。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _operations(base_text: str, target_text: str) -> tuple[str, ...]:
    matcher = SequenceMatcher(a=base_text, b=target_text, autojunk=False)
    return tuple(
        f"{tag}:{base_start}:{base_end}:{target_start}:{target_end}"
        for tag, base_start, base_end, target_start, target_end in matcher.get_opcodes()
        if tag != "equal"
    )
