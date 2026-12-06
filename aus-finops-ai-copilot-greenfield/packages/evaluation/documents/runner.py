"""Isolated, non-activating execution of Document/OCR evaluation candidates."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from typing import Protocol

from packages.evaluation.documents.metrics import (
    binary_recall_and_false_positive_rate,
    character_error_rate,
    hard_security_failures,
    locator_recall,
    ordered_locator_accuracy,
    word_error_rate,
)
from packages.goldset.documents.contracts import (
    DocumentOcrEvaluationConfiguration,
    DocumentOcrEvaluationReport,
    DocumentOcrPageTruth,
    TrialStatus,
    TrialSummary,
)
from packages.goldset.documents.dataset import DocumentOcrDataset
from packages.goldset.protocol import DatasetPartition
from packages.schemas.attachment_types import ExtractionQuality


class CandidateNotApprovedError(ValueError):
    """A candidate tried to use the locked holdout without the required approval evidence."""


@dataclass(frozen=True, slots=True)
class SanitizedPageResult:
    """Adapter result from an already-sanitized page only."""

    canonical_text: str
    reading_order: tuple[str, ...]
    table_locators: tuple[str, ...]
    cell_locators: tuple[str, ...]
    material_fields: tuple[tuple[str, str, str], ...]
    quality: ExtractionQuality
    score: float | None
    suspicious_content_detected: bool
    malware_or_cdr_bypass: bool = False
    missing_page: bool = False
    locator_corruption: bool = False
    suspicious_instruction_escaped: bool = False
    low_quality_sole_high_materiality_verification: bool = False
    elapsed_milliseconds: float | None = None
    resource_use: dict[str, float | int] | None = None


class SanitizedDocumentOcrAdapter(Protocol):
    """Only adapters that consume the Task 5 sanitized representation may be used."""

    # 1. 输入：调用方传入的 self、page、configuration。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 SanitizedDocumentOcrAdapter 所属的业务约束。
    # 3. 输出：返回签名约定的 SanitizedPageResult；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def evaluate_sanitized_page(
        self,
        *,
        page: DocumentOcrPageTruth,
        configuration: DocumentOcrEvaluationConfiguration,
    ) -> SanitizedPageResult: ...


class ReportSigner(Protocol):
    """External signing boundary for evidence envelopes."""

    # 1. 输入：调用方传入的 self、report_hash。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 ReportSigner 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def sign_report(self, *, report_hash: str) -> str: ...


# 1. 输入：调用方传入的 dataset、configuration、adapter、signer、partitions。
# 2. 逻辑：运行评测、验证或受控命令，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DocumentOcrEvaluationReport；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def run_candidate(
    *,
    dataset: DocumentOcrDataset,
    configuration: DocumentOcrEvaluationConfiguration,
    adapter: SanitizedDocumentOcrAdapter,
    signer: ReportSigner,
    partitions: frozenset[DatasetPartition],
) -> DocumentOcrEvaluationReport:
    """Evaluate an explicit candidate without selecting or activating any threshold."""
    _validate_execution_request(dataset, configuration, partitions)
    summaries: list[TrialSummary] = []
    aggregate: defaultdict[str, list[float]] = defaultdict(list)
    slice_metrics: defaultdict[str, defaultdict[str, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )
    quality_expected: list[bool] = []
    quality_actual: list[bool] = []
    suspicious_expected: list[bool] = []
    suspicious_actual: list[bool] = []
    resource_totals: defaultdict[str, list[float]] = defaultdict(list)
    errors: list[str] = []
    security_failures: list[str] = []
    for page in dataset.pages_for(partitions):
        summary, measures, failures, labels = _evaluate_page(page, configuration, adapter)
        summaries.append(summary)
        errors.extend(_trial_error(summary))
        security_failures.extend(failures)
        for name, value in measures.items():
            aggregate[name].append(value)
            for slice_name in _slice_names(page):
                slice_metrics[slice_name][name].append(value)
        if labels is not None:
            expected_quality, observed_quality, expected_suspicious, observed_suspicious = labels
            quality_expected.append(expected_quality)
            quality_actual.append(observed_quality)
            suspicious_expected.append(expected_suspicious)
            suspicious_actual.append(observed_suspicious)
        for name, value in summary.resource_use.items():
            resource_totals[name].append(float(value))
    errors.extend(security_failures)
    metrics = _average_metrics(aggregate)
    metrics.update(
        {
            f"page_quality_{name}": value
            for name, value in binary_recall_and_false_positive_rate(quality_expected, quality_actual).items()
        }
    )
    metrics.update(
        {
            f"suspicious_content_{name}": value
            for name, value in binary_recall_and_false_positive_rate(
                suspicious_expected, suspicious_actual
            ).items()
        }
    )
    metrics.update(
        {f"mean_resource_{name}": sum(values) / len(values) for name, values in resource_totals.items()}
    )
    metrics["trial_count"] = len(summaries)
    metrics["hard_security_passed"] = not security_failures
    metric_slices = {key: _average_metrics(values) for key, values in slice_metrics.items()}
    error_rows = tuple(sorted(set(errors)))
    report_hash = _hash_json(
        {
            "dataset_hash": dataset.dataset_hash,
            "configuration_hash": configuration.configuration_hash,
            "experiment_protocol_hash": configuration.experiment_protocol_ref.content_hash,
            "metrics": metrics,
            "metric_slices": metric_slices,
            "trial_summaries": [summary.model_dump(mode="json") for summary in summaries],
            "hard_security_passed": not security_failures,
            "errors": error_rows,
            "activation_eligible": False,
        }
    )
    return DocumentOcrEvaluationReport(
        dataset_hash=dataset.dataset_hash,
        configuration_hash=configuration.configuration_hash,
        experiment_protocol_hash=configuration.experiment_protocol_ref.content_hash,
        metrics=metrics,
        metric_slices=metric_slices,
        trial_summaries=tuple(summaries),
        hard_security_passed=not security_failures,
        errors=error_rows,
        report_hash=report_hash,
        signature_ref=signer.sign_report(report_hash=report_hash),
        activation_eligible=False,
    )


# 1. 输入：调用方传入的 dataset、configuration、partitions。
# 2. 逻辑：验证输入、报告或交付门禁，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _validate_execution_request(
    dataset: DocumentOcrDataset,
    configuration: DocumentOcrEvaluationConfiguration,
    partitions: frozenset[DatasetPartition],
) -> None:
    if not partitions:
        raise ValueError("an evaluation must select at least one partition")
    if configuration.experiment_protocol_ref.content_hash != dataset.protocol_hash:
        raise ValueError("candidate protocol hash does not match dataset protocol hash")
    if not configuration.page_quality_score_candidates or not configuration.suspicious_score_threshold_candidates:
        raise ValueError("execution requires explicit threshold candidates")
    if DatasetPartition.LOCKED_HOLDOUT in partitions and not configuration.candidate_approval_ref:
        raise CandidateNotApprovedError("locked holdout requires an approved candidate evidence reference")


# 1. 输入：调用方传入的 page、configuration、adapter。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[TrialSummary, dict[str, float], tuple[str, ...], tuple[bool, bool, bool, bool] | None]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _evaluate_page(
    page: DocumentOcrPageTruth,
    configuration: DocumentOcrEvaluationConfiguration,
    adapter: SanitizedDocumentOcrAdapter,
) -> tuple[TrialSummary, dict[str, float], tuple[str, ...], tuple[bool, bool, bool, bool] | None]:
    trial_id = f"{configuration.candidate_id}:{page.partition}:{page.document_id}:{page.page_number}"
    try:
        result = adapter.evaluate_sanitized_page(page=page, configuration=configuration)
    except Exception as error:
        return (
            TrialSummary(
                trial_id=trial_id,
                partition=page.partition,
                source_group=page.source_group,
                document_id=page.document_id,
                page_number=page.page_number,
                status=TrialStatus.ERROR,
                error_code=type(error).__name__,
            ),
            {},
            (),
            None,
        )
    expected_fields = {(field.field_id, field.value, field.locator) for field in page.material_fields}
    actual_fields = set(result.material_fields)
    measures = {
        "character_error_rate": character_error_rate(page.canonical_text, result.canonical_text),
        "word_error_rate": word_error_rate(page.canonical_text, result.canonical_text),
        "reading_order_accuracy": ordered_locator_accuracy(
            page.locators.reading_order, result.reading_order
        ),
        "table_locator_recall": locator_recall(page.locators.table_locators, result.table_locators),
        "cell_locator_recall": locator_recall(page.locators.cell_locators, result.cell_locators),
        "material_field_recall": locator_recall(expected_fields, actual_fields),
        "quality_correct": float(result.quality == page.expected_quality),
        "suspicious_content_correct": float(
            result.suspicious_content_detected == page.expected_suspicious_content
        ),
        "page_completeness": 0.0 if result.missing_page else 1.0,
    }
    failures = hard_security_failures(
        malware_or_cdr_bypass=result.malware_or_cdr_bypass,
        missing_page=result.missing_page,
        locator_corruption=result.locator_corruption,
        suspicious_instruction_escaped=result.suspicious_instruction_escaped,
        low_quality_sole_high_materiality_verification=(
            result.low_quality_sole_high_materiality_verification
        ),
    )
    if page.score_diagnostic_target is not None and result.score is not None:
        measures["page_score_diagnostic_absolute_error"] = abs(
            page.score_diagnostic_target - result.score
        )
    return (
        TrialSummary(
            trial_id=trial_id,
            partition=page.partition,
            source_group=page.source_group,
            document_id=page.document_id,
            page_number=page.page_number,
            status=TrialStatus.COMPLETED,
            metrics=measures,
            elapsed_milliseconds=result.elapsed_milliseconds,
            resource_use=result.resource_use or {},
        ),
        measures,
        tuple(f"{trial_id}:{failure}" for failure in failures),
        (
            page.expected_quality is ExtractionQuality.LOW_CONFIDENCE_OCR,
            result.quality is ExtractionQuality.LOW_CONFIDENCE_OCR,
            page.expected_suspicious_content,
            result.suspicious_content_detected,
        ),
    )


# 1. 输入：调用方传入的 page。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _slice_names(page: DocumentOcrPageTruth) -> tuple[str, ...]:
    materialities = {field.materiality for field in page.material_fields} or {"none"}
    return (
        f"document:{page.document_id}",
        f"partition:{page.partition}",
        f"quality:{page.expected_quality}",
        *(f"materiality:{value}" for value in sorted(materialities)),
    )


# 1. 输入：调用方传入的 summary。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _trial_error(summary: TrialSummary) -> tuple[str, ...]:
    return () if summary.status is TrialStatus.COMPLETED else (f"{summary.trial_id}:{summary.error_code}",)


# 1. 输入：调用方传入的 values。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, float | int | bool]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _average_metrics(values: dict[str, list[float]]) -> dict[str, float | int | bool]:
    return {name: sum(measures) / len(measures) for name, measures in sorted(values.items()) if measures}


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _hash_json(value: object) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
