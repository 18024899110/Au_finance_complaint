"""Evaluation-only parameter sweeps for the registered Document/OCR candidates."""

from __future__ import annotations

import hashlib
import inspect
import json
import math
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from statistics import median

from packages.goldset.documents.contracts import (
    DocumentOcrEvaluationConfiguration,
    DocumentOcrEvaluationReport,
)
from packages.goldset.protocol import DatasetPartition

type Scalar = bool | int | float | str
type OcrCandidateValues = Mapping[str, Scalar]
OcrEvaluationCallback = Callable[
    ["OcrParameterCandidate", int, DatasetPartition],
    DocumentOcrEvaluationReport | Awaitable[DocumentOcrEvaluationReport],
]
OCR_PARAMETER_KEYS = frozenset(
    {"ocr_page_quality_threshold", "ocr_suspicious_content_threshold"}
)


@dataclass(frozen=True, slots=True)
class OcrParameterCandidate:
    candidate_id: str
    values: tuple[tuple[str, Scalar], ...]

    @property
    def as_dict(self) -> dict[str, Scalar]:
        return dict(self.values)


@dataclass(frozen=True, slots=True)
class OcrSweepObservation:
    candidate_id: str
    seed: int
    partition: DatasetPartition
    metrics: Mapping[str, float]
    hard_security_passed: bool
    errors: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class OcrMetricSummary:
    sample_count: int
    mean: float
    median: float
    p95: float


@dataclass(frozen=True, slots=True)
class OcrCandidateSweepResult:
    candidate_id: str
    values: tuple[tuple[str, Scalar], ...]
    observations: tuple[OcrSweepObservation, ...]
    metric_summaries: Mapping[str, OcrMetricSummary]
    hard_security_passed: bool
    errors: tuple[str, ...]


class OcrSweepPhase(StrEnum):
    SCREENING = "screening"
    CONFIRMATION = "confirmation"
    LOCKED_HOLDOUT = "locked_holdout"


@dataclass(frozen=True, slots=True)
class OcrTwoStageSweepPlan:
    screening_seeds: tuple[int, ...]
    screening_partitions: tuple[DatasetPartition, ...]
    confirmation_seeds: tuple[int, ...]
    confirmation_partitions: tuple[DatasetPartition, ...]
    confirmation_candidate_count: int
    primary_metric: str
    maximize_primary_metric: bool = False
    minimum_primary_metric: float | None = None
    locked_holdout_seed: int | None = None

    def __post_init__(self) -> None:
        if not self.screening_seeds or len(set(self.screening_seeds)) != len(self.screening_seeds):
            raise OcrParameterSweepError("unique_screening_seeds_required")
        if not self.confirmation_seeds or len(set(self.confirmation_seeds)) != len(self.confirmation_seeds):
            raise OcrParameterSweepError("unique_confirmation_seeds_required")
        if not self.screening_partitions or not self.confirmation_partitions:
            raise OcrParameterSweepError("stage_partitions_required")
        if DatasetPartition.LOCKED_HOLDOUT in self.screening_partitions:
            raise OcrParameterSweepError("screening_cannot_use_locked_holdout")
        if DatasetPartition.LOCKED_HOLDOUT in self.confirmation_partitions:
            raise OcrParameterSweepError("confirmation_cannot_use_locked_holdout")
        if self.confirmation_candidate_count < 1:
            raise OcrParameterSweepError("confirmation_candidate_count_required")
        if not self.primary_metric:
            raise OcrParameterSweepError("primary_metric_required")
        if self.minimum_primary_metric is not None and not math.isfinite(self.minimum_primary_metric):
            raise OcrParameterSweepError("minimum_primary_metric_must_be_finite")


OcrStagedEvaluationCallback = Callable[
    ["OcrParameterCandidate", int, DatasetPartition, OcrSweepPhase],
    DocumentOcrEvaluationReport | Awaitable[DocumentOcrEvaluationReport],
]


@dataclass(frozen=True, slots=True)
class OcrTwoStageSweepResult:
    stage_one: tuple[OcrCandidateSweepResult, ...]
    stage_two: tuple[OcrCandidateSweepResult, ...]
    locked_holdout: OcrCandidateSweepResult | None
    selected_candidate_id: str
    protocol_hash: str
    dataset_manifest_hash: str
    candidate_space_hash: str
    plan: OcrTwoStageSweepPlan
    approved_candidate_ref: str | None
    report_hash: str
    activation_eligible: bool = False


class OcrParameterSweepError(ValueError):
    """The registered OCR experiment cannot be executed safely."""


