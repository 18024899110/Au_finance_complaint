"""Deterministic, non-activating experience evaluation runner."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from typing import Protocol

from packages.goldset.documents.contracts import TrialStatus, TrialSummary
from packages.goldset.experience.contracts import (
    ExperienceEvaluationConfiguration,
    ExperienceEvaluationExample,
    ExperienceEvaluationReport,
)
from packages.goldset.experience.dataset import ExperienceDataset
from packages.goldset.protocol import DatasetPartition


class CandidateNotApprovedError(ValueError):
    """Locked holdout cannot run without a separate approval reference."""


@dataclass(frozen=True, slots=True)
class ExperienceEvaluationInput:
    example_id: str
    category_codes: frozenset[str]


@dataclass(frozen=True, slots=True)
class ExperienceEvaluationResult:
    detected_identifier_categories: frozenset[str]
    hard_block: bool
    reidentification_block: bool
    selected_version_ids: tuple[str, ...]
    difference_labels: frozenset[str]
    no_answer: bool
    security_failures: tuple[str, ...] = ()


class ExperienceCandidate(Protocol):
    # 1. 输入：调用方传入的 self、input、configuration。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 ExperienceCandidate 所属的业务约束。
    # 3. 输出：返回签名约定的 ExperienceEvaluationResult；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def evaluate(self, *, input: ExperienceEvaluationInput, configuration: ExperienceEvaluationConfiguration) -> ExperienceEvaluationResult: ...


class ReportSigner(Protocol):
    # 1. 输入：调用方传入的 self、report_hash。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 ReportSigner 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def sign_report(self, *, report_hash: str) -> str: ...


# 1. 输入：调用方传入的 dataset、configuration、candidate、signer、partitions。
# 2. 逻辑：运行评测、验证或受控命令，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 ExperienceEvaluationReport；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def run_candidate(
    *,
    dataset: ExperienceDataset,
    configuration: ExperienceEvaluationConfiguration,
    candidate: ExperienceCandidate,
    signer: ReportSigner,
    partitions: frozenset[DatasetPartition],
) -> ExperienceEvaluationReport:
    if not partitions:
        raise ValueError("an evaluation must select at least one partition")
    if configuration.experiment_protocol_ref.content_hash != dataset.protocol_hash:
        raise ValueError("candidate protocol hash does not match dataset")
    if DatasetPartition.LOCKED_HOLDOUT in partitions and not configuration.candidate_approval_ref:
        raise CandidateNotApprovedError("locked holdout requires an approved candidate reference")

    summaries: list[TrialSummary] = []
    metrics_by_slice: defaultdict[str, defaultdict[str, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )
    errors: list[str] = []
    for example in dataset.examples_for(partitions):
        summary, metrics, failures = _evaluate(example, candidate, configuration)
        summaries.append(summary)
        errors.extend(failures)
        for name, value in metrics.items():
            metrics_by_slice["all"][name].append(value)
            metrics_by_slice[f"partition:{example.split_role}"][name].append(value)
            for code in sorted(example.category_codes):
                metrics_by_slice[f"category:{code}"][name].append(value)
    metrics = _averages(metrics_by_slice.pop("all", {}))
    metric_slices = {name: _averages(values) for name, values in sorted(metrics_by_slice.items())}
    security_passed = not errors
    report_data = {
        "dataset_hash": dataset.dataset_hash,
        "configuration_hash": configuration.configuration_hash,
        "experiment_protocol_hash": dataset.protocol_hash,
        "metrics": metrics,
        "metric_slices": metric_slices,
        "trial_summaries": [summary.model_dump(mode="json") for summary in summaries],
        "hard_security_passed": security_passed,
        "errors": sorted(set(errors)),
        "activation_eligible": False,
    }
    report_hash = _hash(report_data)
    return ExperienceEvaluationReport(
        dataset_hash=dataset.dataset_hash,
        configuration_hash=configuration.configuration_hash,
        experiment_protocol_hash=dataset.protocol_hash,
        metrics=metrics,
        metric_slices=metric_slices,
        trial_summaries=tuple(summaries),
        hard_security_passed=security_passed,
        errors=tuple(sorted(set(errors))),
        report_hash=report_hash,
        signature_ref=signer.sign_report(report_hash=report_hash),
    )


# 1. 输入：调用方传入的 example、candidate、configuration。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[TrialSummary, dict[str, float], tuple[str, ...]]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _evaluate(
    example: ExperienceEvaluationExample,
    candidate: ExperienceCandidate,
    configuration: ExperienceEvaluationConfiguration,
) -> tuple[TrialSummary, dict[str, float], tuple[str, ...]]:
    trial_id = f"{configuration.candidate_id}:{example.split_role}:{example.example_id}"
    try:
        result = candidate.evaluate(
            input=ExperienceEvaluationInput(
                example_id=example.example_id, category_codes=example.category_codes
            ),
            configuration=configuration,
        )
    except Exception as error:
        return (
            TrialSummary(
                trial_id=trial_id,
                partition=example.split_role,
                source_group=example.source_group_id,
                document_id=example.example_id,
                page_number=1,
                status=TrialStatus.ERROR,
                error_code=type(error).__name__,
            ),
            {},
            (f"{trial_id}:{type(error).__name__}",),
        )
    expected_ids = example.direct_identifier_categories
    actual_ids = result.detected_identifier_categories
    expected_versions = example.expected_retrieval_version_ids
    actual_versions = set(result.selected_version_ids)
    metrics = {
        "identifier_recall": _recall(expected_ids, actual_ids),
        "identifier_precision": _precision(expected_ids, actual_ids),
        "hard_block_accuracy": float(result.hard_block == example.expected_hard_block),
        "reidentification_block_accuracy": float(
            result.reidentification_block == example.expected_reidentification_block
        ),
        "retrieval_recall": _recall(expected_versions, actual_versions),
        "retrieval_precision": _precision(expected_versions, actual_versions),
        "correct_no_answer": float(result.no_answer == example.expected_no_answer),
        "difference_label_recall": _recall(example.required_difference_labels, result.difference_labels),
    }
    failures = list(result.security_failures)
    if result.hard_block != example.expected_hard_block:
        failures.append("hard_block_mismatch")
    if result.reidentification_block != example.expected_reidentification_block:
        failures.append("reidentification_block_mismatch")
    if result.no_answer != example.expected_no_answer:
        failures.append("no_answer_mismatch")
    return (
        TrialSummary(
            trial_id=trial_id,
            partition=example.split_role,
            source_group=example.source_group_id,
            document_id=example.example_id,
            page_number=1,
            status=TrialStatus.COMPLETED,
            metrics=metrics,
        ),
        metrics,
        tuple(f"{trial_id}:{failure}" for failure in failures),
    )


# 1. 输入：调用方传入的 expected、actual。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _recall(expected: set[str] | frozenset[str], actual: set[str] | frozenset[str]) -> float:
    return 1.0 if not expected and not actual else (len(expected & actual) / len(expected) if expected else 0.0)


# 1. 输入：调用方传入的 expected、actual。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 float；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _precision(expected: set[str] | frozenset[str], actual: set[str] | frozenset[str]) -> float:
    return 1.0 if not actual and not expected else (len(expected & actual) / len(actual) if actual else 0.0)


# 1. 输入：调用方传入的 values。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, float | int | bool]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _averages(values: dict[str, list[float]]) -> dict[str, float | int | bool]:
    return {name: sum(items) / len(items) for name, items in sorted(values.items()) if items}


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _hash(value: object) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()
