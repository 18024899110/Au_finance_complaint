"""Deterministic finding classification for stored Draft authority."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import NAMESPACE_URL, UUID, uuid5

from apps.api.app.domain.compliance.severity import apply_severity_floor
from apps.api.app.domain.compliance.types import ComplianceRuleSet, EffectiveFindingPolicy
from packages.schemas.compliance import FindingSeverity
from packages.schemas.runtime_state import DomainObjectRef, DomainObjectType


@dataclass(frozen=True, slots=True)
class DeterministicFinding:
    """A reference-safe finding. No Draft or Evidence plaintext is retained here."""

    finding_type: str
    policy: EffectiveFindingPolicy
    fingerprint: str

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该函数所属的领域职责，并遵守 DeterministicFinding 所属的业务约束。
    # 3. 输出：返回签名约定的 DomainObjectRef；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def reference(self) -> DomainObjectRef:
        return DomainObjectRef(
            object_type=DomainObjectType.COMPLIANCE_FINDING,
            object_id=uuid5(NAMESPACE_URL, f"compliance-finding:{self.fingerprint}"),
            version=1,
            content_hash=self.fingerprint,
        )


# 1. 输入：调用方传入的 draft_version_id、ruleset、finding_types。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[DeterministicFinding, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def classified_findings(
    *,
    draft_version_id: UUID,
    ruleset: ComplianceRuleSet,
    finding_types: Iterable[str],
) -> tuple[DeterministicFinding, ...]:
    """Create stable reference-only findings from deterministic condition codes."""

    findings: list[DeterministicFinding] = []
    for finding_type in sorted(set(finding_types)):
        policy = apply_severity_floor(
            finding_type=finding_type,
            proposed=ruleset.finding_severity_floors.get(finding_type, FindingSeverity.HIGH),
            ruleset=ruleset,
        )
        fingerprint = _finding_fingerprint(
            draft_version_id=draft_version_id,
            ruleset_version=ruleset.ruleset_version,
            ruleset_hash=ruleset.ruleset_hash,
            finding_type=finding_type,
            policy=policy,
        )
        findings.append(
            DeterministicFinding(
                finding_type=finding_type,
                policy=policy,
                fingerprint=fingerprint,
            )
        )
    return tuple(findings)


# 1. 输入：调用方传入的 draft_version_id、ruleset_version、ruleset_hash、finding_type、policy。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def _finding_fingerprint(
    *,
    draft_version_id: UUID,
    ruleset_version: str,
    ruleset_hash: str,
    finding_type: str,
    policy: EffectiveFindingPolicy,
) -> str:
    import hashlib

    value = "|".join(
        (
            str(draft_version_id),
            ruleset_version,
            ruleset_hash,
            finding_type,
            policy.severity.value,
            str(policy.blocking),
            str(policy.reviewable),
            str(policy.hard_block),
        )
    )
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