def enumerate_candidates(
    candidate_space: Mapping[str, Sequence[Scalar]], *, max_candidates: int = 10_000
) -> tuple[OcrParameterCandidate, ...]:
    if not candidate_space or max_candidates < 1:
        raise OcrParameterSweepError("candidate_space_required")
    unknown = set(candidate_space) - OCR_PARAMETER_KEYS
    if unknown:
        raise OcrParameterSweepError("unknown_ocr_parameter:" + ",".join(sorted(unknown)))
    keys = tuple(sorted(candidate_space))
    count = 1
    for key in keys:
        values = candidate_space[key]
        if not values:
            raise OcrParameterSweepError("candidate_values_required")
        count *= len(values)
        if count > max_candidates:
            raise OcrParameterSweepError("candidate_space_exceeds_limit")

    candidates: list[OcrParameterCandidate] = []

    def build(index: int, values: list[tuple[str, Scalar]]) -> None:
        if index == len(keys):
            payload = dict(values)
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            candidates.append(OcrParameterCandidate(f"ocr-param-{digest[:16]}", tuple(values)))
            return
        key = keys[index]
        for value in candidate_space[key]:
            if not isinstance(value, (bool, int, float, str)):
                raise OcrParameterSweepError("candidate_values_must_be_scalars")
            build(index + 1, [*values, (key, value)])

    build(0, [])
    return tuple(candidates)


