"""Closed transitions for policy and official snapshot technical activation."""

from collections.abc import Mapping
from typing import Final
from uuid import UUID

from packages.schemas.policy_types import PolicyActivationStatus


class IllegalPolicyActivationTransition(ValueError):
    """Raised when technical activation would skip a required governance gate."""


POLICY_ACTIVATION_TRANSITIONS: Final[
    Mapping[PolicyActivationStatus, frozenset[PolicyActivationStatus]]
] = {
    PolicyActivationStatus.LEGACY_REFERENCE: frozenset({PolicyActivationStatus.QUARANTINED}),
    PolicyActivationStatus.QUARANTINED: frozenset({PolicyActivationStatus.PROCESSING}),
    PolicyActivationStatus.PROCESSING: frozenset(
        {
            PolicyActivationStatus.PENDING_REVIEW,
            PolicyActivationStatus.ACTIVATION_FAILED,
            PolicyActivationStatus.QUARANTINED,
        }
    ),
    PolicyActivationStatus.PENDING_REVIEW: frozenset(
        {
            PolicyActivationStatus.PENDING_INDEX,
            PolicyActivationStatus.QUARANTINED,
            PolicyActivationStatus.WITHDRAWN,
        }
    ),
    PolicyActivationStatus.PENDING_INDEX: frozenset(
        {
            PolicyActivationStatus.ACTIVE,
            PolicyActivationStatus.ACTIVATION_FAILED,
            PolicyActivationStatus.WITHDRAWN,
        }
    ),
    PolicyActivationStatus.ACTIVE: frozenset(
        {
            PolicyActivationStatus.SUSPENDED,
            PolicyActivationStatus.WITHDRAWN,
            PolicyActivationStatus.SUPERSEDED,
        }
    ),
    PolicyActivationStatus.ACTIVATION_FAILED: frozenset(
        {
            PolicyActivationStatus.PROCESSING,
            PolicyActivationStatus.WITHDRAWN,
        }
    ),
    PolicyActivationStatus.SUSPENDED: frozenset(
        {PolicyActivationStatus.WITHDRAWN, PolicyActivationStatus.PENDING_REVIEW}
    ),
    PolicyActivationStatus.WITHDRAWN: frozenset(),
    PolicyActivationStatus.SUPERSEDED: frozenset(),
}


# 1. 输入：调用方传入的 current、target、source_version_id、reason_code、verified_source_manifest_id。
# 2. 逻辑：校验并执行状态迁移，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 PolicyActivationStatus；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def transition_policy_activation(
    *,
    current: PolicyActivationStatus,
    target: PolicyActivationStatus,
    source_version_id: UUID,
    reason_code: str,
    verified_source_manifest_id: UUID | None = None,
) -> PolicyActivationStatus:
    """Validate a technical state transition without changing approval truth."""
    if not reason_code.strip():
        raise IllegalPolicyActivationTransition("Policy activation transitions require a reason code")
    if target not in POLICY_ACTIVATION_TRANSITIONS[current]:
        raise IllegalPolicyActivationTransition(
            f"Policy cannot transition from {current} to {target}"
        )
    if target is PolicyActivationStatus.ACTIVE and verified_source_manifest_id is None:
        raise IllegalPolicyActivationTransition(
            "A verified source-index manifest is required before activation"
        )
    if source_version_id is None:
        raise IllegalPolicyActivationTransition("A source version identity is required")
    return target
