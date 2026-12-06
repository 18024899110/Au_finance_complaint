"""Policy approval separation rules that accept only trusted identities."""

from uuid import UUID

from packages.schemas.policy_types import OfficialSnapshotDecision, PolicyActivationStatus


class PolicyApprovalDenied(ValueError):
    """Raised when a policy approval or reprocessing rule is violated."""


# 1. 输入：调用方传入的 uploader_id、reviewer_id。
# 2. 逻辑：拒绝不满足约束的请求，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def require_independent_policy_approval(*, uploader_id: UUID, reviewer_id: UUID) -> None:
    if uploader_id == reviewer_id:
        raise PolicyApprovalDenied("A policy uploader cannot approve their own version")


# 1. 输入：调用方传入的 current。
# 2. 逻辑：拒绝不满足约束的请求，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def require_legacy_reprocess(*, current: PolicyActivationStatus) -> None:
    if current is not PolicyActivationStatus.LEGACY_REFERENCE:
        raise PolicyApprovalDenied("Only quarantined legacy policy references may be reprocessed")


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 OfficialSnapshotDecision；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def decide_official_snapshot_automation() -> OfficialSnapshotDecision:
    """V1 keeps all changed official bodies under human review by design."""
    return OfficialSnapshotDecision.MANUAL_REVIEW_REQUIRED