def apply_overrides(
    base: DocumentOcrEvaluationConfiguration, overrides: OcrCandidateValues
) -> DocumentOcrEvaluationConfiguration:
    unknown = set(overrides) - OCR_PARAMETER_KEYS
    if unknown:
        raise OcrParameterSweepError("unknown_ocr_parameter:" + ",".join(sorted(unknown)))
    payload = base.model_dump()
    threshold_map = {
        "ocr_page_quality_threshold": "page_quality_score_candidates",
        "ocr_suspicious_content_threshold": "suspicious_score_threshold_candidates",
    }
    for key, value in overrides.items():
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= 1:
            raise OcrParameterSweepError("ocr_threshold_must_be_number_between_zero_and_one")
        payload[threshold_map[key]] = (float(value),)
    payload["configuration_hash"] = "0" * 64
    canonical = json.dumps(
        {key: value for key, value in payload.items() if key != "configuration_hash"},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    payload["configuration_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return DocumentOcrEvaluationConfiguration.model_validate(payload)


async def run_parameter_sweep(
    *,
    candidate_space: Mapping[str, Sequence[Scalar]],
    seeds: Sequence[int],
    evaluate: OcrEvaluationCallback,
    partitions: Sequence[DatasetPartition] = (DatasetPartition.DEVELOPMENT, DatasetPartition.CAPACITY),
    max_candidates: int = 10_000,
    allow_locked_holdout: bool = False,
) -> tuple[OcrCandidateSweepResult, ...]:
    if not seeds or len(set(seeds)) != len(seeds):
        raise OcrParameterSweepError("unique_seeds_required")
    selected = tuple(dict.fromkeys(partitions))
    if DatasetPartition.LOCKED_HOLDOUT in selected and not allow_locked_holdout:
        raise OcrParameterSweepError("locked_holdout_requires_separate_approval")
    candidates = enumerate_candidates(candidate_space, max_candidates=max_candidates)
    observations: defaultdict[str, list[OcrSweepObservation]] = defaultdict(list)
    for candidate in candidates:
        for seed in seeds:
            for partition in selected:
                result = evaluate(candidate, seed, partition)
                if inspect.isawaitable(result):
                    result = await result
                if result.activation_eligible:
                    raise OcrParameterSweepError("invalid_evaluation_report")
                observations[candidate.candidate_id].append(
                    OcrSweepObservation(
                        candidate.candidate_id,
                        seed,
                        partition,
                        {
                            key: float(value)
                            for key, value in result.metrics.items()
                            if isinstance(value, (int, float)) and not isinstance(value, bool)
                        },
                        result.hard_security_passed,
                        result.errors,
                    )
                )
    return tuple(
        _aggregate(candidate, tuple(observations[candidate.candidate_id])) for candidate in candidates
    )


async def run_two_stage_parameter_sweep(
    *,
    candidate_space: Mapping[str, Sequence[Scalar]],
    plan: OcrTwoStageSweepPlan,
    evaluate: OcrStagedEvaluationCallback,
    protocol_hash: str,
    dataset_manifest_hash: str,
    candidate_space_hash: str,
    max_candidates: int = 10_000,
    approved_candidate_ref: str | None = None,
) -> OcrTwoStageSweepResult:
    """Run OCR screening and confirmation, with an optional final holdout observation."""
    _validate_hashes(protocol_hash, dataset_manifest_hash, candidate_space_hash)
    candidates = enumerate_candidates(candidate_space, max_candidates=max_candidates)
    stage_one = await _run_staged_phase(
        candidates=candidates,
        seeds=plan.screening_seeds,
        partitions=plan.screening_partitions,
        phase=OcrSweepPhase.SCREENING,
        evaluate=evaluate,
    )
    ranked_stage_one = _rank_candidates(
        stage_one,
        primary_metric=plan.primary_metric,
        maximize=plan.maximize_primary_metric,
        minimum=plan.minimum_primary_metric,
    )
    if len(ranked_stage_one) < plan.confirmation_candidate_count:
        raise OcrParameterSweepError("insufficient_screening_candidates")
    confirmation_candidates = tuple(
        next(candidate for candidate in candidates if candidate.candidate_id == candidate_id)
        for candidate_id in ranked_stage_one[: plan.confirmation_candidate_count]
    )
    stage_two = await _run_staged_phase(
        candidates=confirmation_candidates,
        seeds=plan.confirmation_seeds,
        partitions=plan.confirmation_partitions,
        phase=OcrSweepPhase.CONFIRMATION,
        evaluate=evaluate,
    )
    ranked_stage_two = _rank_candidates(
        stage_two,
        primary_metric=plan.primary_metric,
        maximize=plan.maximize_primary_metric,
        minimum=plan.minimum_primary_metric,
    )
    if not ranked_stage_two:
        raise OcrParameterSweepError("no_confirmation_candidate_passed_gates")
    selected_candidate_id = ranked_stage_two[0]

    locked_holdout: OcrCandidateSweepResult | None = None
    if plan.locked_holdout_seed is not None:
        if not approved_candidate_ref:
            raise OcrParameterSweepError("locked_holdout_requires_approved_candidate_ref")
        winner = next(
            candidate for candidate in confirmation_candidates if candidate.candidate_id == selected_candidate_id
        )
        holdout = await _run_staged_phase(
            candidates=(winner,),
            seeds=(plan.locked_holdout_seed,),
            partitions=(DatasetPartition.LOCKED_HOLDOUT,),
            phase=OcrSweepPhase.LOCKED_HOLDOUT,
            evaluate=evaluate,
        )
        locked_holdout = holdout[0]

    report_hash = _two_stage_report_hash(
        stage_one=stage_one,
        stage_two=stage_two,
        locked_holdout=locked_holdout,
        selected_candidate_id=selected_candidate_id,
        protocol_hash=protocol_hash,
        dataset_manifest_hash=dataset_manifest_hash,
        candidate_space_hash=candidate_space_hash,
        plan=plan,
        approved_candidate_ref=approved_candidate_ref,
    )
    return OcrTwoStageSweepResult(
        stage_one=stage_one,
        stage_two=stage_two,
        locked_holdout=locked_holdout,
        selected_candidate_id=selected_candidate_id,
        protocol_hash=protocol_hash,
        dataset_manifest_hash=dataset_manifest_hash,
        candidate_space_hash=candidate_space_hash,
        plan=plan,
        approved_candidate_ref=approved_candidate_ref,
        report_hash=report_hash,
    )


def verify_two_stage_report_integrity(result: OcrTwoStageSweepResult) -> bool:
    """Verify the content address without permitting activation."""
    expected = _two_stage_report_hash(
        stage_one=result.stage_one,
        stage_two=result.stage_two,
        locked_holdout=result.locked_holdout,
        selected_candidate_id=result.selected_candidate_id,
        protocol_hash=result.protocol_hash,
        dataset_manifest_hash=result.dataset_manifest_hash,
        candidate_space_hash=result.candidate_space_hash,
        plan=result.plan,
        approved_candidate_ref=result.approved_candidate_ref,
    )
    return result.report_hash == expected and result.activation_eligible is False


async def _run_staged_phase(
    *,
    candidates: Sequence[OcrParameterCandidate],
    seeds: Sequence[int],
    partitions: Sequence[DatasetPartition],
    phase: OcrSweepPhase,
    evaluate: OcrStagedEvaluationCallback,
) -> tuple[OcrCandidateSweepResult, ...]:
    observations: defaultdict[str, list[OcrSweepObservation]] = defaultdict(list)
    for candidate in candidates:
        for seed in seeds:
            for partition in tuple(dict.fromkeys(partitions)):
                result = evaluate(candidate, seed, partition, phase)
                if inspect.isawaitable(result):
                    result = await result
                if result.activation_eligible:
                    raise OcrParameterSweepError("invalid_evaluation_report")
                metrics = {
                    key: float(value)
                    for key, value in result.metrics.items()
                    if isinstance(value, (int, float)) and not isinstance(value, bool)
                }
                observations[candidate.candidate_id].append(
                    OcrSweepObservation(
                        candidate.candidate_id,
                        seed,
                        partition,
                        metrics,
                        result.hard_security_passed,
                        result.errors,
                    )
                )
    return tuple(
        _aggregate(candidate, tuple(observations[candidate.candidate_id])) for candidate in candidates
    )


def _rank_candidates(
    results: Sequence[OcrCandidateSweepResult],
    *,
    primary_metric: str,
    maximize: bool,
    minimum: float | None,
) -> tuple[str, ...]:
    ranked: list[tuple[str, float]] = []
    for result in results:
        summary = result.metric_summaries.get(primary_metric)
        if not result.hard_security_passed or result.errors or summary is None:
            continue
        if not math.isfinite(summary.mean):
            continue
        if minimum is not None and (
            (maximize and summary.mean < minimum) or (not maximize and summary.mean > minimum)
        ):
            continue
        ranked.append((result.candidate_id, summary.mean))
    ranked.sort(key=lambda item: (-item[1], item[0]) if maximize else (item[1], item[0]))
    return tuple(candidate_id for candidate_id, _ in ranked)


def _validate_hashes(*hashes: str) -> None:
    if any(len(value) != 64 or any(char not in "0123456789abcdef" for char in value) for value in hashes):
        raise OcrParameterSweepError("content_hashes_must_be_sha256")


def _two_stage_report_hash(
    *,
    stage_one: Sequence[OcrCandidateSweepResult],
    stage_two: Sequence[OcrCandidateSweepResult],
    locked_holdout: OcrCandidateSweepResult | None,
    selected_candidate_id: str,
    protocol_hash: str,
    dataset_manifest_hash: str,
    candidate_space_hash: str,
    plan: OcrTwoStageSweepPlan,
    approved_candidate_ref: str | None,
) -> str:
    payload = {
        "stage_one": [_result_payload(result) for result in stage_one],
        "stage_two": [_result_payload(result) for result in stage_two],
        "locked_holdout": _result_payload(locked_holdout) if locked_holdout else None,
        "selected_candidate_id": selected_candidate_id,
        "protocol_hash": protocol_hash,
        "dataset_manifest_hash": dataset_manifest_hash,
        "candidate_space_hash": candidate_space_hash,
        "plan": {
            "screening_seeds": list(plan.screening_seeds),
            "screening_partitions": [partition.value for partition in plan.screening_partitions],
            "confirmation_seeds": list(plan.confirmation_seeds),
            "confirmation_partitions": [partition.value for partition in plan.confirmation_partitions],
            "confirmation_candidate_count": plan.confirmation_candidate_count,
            "primary_metric": plan.primary_metric,
            "maximize_primary_metric": plan.maximize_primary_metric,
            "minimum_primary_metric": plan.minimum_primary_metric,
            "locked_holdout_seed": plan.locked_holdout_seed,
        },
        "approved_candidate_ref": approved_candidate_ref,
        "activation_eligible": False,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _result_payload(result: OcrCandidateSweepResult | None) -> dict[str, object] | None:
    if result is None:
        return None
    return {
        "candidate_id": result.candidate_id,
        "values": list(result.values),
        "observations": [
            {
                "candidate_id": observation.candidate_id,
                "seed": observation.seed,
                "partition": observation.partition.value,
                "metrics": dict(observation.metrics),
                "hard_security_passed": observation.hard_security_passed,
                "errors": list(observation.errors),
            }
            for observation in result.observations
        ],
        "metric_summaries": {
            metric: {
                "sample_count": summary.sample_count,
                "mean": summary.mean,
                "median": summary.median,
                "p95": summary.p95,
            }
            for metric, summary in sorted(result.metric_summaries.items())
        },
        "hard_security_passed": result.hard_security_passed,
        "errors": list(result.errors),
    }


def _aggregate(
    candidate: OcrParameterCandidate, observations: tuple[OcrSweepObservation, ...]
) -> OcrCandidateSweepResult:
    values: defaultdict[str, list[float]] = defaultdict(list)
    errors: set[str] = set()
    for observation in observations:
        errors.update(observation.errors)
        for metric, value in observation.metrics.items():
            if value != value or value in (float("inf"), float("-inf")):
                errors.add(f"non_finite_metric:{metric}")
            else:
                values[metric].append(value)
    return OcrCandidateSweepResult(
        candidate.candidate_id,
        candidate.values,
        observations,
        {metric: _summary(data) for metric, data in values.items()},
        bool(observations) and all(item.hard_security_passed for item in observations),
        tuple(sorted(errors)),
    )


def _summary(values: Sequence[float]) -> OcrMetricSummary:
    ordered = sorted(values)
    return OcrMetricSummary(len(ordered), sum(ordered) / len(ordered), median(ordered), _percentile(ordered, 0.95))


def _percentile(values: Sequence[float], quantile: float) -> float:
    position = (len(values) - 1) * quantile
    lower, upper = int(position), min(int(position) + 1, len(values) - 1)
    return values[lower] + (values[upper] - values[lower]) * (position - lower)
