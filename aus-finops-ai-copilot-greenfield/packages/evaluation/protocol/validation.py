"""Pure validation for experiment governance evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel

from packages.evaluation.protocol.contracts import (
    AdjudicationRecord,
    CandidateProvenance,
    DatasetSplitRole,
    EvaluationReportEnvelope,
    ExperimentDatasetManifest,
    ExperimentProtocol,
    HumanLabelRecord,
    ProtocolViolation,
)


# 1. 输入：调用方传入的 model、excluded_field。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def canonical_model_hash(model: BaseModel, excluded_field: str) -> str:
    payload = model.model_dump(mode="json", exclude={excluded_field})
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# 1. 输入：调用方传入的 path。
# 2. 逻辑：加载受控数据集、配置或状态，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExperimentProtocol；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def load_protocol(path: Path) -> ExperimentProtocol:
    """Load a protocol artifact and reject a tampered self-hash."""
    try:
        protocol = ExperimentProtocol.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError("invalid_experiment_protocol") from error
    if canonical_model_hash(protocol, "protocol_hash") != protocol.protocol_hash:
        raise ValueError("protocol_hash_mismatch")
    return protocol


# 1. 输入：调用方传入的 protocol、dataset。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[ProtocolViolation, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def validate_experiment_protocol(
    protocol: ExperimentProtocol, dataset: ExperimentDatasetManifest
) -> tuple[ProtocolViolation, ...]:
    issues: list[ProtocolViolation] = []
    if canonical_model_hash(protocol, "protocol_hash") != protocol.protocol_hash:
        issues.append(ProtocolViolation(reason_code="protocol_hash_mismatch"))
    if canonical_model_hash(dataset, "manifest_hash") != dataset.manifest_hash:
        issues.append(ProtocolViolation(reason_code="dataset_manifest_hash_mismatch"))
    if not dataset.governance_refs:
        issues.append(ProtocolViolation(reason_code="dataset_governance_missing"))
    if protocol.split_manifest_ref.sha256 != dataset.manifest_hash:
        issues.append(ProtocolViolation(reason_code="dataset_manifest_reference_mismatch"))
    group_roles: dict[str, list[DatasetSplitRole]] = defaultdict(list)
    for role in DatasetSplitRole:
        groups = dataset.split_group_hashes.get(role, ())
        if not groups:
            issues.append(ProtocolViolation(reason_code="dataset_split_role_missing", artifact_id=role.value))
        for group_hash in groups:
            group_roles[group_hash].append(role)
    for group_hash, roles in group_roles.items():
        if len(roles) > 1:
            issues.append(ProtocolViolation(reason_code="source_group_cross_split", artifact_id=group_hash))
            if {DatasetSplitRole.TUNING, DatasetSplitRole.LOCKED_HOLDOUT}.issubset(roles):
                issues.append(ProtocolViolation(reason_code="locked_holdout_contaminated", artifact_id=group_hash))
    trial = protocol.trial_policy
    if len(trial.seeds) != trial.repetitions:
        issues.append(ProtocolViolation(reason_code="trial_seed_count_mismatch"))
    if len(set(trial.seeds)) != len(trial.seeds):
        issues.append(ProtocolViolation(reason_code="trial_seeds_not_unique"))
    if not trial.deterministic:
        if trial.pilot_variance_ref is None:
            issues.append(ProtocolViolation(reason_code="stochastic_trial_requires_pilot_variance"))
        if trial.confidence_interval_method is None:
            issues.append(ProtocolViolation(reason_code="stochastic_trial_requires_confidence_interval"))
    if not protocol.labeling_policy.independent_judgment_required:
        issues.append(ProtocolViolation(reason_code="independent_human_judgment_required"))
    if not protocol.latency_policy.measure_cold_path or not protocol.latency_policy.measure_warm_path:
        issues.append(ProtocolViolation(reason_code="latency_requires_cold_and_warm_paths"))
    return tuple(issues)


# 1. 输入：调用方传入的 envelope、protocol。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[ProtocolViolation, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def validate_report_envelope(
    envelope: EvaluationReportEnvelope, protocol: ExperimentProtocol
) -> tuple[ProtocolViolation, ...]:
    issues: list[ProtocolViolation] = []
    if canonical_model_hash(envelope, "report_hash") != envelope.report_hash:
        issues.append(ProtocolViolation(reason_code="report_hash_mismatch", artifact_id=envelope.report_id))
    for gate_id, passed in envelope.hard_gate_results.items():
        if not passed:
            issues.append(ProtocolViolation(reason_code="hard_gate_failed", artifact_id=gate_id))
    for gate_id in set(protocol.hard_gate_ids) - set(envelope.hard_gate_results):
        issues.append(ProtocolViolation(reason_code="hard_gate_result_missing", artifact_id=gate_id))
    if not all(envelope.hard_gate_results.values()) and envelope.disposition != "rejected":
        issues.append(ProtocolViolation(reason_code="hard_gate_failure_requires_rejection"))
    required = set(protocol.selection_policy.eligibility_gate_ids)
    for decision in envelope.candidate_decisions:
        if decision.outcome == "eligible" and not required.issubset(decision.met_eligibility_gate_ids):
            issues.append(ProtocolViolation(reason_code="candidate_eligibility_gates_missing", artifact_id=decision.candidate_id))
        if decision.outcome == "rejected" and not decision.rejection_reason_codes:
            issues.append(ProtocolViolation(reason_code="rejected_candidate_reason_missing", artifact_id=decision.candidate_id))
    return tuple(issues)


# 1. 输入：调用方传入的 labels、provenance、adjudications。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[ProtocolViolation, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def validate_human_label_governance(
    *, labels: Sequence[HumanLabelRecord], provenance: Sequence[CandidateProvenance], adjudications: Sequence[AdjudicationRecord]
) -> tuple[ProtocolViolation, ...]:
    issues: list[ProtocolViolation] = []
    label_ids = {label.label_id for label in labels}
    authors = {item.candidate_id: set(item.contributor_ids) for item in provenance}
    for adjudication in adjudications:
        if not set(adjudication.disputed_label_ids).issubset(label_ids):
            issues.append(ProtocolViolation(reason_code="adjudication_references_unknown_label", artifact_id=adjudication.adjudication_id))
        if len(adjudication.adjudicator_ids) == 1 and set(adjudication.adjudicator_ids) & authors.get(adjudication.candidate_id, set()):
            issues.append(ProtocolViolation(reason_code="candidate_author_cannot_solely_adjudicate", artifact_id=adjudication.adjudication_id))
    return tuple(issues)


# 1. 输入：调用方传入的 schema_path。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _self_test(schema_path: Path) -> None:
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    required = {"protocol_version", "protocol_hash", "hard_gate_ids"}
    if schema.get("title") != "ExperimentProtocol" or not required.issubset(schema.get("required", [])):
        raise ValueError("invalid_experiment_protocol_schema")


# 1. 输入：调用方传入的 argv。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate the governed experiment protocol schema")
    parser.add_argument("--schema", type=Path, required=True)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        _self_test(args.schema)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
