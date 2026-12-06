"""Explicit lifecycle transitions for durable export jobs."""

from packages.schemas.drafts import ExportJobStatus


class ExportTransitionError(ValueError):
    """Raised when a job lifecycle change is not permitted."""


_ALLOWED_TARGETS = {
    ExportJobStatus.PENDING: frozenset({ExportJobStatus.PROCESSING, ExportJobStatus.CANCELLED}),
    ExportJobStatus.RETRY_PENDING: frozenset(
        {ExportJobStatus.PROCESSING, ExportJobStatus.CANCELLED}
    ),
    ExportJobStatus.PROCESSING: frozenset(
        {
            ExportJobStatus.RETRY_PENDING,
            ExportJobStatus.COMPLETED,
            ExportJobStatus.FAILED,
            ExportJobStatus.CANCELLED,
            ExportJobStatus.BLOCKED,
        }
    ),
    ExportJobStatus.COMPLETED: frozenset(),
    ExportJobStatus.FAILED: frozenset(),
    ExportJobStatus.CANCELLED: frozenset(),
    ExportJobStatus.BLOCKED: frozenset(),
}


# 1. 输入：调用方传入的 current、target。
# 2. 逻辑：拒绝不满足约束的请求，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def require_export_transition(*, current: ExportJobStatus, target: ExportJobStatus) -> None:
    if target not in _ALLOWED_TARGETS[current]:
        raise ExportTransitionError(f"Export transition {current.value}->{target.value} is not allowed")
