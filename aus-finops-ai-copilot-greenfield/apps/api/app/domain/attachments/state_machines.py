"""Closed transitions for attachment processing."""

from collections.abc import Mapping
from typing import Final

from packages.schemas.attachment_types import AttachmentProcessingStatus


class IllegalAttachmentTransition(ValueError):
    """Raised when attachment processing skips a required safety stage."""


ATTACHMENT_TRANSITIONS: Final[
    Mapping[AttachmentProcessingStatus, frozenset[AttachmentProcessingStatus]]
] = {
    AttachmentProcessingStatus.LEGACY_REFERENCE: frozenset(),
    AttachmentProcessingStatus.UPLOADED: frozenset({AttachmentProcessingStatus.SCANNING}),
    AttachmentProcessingStatus.SCANNING: frozenset(
        {
            AttachmentProcessingStatus.PARSING,
            AttachmentProcessingStatus.QUARANTINED,
            AttachmentProcessingStatus.FAILED,
        }
    ),
    AttachmentProcessingStatus.PARSING: frozenset(
        {
            AttachmentProcessingStatus.OCR,
            AttachmentProcessingStatus.INDEXING,
            AttachmentProcessingStatus.QUARANTINED,
            AttachmentProcessingStatus.FAILED,
        }
    ),
    AttachmentProcessingStatus.OCR: frozenset(
        {
            AttachmentProcessingStatus.INDEXING,
            AttachmentProcessingStatus.QUARANTINED,
            AttachmentProcessingStatus.FAILED,
        }
    ),
    AttachmentProcessingStatus.INDEXING: frozenset(
        {
            AttachmentProcessingStatus.READY,
            AttachmentProcessingStatus.READY_WITH_WARNING,
            AttachmentProcessingStatus.QUARANTINED,
            AttachmentProcessingStatus.FAILED,
        }
    ),
    AttachmentProcessingStatus.QUARANTINED: frozenset({AttachmentProcessingStatus.SCANNING}),
    AttachmentProcessingStatus.FAILED: frozenset(),
    AttachmentProcessingStatus.READY: frozenset(),
    AttachmentProcessingStatus.READY_WITH_WARNING: frozenset(),
}


# 1. 输入：调用方传入的 current、target、reason_code。
# 2. 逻辑：校验并执行状态迁移，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AttachmentProcessingStatus；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def transition_attachment(
    *,
    current: AttachmentProcessingStatus,
    target: AttachmentProcessingStatus,
    reason_code: str,
) -> AttachmentProcessingStatus:
    if not reason_code.strip():
        raise IllegalAttachmentTransition("Attachment transitions require a reason code")
    if target not in ATTACHMENT_TRANSITIONS[current]:
        raise IllegalAttachmentTransition(f"Attachment cannot transition from {current} to {target}")
    return target
