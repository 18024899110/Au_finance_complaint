"""Evaluation-only parameter sweeps for the registered retrieval candidates.

This module deliberately has no runtime-provider or database dependency.  It only
coordinates bounded experiments and produces evidence that still requires review.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import math
import random
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from statistics import median
from typing import Any, TypeVar, cast

from packages.goldset.protocol import DatasetPartition
from packages.goldset.retrieval.contracts import EvaluatedRetrievalConfiguration

Scalar = bool | int | float | str
CandidateValues = Mapping[str, Scalar]
RETRIEVAL_PARAMETER_KEYS = frozenset(
    {
        "child_chunk_size",
        "parent_chunk_size",
        "overlap",
        "dense_limit",
        "bm25_limit",
        "fused_limit",
        "rrf_k",
        "rerank_limit",
        "hnsw_m",
        "hnsw_ef_construction",
        "hnsw_ef_search",
        "reranker_cutoff",
    }
)
OCR_PARAMETER_KEYS = frozenset(
    {"ocr_page_quality_threshold", "ocr_suspicious_content_threshold"}
)
EvaluationCallback = Callable[
    ["ParameterCandidate", int, DatasetPartition], "SweepObservation | Awaitable[SweepObservation]"
]
T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class ParameterCandidate:
    """One deterministic point in the pre-registered candidate space."""

    candidate_id: str
    values: tuple[tuple[str, Scalar], ...]

    @property
    def as_dict(self) -> dict[str, Scalar]:
        return dict(self.values)


@dataclass(frozen=True, slots=True)
class SweepObservation:
    """One seed/partition result returned by an evaluation adapter."""

    candidate_id: str
    seed: int
    partition: DatasetPartition
    metrics: Mapping[str, float]
    hard_security_passed: bool
    latency_milliseconds: float | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class MetricSummary:
    sample_count: int
    mean: float
    median: float
    p95: float
    confidence_interval_lower: float
    confidence_interval_upper: float


@dataclass(frozen=True, slots=True)
class CandidateSweepResult:
    candidate_id: str
    values: tuple[tuple[str, Scalar], ...]
    observations: tuple[SweepObservation, ...]
    metric_summaries: Mapping[str, MetricSummary]
    hard_security_passed: bool
    errors: tuple[str, ...]


class SweepPhase(StrEnum):
    """A phase in the pre-registered two-stage experiment."""

    SCREENING = "screening"
    CONFIRMATION = "confirmation"
    LOCKED_HOLDOUT = "locked_holdout"


@dataclass(frozen=True, slots=True)
class TwoStageSweepPlan:
    """Explicit execution plan; no partition, seed, or cutoff is implicit."""

    screening_seeds: tuple[int, ...]
    screening_partitions: tuple[DatasetPartition, ...]
    confirmation_seeds: tuple[int, ...]
    confirmation_partitions: tuple[DatasetPartition, ...]
    confirmation_candidate_count: int
    primary_metric: str
    maximize_primary_metric: bool = True
    minimum_primary_metric: float | None = None
    locked_holdout_seed: int | None = None

    def __post_init__(self) -> None:
        if not self.screening_seeds or len(set(self.screening_seeds)) != len(self.screening_seeds):
            raise ParameterSweepError("unique_screening_seeds_required")
        if not self.confirmation_seeds or len(set(self.confirmation_seeds)) != len(self.confirmation_seeds):
            raise ParameterSweepError("unique_confirmation_seeds_required")
        if not self.screening_partitions or not self.confirmation_partitions:
            raise ParameterSweepError("stage_partitions_required")
        if DatasetPartition.LOCKED_HOLDOUT in self.screening_partitions:
            raise ParameterSweepError("screening_cannot_use_locked_holdout")
        if DatasetPartition.LOCKED_HOLDOUT in self.confirmation_partitions:
            raise ParameterSweepError("confirmation_cannot_use_locked_holdout")
        if self.confirmation_candidate_count < 1:
            raise ParameterSweepError("confirmation_candidate_count_required")
        if not self.primary_metric:
            raise ParameterSweepError("primary_metric_required")
        if self.minimum_primary_metric is not None and not math.isfinite(self.minimum_primary_metric):
            raise ParameterSweepError("minimum_primary_metric_must_be_finite")


StagedEvaluationCallback = Callable[
    ["ParameterCandidate", int, DatasetPartition, SweepPhase],
    "SweepObservation | Awaitable[SweepObservation]",
]


@dataclass(frozen=True, slots=True)
class TwoStageSweepResult:
    """Evidence from screening, confirmation, and optional locked holdout."""

    stage_one: tuple[CandidateSweepResult, ...]
    stage_two: tuple[CandidateSweepResult, ...]
    locked_holdout: CandidateSweepResult | None
    selected_candidate_id: str
    protocol_hash: str
    dataset_manifest_hash: str
    candidate_space_hash: str
    plan: TwoStageSweepPlan
    approved_candidate_ref: str | None
    report_hash: str
    activation_eligible: bool = False


class ParameterSweepError(ValueError):
    """The registered experiment cannot be executed safely."""


def split_parameter_space(
    candidate_space: Mapping[str, Sequence[Scalar]],
) -> tuple[dict[str, tuple[Scalar, ...]], dict[str, tuple[Scalar, ...]]]:
    """Separate the unified Plan 01 registry into retrieval and OCR spaces.

    Plan 01 registers both families under one protocol, but they use different
    evaluators and must never be mixed in a retrieval run.
    """
    unknown = set(candidate_space) - RETRIEVAL_PARAMETER_KEYS - OCR_PARAMETER_KEYS
    if unknown:
        raise ParameterSweepError("unknown_registered_parameter:" + ",".join(sorted(unknown)))
    retrieval = {
        key: tuple(values) for key, values in candidate_space.items() if key in RETRIEVAL_PARAMETER_KEYS
    }
    ocr = {key: tuple(values) for key, values in candidate_space.items() if key in OCR_PARAMETER_KEYS}
    return retrieval, ocr


def enumerate_candidates(
    candidate_space: Mapping[str, Sequence[Scalar]], *, max_candidates: int = 10_000
) -> tuple[ParameterCandidate, ...]:
    """Expand a bounded space in stable key/value order with content IDs."""
    if not candidate_space or max_candidates < 1:
        raise ParameterSweepError("candidate_space_required")
    keys = tuple(sorted(candidate_space))
    if any(not key or not candidate_space[key] for key in keys):
        raise ParameterSweepError("candidate_values_required")
    count = 1
    for key in keys:
        count *= len(candidate_space[key])
        if count > max_candidates:
            raise ParameterSweepError("candidate_space_exceeds_limit")

    candidates: list[ParameterCandidate] = []
    def build(index: int, values: list[tuple[str, Scalar]]) -> None:
        if index == len(keys):
            payload = dict(values)
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            candidates.append(ParameterCandidate(f"retrieval-param-{digest[:16]}", tuple(values)))
            return
        key = keys[index]
        for raw_value in candidate_space[key]:
            value: object = raw_value
            if not isinstance(value, (bool, int, float, str)):
                raise ParameterSweepError("candidate_values_must_be_scalars")
            build(index + 1, [*values, (key, value)])

    build(0, [])
    return tuple(candidates)


def apply_overrides(
    base: EvaluatedRetrievalConfiguration, overrides: CandidateValues
) -> EvaluatedRetrievalConfiguration:
    """Apply registered retrieval fields and refresh the content-addressed hash."""
    allowed = {
        "child_chunk_size", "parent_chunk_size", "overlap", "dense_limit", "bm25_limit",
        "fused_limit", "rrf_k", "rerank_limit", "hnsw_m", "hnsw_ef_construction",
        "hnsw_ef_search", "reranker_cutoff",
    }
    unknown = set(overrides) - allowed
    if unknown:
        raise ParameterSweepError("unknown_retrieval_parameter:" + ",".join(sorted(unknown)))
    payload = base.model_dump()
    hnsw = dict(payload["hnsw_parameters"])
    field_map = {
        key: key for key in (
            "child_chunk_size", "parent_chunk_size", "overlap", "dense_limit", "bm25_limit",
            "fused_limit", "rrf_k", "rerank_limit", "reranker_cutoff",
        )
    }
    for key, value in overrides.items():
        if key in field_map:
            payload[key] = value
        elif key == "hnsw_m":
            hnsw["M"] = value
        elif key == "hnsw_ef_construction":
            hnsw["efConstruction"] = value
        elif key == "hnsw_ef_search":
            hnsw["efSearch"] = value
    payload["hnsw_parameters"] = hnsw
    payload["configuration_hash"] = "0" * 64
    canonical = json.dumps(
        {key: value for key, value in payload.items() if key != "configuration_hash"},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    payload["configuration_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return EvaluatedRetrievalConfiguration.model_validate(payload)


async def run_parameter_sweep(
    *,
    candidate_space: Mapping[str, Sequence[Scalar]],
    seeds: Sequence[int],
    evaluate: EvaluationCallback,
    partitions: Sequence[DatasetPartition] = (DatasetPartition.DEVELOPMENT, DatasetPartition.CAPACITY),
    max_candidates: int = 10_000,
    allow_locked_holdout: bool = False,
) -> tuple[CandidateSweepResult, ...]:
    """Run all registered candidates sequentially for reproducible resource use."""
    if not seeds or len(set(seeds)) != len(seeds):
        raise ParameterSweepError("unique_seeds_required")
    selected = tuple(dict.fromkeys(partitions))
    if DatasetPartition.LOCKED_HOLDOUT in selected and not allow_locked_holdout:
        raise ParameterSweepError("locked_holdout_requires_separate_approval")
    retrieval_space, ocr_space = split_parameter_space(candidate_space)
    if ocr_space:
        raise ParameterSweepError(
            "ocr_parameters_require_document_sweep:" + ",".join(sorted(ocr_space))
        )
    if not retrieval_space:
        raise ParameterSweepError("retrieval_parameter_space_required")
    candidates = enumerate_candidates(retrieval_space, max_candidates=max_candidates)
    observations: defaultdict[str, list[SweepObservation]] = defaultdict(list)
    for candidate in candidates:
        for seed in seeds:
            for partition in selected:
                result = evaluate(candidate, seed, partition)
                if inspect.isawaitable(result):
                    result = await result
                if result.candidate_id != candidate.candidate_id or result.seed != seed:
                    raise ParameterSweepError("evaluation_identity_mismatch")
                if result.partition != partition:
                    raise ParameterSweepError("evaluation_partition_mismatch")
                observations[candidate.candidate_id].append(result)
    return tuple(
        _aggregate(candidate, tuple(observations[candidate.candidate_id]))
        for candidate in candidates
    )


async def run_two_stage_parameter_sweep(
    *,
    candidate_space: Mapping[str, Sequence[Scalar]],
    plan: TwoStageSweepPlan,
    evaluate: StagedEvaluationCallback,
    protocol_hash: str,
    dataset_manifest_hash: str,
    candidate_space_hash: str,
    max_candidates: int = 10_000,
    approved_candidate_ref: str | None = None,
    checkpoint_path: Path | None = None,
    max_concurrency: int = 1,
) -> TwoStageSweepResult:
    """Run registered screening and confirmation phases without activating anything.

    The locked holdout is intentionally a single final observation for the winner and
    requires an external approval reference.  It can never influence candidate selection.
    """
    retrieval_space, ocr_space = split_parameter_space(candidate_space)
    if ocr_space:
        raise ParameterSweepError(
            "ocr_parameters_require_document_sweep:" + ",".join(sorted(ocr_space))
        )
    if not retrieval_space:
        raise ParameterSweepError("retrieval_parameter_space_required")
    if max_concurrency < 1:
        raise ParameterSweepError("max_concurrency_required")
    _validate_hashes(protocol_hash, dataset_manifest_hash, candidate_space_hash)
    candidates = enumerate_candidates(retrieval_space, max_candidates=max_candidates)

    checkpoint = _load_checkpoint(checkpoint_path)
    stage_one = await _run_staged_phase(
        candidates=candidates,
        seeds=plan.screening_seeds,
        partitions=plan.screening_partitions,
        phase=SweepPhase.SCREENING,
        evaluate=evaluate,
        completed=_results_from_payload(checkpoint.get("stage_one", [])),
        checkpoint_path=checkpoint_path,
        checkpoint_stage="stage_one",
        max_concurrency=max_concurrency,
    )
    ranked_stage_one = _rank_candidates(
        stage_one,
        primary_metric=plan.primary_metric,
        maximize=plan.maximize_primary_metric,
        minimum=plan.minimum_primary_metric,
    )
    if len(ranked_stage_one) < plan.confirmation_candidate_count:
        raise ParameterSweepError("insufficient_screening_candidates")
    confirmation_candidates = tuple(
        next(candidate for candidate in candidates if candidate.candidate_id == candidate_id)
        for candidate_id in ranked_stage_one[: plan.confirmation_candidate_count]
    )
    stage_two = await _run_staged_phase(
        candidates=confirmation_candidates,
        seeds=plan.confirmation_seeds,
        partitions=plan.confirmation_partitions,
        phase=SweepPhase.CONFIRMATION,
        evaluate=evaluate,
        completed=_results_from_payload(checkpoint.get("stage_two", [])),
        checkpoint_path=checkpoint_path,
        checkpoint_stage="stage_two",
        max_concurrency=max_concurrency,
    )
    ranked_stage_two = _rank_candidates(
        stage_two,
        primary_metric=plan.primary_metric,
        maximize=plan.maximize_primary_metric,
        minimum=plan.minimum_primary_metric,
    )
    if not ranked_stage_two:
        raise ParameterSweepError("no_confirmation_candidate_passed_gates")
    selected_candidate_id = ranked_stage_two[0]

    locked_holdout: CandidateSweepResult | None = None
    if plan.locked_holdout_seed is not None:
        if not approved_candidate_ref:
            raise ParameterSweepError("locked_holdout_requires_approved_candidate_ref")
        winner = next(
            candidate for candidate in confirmation_candidates if candidate.candidate_id == selected_candidate_id
        )
        holdout = await _run_staged_phase(
            candidates=(winner,),
            seeds=(plan.locked_holdout_seed,),
            partitions=(DatasetPartition.LOCKED_HOLDOUT,),
            phase=SweepPhase.LOCKED_HOLDOUT,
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
    return TwoStageSweepResult(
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


def verify_two_stage_report_integrity(result: TwoStageSweepResult) -> bool:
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
    candidates: Sequence[ParameterCandidate],
    seeds: Sequence[int],
    partitions: Sequence[DatasetPartition],
    phase: SweepPhase,
    evaluate: StagedEvaluationCallback,
    completed: Mapping[str, CandidateSweepResult] | None = None,
    checkpoint_path: Path | None = None,
    checkpoint_stage: str | None = None,
    max_concurrency: int = 1,
) -> tuple[CandidateSweepResult, ...]:
    completed = dict(completed or {})
    observations: defaultdict[str, list[SweepObservation]] = defaultdict(list)
    semaphore = asyncio.Semaphore(max_concurrency)

    async def evaluate_candidate(candidate: ParameterCandidate) -> CandidateSweepResult:
        async with semaphore:
            candidate_observations: list[SweepObservation] = []
            for seed in seeds:
                for partition in tuple(dict.fromkeys(partitions)):
                    observation = evaluate(candidate, seed, partition, phase)
                    if inspect.isawaitable(observation):
                        observation = await observation
                    if observation.candidate_id != candidate.candidate_id or observation.seed != seed:
                        raise ParameterSweepError("evaluation_identity_mismatch")
                    if observation.partition != partition:
                        raise ParameterSweepError("evaluation_partition_mismatch")
                    candidate_observations.append(observation)
            return _aggregate(candidate, tuple(candidate_observations))

    pending_candidates: list[ParameterCandidate] = []
    for candidate in candidates:
        if candidate.candidate_id in completed:
            observations[candidate.candidate_id].extend(completed[candidate.candidate_id].observations)
            continue
        pending_candidates.append(candidate)
        if len(pending_candidates) < max_concurrency:
            continue
        batch = tuple(pending_candidates)
        pending_candidates.clear()
        batch_results = await asyncio.gather(*(evaluate_candidate(item) for item in batch))
        for result in batch_results:
            completed[result.candidate_id] = result
        if checkpoint_path is not None and checkpoint_stage is not None:
            _save_checkpoint(checkpoint_path, checkpoint_stage, tuple(completed.values()))
    if pending_candidates:
        batch_results = await asyncio.gather(*(evaluate_candidate(item) for item in tuple(pending_candidates)))
        for result in batch_results:
            completed[result.candidate_id] = result
        if checkpoint_path is not None and checkpoint_stage is not None:
            _save_checkpoint(checkpoint_path, checkpoint_stage, tuple(completed.values()))
    return tuple(completed[candidate.candidate_id] for candidate in candidates)


def _load_checkpoint(path: Path | None) -> dict[str, object]:
    if path is None or not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ParameterSweepError("invalid_sweep_checkpoint") from error
    if not isinstance(value, dict):
        raise ParameterSweepError("invalid_sweep_checkpoint")
    return value


def _save_checkpoint(path: Path, stage: str, results: Sequence[CandidateSweepResult]) -> None:
    payload = _load_checkpoint(path)
    payload[stage] = [_result_payload(result) for result in results]
    path.parent.mkdir(parents=True, exist_ok=True)
    # The results directory is a Windows bind mount; atomic rename can be denied
    # across the container boundary. Keep the checkpoint content-addressed and
    # rewrite it only after each completed candidate.
    path.write_text(json.dumps(payload, sort_keys=True, separators=(",", ":")), encoding="utf-8")


def _results_from_payload(value: object) -> dict[str, CandidateSweepResult]:
    if not isinstance(value, list):
        return {}
    results: dict[str, CandidateSweepResult] = {}
    for item in value:
        if not isinstance(item, dict):
            continue
        result = _result_from_payload(item)
        results[result.candidate_id] = result
    return results


def _result_from_payload(payload: dict[str, object]) -> CandidateSweepResult:
    raw_observations = cast(list[dict[str, Any]], payload.get("observations", []))
    raw_values = cast(list[list[Any]], payload.get("values", []))
    observations = tuple(
        SweepObservation(
            candidate_id=str(item["candidate_id"]),
            seed=int(item["seed"]),
            partition=DatasetPartition(str(item["partition"])),
            metrics={str(key): float(value) for key, value in dict(item["metrics"]).items()},
            hard_security_passed=bool(item["hard_security_passed"]),
            latency_milliseconds=float(item["latency_milliseconds"]) if item.get("latency_milliseconds") is not None else None,
            error=str(item["error"]) if item.get("error") is not None else None,
        )
        for item in raw_observations
    )
    candidate = ParameterCandidate(
        str(payload["candidate_id"]), tuple((str(key), value) for key, value in raw_values)
    )
    return _aggregate(candidate, observations)


def _rank_candidates(
    results: Sequence[CandidateSweepResult],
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
        raise ParameterSweepError("content_hashes_must_be_sha256")


def _two_stage_report_hash(
    *,
    stage_one: Sequence[CandidateSweepResult],
    stage_two: Sequence[CandidateSweepResult],
    locked_holdout: CandidateSweepResult | None,
    selected_candidate_id: str,
    protocol_hash: str,
    dataset_manifest_hash: str,
    candidate_space_hash: str,
    plan: TwoStageSweepPlan,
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


def _result_payload(result: CandidateSweepResult | None) -> dict[str, object] | None:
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
                "latency_milliseconds": observation.latency_milliseconds,
                "error": observation.error,
            }
            for observation in result.observations
        ],
        "metric_summaries": {
            metric: {
                "sample_count": summary.sample_count,
                "mean": summary.mean,
                "median": summary.median,
                "p95": summary.p95,
                "confidence_interval_lower": summary.confidence_interval_lower,
                "confidence_interval_upper": summary.confidence_interval_upper,
            }
            for metric, summary in sorted(result.metric_summaries.items())
        },
        "hard_security_passed": result.hard_security_passed,
        "errors": list(result.errors),
    }


def _aggregate(candidate: ParameterCandidate, observations: tuple[SweepObservation, ...]) -> CandidateSweepResult:
    values: defaultdict[str, list[float]] = defaultdict(list)
    errors: set[str] = set()
    for observation in observations:
        errors.update(filter(None, (observation.error,)))
        for metric, value in observation.metrics.items():
            if value != value or value in (float("inf"), float("-inf")):
                errors.add(f"non_finite_metric:{metric}")
            else:
                values[metric].append(float(value))
        if observation.latency_milliseconds is not None:
            values["latency_milliseconds"].append(observation.latency_milliseconds)
    return CandidateSweepResult(
        candidate_id=candidate.candidate_id,
        values=candidate.values,
        observations=observations,
        metric_summaries={metric: _summary(candidate.candidate_id, metric, data) for metric, data in values.items()},
        hard_security_passed=bool(observations) and all(item.hard_security_passed for item in observations),
        errors=tuple(sorted(errors)),
    )


def _summary(candidate_id: str, metric: str, values: Sequence[float]) -> MetricSummary:
    ordered = sorted(values)
    mean = sum(ordered) / len(ordered)
    p95 = _percentile(ordered, 0.95)
    lower, upper = _bootstrap_ci(candidate_id, metric, ordered)
    return MetricSummary(len(ordered), mean, median(ordered), p95, lower, upper)


def _percentile(values: Sequence[float], quantile: float) -> float:
    position = (len(values) - 1) * quantile
    lower, upper = int(position), min(int(position) + 1, len(values) - 1)
    return values[lower] + (values[upper] - values[lower]) * (position - lower)


def _bootstrap_ci(candidate_id: str, metric: str, values: Sequence[float]) -> tuple[float, float]:
    if len(values) == 1:
        return values[0], values[0]
    seed = int(hashlib.sha256(f"{candidate_id}:{metric}".encode()).hexdigest()[:16], 16)
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(values) for _ in values) / len(values) for _ in range(2_000))
    return _percentile(means, 0.025), _percentile(means, 0.975)
