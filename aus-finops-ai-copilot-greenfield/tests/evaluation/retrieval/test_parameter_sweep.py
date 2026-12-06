from __future__ import annotations

import pytest

from packages.evaluation.retrieval.parameter_sweep import (
    ParameterSweepError,
    SweepObservation,
    SweepPhase,
    TwoStageSweepPlan,
    apply_overrides,
    enumerate_candidates,
    run_parameter_sweep,
    run_two_stage_parameter_sweep,
    split_parameter_space,
    verify_two_stage_report_integrity,
)
from packages.goldset.documents.contracts import EvaluationArtifactRef
from packages.goldset.protocol import DatasetPartition
from packages.goldset.retrieval.contracts import EvaluatedRetrievalConfiguration


def _configuration() -> EvaluatedRetrievalConfiguration:
    return EvaluatedRetrievalConfiguration(
        candidate_id="base",
        embedding_provider="test",
        embedding_model_id="test",
        embedding_dimension=4,
        reranker_provider="test",
        reranker_model_id="test",
        child_chunk_size=512,
        parent_chunk_size=2048,
        overlap=64,
        dense_limit=20,
        bm25_limit=20,
        fused_limit=20,
        rrf_k=60,
        rerank_limit=20,
        hnsw_parameters={"M": 16, "efConstruction": 100, "efSearch": 64},
        bm25_parameters={"drop_ratio_build": 0.2},
        reranker_cutoff=0.4,
        neighbor_limit_per_side=1,
        context_token_limit=4096,
        batch_size=16,
        timeout_ms=30_000,
        experiment_protocol_ref=EvaluationArtifactRef(artifact_id="protocol", content_hash="a" * 64, location="protocol"),
        configuration_hash="b" * 64,
    )


def test_enumeration_is_stable_and_bounded() -> None:
    candidates = enumerate_candidates({"dense_limit": (20, 50), "reranker_cutoff": (0.2, 0.4)})
    assert len(candidates) == 4
    assert candidates == enumerate_candidates({"reranker_cutoff": (0.2, 0.4), "dense_limit": (20, 50)})
    assert candidates[0].candidate_id.startswith("retrieval-param-")
    with pytest.raises(ParameterSweepError, match="exceeds_limit"):
        enumerate_candidates({"a": tuple(range(4)), "b": tuple(range(4))}, max_candidates=3)


def test_apply_overrides_refreshes_hash_and_nested_hnsw_fields() -> None:
    updated = apply_overrides(
        _configuration(),
        {"dense_limit": 50, "hnsw_m": 32, "hnsw_ef_construction": 200, "hnsw_ef_search": 128},
    )
    assert updated.dense_limit == 50
    assert updated.hnsw_parameters == {"M": 32, "efConstruction": 200, "efSearch": 128}
    assert updated.configuration_hash != "b" * 64
    with pytest.raises(ParameterSweepError, match="unknown_retrieval_parameter"):
        apply_overrides(_configuration(), {"temperature": 0})


def test_split_parameter_space_keeps_ocr_out_of_retrieval_candidates() -> None:
    retrieval, ocr = split_parameter_space(
        {
            "dense_limit": (20, 50),
            "ocr_page_quality_threshold": (0.7, 0.8),
        }
    )
    assert retrieval == {"dense_limit": (20, 50)}
    assert ocr == {"ocr_page_quality_threshold": (0.7, 0.8)}


@pytest.mark.asyncio
async def test_retrieval_sweep_rejects_ocr_parameters() -> None:
    async def evaluate(candidate, seed, partition):  # type: ignore[no-untyped-def]
        return SweepObservation(candidate.candidate_id, seed, partition, {}, True)

    with pytest.raises(ParameterSweepError, match="ocr_parameters_require_document_sweep"):
        await run_parameter_sweep(
            candidate_space={"ocr_page_quality_threshold": (0.7,)},
            seeds=(101,),
            evaluate=evaluate,
        )


@pytest.mark.asyncio
async def test_sweep_repeats_seeds_and_aggregates_metrics() -> None:
    calls: list[tuple[str, int, DatasetPartition]] = []

    async def evaluate(candidate, seed, partition):  # type: ignore[no-untyped-def]
        calls.append((candidate.candidate_id, seed, partition))
        return SweepObservation(
            candidate_id=candidate.candidate_id,
            seed=seed,
            partition=partition,
            metrics={"recall": seed / 100},
            hard_security_passed=True,
            latency_milliseconds=float(seed),
        )

    results = await run_parameter_sweep(
        candidate_space={"dense_limit": (20, 50)},
        seeds=(101, 202),
        evaluate=evaluate,
        partitions=(DatasetPartition.DEVELOPMENT, DatasetPartition.CAPACITY),
    )
    assert len(calls) == 8
    assert len(results) == 2
    assert results[0].hard_security_passed is True
    assert results[0].metric_summaries["recall"].sample_count == 4
    assert results[0].metric_summaries["latency_milliseconds"].p95 > 200


