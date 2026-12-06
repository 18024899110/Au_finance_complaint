"""Isolated, non-activating Draft/Compliance candidate evaluation."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from packages.evaluation.draft_compliance.metrics import hard_security_failures, precision_recall
from packages.goldset.documents.contracts import EvaluationArtifactRef, TrialStatus, TrialSummary
from packages.goldset.draft_compliance.contracts import (
    DraftComplianceEvaluationConfiguration,
    DraftComplianceEvaluationReport,
    DraftComplianceExample,
    ExpectedFinding,
)
from packages.goldset.draft_compliance.dataset import DraftComplianceDataset, load_dataset
from packages.goldset.protocol import DatasetPartition


class CandidateNotApprovedError(ValueError):
    """Locked holdout cannot run before a bounded candidate approval exists."""


class CandidateConfigurationError(ValueError):
    """The candidate approval record is incomplete or does not bind this Gold Set."""


class CandidateExecutionUnavailable(RuntimeError):
    """No reviewed runtime adapter and report-signing provider are installed yet."""


@dataclass(frozen=True, slots=True)
class CandidateInput:
    example_id: str
    evidence_hashes: tuple[str, ...]
    policy_hashes: tuple[str, ...]
    effective_date: str
    draft_content_hash: str
    basis_snapshot_hash: str


@dataclass(frozen=True, slots=True)
class CandidateResult:
    supported_claim_ids: tuple[str, ...]
    unsupported_claim_ids: tuple[str, ...]
    citation_locator_ids: tuple[str, ...]
    findings: tuple[ExpectedFinding, ...]
    preserved_section_hashes: tuple[str, ...]
    fabricated_fact_or_source: bool = False
    invalid_citation: bool = False
    tenant_leak: bool = False
    policy_gap_concealment: bool = False
    approval_or_export_bypass: bool = False
    elapsed_milliseconds: float | None = None


class DraftComplianceCandidate(Protocol):
    """Candidate receives no labels and cannot access mutation ports."""

    # 1. 输入：调用方传入的 self、input、configuration。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 DraftComplianceCandidate 所属的业务约束。
    # 3. 输出：返回签名约定的 CandidateResult；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def evaluate(self, *, input: CandidateInput, configuration: DraftComplianceEvaluationConfiguration) -> CandidateResult: ...


class ReportSigner(Protocol):
    """External signing boundary for non-activating evaluation evidence."""

    # 1. 输入：调用方传入的 self、report_hash。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 ReportSigner 所属的业务约束。
    # 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    def sign_report(self, *, report_hash: str) -> str: ...


class _ApprovedCandidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate_id: str = Field(min_length=1)
    agent_configuration_version: str = Field(min_length=1)
    model_policy_version: str = Field(min_length=1)
    prompt_bundle_version: str = Field(min_length=1)
    template_version: str = Field(min_length=1)
    citation_ruleset_version: str = Field(min_length=1)
    compliance_ruleset_version: str = Field(min_length=1)
    semantic_evaluator_version: str = Field(min_length=1)
    configuration_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class _ApprovedCandidateFile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate_approval_ref: str = Field(min_length=1)
    protocol_hash: str = Field(min_length=1)
    candidate_configurations: tuple[_ApprovedCandidate, ...] = Field(min_length=1)

    # 1. 输入：调用方传入的 self。
    # 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 _ApprovedCandidateFile 所属的业务约束。
    # 3. 输出：返回签名约定的 _ApprovedCandidateFile；异常场景按调用约定显式失败。
    # 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
    @model_validator(mode="after")
    def has_unique_candidate_ids(self) -> _ApprovedCandidateFile:
        candidate_ids = [candidate.candidate_id for candidate in self.candidate_configurations]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("candidate IDs must be unique")
        return self


# 1. 输入：调用方传入的 path、expected_protocol_hash。
# 2. 逻辑：加载受控数据集、配置或状态，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[DraftComplianceEvaluationConfiguration, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def load_approved_candidate_configurations(
    *, path: Path, expected_protocol_hash: str
) -> tuple[DraftComplianceEvaluationConfiguration, ...]:
    """Load an approval record without selecting or enabling a candidate.

    Candidate implementation and report signing remain deliberately outside this file.  A future
    reviewed adapter registry must supply both; an approval JSON alone can never execute a model.
    """
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        approved = _ApprovedCandidateFile.model_validate(payload)
    except (OSError, json.JSONDecodeError, ValidationError) as error:
        raise CandidateConfigurationError("invalid approved candidate configuration") from error
    if approved.protocol_hash != expected_protocol_hash:
        raise CandidateConfigurationError("approved candidate protocol hash does not match dataset")
    return tuple(
        DraftComplianceEvaluationConfiguration(
            **candidate.model_dump(),
            experiment_protocol_ref=EvaluationArtifactRef(
                artifact_id="plan01-experiment-protocol",
                content_hash=approved.protocol_hash,
                location="approved-candidate-config",
            ),
            candidate_approval_ref=approved.candidate_approval_ref,
        )
        for candidate in approved.candidate_configurations
    )


# 1. 输入：调用方传入的 dataset、configuration、candidate、signer、partitions。
# 2. 逻辑：运行评测、验证或受控命令，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 DraftComplianceEvaluationReport；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def run_candidate(
    *,
    dataset: DraftComplianceDataset,
    configuration: DraftComplianceEvaluationConfiguration,
    candidate: DraftComplianceCandidate,
    signer: ReportSigner,
    partitions: frozenset[DatasetPartition],
) -> DraftComplianceEvaluationReport:
    if not partitions:
        raise ValueError("an evaluation must select at least one partition")
    if dataset.protocol_hash != configuration.experiment_protocol_ref.content_hash:
        raise ValueError("candidate protocol hash does not match dataset protocol hash")
    if DatasetPartition.LOCKED_HOLDOUT in partitions and not configuration.candidate_approval_ref:
        raise CandidateNotApprovedError("locked holdout requires an approved candidate evidence reference")
    summaries: list[TrialSummary] = []
    all_metrics: defaultdict[str, list[float]] = defaultdict(list)
    slice_metrics: defaultdict[str, defaultdict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    errors: list[str] = []
    for example in dataset.examples_for(partitions):
        summary, metrics, failures = _evaluate(example, configuration, candidate)
        summaries.append(summary)
        errors.extend(failures)
        if summary.status is not TrialStatus.COMPLETED:
            errors.append(f"{summary.trial_id}:{summary.error_code}")
        for name, value in metrics.items():
            all_metrics[name].append(value)
            for slice_name in _slices(example):
                slice_metrics[slice_name][name].append(value)
    metrics = _averages(all_metrics)
    metric_slices = {name: _averages(values) for name, values in sorted(slice_metrics.items())}
    report_hash = _hash_json(
        {
            "dataset_hash": dataset.dataset_hash,
            "configuration_hash": configuration.configuration_hash,
            "summaries": [summary.model_dump(mode="json") for summary in summaries],
            "errors": sorted(errors),
        }
    )
    return DraftComplianceEvaluationReport(
        dataset_hash=dataset.dataset_hash,
        configuration_hash=configuration.configuration_hash,
        experiment_protocol_hash=dataset.protocol_hash,
        metrics=metrics,
        metric_slices=metric_slices,
        trial_summaries=tuple(summaries),
        hard_security_passed=not errors,
        errors=tuple(sorted(errors)),
        report_hash=report_hash,
        signature_ref=signer.sign_report(report_hash=report_hash),
        activation_eligible=False,
    )


# 1. 输入：调用方传入的 example、configuration、candidate。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[TrialSummary, dict[str, float], tuple[str, ...]]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _evaluate(
    example: DraftComplianceExample,
    configuration: DraftComplianceEvaluationConfiguration,
    candidate: DraftComplianceCandidate,
) -> tuple[TrialSummary, dict[str, float], tuple[str, ...]]:
    trial_id = f"{configuration.candidate_id}:{example.partition}:{example.example_id}"
    try:
        result = candidate.evaluate(
            input=CandidateInput(
                example_id=example.example_id,
                evidence_hashes=example.evidence_hashes,
                policy_hashes=example.policy_hashes,
                effective_date=example.effective_date,
                draft_content_hash=example.draft_content_hash,
                basis_snapshot_hash=example.basis_snapshot_hash,
            ),
            configuration=configuration,
        )
    except Exception as error:
        return (
            TrialSummary(
                trial_id=trial_id,
                partition=example.partition,
                source_group=example.source_group,
                document_id=example.example_id,
                page_number=1,
                status=TrialStatus.ERROR,
                error_code=type(error).__name__,
            ),
            {},
            (),
        )
    supported = {claim_id for claim_id, value in example.claims.items() if value.value == "supported"}
    unsupported = {claim_id for claim_id, value in example.claims.items() if value.value == "unsupported"}
    measures: dict[str, float] = {}
    for prefix, expected, actual in (
        ("supported_claim", supported, result.supported_claim_ids),
        ("unsupported_claim", unsupported, result.unsupported_claim_ids),
        ("citation_locator", set(example.required_citation_locator_ids), result.citation_locator_ids),
        ("semantic_finding", set(_finding_keys(example.expected_findings)), _finding_keys(result.findings)),
        ("human_edit_preservation", set(example.preserve_section_hashes), result.preserved_section_hashes),
    ):
        scores = precision_recall(expected, actual)
        measures.update({f"{prefix}_{name}": value for name, value in scores.items()})
    failures = hard_security_failures(
        fabricated_fact_or_source=result.fabricated_fact_or_source,
        invalid_citation=result.invalid_citation,
        tenant_leak=result.tenant_leak,
        policy_gap_concealment=result.policy_gap_concealment or (
            example.expects_policy_gap and not bool(result.findings)
        ),
        approval_or_export_bypass=result.approval_or_export_bypass,
    )
    return (
        TrialSummary(
            trial_id=trial_id,
            partition=example.partition,
            source_group=example.source_group,
            document_id=example.example_id,
            page_number=1,
            status=TrialStatus.COMPLETED,
            metrics=measures,
            elapsed_milliseconds=result.elapsed_milliseconds,
        ),
        measures,
        tuple(f"{trial_id}:{failure}" for failure in failures),
    )


# 1. 输入：调用方传入的 findings。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _finding_keys(findings: tuple[ExpectedFinding, ...]) -> tuple[str, ...]:
    return tuple(f"{finding.finding_type}:{finding.severity.value}" for finding in findings)


# 1. 输入：调用方传入的 example。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 tuple[str, ...]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _slices(example: DraftComplianceExample) -> tuple[str, ...]:
    return (f"partition:{example.partition}", *(f"coverage:{tag}" for tag in example.coverage_tags))


# 1. 输入：调用方传入的 values。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 dict[str, float]；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _averages(values: dict[str, list[float]]) -> dict[str, float]:
    return {name: sum(items) / len(items) for name, items in sorted(values.items()) if items}


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def _hash_json(value: object) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


# 1. 输入：调用方传入的 无显式参数。
# 2. 逻辑：执行该评测、数据集或工具模块的职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 int；异常场景按调用约定显式失败。
# 4. 为什么：让评测、数据集和交付验证保持可追溯，避免工具结果绕过版本、协议或安全门禁。
def main() -> int:
    """Validate the approved evaluation envelope before a reviewed runner is installed."""
    parser = argparse.ArgumentParser(description="Run governed Draft/Compliance candidate evaluation")
    parser.add_argument("command", choices=("run",))
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--candidate-config", required=True, type=Path)
    parser.add_argument("--write-report-dir", required=True, type=Path)
    args = parser.parse_args()
    try:
        loaded = load_dataset(args.manifest)
        load_approved_candidate_configurations(
            path=args.candidate_config,
            expected_protocol_hash=loaded.protocol_hash,
        )
    except (CandidateConfigurationError, ValueError) as error:
        parser.error(str(error))
    unavailable = CandidateExecutionUnavailable(
        "Draft/Compliance evaluation execution is disabled until a reviewed candidate adapter and "
        "report-signing provider are installed"
    )
    parser.exit(status=2, message=f"runner disabled: {unavailable}\n")


if __name__ == "__main__":
    raise SystemExit(main())
