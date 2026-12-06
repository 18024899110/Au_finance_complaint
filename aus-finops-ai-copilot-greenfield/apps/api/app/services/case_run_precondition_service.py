"""Deterministic admission checks for Case runs."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.app.models.attachment import CaseAttachment


class CaseRunBlockerCode(StrEnum):
    ATTACHMENT_PROCESSING = "attachment_processing"
    ATTACHMENT_QUARANTINED = "attachment_quarantined"
    ATTACHMENT_FAILED = "attachment_failed"
    ATTACHMENT_LEGACY_REFERENCE = "attachment_legacy_reference"
    ATTACHMENT_NOT_READY = "attachment_not_ready"


@dataclass(frozen=True, slots=True)
class CaseRunBlocker:
    code: CaseRunBlockerCode
    attachment_id: UUID
    processing_status: str


@dataclass(frozen=True, slots=True)
class CaseRunPreconditionResult:
    blockers: tuple[CaseRunBlocker, ...]

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：判断目标是否满足状态条件，并遵守 CaseRunPreconditionResult 所属的业务约束。
    # 3. 输出：返回签名约定的 bool；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @property
    def is_satisfied(self) -> bool:
        return not self.blockers


class CaseRunPreconditionsFailed(RuntimeError):
    # 1. 输入：调用方传入的 self、result。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 CaseRunPreconditionsFailed 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, result: CaseRunPreconditionResult) -> None:
        super().__init__("Case attachments are not ready for a Run")
        self.result = result


class CaseRunPreconditionService:
    """Allow a Run only when every active attachment is usable.

    Configuration and retrieval-health checks are added with their authoritative Plan 04 providers.
    This service deliberately has no front-end dependency: it is the backend admission boundary.
    """

    # 1. 输入：调用方传入的 self、session。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 CaseRunPreconditionService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # 1. 输入：调用方传入的 self、tenant_id、case_id。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 CaseRunPreconditionService 所属的业务约束。
    # 3. 输出：返回签名约定的 CaseRunPreconditionResult；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def evaluate(self, *, tenant_id: UUID, case_id: UUID) -> CaseRunPreconditionResult:
        attachments = await self._session.scalars(
            select(CaseAttachment)
            .where(
                CaseAttachment.tenant_id == tenant_id,
                CaseAttachment.case_id == case_id,
                CaseAttachment.lifecycle_status == "active",
            )
            .order_by(CaseAttachment.created_at, CaseAttachment.attachment_id)
        )
        blockers = tuple(
            blocker
            for attachment in attachments
            if (blocker := _blocker_for(attachment)) is not None
        )
        return CaseRunPreconditionResult(blockers=blockers)

    # 1. 输入：调用方传入的 self、tenant_id、case_id。
    # 2. 逻辑：拒绝不满足约束的请求，并遵守 CaseRunPreconditionService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    async def require_satisfied(self, *, tenant_id: UUID, case_id: UUID) -> None:
        result = await self.evaluate(tenant_id=tenant_id, case_id=case_id)
        if not result.is_satisfied:
            raise CaseRunPreconditionsFailed(result)


# 1. 输入：调用方传入的 attachment。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 CaseRunBlocker | None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _blocker_for(attachment: CaseAttachment) -> CaseRunBlocker | None:
    status = attachment.processing_status
    if status in {"ready", "ready_with_warning"}:
        return None
    if status in {"uploaded", "scanning", "parsing", "ocr", "indexing"}:
        code = CaseRunBlockerCode.ATTACHMENT_PROCESSING
    elif status == "quarantined":
        code = CaseRunBlockerCode.ATTACHMENT_QUARANTINED
    elif status == "failed":
        code = CaseRunBlockerCode.ATTACHMENT_FAILED
    elif status == "legacy_reference":
        code = CaseRunBlockerCode.ATTACHMENT_LEGACY_REFERENCE
    else:
        code = CaseRunBlockerCode.ATTACHMENT_NOT_READY
    return CaseRunBlocker(
        code=code,
        attachment_id=attachment.attachment_id,
        processing_status=status,
    )
