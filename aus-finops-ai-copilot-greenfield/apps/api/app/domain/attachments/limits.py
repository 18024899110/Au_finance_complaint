"""Resolve attachment limits without any environment fallback."""

from packages.schemas.attachment_types import AttachmentLimits


class TenantLimitExceedsPlatform(ValueError):
    """A tenant configuration attempted to weaken a platform safety limit."""


PLATFORM_ATTACHMENT_LIMITS = AttachmentLimits()


# 1. 输入：调用方传入的 tenant_candidate。
# 2. 逻辑：解析并确定领域结论，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 AttachmentLimits；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def resolve_attachment_limits(*, tenant_candidate: AttachmentLimits | None) -> AttachmentLimits:
    if tenant_candidate is None:
        return PLATFORM_ATTACHMENT_LIMITS

    for field_name in AttachmentLimits.model_fields:
        if getattr(tenant_candidate, field_name) > getattr(PLATFORM_ATTACHMENT_LIMITS, field_name):
            raise TenantLimitExceedsPlatform(f"{field_name} cannot exceed the platform limit")
    return tenant_candidate
