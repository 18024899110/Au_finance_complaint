"""Severity floors that cannot be weakened by a rule-set or model proposal."""

from __future__ import annotations

from apps.api.app.domain.compliance.types import ComplianceRuleSet, EffectiveFindingPolicy
from packages.schemas.compliance import FindingSeverity

_SEVERITY_RANK = {
    FindingSeverity.LOW: 0,
    FindingSeverity.MEDIUM: 1,
    FindingSeverity.HIGH: 2,
    FindingSeverity.CRITICAL: 3,
}


# 1. 输入：调用方传入的 finding_type、proposed、ruleset。
# 2. 逻辑：应用既定领域规则，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 EffectiveFindingPolicy；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def apply_severity_floor(
    *,
    finding_type: str,
    proposed: FindingSeverity,
    ruleset: ComplianceRuleSet,
) -> EffectiveFindingPolicy:
    """Return the least permissive policy compatible with an approved rule set.

    A missing type is never interpreted as a harmless warning.  Critical and explicit hard-block
    findings are irreversible within this layer, regardless of configuration or model output.
    """

    configured_floor = ruleset.finding_severity_floors.get(finding_type)
    if configured_floor is None:
        return EffectiveFindingPolicy(
            severity=FindingSeverity.HIGH,
            blocking=True,
            reviewable=False,
            hard_block=True,
        )

    hard_block = (
        finding_type in ruleset.hard_block_finding_types
        or proposed is FindingSeverity.CRITICAL
        or configured_floor is FindingSeverity.CRITICAL
    )
    severity = _higher_severity(proposed, configured_floor)
    if hard_block:
        return EffectiveFindingPolicy(
            severity=FindingSeverity.CRITICAL,
            blocking=True,
            reviewable=False,
            hard_block=True,
        )

    reviewable = finding_type in ruleset.reviewable_finding_types
    if severity is FindingSeverity.LOW:
        return EffectiveFindingPolicy(
            severity=severity,
            blocking=False,
            reviewable=reviewable,
            hard_block=False,
        )
    if severity is FindingSeverity.MEDIUM:
        return EffectiveFindingPolicy(
            severity=severity,
            blocking=not reviewable,
            reviewable=reviewable,
            hard_block=False,
        )
    return EffectiveFindingPolicy(
        severity=severity,
        blocking=True,
        reviewable=reviewable,
        hard_block=False,
    )


# 1. 输入：调用方传入的 left、right。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 FindingSeverity；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _higher_severity(left: FindingSeverity, right: FindingSeverity) -> FindingSeverity:
    return left if _SEVERITY_RANK[left] >= _SEVERITY_RANK[right] else right
