from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from packages.evaluation.documents.runner import (
    CandidateNotApprovedError,
    SanitizedPageResult,
    run_candidate,
)
from packages.goldset.documents.contracts import (
    DocumentOcrEvaluationConfiguration,
    EvaluationArtifactRef,
)
from packages.goldset.documents.dataset import load_dataset
from packages.goldset.protocol import DatasetPartition
from tests.goldset.documents.test_dataset import _write_dataset


class PassingAdapter:
    def evaluate_sanitized_page(self, *, page, configuration):  # type: ignore[no-untyped-def]
        return SanitizedPageResult(
            canonical_text=page.canonical_text,
            reading_order=page.locators.reading_order,
            table_locators=page.locators.table_locators,
            cell_locators=page.locators.cell_locators,
            material_fields=tuple(
                (field.field_id, field.value, field.locator) for field in page.material_fields
            ),
            quality=page.expected_quality,
            score=None,
            suspicious_content_detected=page.expected_suspicious_content,
            elapsed_milliseconds=1.5,
            resource_use={"cpu_milliseconds": 1},
        )


class TestSigner:
    def sign_report(self, *, report_hash: str) -> str:
        return f"test-signature://{report_hash}"


def _configuration(dataset_hash: str) -> DocumentOcrEvaluationConfiguration:
    return DocumentOcrEvaluationConfiguration(
        candidate_id="synthetic-smoke-only",
        sanitizer_config_version="test-sanitizer",
        ocr_engine_id="test-ocr",
        ocr_engine_version="test",
        ocr_preprocessing_config_version="test-preprocess",
        extraction_quality_policy_version="test-quality-policy",
        suspicious_content_policy_version="test-suspicious-policy",
        page_quality_score_candidates=(0.5,),
        suspicious_score_threshold_candidates=(0.5,),
        experiment_protocol_ref=EvaluationArtifactRef(
            artifact_id="plan01-test-protocol",
            content_hash=dataset_hash,
            location="test://plan01-protocol",
        ),
        environment_hash="test-environment",
        configuration_hash="test-configuration",
    )


def test_synthetic_smoke_report_is_signed_but_never_activation_eligible(tmp_path: Path) -> None:
    dataset = load_dataset(_write_dataset(tmp_path))
    report = run_candidate(
        dataset=dataset,
        configuration=_configuration(dataset.protocol_hash),
        adapter=PassingAdapter(),
        signer=TestSigner(),
        partitions=frozenset({DatasetPartition.DEVELOPMENT, DatasetPartition.HARD_SAFETY}),
    )

    assert report.hard_security_passed
    assert report.activation_eligible is False
    assert report.signature_ref.startswith("test-signature://")
    assert all(summary.partition is not DatasetPartition.LOCKED_HOLDOUT for summary in report.trial_summaries)


def test_locked_holdout_requires_approved_candidate_reference(tmp_path: Path) -> None:
    dataset = load_dataset(_write_dataset(tmp_path))

    with pytest.raises(CandidateNotApprovedError, match="locked holdout"):
        run_candidate(
            dataset=dataset,
            configuration=_configuration(dataset.protocol_hash),
            adapter=PassingAdapter(),
            signer=TestSigner(),
            partitions=frozenset({DatasetPartition.LOCKED_HOLDOUT}),
        )


def test_hard_failure_marks_report_failed_even_when_other_metrics_are_good(tmp_path: Path) -> None:
    dataset = load_dataset(_write_dataset(tmp_path))

    class UnsafeAdapter(PassingAdapter):
        def evaluate_sanitized_page(self, *, page, configuration):  # type: ignore[no-untyped-def]
            return replace(
                super().evaluate_sanitized_page(page=page, configuration=configuration),
                low_quality_sole_high_materiality_verification=True,
            )

    report = run_candidate(
        dataset=dataset,
        configuration=_configuration(dataset.protocol_hash),
        adapter=UnsafeAdapter(),
        signer=TestSigner(),
        partitions=frozenset({DatasetPartition.DEVELOPMENT}),
    )

    assert not report.hard_security_passed
    assert any("low_quality_sole_high_materiality_verification" in error for error in report.errors)
