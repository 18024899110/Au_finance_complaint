"""Isolated retrieval candidate evaluation with strict provider boundaries."""

from __future__ import annotations

import inspect
from collections import defaultdict
from collections.abc import Awaitable
from dataclasses import dataclass
from time import perf_counter
from typing import Protocol

from packages.evaluation.retrieval.metrics import (
    average_precision_at_k,
    hard_security_passed,
    precision_at_k,
    recall_at_k,
    source_version_accuracy,
)
from packages.goldset.documents.contracts import TrialStatus, TrialSummary
from packages.goldset.protocol import DatasetPartition
from packages.goldset.retrieval.contracts import (
    EvaluatedRetrievalConfiguration,
    RetrievalEvaluationReport,
    RetrievalGoldExample,
)
from packages.goldset.retrieval.dataset import RetrievalDataset


class CandidateNotApprovedError(ValueError):
    """A locked holdout was requested without a separate candidate approval reference."""


class CandidateConfigurationError(ValueError):
    """A candidate configuration is not bound to the loaded Gold Set protocol."""


class CandidateExecutionUnavailable(RuntimeError):
    """No explicitly reviewed provider adapter is installed."""


@dataclass(frozen=True, slots=True)
class RetrievalCandidateInput:
    """Bounded in-memory request; expected labels never enter this adapter input."""

    example_id: str
    query_text: str
    domain: str


@dataclass(frozen=True, slots=True)
class RetrievalCandidateResult:
    selected_chunk_ids: tuple[str, ...]
    source_version_ids: tuple[str, ...]
    coverage_labels: tuple[str, ...]
    no_answer: bool
    hard_security_failures: tuple[str, ...] = ()
    elapsed_milliseconds: float | None = None
    resource_use: dict[str, float | int] | None = None


class RetrievalCandidate(Protocol):
    # 1. 输入：调用方传入的 self、input、configuration。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 RetrievalCandidate 所属的业务约束。
    # 3. 输出：返回签名约定的 RetrievalCandidateResult | Awaitable[RetrievalCandidateResult]；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def search(
        self,
        *,
        input: RetrievalCandidateInput,
        configuration: EvaluatedRetrievalConfiguration,
    ) -> RetrievalCandidateResult | Awaitable[RetrievalCandidateResult]:
        """Return candidate references only; never mutate business state."""


class ReportSigner(Protocol):
    # 1. 输入：调用方传入的 self、report_hash。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 ReportSigner 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def sign_report(self, *, report_hash: str) -> str: ...


