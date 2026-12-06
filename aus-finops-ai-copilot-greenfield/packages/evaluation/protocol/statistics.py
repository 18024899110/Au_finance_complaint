"""Deterministic metric aggregation for pre-registered trial results."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from packages.evaluation.protocol.contracts import TrialSummary


# 1. 输入：调用方传入的 metric_id、slice_id、values。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 TrialSummary；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def summarize_deterministic_trials(metric_id: str, slice_id: str, values: Sequence[float]) -> TrialSummary:
    if not values:
        raise ValueError("trial_values_required")
    estimate = sum(Decimal(str(value)) for value in values) / Decimal(len(values))
    return TrialSummary(
        metric_id=metric_id,
        slice_id=slice_id,
        sample_count=len(values),
        estimate=float(estimate),
        error_count=0,
        missing_row_count=0,
    )
