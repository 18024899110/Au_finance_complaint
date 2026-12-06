"""Validation for experiments that select currently unapproved parameters."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class DatasetPartition(StrEnum):
    DEVELOPMENT = "development"
    LOCKED_HOLDOUT = "locked_holdout"
    HARD_SAFETY = "hard_safety"
    CAPACITY = "capacity"
    BUSINESS_UAT = "business_uat"


@dataclass(frozen=True, slots=True)
class DatasetManifest:
    partition: DatasetPartition
    version: str
    governance_basis: str
    source_groups: frozenset[str]
    file_hash: str
    random_seed: int
    approval_expires_at: str


@dataclass(frozen=True, slots=True)
class ExperimentProtocol:
    protocol_version: str
    capability: str
    parameter_keys: tuple[str, ...]
    candidate_space: dict[str, tuple[str, ...]]
    primary_metrics: tuple[str, ...]
    secondary_metrics: tuple[str, ...]
    hard_safety_gates: tuple[str, ...]
    business_slices: tuple[str, ...]
    stopping_rule: str
    tie_break_rule: str
    approver_role: str
    datasets: tuple[DatasetManifest, ...]
    deterministic: bool
    repetition_plan: str | None
    latency_plan: str | None


class ProtocolValidationError(ValueError):
    """An experiment cannot run until its registered protocol is complete."""


# 1. 输入：调用方传入的 protocol。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def validate_protocol(protocol: ExperimentProtocol) -> None:
    """Reject incomplete protocols and source leakage before an experiment can start."""
    required_text = {
        "protocol_version": protocol.protocol_version,
        "capability": protocol.capability,
        "stopping_rule": protocol.stopping_rule,
        "tie_break_rule": protocol.tie_break_rule,
        "approver_role": protocol.approver_role,
    }
    missing = [name for name, value in required_text.items() if not value.strip()]
    if missing:
        raise ProtocolValidationError(f"Missing protocol fields: {', '.join(missing)}")
    if not protocol.parameter_keys or not protocol.candidate_space:
        raise ProtocolValidationError("Parameter keys and candidate space are required")
    if set(protocol.parameter_keys) != set(protocol.candidate_space):
        raise ProtocolValidationError("Candidate space must exactly match registered parameter keys")
    if not protocol.primary_metrics or not protocol.hard_safety_gates or not protocol.business_slices:
        raise ProtocolValidationError("Metrics, hard safety gates and business slices are required")

    manifests = {manifest.partition: manifest for manifest in protocol.datasets}
    required_partitions = {
        DatasetPartition.DEVELOPMENT,
        DatasetPartition.LOCKED_HOLDOUT,
        DatasetPartition.HARD_SAFETY,
        DatasetPartition.CAPACITY,
        DatasetPartition.BUSINESS_UAT,
    }
    if set(manifests) != required_partitions:
        raise ProtocolValidationError("Each required dataset partition must have one manifest")
    if any(not manifest.source_groups or not manifest.file_hash for manifest in manifests.values()):
        raise ProtocolValidationError("Dataset manifests require source groups and a file hash")
    _reject_source_group_leakage(manifests)
    if not protocol.deterministic and not protocol.repetition_plan:
        raise ProtocolValidationError("Non-deterministic experiments require a repetition plan")
    if not protocol.latency_plan:
        raise ProtocolValidationError("Latency and capacity measurement plan is required")


# 1. 输入：调用方传入的 manifests。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _reject_source_group_leakage(manifests: dict[DatasetPartition, DatasetManifest]) -> None:
    for left, left_manifest in manifests.items():
        for right, right_manifest in manifests.items():
            if left.value >= right.value:
                continue
            overlap = left_manifest.source_groups & right_manifest.source_groups
            if overlap:
                labels = ", ".join(sorted(overlap))
                raise ProtocolValidationError(
                    f"Source groups cannot span dataset partitions: {labels}"
                )