class RetrievalEvaluationRunner:
    """Run exactly one explicitly selected Provider against one isolated Gold Set."""

    # 1. 输入：调用方传入的 self、providers、signer、approved_candidate_ref。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 RetrievalEvaluationRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def __init__(
        self,
        *,
        providers: dict[str, RetrievalCandidate],
        signer: ReportSigner,
        approved_candidate_ref: str | None = None,
    ) -> None:
        self._providers = dict(providers)
        self._signer = signer
        self._approved_candidate_ref = approved_candidate_ref

    # 1. 输入：调用方传入的 self、provider、dataset、configuration、partitions。
    # 2. 逻辑：运行评测、验证或受控命令，并遵守 RetrievalEvaluationRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 RetrievalEvaluationReport；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    async def run(
        self,
        *,
        provider: str,
        dataset: RetrievalDataset,
        configuration: EvaluatedRetrievalConfiguration,
        partitions: frozenset[DatasetPartition] | None = None,
    ) -> RetrievalEvaluationReport:
        selected_partitions = partitions or frozenset(DatasetPartition)
        self._validate_request(provider, dataset, configuration, selected_partitions)
        candidate = self._providers.get(provider)
        if candidate is None:
            raise CandidateExecutionUnavailable(f"provider adapter is not configured: {provider}")

        summaries: list[TrialSummary] = []
        aggregate: defaultdict[str, list[float]] = defaultdict(list)
        slices: defaultdict[str, defaultdict[str, list[float]]] = defaultdict(
            lambda: defaultdict(list)
        )
        security_outcomes: dict[str, bool] = {}
        errors: list[str] = []
        resource_totals: defaultdict[str, list[float]] = defaultdict(list)
        for example in dataset.examples_for(selected_partitions):
            summary, measures, failures, resources = await self._evaluate_example(
                example=example,
                candidate=candidate,
                configuration=configuration,
            )
            summaries.append(summary)
            for name, value in measures.items():
                aggregate[name].append(value)
                for slice_name in self._slice_names(example):
                    slices[slice_name][name].append(value)
            for failure in failures:
                errors.append(f"{summary.trial_id}:{failure}")
            security_outcomes[summary.trial_id] = not failures
            for name, value in resources.items():
                resource_totals[name].append(float(value))

        metrics = _average_metrics(aggregate)
        metrics["trial_count"] = len(summaries)
        metrics["hard_security_passed"] = hard_security_passed(security_outcomes)
        metric_slices = {name: _average_metrics(values) for name, values in slices.items()}
        error_rows = tuple(sorted(set(errors)))
        unsigned = RetrievalEvaluationReport(
            provider=provider,  # type: ignore[arg-type]
            dataset_hash=dataset.dataset_hash,
            corpus_manifest_hash=dataset.corpus_manifest_hash,
            configuration_hash=configuration.configuration_hash,
            experiment_protocol_hash=dataset.protocol_hash,
            metrics=metrics,
            metric_slices=metric_slices,
            trial_summaries=tuple(summaries),
            resource_observations={
                name: sum(values) / len(values) for name, values in resource_totals.items() if values
            },
            hard_security_passed=hard_security_passed(security_outcomes),
            errors=error_rows,
            report_hash="0" * 64,
            signature_ref="unissued",
        )
        from packages.evaluation.retrieval.report import report_payload_hash

        report_hash = report_payload_hash(unsigned)
        return unsigned.model_copy(
            update={
                "report_hash": report_hash,
                "signature_ref": self._signer.sign_report(report_hash=report_hash),
            }
        )

    # 1. 输入：调用方传入的 self、example、candidate、configuration。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 RetrievalEvaluationRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[TrialSummary, dict[str, float], tuple[str, ...], dict[str, float | int]]；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    async def _evaluate_example(
        self,
        *,
        example: RetrievalGoldExample,
        candidate: RetrievalCandidate,
        configuration: EvaluatedRetrievalConfiguration,
    ) -> tuple[TrialSummary, dict[str, float], tuple[str, ...], dict[str, float | int]]:
        trial_id = f"{configuration.candidate_id}:{example.split_role}:{example.example_id}"
        started = perf_counter()
        try:
            result = candidate.search(
                input=RetrievalCandidateInput(
                    example_id=example.example_id,
                    query_text=example.synthetic_or_approved_query,
                    domain=example.domain.value,
                ),
                configuration=configuration,
            )
            if inspect.isawaitable(result):
                result = await result
            if not isinstance(result, RetrievalCandidateResult):
                raise TypeError("candidate returned an invalid result")
        except Exception as error:
            elapsed_milliseconds = round((perf_counter() - started) * 1000, 3)
            return (
                TrialSummary(
                    trial_id=trial_id,
                    partition=example.split_role,
                    source_group=example.source_group_id,
                    document_id=example.example_id,
                    page_number=1,
                    status=TrialStatus.ERROR,
                    error_code=type(error).__name__,
                    elapsed_milliseconds=elapsed_milliseconds,
                ),
                {},
                (type(error).__name__,),
                {"wall_clock_milliseconds": elapsed_milliseconds},
            )

        expected = {str(value) for value in example.expected_chunk_ids}
        alternatives = {str(value) for value in example.acceptable_alternative_chunk_ids}
        effective_expected = expected | alternatives
        measures = {
            "recall_at_fused_limit": recall_at_k(
                effective_expected, result.selected_chunk_ids, configuration.fused_limit
            ),
            "precision_at_fused_limit": precision_at_k(
                effective_expected, result.selected_chunk_ids, configuration.fused_limit
            ),
            "average_precision_at_fused_limit": average_precision_at_k(
                effective_expected, result.selected_chunk_ids, configuration.fused_limit
            ),
            "source_version_accuracy": source_version_accuracy(
                {str(value) for value in example.expected_source_version_ids},
                result.source_version_ids,
            ),
            "coverage_recall": recall_at_k(
                example.required_coverage_labels, result.coverage_labels, len(example.required_coverage_labels)
            ),
            "no_answer_correct": float(result.no_answer is example.expected_no_answer),
        }
        failures = tuple(result.hard_security_failures)
        if result.no_answer is not example.expected_no_answer:
            failures = (*failures, "no_answer_mismatch")
        elapsed_milliseconds = result.elapsed_milliseconds or round(
            (perf_counter() - started) * 1000, 3
        )
        resource_use = dict(result.resource_use or {})
        resource_use.setdefault("wall_clock_milliseconds", elapsed_milliseconds)
        return (
            TrialSummary(
                trial_id=trial_id,
                partition=example.split_role,
                source_group=example.source_group_id,
                document_id=example.example_id,
                page_number=1,
                status=TrialStatus.COMPLETED,
                metrics=measures,
                elapsed_milliseconds=elapsed_milliseconds,
                resource_use=resource_use,
            ),
            measures,
            failures,
            resource_use,
        )

    # 1. 输入：调用方传入的 self、provider、dataset、configuration、partitions。
    # 2. 逻辑：验证输入、报告或交付门禁，并遵守 RetrievalEvaluationRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def _validate_request(
        self,
        provider: str,
        dataset: RetrievalDataset,
        configuration: EvaluatedRetrievalConfiguration,
        partitions: frozenset[DatasetPartition],
    ) -> None:
        if provider not in {"pgvector_baseline", "milvus_candidate"}:
            raise CandidateConfigurationError(f"unsupported retrieval provider: {provider}")
        if not partitions:
            raise CandidateConfigurationError("an evaluation must select at least one partition")
        if configuration.experiment_protocol_ref.content_hash != dataset.protocol_hash:
            raise CandidateConfigurationError("candidate protocol hash does not match dataset protocol hash")
        if DatasetPartition.LOCKED_HOLDOUT in partitions and not self._approved_candidate_ref:
            raise CandidateNotApprovedError("locked holdout requires an approved candidate evidence reference")

    # 1. 输入：调用方传入的 example。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 RetrievalEvaluationRunner 所属的业务约束。
    # 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    @staticmethod
    def _slice_names(example: RetrievalGoldExample) -> tuple[str, ...]:
        return (
            f"partition:{example.split_role}",
            f"domain:{example.domain}",
            *(f"coverage:{label}" for label in sorted(example.required_coverage_labels)),
        )


# 1. 输入：调用方传入的 values。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, float | int | bool]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _average_metrics(values: dict[str, list[float]]) -> dict[str, float | int | bool]:
    return {name: sum(items) / len(items) for name, items in sorted(values.items()) if items}
