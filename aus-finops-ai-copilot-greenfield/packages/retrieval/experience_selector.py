"""Deterministic, conservative representative experience selection."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class ExperienceSelectionCandidate:
    version_id: UUID
    rank: int
    outcome_category: str
    material_difference: str
    policy_context: tuple[str, ...]
    applicability_limits: tuple[str, ...]
    sanitized_text: str
    content_hash: str


# 1. 输入：调用方传入的 candidates、maximum。
# 2. 逻辑：从受控候选中选择可用结果，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[ExperienceSelectionCandidate, ...]；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def select_representative_experiences(
    candidates: Iterable[ExperienceSelectionCandidate], *, maximum: int
) -> tuple[ExperienceSelectionCandidate, ...]:
    """Keep unique versions and diversify outcome/difference without outcome targeting."""
    if maximum < 1:
        raise ValueError("maximum must be positive")
    selected: list[ExperienceSelectionCandidate] = []
    seen_versions: set[UUID] = set()
    seen_coverage: set[tuple[str, str]] = set()
    for candidate in sorted(candidates, key=lambda item: (item.rank, str(item.version_id))):
        coverage = (candidate.outcome_category, candidate.material_difference)
        if candidate.version_id in seen_versions or coverage in seen_coverage:
            continue
        selected.append(candidate)
        seen_versions.add(candidate.version_id)
        seen_coverage.add(coverage)
        if len(selected) == maximum:
            break
    return tuple(selected)