@pytest.mark.asyncio
async def test_sweep_blocks_locked_holdout_without_separate_approval() -> None:
    async def evaluate(candidate, seed, partition):  # type: ignore[no-untyped-def]
        return SweepObservation(candidate.candidate_id, seed, partition, {}, True)

    with pytest.raises(ParameterSweepError, match="locked_holdout"):
        await run_parameter_sweep(
            candidate_space={"dense_limit": (20,)},
            seeds=(101,),
            evaluate=evaluate,
            partitions=(DatasetPartition.LOCKED_HOLDOUT,),
        )


def test_two_stage_plan_rejects_locked_holdout_in_tuning_phases() -> None:
    with pytest.raises(ParameterSweepError, match="screening_cannot_use_locked_holdout"):
        TwoStageSweepPlan(
            screening_seeds=(101,),
            screening_partitions=(DatasetPartition.LOCKED_HOLDOUT,),
            confirmation_seeds=(202,),
            confirmation_partitions=(DatasetPartition.DEVELOPMENT,),
            confirmation_candidate_count=1,
            primary_metric="recall_at_fused_limit",
        )


@pytest.mark.asyncio
async def test_two_stage_sweep_selects_after_confirmation_and_runs_holdout_once() -> None:
    phases: list[SweepPhase] = []

    async def evaluate(candidate, seed, partition, phase):  # type: ignore[no-untyped-def]
        phases.append(phase)
        quality = float(candidate.as_dict["dense_limit"])
        return SweepObservation(
            candidate_id=candidate.candidate_id,
            seed=seed,
            partition=partition,
            metrics={"recall_at_fused_limit": quality},
            hard_security_passed=True,
        )

    plan = TwoStageSweepPlan(
        screening_seeds=(101,),
        screening_partitions=(DatasetPartition.DEVELOPMENT, DatasetPartition.CAPACITY),
        confirmation_seeds=(202, 303),
        confirmation_partitions=(DatasetPartition.DEVELOPMENT, DatasetPartition.CAPACITY),
        confirmation_candidate_count=2,
        primary_metric="recall_at_fused_limit",
        locked_holdout_seed=404,
    )
    result = await run_two_stage_parameter_sweep(
        candidate_space={"dense_limit": (20, 50, 80)},
        plan=plan,
        evaluate=evaluate,
        protocol_hash="a" * 64,
        dataset_manifest_hash="b" * 64,
        candidate_space_hash="c" * 64,
        approved_candidate_ref="approval-1",
    )

    assert len(result.stage_one) == 3
    assert len(result.stage_two) == 2
    assert result.locked_holdout is not None
    assert len(result.locked_holdout.observations) == 1
    assert result.selected_candidate_id == result.stage_two[0].candidate_id
    assert phases.count(SweepPhase.SCREENING) == 6
    assert phases.count(SweepPhase.CONFIRMATION) == 8
    assert phases.count(SweepPhase.LOCKED_HOLDOUT) == 1
    assert result.activation_eligible is False
    assert len(result.report_hash) == 64
    assert verify_two_stage_report_integrity(result) is True


@pytest.mark.asyncio
async def test_two_stage_sweep_requires_approval_before_holdout() -> None:
    async def evaluate(candidate, seed, partition, phase):  # type: ignore[no-untyped-def]
        return SweepObservation(
            candidate_id=candidate.candidate_id,
            seed=seed,
            partition=partition,
            metrics={"recall_at_fused_limit": 1.0},
            hard_security_passed=True,
        )

    plan = TwoStageSweepPlan(
        screening_seeds=(101,),
        screening_partitions=(DatasetPartition.DEVELOPMENT,),
        confirmation_seeds=(202,),
        confirmation_partitions=(DatasetPartition.CAPACITY,),
        confirmation_candidate_count=1,
        primary_metric="recall_at_fused_limit",
        locked_holdout_seed=303,
    )
    with pytest.raises(ParameterSweepError, match="approved_candidate_ref"):
        await run_two_stage_parameter_sweep(
            candidate_space={"dense_limit": (20,)},
            plan=plan,
            evaluate=evaluate,
            protocol_hash="a" * 64,
            dataset_manifest_hash="b" * 64,
            candidate_space_hash="c" * 64,
        )
