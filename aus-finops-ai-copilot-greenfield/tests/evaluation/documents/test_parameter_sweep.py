from __future__ import annotations

import pytest

from packages.evaluation.documents.parameter_sweep import (
    OcrParameterSweepError,
    OcrSweepPhase,
    OcrTwoStageSweepPlan,
    apply_overrides,
    enumerate_candidates,
    run_parameter_sweep,
    run_two_stage_parameter_sweep,
    verify_two_stage_report_integrity,
)
from packages.goldset.documents.contracts import (
    DocumentOcrEvaluationConfiguration,
    DocumentOcrEvaluationReport,
    EvaluationArtifactRef,
)
from packages.goldset.protocol import DatasetPartition


def _configuration() -> DocumentOcrEvaluationConfiguration:
    return DocumentOcrEvaluationConfiguration(
        candidate_id="base",
        sanitizer_config_version="sanitizer-v1",
        ocr_engine_id="tesseract",
        ocr_engine_version="5",
        ocr_preprocessing_config_version="prep-v1",
        extraction_quality_policy_version="quality-v1",
        suspicious_content_policy_version="suspicious-v1",
        page_quality_score_candidates=(0.7, 0.8),
        suspicious_score_threshold_candidates=(0.7, 0.8),
        experiment_protocol_ref=EvaluationArtifactRef(artifact_id="protocol", content_hash="a", location="protocol"),
        environment_hash="b",
        configuration_hash="c",
    )


def test_ocr_candidates_are_stable_and_reject_retrieval_keys() -> None:
    candidates = enumerate_candidates({"ocr_page_quality_threshold": (0.7, 0.8)})
    assert len(candidates) == 2
    assert candidates == enumerate_candidates({"ocr_page_quality_threshold": (0.7, 0.8)})
    with pytest.raises(OcrParameterSweepError, match="unknown_ocr_parameter"):
        enumerate_candidates({"dense_limit": (20,)})


def test_apply_ocr_overrides_refreshes_hash() -> None:
    updated = apply_overrides(_configuration(), {"ocr_page_quality_threshold": 0.9})
    assert updated.page_quality_score_candidates == (0.9,)
    assert updated.configuration_hash != "c"
    with pytest.raises(OcrParameterSweepError, match="between_zero_and_one"):
        apply_overrides(_configuration(), {"ocr_page_quality_threshold": 2})


@pytest.mark.asyncio
async def test_ocr_sweep_repeats_seeds_and_aggregates_metrics() -> None:
    calls: list[tuple[str, int, DatasetPartition]] = []

    async def evaluate(candidate, seed, partition):  # type: ignore[no-untyped-def]
        calls.append((candidate.candidate_id, seed, partition))
        return DocumentOcrEvaluationReport(
            dataset_hash="dataset",
            configuration_hash="config",
            experiment_protocol_hash="protocol",
            metrics={"character_error_rate": seed / 100},
            metric_slices={},
            trial_summaries=(),
            hard_security_passed=True,
            errors=(),
            report_hash="report",
            signature_ref="signature",
        )

    results = await run_parameter_sweep(
        candidate_space={"ocr_page_quality_threshold": (0.7, 0.8)},
        seeds=(101, 202),
        evaluate=evaluate,
        partitions=(DatasetPartition.DEVELOPMENT, DatasetPartition.CAPACITY),
    )
    assert len(calls) == 8
    assert results[0].metric_summaries["character_error_rate"].sample_count == 4


@pytest.mark.asyncio
async def test_ocr_sweep_blocks_locked_holdout_without_approval() -> None:
    async def evaluate(candidate, seed, partition):  # type: ignore[no-untyped-def]
        return DocumentOcrEvaluationReport(
            dataset_hash="dataset", configuration_hash="config", experiment_protocol_hash="protocol",
            metrics={}, metric_slices={}, trial_summaries=(), hard_security_passed=True,
            errors=(), report_hash="report", signature_ref="signature",
        )

    with pytest.raises(OcrParameterSweepError, match="locked_holdout"):
        await run_parameter_sweep(
            candidate_space={"ocr_page_quality_threshold": (0.7,)},
            seeds=(101,),
            evaluate=evaluate,
            partitions=(DatasetPartition.LOCKED_HOLDOUT,),
        )


def test_ocr_two_stage_plan_rejects_locked_holdout_in_confirmation() -> None:
    with pytest.raises(OcrParameterSweepError, match="confirmation_cannot_use_locked_holdout"):
        OcrTwoStageSweepPlan(
            screening_seeds=(101,),
            screening_partitions=(DatasetPartition.DEVELOPMENT,),
            confirmation_seeds=(202,),
            confirmation_partitions=(DatasetPartition.LOCKED_HOLDOUT,),
            confirmation_candidate_count=1,
            primary_metric="character_error_rate",
        )


@pytest.mark.asyncio
async def test_ocr_two_stage_sweep_uses_minimum_error_and_single_holdout() -> None:
    phases: list[OcrSweepPhase] = []

    async def evaluate(candidate, seed, partition, phase):  # type: ignore[no-untyped-def]
        phases.append(phase)
        error = float(candidate.as_dict["ocr_page_quality_threshold"])
        return DocumentOcrEvaluationReport(
            dataset_hash="dataset",
            configuration_hash="config",
            experiment_protocol_hash="protocol",
            metrics={"character_error_rate": error},
            metric_slices={},
            trial_summaries=(),
            hard_security_passed=True,
            errors=(),
            report_hash="report",
            signature_ref="signature",
        )

    plan = OcrTwoStageSweepPlan(
        screening_seeds=(101,),
        screening_partitions=(DatasetPartition.DEVELOPMENT, DatasetPartition.CAPACITY),
        confirmation_seeds=(202, 303),
        confirmation_partitions=(DatasetPartition.DEVELOPMENT, DatasetPartition.CAPACITY),
        confirmation_candidate_count=2,
        primary_metric="character_error_rate",
        locked_holdout_seed=404,
    )
    result = await run_two_stage_parameter_sweep(
        candidate_space={"ocr_page_quality_threshold": (0.7, 0.8, 0.9)},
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
    assert phases.count(OcrSweepPhase.SCREENING) == 6
    assert phases.count(OcrSweepPhase.CONFIRMATION) == 8
    assert phases.count(OcrSweepPhase.LOCKED_HOLDOUT) == 1
    assert result.activation_eligible is False
    assert len(result.report_hash) == 64
    assert verify_two_stage_report_integrity(result) is True
