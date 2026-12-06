"""Persist minimized immutable source snapshots without copying raw Case materials."""

from __future__ import annotations

import hashlib
import json
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.experience_operations import ExperienceSourceSnapshotItem
from apps.api.app.models.historical_experience import ExperienceSourceSnapshot
from apps.api.app.repositories.historical_experience_repository import (
    HistoricalExperienceRepository,
)
from packages.schemas.experience import ExperienceSourceSnapshotRef, MinimizedExperienceInput


class SourceSnapshotItemInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    item_kind: str = Field(pattern=r"^(case|evidence|draft|compliance|policy)$")
    referenced_object_id: UUID
    referenced_version: int = Field(ge=1)
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class SourceSnapshotCreateRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tenant_id: UUID
    source_case_relation_ref: str = Field(min_length=32, max_length=128)
    source_case_version: int = Field(ge=1)
    approved_draft_version_id: UUID
    draft_content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    compliance_evaluation_id: UUID
    approval_decision_id: UUID
    minimized_input: MinimizedExperienceInput
    items: tuple[SourceSnapshotItemInput, ...] = Field(min_length=1)


class ExperienceSourceSnapshotService:
    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 ExperienceSourceSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repository = HistoricalExperienceRepository(session)

    # 1. 输入：调用方传入的 self、request。
    # 2. 逻辑：创建新的领域记录，并遵守 ExperienceSourceSnapshotService 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceSourceSnapshotRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def create(self, *, request: SourceSnapshotCreateRequest) -> ExperienceSourceSnapshotRef:
        snapshot_hash = _snapshot_hash(request)
        existing = await self._repository.snapshot_by_hash(
            tenant_id=request.tenant_id, snapshot_hash=snapshot_hash
        )
        if existing is not None:
            return _ref(existing)
        snapshot = ExperienceSourceSnapshot(
            snapshot_id=request.minimized_input.snapshot_id,
            tenant_id=request.tenant_id,
            source_case_relation_ref=request.source_case_relation_ref,
            source_case_version=request.source_case_version,
            approved_draft_version_id=request.approved_draft_version_id,
            draft_content_hash=request.draft_content_hash,
            compliance_evaluation_id=request.compliance_evaluation_id,
            approval_decision_id=request.approval_decision_id,
            minimized_projection=request.minimized_input.model_dump(mode="json"),
            snapshot_hash=snapshot_hash,
        )
        self._repository.add_snapshot(snapshot)
        self._session.add_all(
            ExperienceSourceSnapshotItem(
                tenant_id=request.tenant_id,
                snapshot_id=snapshot.snapshot_id,
                item_kind=item.item_kind,
                referenced_object_id=item.referenced_object_id,
                referenced_version=item.referenced_version,
                content_hash=item.content_hash,
            )
            for item in request.items
        )
        await self._session.flush()
        return _ref(snapshot)


# 1. 输入：调用方传入的 request。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _snapshot_hash(request: SourceSnapshotCreateRequest) -> str:
    payload = request.model_dump(mode="json", exclude={"minimized_input": {"snapshot_id"}})
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


# 1. 输入：调用方传入的 snapshot。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExperienceSourceSnapshotRef；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _ref(snapshot: ExperienceSourceSnapshot) -> ExperienceSourceSnapshotRef:
    return ExperienceSourceSnapshotRef(
        snapshot_id=snapshot.snapshot_id,
        snapshot_hash=snapshot.snapshot_hash,
        source_case_version=snapshot.source_case_version,
        approved_draft_version_id=snapshot.approved_draft_version_id,
        draft_content_hash=snapshot.draft_content_hash,
        compliance_evaluation_id=snapshot.compliance_evaluation_id,
        approval_decision_id=snapshot.approval_decision_id,
    )
